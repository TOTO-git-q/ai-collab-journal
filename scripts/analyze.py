#!/usr/bin/env python3
"""Core read-only analytics engine for AI Collab Journal.

Separates direct human turns, main-session automated envelopes, and subagent work;
builds both the rich offline `out/local_journal_data.json` and the coarser,
privacy-hardened `out/public_submission.json` (schema v2.0.0).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, tzinfo
from itertools import pairwise
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from adapters.claude_code import scan_claude_code
from adapters.codex import scan_codex
from adapters.common import (
    ALL_HABIT_WORDS,
    DEICTIC_WORDS,
    FRICTION_PATTERNS,
    HABIT_WORDS,
    INTENT_LABEL_MAP,
    INTENT_META,
    Event,
    LocalFilterProfile,
    ScanDiagnostics,
    canonical_model_family,
    canonical_tool_slug,
    classify_intent,
    resolve_reporting_tz,
    sanitize_short_prompt,
)
from adapters.declarative_jsonl import scan_declarative_mapping
from adapters.gemini_agy import scan_gemini_agy

SUBMISSION_ID_RE = re.compile(r"^[a-f0-9]{8,16}$")

DISPLAY_TOOL_NAMES = {
    "claude_code": ("Claude Code", "主力长会话主力工具"),
    "codex": ("Codex", "高强度推理与后台调度"),
    "antigravity": ("Antigravity / Gemini", "多步统筹与界面迭代"),
}


def percentage(count: int, total: int) -> float:
    return round(count / total * 100.0, 1) if total > 0 else 0.0


def _bucket_active_days(n: int) -> str:
    if n <= 7:
        return "1-7"
    if n <= 30:
        return "8-30"
    if n <= 90:
        return "31-90"
    if n <= 180:
        return "91-180"
    if n <= 365:
        return "181-365"
    return "365+"


def _bucket_turns(n: int) -> str:
    if n < 50:
        return "<50"
    if n < 200:
        return "50-200"
    if n < 1000:
        return "200-1k"
    if n < 5000:
        return "1k-5k"
    if n < 20000:
        return "5k-20k"
    return "20k+"


def _bucket_median_chars(c: int | None) -> str | None:
    if c is None:
        return None
    if c < 15:
        return "<15"
    if c < 40:
        return "15-40"
    if c < 100:
        return "40-100"
    if c < 300:
        return "100-300"
    return "300+"


def _bucket_eligible(n: int) -> str:
    if n < 5:
        return "<5"
    if n < 20:
        return "5-20"
    if n < 100:
        return "20-100"
    if n < 500:
        return "100-500"
    return "500+"


def _bucket_token_tier(total_tokens: int | None, available: bool) -> str:
    if not available or total_tokens is None:
        return "unavailable"
    if total_tokens < 10_000_000:
        return "<10M"
    if total_tokens < 100_000_000:
        return "10M-100M"
    if total_tokens < 1_000_000_000:
        return "100M-1B"
    if total_tokens < 10_000_000_000:
        return "1B-10B"
    if total_tokens < 100_000_000_000:
        return "10B-100B"
    return "100B+"


def _normalize_pct_dict(counts: dict[str, int]) -> dict[str, float]:
    total = sum(counts.values())
    if total <= 0:
        keys = list(counts.keys())
        return {k: (100.0 if i == len(keys) - 1 else 0.0) for i, k in enumerate(keys)}
    raw = {k: round(v / total * 100.0, 1) for k, v in counts.items()}
    diff = round(100.0 - sum(raw.values()), 1)
    if abs(diff) > 0:
        largest_k = max(counts.keys(), key=lambda k: counts[k])
        raw[largest_k] = round(max(0.0, min(100.0, raw[largest_k] + diff)), 1)
    return raw


def _compute_session_sequences(
    events: list[Event],
    tool_has_session_ids: dict[str, bool],
) -> tuple[dict | None, dict | None]:
    """Compute correction follow-up (STAT-01) and post-assistant nudge waits (STAT-02)."""
    by_sess: dict[str, list[tuple[int, Event]]] = defaultdict(list)
    for idx, ev in enumerate(events):
        if not ev.session_id or not tool_has_session_ids.get(ev.tool, bool(ev.session_id)):
            continue
        if ev.is_fork_dup is True or ev.is_subagent:
            continue
        if ev.role == "human" and ev.is_automated is True:
            continue
        by_sess[ev.session_id].append((idx, ev))

    eligible_corr = 0
    non_rework_corr = 0
    censored_corr = 0
    wait_secs: list[float] = []

    for seq in by_sess.values():
        # Preserve original order on ties
        seq.sort(key=lambda item: (item[1].ts.timestamp() if item[1].ts else float("inf"), item[0]))
        ordered = [item[1] for item in seq]

        # Classify human events once
        intents: dict[int, str] = {}
        for i, ev in enumerate(ordered):
            if ev.role == "human":
                intents[i] = classify_intent(ev.text, ev.has_attachment)

        # Evaluate STAT-01: rework turn -> intervening assistant -> next human turn
        human_positions = [i for i, ev in enumerate(ordered) if ev.role == "human"]
        for pos_idx, h_i in enumerate(human_positions):
            if intents[h_i] != "rework":
                continue
            if pos_idx + 1 >= len(human_positions):
                censored_corr += 1
                continue
            h_next = human_positions[pos_idx + 1]
            has_asst_between = any(ordered[k].role == "assistant" for k in range(h_i + 1, h_next))
            if not has_asst_between:
                censored_corr += 1
                continue
            eligible_corr += 1
            if intents[h_next] != "rework":
                non_rework_corr += 1

        # Evaluate STAT-02: last assistant completion -> nudge human prompt
        last_asst_dt: datetime | None = None
        for i, ev in enumerate(ordered):
            if ev.role == "assistant" and ev.ts is not None:
                last_asst_dt = ev.ts
            elif ev.role == "human":
                if intents.get(i) == "nudge" and ev.ts is not None and last_asst_dt is not None:
                    delta_s = (ev.ts - last_asst_dt).total_seconds()
                    if 0.0 <= delta_s <= 14 * 86400:
                        wait_secs.append(delta_s)
                # Reset until a new assistant output appears
                last_asst_dt = None

    rec_out = None
    if eligible_corr >= 5:
        rec_out = {
            "resolved": non_rework_corr,
            "total": eligible_corr,
            "censored": censored_corr,
            "pct": round(non_rework_corr / eligible_corr * 100.0, 1),
        }

    wait_out = None
    if len(wait_secs) >= 5:
        wait_mins = sorted(s / 60.0 for s in wait_secs)
        n = len(wait_secs)
        # Half-open intervals on unrounded seconds: [0, 600), [600, 1800), [1800, 3600), >=3600
        lt10 = sum(1 for s in wait_secs if s < 600.0)
        b10_30 = sum(1 for s in wait_secs if 600.0 <= s < 1800.0)
        b30_60 = sum(1 for s in wait_secs if 1800.0 <= s < 3600.0)
        ge60 = sum(1 for s in wait_secs if s >= 3600.0)
        wait_out = {
            "count": n,
            "all_events": n,
            "median_min": round(float(statistics.median(wait_mins)), 1),
            "p90_min": round(float(wait_mins[int(0.9 * (n - 1))]), 1),
            "over_1h_pct": round(ge60 / n * 100.0, 1),
            "buckets": [
                {"key": "lt_10m", "label": "<10 分钟", "count": lt10, "pct": round(lt10 / n * 100.0, 1)},
                {"key": "m10_30", "label": "10–30 分钟", "count": b10_30, "pct": round(b10_30 / n * 100.0, 1)},
                {"key": "m30_60", "label": "30–60 分钟", "count": b30_60, "pct": round(b30_60 / n * 100.0, 1)},
                {"key": "ge_60m", "label": ">=1 小时", "count": ge60, "pct": round(ge60 / n * 100.0, 1)},
            ],
        }

    return rec_out, wait_out


def _build_token_ledger(
    events: list[Event],
    diags: list[ScanDiagnostics],
    *,
    is_model_scope: bool = False,
) -> dict[str, Any] | None:
    """Strictly separate human-initiated, main background, and subagent/auto tokens (COL-04)."""
    if not any(d.has_token_data for d in diags) and not any(e.tokens_total is not None for e in events):
        return None

    human_direct = 0
    main_bg = 0
    subagent_tok = 0
    cache_read_sum = 0
    cache_denom = 0
    fork_removed = sum(d.fork_removed_tokens for d in diags)

    # Walk per session to separate human-triggered assistant tokens vs background-triggered ones
    by_sess: dict[str, list[tuple[int, Event]]] = defaultdict(list)
    for idx, ev in enumerate(events):
        if ev.is_fork_dup is True:
            continue
        key = ev.session_id or f"_nosess_{ev.tool}"
        by_sess[key].append((idx, ev))

    saw_any_measured = False
    for seq in by_sess.values():
        seq.sort(key=lambda item: (item[1].ts.timestamp() if item[1].ts else float("inf"), item[0]))
        cur_trigger_auto = False
        for _, ev in seq:
            if ev.role == "human" and not ev.is_subagent:
                cur_trigger_auto = bool(ev.is_automated is True)
            elif ev.role == "assistant" and ev.tokens_total is not None:
                saw_any_measured = True
                tok = max(0, int(ev.tokens_total))
                if ev.tokens_cache_read is not None:
                    cache_read_sum += max(0, int(ev.tokens_cache_read))
                    cache_denom += tok
                if ev.is_subagent or ev.is_automated is True:
                    subagent_tok += tok
                elif cur_trigger_auto:
                    main_bg += tok
                else:
                    human_direct += tok

    if not saw_any_measured:
        return None

    cache_pct = round(cache_read_sum / cache_denom * 100.0, 1) if cache_denom > 0 else None
    if is_model_scope:
        return {
            "available": True,
            "human_direct_tokens": human_direct,
            "subagent_tokens": subagent_tok,
            "grand_total_tokens": human_direct + subagent_tok,
            "cache_read_pct": cache_pct,
        }

    grand = human_direct + main_bg + subagent_tok
    return {
        "available": True,
        "human_direct_tokens": human_direct,
        "main_background_tokens": main_bg,
        "subagent_and_auto_tokens": subagent_tok,
        "grand_total_tokens": grand,
        "fork_removed_tokens": fork_removed,
        "cache_read_pct": cache_pct,
        "subagent_files": sum(d.subagent_units for d in diags),
        "subagent_msgs": sum(d.subagent_messages for d in diags),
    }


def _aggregate_node(
    events: list[Event],
    diags: list[ScanDiagnostics],
    forbidden_names: set[str],
    *,
    is_model_scope: bool = False,
    transition_min_count: int = 2,
) -> dict[str, Any]:
    tool_has_sess = {d.tool: d.has_session_ids for d in diags}

    # Eligible direct human turns drive time/frequency/intent metrics (IR-04)
    human_events = [
        ev for ev in events
        if ev.role == "human"
        and ev.is_automated is not True
        and not ev.is_subagent
        and ev.is_fork_dup is not True
    ]
    non_human_main = sum(
        1 for ev in events
        if ev.role == "human" and ev.is_automated is True and not ev.is_subagent
    )

    n = len(human_events)
    days: Counter[str] = Counter()
    months: Counter[str] = Counter()
    hourly = [0] * 24
    weekend_turns = 0
    late_night_turns = 0
    sessions: Counter[str] = Counter()
    chars: list[int] = []
    len_buckets: Counter[str] = Counter()
    img_count = 0
    intents: Counter[str] = Counter()
    frictions: Counter[str] = Counter()
    habit_hits: Counter[str] = Counter()
    short_prompt_counts: Counter[str] = Counter()
    sess_intent_histories: dict[str, list[tuple[int, Event, str]]] = defaultdict(list)

    for idx, ev in enumerate(human_events):
        if ev.ts is not None:
            days[ev.ts.strftime("%Y-%m-%d")] += 1
            months[ev.ts.strftime("%Y-%m")] += 1
            hr = ev.ts.hour
            hourly[hr] += 1
            if ev.ts.weekday() >= 5:
                weekend_turns += 1
            if hr >= 23 or hr < 5:
                late_night_turns += 1

        if ev.session_id:
            sessions[ev.session_id] += 1

        cl = len(ev.text)
        chars.append(cl)
        if cl < 15:
            len_buckets["<15"] += 1
        elif cl < 60:
            len_buckets["15-59"] += 1
        elif cl < 300:
            len_buckets["60-299"] += 1
        else:
            len_buckets[">=300"] += 1

        if ev.has_attachment:
            img_count += 1

        intent = classify_intent(ev.text, ev.has_attachment)
        intents[intent] += 1

        if ev.session_id and ev.ts is not None:
            sess_intent_histories[ev.session_id].append((idx, ev, intent))

        for fk, (_, pat) in FRICTION_PATTERNS.items():
            if pat.search(ev.text):
                frictions[fk] += 1

        for w in ALL_HABIT_WORDS:
            if w in ev.text:
                habit_hits[w] += ev.text.count(w)

        sp = sanitize_short_prompt(ev.text, forbidden_names)
        if sp is not None:
            short_prompt_counts[sp] += 1

    # Transitions across consecutive eligible human prompts in ordered sessions
    edges: Counter[tuple[str, str]] = Counter()
    for hist in sess_intent_histories.values():
        hist.sort(key=lambda item: (item[1].ts.timestamp(), item[0]))
        edges.update(pairwise(item[2] for item in hist))

    outgoing: Counter[str] = Counter()
    for (src, _), cnt in edges.items():
        outgoing[src] += cnt

    nudge_loop = percentage(edges[("nudge", "nudge")], outgoing["nudge"]) if outgoing["nudge"] > 0 else None
    rework_loop = percentage(edges[("rework", "rework")], outgoing["rework"]) if outgoing["rework"] > 0 else None
    rework_back = round(100.0 - rework_loop, 1) if rework_loop is not None else None

    cross_edges = [
        {
            "from_key": s,
            "from_label": INTENT_LABEL_MAP[s],
            "to_key": t,
            "to_label": INTENT_LABEL_MAP[t],
            "count": c,
            "prob_pct": percentage(c, outgoing[s]),
        }
        for (s, t), c in edges.most_common(12)
        if c >= transition_min_count and s != t
    ]

    active_days = len(days)
    month_keys = sorted(months.keys())
    sess_depths = list(sessions.values())
    median_chars = int(round(statistics.median(chars))) if chars else 0
    peak_hr = max(range(24), key=lambda i: hourly[i]) if n > 0 else 0

    recovery_info, wait_info = _compute_session_sequences(events, tool_has_sess)
    token_ledger = _build_token_ledger(events, diags, is_model_scope=is_model_scope)

    top_frictions = [
        {"label": FRICTION_PATTERNS[k][0], "count": int(frictions[k])}
        for k in FRICTION_PATTERNS
        if frictions[k] > 0
    ]
    if wait_info and wait_info["count"] > 0:
        top_frictions.append({"label": "说继续结果没动静", "count": int(wait_info["count"])})
    top_frictions.sort(key=lambda x: x["count"], reverse=True)
    top_frictions = top_frictions[:6]

    late_pct = percentage(late_night_turns, n)
    weekend_pct = percentage(weekend_turns, n)
    cache_pct = (token_ledger or {}).get("cache_read_pct")

    persona_tags: list[str] = []
    if n > 0:
        if late_pct >= 20.0:
            persona_tags.append(f"猫头鹰作息 · {late_pct}%")
        else:
            persona_tags.append(f"最活跃 {peak_hr:02d}:00")
        persona_tags.append(f"惜字如金 · {median_chars} 字" if median_chars <= 40 else f"中位 {median_chars} 字")
        deictic_total = sum(habit_hits[w] for w in DEICTIC_WORDS)
        if deictic_total >= 5:
            persona_tags.append(f"暗号选手 · {deictic_total} 次")
        if cache_pct is not None and cache_pct >= 80.0:
            persona_tags.append(f"缓存省下 {cache_pct}%")
        if recovery_info is not None:
            persona_tags.append(f"挑刺拉回 {recovery_info['pct']}%")

    return {
        "turns": n,
        "active_days": active_days,
        "month_range": [month_keys[0], month_keys[-1]] if month_keys else [],
        "avg_turns_per_day": round(n / active_days, 1) if active_days else 0.0,
        "peak_day_turns": max(days.values()) if days else 0,
        "sessions": len(sessions),
        "median_session_turns": int(round(statistics.median(sess_depths))) if sess_depths else 0,
        "max_session_turns": max(sess_depths) if sess_depths else 0,
        "hourly_24": hourly,
        "peak_hour": peak_hr,
        "late_night_pct": late_pct,
        "weekend_pct": weekend_pct,
        "monthly": [{"month": m, "turns": int(months[m])} for m in month_keys],
        "persona_tags": persona_tags,
        "channel_activity": {
            "human_turns": n,
            "main_non_human_turns": non_human_main,
            "subagent_or_auto_units": sum(d.subagent_units for d in diags),
        },
        "prompt_style": {
            "median_chars": median_chars,
            "short_pct": percentage(len_buckets["<15"] + len_buckets["15-59"], n),
            "long_pct": percentage(len_buckets[">=300"], n),
            "image_pct": percentage(img_count, n),
            "image_count": img_count,
            "buckets": [
                {"label": lbl, "count": len_buckets[k], "pct": percentage(len_buckets[k], n)}
                for k, lbl in (("<15", "<15 字"), ("15-59", "15-59 字"), ("60-299", "60-299 字"), (">=300", ">=300 字"))
            ],
        },
        "intent_split": [
            {"key": k, "label": lbl, "count": int(intents[k]), "pct": percentage(intents[k], n)}
            for k, lbl in INTENT_META
        ],
        "top_prompts": [{"text": t, "count": c} for t, c in short_prompt_counts.most_common(10)],
        "signifier_chain": {
            "anchors": [
                {"word": w, "count": int(habit_hits[w]), "pct": percentage(habit_hits[w], n)}
                for w in sorted(HABIT_WORDS, key=habit_hits.__getitem__, reverse=True)
            ],
            "total_deictic_hits": sum(habit_hits[w] for w in DEICTIC_WORDS),
            "transitions": {
                "top_edges": cross_edges[:6],
                "nudge_loop_pct": nudge_loop,
                "rework_loop_pct": rework_loop,
                "rework_back_to_flow_pct": rework_back,
            },
        },
        "correction_recovery": recovery_info,
        "token_ledger": token_ledger,
        "silent_waits": wait_info,
        "top_frictions": top_frictions,
    }


def export_public_submission(local_data: dict[str, Any], submission_id: str) -> dict[str, Any]:
    """Single-function allowlist exporter emitting strictly coarse public_submission.v2 JSON."""
    if not SUBMISSION_ID_RE.fullmatch(submission_id):
        raise ValueError("submission_id must match ^[a-f0-9]{8,16}$")

    ov = local_data["overall"]
    turns = int(ov["turns"])
    hourly = ov.get("hourly_24") or [0] * 24

    band_counts = {
        "morning_06_11": sum(int(hourly[h]) for h in range(6, 12)),
        "afternoon_12_17": sum(int(hourly[h]) for h in range(12, 18)),
        "evening_18_22": sum(int(hourly[h]) for h in range(18, 23)),
        "late_night_23_05": int(hourly[23]) + sum(int(hourly[h]) for h in range(0, 6)),
    }
    time_bands_pct = _normalize_pct_dict(band_counts)

    # Intent mix: collapse internal 9-way into closed 7-way public taxonomy; fold sparse <5 counts into other
    raw_intents = {item["key"]: int(item["count"]) for item in (ov.get("intent_split") or [])}
    if turns < 20:
        intent_mix_pct = {
            "direct_task": None,
            "discuss_plan": None,
            "review_fix": None,
            "inspect_check": None,
            "nudge_continue": None,
            "approval": None,
            "other": None,
        }
    else:
        mapped = {
            "direct_task": raw_intents.get("build", 0) + raw_intents.get("relay", 0),
            "discuss_plan": raw_intents.get("discuss", 0),
            "review_fix": raw_intents.get("rework", 0) + raw_intents.get("debug", 0),
            "inspect_check": raw_intents.get("visual_dump", 0),
            "nudge_continue": raw_intents.get("nudge", 0),
            "approval": raw_intents.get("confirm", 0),
            "other": raw_intents.get("other", 0),
        }
        for k in list(mapped.keys()):
            if k != "other" and mapped[k] < 5:
                mapped["other"] += mapped[k]
                mapped[k] = 0
        intent_mix_pct = _normalize_pct_dict(mapped)

    # Tokens & subagent leverage
    tl = ov.get("token_ledger") or {}
    if tl.get("available") and tl.get("grand_total_tokens") is not None:
        grand = int(tl["grand_total_tokens"])
        token_tier = _bucket_token_tier(grand, True)
        if grand > 0:
            auto_tok = int(tl.get("main_background_tokens") or 0) + int(tl.get("subagent_and_auto_tokens") or 0)
            subagent_share_pct = round(auto_tok / grand * 100.0, 1)
        else:
            subagent_share_pct = 0.0
    else:
        token_tier = "unavailable"
        subagent_share_pct = None

    # Waits: require >= 20 valid waits publicly to prevent small-bucket reidentification (PRIV-01)
    sw = ov.get("silent_waits")
    wait_buckets_pct = None
    if isinstance(sw, dict) and int(sw.get("count") or 0) >= 20 and sw.get("buckets"):
        wcounts = {b["key"]: int(b["count"]) for b in sw["buckets"] if "key" in b}
        if len(wcounts) == 4 and all(k in wcounts for k in ("lt_10m", "m10_30", "m30_60", "ge_60m")):
            wait_buckets_pct = _normalize_pct_dict(wcounts)

    # Correction follow-up
    rec = ov.get("correction_recovery")
    corr_out = None
    if isinstance(rec, dict) and int(rec.get("total") or 0) >= 5:
        corr_out = {
            "eligible_bucket": _bucket_eligible(int(rec["total"])),
            "non_rework_next_turn_pct": round(float(rec["pct"]), 1) if rec.get("pct") is not None else None,
        }

    # Canonicalized tools & model families (zero raw model strings, zero raw paths!)
    tools = sorted({canonical_tool_slug(hk) for hk in local_data.get("harnesses", {}).keys()})
    if not tools:
        tools = ["custom"]

    model_families_set: set[str] = set()
    for hv in local_data.get("harnesses", {}).values():
        model_names = list((hv.get("models") or {}).keys()) + list(hv.get("observed_models") or [])
        for raw_m in model_names:
            fam = canonical_model_family(raw_m)
            if fam:
                model_families_set.add(fam)

    return {
        "schema_version": "2.0.0",
        "submission_id": submission_id,
        "active_months_count": len(ov.get("monthly") or []),
        "active_days_bucket": _bucket_active_days(int(ov["active_days"])),
        "human_turns_bucket": _bucket_turns(turns),
        "time_bands_pct": time_bands_pct,
        "weekend_share_pct": round(float(ov["weekend_pct"]), 1) if turns > 0 else None,
        "median_prompt_chars_bucket": _bucket_median_chars(int(ov["prompt_style"]["median_chars"])) if turns > 0 else None,
        "subagent_share_pct": subagent_share_pct,
        "token_tier": token_tier,
        "tools": tools,
        "model_families": sorted(model_families_set),
        "intent_mix_pct": intent_mix_pct,
        "wait_buckets_pct": wait_buckets_pct,
        "correction_followup": corr_out,
    }


def analyze_sources(
    *,
    sources: list[str],
    mapping_paths: list[Path],
    filters_path: Path | None,
    tz_spec: str,
    submission_id: str,
    source_roots: dict[str, Path] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    report_tz = resolve_reporting_tz(tz_spec)
    profile = LocalFilterProfile.load(filters_path)
    roots = source_roots or {}

    all_events: list[Event] = []
    diags_by_tool: dict[str, ScanDiagnostics] = {}
    events_by_tool: dict[str, list[Event]] = {}
    tool_meta: dict[str, tuple[str, str]] = {}

    builtin_scanners = {
        "claude_code": scan_claude_code,
        "codex": scan_codex,
        "antigravity": scan_gemini_agy,
    }
    for sname in sources:
        if sname in builtin_scanners:
            evs, diag = builtin_scanners[sname](roots.get(sname), report_tz=report_tz, profile=profile)
            if diag.files_scanned > 0 or evs:
                events_by_tool[diag.tool] = evs
                diags_by_tool[diag.tool] = diag
                all_events.extend(evs)
                d_label, d_tag = DISPLAY_TOOL_NAMES.get(diag.tool, (diag.display_name, ""))
                tool_meta[diag.tool] = (d_label, d_tag)

    for mp in mapping_paths:
        evs, diag = scan_declarative_mapping(mp, report_tz=report_tz, profile=profile)
        events_by_tool[diag.tool] = evs
        diags_by_tool[diag.tool] = diag
        all_events.extend(evs)
        tool_meta[diag.tool] = (diag.display_name, "自定义工具记录")

    forbidden_names: set[str] = set()
    for env_k in ("USERNAME", "USER"):
        v = (os.environ.get(env_k) or "").strip().casefold()
        if len(v) >= 3:
            forbidden_names.add(v)

    overall_summary = _aggregate_node(
        all_events,
        list(diags_by_tool.values()),
        forbidden_names,
        transition_min_count=2,
    )

    harnesses_out: dict[str, Any] = {}
    for h_key, h_events in events_by_tool.items():
        h_diag = diags_by_tool[h_key]
        h_summary = _aggregate_node(h_events, [h_diag], forbidden_names, transition_min_count=2)

        # Build per-model breakdown if multiple or named models appear
        by_model_events: dict[str, list[Event]] = defaultdict(list)
        # Attribute each human turn's model using session-forward or direct assistant tracking
        last_model_by_sess: dict[str, str] = {}
        for ev in h_events:
            if ev.model and ev.model != "unknown":
                if ev.session_id:
                    last_model_by_sess[ev.session_id] = ev.model
                by_model_events[ev.model].append(ev)
            elif ev.role == "human" and ev.session_id and ev.session_id in last_model_by_sess:
                by_model_events[last_model_by_sess[ev.session_id]].append(ev)

        models_out: dict[str, Any] = {}
        for m_name, m_evs in sorted(by_model_events.items(), key=lambda kv: len(kv[1]), reverse=True):
            if m_name == "unknown":
                continue
            m_sum = _aggregate_node(m_evs, [h_diag], forbidden_names, is_model_scope=True, transition_min_count=2)
            if m_sum["turns"] >= 5 or (m_sum["token_ledger"] and (m_sum["token_ledger"].get("grand_total_tokens") or 0) > 0):
                models_out[m_name] = {"label": m_name, "summary": m_sum}

        label, tagline = tool_meta.get(h_key, (h_key, ""))
        observed_models = sorted({m for m in by_model_events.keys() if m and m != "unknown"})
        harnesses_out[h_key] = {
            "label": label,
            "tagline": tagline,
            "diagnostics": h_diag.to_dict(),
            "summary": h_summary,
            "models": models_out,
            "observed_models": observed_models,
        }

    local_data = {
        "schema_version": "2.0.0-local",
        "generated_at": datetime.now(report_tz).strftime("%Y-%m-%d"),
        "overall": overall_summary,
        "harnesses": harnesses_out,
        "diagnostics": [d.to_dict() for d in diags_by_tool.values()],
    }
    public_data = export_public_submission(local_data, submission_id)
    return local_data, public_data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze local AI agent logs into local journal & public v2 JSON.")
    parser.add_argument("--sources", default="auto", help="Comma-separated built-ins: claude_code,codex,antigravity or auto")
    parser.add_argument("--mapping", action="append", default=[], type=Path, help="Declarative custom mapping JSON file")
    parser.add_argument("--filters", type=Path, default=None, help="Optional local_filters.json path")
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "out", help="Output directory (gitignored)")
    parser.add_argument("--tz", default="local", help="Reporting timezone ('local', 'UTC', or IANA tz)")
    parser.add_argument("--submission-id", default=None, help="Optional opaque hex submission ID (8-16 chars)")
    args = parser.parse_args(argv)

    sub_id = args.submission_id if args.submission_id is not None else secrets.token_hex(6)
    if not SUBMISSION_ID_RE.fullmatch(sub_id):
        print("ERROR: --submission-id must match ^[a-f0-9]{8,16}$", file=sys.stderr)
        return 1

    if args.sources.strip().lower() == "auto":
        src_list = ["claude_code", "codex", "antigravity"]
    elif not args.sources.strip() or args.sources.strip().lower() == "none":
        src_list = []
    else:
        src_list = [s.strip() for s in args.sources.split(",") if s.strip()]

    local_data, public_data = analyze_sources(
        sources=src_list,
        mapping_paths=args.mapping,
        filters_path=args.filters,
        tz_spec=args.tz,
        submission_id=sub_id,
    )

    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    local_path = out_dir / "local_journal_data.json"
    public_path = out_dir / "public_submission.json"

    local_path.write_text(json.dumps(local_data, ensure_ascii=False, indent=2), encoding="utf-8")
    public_path.write_text(json.dumps(public_data, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Wrote {local_path}")
    print(f"Wrote {public_path}")
    for d in local_data["diagnostics"]:
        print(
            f"  [{d['tool']}] files={d['files_scanned']} accepted={d['accepted']} "
            f"skipped_oversized={d['skipped_oversized']} skipped_invalid={d['skipped_invalid']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
