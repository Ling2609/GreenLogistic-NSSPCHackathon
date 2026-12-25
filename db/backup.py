"""The whole database as one file, and back. It works the same on SQLite and PostgreSQL, so it also moves the app
from one host to another. Sign-ins are left out; password hashes are in it, so the file has to be kept private."""

from __future__ import annotations

import gzip
import json
import zlib
from datetime import date, datetime

from sqlalchemy import Date, DateTime, delete, func, insert, select, text
from sqlalchemy.orm import Session

from . import models as m

FORMAT = "greenlogistics-backup"
SKIP = {"auth_tokens"}
MAX_UNPACKED = 100 * 1024 * 1024
LAST_KEY = "last_backup_at"


class BackupError(ValueError):
    pass


def _tables():
    return [t for t in m.Base.metadata.sorted_tables if t.name not in SKIP]


def _version(session: Session) -> str:
    return session.execute(text("select version_num from alembic_version")).scalar_one()


def save(session: Session) -> bytes:
    now = m.utcnow()
    session.merge(m.Setting(key=LAST_KEY, value=now.isoformat()))
    session.commit()
    tables = {t.name: [{k: v.isoformat() if isinstance(v, (date, datetime)) else v for k, v in row._mapping.items()}
                       for row in session.execute(select(t))] for t in _tables()}
    out = {"format": FORMAT, "version": _version(session), "made_at": now.isoformat(), "tables": tables}
    return gzip.compress(json.dumps(out, ensure_ascii=False).encode())


def read(content: bytes) -> dict:
    """Unpack and check a backup file without touching the database."""
    try:
        unpack = zlib.decompressobj(31)
        raw = unpack.decompress(content, MAX_UNPACKED)
        if unpack.unconsumed_tail:
            raise BackupError("This backup is too big to restore here.")
        if not unpack.eof:
            raise BackupError("This backup file is cut off. Download it again.")
        data = json.loads(raw)
        good = data["format"] == FORMAT and isinstance(data["tables"], dict) and str(data["version"]).isdecimal()
        if good:
            datetime.fromisoformat(data["made_at"])
            for t in _tables():
                rows = data["tables"].get(t.name)
                if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                    raise BackupError(f"This backup is damaged: its list of {t.name.replace('_', ' ')} is missing. Use another one.")
    except BackupError:
        raise
    except (zlib.error, ValueError, KeyError, TypeError, RecursionError):
        good = False
    if not good:
        raise BackupError("This isn't a GreenLogistics backup file.")
    return data


def _value(column, v):
    if isinstance(v, str) and isinstance(column.type, DateTime):
        return m.aware(datetime.fromisoformat(v))
    if isinstance(v, str) and isinstance(column.type, Date):
        return date.fromisoformat(v)
    return v


def restore(session: Session, data: dict, demo_allowed: bool = True) -> dict:
    """Replace everything with the backup's content, in one transaction: it all works or nothing changes."""
    if int(data["version"]) > int(_version(session)):
        raise BackupError("This backup was made by a newer version of GreenLogistics. Update this one first.")
    users = data["tables"].get("users") or []
    if not any(u.get("role") == "dispatcher" and u.get("active")
               and (demo_allowed or not str(u.get("email")).endswith("@demo.local")) for u in users):
        raise BackupError("This backup has no dispatcher account that could sign in, so nobody could use it.")
    try:
        for t in reversed(m.Base.metadata.sorted_tables):
            session.execute(delete(t))
        counts = {}
        for t in _tables():
            rows = [{c.name: _value(c, r[c.name]) for c in t.columns if c.name in r} for r in data["tables"].get(t.name, [])]
            if rows:
                session.execute(insert(t), rows)
            counts[t.name] = len(rows)
            if session.get_bind().dialect.name == "postgresql" and rows and t.primary_key.columns.keys() == ["id"]:
                top = session.scalar(select(func.max(t.c.id)))
                session.execute(text("select setval(pg_get_serial_sequence(:t, 'id'), :n)"), {"t": t.name, "n": top})
        session.commit()
        return counts
    except Exception as e:
        session.rollback()
        raise BackupError(f"This backup couldn't be restored ({type(e).__name__}), so nothing was changed.") from e
