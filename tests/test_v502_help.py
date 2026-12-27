"""In-app FAQ and tutorial (TOUR) coverage for v0.50.2+ UI changes.

Pins:
- Updated FAQ answers (Download folder, ffmpeg, App updates, Network manual,
  startup window) and their Bahasa Indonesia translations.
- Updated TOUR (10-11 steps, refreshed Settings overview, new Download folder,
  ffmpeg, and Network manual steps, resolvable selectors in index.html,
  Indonesian translations, and tourShow() subtab switching).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "suravidl_engine" / "web"
APP = (WEB / "app.js").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")


def _dict() -> dict[str, str]:
    m = re.search(r"const STRINGS = \{ en: \{\}, id: \{(.*?)\n\} \};", APP, re.S)
    assert m, "STRINGS block shape changed"
    return json.loads("{" + m.group(1) + "}")


def _faq_entries() -> list[list[str]]:
    block = re.search(r"const FAQ = \[(.*?)\r?\n\];", APP, re.S).group(1)
    entries = []
    for chunk in re.split(r"\r?\n  \[", block.strip()):
        qs = re.findall(r'"([^"]+)"', chunk)
        if qs:
            entries.append(qs)
    return entries


def _tour_steps() -> list[dict[str, str]]:
    block = re.search(r"const TOUR = \[(.*?)\n\];", APP, re.S).group(1)
    steps = []
    for raw in re.findall(r"\{(.*?)\}", block, re.S):
        step = {}
        for k, v in re.findall(r'(\w+)\s*:\s*"([^"]*)"', raw):
            step[k] = v
        if step:
            steps.append(step)
    return steps


def _extract_js_block(src: str, signature: str) -> str:
    start = src.index(signature)
    brace = src.index("{", start)
    depth = 0
    for i in range(brace, len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return src[start:i + 1]
    raise AssertionError(f"Unclosed block for {signature}")


def test_faq_covers_download_folder_ffmpeg_updates_network_and_startup():
    entries = _faq_entries()
    by_q = {e[0]: e[1] for e in entries}

    dl_a = by_q["Where do my downloads go?"]
    assert "Open folder" in dl_a
    assert "Settings → General → Download folder" in dl_a
    assert "Browse…" in dl_a
    assert "already running" in dl_a
    assert "Gallery" in dl_a and "Music" in dl_a and "Open" in dl_a and "Share" in dl_a

    ff_entries = [a for q, a in by_q.items() if "ffmpeg" in q.lower()]
    assert ff_entries, "missing ffmpeg FAQ entry"
    ff_a = ff_entries[0]
    assert "Settings → General → ffmpeg" in ff_a
    assert "Download (~25 MB)" in ff_a
    assert "Check now" in ff_a
    assert "Update" in ff_a
    assert "Remove" in ff_a
    assert "system ffmpeg" in ff_a
    assert "fingerprint" in ff_a

    upd_a = by_q["How do I update?"]
    assert "Settings → General checks for a new release and installs it — Check now, then Get it." in upd_a
    assert "Linux" in upd_a
    assert "every launch" in upd_a
    assert "Chrome Web Store" in upd_a and "Mozilla Add-ons" in upd_a

    net_entries = [a for q, a in by_q.items() if "network" in q.lower()]
    assert net_entries, "missing Network settings FAQ entry"
    net_a = net_entries[0]
    for term in ("Settings → Network", "Parallel fragments", "Retries",
                 "Speed limit", "Proxy", "?", "What these do"):
        assert term in net_a, term

    win_entries = [a for q, a in by_q.items() if "window" in q.lower()]
    assert win_entries, "missing startup window FAQ entry"
    win_a = win_entries[0]
    assert "engine starts behind it" in win_a
    assert "fails to start" in win_a or "cannot start" in win_a


def test_tour_steps_selectors_and_subtabs():
    steps = _tour_steps()
    assert 10 <= len(steps) <= 11
    assert steps[0]["sel"] == "#url"
    assert steps[-1]["sel"] == ".footrow"

    settings_step = next(s for s in steps if s["sel"] == "#settingsTabs")
    for term in ("Download folder", "ffmpeg", "Updates", "appearance", "yt-dlp"):
        assert term in settings_step["body"], term

    by_sel = {s["sel"]: s for s in steps}
    assert by_sel["#setDir"]["tab"] == "settings"
    assert by_sel["#setDir"]["subtab"] == "general"
    assert "Browse…" in by_sel["#setDir"]["body"]

    assert by_sel["#ffmpegField"]["tab"] == "settings"
    assert by_sel["#ffmpegField"]["subtab"] == "general"
    for term in ("Download", "Check now", "Update", "Remove"):
        assert term in by_sel["#ffmpegField"]["body"], term

    assert by_sel["#netHelp"]["tab"] == "settings"
    assert by_sel["#netHelp"]["subtab"] == "network"
    assert "?" in by_sel["#netHelp"]["body"]

    # Every selector in TOUR must exist in index.html.
    for s in steps:
        sel = s["sel"]
        if sel.startswith("#"):
            assert f'id="{sel[1:]}"' in HTML, f"missing id for {sel}"
        elif sel.startswith("."):
            assert sel[1:] in HTML, f"missing class for {sel}"


def test_every_tour_and_faq_string_is_translated():
    d = _dict()
    for e in _faq_entries():
        for s in e:
            assert s in d and d[s].strip(), f"missing FAQ i18n: {s}"
    for s in _tour_steps():
        for field in ("title", "body"):
            val = s[field]
            assert val in d and d[val].strip(), f"missing TOUR i18n: {val}"


def test_tour_show_switches_settings_subtab_in_js():
    assert "if (step.subtab) showSettingsTab(step.subtab);" in APP
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available")

    tour_show_src = _extract_js_block(APP, "function tourShow(")
    tour_steps_src = _extract_js_block(APP, "function tourSteps(")
    tour_block = re.search(r"const TOUR = \[.*?\n\];", APP, re.S).group(0)
    script = (
        "const calls = [];\n"
        "let TOUR_ON = true, TOUR_STEP = 0, TOUR_DIR = 1, TOUR_ACTIVE = [], TOUR_RAF = 0, TOUR_STEP_T = 0;\n"
        "const els = { tourTitle: {}, tourBody: {}, tourCount: {}, "
        "tourBack: { disabled: false }, "
        "tourNext: { focus() {} }, "
        "tourRing: { classList: { add() {}, remove() {} }, style: {} } };\n"
        "const $ = (id) => els[id];\n"
        "const t = (s) => s;\n"
        "const motionMs = () => 0;\n"
        "const showTab = (tab) => calls.push(['tab', tab]);\n"
        "const showSettingsTab = (sub) => calls.push(['subtab', sub]);\n"
        "const tourPlace = () => calls.push(['place', TOUR_STEP]);\n"
        "const requestAnimationFrame = (fn) => { fn(); return 1; };\n"
        "const cancelAnimationFrame = () => {};\n"
        "const document = { querySelector: () => ({ scrollIntoView() {} }) };\n"
        + tour_block + "\n"
        + tour_steps_src + "\n"
        + tour_show_src + "\n"
        "for (let i = 0; i < TOUR.length; i++) {\n"
        "  if (TOUR[i].subtab) { TOUR_STEP = i; tourShow(false); }\n"
        "}\n"
        "console.log(JSON.stringify(calls));\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
    res = subprocess.run([node, "-e", script], capture_output=True, text=True,
                         timeout=20, env=env)
    assert res.returncode == 0, res.stderr
    calls = json.loads(res.stdout)
    assert ["subtab", "general"] in calls
    assert ["subtab", "network"] in calls
    # Verify tab switches happen before subtab switches for each subtab step.
    for idx, c in enumerate(calls):
        if c[0] == "subtab":
            assert calls[idx - 1] == ["tab", "settings"]
