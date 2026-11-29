"""CLI used by ingestion Jobs and the local verification runbook."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .verify import verify_corpus


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify corpus files before chunking/indexing.")
    parser.add_argument("--corpus", type=Path, default=Path("/corpus"))
    parser.add_argument("--report-dir", type=Path)
    args = parser.parse_args()
    result = verify_corpus(args.corpus, report_dir=args.report_dir)
    print(json.dumps({"report": result["report_path"], **result["summary"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
