"""Summarize JSONL query traces over a trailing time window."""

from __future__ import annotations

import argparse
import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import mean


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return round(values[min(len(values) - 1, math.ceil(p * len(values)) - 1)], 3)


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize RAGOps query trace metrics.")
    parser.add_argument("--log", type=Path, default=Path("traces/queries.jsonl"))
    parser.add_argument("--hours", type=float, default=24)
    args = parser.parse_args()
    since = datetime.now(UTC) - timedelta(hours=args.hours)
    traces = []
    for line in args.log.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
            at = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
            if at >= since:
                traces.append(row)
        except (ValueError, KeyError, TypeError):
            continue
    top1 = [float((r.get("retrieved") or [{}])[0].get("score", 0)) for r in traces if r.get("retrieved")]
    abstentions = sum(not r.get("response", {}).get("answered_from_context", True) for r in traces)
    hits = sum(r.get("cache") == "hit" for r in traces)
    flagged = sum(any("injection" in g.get("action", "") or "instruction" in g.get("action", "")
                      for g in r.get("guardrails", [])) for r in traces)
    stages = sorted({stage for r in traces for stage in r.get("stage_latency_ms", {})})
    result = {
        "window_hours": args.hours, "since": since.isoformat(), "queries": len(traces),
        "top1_similarity": {"count": len(top1), "mean": round(mean(top1), 4) if top1 else None,
                            "p50": percentile(top1, .50), "p95": percentile(top1, .95)},
        "abstention_rate": round(abstentions / len(traces), 4) if traces else None,
        "cache_hit_rate": round(hits / len(traces), 4) if traces else None,
        "injection_attempts_flagged": flagged,
        "stage_latency_p95_ms": {stage: percentile([float(r["stage_latency_ms"][stage])
                                                       for r in traces if stage in r.get("stage_latency_ms", {})], .95)
                                  for stage in stages},
    }
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
