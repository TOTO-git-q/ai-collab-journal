#!/usr/bin/env python3
"""Structural schema inspector for unknown AI tool logs (prints key skeletons & value types only; zero values)."""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import stat
import sys
from pathlib import Path
from typing import Any

MAX_LINES = 50
MAX_DEPTH = 6
MAX_KEY_LEN = 64


class PeekError(Exception):
    """Raised cleanly without echoing untrusted source bytes."""


def _validate_regular_file(path: Path, root: Path | None) -> Path:
    try:
        resolved = path.resolve(strict=True)
        st = resolved.stat()
    except OSError as exc:
        raise PeekError("Target file could not be resolved or opened.") from exc
    if not stat.S_ISREG(st.st_mode):
        raise PeekError("Target path is not a regular file.")
    if root is not None:
        root_resolved = root.resolve(strict=True)
        try:
            resolved.relative_to(root_resolved)
        except ValueError as exc:
            raise PeekError("Target file escapes the authorized root directory.") from exc
    return resolved


def _clean_key(raw_name: str) -> str:
    # Strip control characters and bound key length so terminal output stays clean.
    cleaned = "".join(ch for ch in raw_name.strip() if ord(ch) >= 32)
    if len(cleaned) > MAX_KEY_LEN:
        return cleaned[:MAX_KEY_LEN] + "..."
    return cleaned or "<empty>"


def _shape_of(val: Any, depth: int = 0) -> Any:
    if depth >= MAX_DEPTH:
        return "<max_depth>"
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "bool"
    if isinstance(val, (int, float)):
        return "number"
    if isinstance(val, str):
        return "string"
    if isinstance(val, list):
        if not val:
            return ["empty"]
        sample_shapes: list[Any] = []
        seen_repr: set[str] = set()
        for item in val[:5]:
            s = _shape_of(item, depth + 1)
            r = json.dumps(s, sort_keys=True)
            if r not in seen_repr:
                seen_repr.add(r)
                sample_shapes.append(s)
        return sample_shapes[:3]
    if isinstance(val, dict):
        return {_clean_key(str(k)): _shape_of(v, depth + 1) for k, v in list(val.items())[:40]}
    return "other"


def _peek_jsonl(path: Path) -> dict[str, Any]:
    shapes: list[Any] = []
    seen: set[str] = set()
    parsed = 0
    invalid = 0
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for idx, line in enumerate(f):
            if idx >= MAX_LINES:
                break
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
                sh = _shape_of(obj, 0)
                key = json.dumps(sh, sort_keys=True)
                if key not in seen and len(shapes) < 6:
                    seen.add(key)
                    shapes.append(sh)
                parsed += 1
            except Exception:
                invalid += 1
    return {"format": "jsonl", "sampled_records": parsed, "invalid_records": invalid, "shapes": shapes}


def _peek_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8", errors="replace") as f:
        obj = json.load(f)
    if isinstance(obj, list):
        shapes: list[Any] = []
        seen: set[str] = set()
        for item in obj[:MAX_LINES]:
            sh = _shape_of(item, 0)
            key = json.dumps(sh, sort_keys=True)
            if key not in seen and len(shapes) < 6:
                seen.add(key)
                shapes.append(sh)
        return {"format": "json_array", "total_top_items": len(obj), "shapes": shapes}
    return {"format": "json_object", "shapes": [_shape_of(obj, 0)]}


def _peek_csv(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if header is None:
            return {"format": "csv", "columns": [], "sampled_rows": 0}
        cols = [_clean_key(col) for col in header[:60]]
        rows = 0
        for rows, _ in enumerate(reader, start=1):
            if rows >= MAX_LINES:
                break
    return {"format": "csv", "columns": cols, "sampled_rows": rows}


def _peek_sqlite(path: Path) -> dict[str, Any]:
    uri = path.as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name LIMIT 40")
        tables_raw = [r[0] for r in cur.fetchall() if isinstance(r[0], str) and not r[0].startswith("sqlite_")]
        tables_summary: list[dict[str, Any]] = []
        for tname in tables_raw:
            quoted = '"' + tname.replace('"', '""') + '"'
            cur.execute(f"PRAGMA table_info({quoted})")
            cols = [
                {
                    "name": _clean_key(str(row[1])),
                    "declared_type": "text" if "CHAR" in str(row[2]).upper() or "TEXT" in str(row[2]).upper()
                    else ("number" if any(k in str(row[2]).upper() for k in ("INT", "REAL", "NUM", "DEC")) else "other"),
                }
                for row in cur.fetchall()[:60]
            ]
            tables_summary.append({"table": _clean_key(tname), "columns": cols})
        return {"format": "sqlite", "tables": tables_summary}
    finally:
        conn.close()


def inspect_file_schema(file_path: Path, root: Path | None = None) -> dict[str, Any]:
    """Inspect structural schema cleanly; returns key names and types only (zero values)."""
    resolved = _validate_regular_file(file_path, root)
    ext = resolved.suffix.lower()
    if ext == ".jsonl":
        summary = _peek_jsonl(resolved)
    elif ext == ".json":
        summary = _peek_json(resolved)
    elif ext == ".csv":
        summary = _peek_csv(resolved)
    elif ext in (".sqlite", ".sqlite3", ".db", ".vscdb"):
        summary = _peek_sqlite(resolved)
    else:
        summary = _peek_jsonl(resolved)
    summary["target_name"] = resolved.name
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect schema of an AI tool log file (outputs field names & types only; zero values)."
    )
    parser.add_argument("--file", required=True, type=Path, help="Explicit regular file to inspect")
    parser.add_argument("--root", type=Path, default=None, help="Optional authorized parent directory")
    args = parser.parse_args(argv)

    try:
        summary = inspect_file_schema(args.file, args.root)
    except PeekError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"ERROR: Failed to parse structural schema ({type(exc).__name__}).", file=sys.stderr)
        return 1

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
