#!/usr/bin/env python3
"""End-to-end verification tests for ai-collab-journal (pure Python stdlib unittest)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from adapters.claude_code import scan_claude_code
from adapters.common import Event, LocalFilterProfile, ScanDiagnostics, canonical_model_family
from adapters.declarative_jsonl import scan_declarative_mapping
from adapters.gemini_agy import scan_gemini_agy
from scripts.analyze import _aggregate_node, analyze_sources
from scripts.peek_schema import PeekError, inspect_file_schema
from scripts.render_journal import render_journal_html
from scripts.verify_privacy import ValidationError, validate_submission_bytes


class EndToEndTests(unittest.TestCase):
    def test_01_single_harness_tokenless_declarative_dsh(self) -> None:
        """Tokenless custom harness (dsh) declarative mapping -> HTML + coarse public JSON v2."""
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            log_path = tdir / "dsh_history.jsonl"
            records = [
                {"ts": "2026-10-01T23:30:00Z", "role": "user", "content": "帮我看看这段代码", "session": "s1", "model": "deepseek-chat"},
                {"ts": "2026-10-01T23:31:00Z", "role": "assistant", "content": "好的，我看一下。", "session": "s1", "model": "deepseek-chat"},
                {"ts": "2026-10-02T09:15:00Z", "role": "user", "content": "继续", "session": "s1"},
                {"ts": "2026-10-02T09:16:00Z", "role": "assistant", "content": "已继续完成。", "session": "s1"},
                {"ts": "2026-10-03T14:20:00Z", "role": "user", "content": "还是不行，太丑了", "session": "s1"},
                {"ts": "2026-10-03T14:22:00Z", "role": "assistant", "content": "已重新调整。", "session": "s1"},
                {"ts": "2026-10-03T14:25:00Z", "role": "user", "content": "可以了", "session": "s1"},
            ]
            log_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records), encoding="utf-8")

            mapping_path = tdir / "local_dsh.json"
            mapping_path.write_text(
                json.dumps(
                    {
                        "tool_slug": "dsh",
                        "display_name": "DSH Custom Shell",
                        "format": "jsonl",
                        "paths": [str(log_path)],
                        "ts_path": "ts",
                        "role_path": "role",
                        "text_path": "content",
                        "session_path": "session",
                        "model_path": "model",
                        "tokens_total_path": None,
                    }
                ),
                encoding="utf-8",
            )

            local_data, public_data = analyze_sources(
                sources=[],
                mapping_paths=[mapping_path],
                filters_path=None,
                tz_spec="UTC",
                submission_id="deadbeef",
            )
            self.assertEqual(local_data["overall"]["turns"], 4)
            self.assertIsNone(local_data["overall"]["token_ledger"])
            self.assertEqual(public_data["token_tier"], "unavailable")
            self.assertIsNone(public_data["subagent_share_pct"])
            self.assertIsNone(public_data["wait_buckets_pct"])
            self.assertEqual(public_data["tools"], ["custom"])
            self.assertEqual(public_data["model_families"], ["deepseek"])

            pub_bytes = json.dumps(public_data, ensure_ascii=False).encode("utf-8")
            validate_submission_bytes(pub_bytes, filename="deadbeef.json", check_filename=True)

            out_html = tdir / "dsh_journal.html"
            render_journal_html(local_data, out_html)
            html_txt = out_html.read_text(encoding="utf-8")
            self.assertIn("DSH Custom Shell", html_txt)

    def test_02_stat_accuracy_zero_tokens_recovery_and_wait_boundaries(self) -> None:
        """Verify 0 measured tokens stays 0 (not 1), STAT-01 needs intervening assistant, STAT-02 exact 60m."""
        tz = timezone.utc
        base_dt = datetime(2026, 11, 1, 10, 0, 0, tzinfo=tz)
        evs: list[Event] = []

        # Rework recovery: sA has rework -> NO intervening assistant -> topic change (must NOT count as resolved!)
        evs.append(Event(tool="claude_code", ts=base_dt, role="human", text="draft", session_id="claude_code:sA", is_automated=False))
        evs.append(Event(tool="claude_code", ts=base_dt + timedelta(minutes=1), role="human", text="不对重来", session_id="claude_code:sA", is_automated=False))
        evs.append(Event(tool="claude_code", ts=base_dt + timedelta(minutes=2), role="human", text="换个话题", session_id="claude_code:sA", is_automated=False))

        # 5 valid eligible rework recoveries WITH intervening assistant turns -> 4 resolved, 1 repeated rework (80.0%)
        for idx in range(5):
            st = base_dt + timedelta(hours=idx + 1)
            evs.append(Event(tool="claude_code", ts=st, role="human", text="不对重来", session_id=f"claude_code:s{idx}", is_automated=False))
            evs.append(Event(tool="claude_code", ts=st + timedelta(minutes=1), role="assistant", text="", model="claude-sonnet-4", tokens_total=0, session_id=f"claude_code:s{idx}", is_automated=False))
            next_txt = "还是不行" if idx == 0 else "继续做下一步"
            evs.append(Event(tool="claude_code", ts=st + timedelta(minutes=61 if idx == 4 else 5), role="human", text=next_txt, session_id=f"claude_code:s{idx}", is_automated=False))

        st5 = base_dt + timedelta(hours=8)
        evs.append(Event(tool="claude_code", ts=st5, role="assistant", text="", model="claude-sonnet-4", tokens_total=0, session_id="claude_code:s5", is_automated=False))
        evs.append(Event(tool="claude_code", ts=st5 + timedelta(minutes=60), role="human", text="继续", session_id="claude_code:s5", is_automated=False))

        diag = ScanDiagnostics(
            tool="claude_code",
            display_name="Claude Code",
            files_scanned=1,
            accepted=len(evs),
            has_token_data=True,
            has_session_ids=True,
            has_assistant_timestamps=True,
        )
        summary = _aggregate_node(evs, [diag], set())

        self.assertEqual(summary["token_ledger"]["grand_total_tokens"], 0)
        self.assertEqual(summary["correction_recovery"]["total"], 5)
        self.assertEqual(summary["correction_recovery"]["resolved"], 4)
        self.assertEqual(summary["correction_recovery"]["pct"], 80.0)
        wait_map = {b["key"]: b["count"] for b in summary["silent_waits"]["buckets"]}
        self.assertEqual(wait_map["ge_60m"], 2)

    def test_03_peek_schema_no_raw_values_and_root_boundary(self) -> None:
        """peek_schema.py shows real field names & types without printing values, truncates long keys, enforces --root."""
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            sample = tdir / "custom.jsonl"
            long_key = "custom_" + ("x" * 90)
            row = {
                "timestamp": "2026-11-01T12:00:00Z",
                "role": "user",
                long_key: "secret user message body https://private.example",
                "content": "do not leak me",
            }
            sample.write_text(json.dumps(row) + "\n", encoding="utf-8")

            summary = inspect_file_schema(sample, root=tdir)
            dumped = json.dumps(summary)
            self.assertNotIn("secret user message body", dumped)
            self.assertNotIn("do not leak me", dumped)
            self.assertNotIn("private.example", dumped)
            self.assertIn("timestamp", dumped)
            self.assertIn("custom_" + ("x" * 57) + "...", dumped)

            outside_dir = Path(tempfile.mkdtemp())
            try:
                outside_file = outside_dir / "outside.jsonl"
                outside_file.write_text('{"ts": 1}\n', encoding="utf-8")
                with self.assertRaises(PeekError):
                    inspect_file_schema(outside_file, root=tdir)
            finally:
                outside_file.unlink(missing_ok=True)
                outside_dir.rmdir()

    def test_04_verify_privacy_rejects_adversarial_inputs(self) -> None:
        """verify_privacy.py rejects duplicate keys, NaN, raw models, extra fields, and oversized blobs."""
        valid = json.loads((REPO_ROOT / "submissions" / "a1b2c3d4.json").read_text(encoding="utf-8"))

        dup_bytes = '{"schema_version":"2.0.0","submission_id":"a1b2c3d4","submission_id":"a1b2c3d4"}'.encode("utf-8")
        with self.assertRaises(ValidationError):
            validate_submission_bytes(dup_bytes)

        bad_extra = json.loads(json.dumps(valid))
        bad_extra["notes"] = "free text leak"
        with self.assertRaises(ValidationError):
            validate_submission_bytes(json.dumps(bad_extra).encode("utf-8"))

        bad_model = json.loads(json.dumps(valid))
        bad_model["model_families"] = ["claude-3-7-sonnet-my-custom-endpoint"]
        with self.assertRaises(ValidationError):
            validate_submission_bytes(json.dumps(bad_model).encode("utf-8"))

        bad_sum = json.loads(json.dumps(valid))
        bad_sum["time_bands_pct"]["morning_06_11"] = 99.0
        with self.assertRaises(ValidationError):
            validate_submission_bytes(json.dumps(bad_sum).encode("utf-8"))

        with self.assertRaises(ValidationError):
            validate_submission_bytes(json.dumps(valid).encode("utf-8"), filename="deadbeef.json", check_filename=True)

        with self.assertRaises(ValidationError):
            validate_submission_bytes(b"{" + b" " * 33000 + b"}")

    def test_05_adapters_real_agy_sessions_and_synthetic_skip(self) -> None:
        """Verify Antigravity USER_INPUT/PLANNER_RESPONSE format, json_sessions fallback_sid, and Claude <synthetic> skip."""
        profile = LocalFilterProfile.load(None)
        self.assertEqual(canonical_model_family("deepseek-reasoner"), "deepseek")

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)

            # 1. Antigravity transcript.jsonl real schema
            agy_dir = tdir / "agy_brain" / "conv123" / ".system_generated" / "logs"
            agy_dir.mkdir(parents=True)
            agy_rows = [
                {"type": "USER_INPUT", "created_at": "2026-11-10T10:00:00Z", "userInput": "检查这个报错"},
                {
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-11-10T10:01:00Z",
                    "model": "gemini-3-pro",
                    "input_tokens": 100,
                    "cache_read_tokens": 80,
                    "output_tokens": 20,
                    "content": "giant assistant response text should not stay in memory",
                },
            ]
            (agy_dir / "transcript.jsonl").write_text("\n".join(json.dumps(r) for r in agy_rows), encoding="utf-8")
            agy_evs, agy_diag = scan_gemini_agy(tdir / "agy_brain", report_tz=timezone.utc, profile=profile)
            self.assertEqual(agy_diag.accepted, 2)
            self.assertTrue(agy_diag.has_token_data)
            self.assertEqual(agy_evs[1].tokens_total, 200)
            self.assertEqual(agy_evs[1].tokens_cache_read, 80)
            self.assertEqual(agy_evs[1].text, "")

            # 2. Declarative json_sessions outer session_id inheritance
            sess_file = tdir / "sessions.json"
            sess_file.write_text(
                json.dumps([
                    {
                        "id": "outer_42",
                        "messages": [
                            {"ts": "2026-11-10T10:00:00Z", "role": "user", "text": "hello"},
                            {"ts": "2026-11-10T10:01:00Z", "role": "assistant", "text": "verbose reply"},
                        ],
                    }
                ]),
                encoding="utf-8",
            )
            map_file = tdir / "sess_map.json"
            map_file.write_text(
                json.dumps({
                    "tool_slug": "custom",
                    "format": "json_sessions",
                    "paths": [str(sess_file)],
                    "session_path": "id",
                    "messages_path": "messages",
                    "ts_path": "ts",
                    "role_path": "role",
                    "text_path": "text",
                }),
                encoding="utf-8",
            )
            sess_evs, sess_diag = scan_declarative_mapping(map_file, report_tz=timezone.utc, profile=profile)
            self.assertTrue(sess_diag.has_session_ids)
            self.assertEqual(sess_evs[0].session_id, "custom:outer_42")
            self.assertEqual(sess_evs[1].text, "")

            # 3. Claude Code skips <synthetic> assistant records cleanly
            cl_dir = tdir / "claude_proj" / "proj1"
            cl_dir.mkdir(parents=True)
            cl_rows = [
                {"type": "user", "sessionId": "s1", "uuid": "u1", "timestamp": "2026-11-10T10:00:00Z", "message": {"content": "hi"}},
                {"type": "assistant", "sessionId": "s1", "uuid": "a1", "timestamp": "2026-11-10T10:01:00Z", "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "nope"}]}},
            ]
            (cl_dir / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in cl_rows), encoding="utf-8")
            cl_evs, cl_diag = scan_claude_code(tdir / "claude_proj", report_tz=timezone.utc, profile=profile)
            self.assertEqual(len(cl_evs), 1)
            self.assertEqual(cl_diag.skipped_unsupported, 1)


if __name__ == "__main__":
    unittest.main()
