#!/usr/bin/env python3
"""Publish a single speak.command message to NATS (demo)."""

from __future__ import annotations

import argparse
import json
import os
import sys

try:
    import nats
except ImportError:
    print("Install nats-py: pip install nats-py", file=sys.stderr)
    sys.exit(1)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("text", nargs="?", default="Hello from the speech bus.")
    parser.add_argument(
        "--url",
        default=os.environ.get("NATS_URL", "nats://127.0.0.1:4222"),
    )
    parser.add_argument(
        "--subject",
        default=os.environ.get("NATS_SPEAK_SUBJECT", "speak.command"),
    )
    args = parser.parse_args()

    payload = {
        "text": args.text,
        # Optional: ISO-8601 hold-until for pre-synth consumers
        # "speak_at": "2026-07-20T20:00:00+00:00",
        "voice": "default",
    }

    nc = await nats.connect(args.url)
    try:
        await nc.publish(args.subject, json.dumps(payload).encode("utf-8"))
        await nc.flush()
        print(f"Published to {args.subject!r} via {args.url}: {payload['text']!r}")
    finally:
        await nc.drain()


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
