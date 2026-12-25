"""What deliveries really achieved, and what customers are likely to order next."""

from __future__ import annotations

import csv
import io
import math
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .lifecycle import place_names

MONEY = ("cost_rm", "km", "co2_kg")


def _time(iso: str | None) -> datetime | None:
    return m.aware(datetime.fromisoformat(iso)) if iso else None


def _finished_plans(session: Session, weeks: int | None):
    """(plan, runs) for every plan in the period whose runs are all done, oldest first, and how many still aren't."""
    q = select(m.DispatchPlan).order_by(m.DispatchPlan.id)
    if weeks:
        q = q.where(m.DispatchPlan.created_at >= m.utcnow() - timedelta(weeks=weeks))
    plans = session.scalars(q).all()
    runs = defaultdict(list)
    for r in session.scalars(select(m.DispatchRun).where(m.DispatchRun.plan_id.in_([p.id for p in plans])).order_by(m.DispatchRun.id)):
        runs[r.plan_id].append(r)
    done = [(p, runs[p.id]) for p in plans if runs[p.id] and all(r.status == "COMPLETED" for r in runs[p.id])]
    return done, sum(1 for p in plans if runs[p.id]) - len(done)


def _on_time(run: m.DispatchRun, stop: dict) -> bool | None:
    """Whether the hand-over met the lead time, from real departure and delivery times. None when they weren't recorded."""
    left, there = m.aware(run.departed_at), _time(stop.get("delivered_at"))
    if not left or not there or stop.get("lead_time_h") is None:
        return None
    before = stop["arrival_h"] - stop.get("drive_h", stop["arrival_h"])  # hours already spent getting to the hub
    return (there - left).total_seconds() / 3600 + before <= stop["lead_time_h"]


def _pct(good: int, total: int) -> float | None:
    return round(100 * good / total, 1) if total else None


def results(session: Session, weeks: int | None) -> dict:
    """Totals, savings against direct shipping, and breakdowns, over plans that are completely finished."""
    plans, still_open = _finished_plans(session, weeks)
    names = place_names(session)
    total = {"plans": len(plans), "runs": 0, "stops": 0, "boxes": 0.0, "failed_boxes": 0.0, **dict.fromkeys(MONEY, 0.0)}
    ours, direct = dict.fromkeys(MONEY, 0.0), dict.fromkeys(MONEY, 0.0)
    timed = in_time = compared = 0
    by_week, by_customer, by_farm, reasons = {}, {}, defaultdict(float), defaultdict(float)

    for p, runs in plans:
        spent = {k: sum(getattr(r, k) or 0.0 for r in runs) for k in MONEY}
        spent["cost_rm"] += p.summary.get("hub_cost_rm", 0.0)
        if any(r.co2_kg is None for r in runs):  # planned before runs kept their own CO2
            spent["co2_kg"] = p.summary.get("co2_kg", 0.0)
        monday = m.aware(p.created_at).astimezone(m.MYT).date()
        monday -= timedelta(days=monday.weekday())
        week = by_week.setdefault(monday, {"week": monday.isoformat(), "boxes": 0.0, "cost_rm": 0.0, "direct_rm": 0.0, "co2_kg": 0.0, "direct_co2_kg": 0.0})
        base = p.summary.get("direct")
        for k in MONEY:
            total[k] += spent[k]
        if base:  # plans made before reports existed have nothing to compare with
            compared += 1
            alone = {k: sum(c[k] for c in base.values()) for k in MONEY}
            for k in MONEY:
                ours[k] += spent[k]
                direct[k] += alone[k]
            week["cost_rm"] += spent["cost_rm"]
            week["direct_rm"] += alone["cost_rm"]
            week["co2_kg"] += spent["co2_kg"]
            week["direct_co2_kg"] += alone["co2_kg"]
        for r in runs:
            total["runs"] += 1
            for pick in r.pickups or []:
                by_farm[pick["farm_id"]] += sum(ln["boxes"] for ln in pick["lines"])
            if r.leg == "linehaul":
                continue
            for st in r.stops:
                c = by_customer.setdefault(st["customer_id"], {"customer_id": st["customer_id"], "name": names.get(st["customer_id"], st["customer_id"]),
                                                               "stops": 0, "boxes": 0.0, "failed_boxes": 0.0, "timed": 0, "in_time": 0})
                c["stops"] += 1
                total["stops"] += 1
                if st.get("failed"):
                    c["failed_boxes"] += st["boxes"]
                    total["failed_boxes"] += st["boxes"]
                    reasons[st["reason"]] += st["boxes"]
                    continue
                back = sum(ln["boxes"] for ln in st.get("returned") or [])
                if back:
                    c["failed_boxes"] += back
                    total["failed_boxes"] += back
                    reasons[st["returned_reason"]] += back
                c["boxes"] += st["boxes"] - back
                total["boxes"] += st["boxes"] - back
                week["boxes"] += st["boxes"] - back
                ok = _on_time(r, st)
                if ok is not None:
                    timed, in_time = timed + 1, in_time + ok
                    c["timed"] += 1
                    c["in_time"] += ok

    for c in by_customer.values():
        c["on_time_pct"] = _pct(c.pop("in_time"), c.pop("timed"))
    return {
        "weeks": weeks, "plans_open": still_open, "plans_compared": compared,
        "totals": {**{k: round(v, 1) for k, v in total.items()}, "on_time_pct": _pct(in_time, timed),
                   "cost_per_box_rm": round(total["cost_rm"] / total["boxes"], 2) if total["boxes"] else None},
        "direct": {k: round(v, 1) for k, v in direct.items()},
        "saved": {k: round(direct[k] - ours[k], 1) for k in MONEY},
        "by_week": [{k: (v if k == "week" else round(v, 1)) for k, v in w.items()} for _, w in sorted(by_week.items())],
        "by_customer": sorted(by_customer.values(), key=lambda c: -c["boxes"]),
        "by_farm": [{"farm_id": f, "name": names.get(f, f), "boxes": b} for f, b in sorted(by_farm.items(), key=lambda x: -x[1])],
        "failed_reasons": [{"reason": r, "boxes": b} for r, b in sorted(reasons.items(), key=lambda x: -x[1])],
    }


def _cell(v):
    """Text that starts like a formula would run when the file opens in a spreadsheet; a leading ' keeps it text."""
    return f"'{v}" if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def deliveries_csv(session: Session, weeks: int | None) -> str:
    """One row per product handed over (or not) at each stop, for every finished stop in the period."""
    names = place_names(session)
    q = select(m.DispatchRun, m.DispatchPlan).join(m.DispatchPlan, m.DispatchPlan.id == m.DispatchRun.plan_id).order_by(m.DispatchRun.id)
    if weeks:
        q = q.where(m.DispatchPlan.created_at >= m.utcnow() - timedelta(weeks=weeks))
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Plan", "Run", "Truck", "From", "Customer", "Product", "Boxes", "Result", "Time (Malaysia)", "Received by", "Reason", "On time"])
    for r, p in session.execute(q):
        if r.leg == "linehaul":
            continue
        for st in r.stops:
            when = _time(st.get("delivered_at") or st.get("failed_at"))
            if when is None:
                continue
            ok = None if st.get("failed") else _on_time(r, st)
            back: dict = defaultdict(float)
            for ln in st.get("returned") or []:
                back[ln["sku_id"]] += ln["boxes"]
            rows = []  # (product, boxes, handed over)
            for ln in st["lines"]:
                sent_back = min(ln["boxes"], back[ln["sku_id"]])
                back[ln["sku_id"]] -= sent_back
                rows += [(ln["sku_id"], ln["boxes"] - sent_back, not st.get("failed")), (ln["sku_id"], sent_back, False)]
            for sku, boxes, handed in rows:
                if not boxes:
                    continue
                w.writerow([_cell(v) for v in (
                    p.id, r.run_code, r.truck_id or "", names.get(r.origin_id, r.origin_id), names.get(st["customer_id"], st["customer_id"]),
                    names.get(sku, sku), f"{boxes:g}", "Delivered" if handed else "Not delivered",
                    when.astimezone(m.MYT).strftime("%Y-%m-%d %H:%M"), st.get("received_by") or "", "" if handed else st.get("reason") or st.get("returned_reason") or "",
                    "" if ok is None or not handed else ("Yes" if ok else "No"))])
    return out.getvalue()


def forecast(session: Session, *, weeks: int = 4, extra_pct: float = 0, farm_id: str | None = None) -> dict:
    """Boxes of each product customers will probably order in the next 7 days: a weighted average of the last few
    weeks (the newest counts most), plus an optional bump for a festive week. Each farm's share follows how much of
    the product it can send."""
    now = m.utcnow()
    names = place_names(session)
    history: dict = defaultdict(lambda: [0.0] * weeks)  # sku -> boxes per week, newest first
    oldest = 0
    for sku, boxes, at in session.execute(select(m.Order.sku_id, m.Order.boxes, m.Order.created_at)
                                          .where(m.Order.status != "CANCELLED", m.Order.created_at >= now - timedelta(weeks=weeks))):
        ago = min(weeks - 1, max(0, (now - m.aware(at)).days // 7))
        history[sku][ago] += boxes
        oldest = max(oldest, ago)
    used = oldest + 1 if history else 0  # don't average in weeks from before the first order
    weights = [used - i for i in range(used)]

    supply = defaultdict(float)
    farms = session.scalars(select(m.FarmProduct)).all()
    for fp in farms:
        supply[fp.sku_id] += fp.daily_capacity_boxes
    growers = defaultdict(int)
    for fp in farms:
        growers[fp.sku_id] += 1

    rows = []
    for sku in sorted(set(history) | set(supply), key=lambda s: names.get(s, s)):
        past = history[sku][:used] if sku in history else [0.0] * used
        need = sum(w * b for w, b in zip(weights, past)) / sum(weights) * (1 + extra_pct / 100) if used else 0.0
        per_farm = []
        for fp in farms:
            if fp.sku_id != sku or (farm_id and fp.farm_id != farm_id):
                continue
            share = fp.daily_capacity_boxes / supply[sku] if supply[sku] else 1 / growers[sku]
            per_farm.append({"farm_id": fp.farm_id, "name": names.get(fp.farm_id, fp.farm_id), "boxes": math.ceil(need * share),
                             "can_send_per_day": fp.daily_capacity_boxes})
        if farm_id and not per_farm:
            continue
        rows.append({"sku_id": sku, "name": names.get(sku, sku), "history": past[::-1], "expected": math.ceil(need),
                     "supply_per_day": supply[sku], "days_needed": round(need / supply[sku], 1) if supply[sku] else None,
                     "farms": sorted(per_farm, key=lambda f: -f["boxes"])})
    return {"weeks_used": used, "extra_pct": extra_pct, "products": rows}
