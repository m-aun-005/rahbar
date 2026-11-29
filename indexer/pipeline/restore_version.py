"""Restore a version archived by verification, then run the normal ingest Job."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Select an archived logical document version for retrieval.")
    parser.add_argument("--corpus", type=Path, default=Path("/data/corpus"))
    parser.add_argument("--document-id", required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    archive = args.corpus / "archive" / args.document_id / args.version
    sources = sorted(archive.glob("*"))
    if not sources:
        raise SystemExit(f"no archived files found under {archive}")
    args.corpus.mkdir(parents=True, exist_ok=True)
    for source in sources:
        shutil.copy2(source, args.corpus / source.name)
    active_path = args.corpus / "active_versions.json"
    try:
        active = json.loads(active_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        active = {}
    active[args.document_id] = args.version
    active_path.write_text(json.dumps(active, indent=2), encoding="utf-8")
    print(json.dumps({"restored_document_id": args.document_id, "version": args.version,
                      "copied_files": [x.name for x in sources], "next_step": "run the ingestion Job"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
