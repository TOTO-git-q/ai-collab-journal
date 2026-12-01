#!/usr/bin/env python3
"""Render offline Warm Hand-Drawn Illustrated Journal HTML (+ optional PNG export).

Pure Python stdlib only for HTML generation; Pillow is NOT required because watercolor
assets in `assets/watercolor/` are pre-keyed RGBA PNGs. Optional Playwright or system
Chrome/Edge/Chromium CLI is imported/discovered lazily only for headless PNG export.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent


def _png_data_uri(path: Path) -> str:
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def find_browser() -> str | None:
    """Discover Chrome, Edge, or Chromium across Windows, macOS, and Linux."""
    candidates: list[Path] = []
    if sys.platform.startswith("win"):
        local_app = os.environ.get("LOCALAPPDATA", "")
        prog_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        prog = os.environ.get("ProgramFiles", r"C:\Program Files")
        for base in [local_app, prog, prog_x86]:
            if not base:
                continue
            bp = Path(base)
            candidates.extend([
                bp / "Google" / "Chrome" / "Application" / "chrome.exe",
                bp / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                bp / "Chromium" / "Application" / "chrome.exe",
            ])
    elif sys.platform == "darwin":
        candidates.extend([
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
        ])

    for cand in candidates:
        if cand.is_file():
            return str(cand)

    for cmd in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "chrome"):
        found = shutil.which(cmd)
        if found:
            return found
    return None


def _export_png_via_playwright(html_path: Path, png_path: Path, browser_exe: str | None) -> bool:
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError:
        return False

    launch_kwargs: dict[str, Any] = {
        "headless": True,
        "args": ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"],
    }
    if browser_exe:
        launch_kwargs["executable_path"] = browser_exe

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(**launch_kwargs)
            page = browser.new_page(viewport={"width": 1240, "height": 960}, device_scale_factor=2)
            page.goto(html_path.as_uri(), wait_until="load", timeout=20000)
            page.wait_for_timeout(1200)
            data_url = page.evaluate("() => window.exportUnifiedJournalPngDataUrl()")
            browser.close()
        if isinstance(data_url, str) and data_url.startswith("data:image/png;base64,"):
            png_bytes = base64.b64decode(data_url.split(",", 1)[1])
            png_path.write_bytes(png_bytes)
            return png_path.is_file() and png_path.stat().st_size > 1024
    except Exception as exc:
        print(f"WARNING: Playwright PNG export failed ({type(exc).__name__}): {exc}", file=sys.stderr)
        return False
    return False


def _export_png_via_browser_cli(html_path: Path, png_path: Path, browser_exe: str) -> bool:
    with tempfile.TemporaryDirectory(prefix="ai_journal_profile_") as tmpdir:
        tmp_png = Path(tmpdir) / "capture.png"
        args = [
            browser_exe,
            "--headless=new",
            "--disable-gpu",
            "--use-gl=angle",
            "--use-angle=swiftshader",
            "--enable-webgl",
            "--ignore-gpu-blocklist",
            f"--user-data-dir={tmpdir}",
            "--window-size=1220,2400",
            f"--screenshot={tmp_png}",
            html_path.as_uri(),
        ]
        try:
            proc = subprocess.run(args, capture_output=True, timeout=30, check=False)
            if proc.returncode == 0 and tmp_png.is_file() and tmp_png.stat().st_size > 1024:
                shutil.copy2(tmp_png, png_path)
                return True
            print(f"WARNING: headless browser PNG export exited with code {proc.returncode}", file=sys.stderr)
        except Exception as exc:
            print(f"WARNING: headless browser PNG export failed ({type(exc).__name__}): {exc}", file=sys.stderr)
            return False
    return False


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>我和 AI 搭伙的实录 · 手绘手账</title>
<style>
  :root {
    --paper: #FAF4E8;
    --card: #FFFDF8;
    --card-alt: #F6EFE1;
    --ink: #2B2623;
    --muted: #6B6056;
    --line: #3A322C;
    --line-soft: #D7CBB8;
    --terracotta: #D96240;
    --sage: #4E8A65;
    --ochre: #DF9A36;
    --denim: #4D7BA6;
    --plum: #8A5A7A;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    background-color: var(--paper);
    background-image: radial-gradient(rgba(107, 96, 86, 0.22) 1px, transparent 1px);
    background-size: 22px 22px;
    color: var(--ink);
    font-family: 'Microsoft YaHei', 'PingFang SC', 'Noto Sans SC', system-ui, sans-serif;
    line-height: 1.55;
    -webkit-font-smoothing: antialiased;
  }
  .journal {
    max-width: 1180px;
    margin: 0 auto;
    padding: 28px 24px 68px;
  }
  .paper-card {
    position: relative;
    background: var(--card);
    border: 1.5px solid var(--line);
    border-radius: 6px;
    box-shadow: 4px 4px 0 rgba(58, 50, 44, 0.10);
    padding: 20px 22px;
  }
  .tape {
    position: absolute;
    width: 76px;
    height: 18px;
    top: -9px;
    left: 24px;
    background: repeating-linear-gradient(-45deg, rgba(223,154,54,0.45), rgba(223,154,54,0.45) 6px, rgba(250,244,232,0.55) 6px, rgba(250,244,232,0.55) 12px);
    border: 1px solid rgba(58,50,44,0.22);
    transform: rotate(-3deg);
    pointer-events: none;
  }
  .tape.sage {
    left: auto;
    right: 26px;
    background: repeating-linear-gradient(45deg, rgba(78,138,101,0.42), rgba(78,138,101,0.42) 6px, rgba(250,244,232,0.55) 6px, rgba(250,244,232,0.55) 12px);
    transform: rotate(3deg);
  }
  .tape.terra {
    background: repeating-linear-gradient(-45deg, rgba(217,98,64,0.42), rgba(217,98,64,0.42) 6px, rgba(250,244,232,0.55) 6px, rgba(250,244,232,0.55) 12px);
  }

  .hero-banner {
    display: grid;
    grid-template-columns: 1.25fr 0.75fr;
    align-items: center;
    gap: 20px;
    margin-bottom: 20px;
    padding: 22px 26px;
  }
  .hero-left h1 {
    font-size: 40px;
    font-weight: 800;
    color: var(--ink);
    line-height: 1.15;
    margin-bottom: 10px;
  }
  .hero-sub {
    font-size: 16px;
    font-weight: 600;
    color: var(--muted);
    margin-bottom: 14px;
  }
  .stamp-row {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 16px;
  }
  .stamp {
    display: inline-flex;
    align-items: center;
    padding: 5px 12px;
    font-size: 13.5px;
    font-weight: 700;
    border: 1.5px solid var(--line);
    border-radius: 5px;
    background: var(--card-alt);
    color: var(--ink);
  }
  .stamp.terra { border-color: var(--terracotta); color: #9F3D20; background: #FDF0EB; }
  .stamp.sage { border-color: var(--sage); color: #2D5C3F; background: #EDF5EF; }
  .stamp.ochre { border-color: var(--ochre); color: #8C5B12; background: #FCF4E4; }
  .stamp.denim { border-color: var(--denim); color: #2C5070; background: #ECF2F8; }

  .btn-row { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
  .btn-ink {
    appearance: none;
    border: 1.5px solid var(--line);
    background: var(--terracotta);
    color: #FFFDF8;
    font-family: inherit;
    font-size: 15px;
    font-weight: 800;
    padding: 10px 20px;
    border-radius: 6px;
    box-shadow: 3px 3px 0 var(--line);
    cursor: pointer;
    transition: transform 0.1s ease, box-shadow 0.1s ease;
  }
  .btn-ink:hover { transform: translate(-1px, -1px); box-shadow: 4px 4px 0 var(--line); }
  .btn-ink:active { transform: translate(2px, 2px); box-shadow: 1px 1px 0 var(--line); }
  .scope-pill {
    font-size: 14px;
    font-weight: 700;
    color: var(--muted);
  }
  .hero-art {
    display: flex;
    justify-content: center;
    align-items: center;
  }
  .hero-art img {
    width: 100%;
    max-width: 340px;
    height: auto;
    display: block;
  }

  .nav-card {
    margin-bottom: 20px;
    padding: 14px 18px;
  }
  .tab-line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
  }
  .tab-kicker {
    font-size: 13.5px;
    font-weight: 800;
    color: var(--muted);
    min-width: 64px;
  }
  .idx-tab {
    appearance: none;
    border: 1.5px solid var(--line);
    background: var(--paper);
    color: var(--ink);
    font-family: inherit;
    font-size: 14.5px;
    font-weight: 700;
    padding: 7px 15px;
    border-radius: 5px;
    cursor: pointer;
  }
  .idx-tab.active {
    background: var(--ink);
    color: #FFFDF8;
  }
  .idx-tab small { opacity: 0.78; margin-left: 5px; font-weight: 600; }
  .model-line {
    margin-top: 12px;
    padding-top: 12px;
    border-top: 1px dashed var(--line-soft);
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .m-chip {
    appearance: none;
    border: 1px solid var(--line);
    background: #FFFDF8;
    color: var(--muted);
    font-family: inherit;
    font-size: 13.5px;
    font-weight: 700;
    padding: 5px 12px;
    border-radius: 5px;
    cursor: pointer;
  }
  .m-chip.active {
    background: #FCF4E4;
    border: 1.5px solid var(--ochre);
    color: #8C5B12;
  }

  .diorama-card {
    margin-bottom: 20px;
    padding: 18px 20px;
  }
  .sec-head {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    margin-bottom: 12px;
  }
  .sec-title {
    font-size: 21px;
    font-weight: 800;
    color: var(--ink);
  }
  .ctrl-group { display: flex; flex-wrap: wrap; gap: 8px; }
  .ctrl-btn {
    appearance: none;
    border: 1.5px solid var(--line);
    background: var(--paper);
    color: var(--ink);
    font-family: inherit;
    font-size: 13.5px;
    font-weight: 700;
    padding: 6px 13px;
    border-radius: 5px;
    cursor: pointer;
  }
  .ctrl-btn.active { background: var(--sage); color: #FFFDF8; border-color: #2D5C3F; }
  .stage-box {
    position: relative;
    width: 100%;
    height: 440px;
    border: 1.5px solid var(--line);
    border-radius: 6px;
    overflow: hidden;
    background: #F6EFE2;
  }
  .owl-sticker {
    position: absolute;
    right: 12px;
    bottom: 8px;
    width: 118px;
    pointer-events: none;
    opacity: 0.94;
  }
  .sticky-tip {
    position: absolute;
    display: none;
    pointer-events: none;
    background: #FFF9D6;
    border: 1.5px solid var(--line);
    box-shadow: 2px 2px 0 rgba(58,50,44,0.18);
    padding: 6px 12px;
    font-size: 14px;
    font-weight: 700;
    color: var(--ink);
    border-radius: 4px;
    z-index: 5;
  }
  .stage-foot {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 10px;
    margin-top: 10px;
    font-size: 13.5px;
    color: var(--muted);
    font-weight: 600;
  }

  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 14px;
    margin-bottom: 20px;
  }
  .kpi {
    background: var(--card);
    border: 1.5px solid var(--line);
    border-radius: 6px;
    box-shadow: 3px 3px 0 rgba(58, 50, 44, 0.09);
    padding: 16px 18px;
  }
  .kpi-k { font-size: 14px; font-weight: 700; color: var(--muted); margin-bottom: 6px; }
  .kpi-v { font-size: 36px; font-weight: 800; font-variant-numeric: tabular-nums; line-height: 1.1; margin-bottom: 8px; }
  .kpi-d { font-size: 13.5px; color: var(--muted); line-height: 1.45; }

  .two-col {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 16px;
    margin-bottom: 20px;
  }
  .full-card { margin-bottom: 20px; }

  .spec-list { display: flex; flex-direction: column; gap: 14px; margin-top: 12px; }
  .spec-row {
    background: var(--card-alt);
    border: 1px solid var(--line-soft);
    border-radius: 6px;
    padding: 11px 14px;
  }
  .spec-top {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    font-size: 14.5px;
    font-weight: 800;
    margin-bottom: 8px;
    gap: 8px;
  }
  .spec-val { color: var(--terracotta); font-size: 14px; }
  .spec-track-wrap {
    display: grid;
    grid-template-columns: 120px 1fr 120px;
    align-items: center;
    gap: 12px;
  }
  .spec-pole { font-size: 13.5px; font-weight: 700; color: var(--muted); }
  .spec-pole.right { text-align: right; }
  .spec-track {
    position: relative;
    height: 10px;
    background: #E8DEC9;
    border: 1.5px solid var(--line);
    border-radius: 99px;
  }
  .spec-dot {
    position: absolute;
    top: 50%;
    width: 18px;
    height: 18px;
    border-radius: 50%;
    border: 2px solid var(--line);
    transform: translate(-50%, -50%);
  }

  .stack-bar {
    display: flex;
    height: 34px;
    width: 100%;
    border: 1.5px solid var(--line);
    border-radius: 5px;
    overflow: hidden;
    background: #EDE3D0;
    margin: 12px 0 16px;
  }
  .stack-seg {
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 13.5px;
    font-weight: 800;
    color: #FFFDF8;
    white-space: nowrap;
    overflow: hidden;
  }
  .ledger-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 12px;
  }
  .ledger-box {
    background: var(--card-alt);
    border: 1px solid var(--line-soft);
    border-radius: 6px;
    padding: 12px 14px;
  }
  .ledger-box small { display: block; font-size: 13px; font-weight: 700; color: var(--muted); margin-bottom: 4px; }
  .ledger-box strong { display: block; font-size: 24px; font-weight: 800; font-variant-numeric: tabular-nums; margin-bottom: 4px; }
  .ledger-box span { font-size: 13px; color: var(--muted); }

  .row-list { display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }
  .bar-row {
    display: grid;
    grid-template-columns: 140px 1fr 96px;
    align-items: center;
    gap: 10px;
    font-size: 14.5px;
  }
  .bar-row .lbl { font-weight: 700; color: var(--ink); }
  .bar-bg {
    height: 14px;
    background: #EDE3D0;
    border: 1px solid var(--line);
    border-radius: 4px;
    overflow: hidden;
  }
  .bar-fg { height: 100%; }
  .bar-num { text-align: right; font-weight: 700; font-variant-numeric: tabular-nums; }

  .rank-item {
    display: grid;
    grid-template-columns: 36px 1fr auto;
    align-items: center;
    gap: 10px;
    padding: 8px 12px;
    background: var(--card-alt);
    border: 1px solid var(--line-soft);
    border-radius: 5px;
    font-size: 14.5px;
  }
  .rank-no { font-weight: 800; color: var(--terracotta); }
  .rank-txt { font-weight: 700; color: var(--ink); }
  .rank-cnt { font-weight: 800; color: var(--muted); font-variant-numeric: tabular-nums; }

  .habit-grid {
    display: grid;
    grid-template-columns: 1.05fr 0.95fr;
    gap: 20px;
    align-items: stretch;
  }
  .sub-kicker {
    font-size: 13.5px;
    font-weight: 800;
    color: var(--muted);
    margin-bottom: 10px;
  }
  .anchor-wrap {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 12px;
  }
  .anchor-badge {
    border: 1.5px solid var(--line);
    background: #FFF9EA;
    padding: 6px 12px;
    border-radius: 5px;
    font-size: 14.5px;
    font-weight: 800;
    color: var(--ink);
  }
  .anchor-badge span { color: var(--muted); margin-left: 6px; font-weight: 700; }
  .anchor-badge.hot {
    background: #FDF0EB;
    border-color: var(--terracotta);
    color: #9F3D20;
  }
  .anchor-badge.hot span { color: var(--terracotta); }
  .habit-summary {
    background: var(--card-alt);
    border: 1px solid var(--line-soft);
    border-radius: 5px;
    padding: 10px 14px;
    font-size: 14px;
    font-weight: 700;
    color: var(--ink);
  }
  .combo-list {
    display: flex;
    flex-direction: column;
    gap: 9px;
    margin-bottom: 12px;
  }
  .combo-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    background: var(--card-alt);
    border: 1.5px solid var(--line);
    border-radius: 5px;
    padding: 8px 12px;
  }
  .combo-flow {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .combo-pill {
    display: inline-block;
    padding: 3px 10px;
    font-size: 13.5px;
    font-weight: 800;
    border-radius: 4px;
    border: 1px solid var(--line);
    background: #FFFDF8;
    color: var(--ink);
  }
  .combo-pill.to { background: #EDF5EF; border-color: var(--sage); color: #2D5C3F; }
  .combo-arrow { font-weight: 800; color: var(--terracotta); font-size: 15px; }
  .combo-cnt { font-size: 14px; font-weight: 800; color: var(--muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .loop-row {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 10px;
  }
  .loop-box {
    background: var(--card-alt);
    border: 1px solid var(--line-soft);
    border-radius: 6px;
    padding: 10px 12px;
  }
  .loop-box strong { font-size: 22px; color: var(--terracotta); display: block; line-height: 1.2; }
  .loop-box span { font-size: 13px; color: var(--ink); font-weight: 600; }

  .wait-layout {
    display: grid;
    grid-template-columns: 1fr 180px;
    gap: 12px;
    align-items: center;
  }
  .cat-art { width: 100%; max-width: 175px; height: auto; display: block; }

  .deck-wrap { position: relative; }
  .deck-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
    gap: 14px;
  }
  .drill-card {
    background: var(--card);
    border: 1.5px solid var(--line);
    border-radius: 6px;
    box-shadow: 3px 3px 0 rgba(58, 50, 44, 0.09);
    padding: 16px 18px;
    text-align: left;
    cursor: pointer;
    font-family: inherit;
    transition: transform 0.12s ease;
  }
  .drill-card:hover { transform: translate(-1px, -2px); box-shadow: 5px 5px 0 rgba(58, 50, 44, 0.14); }
  .drill-card.active { background: #EDF5EF; border-color: var(--sage); }
  .dc-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; gap: 8px; }
  .dc-name { font-size: 18px; font-weight: 800; color: var(--ink); word-break: break-all; }
  .dc-pill { font-size: 13px; font-weight: 800; padding: 3px 9px; border: 1px solid var(--line); border-radius: 4px; background: var(--paper); white-space: nowrap; }
  .dc-nums { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 8px; }
  .dc-cell { background: var(--card-alt); border-radius: 4px; padding: 6px 8px; }
  .dc-cell small { display: block; font-size: 12px; color: var(--muted); }
  .dc-cell strong { font-size: 15px; color: var(--ink); }
  .dc-foot { font-size: 13px; color: var(--muted); font-weight: 600; }

  .empty-note {
    padding: 18px;
    background: var(--card-alt);
    border: 1px dashed var(--line-soft);
    border-radius: 5px;
    color: var(--muted);
    font-size: 14px;
    font-weight: 600;
  }

  .toast {
    position: fixed;
    right: 24px;
    bottom: 24px;
    background: var(--ink);
    color: #FFFDF8;
    border: 1.5px solid var(--terracotta);
    padding: 12px 18px;
    border-radius: 6px;
    font-size: 14.5px;
    font-weight: 700;
    display: none;
    z-index: 999;
  }
  .footer-bar {
    margin-top: 24px;
    padding-top: 14px;
    border-top: 1px dashed var(--line-soft);
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 10px;
    font-size: 13px;
    color: var(--muted);
  }

  @media (max-width: 940px) {
    .hero-banner, .two-col, .ledger-grid, .habit-grid, .wait-layout { grid-template-columns: 1fr; }
    .kpi-grid { grid-template-columns: repeat(2, 1fr); }
    .spec-track-wrap { grid-template-columns: 90px 1fr 90px; }
  }
</style>
</head>
<body>
<div class="journal" id="journalRoot">
  <div class="paper-card hero-banner">
    <div class="tape"></div>
    <div class="tape sage"></div>
    <div class="hero-left">
      <h1 id="heroTitle">我和 AI 搭伙的记录</h1>
      <div class="hero-sub" id="heroSub"></div>
      <div class="stamp-row" id="stampRow"></div>
      <div class="btn-row">
        <button class="btn-ink" id="btnExport">保存手账长图</button>
        <span class="scope-pill" id="scopePill"></span>
      </div>
    </div>
    <div class="hero-art">
      <img src="__IMG_HERO__" alt="Hand-drawn desk doodle" />
    </div>
  </div>

  <div class="paper-card nav-card" id="navCard">
    <div class="tab-line" id="harnessTabs"></div>
    <div class="model-line" id="modelTabs" style="display:none;"></div>
  </div>

  <div class="paper-card diorama-card">
    <div class="tape terra"></div>
    <div class="sec-head">
      <div class="sec-title" id="dioramaTitle">我的作息书桌</div>
      <div class="ctrl-group">
        <button class="ctrl-btn active" id="modeClock">一天 24 小时</button>
        <button class="ctrl-btn" id="modeMonth">按月看变化</button>
        <button class="ctrl-btn" id="camTop">俯瞰</button>
        <button class="ctrl-btn" id="camSpin">暂停旋转</button>
      </div>
    </div>
    <div class="stage-box" id="dioramaStage">
      <div class="sticky-tip" id="stickyTip"></div>
      <img class="owl-sticker" src="__IMG_OWL__" alt="Sleepy night owl" />
    </div>
    <div class="stage-foot">
      <span id="stageLegend">绿 · 最忙   橙 · 深夜   蓝 · 白天</span>
      <span id="stageStats"></span>
    </div>
  </div>

  <div class="kpi-grid" id="kpiGrid"></div>

  <div class="paper-card full-card" id="spectrumCard"></div>

  <div class="paper-card full-card" id="ledgerCard" style="display:none;"></div>

  <div class="two-col" id="intentRankRow"></div>

  <div class="paper-card full-card" id="signifierCard"></div>

  <div class="two-col" id="waitFrictionRow" style="display:none;"></div>

  <div class="paper-card deck-wrap" id="deckWrap">
    <div class="sec-head">
      <div class="sec-title" id="deckTitle">搭子拆解</div>
      <img src="__IMG_NOTEBOOKS__" alt="Notebooks stack" style="width:120px;height:auto;" />
    </div>
    <div class="deck-grid" id="deckGrid"></div>
  </div>

  <div class="footer-bar">
    <span id="footerSpan"></span>
    <span>基于本地记录整理 · 意图与追问率为关键词启发式统计 · 离线可交互</span>
  </div>
</div>

<div class="toast" id="toast">已保存手账长图 PNG</div>

<script>__THREE_JS__</script>
<script>__DIORAMA_JS__</script>
<script>
const REPORT_DATA = __REPORT_DATA_JSON__;
const ASSETS = {
  hero: "__IMG_HERO__",
  owl: "__IMG_OWL__",
  cat: "__IMG_CAT__",
  notebooks: "__IMG_NOTEBOOKS__"
};

const harnessKeys = Object.keys(REPORT_DATA.harnesses || {});
const state = {
  harness: harnessKeys.length === 1 ? harnessKeys[0] : "overall",
  model: null,
  mode: "clock",
  diorama: null,
};

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtNum(n) {
  return Number(n || 0).toLocaleString("en-US");
}

function fmtTokens(n) {
  if (n === null || n === undefined) return "—";
  if (n >= 1e9) return (n / 1e9).toFixed(2) + "B";
  if (n >= 1e6) return (n / 1e6).toFixed(1) + "M";
  if (n >= 1e3) return (n / 1e3).toFixed(1) + "K";
  return String(n);
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function getScope() {
  if (state.harness === "overall" || !REPORT_DATA.harnesses[state.harness]) {
    return { kind: "overall", title: "全部", node: REPORT_DATA.overall };
  }
  const h = REPORT_DATA.harnesses[state.harness];
  if (state.model && h.models && h.models[state.model]) {
    return { kind: "model", title: `${h.label} / ${state.model}`, node: h.models[state.model].summary, harnessObj: h };
  }
  return { kind: "harness", title: h.label, node: h.summary, harnessObj: h };
}

const INTENT_PRETTY = {
  discuss: "一起想办法",
  build: "直接开工",
  other: "随口补充",
  relay: "呼叫其他 AI",
  nudge: "催进度查岗",
  visual_dump: "甩图贴现场",
  debug: "排错修 Bug",
  rework: "打回去重做",
  confirm: "点头放行",
};

function prettyIntent(key, fallback) {
  return INTENT_PRETTY[key] || fallback || key;
}

function getTopCrossFlows(node) {
  const raw = (node.signifier_chain && node.signifier_chain.transitions && node.signifier_chain.transitions.top_edges) || [];
  const strict = raw.filter(e => e.from_key !== e.to_key && e.from_key !== "other" && e.to_key !== "other");
  if (strict.length >= 2) return strict.slice(0, 2);
  return raw.filter(e => e.from_key !== e.to_key).slice(0, 2);
}

function computeComparableAxes(node) {
  const ps = node.prompt_style || { median_chars: 0 };
  const sc = node.signifier_chain || { total_deictic_hits: 0 };
  const deicticPct = node.turns > 0 ? +(sc.total_deictic_hits / node.turns * 100).toFixed(1) : 0;
  const wordPos = clamp(((ps.median_chars - 15) / 140) * 100, 6, 94);

  const tl = node.token_ledger;
  const act = node.channel_activity || {};
  let hasLeverage = false;
  let levPos = 50;
  let levVal = "";

  if (tl && tl.available && tl.grand_total_tokens > 0 && tl.human_direct_tokens !== null) {
    const autoTok = tl.grand_total_tokens - tl.human_direct_tokens;
    if (autoTok > 0) {
      hasLeverage = true;
      const autoShare = (autoTok / tl.grand_total_tokens) * 100;
      levPos = clamp(autoShare * 1.15, 8, 94);
      levVal = `${autoShare.toFixed(1)}% 交给后台和子代理`;
    }
  }
  if (!hasLeverage && act.human_turns > 0 && ((act.main_non_human_turns || 0) + (act.subagent_or_auto_units || 0) > 0)) {
    hasLeverage = true;
    const ratio = ((act.main_non_human_turns || 0) + (act.subagent_or_auto_units || 0)) / act.human_turns;
    levPos = clamp(ratio / 3.0 * 100, 8, 94);
    levVal = `1 句带动 ${ratio.toFixed(1)} 条自动消息`;
  }

  const nightPos = clamp(((node.late_night_pct || 0) / 42) * 100, 8, 94);

  const intents = {};
  (node.intent_split || []).forEach(x => { intents[x.key] = x.pct; });
  const nudgePct = +(intents.nudge || 0).toFixed(1);
  const reworkPct = +(intents.rework || 0).toFixed(1);
  const supPos = clamp(((nudgePct + reworkPct) / 32) * 100, 8, 94);

  const cachePct = tl && tl.available ? tl.cache_read_pct : null;
  const winPos = clamp((Math.log10(Math.max(node.max_session_turns || 1, 2)) / Math.log10(800)) * 100, 8, 95);
  const winVal = cachePct ? `最长单窗 ${node.max_session_turns} 轮 · 缓存 ${cachePct}%` : `最长单窗 ${node.max_session_turns} 轮`;
  const wordVal = deicticPct >= 25 ? `平均一句 ${ps.median_chars} 字 · 爱说“这个/那个”` : `平均一句 ${ps.median_chars} 字`;

  const axes = [
    { name: "表达习惯", left: "几字甩需求", right: "长文写详单", pos: wordPos, val: wordVal, col: "#4D7BA6" },
  ];
  if (hasLeverage) {
    axes.push({ name: "带队风格", left: "凡事亲力亲为", right: "甩手大管家", pos: levPos, val: levVal, col: "#D96240" });
  }
  axes.push(
    { name: "生物钟", left: "朝九晚五", right: "深夜战神", pos: nightPos, val: `深夜 ${node.late_night_pct}% · 单日最高 ${node.peak_day_turns} 轮`, col: "#DF9A36" },
    { name: "催工频率", left: "随缘佛系", right: "高频查岗", pos: supPos, val: `每百句催 ${nudgePct} 次 · 打回 ${reworkPct} 次`, col: "#4E8A65" },
    { name: "窗口耐心", left: "随时开新窗", right: "一窗聊到老", pos: winPos, val: winVal, col: "#8A5A7A" }
  );
  return axes;
}

function renderHeaderAndNav() {
  const ov = REPORT_DATA.overall;
  const { title, node } = getScope();
  const days = ov.active_days || 0;
  document.getElementById("heroTitle").textContent = days > 0 ? `我和 AI 搭伙的 ${days} 天` : "我和 AI 搭伙的记录";
  const span = (node.month_range && node.month_range.length === 2)
    ? (node.month_range[0] === node.month_range[1] ? node.month_range[0] : `${node.month_range[0]} — ${node.month_range[1]}`)
    : "";
  document.getElementById("heroSub").textContent = [span, `${fmtNum(ov.turns)} 轮对话`].filter(Boolean).join(" · ");
  document.getElementById("footerSpan").textContent = span || "本地周期";

  document.getElementById("scopePill").textContent = `${title} · ${fmtNum(node.turns)} 轮`;

  const stamps = [];
  if ((node.late_night_pct || 0) >= 20) stamps.push({ txt: `猫头鹰作息 · ${node.late_night_pct}%`, cls: "terra" });
  if (node.turns > 0) stamps.push({ txt: `惜字如金 · ${node.prompt_style.median_chars} 字`, cls: "denim" });
  if ((node.signifier_chain?.total_deictic_hits || 0) >= 5) {
    stamps.push({ txt: `暗号选手 · ${fmtNum(node.signifier_chain.total_deictic_hits)} 次`, cls: "ochre" });
  }
  if (node.correction_recovery) stamps.push({ txt: `挑刺拉回 · ${node.correction_recovery.pct}%`, cls: "sage" });
  document.getElementById("stampRow").innerHTML = stamps
    .map(s => `<span class="stamp ${s.cls}">${esc(s.txt)}</span>`).join("");

  const navCard = document.getElementById("navCard");
  const hTabsEl = document.getElementById("harnessTabs");
  const mLine = document.getElementById("modelTabs");

  if (harnessKeys.length === 0) {
    navCard.style.display = "none";
    return;
  }

  const currentHarness = REPORT_DATA.harnesses[state.harness];
  const models = currentHarness ? Object.entries(currentHarness.models || {}) : [];

  if (harnessKeys.length === 1 && models.length <= 1) {
    navCard.style.display = "none";
    return;
  }

  navCard.style.display = "block";
  if (harnessKeys.length > 1) {
    hTabsEl.style.display = "flex";
    const hTabs = [{ key: "overall", label: "全部", cnt: ov.turns }];
    for (const [hk, hv] of Object.entries(REPORT_DATA.harnesses)) {
      hTabs.push({ key: hk, label: hv.label, cnt: hv.summary.turns });
    }
    hTabsEl.innerHTML =
      `<span class="tab-kicker">工具</span>` +
      hTabs.map(t => `<button class="idx-tab ${state.harness === t.key ? "active" : ""}" data-h="${esc(t.key)}">${esc(t.label)}<small>${fmtNum(t.cnt)}</small></button>`).join("");
    hTabsEl.querySelectorAll("[data-h]").forEach(b => {
      b.addEventListener("click", () => {
        state.harness = b.dataset.h;
        state.model = null;
        renderAll();
      });
    });
  } else {
    hTabsEl.style.display = "none";
  }

  if (state.harness === "overall" || models.length <= 1) {
    mLine.style.display = "none";
  } else {
    mLine.style.display = "flex";
    mLine.style.marginTop = harnessKeys.length > 1 ? "12px" : "0";
    mLine.style.paddingTop = harnessKeys.length > 1 ? "12px" : "0";
    mLine.style.borderTop = harnessKeys.length > 1 ? "1px dashed var(--line-soft)" : "none";
    mLine.innerHTML =
      `<span class="tab-kicker">模型</span>` +
      `<button class="m-chip ${state.model === null ? "active" : ""}" data-m="">全部</button>` +
      models.map(([mk, mv]) => `<button class="m-chip ${state.model === mk ? "active" : ""}" data-m="${esc(mk)}">${esc(mv.label)} (${fmtNum(mv.summary.turns)})</button>`).join("");
    mLine.querySelectorAll("[data-m]").forEach(b => {
      b.addEventListener("click", () => {
        state.model = b.dataset.m || null;
        renderAll();
      });
    });
  }
}

function renderKPIs() {
  const { node } = getScope();
  const ps = node.prompt_style || { median_chars: 0, short_pct: 0, image_count: 0 };
  const tl = node.token_ledger;
  const rec = node.correction_recovery;

  const kpis = [
    {
      k: "亲口聊了",
      v: `${fmtNum(node.turns)} 轮`,
      d: `活跃 ${node.active_days} 天 · 最猛一天 ${fmtNum(node.peak_day_turns)} 轮`,
      col: "#4D7BA6",
    },
    {
      k: "一句话多长",
      v: `${ps.median_chars} 字`,
      d: `60 字以内 ${ps.short_pct}% · 贴图 ${fmtNum(ps.image_count)} 次`,
      col: "#DF9A36",
    },
    rec ? {
      k: "挑刺拉回",
      v: `${rec.pct}%`,
      d: `${rec.total} 次里 ${rec.resolved} 次下轮未返工`,
      col: "#4E8A65",
    } : {
      k: "单窗死磕",
      v: `${fmtNum(node.max_session_turns)} 轮`,
      d: `${fmtNum(node.sessions)} 次会话 · 中位 ${node.median_session_turns} 轮`,
      col: "#4E8A65",
    },
  ];

  if (tl && tl.available && tl.grand_total_tokens !== null && tl.grand_total_tokens > 0) {
    const cacheStr = tl.cache_read_pct !== null && tl.cache_read_pct !== undefined
      ? `缓存命中 ${tl.cache_read_pct}%`
      : "实测总消耗";
    const subCount = tl.subagent_and_auto_tokens > 0 ? "含子代理" : "主对话直连";
    kpis.push({
      k: "算力总账",
      v: fmtTokens(tl.grand_total_tokens),
      d: `${cacheStr} · ${subCount}`,
      col: "#D96240",
    });
  } else {
    kpis.push({
      k: "周末仍在忙",
      v: `${node.weekend_pct}%`,
      d: `深夜 ${node.late_night_pct}% · 最忙 ${String(node.peak_hour).padStart(2, "0")}:00`,
      col: "#D96240",
    });
  }

  document.getElementById("kpiGrid").innerHTML = kpis.map(k => `
    <div class="kpi">
      <div class="kpi-k">${esc(k.k)}</div>
      <div class="kpi-v" style="color:${k.col};">${esc(k.v)}</div>
      <div class="kpi-d">${esc(k.d)}</div>
    </div>
  `).join("");
}

function renderSpectrum() {
  const { node } = getScope();
  const el = document.getElementById("spectrumCard");
  if (!node.turns) {
    el.innerHTML = `<div class="sec-title">协作画像</div><div class="empty-note" style="margin-top:12px;">暂无可统计的人机对话轮次。</div>`;
    return;
  }
  const axes = computeComparableAxes(node);
  el.innerHTML = `
    <div class="tape"></div>
    <div class="sec-head">
      <div class="sec-title">协作画像</div>
    </div>
    <div class="spec-list">
      ${axes.map(a => `
        <div class="spec-row">
          <div class="spec-top">
            <span>${esc(a.name)}</span>
            <span class="spec-val">${esc(a.val)}</span>
          </div>
          <div class="spec-track-wrap">
            <div class="spec-pole">${esc(a.left)}</div>
            <div class="spec-track">
              <div class="spec-dot" style="left:${a.pos.toFixed(1)}%;background:${a.col};"></div>
            </div>
            <div class="spec-pole right">${esc(a.right)}</div>
          </div>
        </div>
      `).join("")}
    </div>
  `;
}

function renderTokenLedger() {
  const { node, kind } = getScope();
  const tl = node.token_ledger;
  const el = document.getElementById("ledgerCard");

  if (!tl || !tl.available || tl.grand_total_tokens === null || tl.grand_total_tokens <= 0) {
    el.style.display = "none";
    return;
  }

  if (kind === "model") {
    const hTok = tl.human_direct_tokens || 0;
    const sTok = tl.subagent_tokens || 0;
    const tot = hTok + sTok;
    if (tot <= 0) { el.style.display = "none"; return; }
    el.style.display = "block";
    const hp = +(hTok / tot * 100).toFixed(1);
    const sp = +(100 - hp).toFixed(1);
    el.innerHTML = `
      <div class="sec-head">
        <div class="sec-title">算力花在哪了</div>
        <span style="font-size:15px;font-weight:800;color:var(--muted);">${fmtTokens(tot)}</span>
      </div>
      <div class="stack-bar">
        <div class="stack-seg" style="width:${hp}%;background:var(--sage);">${hp >= 8 ? "直连 " + hp + "%" : ""}</div>
        ${sp > 0 ? `<div class="stack-seg" style="width:${sp}%;background:var(--terracotta);">${sp >= 8 ? "子代理 " + sp + "%" : ""}</div>` : ""}
      </div>
      <div class="ledger-grid" style="grid-template-columns:repeat(2,1fr);">
        <div class="ledger-box"><small>自己聊掉的</small><strong style="color:var(--sage);">${fmtTokens(hTok)}</strong><span>${fmtNum(node.turns)} 轮</span></div>
        <div class="ledger-box"><small>派给子代理的</small><strong style="color:var(--terracotta);">${fmtTokens(sTok)}</strong><span>后台执行</span></div>
      </div>
    `;
    return;
  }

  const grand = tl.grand_total_tokens;
  el.style.display = "block";
  const hTok = tl.human_direct_tokens || 0;
  const bgTok = tl.main_background_tokens || 0;
  const subTok = tl.subagent_and_auto_tokens || 0;
  const hp = +(hTok / grand * 100).toFixed(1);
  const bp = +(bgTok / grand * 100).toFixed(1);
  const sp = Math.max(0, +(100 - hp - bp).toFixed(1));

  const subDesc = tl.subagent_files
    ? `${fmtNum(tl.subagent_files)} 份子代理 · ${fmtNum(tl.subagent_msgs || 0)} 次回复`
    : (subTok > 0 ? "独立子会话或自动执行" : "未触发子代理");
  const bgDesc = bgTok > 0
    ? `后台记忆压缩${tl.fork_removed_tokens ? ` · 已去重 ${fmtTokens(tl.fork_removed_tokens)}` : ""}`
    : (tl.fork_removed_tokens ? `已去重 ${fmtTokens(tl.fork_removed_tokens)}` : "无后台注入");

  el.innerHTML = `
    <div class="tape sage"></div>
    <div class="sec-head">
      <div class="sec-title">算力花在哪了</div>
      <span style="font-size:15px;font-weight:800;color:var(--muted);">${fmtTokens(grand)}</span>
    </div>
    <div class="stack-bar">
      <div class="stack-seg" style="width:${hp}%;background:var(--sage);">${hp >= 9 ? "自己聊 " + hp + "%" : ""}</div>
      ${bp > 0 ? `<div class="stack-seg" style="width:${bp}%;background:var(--ochre);">${bp >= 9 ? "系统自转 " + bp + "%" : ""}</div>` : ""}
      ${sp > 0 ? `<div class="stack-seg" style="width:${sp}%;background:var(--terracotta);">${sp >= 9 ? "子代理 " + sp + "%" : ""}</div>` : ""}
    </div>
    <div class="ledger-grid">
      <div class="ledger-box">
        <small>自己聊掉的</small>
        <strong style="color:var(--sage);">${fmtTokens(hTok)} (${hp}%)</strong>
        <span>${fmtNum(node.turns)} 轮亲口对话</span>
      </div>
      <div class="ledger-box">
        <small>系统自己转的</small>
        <strong style="color:#A86E18;">${fmtTokens(bgTok)} (${bp}%)</strong>
        <span>${esc(bgDesc)}</span>
      </div>
      <div class="ledger-box">
        <small>派给子代理的</small>
        <strong style="color:var(--terracotta);">${fmtTokens(subTok)} (${sp}%)</strong>
        <span>${esc(subDesc)}</span>
      </div>
    </div>
  `;
}

function renderIntentsAndTopPrompts() {
  const { node } = getScope();
  const intents = [...(node.intent_split || [])].filter(x => x.count > 0 || node.turns === 0).sort((a, b) => b.count - a.count);
  const iCols = {
    discuss: "#4D7BA6",
    build: "#4E8A65",
    other: "#8E8479",
    relay: "#8A5A7A",
    nudge: "#DF9A36",
    visual_dump: "#5D8AA8",
    debug: "#B85C4E",
    rework: "#D96240",
    confirm: "#7EA172",
  };
  const maxI = Math.max(...intents.map(x => x.pct), 1);

  const left = `
    <div class="paper-card">
      <div class="sec-title" style="margin-bottom:12px;">都在聊什么</div>
      ${intents.length ? `<div class="row-list">
        ${intents.map(it => `
          <div class="bar-row">
            <div class="lbl">${esc(prettyIntent(it.key, it.label))}</div>
            <div class="bar-bg"><div class="bar-fg" style="width:${Math.max(it.pct / maxI * 100, 2).toFixed(1)}%;background:${iCols[it.key] || "#4D7BA6"};"></div></div>
            <div class="bar-num">${it.pct.toFixed(1)}% <span style="font-size:12px;color:var(--muted);">(${fmtNum(it.count)})</span></div>
          </div>
        `).join("")}
      </div>` : `<div class="empty-note">暂无分布数据。</div>`}
    </div>
  `;

  const tps = node.top_prompts || [];
  const right = `
    <div class="paper-card">
      <div class="sec-title" style="margin-bottom:12px;">挂在嘴边的话</div>
      ${tps.length ? `<div class="row-list" style="gap:7px;">
        ${tps.map((p, i) => `
          <div class="rank-item">
            <span class="rank-no">#${String(i + 1).padStart(2, "0")}</span>
            <span class="rank-txt">“${esc(p.text)}”</span>
            <span class="rank-cnt">${fmtNum(p.count)} 次</span>
          </div>
        `).join("")}
      </div>` : `<div class="empty-note">暂无重复 16 字以内的高频短句。</div>`}
    </div>
  `;
  document.getElementById("intentRankRow").innerHTML = left + right;
}

function renderSignifierChain() {
  const { node } = getScope();
  const sc = node.signifier_chain || { anchors: [], total_deictic_hits: 0, transitions: { top_edges: [] } };
  const topAnchors = (sc.anchors || []).filter(a => a.count > 0).slice(0, 8);
  const tr = sc.transitions || {};
  const flows = getTopCrossFlows(node);

  const loopCards = [];
  if (tr.nudge_loop_pct !== null && tr.nudge_loop_pct !== undefined) {
    loopCards.push(`<div class="loop-box"><strong>${tr.nudge_loop_pct}%</strong><span>催完一次还会接着催</span></div>`);
  }
  if (tr.rework_back_to_flow_pct !== null && tr.rework_back_to_flow_pct !== undefined) {
    loopCards.push(`<div class="loop-box"><strong style="color:var(--sage);">${tr.rework_back_to_flow_pct}%</strong><span>打回去后不再连环返工</span></div>`);
  }

  document.getElementById("signifierCard").innerHTML = `
    <div class="tape terra"></div>
    <div class="sec-head">
      <div class="sec-title">说话的惯性</div>
    </div>
    <div class="habit-grid">
      <div>
        <div class="sub-kicker">最爱用的词</div>
        ${topAnchors.length ? `<div class="anchor-wrap">
          ${topAnchors.map((a, idx) => `<span class="anchor-badge ${idx < 3 ? "hot" : ""}">${esc(a.word)}<span>${fmtNum(a.count)}</span></span>`).join("")}
        </div>` : `<div class="empty-note" style="margin-bottom:10px;">暂未检出高频口头词。</div>`}
        <div class="habit-summary">“这个 / 那个 / 这里”一共说了 ${fmtNum(sc.total_deictic_hits)} 次，全靠默契让它猜</div>
      </div>
      <div>
        <div class="sub-kicker">最常见的两步连招</div>
        ${flows.length ? `<div class="combo-list">
          ${flows.map(e => `
            <div class="combo-row">
              <div class="combo-flow">
                <span class="combo-pill">${esc(prettyIntent(e.from_key, e.from_label))}</span>
                <span class="combo-arrow">→</span>
                <span class="combo-pill to">${esc(prettyIntent(e.to_key, e.to_label))}</span>
              </div>
              <span class="combo-cnt">${fmtNum(e.count)} 次</span>
            </div>
          `).join("")}
        </div>` : `<div class="empty-note" style="margin-bottom:10px;">会话轮次较少，暂未形成高频跨意图连招。</div>`}
        ${loopCards.length ? `<div class="loop-row">${loopCards.join("")}</div>` : ""}
      </div>
    </div>
  `;
}

function renderWaitAndFriction() {
  const { node } = getScope();
  const box = document.getElementById("waitFrictionRow");
  const sw = node.silent_waits;
  const frs = node.top_frictions || [];
  const hasWait = Boolean(sw && sw.buckets && sw.buckets.length);
  if (!hasWait && !frs.length) {
    box.style.display = "none";
    return;
  }
  box.style.display = "grid";
  box.style.gridTemplateColumns = (hasWait && frs.length) ? "repeat(2, minmax(0, 1fr))" : "1fr";

  const maxF = Math.max(...frs.map(x => x.count), 1);
  const fHtml = frs.length ? `
    <div class="paper-card">
      <div class="sec-title" style="margin-bottom:12px;">最常卡住的事</div>
      <div class="row-list">
        ${frs.map((f, idx) => `
          <div class="bar-row">
            <div class="lbl">${esc(f.label)}</div>
            <div class="bar-bg"><div class="bar-fg" style="width:${(f.count / maxF * 100).toFixed(1)}%;background:${idx === 1 || f.label.includes("动静") ? "var(--terracotta)" : (idx === 0 ? "var(--ochre)" : "var(--denim)")};"></div></div>
            <div class="bar-num">${fmtNum(f.count)}</div>
          </div>
        `).join("")}
      </div>
    </div>
  ` : "";

  const wCols = ["#4E8A65", "#4D7BA6", "#DF9A36", "#D96240"];
  const wHtml = hasWait ? `
    <div class="paper-card">
      <div class="sec-head" style="margin-bottom:8px;">
        <div class="sec-title">说“继续”后等了多久</div>
        <span style="font-size:13.5px;font-weight:700;color:var(--muted);">${fmtNum(sw.all_events || sw.count)} 次 · 中位 ${sw.median_min} 分钟</span>
      </div>
      <div class="wait-layout">
        <div class="row-list">
          ${sw.buckets.map((b, i) => `
            <div class="bar-row" style="grid-template-columns:86px 1fr 86px;">
              <div class="lbl">${esc(b.label)}</div>
              <div class="bar-bg"><div class="bar-fg" style="width:${Math.max(b.pct, 3)}%;background:${wCols[i % wCols.length]};"></div></div>
              <div class="bar-num">${Number(b.pct).toFixed(1)}% <span style="font-size:12px;color:var(--muted);">(${b.count})</span></div>
            </div>
          `).join("")}
        </div>
        <img class="cat-art" src="__IMG_CAT__" alt="Cat watching hourglass" />
      </div>
    </div>
  ` : "";

  box.innerHTML = fHtml + wHtml;
}

function renderDrillDeck() {
  const wrap = document.getElementById("deckWrap");
  const grid = document.getElementById("deckGrid");
  const head = document.getElementById("deckTitle");

  if (!harnessKeys.length) {
    wrap.style.display = "none";
    return;
  }
  wrap.style.display = "block";

  if (state.harness === "overall") {
    head.textContent = harnessKeys.length === 1 ? "搭子档案" : `${harnessKeys.length} 位搭子`;
    grid.innerHTML = Object.entries(REPORT_DATA.harnesses).map(([hk, hv]) => {
      const s = hv.summary;
      const tl = s.token_ledger;
      const hasTok = Boolean(tl && tl.available && tl.grand_total_tokens > 0);
      const cell1Label = hasTok ? "算力" : "最忙时段";
      const cell1Val = hasTok ? fmtTokens(tl.grand_total_tokens) : `${String(s.peak_hour).padStart(2, "0")}:00`;
      const rec = s.correction_recovery ? `${s.correction_recovery.pct}%` : `${s.max_session_turns} 轮`;
      const recLbl = s.correction_recovery ? "挑刺拉回" : "最长单窗";
      return `
        <button class="drill-card" data-jump-h="${esc(hk)}">
          <div class="dc-head">
            <span class="dc-name">${esc(hv.label)}</span>
            <span class="dc-pill">${fmtNum(s.turns)} 轮</span>
          </div>
          <div class="dc-nums">
            <div class="dc-cell"><small>${cell1Label}</small><strong>${cell1Val}</strong></div>
            <div class="dc-cell"><small>${recLbl}</small><strong>${rec}</strong></div>
            <div class="dc-cell"><small>一句多长</small><strong>${s.prompt_style.median_chars} 字</strong></div>
          </div>
          <div class="dc-foot">深夜 ${s.late_night_pct}% · 活跃 ${s.active_days} 天</div>
        </button>
      `;
    }).join("");
    grid.querySelectorAll("[data-jump-h]").forEach(el => {
      el.addEventListener("click", () => { state.harness = el.dataset.jumpH; state.model = null; renderAll(); });
    });
  } else {
    const h = REPORT_DATA.harnesses[state.harness];
    const models = Object.entries(h.models || {}).slice(0, 9);
    if (!models.length) {
      head.textContent = `${h.label}`;
      const s = h.summary;
      const tl = s.token_ledger;
      const hasTok = Boolean(tl && tl.available && tl.grand_total_tokens > 0);
      grid.innerHTML = `
        <div class="drill-card active" style="cursor:default;">
          <div class="dc-head">
            <span class="dc-name">${esc(h.label)}</span>
            <span class="dc-pill">${fmtNum(s.turns)} 轮</span>
          </div>
          <div class="dc-nums">
            <div class="dc-cell"><small>${hasTok ? "算力" : "最忙时段"}</small><strong>${hasTok ? fmtTokens(tl.grand_total_tokens) : String(s.peak_hour).padStart(2, "0") + ":00"}</strong></div>
            <div class="dc-cell"><small>活跃天数</small><strong>${s.active_days} 天</strong></div>
            <div class="dc-cell"><small>一句多长</small><strong>${s.prompt_style.median_chars} 字</strong></div>
          </div>
          <div class="dc-foot">深夜 ${s.late_night_pct}% · 周末 ${s.weekend_pct}%</div>
        </div>
      `;
      return;
    }

    head.textContent = `${h.label} · 常用模型`;
    grid.innerHTML = models.map(([mk, mv]) => {
      const s = mv.summary;
      const tl = s.token_ledger;
      const totM = tl && tl.available ? ((tl.human_direct_tokens || 0) + (tl.subagent_tokens || 0)) : 0;
      const cell1Label = totM > 0 ? "算力" : "最忙时段";
      const cell1Val = totM > 0 ? fmtTokens(totM) : `${String(s.peak_hour).padStart(2, "0")}:00`;
      const rec = s.correction_recovery ? `${s.correction_recovery.pct}%` : `${s.max_session_turns} 轮`;
      const recLbl = s.correction_recovery ? "挑刺拉回" : "最长单窗";
      return `
        <button class="drill-card ${state.model === mk ? "active" : ""}" data-jump-m="${esc(mk)}">
          <div class="dc-head">
            <span class="dc-name">${esc(mv.label)}</span>
            <span class="dc-pill">${fmtNum(s.turns)} 轮</span>
          </div>
          <div class="dc-nums">
            <div class="dc-cell"><small>${cell1Label}</small><strong>${cell1Val}</strong></div>
            <div class="dc-cell"><small>${recLbl}</small><strong>${rec}</strong></div>
            <div class="dc-cell"><small>一句多长</small><strong>${s.prompt_style.median_chars} 字</strong></div>
          </div>
          <div class="dc-foot">${s.active_days} 天 · 峰值 ${s.peak_day_turns} 轮</div>
        </button>
      `;
    }).join("");
    grid.querySelectorAll("[data-jump-m]").forEach(el => {
      el.addEventListener("click", () => {
        state.model = el.dataset.jumpM === state.model ? null : el.dataset.jumpM;
        renderAll();
      });
    });
  }
}

function updateDiorama() {
  const { node } = getScope();
  const key = state.harness;
  if (state.diorama) {
    state.diorama.setData(node, key);
  }
  const titleEl = document.getElementById("dioramaTitle");
  const legEl = document.getElementById("stageLegend");
  const stEl = document.getElementById("stageStats");
  if (state.mode === "clock") {
    titleEl.textContent = "我的作息书桌";
    legEl.textContent = "绿 · 最忙   橙 · 深夜   蓝 · 白天";
    const peakV = (node.hourly_24 || [])[node.peak_hour] || 0;
    stEl.textContent = `最忙 ${String(node.peak_hour).padStart(2, "0")}:00 (${peakV} 轮) · 深夜 ${node.late_night_pct}%`;
  } else {
    const mCnt = (node.monthly || []).length;
    titleEl.textContent = mCnt >= 2 ? "按月叠书山" : "月度记录";
    legEl.textContent = "绿 · 最忙月   黄 · 忙碌月   蓝 · 常规";
    const peakM = (node.monthly || []).reduce((a, b) => (b.turns > a.turns ? b : a), { month: "", turns: 0 });
    stEl.textContent = peakM.month ? `${peakM.month} (${fmtNum(peakM.turns)} 轮) · ${mCnt} 个月` : "暂无月度数据";
  }
}

function initDioramaControls() {
  const stage = document.getElementById("dioramaStage");
  const tip = document.getElementById("stickyTip");
  try {
    state.diorama = window.createJournalDiorama(stage, {
      onHover: (info) => {
        if (!info) { tip.style.display = "none"; return; }
        const rect = stage.getBoundingClientRect();
        tip.textContent = `${info.label} · ${fmtNum(info.value)} 轮`;
        tip.style.left = Math.min(rect.width - 170, Math.max(10, info.clientX - rect.left + 12)) + "px";
        tip.style.top = Math.max(10, info.clientY - rect.top - 34) + "px";
        tip.style.display = "block";
      }
    });
  } catch (err) {
    stage.innerHTML = `<div class="empty-note" style="margin:24px;">3D 书桌初始化跳过（当前环境不支持 WebGL）</div>`;
    state.diorama = null;
  }

  document.getElementById("modeClock").addEventListener("click", () => {
    state.mode = "clock";
    document.getElementById("modeClock").classList.add("active");
    document.getElementById("modeMonth").classList.remove("active");
    if (state.diorama) state.diorama.setMode("clock");
    updateDiorama();
  });
  document.getElementById("modeMonth").addEventListener("click", () => {
    state.mode = "monthly";
    document.getElementById("modeMonth").classList.add("active");
    document.getElementById("modeClock").classList.remove("active");
    if (state.diorama) state.diorama.setMode("monthly");
    updateDiorama();
  });
  let topView = false;
  document.getElementById("camTop").addEventListener("click", () => {
    topView = !topView;
    if (state.diorama) state.diorama.setCameraPreset(topView ? "top" : "default");
  });
  document.getElementById("camSpin").addEventListener("click", (e) => {
    if (!state.diorama) return;
    const spinning = state.diorama.toggleSpin();
    e.target.textContent = spinning === false ? "恢复旋转" : "暂停旋转";
  });
}

function rrect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y); ctx.lineTo(x + w - r, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + r);
  ctx.lineTo(x + w, y + h - r); ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  ctx.lineTo(x + r, y + h); ctx.quadraticCurveTo(x, y + h, x, y + h - r);
  ctx.lineTo(x, y + r); ctx.quadraticCurveTo(x, y, x + r, y);
  ctx.closePath();
}

function drawPaperCard(ctx, x, y, w, h, fill = "#FFFDF8") {
  ctx.fillStyle = "rgba(58,50,44,0.10)";
  rrect(ctx, x + 4, y + 4, w, h, 6);
  ctx.fill();
  ctx.fillStyle = fill;
  rrect(ctx, x, y, w, h, 6);
  ctx.fill();
  ctx.strokeStyle = "#3A322C";
  ctx.lineWidth = 1.6;
  ctx.stroke();
}

function drawWashiTape(ctx, x, y, w, angleRad, color = "rgba(223,154,54,0.48)") {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(angleRad);
  ctx.fillStyle = color;
  ctx.fillRect(-w / 2, -9, w, 18);
  ctx.strokeStyle = "rgba(58,50,44,0.25)";
  ctx.lineWidth = 1;
  ctx.strokeRect(-w / 2, -9, w, 18);
  ctx.restore();
}

function loadImg(src) {
  return new Promise((resolve) => {
    const im = new Image();
    im.onload = () => resolve(im);
    im.onerror = () => resolve(null);
    im.src = src;
  });
}

window.exportUnifiedJournalPngDataUrl = async function() {
  const ov = REPORT_DATA.overall;
  const axes = computeComparableAxes(ov);
  const snapUrl = state.diorama ? state.diorama.getSnapshotDataUrl() : null;
  const [heroImg, owlImg, catImg, snapImg] = await Promise.all([
    loadImg(ASSETS.hero),
    loadImg(ASSETS.owl),
    loadImg(ASSETS.cat),
    snapUrl ? loadImg(snapUrl) : Promise.resolve(null),
  ]);

  const tl = ov.token_ledger;
  const hasTok = Boolean(tl && tl.available && tl.grand_total_tokens > 0);
  const sw = ov.silent_waits;
  const hasWait = Boolean(sw && sw.buckets && sw.buckets.length);

  // Compute exact dynamic height based on visible cards
  const specH = 74 + axes.length * 37;
  const tokH = hasTok ? 190 : 0;
  const tokGap = hasTok ? 18 : 0;
  const bottomH = hasWait || harnessKeys.length ? 200 : 0;
  const bottomGap = bottomH ? 18 : 0;
  const totalH = 32 + 212 + 18 + 316 + 18 + 124 + 18 + specH + 18 + tokH + tokGap + 326 + 18 + 204 + bottomGap + bottomH + 64;

  const W = 1160, dpr = 2;
  const c = document.createElement("canvas");
  c.width = W * dpr;
  c.height = totalH * dpr;
  const ctx = c.getContext("2d");
  ctx.scale(dpr, dpr);
  const FF = "'Microsoft YaHei', 'PingFang SC', system-ui, sans-serif";

  ctx.fillStyle = "#FAF4E8";
  ctx.fillRect(0, 0, W, totalH);
  ctx.fillStyle = "rgba(107, 96, 86, 0.20)";
  for (let gx = 16; gx < W; gx += 22) {
    for (let gy = 16; gy < totalH; gy += 22) {
      ctx.beginPath(); ctx.arc(gx, gy, 1.0, 0, Math.PI * 2); ctx.fill();
    }
  }

  const P = 42, CW = W - P * 2;
  let y = 32;

  // 1. Hero Banner
  drawPaperCard(ctx, P, y, CW, 212);
  drawWashiTape(ctx, P + 65, y, 82, -0.05, "rgba(223,154,54,0.48)");
  drawWashiTape(ctx, W - P - 65, y, 82, 0.05, "rgba(78,138,101,0.44)");
  ctx.fillStyle = "#2B2623"; ctx.font = `800 40px ${FF}`;
  ctx.fillText(ov.active_days > 0 ? `我和 AI 搭伙的 ${ov.active_days} 天` : "我和 AI 搭伙的记录", P + 28, y + 64);
  ctx.fillStyle = "#6B6056"; ctx.font = `600 16px ${FF}`;
  const span = (ov.month_range && ov.month_range.length === 2)
    ? (ov.month_range[0] === ov.month_range[1] ? ov.month_range[0] : `${ov.month_range[0]} — ${ov.month_range[1]}`)
    : "";
  ctx.fillText([span, `${fmtNum(ov.turns)} 轮对话`].filter(Boolean).join("  ·  "), P + 28, y + 100);

  let sx = P + 28;
  const stamps = [];
  if (ov.late_night_pct >= 20) stamps.push([`猫头鹰作息 ${ov.late_night_pct}%`, "#D96240", "#FDF0EB"]);
  stamps.push([`惜字如金 ${ov.prompt_style.median_chars} 字`, "#4D7BA6", "#ECF2F8"]);
  if (ov.signifier_chain.total_deictic_hits >= 5) stamps.push([`暗号 ${fmtNum(ov.signifier_chain.total_deictic_hits)} 次`, "#DF9A36", "#FCF4E4"]);
  if (ov.correction_recovery) stamps.push([`挑刺拉回 ${ov.correction_recovery.pct}%`, "#4E8A65", "#EDF5EF"]);
  stamps.forEach(([txt, bd, bg]) => {
    ctx.font = `700 14.5px ${FF}`;
    const tw = ctx.measureText(txt).width + 22;
    ctx.fillStyle = bg; rrect(ctx, sx, y + 126, tw, 34, 5); ctx.fill();
    ctx.strokeStyle = bd; ctx.lineWidth = 1.4; ctx.stroke();
    ctx.fillStyle = "#2B2623"; ctx.fillText(txt, sx + 11, y + 148);
    sx += tw + 9;
  });
  if (heroImg) {
    const heroH = 192, heroW = heroH * (heroImg.width / heroImg.height);
    ctx.drawImage(heroImg, W - P - heroW - 18, y + 10, heroW, heroH);
  }
  y += 212 + 18;

  // 2. 3D Diorama Snap
  drawPaperCard(ctx, P, y, CW, 316);
  ctx.fillStyle = "#2B2623"; ctx.font = `800 20px ${FF}`;
  ctx.fillText("我的作息书桌", P + 24, y + 34);
  const frameX = P + 24, frameY = y + 48, frameW = 560, frameH = 248;
  ctx.fillStyle = "#F6EFE2"; ctx.fillRect(frameX, frameY, frameW, frameH);
  if (snapImg) {
    const cropH = snapImg.height * 0.92;
    const cropW = Math.min(snapImg.width, cropH * (frameW / frameH));
    const cropX = (snapImg.width - cropW) / 2;
    const cropY = snapImg.height * 0.04;
    ctx.drawImage(snapImg, cropX, cropY, cropW, cropH, frameX, frameY, frameW, frameH);
  }
  ctx.strokeStyle = "#3A322C"; ctx.lineWidth = 1.4; ctx.strokeRect(frameX, frameY, frameW, frameH);
  const cX = frameX + frameW + 20;
  [
    ["最上头时段", `${String(ov.peak_hour).padStart(2, "0")}:00 (${(ov.hourly_24 || [])[ov.peak_hour] || 0} 轮)`, "#4E8A65"],
    ["深夜 23–05 点", `${ov.late_night_pct}%`, "#D96240"],
    ["周末也没歇", `${ov.weekend_pct}%`, "#4D7BA6"],
  ].forEach(([ck, cv, cc], idx) => {
    const cy = frameY + idx * 62 + 12;
    ctx.fillStyle = "#F6EFE1"; rrect(ctx, cX, cy, 220, 50, 5); ctx.fill();
    ctx.fillStyle = cc; ctx.fillRect(cX, cy, 5, 50);
    ctx.fillStyle = "#6B6056"; ctx.font = `700 13px ${FF}`; ctx.fillText(ck, cX + 14, cy + 18);
    ctx.fillStyle = "#2B2623"; ctx.font = `800 17px ${FF}`; ctx.fillText(cv, cX + 14, cy + 40);
  });
  if (owlImg) {
    const owlH = 152, owlW = owlH * (owlImg.width / owlImg.height);
    ctx.drawImage(owlImg, W - P - owlW - 14, y + 98, owlW, owlH);
  }
  y += 316 + 18;

  // 3. KPIs
  const kW = (CW - 36) / 4;
  const kpiRows = [
    ["亲口聊了", `${fmtNum(ov.turns)} 轮`, `${ov.active_days} 天 · 最猛一天 ${ov.peak_day_turns}`, "#4D7BA6"],
    ["一句话多长", `${ov.prompt_style.median_chars} 字`, `60字内 ${ov.prompt_style.short_pct}% · 贴图 ${ov.prompt_style.image_count}`, "#DF9A36"],
    ov.correction_recovery
      ? ["挑刺拉回", `${ov.correction_recovery.pct}%`, `${ov.correction_recovery.resolved} / ${ov.correction_recovery.total} 次未再返工`, "#4E8A65"]
      : ["单窗死磕", `${fmtNum(ov.max_session_turns)} 轮`, `${fmtNum(ov.sessions)} 次会话 · 中位 ${ov.median_session_turns}`, "#4E8A65"],
    hasTok
      ? ["算力总账", fmtTokens(tl.grand_total_tokens), tl.cache_read_pct ? `缓存命中 ${tl.cache_read_pct}%` : "实测消耗", "#D96240"]
      : ["周末仍在忙", `${ov.weekend_pct}%`, `深夜 ${ov.late_night_pct}% · 最忙 ${String(ov.peak_hour).padStart(2, "0")}:00`, "#D96240"],
  ];
  kpiRows.forEach(([lbl, val, sub, col], idx) => {
    const kx = P + idx * (kW + 12);
    drawPaperCard(ctx, kx, y, kW, 124);
    ctx.fillStyle = "#6B6056"; ctx.font = `700 14px ${FF}`; ctx.fillText(lbl, kx + 16, y + 28);
    ctx.fillStyle = col; ctx.font = `800 34px ${FF}`; ctx.fillText(val, kx + 16, y + 72);
    ctx.fillStyle = "#6B6056"; ctx.font = `600 13px ${FF}`; ctx.fillText(sub, kx + 16, y + 102);
  });
  y += 124 + 18;

  // 4. Spectrum
  drawPaperCard(ctx, P, y, CW, specH);
  ctx.fillStyle = "#2B2623"; ctx.font = `800 20px ${FF}`;
  ctx.fillText("协作画像", P + 24, y + 34);
  let ay = y + 58;
  axes.forEach(a => {
    ctx.fillStyle = "#2B2623"; ctx.font = `700 14.5px ${FF}`; ctx.fillText(a.name, P + 24, ay + 14);
    ctx.fillStyle = "#6B6056"; ctx.font = `600 13.5px ${FF}`; ctx.fillText(a.left, P + 106, ay + 14);
    const tx = P + 224, tw = 420;
    ctx.fillStyle = "#E8DEC9"; rrect(ctx, tx, ay + 4, tw, 10, 5); ctx.fill();
    ctx.strokeStyle = "#3A322C"; ctx.lineWidth = 1.2; ctx.stroke();
    const cx = tx + tw * (a.pos / 100);
    ctx.beginPath(); ctx.arc(cx, ay + 9, 8.5, 0, Math.PI * 2);
    ctx.fillStyle = a.col; ctx.fill(); ctx.strokeStyle = "#2B2623"; ctx.lineWidth = 1.6; ctx.stroke();
    ctx.fillStyle = "#6B6056"; ctx.font = `600 13.5px ${FF}`; ctx.fillText(a.right, tx + tw + 14, ay + 14);
    ctx.fillStyle = "#9F3D20"; ctx.font = `700 13.5px ${FF}`; ctx.fillText(a.val, tx + tw + 114, ay + 14);
    ay += 37;
  });
  y += specH + 18;

  // 5. Optional Token Ledger
  if (hasTok) {
    drawPaperCard(ctx, P, y, CW, 190);
    ctx.fillStyle = "#2B2623"; ctx.font = `800 20px ${FF}`;
    ctx.fillText("算力花在哪了", P + 24, y + 34);
    const gTot = tl.grand_total_tokens;
    const hp = +(tl.human_direct_tokens / gTot * 100).toFixed(1);
    const bp = +(tl.main_background_tokens / gTot * 100).toFixed(1);
    const sp = Math.max(0, +(100 - hp - bp).toFixed(1));
    const bX = P + 24, bW = CW - 48;
    ctx.fillStyle = "#4E8A65"; ctx.fillRect(bX, y + 50, bW * hp / 100, 30);
    ctx.fillStyle = "#DF9A36"; ctx.fillRect(bX + bW * hp / 100, y + 50, bW * bp / 100, 30);
    ctx.fillStyle = "#D96240"; ctx.fillRect(bX + bW * (hp + bp) / 100, y + 50, bW * sp / 100, 30);
    ctx.strokeStyle = "#3A322C"; ctx.lineWidth = 1.4; ctx.strokeRect(bX, y + 50, bW, 30);
    ctx.fillStyle = "#FFFDF8"; ctx.font = `800 14px ${FF}`;
    if (hp >= 10) ctx.fillText(`自己聊 ${hp}%`, bX + 12, y + 70);
    if (bp >= 10) ctx.fillText(`系统自转 ${bp}%`, bX + bW * hp / 100 + 12, y + 70);
    if (sp >= 10) ctx.fillText(`子代理 ${sp}%`, bX + bW * (hp + bp) / 100 + 14, y + 70);

    const lW = (CW - 72) / 3;
    [
      ["自己聊掉的", `${fmtTokens(tl.human_direct_tokens)}`, `${fmtNum(ov.turns)} 轮亲口对话`, "#4E8A65"],
      ["系统自己转的", `${fmtTokens(tl.main_background_tokens)}`, tl.fork_removed_tokens ? `已去重 ${fmtTokens(tl.fork_removed_tokens)}` : "后台上下文", "#A86E18"],
      ["派给子代理的", `${fmtTokens(tl.subagent_and_auto_tokens)}`, tl.subagent_files ? `${tl.subagent_files} 份子代理` : "自动化执行", "#D96240"],
    ].forEach(([lTitle, lVal, lSub, lCol], idx) => {
      const lx = P + 24 + idx * (lW + 12);
      ctx.fillStyle = "#F6EFE1"; rrect(ctx, lx, y + 94, lW, 78, 5); ctx.fill();
      ctx.fillStyle = "#6B6056"; ctx.font = `700 13.5px ${FF}`; ctx.fillText(lTitle, lx + 12, y + 116);
      ctx.fillStyle = lCol; ctx.font = `800 22px ${FF}`; ctx.fillText(lVal, lx + 12, y + 144);
      ctx.fillStyle = "#6B6056"; ctx.font = `500 12.5px ${FF}`; ctx.fillText(lSub, lx + 12, y + 164);
    });
    y += 190 + 18;
  }

  // 6. Intents & Top Prompts
  const colW = (CW - 16) / 2;
  drawPaperCard(ctx, P, y, colW, 326);
  ctx.fillStyle = "#2B2623"; ctx.font = `800 20px ${FF}`;
  ctx.fillText("都在聊什么", P + 22, y + 34);
  const topIntents = [...ov.intent_split].filter(x => x.count > 0).sort((a, b) => b.count - a.count).slice(0, 7);
  const maxIP = Math.max(...topIntents.map(x => x.pct), 1);
  const iPalette = ["#4D7BA6", "#4E8A65", "#8E8479", "#8A5A7A", "#DF9A36", "#5D8AA8", "#B85C4E"];
  let iy = y + 58;
  topIntents.forEach((it, idx) => {
    ctx.fillStyle = "#2B2623"; ctx.font = `700 14.5px ${FF}`; ctx.fillText(prettyIntent(it.key, it.label), P + 22, iy + 14);
    ctx.fillStyle = "#EDE3D0"; ctx.fillRect(P + 132, iy + 2, 236, 13);
    ctx.fillStyle = iPalette[idx % iPalette.length]; ctx.fillRect(P + 132, iy + 2, Math.max(5, it.pct / maxIP * 236), 13);
    ctx.fillStyle = "#2B2623"; ctx.font = `700 14.5px ${FF}`; ctx.fillText(`${it.pct.toFixed(1)}% (${fmtNum(it.count)})`, P + 380, iy + 14);
    iy += 37;
  });

  const rx = P + colW + 16;
  drawPaperCard(ctx, rx, y, colW, 326);
  ctx.fillStyle = "#2B2623"; ctx.font = `800 20px ${FF}`;
  ctx.fillText("挂在嘴边的话", rx + 22, y + 34);
  let py = y + 56;
  ov.top_prompts.slice(0, 8).forEach((p, idx) => {
    ctx.fillStyle = "#F6EFE1"; rrect(ctx, rx + 22, py, colW - 44, 28, 4); ctx.fill();
    ctx.fillStyle = "#D96240"; ctx.font = `800 14px ${FF}`; ctx.fillText(`#${String(idx + 1).padStart(2, "0")}`, rx + 34, py + 19);
    ctx.fillStyle = "#2B2623"; ctx.font = `700 14.5px ${FF}`; ctx.fillText(`“${p.text}”`, rx + 82, py + 19);
    ctx.fillStyle = "#6B6056"; ctx.font = `700 14px ${FF}`; ctx.fillText(`${fmtNum(p.count)} 次`, rx + colW - 88, py + 19);
    py += 32;
  });
  y += 326 + 18;

  // 7. 说话的惯性
  drawPaperCard(ctx, P, y, CW, 204);
  drawWashiTape(ctx, P + 72, y, 80, -0.04, "rgba(217,98,64,0.44)");
  ctx.fillStyle = "#2B2623"; ctx.font = `800 20px ${FF}`;
  ctx.fillText("说话的惯性", P + 24, y + 34);
  ctx.fillStyle = "#6B6056"; ctx.font = `700 13.5px ${FF}`;
  ctx.fillText("最爱用的词", P + 24, y + 60);
  let ax = P + 24, ayRow = y + 72;
  ov.signifier_chain.anchors.filter(a => a.count > 0).slice(0, 8).forEach((a, idx) => {
    const lbl = `${a.word} ${fmtNum(a.count)}`;
    ctx.font = `700 14px ${FF}`;
    const aw = ctx.measureText(lbl).width + 20;
    if (ax + aw > P + 540) { ax = P + 24; ayRow += 36; }
    ctx.fillStyle = idx < 3 ? "#FDF0EB" : "#FFF9EA";
    rrect(ctx, ax, ayRow, aw, 29, 4); ctx.fill();
    ctx.strokeStyle = idx < 3 ? "#D96240" : "#3A322C"; ctx.lineWidth = 1.2; ctx.stroke();
    ctx.fillStyle = idx < 3 ? "#9F3D20" : "#2B2623"; ctx.fillText(lbl, ax + 10, ayRow + 20);
    ax += aw + 8;
  });
  ctx.fillStyle = "#F6EFE1"; rrect(ctx, P + 24, y + 150, 506, 36, 5); ctx.fill();
  ctx.fillStyle = "#2B2623"; ctx.font = `700 13.5px ${FF}`;
  ctx.fillText(`“这个 / 那个 / 这里”一共说了 ${fmtNum(ov.signifier_chain.total_deictic_hits)} 次，全靠默契让它猜`, P + 38, y + 173);

  const rx2 = P + 558;
  ctx.fillStyle = "#6B6056"; ctx.font = `700 13.5px ${FF}`;
  ctx.fillText("最常见的两步连招", rx2, y + 60);
  const flows = getTopCrossFlows(ov);
  let fy2 = y + 72;
  flows.forEach(e => {
    const fLbl = prettyIntent(e.from_key, e.from_label);
    const tLbl = prettyIntent(e.to_key, e.to_label);
    ctx.fillStyle = "#F6EFE1"; rrect(ctx, rx2, fy2, 494, 34, 5); ctx.fill();
    ctx.strokeStyle = "#3A322C"; ctx.lineWidth = 1.2; ctx.stroke();
    ctx.font = `800 13.5px ${FF}`;
    const fw = ctx.measureText(fLbl).width + 18;
    ctx.fillStyle = "#FFFDF8"; rrect(ctx, rx2 + 10, fy2 + 5, fw, 24, 4); ctx.fill();
    ctx.strokeStyle = "#3A322C"; ctx.stroke();
    ctx.fillStyle = "#2B2623"; ctx.fillText(fLbl, rx2 + 19, fy2 + 22);
    ctx.fillStyle = "#D96240"; ctx.font = `800 15px ${FF}`;
    ctx.fillText("→", rx2 + 18 + fw, fy2 + 22);
    ctx.font = `800 13.5px ${FF}`;
    const tw2 = ctx.measureText(tLbl).width + 18;
    const tx2 = rx2 + 40 + fw;
    ctx.fillStyle = "#EDF5EF"; rrect(ctx, tx2, fy2 + 5, tw2, 24, 4); ctx.fill();
    ctx.strokeStyle = "#4E8A65"; ctx.stroke();
    ctx.fillStyle = "#2D5C3F"; ctx.fillText(tLbl, tx2 + 9, fy2 + 22);
    ctx.fillStyle = "#6B6056"; ctx.font = `800 14px ${FF}`;
    ctx.fillText(`${fmtNum(e.count)} 次`, rx2 + 420, fy2 + 22);
    fy2 += 40;
  });

  const tr = ov.signifier_chain.transitions || {};
  const tiles = [];
  if (tr.nudge_loop_pct !== null && tr.nudge_loop_pct !== undefined) {
    tiles.push([`${Number(tr.nudge_loop_pct).toFixed(1)}%`, "催完一次还会接着催", "#D96240"]);
  }
  if (tr.rework_back_to_flow_pct !== null && tr.rework_back_to_flow_pct !== undefined) {
    tiles.push([`${Number(tr.rework_back_to_flow_pct).toFixed(1)}%`, "打回去后不再连环返工", "#4E8A65"]);
  }
  tiles.forEach(([hv, hs, hc], idx) => {
    const hx = rx2 + idx * 252;
    ctx.fillStyle = "#F6EFE1"; rrect(ctx, hx, y + 152, 242, 36, 5); ctx.fill();
    ctx.fillStyle = hc; ctx.font = `800 16px ${FF}`; ctx.fillText(hv, hx + 12, y + 175);
    ctx.fillStyle = "#2B2623"; ctx.font = `600 13px ${FF}`; ctx.fillText(hs, hx + 74, y + 175);
  });
  y += 204;

  // 8. Optional Wait Card & Dynamic Harnesses Deck
  if (bottomH > 0) {
    y += 18;
    if (hasWait && harnessKeys.length) {
      drawPaperCard(ctx, P, y, colW, 200);
      ctx.fillStyle = "#2B2623"; ctx.font = `800 19px ${FF}`;
      ctx.fillText("说“继续”后等了多久", P + 22, y + 34);
      ctx.fillStyle = "#6B6056"; ctx.font = `600 13.5px ${FF}`;
      ctx.fillText(`${sw.all_events} 次 · 中位 ${sw.median_min} 分`, P + 224, y + 34);
      const wc = ["#4E8A65", "#4D7BA6", "#DF9A36", "#D96240"];
      let wy = y + 62;
      sw.buckets.forEach((b, i) => {
        ctx.fillStyle = "#2B2623"; ctx.font = `700 14px ${FF}`; ctx.fillText(b.label, P + 22, wy + 12);
        ctx.fillStyle = "#EDE3D0"; ctx.fillRect(P + 112, wy + 2, 130, 12);
        ctx.fillStyle = wc[i % wc.length]; ctx.fillRect(P + 112, wy + 2, Math.max(4, b.pct / 100 * 130), 12);
        ctx.fillStyle = "#2B2623"; ctx.font = `700 13.5px ${FF}`; ctx.fillText(`${Number(b.pct).toFixed(1)}%`, P + 252, wy + 12);
        wy += 32;
      });
      if (catImg) {
        const catH = 148, catW = catH * (catImg.width / catImg.height);
        ctx.drawImage(catImg, P + colW - catW - 10, y + 42, catW, catH);
      }

      drawPaperCard(ctx, rx, y, colW, 200);
      ctx.fillStyle = "#2B2623"; ctx.font = `800 19px ${FF}`;
      ctx.fillText(harnessKeys.length === 1 ? "搭子档案" : `${harnessKeys.length} 位搭子`, rx + 22, y + 34);
      const palette = ["#4E8A65", "#DF9A36", "#4D7BA6", "#8A5A7A"];
      let hy = y + 56;
      harnessKeys.slice(0, 3).forEach((hk, idx) => {
        const hv = REPORT_DATA.harnesses[hk];
        const hs = hv.summary;
        const htl = hs.token_ledger;
        const tokPart = (htl && htl.available && htl.grand_total_tokens > 0) ? `算力 ${fmtTokens(htl.grand_total_tokens)} · ` : "";
        const recPart = hs.correction_recovery ? `挑刺拉回 ${hs.correction_recovery.pct}% · ` : "";
        ctx.fillStyle = palette[idx % palette.length]; ctx.fillRect(rx + 22, hy + 4, 6, 30);
        ctx.fillStyle = "#2B2623"; ctx.font = `800 15px ${FF}`;
        ctx.fillText(`${hv.label} · ${fmtNum(hs.turns)} 轮`, rx + 38, hy + 17);
        ctx.fillStyle = "#6B6056"; ctx.font = `600 13px ${FF}`;
        ctx.fillText(`${tokPart}${recPart}深夜 ${hs.late_night_pct}%`, rx + 38, hy + 36);
        hy += 45;
      });
    } else if (harnessKeys.length) {
      drawPaperCard(ctx, P, y, CW, 200);
      ctx.fillStyle = "#2B2623"; ctx.font = `800 19px ${FF}`;
      ctx.fillText(harnessKeys.length === 1 ? "搭子档案" : `${harnessKeys.length} 位搭子`, P + 22, y + 34);
      const palette = ["#4E8A65", "#DF9A36", "#4D7BA6", "#8A5A7A"];
      let hy = y + 58;
      harnessKeys.slice(0, 3).forEach((hk, idx) => {
        const hv = REPORT_DATA.harnesses[hk];
        const hs = hv.summary;
        const htl = hs.token_ledger;
        const tokPart = (htl && htl.available && htl.grand_total_tokens > 0) ? `算力 ${fmtTokens(htl.grand_total_tokens)} · ` : "";
        ctx.fillStyle = palette[idx % palette.length]; ctx.fillRect(P + 22, hy + 4, 6, 30);
        ctx.fillStyle = "#2B2623"; ctx.font = `800 16px ${FF}`;
        ctx.fillText(`${hv.label} · ${fmtNum(hs.turns)} 轮 · ${hs.active_days} 天`, P + 38, hy + 17);
        ctx.fillStyle = "#6B6056"; ctx.font = `600 13.5px ${FF}`;
        ctx.fillText(`${tokPart}平均一句 ${hs.prompt_style.median_chars} 字 · 深夜 ${hs.late_night_pct}% · 周末 ${hs.weekend_pct}%`, P + 38, hy + 37);
        hy += 45;
      });
    }
    y += bottomH;
  }

  ctx.fillStyle = "#6B6056"; ctx.font = `600 13.5px ${FF}`;
  ctx.fillText([span || "本地周期", "基于本地记录整理 · 不含对话原文"].join(" · "), P, y + 38);

  return c.toDataURL("image/png");
};

document.getElementById("btnExport").addEventListener("click", async () => {
  const url = await window.exportUnifiedJournalPngDataUrl();
  const a = document.createElement("a");
  a.href = url;
  a.download = `ai-collab-journal-${REPORT_DATA.overall.active_days || 0}d.png`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  const toast = document.getElementById("toast");
  toast.style.display = "block";
  setTimeout(() => { toast.style.display = "none"; }, 2600);
});

function renderAll() {
  renderHeaderAndNav();
  renderKPIs();
  renderSpectrum();
  renderTokenLedger();
  renderIntentsAndTopPrompts();
  renderSignifierChain();
  renderWaitAndFriction();
  renderDrillDeck();
  updateDiorama();
}

initDioramaControls();
renderAll();
</script>
</body>
</html>
"""


def render_journal_html(data: dict[str, Any], out_html: Path) -> Path:
    """Write self-contained offline interactive 3D HTML journal using pure Python stdlib."""
    three_js = (REPO_ROOT / "assets" / "vendor" / "three.min.js").read_text(encoding="utf-8")
    diorama_js = (REPO_ROOT / "assets" / "diorama3d.js").read_text(encoding="utf-8")
    wc = REPO_ROOT / "assets" / "watercolor"

    # Safely escape '</' in JSON for inline <script> injection
    json_safe = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")

    html = (
        HTML_TEMPLATE.replace("__THREE_JS__", three_js)
        .replace("__DIORAMA_JS__", diorama_js)
        .replace("__REPORT_DATA_JSON__", json_safe)
        .replace("__IMG_HERO__", _png_data_uri(wc / "hero_desk_doodle.png"))
        .replace("__IMG_OWL__", _png_data_uri(wc / "stamp_night_owl.png"))
        .replace("__IMG_CAT__", _png_data_uri(wc / "stamp_hourglass_cat.png"))
        .replace("__IMG_NOTEBOOKS__", _png_data_uri(wc / "stamp_notebooks.png"))
    )

    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html, encoding="utf-8")
    return out_html


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render offline Warm Hand-Drawn Illustrated Journal HTML (+ optional PNG).")
    parser.add_argument("--input", type=Path, default=REPO_ROOT / "out" / "local_journal_data.json", help="Input local_journal_data.json")
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "out", help="Output directory")
    parser.add_argument("--no-png", action="store_true", help="Write standalone HTML only without invoking browser screenshot")
    args = parser.parse_args(argv)

    data = json.loads(args.input.read_text(encoding="utf-8"))
    out_dir = args.out_dir.resolve()
    html_path = render_journal_html(data, out_dir / "my_ai_journal.html")
    print(f"Wrote {html_path} ({html_path.stat().st_size:,} bytes)")

    if args.no_png:
        return 0

    png_path = out_dir / "my_ai_journal_card.png"
    browser_exe = find_browser()
    exported = False
    if _export_png_via_playwright(html_path, png_path, browser_exe):
        exported = True
    elif browser_exe and _export_png_via_browser_cli(html_path, png_path, browser_exe):
        exported = True

    if exported:
        print(f"Wrote {png_path} ({png_path.stat().st_size:,} bytes)")
    else:
        print("PNG export skipped (no headless Chromium/Playwright available); open the HTML in any browser and click '保存手账长图'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
