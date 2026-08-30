"""Shared JSONL writer: one JSON object per line, byte-deterministic.

Determinism contract: sorted keys, fixed separators, UTF-8, trailing newline —
the same records always produce the same bytes (DECISIONS.md D2/plan rule 2).
"""
import json
from pathlib import Path


def write_jsonl(path, records):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")
