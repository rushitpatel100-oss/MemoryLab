"""Back up and migrate the configured local memory database without model calls."""
import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from database_schema import CURRENT_SCHEMA_VERSION
from memory_store import setup_database
from runtime_config import load_runtime_config


def backup_database(source: Path, destination: Path):
    if not source.is_file():
        raise ValueError("There is no existing database to back up.")
    # Exclusive creation: an existing backup is never overwritten.
    with destination.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as old, \
             closing(sqlite3.connect(destination)) as new:
            old.backup(new)
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", type=Path, help="New backup filename, before migration")
    args = parser.parse_args()
    try:
        config = load_runtime_config()
        if args.backup:
            backup_database(config.db_path, args.backup)
        setup_database(config.db_path)
        print(f"Database schema version {CURRENT_SCHEMA_VERSION} ready.")
        return 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        print("Migration could not complete:", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
