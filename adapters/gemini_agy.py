#!/usr/bin/env python3
"""Built-in read-only adapter for Antigravity / Gemini (~/.gemini/antigravity/brain)."""

from __future__ import annotations

import json
import os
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


def _extract_parts_text(obj: Any) -> tuple[str, bool]:
    if isinstance(obj, str):
        return obj, False
    if isinstance(obj, dict):
        if isinstance(obj.get("text"), str):
            return obj["text"], False
        if isinstance(obj.get("content"), (str, list)):
            return _extract_parts_text(obj["content"])
        if isinstance(obj.get("parts"), list):
            return _extract_parts_text(obj["parts"])
    if isinstance(obj, list):
        texts: list[str] = []
        has_img = False
        for item in obj:
            if isinstance(item, dict):
                if "inlineData" in item or "inline_data" in item or item.get("type") == "image":
                    has_img = True
                elif isinstance(item.get("text"), str):
                    texts.append(item["text"])
            elif isinstance(item, str):
                texts.append(item)
        return "\n".join(texts).strip(), has_img
    return "", False


def scan_gemini_agy(
    root: Path | None = None,
    *,
    report_tz: tzinfo,
    profile: LocalFilterProfile,
) -> tuple[list[Event], ScanDiagnostics]:
    base = root if root is not None else (Path.home() / ".gemini" / "antigravity" / "brain")
    diag = ScanDiagnostics(tool="antigravity", display_name="Antigravity / Gemini")
    events: list[Event] = []
    if not base.exists() or not base.is_dir():
        return events, diag

    saw_tokens = False
    for cur_root, _, files in os.walk(base, followlinks=False):
        cur_p = Path(cur_root)
        for fname in sorted(files):
            if fname != "transcript.jsonl":
                continue
            fp = cur_p / fname
            if not is_safe_regular_file(fp, base):
                continue
            diag.files_scanned += 1
            # Extract conversation ID folder cleanly without storing full path
            parts = fp.parts
            conv_id = "session"
            if len(parts) >= 4 and parts[-2] == "logs" and parts[-3] == ".system_generated":
                conv_id = parts[-4]
            diag.has_session_ids = True
            sess_id = f"antigravity:{conv_id}"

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

                    role_raw = str(row.get("role") or row.get("author") or row.get("type") or "").lower()
                    dt = parse_ts(row.get("timestamp") or row.get("ts") or row.get("created_at"), report_tz)
                    raw_model = row.get("model") or row.get("modelName")
                    model = sanitize_local_model_name(str(raw_model)) if raw_model else None

                    usage = row.get("usage") if isinstance(row.get("usage"), dict) else row.get("usageMetadata")
                    tot_tok: int | None = None
                    if isinstance(usage, dict):
                        v = usage.get("total_tokens") or usage.get("totalTokenCount")
                        if isinstance(v, (int, float)):
                            tot_tok = int(v)
                            saw_tokens = True

                    if role_raw in ("user", "human"):
                        text, has_img = _extract_parts_text(row.get("content") or row.get("text") or row.get("parts") or row.get("user_input"))
                        if not text and not has_img:
                            diag.skipped_unsupported += 1
                            continue
                        is_auto = True if is_automated_text(text, profile) else False
                        events.append(
                            Event(
                                tool="antigravity",
                                ts=dt,
                                role="human",
                                text=text,
                                session_id=sess_id,
                                model=model,
                                is_automated=is_auto,
                                is_subagent=False,
                                has_attachment=has_img,
                            )
                        )
                        diag.accepted += 1
                    elif role_raw in ("model", "assistant", "ai"):
                        diag.has_assistant_timestamps = diag.has_assistant_timestamps or (dt is not None)
                        text, _ = _extract_parts_text(row.get("content") or row.get("text") or row.get("parts"))
                        events.append(
                            Event(
                                tool="antigravity",
                                ts=dt,
                                role="assistant",
                                text=text,
                                session_id=sess_id,
                                model=model,
                                tokens_total=tot_tok,
                                is_automated=False,
                                is_subagent=False,
                            )
                        )
                        diag.accepted += 1
                    else:
                        diag.skipped_unsupported += 1

    diag.has_token_data = saw_tokens
    return events, diag
