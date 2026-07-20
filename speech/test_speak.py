#!/usr/bin/env python3
"""Publish a test message to the speech queue."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

import nats


async def main() -> None:
    parser = argparse.ArgumentParser(description="Publish to speak.command")
    parser.add_argument("text", nargs="?", default="Hello from test_speak.")
    parser.add_argument("--voice", default=None, help="Coqui stock speaker name (optional)")
    parser.add_argument("--source", default="test_speak", help="Publisher source label")
    parser.add_argument(
        "--url",
        default=os.environ.get("NATS_URL", "nats://127.0.0.1:4222"),
        help="NATS URL (default nats://127.0.0.1:4222)",
    )
    parser.add_argument("--host", default=None, help="Deprecated: use --url")
    parser.add_argument("--port", type=int, default=4222, help="Deprecated with --host")
    parser.add_argument("--subject", default="speak.command")
    args = parser.parse_args()

    payload = {"text": args.text, "source": args.source}
    if args.voice:
        payload["voice"] = args.voice

    url = args.url
    if args.host:
        url = f"nats://{args.host}:{args.port}"

    nc = await nats.connect(url)
    try:
        await nc.publish(args.subject, json.dumps(payload).encode())
        await nc.flush()
        print(f"Published to {args.subject} via {url}: {payload}")
    finally:
        await nc.close()


if __name__ == "__main__":
    asyncio.run(main())
