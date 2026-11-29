"""Compare measured candidate results against baseline and ConfigMap thresholds."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def compare(baseline: dict[str, Any], candidate: dict[str, Any], config: dict[str, Any]) -> list[str]:
    limits = config["release_gate"]
    b = baseline.get("end_to_end", baseline.get("retrieval_run_2", baseline))
    c = candidate.get("end_to_end", candidate.get("retrieval_run_2", candidate))
    failures = []
    drop = float(b.get("recall_at_5", 0)) - float(c.get("recall_at_5", 0))
    if drop > float(limits["max_recall_at_5_drop"]):
        failures.append(f"recall@5 dropped {drop:.4f}; allowed {limits['max_recall_at_5_drop']:.4f}")
    faithfulness = c.get("faithfulness_human_labeled")
    if faithfulness is None or int(c.get("human_labels_available", 0)) < 8:
        failures.append("human faithfulness requires at least 8 reviewed labels in the candidate results")
    elif float(faithfulness) < float(limits["minimum_human_faithfulness"]):
        failures.append(f"human faithfulness {faithfulness:.4f} is below {limits['minimum_human_faithfulness']:.4f}")
    p95 = c.get("latency_p95_ms")
    if p95 is None or float(p95) > float(limits["maximum_latency_p95_ms"]):
        failures.append(f"p95 latency {p95} ms exceeds configured {limits['maximum_latency_p95_ms']} ms")
    if limits.get("abstention_correctness_must_not_drop") and float(c.get("abstention_correctness", 0)) < float(b.get("abstention_correctness", 0)):
        failures.append("abstention correctness fell below the baseline")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply the RAGOps release gate to measured JSON results.")
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("ragops-config.json"))
    args = parser.parse_args()
    failures = compare(read(args.baseline), read(args.candidate), read(args.config))
    print(json.dumps({"decision": "REJECT" if failures else "RELEASE", "failures": failures,
                      "baseline": str(args.baseline), "candidate": str(args.candidate),
                      "thresholds": read(args.config)["release_gate"]}, indent=2))
    if failures:
        print("RELEASE GATE FAILED")
        return 1
    print("RELEASE GATE PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
