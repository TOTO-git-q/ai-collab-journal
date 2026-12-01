#!/usr/bin/env python3
"""Built-in read-only adapter for OpenAI Codex CLI (~/.codex)."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
from datetime import tzinfo
from pathlib import Path
from typing import Any

from .common import (
    MAX_JSONL_LINE_BYTES,
    Event,
    LocalFilterProfile,
    ScanDiagnostics,
    canonical_reasoning_effort,
    is_automated_text,
    is_safe_regular_file,
    parse_ts,
    sanitize_local_model_name,
)


def _read_thread_sources(codex_root: Path) -> dict[str, dict[str, Any]]:
    """Inspect state_*.sqlite read-only if present to tag interactive vs subagent threads."""
    meta: dict[str, dict[str, Any]] = {}
    sqlite_files = sorted(codex_root.glob("state_*.sqlite"))
    for db_path in sqlite_files:
        if not is_safe_regular_file(db_path, codex_root):
            continue
        try:
            conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
            try:
                cur = conn.cursor()
                cur.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='threads'"
                )
                if not cur.fetchone():
                    continue
                cur.execute("PRAGMA table_info(\"threads\")")
                cols = {row[1] for row in cur.fetchall()}
                select_cols = [c for c in ("id", "source", "tokens_used", "model", "first_user_message") if c in cols]
                if "id" not in select_cols:
                    continue
                cur.execute(f"SELECT {', '.join(select_cols)} FROM threads")
                for row in cur.fetchall():
                    rec = dict(zip(select_cols, row))
                    tid = str(rec.get("id") or "")
                    if tid:
                        meta[tid] = rec
            finally:
                conn.close()
        except Exception as exc:
            print(f"WARNING: failed to read {db_path.name}: {exc}", file=sys.stderr)
            continue
    return meta


def _extract_codex_text(content: Any) -> tuple[str, bool]:
    if isinstance(content, str):
        return content, False
    if not isinstance(content, list):
        return "", False
    texts: list[str] = []
    has_image = False
    for block in content:
        if not isinstance(block, dict):
            continue
        btype = str(block.get("type") or "").lower()
        if "image" in btype:
            has_image = True
        elif isinstance(block.get("text"), str):
            texts.append(block["text"])
    return "\n".join(texts).strip(), has_image


def scan_codex(
    root: Path | None = None,
    *,
    report_tz: tzinfo,
    profile: LocalFilterProfile,
) -> tuple[list[Event], ScanDiagnostics]:
    base = root if root is not None else (Path.home() / ".codex")
    diag = ScanDiagnostics(tool="codex", display_name="Codex")
    events: list[Event] = []
    if not base.exists() or not base.is_dir():
        return events, diag

    thread_meta = _read_thread_sources(base)
    sessions_dir = base / "sessions"
    seen_human_keys: set[str] = set()
    subagent_threads: set[str] = set()
    subagent_tokens_total = 0
    saw_token_data = False

    # Prefer rich session JSONLs; fall back to history.jsonl if no sessions exist.
    session_files: list[Path] = []
    if sessions_dir.exists() and sessions_dir.is_dir():
        for cur_root, _, files in os.walk(sessions_dir, followlinks=False):
            cur_p = Path(cur_root)
            for fname in sorted(files):
                if fname.endswith(".jsonl"):
                    fp = cur_p / fname
                    if is_safe_regular_file(fp, base):
                        session_files.append(fp)

    for fp in session_files:
        diag.files_scanned += 1
        thread_id = fp.stem
        cur_model: str | None = None
        cur_effort: str | None = None
        is_sub_thread = False
        is_auto_thread: bool | None = None
        last_total_tokens = 0
        last_cached_tokens = 0

        try:
            f = fp.open("rb")
        except OSError:
            diag.skipped_invalid += 1
            continue

        with f:
            for raw_line in f:
                if len(raw_line) > MAX_JSONL_LINE_BYTES:
                    diag.skipped_oversized += 1
                    continue
                s = raw_line.strip()
                if not s:
                    continue
                try:
                    row = json.loads(s)
                except Exception:
                    diag.skipped_invalid += 1
                    continue
                if not isinstance(row, dict):
                    diag.skipped_unsupported += 1
                    continue

                rec_type = str(row.get("type") or "")
                payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
                dt = parse_ts(row.get("timestamp"), report_tz)

                if rec_type == "session_meta":
                    tid = str(payload.get("id") or thread_id)
                    thread_id = tid
                    diag.has_session_ids = True
                    source = str(payload.get("source") or (thread_meta.get(tid, {}).get("source")) or "").lower()
                    if isinstance(payload.get("source"), dict) or "subagent" in source:
                        is_sub_thread = True
                        is_auto_thread = True
                        subagent_threads.add(tid)
                    elif source in ("cli", "vscode", "desktop", "interactive", "user"):
                        is_auto_thread = False
                    elif source in ("exec", "guardian", "automation", "cron"):
                        is_auto_thread = True
                        subagent_threads.add(tid)
                    else:
                        # Unknown provenance stays None per COL-01
                        is_auto_thread = None
                    if payload.get("model"):
                        cur_model = sanitize_local_model_name(str(payload.get("model")))
                    continue

                if rec_type == "turn_context":
                    if payload.get("model"):
                        cur_model = sanitize_local_model_name(str(payload.get("model")))
                    if payload.get("effort"):
                        cur_effort = canonical_reasoning_effort(str(payload.get("effort")))
                    continue

                if rec_type == "event_msg":
                    ev_type = str(payload.get("type") or "")
                    if ev_type == "token_count":
                        info = payload.get("info") if isinstance(payload.get("info"), dict) else {}
                        tot_u = info.get("total_token_usage") if isinstance(info.get("total_token_usage"), dict) else {}
                        last_u = info.get("last_token_usage") if isinstance(info.get("last_token_usage"), dict) else {}
                        delta_tot = 0
                        delta_cr = 0
                        if tot_u and isinstance(tot_u.get("total_tokens"), (int, float)):
                            cum = int(tot_u["total_tokens"])
                            if cum >= last_total_tokens:
                                delta_tot = cum - last_total_tokens
                                last_total_tokens = cum
                            cum_cr = int(tot_u.get("cached_input_tokens") or 0)
                            if cum_cr >= last_cached_tokens:
                                delta_cr = cum_cr - last_cached_tokens
                                last_cached_tokens = cum_cr
                        elif last_u and isinstance(last_u.get("total_tokens"), (int, float)):
                            delta_tot = int(last_u["total_tokens"])
                            delta_cr = int(last_u.get("cached_input_tokens") or 0)

                        if delta_tot > 0 or info:
                            saw_token_data = True
                            if is_sub_thread or is_auto_thread is True:
                                subagent_tokens_total += delta_tot
                            events.append(
                                Event(
                                    tool="codex",
                                    ts=dt,
                                    role="assistant",
                                    text="",
                                    session_id=f"codex:{thread_id}",
                                    model=cur_model,
                                    tokens_total=delta_tot,
                                    tokens_cache_read=delta_cr,
                                    is_automated=is_auto_thread,
                                    is_subagent=is_sub_thread,
                                    reasoning_effort=cur_effort,
                                )
                            )
                            diag.accepted += 1
                    elif ev_type == "agent_message":
                        diag.has_assistant_timestamps = diag.has_assistant_timestamps or (dt is not None)
                        events.append(
                            Event(
                                tool="codex",
                                ts=dt,
                                role="assistant",
                                text="",
                                session_id=f"codex:{thread_id}",
                                model=cur_model,
                                is_automated=is_auto_thread,
                                is_subagent=is_sub_thread,
                                reasoning_effort=cur_effort,
                            )
                        )
                        diag.accepted += 1
                    continue

                if rec_type == "response_item":
                    item_type = str(payload.get("type") or "")
                    if item_type == "message":
                        role = str(payload.get("role") or "").lower()
                        text, has_img = _extract_codex_text(payload.get("content"))
                        if role == "user":
                            if not text and not has_img:
                                diag.skipped_unsupported += 1
                                continue
                            dedup_k = hashlib.sha1(
                                f"{thread_id}|{row.get('timestamp')}|{text[:200]}".encode("utf-8", errors="ignore")
                            ).hexdigest()
                            if dedup_k in seen_human_keys:
                                continue
                            seen_human_keys.add(dedup_k)
                            auto_flag: bool | None
                            if is_sub_thread or is_auto_thread is True or is_automated_text(text, profile):
                                auto_flag = True
                            else:
                                auto_flag = is_auto_thread  # False for known interactive, None for unknown
                            events.append(
                                Event(
                                    tool="codex",
                                    ts=dt,
                                    role="human",
                                    text=text,
                                    session_id=f"codex:{thread_id}",
                                    model=cur_model,
                                    is_automated=auto_flag,
                                    is_subagent=is_sub_thread,
                                    reasoning_effort=cur_effort,
                                    has_attachment=has_img,
                                )
                            )
                            diag.accepted += 1
                        elif role == "assistant":
                            diag.has_assistant_timestamps = diag.has_assistant_timestamps or (dt is not None)
                            events.append(
                                Event(
                                    tool="codex",
                                    ts=dt,
                                    role="assistant",
                                    text="",
                                    session_id=f"codex:{thread_id}",
                                    model=cur_model,
                                    is_automated=is_auto_thread,
                                    is_subagent=is_sub_thread,
                                    reasoning_effort=cur_effort,
                                )
                            )
                            diag.accepted += 1

    # Fallback: history.jsonl if session JSONLs produced zero human turns
    history_file = base / "history.jsonl"
    if not any(e.role == "human" for e in events) and is_safe_regular_file(history_file, base):
        diag.files_scanned += 1
        with history_file.open("rb") as f:
            for raw_line in f:
                if len(raw_line) > MAX_JSONL_LINE_BYTES:
                    diag.skipped_oversized += 1
                    continue
                s = raw_line.strip()
                if not s:
                    continue
                try:
                    row = json.loads(s)
                except Exception:
                    diag.skipped_invalid += 1
                    continue
                text = str(row.get("text") or "").strip()
                if not text:
                    continue
                tid = str(row.get("session_id") or "")
                if tid:
                    diag.has_session_ids = True
                events.append(
                    Event(
                        tool="codex",
                        ts=parse_ts(row.get("ts"), report_tz),
                        role="human",
                        text=text,
                        session_id=f"codex:{tid}" if tid else None,
                        is_automated=True if is_automated_text(text, profile) else False,
                        is_subagent=False,
                    )
                )
                diag.accepted += 1

    diag.has_token_data = saw_token_data
    diag.subagent_units = len(subagent_threads)
    diag.subagent_tokens_measured = subagent_tokens_total if saw_token_data else None
    return events, diag
