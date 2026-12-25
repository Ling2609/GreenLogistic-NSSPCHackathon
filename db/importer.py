"""Command line import: python -m db.importer path/to/workbook.xlsx"""

import argparse
import os
import sys

from engine.data import DataError, load_dataset
from .session import make_engine, make_sessionmaker, migrate
from .store import import_dataset

SAMPLE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "sample")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Load a competition workbook (or the sample data) into the database.")
    parser.add_argument("workbook", nargs="?", help="Path to the .xlsx workbook. Leave out to load the sample data.")
    args = parser.parse_args(argv)
    if args.workbook and not os.path.exists(args.workbook):
        print(f"No file at {args.workbook}.", file=sys.stderr)
        return 1
    try:
        data = load_dataset(args.workbook, SAMPLE_DIR)
    except DataError as e:
        print(f"Can't import: {e}", file=sys.stderr)
        return 1
    migrate()
    Session = make_sessionmaker(make_engine())
    with Session() as session:
        try:
            counts = import_dataset(session, data, os.path.basename(args.workbook) if args.workbook else "sample data")
        except DataError as e:
            print(f"Can't import: {e}", file=sys.stderr)
            return 1
    print("Imported:", ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
