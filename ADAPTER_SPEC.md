# Custom Harness Adapter & Declarative Mapping Spec

Instead of writing custom executable code for every tool export (`dsh`, OpenCode, Cursor JSON exports, ChatGPT exports, etc.), describe your file layout with a **declarative JSON mapping** executed safely by `adapters/declarative_jsonl.py`.

## Declarative Mapping JSON Fields

See [adapters/custom_mapping.example.json](adapters/custom_mapping.example.json).

| Field | Required | Description |
| --- | --- | --- |
| `tool_slug` | Yes | Lowercase identifier (e.g., `dsh`, `opencode`, `cursor`). Canonicalized in public exports. |
| `display_name` | No | Label displayed in your local HTML journal tabs and cards. |
| `format` | Yes | One of `jsonl`, `json_array`, `json_sessions`, `csv`. |
| `paths` | Yes | Array of user-selected file paths or globs (supports `~`). Symlinks escaping the root are skipped. |
| `ts_path` | Yes | Dot-path to timestamp (ISO-8601 string or numeric Unix epoch in s/ms/us/ns). |
| `role_path` | Yes | Dot-path to speaker role (`"user"` / `"assistant"` etc.). |
| `text_path` | Yes | Dot-path to message text or array of content blocks. |
| `human_roles` | No | Values in `role_path` treated as human turns (default `["user", "human"]`). |
| `assistant_roles` | No | Values in `role_path` treated as assistant turns (default `["assistant", "model", "ai"]`). |
| `session_path` | No | Dot-path to session/conversation ID (enables session depth, wait gaps, and correction follow-ups). |
| `messages_path` | No | For `json_sessions`, dot-path to the message array inside each session object (default `"messages"`). |
| `model_path` | No | Dot-path to model identifier (maps cleanly into local model breakdown). |
| `tokens_total_path` | No | Dot-path to total tokens per assistant event (`null` hides token modules gracefully). |
| `tokens_cache_read_path` | No | Dot-path to cache-read tokens (optional). |
| `is_subagent_path` | No | Dot-path to boolean/truthy flag marking subagent or background work. |

## Normalized Internal Event Contract

Every built-in adapter (`claude_code`, `codex`, `antigravity`) and `declarative_jsonl.py` emits standard `Event` objects:
- **3 minimal required fields**: `ts` (normalized to a single reporting timezone), `role` (`"human" | "assistant" | "system"`), `text`.
- **Optional enrichment**: `session_id`, `event_id`, `model`, `tokens_total`, `tokens_cache_read`, `is_automated` (`True | False | None`), `is_subagent` (`bool`), `is_fork_dup` (`bool | None`), `has_attachment` (`bool`).

When optional fields are absent (for example, `tokens_total_path: null` or `session_path: null`), `scripts/analyze.py` emits `null` rather than guessing `0` or `1`, and `scripts/render_journal.py` collapses those cards automatically.
