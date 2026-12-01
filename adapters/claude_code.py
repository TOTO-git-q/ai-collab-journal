#!/usr/bin/env python3
"""Built-in read-only adapter for Claude Code (~/.claude/projects/**/*.jsonl)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any
from datetime import tzinfo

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


def _extract_user_content(content: Any) -> tuple[str, bool, bool]:
    """Return (text, has_image_attachment, has_tool_result_only)."""
    if isinstance(content, str):
        return content, False, False
    if not isinstance(content, list):
        return "", False, False
    texts: list[str] = []
    has_image = False
    saw_tool_result = False
    for block in content:
        if not isinstance(block, dict):
            continue
        btype = str(block.get("type") or "").lower()
        if btype == "tool_result":
            saw_tool_result = True
            continue
        if btype == "image":
            has_image = True
            continue
        if btype == "text":
            t = block.get("text")
            if isinstance(t, str) and t.strip():
                texts.append(t)
        elif btype == "input_text":
            t = block.get("text")
            if isinstance(t, str) and t.strip():
                texts.append(t)
    joined = "\n".join(texts).strip()
    tool_only = saw_tool_result and not joined and not has_image
    return joined, has_image, tool_only


def _extract_assistant_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    out: list[str] = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text":
            t = block.get("text")
            if isinstance(t, str) and t.strip():
                out.append(t)
    return "\n".join(out)


def scan_claude_code(
    root: Path | None = None,
    *,
    report_tz: tzinfo,
    profile: LocalFilterProfile,
) -> tuple[list[Event], ScanDiagnostics]:
    base = root if root is not None else (Path.home() / ".claude" / "projects")
    diag = ScanDiagnostics(tool="claude_code", display_name="Claude Code")
    events: list[Event] = []
    if not base.exists() or not base.is_dir():
        return events, diag

    seen_human_ids: set[str] = set()
    seen_assistant_usage_ids: set[str] = set()
    seen_subagent_ids: set[str] = set()
    subagent_files_seen: set[str] = set()
    subagent_msgs = 0
    subagent_tokens_total = 0
    saw_token_usage = False

    for cur_root, _, files in os.walk(base, followlinks=False):
        cur_p = Path(cur_root)
        is_subagent_dir = "subagents" in cur_p.parts
        for fname in sorted(files):
            if not fname.endswith(".jsonl"):
                continue
            fp = cur_p / fname
            if not is_safe_regular_file(fp, base):
                continue
            diag.files_scanned += 1
            file_session_fallback = f"claude_code:{fp.stem}"
            is_sub_file = is_subagent_dir or fname.startswith("agent-")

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

                    rec_type = str(row.get("type") or "").lower()
                    if rec_type not in ("user", "assistant"):
                        diag.skipped_unsupported += 1
                        continue

                    raw_sess = row.get("sessionId") or file_session_fallback
                    sess_id = f"claude_code:{raw_sess}"
                    if row.get("sessionId"):
                        diag.has_session_ids = True

                    dt = parse_ts(row.get("timestamp"), report_tz)
                    row_sub = bool(is_sub_file or row.get("isSidechain") or row.get("agentId"))
                    if row_sub:
                        subagent_files_seen.add(str(fp))

                    msg = row.get("message") if isinstance(row.get("message"), dict) else row
                    uuid_str = str(row.get("uuid") or "")

                    if rec_type == "user":
                        text, has_img, tool_only = _extract_user_content(msg.get("content"))
                        if tool_only or (not text and not has_img):
                            diag.skipped_unsupported += 1
                            continue

                        dedup_key = uuid_str or hashlib.sha1(
                            f"{sess_id}|{row.get('timestamp')}|{text[:200]}".encode("utf-8", errors="ignore")
                        ).hexdigest()
                        if not row_sub:
                            if dedup_key in seen_human_ids:
                                continue
                            seen_human_ids.add(dedup_key)

                        is_meta = bool(row.get("isMeta") or row.get("isCompactSummary"))
                        is_auto = True if (is_meta or row_sub or is_automated_text(text, profile)) else False

                        events.append(
                            Event(
                                tool="claude_code",
                                ts=dt,
                                role="human",
                                text=text,
                                session_id=sess_id,
                                event_id=uuid_str or None,
                                model=None,
                                is_automated=is_auto,
                                is_subagent=row_sub,
                                is_fork_dup=False,
                                has_attachment=has_img,
                            )
                        )
                        diag.accepted += 1

                    elif rec_type == "assistant":
                        diag.has_assistant_timestamps = diag.has_assistant_timestamps or (dt is not None)
                        raw_model = msg.get("model") if isinstance(msg, dict) else None
                        model = sanitize_local_model_name(str(raw_model) if raw_model else None)
                        if model == "<synthetic>":
                            diag.skipped_unsupported += 1
                            continue
                        usage = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
                        tok_in = int(usage.get("input_tokens") or 0)
                        tok_out = int(usage.get("output_tokens") or 0)
                        tok_cr = int(usage.get("cache_read_input_tokens") or 0)
                        tok_cw = int(usage.get("cache_creation_input_tokens") or 0)
                        tot_tok = tok_in + tok_out + tok_cr + tok_cw
                        has_tok = bool(usage)
                        if has_tok:
                            saw_token_usage = True

                        req_id = str(row.get("requestId") or "")
                        asst_text = _extract_assistant_text(msg.get("content"))
                        usage_key = f"{req_id}|{uuid_str}" if (req_id or uuid_str) else ""

                        if row_sub:
                            if usage_key and usage_key in seen_subagent_ids:
                                continue
                            if usage_key:
                                seen_subagent_ids.add(usage_key)
                            subagent_msgs += 1
                            subagent_tokens_total += tot_tok
                            is_dup = False
                        else:
                            if usage_key and usage_key in seen_assistant_usage_ids:
                                diag.fork_removed_tokens += tot_tok
                                is_dup = True
                            else:
                                if usage_key:
                                    seen_assistant_usage_ids.add(usage_key)
                                is_dup = False

                        events.append(
                            Event(
                                tool="claude_code",
                                ts=dt,
                                role="assistant",
                                text=asst_text,
                                session_id=sess_id,
                                event_id=uuid_str or None,
                                model=model,
                                tokens_total=tot_tok if has_tok else None,
                                tokens_input=tok_in if has_tok else None,
                                tokens_output=tok_out if has_tok else None,
                                tokens_cache_read=tok_cr if has_tok else None,
                                tokens_cache_write=tok_cw if has_tok else None,
                                is_automated=bool(row_sub),
                                is_subagent=row_sub,
                                is_fork_dup=is_dup,
                            )
                        )
                        diag.accepted += 1

    diag.has_token_data = saw_token_usage
    diag.subagent_units = len(subagent_files_seen)
    diag.subagent_messages = subagent_msgs
    diag.subagent_tokens_measured = subagent_tokens_total if saw_token_usage else None
    return events, diag
