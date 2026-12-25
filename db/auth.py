"""Passwords, sign-in tokens and users. Standard library only (scrypt, secrets)."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import models as m

TOKEN_DAYS = 7
_N, _R, _P = 2 ** 14, 8, 1


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        test = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(test.hex(), digest)
    except (ValueError, TypeError):
        return False


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


LINKS = {"farm_manager": ("farm_id", m.Farm, "farm"), "hub_operator": ("hub_id", m.Hub, "hub"), "buyer": ("customer_id", m.Customer, "customer")}


def link(session: Session, user: m.User, role: str, **ids) -> None:
    """Give an account its role and the one farm, hub or customer that goes with it."""
    if role not in m.ROLES:
        raise ValueError(f"Role must be one of {', '.join(m.ROLES)}.")
    user.role = role
    user.farm_id = user.hub_id = user.customer_id = None
    if role in LINKS:
        column, model, word = LINKS[role]
        place = (ids.get(column) or "").strip().upper()
        if place:
            if session.get(model, place) is None:
                raise ValueError(f"There's no {word} {place}.")
            setattr(user, column, place)


def create_user(session: Session, *, email: str, name: str, role: str, password: str,
                farm_id: str | None = None, hub_id: str | None = None, customer_id: str | None = None) -> m.User:
    if len(password) < 8:
        raise ValueError("Passwords need at least 8 characters.")
    email = email.strip().lower()
    if session.scalar(select(m.User).where(m.User.email == email)):
        raise ValueError(f"There's already an account for {email}.")
    user = m.User(email=email, name=name.strip(), password_hash=hash_password(password))
    link(session, user, role, farm_id=farm_id, hub_id=hub_id, customer_id=customer_id)
    session.add(user)
    session.commit()
    return user


def sign_in(session: Session, email: str, password: str) -> tuple[str, m.User] | None:
    user = session.scalar(select(m.User).where(m.User.email == email.strip().lower()))
    if not user or not user.active or not verify_password(password, user.password_hash):
        return None
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    session.execute(delete(m.AuthToken).where(m.AuthToken.expires_at < now))
    session.add(m.AuthToken(token_hash=_hash_token(token), user_id=user.id, expires_at=now + timedelta(days=TOKEN_DAYS)))
    session.commit()
    return token, user


def user_for_token(session: Session, token: str) -> m.User | None:
    row = session.get(m.AuthToken, _hash_token(token))
    if not row or _aware(row.expires_at) < datetime.now(timezone.utc):
        return None
    user = session.get(m.User, row.user_id)
    return user if user and user.active else None


def sign_out(session: Session, token: str) -> None:
    session.execute(delete(m.AuthToken).where(m.AuthToken.token_hash == _hash_token(token)))
    session.commit()


def public(user: m.User) -> dict:
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role, "farm_id": user.farm_id,
            "hub_id": user.hub_id, "customer_id": user.customer_id, "active": user.active}


DEMO_PASSWORD = "greenlogistics"
DEMO_USERS = [
    dict(email="dispatcher@demo.local", name="Dispatch planner", role="dispatcher"),
    dict(email="farm@demo.local", name="Cameron farm manager", role="farm_manager", farm_id="F_CH01"),
    dict(email="hub@demo.local", name="Cameron hub operator", role="hub_operator", hub_id="H_CH"),
    dict(email="buyer@demo.local", name="Demo buyer", role="buyer", customer_id="C001"),
    dict(email="driver@demo.local", name="Driver", role="driver"),
]


def has_dispatcher(session: Session) -> bool:
    return session.scalar(select(m.User).where(m.User.role == "dispatcher", m.User.active.is_(True)).limit(1)) is not None


def turn_off_demo_users(session: Session) -> int:
    """Demo accounts share a published password, so once they're switched off they must stop working for good."""
    users = session.scalars(select(m.User).where(m.User.email.like("%@demo.local"), m.User.active.is_(True))).all()
    for u in users:
        u.active = False
        session.execute(delete(m.AuthToken).where(m.AuthToken.user_id == u.id))
    session.commit()
    return len(users)


def ensure_demo_users(session: Session) -> bool:
    """On an empty users table, add one demo account per role (password: greenlogistics)."""
    if session.scalar(select(m.User).limit(1)):
        return False
    created = {u["role"]: create_user(session, password=DEMO_PASSWORD, **u) for u in DEMO_USERS}
    # A small demo fleet so dispatching has trucks to hand out
    types = {v.vehicle_type_id for v in session.scalars(select(m.VehicleType))}
    demo_fleet = [("VAN 101", "VAN_AMB", None), ("VAN 102", "VAN_AMB", None), ("LRY 201", "LORRY_AMB", None),
                  ("RFR 301", "REEFER_TRK", created["driver"].id), ("RFR 302", "REEFER_TRK", None)]
    for plate, vtype, driver in demo_fleet:
        if vtype in types and not session.get(m.Truck, plate):
            session.add(m.Truck(truck_id=plate, vehicle_type_id=vtype, driver_id=driver, base="F_CH01"))
    session.commit()
    return True
