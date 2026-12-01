#!/usr/bin/env python3
"""One-command orchestrator: analyze local logs -> verify privacy -> render 3D HTML (& optional PNG)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.analyze import main as analyze_main
from scripts.render_journal import main as render_main
from scripts.verify_privacy import main as verify_main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate local AI Collab Journal HTML, PNG, and public submission.")
    parser.add_argument("--sources", default="auto", help="Comma-separated built-ins or 'auto' / 'none'")
    parser.add_argument("--mapping", action="append", default=[], help="Path to custom declarative mapping JSON")
    parser.add_argument("--filters", default=None, help="Optional local filter JSON path")
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "out", help="Output directory")
    parser.add_argument("--tz", default="local", help="Reporting timezone ('local', 'UTC', or IANA)")
    parser.add_argument("--submission-id", default=None, help="Opaque hex ID (8-16 chars)")
    parser.add_argument("--no-png", action="store_true", help="Skip optional headless browser PNG export")
    args = parser.parse_args(argv)

    analyze_argv = ["--sources", args.sources, "--out-dir", str(args.out_dir), "--tz", args.tz]
    for mp in args.mapping:
        analyze_argv.extend(["--mapping", mp])
    if args.filters:
        analyze_argv.extend(["--filters", args.filters])
    if args.submission_id:
        analyze_argv.extend(["--submission-id", args.submission_id])

    rc = analyze_main(analyze_argv)
    if rc != 0:
        return rc

    public_json = args.out_dir / "public_submission.json"
    local_json = args.out_dir / "local_journal_data.json"

    rc = verify_main(["--check-local-user", str(public_json)])
    if rc != 0:
        return rc

    render_argv = ["--input", str(local_json), "--out-dir", str(args.out_dir)]
    if args.no_png:
        render_argv.append("--no-png")
    return render_main(render_argv)


if __name__ == "__main__":
    raise SystemExit(main())
