"""Archive a document and queue its vector chunks for deletion on the next ingest Job."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Queue an idempotent document deletion for indexing.")
    parser.add_argument("document_id", help="File stem used as the vector document_id")
    parser.add_argument("--corpus", type=Path, default=Path("/data/corpus"))
    args = parser.parse_args()
    root = args.corpus.resolve()
    files = [p for p in root.rglob("*") if p.is_file() and p.stem == args.document_id
             and not {"archive", "quarantine", "reports"}.intersection(p.relative_to(root).parts[:-1])]
    if not files:
        raise SystemExit(f"active file for document_id {args.document_id!r} not found")
    archive = root / "archive" / "deleted" / args.document_id
    archive.mkdir(parents=True, exist_ok=True)
    for path in files:
        shutil.move(str(path), str(archive / path.name))
    tombstone_path = root / "deletions.json"
    try:
        tombstones = set(json.loads(tombstone_path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        tombstones = set()
    tombstones.add(args.document_id)
    tombstone_path.write_text(json.dumps(sorted(tombstones), indent=2), encoding="utf-8")
    print(json.dumps({"document_id": args.document_id, "archived": len(files),
                      "vector_delete_queued": True, "next_step": "run the ingestion Job"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
