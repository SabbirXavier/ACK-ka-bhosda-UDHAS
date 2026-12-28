#!/usr/bin/env python3
"""Push a single Market Brain moment summary to Firebase RTDB (server-side)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.firebase_sync import push_moment_summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync a moment summary to Firebase RTDB")
    parser.add_argument("--date", required=True, help="Trade date YYYY-MM-DD")
    parser.add_argument("--time", required=True, help="Moment key, e.g. 14:30")
    parser.add_argument("--payload-json", type=Path, default=None, help="Optional JSON file with payload")
    args = parser.parse_args()

    payload = {"trade_date": args.date, "moment": args.time}
    if args.payload_json and args.payload_json.exists():
        loaded = json.loads(args.payload_json.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            payload.update(loaded)

    result = push_moment_summary(args.date, args.time, payload)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
