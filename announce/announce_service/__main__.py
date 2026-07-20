from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .announcer import QuarterlyAnnouncer
from .config import Settings


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stdout,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Quarterly solar announcement service")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single announcement immediately (for testing), then exit",
    )
    args = parser.parse_args()

    configure_logging()
    settings = Settings.from_env()
    schema_path = Path(__file__).resolve().parent.parent / "schema.sql"
    announcer = QuarterlyAnnouncer(settings, schema_path)
    if args.once:
        announcer.setup()
        announcer.announce_once()
        announcer.db.close()
        return
    announcer.run()


if __name__ == "__main__":
    main()