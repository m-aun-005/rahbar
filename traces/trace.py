"""Inspect and reconstruct one RAHBAR JSONL trace."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Print a trace and its exact recorded prompt.")
    parser.add_argument("trace_id", help="trace ID or golden question ID such as q01")
    parser.add_argument("--log", type=Path, default=Path("/var/log/rahbar/traces/queries.jsonl"))
    args = parser.parse_args()
    if not args.log.exists():
        raise SystemExit(f"trace log not found: {args.log}")
    rows = []
    for line in args.log.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    row = next((item for item in rows if item.get("trace_id") == args.trace_id), None)
    if row is None and re.fullmatch(r"q\d+", args.trace_id):
        golden_path = Path(__file__).resolve().parents[1] / "eval" / "golden.jsonl"
        if golden_path.exists():
            questions = [
                json.loads(line)
                for line in golden_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            question = next((item for item in questions if item.get("id") == args.trace_id), None)
            if question:
                candidates = [item for item in rows if item.get("query") == question.get("question")]
                if candidates:
                    row = max(candidates, key=lambda item: item.get("timestamp", ""))
                    print(f"Resolved {args.trace_id} to latest trace {row.get('trace_id')}.")
    if row:
        print(json.dumps(row, indent=2, ensure_ascii=False))
        source_id = row.get("cached_from_trace_id")
        source = next((item for item in rows if item.get("trace_id") == source_id), None) if source_id else row
        print("\n===== EXACT PROMPT THAT GENERATED THIS ANSWER =====\n")
        print(source.get("prompt", "<original prompt trace not present in this log>") if source else
              f"Original generating trace {source_id} is not present in this log.")
        return 0
    raise SystemExit(f"trace id not found: {args.trace_id}")


if __name__ == "__main__":
    raise SystemExit(main())
