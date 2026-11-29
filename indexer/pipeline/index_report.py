"""Report vector counts grouped by document_id for incremental update evidence."""

from __future__ import annotations

import json
from collections import Counter

from .config import get_settings
from .store import get_client


def main() -> int:
    settings = get_settings()
    collection = get_client(settings).get_collection(settings.collection)
    data = collection.get(include=["metadatas"])
    counts = Counter(str((m or {}).get("document_id", "legacy")) for m in (data.get("metadatas") or []))
    print(json.dumps({"collection": settings.collection, "total_chunks": int(collection.count()),
                      "chunks_by_document_id": dict(sorted(counts.items()))}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
