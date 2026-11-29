"""Compare simulated live queries with golden questions using the pinned embedder."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
# The application package lives under api/app in the repository.
sys.path.insert(0, str(ROOT.parent / "api"))

from app.config import get_settings  # noqa: E402
from app.retrieval.chroma import embed_query  # noqa: E402


def cos(a: list[float], b: list[float]) -> float:
    import math
    den = math.sqrt(sum(x*x for x in a) * sum(y*y for y in b))
    return sum(x*y for x, y in zip(a, b)) / den if den else 0.0


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description="Check live query coverage against the golden set.")
    parser.add_argument("--live", type=Path, default=ROOT / "live_queries.jsonl")
    parser.add_argument("--golden", type=Path, default=ROOT / "golden.jsonl")
    parser.add_argument("--config", type=Path, default=ROOT / "ragops-config.json")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    threshold_config = json.loads(args.config.read_text(encoding="utf-8"))["coverage"]
    threshold = float(threshold_config["similarity_threshold"])
    settings = get_settings()
    goldens = load_jsonl(args.golden)
    vectors = [embed_query(q["question"], settings) for q in goldens]
    uncovered: list[dict[str, Any]] = []
    scores = []
    for live in load_jsonl(args.live):
        vector = embed_query(live["question"], settings)
        sims = [cos(vector, g) for g in vectors]
        top = max(range(len(sims)), key=sims.__getitem__)
        score = sims[top]
        row = {"id": live["id"], "question": live["question"], "topic": live.get("topic", "unclassified"),
               "best_golden_id": goldens[top]["id"], "best_golden_question": goldens[top]["question"],
               "similarity": round(score, 4), "covered": score >= threshold}
        scores.append(row)
        if not row["covered"]:
            uncovered.append(row)
    groups: dict[str, list[str]] = defaultdict(list)
    for row in uncovered:
        groups[row["topic"]].append(row["question"])
    share = sum(r["covered"] for r in scores) / len(scores) if scores else 0.0
    result = {"created_at": datetime.now(UTC).isoformat(), "embed_model": settings.embed_model,
              "golden": str(args.golden), "live_queries": len(scores), "threshold": threshold,
              "covered_share": round(share, 4), "minimum_covered_share": threshold_config["minimum_covered_share"],
              "uncovered_count": len(uncovered), "uncovered_by_topic": dict(groups), "per_query": scores}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    if share < float(threshold_config["minimum_covered_share"]):
        print("COVERAGE BELOW THRESHOLD")
        return 1
    print("COVERAGE THRESHOLD PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
