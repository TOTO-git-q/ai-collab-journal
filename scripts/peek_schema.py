#!/usr/bin/env python3
"""Prompt-injection-safe structural schema inspector for unknown AI tool logs (SEC-02).

Inspects ONLY explicitly selected regular files, enforces symlink containment within
--root (if provided), reads SQLite databases read-only skipping views/triggers, emits
only a fixed recognized field vocabulary, and replaces all other key/table/column
names with opaque placeholders (`key_01`, `tbl_01`, `col_01`). NEVER prints raw values.
"""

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
MAX_FILE_BYTES = 16 * 1024 * 1024

RECOGNIZED_VOCABULARY = frozenset({
    "timestamp", "ts", "created_at", "updated_at", "time", "date", "datetime",
    "role", "sender", "author", "actor", "source", "channel", "kind", "type",
    "content", "text", "message", "prompt", "response", "body", "parts",
    "model", "model_name", "provider", "effort", "reasoning_effort",
    "tokens", "usage", "total_tokens", "input_tokens", "output_tokens",
    "cache_read_input_tokens", "cache_creation_input_tokens", "cached_tokens",
    "session_id", "conversation_id", "thread_id", "chat_id", "id", "uuid",
    "parent_id", "parent_uuid", "is_sidechain", "subagent", "is_subagent",
    "messages", "events", "turns", "items", "records", "data",
})


class PeekError(Exception):
    """Raised cleanly without echoing untrusted source bytes."""


def _validate_regular_file(path: Path, root: Path | None) -> Path:
    if path.is_symlink():
        raise PeekError("Symlinks are not permitted as target files.")
    try:
        st = path.stat(follow_symlinks=False)
    except OSError as exc:
        raise PeekError("Target file could not be inspected.") from exc
    if not stat.S_ISREG(st.st_mode):
        raise PeekError("Target path is not a regular file.")
    resolved = path.resolve(strict=True)
    if root is not None:
        root_resolved = root.resolve(strict=True)
        try:
            resolved.relative_to(root_resolved)
        except ValueError as exc:
            raise PeekError("Target file escapes the authorized root directory.") from exc
    if st.st_size > MAX_FILE_BYTES:
        raise PeekError("Target file exceeds 16 MB inspection cap.")
    return resolved


class _OpaqueSanitizer:
    def __init__(self) -> None:
        self.key_map: dict[str, str] = {}
        self.counter = 0

    def label(self, raw_name: str, prefix: str = "key") -> str:
        clean = raw_name.strip()
        lower = clean.lower()
        if lower in RECOGNIZED_VOCABULARY:
            return lower
        if clean not in self.key_map:
            self.counter += 1
            self.key_map[clean] = f"{prefix}_{self.counter:02d}"
        return self.key_map[clean]


def _shape_of(val: Any, sanitizer: _OpaqueSanitizer, depth: int = 0) -> Any:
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
            s = _shape_of(item, sanitizer, depth + 1)
            r = json.dumps(s, sort_keys=True)
            if r not in seen_repr:
                seen_repr.add(r)
                sample_shapes.append(s)
        return sample_shapes[:3]
    if isinstance(val, dict):
        out: dict[str, Any] = {}
        for k, v in list(val.items())[:40]:
            lbl = sanitizer.label(str(k), prefix="key")
            out[lbl] = _shape_of(v, sanitizer, depth + 1)
        return out
    return "other"


def _peek_jsonl(path: Path, sanitizer: _OpaqueSanitizer) -> dict[str, Any]:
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
                sh = _shape_of(obj, sanitizer, 0)
                key = json.dumps(sh, sort_keys=True)
                if key not in seen and len(shapes) < 6:
                    seen.add(key)
                    shapes.append(sh)
                parsed += 1
            except Exception:
                invalid += 1
    return {"format": "jsonl", "sampled_records": parsed, "invalid_records": invalid, "shapes": shapes}


def _peek_json(path: Path, sanitizer: _OpaqueSanitizer) -> dict[str, Any]:
    with path.open("r", encoding="utf-8", errors="replace") as f:
        obj = json.load(f)
    if isinstance(obj, list):
        shapes: list[Any] = []
        seen: set[str] = set()
        for item in obj[:MAX_LINES]:
            sh = _shape_of(item, sanitizer, 0)
            key = json.dumps(sh, sort_keys=True)
            if key not in seen and len(shapes) < 6:
                seen.add(key)
                shapes.append(sh)
        return {"format": "json_array", "total_top_items": len(obj), "shapes": shapes}
    return {"format": "json_object", "shapes": [_shape_of(obj, sanitizer, 0)]}


def _peek_csv(path: Path, sanitizer: _OpaqueSanitizer) -> dict[str, Any]:
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if header is None:
            return {"format": "csv", "columns": [], "sampled_rows": 0}
        cols = [sanitizer.label(col, prefix="col") for col in header[:60]]
        rows = 0
        for rows, _ in enumerate(reader, start=1):
            if rows >= MAX_LINES:
                break
    return {"format": "csv", "columns": cols, "sampled_rows": rows}


def _peek_sqlite(path: Path, sanitizer: _OpaqueSanitizer) -> dict[str, Any]:
    uri = path.as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        cur = conn.cursor()
        # Inspect tables only; never query views, triggers, or row data.
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name LIMIT 40")
        tables_raw = [r[0] for r in cur.fetchall() if isinstance(r[0], str) and not r[0].startswith("sqlite_")]
        tables_summary: list[dict[str, Any]] = []
        for tname in tables_raw:
            safe_tbl = sanitizer.label(tname, prefix="tbl")
            quoted = '"' + tname.replace('"', '""') + '"'
            cur.execute(f"PRAGMA table_info({quoted})")
            cols = [
                {
                    "name": sanitizer.label(str(row[1]), prefix="col"),
                    "declared_type": "text" if "CHAR" in str(row[2]).upper() or "TEXT" in str(row[2]).upper()
                    else ("number" if any(k in str(row[2]).upper() for k in ("INT", "REAL", "NUM", "DEC")) else "other"),
                }
                for row in cur.fetchall()[:60]
            ]
            tables_summary.append({"table": safe_tbl, "columns": cols})
        return {"format": "sqlite", "tables": tables_summary}
    finally:
        conn.close()


def inspect_file_schema(file_path: Path, root: Path | None = None) -> tuple[dict[str, Any], dict[str, str]]:
    """Inspect structural schema safely; return (opaque_summary, local_keymap)."""
    resolved = _validate_regular_file(file_path, root)
    sanitizer = _OpaqueSanitizer()
    ext = resolved.suffix.lower()
    if ext == ".jsonl":
        summary = _peek_jsonl(resolved, sanitizer)
    elif ext == ".json":
        summary = _peek_json(resolved, sanitizer)
    elif ext == ".csv":
        summary = _peek_csv(resolved, sanitizer)
    elif ext in (".sqlite", ".sqlite3", ".db", ".vscdb"):
        summary = _peek_sqlite(resolved, sanitizer)
    else:
        summary = _peek_jsonl(resolved, sanitizer)
    summary["target_name"] = resolved.name
    return summary, sanitizer.key_map


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Prompt-injection-safe schema peeker (outputs types & opaque keys only; zero values)."
    )
    parser.add_argument("--file", required=True, type=Path, help="Explicit regular file to inspect")
    parser.add_argument("--root", type=Path, default=None, help="Optional authorized parent directory")
    parser.add_argument(
        "--write-local-map",
        type=Path,
        default=None,
        help="Optional local-only JSON file mapping opaque key_XX back to original field names",
    )
    args = parser.parse_args(argv)

    try:
        summary, key_map = inspect_file_schema(args.file, args.root)
    except PeekError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except Exception:
        print("ERROR: Failed to parse structural schema safely.", file=sys.stderr)
        return 1

    if args.write_local_map is not None:
        args.write_local_map.parent.mkdir(parents=True, exist_ok=True)
        inverse = {v: k for k, v in key_map.items()}
        args.write_local_map.write_text(json.dumps(inverse, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
