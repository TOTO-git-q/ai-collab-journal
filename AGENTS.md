# Agent Execution Protocol (`AGENTS.md`)

Any AI coding agent (Claude Code, Codex, Antigravity, Cursor, OpenCode, Aider, etc.) should follow these two consent gates strictly when helping a user generate their AI Collab Journal.

## Core Privacy & Safety Rules
1. **Never fabricate metrics**. Every number must come from running the local scripts in this repository.
2. **Never execute untrusted AI-generated Python adapters** for custom tools. Always inspect structure safely via `scripts/peek_schema.py` and write a **declarative JSON mapping** consumed by `adapters/declarative_jsonl.py`.
3. **Never touch `submissions/` or run `git` / `gh pr`** without completing Gate 2 below.

---

## Gate 1: Discover Sources & Ask Local Scan Consent
1. Run read-only discovery:
   ```bash
   python scripts/discover.py
   ```
   (This inspects only file counts and MB sizes without reading conversation content.)
2. Tell the user clearly:
   - What tools were detected (`claude_code`, `codex`, `antigravity`, etc.).
   - That running the local analyzer will **read their selected local conversation logs in memory** solely to compute statistics locally (`out/local_journal_data.json`, `out/my_ai_journal.html`), and **zero raw conversation text or paths** leave their machine.
   - Ask which detected tools they want to include, and whether they want to include any custom CLI/IDE log folder or file (e.g., `dsh`, OpenCode, Cursor export).
3. Wait for explicit confirmation before scanning.

---

## Custom Harness Onboarding (Optional Declarative Mapping)
If the user points to an unsupported tool log (e.g., `dsh`):
1. Run the prompt-injection-safe schema peeker on one user-chosen regular file:
   ```bash
   python scripts/peek_schema.py --file "<user-selected-file>" --write-local-map out/peek_keymap.local.json
   ```
   Note: `peek_schema.py` emits only structural types, recognized field names, and opaque placeholders (`key_01`, `tbl_01`) with zero raw string values.
2. Inspect `out/peek_keymap.local.json` only if needed to match placeholders back to exact JSON field names, and write a declarative mapping file to `adapters/local_<tool>.json` (gitignored) following [ADAPTER_SPEC.md](ADAPTER_SPEC.md) and [adapters/custom_mapping.example.json](adapters/custom_mapping.example.json).

---

## Generate Local Journal & Poster
Run:
```bash
python scripts/run.py --sources auto
# Or with custom declarative mappings:
# python scripts/run.py --sources claude_code,codex --mapping adapters/local_dsh.json
```
Tell the user the local file paths:
- Interactive 3D Hand-Drawn Journal HTML: `out/my_ai_journal.html`
- Unified Poster PNG (if Chromium/Playwright is available): `out/my_ai_journal_card.png`

---

## Gate 2: Optional Community Submission Consent
Only if the user expresses interest in sharing anonymous aggregate stats with `submissions/`:
1. Run the strict local privacy & schema verifier:
   ```bash
   python scripts/verify_privacy.py --check-local-user out/public_submission.json
   ```
2. Display the **entire contents** of `out/public_submission.json` directly to the user for review. (Note that it intentionally excludes exact 24-hour vectors, exact dates, top short phrases, wait observations `<20`, raw model names, and any free text.)
3. Inform the user honestly: **opening a public GitHub Pull Request links their GitHub account to this submitted JSON record**.
4. Only after explicit user confirmation (`Yes`), copy `out/public_submission.json` to `submissions/<submission_id>.json` (where `<submission_id>` matches `submission_id` inside the JSON) and open a single-file PR touching only that path.
