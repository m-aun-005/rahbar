"""Stage 5: Store. The only code in the whole system that writes to Chroma."""

from __future__ import annotations

import os
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
import redis

from .config import IndexerSettings
from .models import Chunk


def get_client(settings: IndexerSettings) -> Any:
    import chromadb  # the thin client, from chromadb-client in requirements.txt
    from chromadb.config import Settings as ChromaSettings

    return chromadb.HttpClient(
        host=settings.chroma_host,
        port=settings.chroma_port,
        settings=ChromaSettings(anonymized_telemetry=False),
    )


def invalidate_cache(settings: IndexerSettings) -> None:
    """Invalidates the semantic cache upon successful re-indexing to prevent serving stale answers."""
    try:
        redis_host = os.environ.get("REDIS_HOST", "redis")
        redis_port = int(os.environ.get("REDIS_PORT", "6379"))
        r = redis.Redis(host=redis_host, port=redis_port, socket_timeout=2.0)
        r.flushdb()
    except Exception:
        pass


def _collection(settings: IndexerSettings, create: bool = False) -> Any | None:
    client = get_client(settings)
    try:
        return client.get_collection(settings.collection)
    except Exception:
        if not create:
            return None
        return client.create_collection(
            name=settings.collection,
            metadata={"hnsw:space": "cosine", "embed_model": settings.embed_model,
                      "embed_model_version": settings.embed_model_version or settings.embed_model},
        )


def changed_chunks(chunks: list[Chunk], settings: IndexerSettings) -> list[Chunk]:
    """Return only new/changed documents so unchanged documents incur zero embeddings."""
    collection = _collection(settings)
    if collection is None:
        return chunks
    if not chunks:
        return []
    metadata = collection.metadata or {}
    model = metadata.get("embed_model")
    if model and model != settings.embed_model:
        raise ValueError(f"embedding model mismatch: collection={model}, configured={settings.embed_model}")
    model_version = metadata.get("embed_model_version")
    expected_version = settings.embed_model_version or settings.embed_model
    if model_version and model_version != expected_version:
        raise ValueError(f"embedding model version mismatch: collection={model_version}, configured={expected_version}")
    existing = collection.get(include=["metadatas"])
    by_doc: dict[str, set[tuple[str, str, bool]]] = {}
    for meta in existing.get("metadatas") or []:
        meta = meta or {}
        doc_id = str(meta.get("document_id", ""))
        if doc_id:
            by_doc.setdefault(doc_id, set()).add((str(meta.get("content_hash", "")),
                                                   str(meta.get("doc_version", "")),
                                                   bool(meta.get("superseded", False))))
    desired: dict[str, set[tuple[str, str, bool]]] = {}
    for chunk in chunks:
        desired.setdefault(chunk.document_id or chunk.source.rsplit(".", 1)[0], set()).add(
            (chunk.content_hash, chunk.doc_version, chunk.superseded))
    changed_ids = {doc_id for doc_id, hashes in desired.items() if by_doc.get(doc_id) != hashes}
    return [c for c in chunks if (c.document_id or c.source.rsplit(".", 1)[0]) in changed_ids]


def store(chunks: list[Chunk], vectors: list[list[float]], settings: IndexerSettings) -> int:
    """Write every chunk with its vector and metadata, and record the embedding model

    and vector dimension in the collection metadata (section 4.4). Return the count.
    """
    collection = _collection(settings, create=True)
    assert collection is not None
    dimension = len(vectors[0]) if vectors else int((collection.metadata or {}).get("dimension", 768))
    meta = collection.metadata or {}
    if meta.get("embed_model") not in (None, settings.embed_model):
        raise ValueError(f"embedding model mismatch: collection={meta.get('embed_model')}, configured={settings.embed_model}")
    if meta.get("dimension") not in (None, dimension):
        raise ValueError(f"embedding dimension mismatch: collection={meta.get('dimension')}, new={dimension}")

    if len(chunks) != len(vectors):
        raise ValueError("each changed chunk must have exactly one embedding")
    # Replace only changed documents. Stable IDs make retries idempotent.
    by_doc: dict[str, list[tuple[Chunk, list[float]]]] = {}
    for chunk, vector in zip(chunks, vectors):
        by_doc.setdefault(chunk.document_id or chunk.source.rsplit(".", 1)[0], []).append((chunk, vector))
    for doc_id, group in by_doc.items():
        collection.delete(where={"document_id": doc_id})
        # Remove pre-RAGOps records that predate document_id metadata.
        for source in {chunk.source for chunk, _ in group}:
            try:
                collection.delete(where={"source": source})
            except Exception:
                pass
        for offset in range(0, len(group), 100):
            batch = group[offset:offset + 100]
            collection.upsert(ids=[c.id for c, _ in batch], documents=[c.text for c, _ in batch],
                              embeddings=[vector for _, vector in batch],
                              metadatas=[c.metadata() for c, _ in batch])

    # Explicit tombstones keep absence distinct from a partial/batch ingestion.
    tombstones = Path(settings.corpus_dir) / "deletions.json"
    deleted_ids: list[str] = []
    if tombstones.exists():
        try:
            deleted_ids = [str(v) for v in json.loads(tombstones.read_text(encoding="utf-8"))]
            for doc_id in deleted_ids:
                collection.delete(where={"document_id": doc_id})
            tombstones.unlink()
        except (ValueError, OSError):
            pass

    try:
        collection.modify(metadata={**meta, "embed_model": settings.embed_model,
                                   "embed_model_version": settings.embed_model_version or settings.embed_model,
                                   "dimension": dimension,
                                   "index_version": datetime.now(UTC).isoformat()})
    except Exception:
        pass

    # Invalidate semantic cache so new index is served immediately
    if chunks or deleted_ids:
        invalidate_cache(settings)

    return int(collection.count())
