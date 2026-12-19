"""Basic load test: many people using the API at once.

Starts nothing itself. Point it at a running API (sample data, demo accounts):

    uvicorn main:app --port 8000 &
    python tests/load/load_test.py --url http://127.0.0.1:8000 --users 20 --seconds 30

Each simulated person signs in and repeats what they do most: dispatchers and planners read orders,
the latest plan and a route plan; buyers read and add orders; drivers check their runs. The run fails
(exit code 1) if any request errors or the 95th percentile of a request type is above --p95-ms.
"""

import argparse
import json
import random
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request

PEOPLE = {
    "dispatcher@demo.local": ["GET /api/orders", "GET /api/dispatch/latest", "GET /api/runs/open", "GET /api/plan?option=B", "GET /api/customers"],
    "farm@demo.local": ["GET /api/site/today", "GET /api/farm/supply", "GET /api/plan?option=C"],
    "hub@demo.local": ["GET /api/site/today", "GET /api/orders"],
    "buyer@demo.local": ["GET /api/orders", "GET /api/catalog", "POST /api/orders/new"],
    "driver@demo.local": ["GET /api/runs/mine"],
}


def call(base, method, path, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            payload = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        payload, status = e.read(), e.code
    return status, (time.perf_counter() - start) * 1000, payload


def person(base, email, until, results, lock):
    status, _, payload = call(base, "POST", "/api/auth/login", body={"email": email, "password": "greenlogistics"})
    if status != 200:
        with lock:
            results.setdefault("POST /api/auth/login", []).append((status, 0))
        return
    token = json.loads(payload)["token"]
    while time.time() < until:
        action = random.choice(PEOPLE[email])
        method, path = action.split(" ", 1)
        body = {"customer_id": "C001", "sku_id": "SKU_TOM", "boxes": random.randint(1, 20)} if method == "POST" else None
        status, ms, _ = call(base, method, path, token, body)
        with lock:
            results.setdefault(action.split("?")[0] if "plan" not in action else action, []).append((status, ms))
        time.sleep(random.uniform(0.05, 0.3))  # think time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--users", type=int, default=20)
    ap.add_argument("--seconds", type=int, default=30)
    ap.add_argument("--p95-ms", type=float, default=3000)
    args = ap.parse_args()

    results, lock = {}, threading.Lock()
    emails = list(PEOPLE)
    until = time.time() + args.seconds
    threads = [threading.Thread(target=person, args=(args.url, emails[i % len(emails)], until, results, lock)) for i in range(args.users)]
    started = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.time() - started

    total = sum(len(v) for v in results.values())
    errors = sum(1 for v in results.values() for s, _ in v if s >= 400)
    print(f"{args.users} people for {args.seconds}s: {total} requests, {total / elapsed:.1f} per second, {errors} errors\n")
    print(f"{'request':38} {'count':>6} {'p50 ms':>8} {'p95 ms':>8} {'max ms':>8}")
    slow = []
    for action, rows in sorted(results.items()):
        times = sorted(ms for _, ms in rows)
        p95 = times[min(len(times) - 1, int(len(times) * 0.95))]
        print(f"{action:38} {len(rows):>6} {statistics.median(times):>8.0f} {p95:>8.0f} {times[-1]:>8.0f}")
        if p95 > args.p95_ms:
            slow.append(action)
    if errors or slow:
        print(f"\nFAILED: {errors} errors; over {args.p95_ms:.0f} ms at p95: {', '.join(slow) or 'none'}")
        sys.exit(1)
    print("\nPASSED")


if __name__ == "__main__":
    main()
