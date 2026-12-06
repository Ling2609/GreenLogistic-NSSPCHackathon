"""Manage accounts from the command line.

    python -m db.users create --email ops@coop.my --name "Ops lead" --role dispatcher
    python -m db.users list
"""

import argparse
import getpass
import sys

from sqlalchemy import select

from . import models as m
from .auth import create_user
from .session import make_engine, make_sessionmaker, migrate


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Manage GreenLogistics accounts.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="Add an account")
    c.add_argument("--email", required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--role", required=True, choices=m.ROLES)
    c.add_argument("--farm-id")
    c.add_argument("--hub-id")
    c.add_argument("--customer-id")
    c.add_argument("--password", help="Leave out to be asked for it")
    sub.add_parser("list", help="List accounts")
    args = parser.parse_args(argv)

    migrate()
    Session = make_sessionmaker(make_engine())
    with Session() as session:
        if args.cmd == "list":
            for u in session.scalars(select(m.User).order_by(m.User.id)):
                print(f"{u.id:>3}  {u.email:<32} {u.role:<13} {'active' if u.active else 'disabled'}")
            return 0
        password = args.password or getpass.getpass("Password: ")
        try:
            u = create_user(session, email=args.email, name=args.name, role=args.role, password=password,
                            farm_id=args.farm_id, hub_id=args.hub_id, customer_id=args.customer_id)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        print(f"Created {u.email} ({u.role}).")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
