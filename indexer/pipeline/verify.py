"""RAGOps ingestion verification: quality, completeness, recency and uniqueness."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _front_matter(path: Path) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    if not text.startswith("---"):
        return {}
    fields: dict[str, str] = {}
    for line in text.splitlines()[1:]:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip()] = value.strip().strip("\"'")
    return fields


def _read_text(path: Path) -> tuple[str, int]:
    if path.suffix.lower() in {".pdf", ".html", ".htm"}:
        try:
            from .extract import extract
            document = extract(str(path), "unknown", False)
            return "\n".join(page.text for page in document.pages), len(document.pages)
        except Exception:
            return "", 0
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        if text.startswith("---"):
            parts = text.split("---", 2)
            if len(parts) == 3:
                text = parts[2]
        return text, 1
    except OSError:
        return "", 0


def _normalized(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{3,}", text.lower())}


def _document_vectors(records: list[dict[str, Any]], exact_duplicate_indices: set[int], cache_root: Path) -> tuple[dict[int, list[float]], int, int]:
    """Embed distinct document text with the configured model and cache vectors by content hash."""
    from .config import get_settings
    from .embed import embed

    settings = get_settings()
    model_version = settings.embed_model_version or settings.embed_model
    cache_path = cache_root / ".verification-embeddings.json"
    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    vectors: dict[int, list[float]] = {}
    missing_by_hash: dict[str, str] = {}
    for i, rec in enumerate(records):
        if i in exact_duplicate_indices:
            continue
        key = f"{model_version}:{rec['sha256']}"
        cached = cache.get(key)
        if isinstance(cached, list) and cached:
            vectors[i] = [float(value) for value in cached]
        else:
            missing_by_hash.setdefault(rec["sha256"], rec["_text"])
    if missing_by_hash:
        texts = [text[:12000] for text in missing_by_hash.values()]
        computed = embed(texts, settings)
        for digest, vector in zip(missing_by_hash, computed):
            cache[f"{model_version}:{digest}"] = vector
        for i, rec in enumerate(records):
            if i in exact_duplicate_indices:
                continue
            if rec["sha256"] in missing_by_hash:
                vectors[i] = cache[f"{model_version}:{rec['sha256']}"]
        tmp_path = cache_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(cache), encoding="utf-8")
        tmp_path.replace(cache_path)
    embedded = len(missing_by_hash)
    cached_count = len(vectors) - embedded
    return vectors, embedded, cached_count


def _cosine(left: list[float], right: list[float]) -> float:
    import math
    denominator = math.sqrt(sum(x*x for x in left) * sum(y*y for y in right))
    return sum(x*y for x, y in zip(left, right)) / denominator if denominator else 0.0


def _word_shingles(text: str, size: int = 5) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {tuple(words[i:i + size]) for i in range(max(0, len(words) - size + 1))}


def _shingle_similarity(left: str, right: str) -> float:
    left_shingles = _word_shingles(left)
    right_shingles = _word_shingles(right)
    union = left_shingles | right_shingles
    return len(left_shingles & right_shingles) / len(union) if union else 0.0


def verify_corpus(root: Path, *, report_dir: Path | None = None,
                  work_dir: Path | None = None) -> dict[str, Any]:
    """Verify corpus files, keeping mutable verification state in ``work_dir``.

    A CI image may expose its corpus from a read-only filesystem.  Quarantine
    files, the embedding cache, and reports must then be written to a separate
    writable directory; the default preserves the normal corpus-volume layout.
    """
    root = root.resolve()
    mutable_root = (work_dir or root).resolve()
    mutable_root.mkdir(parents=True, exist_ok=True)
    quarantine = mutable_root / "quarantine"
    quarantine.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in root.iterdir() if p.is_file()
                   and not p.name.lower().startswith("readme")
                   and p.suffix.lower() in {".pdf", ".md", ".txt", ".html", ".htm"})
    index_path = root / "_index.json"
    indexed = {}
    if index_path.exists():
        try:
            indexed = {e["file"]: e for e in json.loads(index_path.read_text(encoding="utf-8"))}
        except (ValueError, KeyError, TypeError):
            indexed = {}

    records: list[dict[str, Any]] = []
    hashes: dict[str, list[int]] = defaultdict(list)
    for path in files:
        text, actual_pages = _read_text(path)
        fm = _front_matter(path)
        entry = indexed.get(path.name, {})
        title = fm.get("title") or entry.get("name")
        version = fm.get("doc_version") or entry.get("doc_version")
        published = fm.get("date") or fm.get("published") or version
        source = fm.get("source") or entry.get("url")
        page_count = int(fm.get("page_count") or entry.get("pages") or 0)
        explicit_truncated = fm.get("truncated", "false").lower() == "true"
        # Page counts describe PDF pages. An HTML source is one fetched page even
        # when its website presents sections or tables as multiple content pages.
        page_count_mismatch = bool(path.suffix.lower() == ".pdf" and page_count
                                   and actual_pages and page_count != actual_pages)
        compact = re.sub(r"\s+", "", text)
        alpha = sum(c.isalpha() for c in text)
        printable = sum(c.isprintable() for c in text)
        quality_fail = (len(compact) < 40 or alpha / max(1, len(compact)) < .45
                        or printable / max(1, len(text)) < .90 or explicit_truncated or page_count_mismatch)
        completeness_missing = [name for name, value in {
            "source": source, "title": title, "date/version": published,
            "page_count": page_count,
        }.items() if not value]
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        idx = len(records)
        hashes[digest].append(idx)
        records.append({
            "file": path.name, "document_id": path.stem,
            "logical_document_id": fm.get("document_id") or entry.get("document_id") or path.stem,
            "title": title, "version": str(version or "unknown"), "date": str(published or ""),
            "page_count": page_count, "sha256": digest, "text_chars": len(text),
            "superseded": str(fm.get("superseded", str(entry.get("superseded", False)))).lower() == "true",
            "checks": {
                "quality": {"passed": not quality_fail,
                            "reason": "extracted text is readable and non-empty" if not quality_fail
                            else (f"declared page count {page_count} differs from extracted {actual_pages}"
                                  if page_count_mismatch else
                                  "empty, garbled, unreadable, or explicitly truncated extraction")},
                "completeness": {"passed": not completeness_missing,
                                 "reason": "required metadata present" if not completeness_missing
                                 else "missing: " + ", ".join(completeness_missing)},
                "recency": {"passed": True, "reason": "latest version or no newer version found"},
                "uniqueness": {"passed": True, "reason": "no duplicate detected"},
            },
            "_path": str(path), "_text": text,
        })

    # Compare versions per logical document. Superseded sources remain in the lake,
    # explicitly marked for rollback, but are excluded from default retrieval.
    versions: dict[str, list[int]] = defaultdict(list)
    for i, rec in enumerate(records):
        fm = _front_matter(root / rec["file"])
        doc_id = rec["logical_document_id"]
        versions[doc_id].append(i)
    active_versions_path = root / "active_versions.json"
    try:
        active_versions = json.loads(active_versions_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        active_versions = {}
    for logical_id, indices in versions.items():
        if len(indices) < 2 and logical_id not in active_versions:
            if records[indices[0]]["superseded"]:
                records[indices[0]]["checks"]["recency"] = {
                    "passed": True, "reason": "marked superseded in source manifest; retained for rollback"}
            continue
        selected_version = active_versions.get(logical_id)
        newest = next((i for i in indices if records[i]["version"] == selected_version), None)
        if newest is None:
            newest = max(indices, key=lambda i: (records[i]["version"], records[i]["date"]))
        for i in indices:
            if i != newest:
                records[i]["checks"]["recency"] = {
                    "passed": True, "reason": f"superseded by {records[newest]['file']}; retain archived for rollback"}
                records[i]["superseded"] = True
            else:
                records[i]["superseded"] = False

    for dup_indices in hashes.values():
        if len(dup_indices) > 1:
            # Keep the first item; quarantine subsequent exact copies.
            for i in dup_indices[1:]:
                records[i]["checks"]["uniqueness"] = {
                    "passed": False, "reason": f"exact SHA-256 duplicate of {records[dup_indices[0]]['file']}"}
    exact_duplicate_indices = {i for indices in hashes.values() for i in indices[1:]}
    doc_vectors, embedded_docs, cached_doc_vectors = _document_vectors(records, exact_duplicate_indices, mutable_root)
    for i, rec in enumerate(records):
        if not rec["checks"]["uniqueness"]["passed"]:
            continue
        vector = doc_vectors.get(i)
        if not vector:
            continue
        for j in range(i):
            other = doc_vectors.get(j)
            if other:
                sim = _cosine(vector, other)
                overlap = _shingle_similarity(rec["_text"], records[j]["_text"])
                # Embedding similarity alone confuses shared topic/site boilerplate
                # with duplicates. Require substantial shared 5-word passages too.
                if sim >= 0.88 and overlap >= 0.35:
                    rec["checks"]["uniqueness"] = {
                        "passed": False, "reason": (f"near-duplicate of {records[j]['file']} "
                        f"(embedding cosine {sim:.3f} >= 0.880; 5-word overlap {overlap:.3f} >= 0.350)")}
                    break

    for rec in records:
        failed = [key for key, check in rec["checks"].items() if not check["passed"]]
        rec["status"] = "quarantined" if failed else "verified"
        rec["failed_checks"] = failed
        if not failed and rec.get("superseded"):
            src = Path(rec["_path"])
            archive = mutable_root / "archive" / str(rec["logical_document_id"]) / rec["version"]
            archive.mkdir(parents=True, exist_ok=True)
            archived = archive / src.name
            if not archived.exists():
                shutil.copy2(src, archived)
            rec["archive_path"] = str(archived)
        if failed:
            src = Path(rec.pop("_path"))
            rec.pop("_text", None)
            dest = quarantine / src.name
            if dest.exists():
                dest = quarantine / f"{src.stem}-{rec['sha256'][:8]}{src.suffix}"
            if src.exists():
                try:
                    shutil.move(str(src), str(dest))
                except OSError:
                    # Read-only image layers may not support rename across the
                    # container's writable layer. Keep the source untouched,
                    # but preserve a quarantine copy and exclude it downstream.
                    shutil.copy2(src, dest)
            rec["quarantine_path"] = str(dest)
        else:
            rec.pop("_path", None)
            rec.pop("_text", None)

    output = report_dir or (mutable_root / "reports")
    output.mkdir(parents=True, exist_ok=True)
    report = {"run_id": datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"), "corpus": str(root),
              "documents": records,
              "uniqueness_embedding": {"model": __import__("os").environ.get("EMBED_MODEL", "nomic-embed-text"),
                                       "new_document_vectors": embedded_docs,
                                       "cached_document_vectors": cached_doc_vectors,
                                       "near_duplicate_cosine_threshold": 0.88,
                                       "near_duplicate_minimum_5_word_overlap": 0.35},
              "summary": {"seen": len(records), "verified": sum(r["status"] == "verified" for r in records),
                          "quarantined": sum(r["status"] == "quarantined" for r in records)}}
    path = output / f"verification-{report['run_id']}.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["report_path"] = str(path)
    return report
