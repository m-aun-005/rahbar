"""Durable JSONL traces for RAGOps debugging and evaluation."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4
from contextvars import ContextVar

prompt_used_context: ContextVar[str | None] = ContextVar("ragops_prompt_used", default=None)


def record_query(
    *, request_id: str, query: str, rewritten_query: str | None, passages: list[Any],
    response: Any, settings: Any, filters: dict[str, Any], stages_ms: dict[str, float],
    cache: str, guardrails: list[dict[str, str]],
    collection_version: str | None = None,
    cached_from_trace_id: str | None = None,
) -> dict[str, Any]:
    """Write the same self-contained record to stdout and the mounted trace volume."""
    from .providers.llm.ollama import SYSTEM_PROMPT, build_augmented_prompt

    prompt = (prompt_used_context.get() or (SYSTEM_PROMPT + "\n\n" + build_augmented_prompt(query, passages))) \
        if cache != "hit" else ""
    trace = {
        "trace_id": request_id or uuid4().hex,
        "timestamp": datetime.now(UTC).isoformat(),
        "query": query,
        "rewritten_query": rewritten_query,
        "embedding_model": settings.embed_model,
        "embedding_model_version": settings.embed_model_version,
        "collection": settings.collection,
        "collection_version": collection_version or os.environ.get("COLLECTION_VERSION", settings.collection),
        "retrieved": [
            {"chunk_id": p.chunk_id, "document_id": p.document_id or p.source,
             "document_version": p.doc_version,
             "source": p.source, "section": p.section, "page": p.page, "score": p.score}
            for p in passages
        ],
        "filters": filters,
        "reranked_order": [p.chunk_id for p in passages],
        "prompt": prompt,
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest() if prompt else None,
        "model": settings.llm_model,
        "parameters": {"temperature": settings.temperature, "top_k": settings.top_k},
        "response": response.model_dump(mode="json"),
        "citations": [c.model_dump(mode="json") for c in response.citations],
        "guardrails": guardrails,
        "stage_latency_ms": stages_ms,
        "cache": cache,
        "cached_from_trace_id": cached_from_trace_id,
        "total_latency_ms": round(stages_ms.get("total", sum(stages_ms.values())), 3),
    }
    line = json.dumps(trace, ensure_ascii=False, separators=(",", ":"))
    print(line, file=sys.stdout, flush=True)
    trace_dir = Path(os.environ.get("TRACE_DIR", "/var/log/rahbar/traces"))
    try:
        trace_dir.mkdir(parents=True, exist_ok=True)
        with (trace_dir / "queries.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
    except OSError:
        # stdout remains the cluster-native durable/log-aggregator path.
        pass
    return trace
