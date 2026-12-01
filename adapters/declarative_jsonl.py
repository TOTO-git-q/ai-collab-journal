#!/usr/bin/env python3
"""Trusted stdlib declarative JSON mapping reader for custom AI tools (e.g., dsh, Cursor, OpenCode).

Executes ZERO untrusted Python code (SEC-01): opens only user-declared regular files
and extracts fields strictly via declarative dot-paths.
"""

from __future__ import annotations

import csv
import glob
import json
import sys
from datetime import tzinfo
from pathlib import Path
from typing import Any

from .common import (
    MAX_JSONL_LINE_BYTES,
    Event,
    LocalFilterProfile,
    ScanDiagnostics,
    is_automated_text,
    is_safe_regular_file,
    parse_ts,
    sanitize_local_model_name,
)


def _get_dot(obj: Any, path: str | None) -> Any:
    if not path or obj is None:
        return None
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit():
            idx = int(part)
            cur = cur[idx] if 0 <= idx < len(cur) else None
        else:
            return None
        if cur is None:
            return None
    return cur


def _flatten_text(val: Any) -> tuple[str, bool]:
    if isinstance(val, str):
        return val, False
    if isinstance(val, list):
        parts: list[str] = []
        has_img = False
        for item in val:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if str(item.get("type") or "").lower() in ("image", "input_image"):
                    has_img = True
                elif isinstance(item.get("text"), str):
                    parts.append(item["text"])
        return "\n".join(parts).strip(), has_img
    if isinstance(val, dict) and isinstance(val.get("text"), str):
        return val["text"], False
    return ("" if val is None else str(val)), False


def _expand_user_paths(patterns: list[str], base_dir: Path) -> list[Path]:
    resolved_files: list[Path] = []
    seen: set[Path] = set()
    for pat in patterns:
        expanded = str(Path(pat).expanduser())
        p_obj = Path(expanded)
        if not p_obj.is_absolute():
            expanded = str((base_dir / p_obj))
        matches = glob.glob(expanded, recursive=True)
        for m in sorted(matches):
            mp = Path(m)
            if is_safe_regular_file(mp) and mp.resolve() not in seen:
                seen.add(mp.resolve())
                resolved_files.append(mp)
    return resolved_files


def scan_declarative_mapping(
    mapping_path: Path,
    *,
    report_tz: tzinfo,
    profile: LocalFilterProfile,
) -> tuple[list[Event], ScanDiagnostics]:
    """Read a declarative mapping JSON file and return normalized Events + ScanDiagnostics."""
    cfg = json.loads(mapping_path.read_text(encoding="utf-8"))
    tool_slug = str(cfg["tool_slug"]).strip()
    display_name = str(cfg.get("display_name") or tool_slug)
    fmt = str(cfg.get("format") or "jsonl").lower()

    ts_path = str(cfg["ts_path"])
    role_path = str(cfg["role_path"])
    text_path = str(cfg["text_path"])
    session_path = cfg.get("session_path")
    model_path = cfg.get("model_path")
    tokens_total_path = cfg.get("tokens_total_path")
    tokens_cr_path = cfg.get("tokens_cache_read_path")
    is_subagent_path = cfg.get("is_subagent_path")

    human_roles = {str(x).lower() for x in cfg.get("human_roles", ["user", "human"])}
    assistant_roles = {str(x).lower() for x in cfg.get("assistant_roles", ["assistant", "model", "ai"])}

    diag = ScanDiagnostics(tool=tool_slug, display_name=display_name)
    events: list[Event] = []
    files = _expand_user_paths(cfg.get("paths", []), mapping_path.parent)
    saw_tokens = False

    for fp in files:
        diag.files_scanned += 1
        rows: list[Any] = []
        try:
            if fmt == "jsonl":
                with fp.open("rb") as f:
                    for raw_line in f:
                        if len(raw_line) > MAX_JSONL_LINE_BYTES:
                            diag.skipped_oversized += 1
                            continue
                        s = raw_line.strip()
                        if not s:
                            continue
                        try:
                            rows.append(json.loads(s))
                        except Exception:
                            diag.skipped_invalid += 1
            elif fmt == "json_array":
                loaded = json.loads(fp.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    rows = loaded
                else:
                    diag.skipped_invalid += 1
            elif fmt == "json_sessions":
                loaded = json.loads(fp.read_text(encoding="utf-8", errors="replace"))
                items_key = cfg.get("messages_path") or "messages"
                sessions = loaded if isinstance(loaded, list) else [loaded]
                for sess in sessions:
                    if not isinstance(sess, dict):
                        continue
                    sid_outer = _get_dot(sess, session_path) if session_path else fp.stem
                    msgs = _get_dot(sess, items_key) or []
                    if isinstance(msgs, list):
                        for msg in msgs:
                            if isinstance(msg, dict):
                                copy_msg = dict(msg)
                                if sid_outer is not None and (not session_path or _get_dot(copy_msg, session_path) is None):
                                    copy_msg["_fallback_sid"] = sid_outer
                                rows.append(copy_msg)
            elif fmt == "csv":
                with fp.open("r", encoding="utf-8", errors="replace", newline="") as f:
                    rows = list(csv.DictReader(f))
            else:
                diag.skipped_unsupported += 1
                continue
        except Exception as exc:
            print(f"WARNING: failed to read {fp.name} as {fmt}: {exc}", file=sys.stderr)
            diag.skipped_invalid += 1
            continue

        for row in rows:
            if not isinstance(row, dict):
                diag.skipped_unsupported += 1
                continue
            raw_role = str(_get_dot(row, role_path) or "").strip().lower()
            if raw_role in human_roles:
                role = "human"
            elif raw_role in assistant_roles:
                role = "assistant"
            else:
                diag.skipped_unsupported += 1
                continue

            raw_ts = _get_dot(row, ts_path)
            dt = parse_ts(raw_ts, report_tz)
            text, has_img = _flatten_text(_get_dot(row, text_path))
            if role == "human" and not text and not has_img:
                diag.skipped_unsupported += 1
                continue

            raw_sid = _get_dot(row, session_path) if session_path else None
            if raw_sid is None:
                raw_sid = row.get("_fallback_sid")
            if raw_sid is not None:
                diag.has_session_ids = True
            sess_id = f"{tool_slug}:{raw_sid}" if raw_sid is not None else None

            raw_model = _get_dot(row, model_path) if model_path else None
            model = sanitize_local_model_name(str(raw_model)) if raw_model else None

            tok_val = _get_dot(row, tokens_total_path) if tokens_total_path else None
            tok_total: int | None = None
            if isinstance(tok_val, (int, float)) or (isinstance(tok_val, str) and tok_val.isdigit()):
                tok_total = int(float(tok_val))
                saw_tokens = True

            cr_val = _get_dot(row, tokens_cr_path) if tokens_cr_path else None
            tok_cr: int | None = None
            if isinstance(cr_val, (int, float)) or (isinstance(cr_val, str) and cr_val.isdigit()):
                tok_cr = int(float(cr_val))

            is_sub = bool(_get_dot(row, is_subagent_path)) if is_subagent_path else False
            if role == "assistant":
                diag.has_assistant_timestamps = diag.has_assistant_timestamps or (dt is not None)

            is_auto = True if (is_sub or (role == "human" and is_automated_text(text, profile))) else False
            events.append(
                Event(
                    tool=tool_slug,
                    ts=dt,
                    role=role,
                    text=text if role == "human" else "",
                    session_id=sess_id,
                    model=model,
                    tokens_total=tok_total,
                    tokens_cache_read=tok_cr,
                    is_automated=is_auto,
                    is_subagent=is_sub,
                    has_attachment=has_img,
                )
            )
            diag.accepted += 1

    diag.has_token_data = saw_tokens
    return events, diag
