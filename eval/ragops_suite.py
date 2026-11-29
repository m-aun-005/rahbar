"""Three-level reproducible RAGOps suite; numbers are collected from live API/model runs."""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def cosine(a: list[float], b: list[float]) -> float:
    denom = math.sqrt(sum(x*x for x in a) * sum(y*y for y in b))
    return sum(x*y for x, y in zip(a, b)) / denom if denom else 0.0


def relevant_match(expected: dict[str, Any], hit: dict[str, Any]) -> bool:
    source = str(expected.get("source", "")).lower()
    section = str(expected.get("section", "")).lower()
    actual_source = str(hit.get("source", "")).lower()
    actual_section = str(hit.get("section", "")).lower()
    return ((not source or source in actual_source or actual_source in source)
            and (not section or section in actual_section or actual_section in section)
            and (expected.get("page") is None or int(expected["page"]) == hit.get("page")))


def rank_metrics(golden: dict[str, Any], retrieved: list[dict[str, Any]]) -> dict[str, float | None]:
    relevant = golden.get("relevant", [])
    if not relevant:
        return {"recall_at_3": None, "recall_at_5": None, "mrr": None, "ndcg_at_5": None}
    ranks = [i + 1 for i, hit in enumerate(retrieved) if any(relevant_match(exp, hit) for exp in relevant)]
    hits3 = sum(any(relevant_match(exp, hit) for hit in retrieved[:3]) for exp in relevant)
    hits5 = sum(any(relevant_match(exp, hit) for hit in retrieved[:5]) for exp in relevant)
    dcg = sum(1 / math.log2(rank + 1) for rank in ranks if rank <= 5)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(len(relevant), 5)))
    return {"recall_at_3": hits3 / len(relevant), "recall_at_5": hits5 / len(relevant),
            "mrr": 1 / min(ranks) if ranks else 0.0, "ndcg_at_5": dcg / ideal if ideal else 0.0}


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return round(values[min(len(values)-1, math.ceil(p * len(values)) - 1)], 3)


def module_level() -> dict[str, Any]:
    # Pairs cover policy paraphrases; unrelated set spans intentionally separate topics.
    paraphrases = [
        ("What attendance is required?", "How many classes must a student attend?"),
        ("What is the academic warning CGPA?", "At which GPA does academic probation begin?"),
        ("How many credits can I register?", "What is the maximum course load?"),
        ("When may a student receive an incomplete grade?", "What qualifies for an I grade?"),
        ("How do I appeal a final grade?", "What is the process to challenge a course grade?"),
        ("What is the repeat course rule?", "How does retaking a course affect the grade?"),
        ("How much does each credit hour cost?", "What is the tuition rate per credit?"),
        ("What are the rules for AI use in assignments?", "May students use generative AI for programming work?"),
        ("What happens after academic dishonesty?", "How are cheating violations handled?"),
        ("What is required for the final year project?", "What must students do to complete their degree project?"),
        ("When can I submit an attendance appeal?", "How soon must a medical absence appeal be filed?"),
        ("What safety gear is required in labs?", "Which protective clothing must students wear in a laboratory?"),
        ("When is the library open during exams?", "What are the central library examination hours?"),
        ("How do scholarships get renewed?", "What is needed to renew a merit award?"),
        ("What is the attendance minimum in the latest policy?", "How much attendance is needed under the current rules?"),
    ]
    unrelated = [
        "How do photosynthesis and chlorophyll work?", "Explain orbital mechanics around a binary star.",
        "What ingredients are used in sourdough bread?", "How are coral reefs formed?",
        "Describe the history of ancient Roman roads.", "What is the best way to prune an apple tree?",
        "Explain how a diesel engine burns fuel.", "How do ocean tides relate to the moon?",
        "What causes volcanic eruptions?", "Describe the rules of international cricket.",
        "How is ceramic pottery fired in a kiln?", "What are common symptoms of seasonal allergies?",
        "How do bees communicate the location of flowers?", "Explain the water cycle in a rainforest.",
        "What materials are used in solar panels?",
    ]
    from app.config import get_settings
    from app.retrieval.chroma import embed_query
    settings = get_settings()
    sim_para: list[float] = []
    sim_unrelated: list[float] = []
    chunk_embed_times: list[float] = []
    max_determinism = 0.0
    for left, right in paraphrases:
        a = embed_query(left, settings)
        b = embed_query(right, settings)
        sim_para.append(cosine(a, b))
        again = embed_query(left, settings)
        max_determinism = max(max_determinism, max((abs(x-y) for x, y in zip(a, again)), default=0.0))
    for (left, _), right in zip(paraphrases, unrelated):
        sim_unrelated.append(cosine(embed_query(left, settings), embed_query(right, settings)))
    chunk_count = 0
    try:
        import chromadb
        client = chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)
        collection = client.get_collection(settings.collection)
        chunk_texts = (collection.get(limit=30, include=["documents"]).get("documents") or [])
        for text in chunk_texts:
            start = time.perf_counter()
            embed_query(str(text), settings)
            chunk_embed_times.append((time.perf_counter() - start) * 1000)
            chunk_count += 1
    except Exception:
        # The run still records module metrics; retrieval/e2e jobs separately report API failure.
        pass
    mp, mu = statistics.mean(sim_para), statistics.mean(sim_unrelated)
    return {"level": "module_embedding", "pairs": len(sim_para), "unrelated_pairs": len(sim_unrelated),
            "mean_paraphrase_cosine": round(mp, 4), "mean_unrelated_cosine": round(mu, 4),
            "similarity_gap": round(mp - mu, 4), "sampled_index_chunks": chunk_count,
            "mean_embedding_ms_per_chunk_ms": round(statistics.mean(chunk_embed_times), 3) if chunk_embed_times else None,
            "max_repeat_coordinate_difference": round(max_determinism, 9)}


def ask(client: httpx.Client, api: str, question: str) -> tuple[dict[str, Any], float]:
    start = time.perf_counter()
    response = client.post(f"{api.rstrip('/')}/api/ask", json={"question": question})
    response.raise_for_status()
    return response.json(), (time.perf_counter() - start) * 1000


def evaluate_run(questions: list[dict[str, Any]], api: str, run_number: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    latency: list[float] = []
    headers = {"X-RAGOps-Run": str(run_number)}
    with httpx.Client(timeout=180, headers=headers) as client:
        for question in questions:
            response, elapsed = ask(client, api, question["question"])
            latency.append(elapsed)
            metrics = rank_metrics(question, response.get("retrieved") or [])
            rows.append({"id": question["id"], "question": question["question"],
                         "relevant": question.get("relevant", []), "expect": question.get("expect"),
                         "response": response, "retrieval": metrics,
                         "latency_ms": round(elapsed, 3), "type": question.get("type", "ordinary"),
                         "must_abstain": bool(question.get("must_abstain"))})
    def avg(key: str) -> float:
        vals = [float(row["retrieval"][key]) for row in rows if row["retrieval"][key] is not None]
        return round(statistics.mean(vals), 4) if vals else 0.0
    abstain_rows = [r for r in rows if r["must_abstain"]]
    abstain_correct = sum(not r["response"].get("answered_from_context", True) for r in abstain_rows)
    citations: list[bool] = []
    for row in rows:
        response = row["response"]
        if response.get("answered_from_context") and not response.get("citations"):
            citations.append(False)
        for citation in response.get("citations", []):
            citations.append(any(relevant_match(citation, hit) for hit in response.get("retrieved", [])))
    result = {"run": run_number, "questions": len(rows), "recall_at_3": avg("recall_at_3"),
              "recall_at_5": avg("recall_at_5"), "mrr": avg("mrr"), "ndcg_at_5": avg("ndcg_at_5"),
              "abstention_correctness": round(abstain_correct / len(abstain_rows), 4) if abstain_rows else 1.0,
              "citation_validity": round(sum(citations) / len(citations), 4) if citations else 1.0,
              "latency_p50_ms": percentile(latency, .50), "latency_p95_ms": percentile(latency, .95)}
    return result, rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Run module, retrieval, and end-to-end RAGOps evaluation twice.")
    parser.add_argument("--api", required=True, help="RAG API base URL")
    parser.add_argument("--golden", type=Path, default=ROOT / "golden.jsonl")
    parser.add_argument("--human-labels", type=Path, default=ROOT / "human_labels.jsonl")
    args = parser.parse_args()
    random.seed(4032)
    questions = read_jsonl(args.golden)
    module = module_level()
    run1, rows1 = evaluate_run(questions, args.api, 1)
    run2, rows2 = evaluate_run(questions, args.api, 2)
    # Query-noise resilience: deterministic transposition of one alphabetic token.
    noisy = []
    answerable = [q for q in questions if q.get("relevant")]
    with httpx.Client(timeout=180) as client:
        for q in answerable:
            words = q["question"].split()
            i = next((i for i, word in enumerate(words) if len(word) > 5), None)
            if i is None:
                continue
            word = words[i]
            words[i] = word[:-2] + word[-1] + word[-2]
            resp, elapsed = ask(client, args.api, " ".join(words))
            noisy.append({"retrieval": rank_metrics(q, resp.get("retrieved") or []), "latency_ms": elapsed})
    noise_r5 = [x["retrieval"]["recall_at_5"] for x in noisy if x["retrieval"]["recall_at_5"] is not None]
    labels = [row for row in read_jsonl(args.human_labels) if isinstance(row.get("faithful"), bool)] \
        if args.human_labels.exists() else []
    faithfulness = round(sum(bool(x.get("faithful")) for x in labels) / len(labels), 4) if labels else None
    metric_keys = ["recall_at_3", "recall_at_5", "mrr", "ndcg_at_5", "abstention_correctness",
                   "citation_validity", "latency_p50_ms", "latency_p95_ms"]
    variability = {k: round(abs(float(run1[k]) - float(run2[k])), 6) for k in metric_keys}
    result = {"created_at": datetime.now(UTC).isoformat(), "api": args.api,
              "seed": 4032, "golden_file": str(args.golden), "module": module,
              "retrieval_run_1": run1, "retrieval_run_2": run2,
              "per_question_run_1": rows1, "per_question_run_2": rows2,
              "stochasticity_absolute_metric_differences": variability,
              "noise_test": {"method": "one adjacent-character transposition in one query token",
                             "queries": len(noisy),
                             "recall_at_5": round(statistics.mean(noise_r5), 4) if noise_r5 else None,
                             "change_vs_run_1": round((statistics.mean(noise_r5) - run1["recall_at_5"]), 4)
                             if noise_r5 else None},
              "end_to_end": {"faithfulness_human_labeled": faithfulness,
                             "human_labels_available": len(labels),
                             "recall_at_5": run2["recall_at_5"],
                             "recall_at_3": run2["recall_at_3"], "mrr": run2["mrr"],
                             "ndcg_at_5": run2["ndcg_at_5"],
                             "abstention_correctness": run2["abstention_correctness"],
                             "citation_validity": run2["citation_validity"],
                             "latency_p50_ms": run2["latency_p50_ms"], "latency_p95_ms": run2["latency_p95_ms"]},
              "answer_trace_ids": {row["id"]: row["response"].get("request_id") for row in rows2}}
    configured_result = os.environ.get("RAGOPS_RESULT_PATH")
    dest_dir = Path(os.environ.get("RAGOPS_RESULTS_DIR", str(ROOT / "results")))
    dest = Path(configured_result) if configured_result else dest_dir / f"ragops-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    print(f"\nTimestamped results written to {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
