"""Regression tests for UI/UX Round 2, Web Wave 1 (HELIUM-WORKORDER.md)."""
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
CSS = (WEB / "style.css").read_text(encoding="utf-8")


def _run_node(script: str) -> str:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
    res = subprocess.run([node, "-e", script], capture_output=True, text=True,
                         timeout=20, env=env)
    assert res.returncode == 0, f"node failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    return res.stdout.strip()


def _fn(src: str, header: str) -> str:
    start = src.index(header)
    brace = src.index("{", start)
    depth = 0
    for i in range(brace, len(src)):
        ch = src[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[start:i + 1]
    raise AssertionError(f"unclosed block for {header}")


def _strings_id() -> dict:
    m = re.search(r"const STRINGS = \{ en: \{\}, id: \{(.*?)\n\} \};", APP, re.S)
    assert m, "STRINGS block shape changed"
    return json.loads("{" + m.group(1) + "}")


# --- A1: Ctrl/Cmd+Enter double-probe regression (UX-01) --------------------

def test_url_has_single_keydown_listener_no_double_probe():
    assert APP.count('$("url").addEventListener("keydown"') == 1
    m = re.search(r'\$\("url"\)\.addEventListener\("keydown", \(e\) => \{(.*?)\n\}\);',
                  APP, re.S)
    assert m, "merged #url keydown listener not found"
    body = m.group(1)
    script = f"""
const calls = [];
const quickStart = () => calls.push("quickStart");
const doProbe = () => calls.push("doProbe");
const handler = (e) => {{{body}}};
const ev = (key, metaKey, ctrlKey) => {{
  const e = {{ key, metaKey, ctrlKey, prevented: false,
               preventDefault() {{ this.prevented = true; }} }};
  handler(e);
  return e.prevented;
}};
const p1 = ev("Enter", false, false);
const p2 = ev("Enter", false, true);
const p3 = ev("Enter", true, false);
const p4 = ev("a", false, true);
console.log(JSON.stringify({{ calls, prevented: [p1, p2, p3, p4] }}));
"""
    out = json.loads(_run_node(script))
    assert out["calls"] == ["doProbe", "quickStart", "quickStart"]
    assert out["prevented"] == [False, True, True, False]


# --- A2: Tour Back step order (UX-04) --------------------------------------

def test_tour_steps_declare_tab_for_back_navigation():
    m = re.search(r"const TOUR = \[(.*?)\n\];", APP, re.S)
    assert m, "TOUR array not found"
    block = m.group(1)
    for sel, expected_tab in (
        ("#url", "download"),
        ("#probeBtn", "download"),
        ("#dlEmpty", "download"),
        ("#transport", "download"),
        ("#jobs", "queue"),
        ("#binsRail", "queue"),
    ):
        assert f'tab: "{expected_tab}", sel: "{sel}"' in block, (sel, expected_tab)


# --- B: Quick wins (UX-06, UX-10, UX-15, UX-16, UX-22) ---------------------

def test_ux06_audio_more_inline_and_tags_labeled():
    assert "#audioMore { width: auto; min-width: 150px;" in CSS
    assert 'data-i18n="Metadata: use my settings"' in HTML
    assert 'data-i18n="Thumbnail: use my settings"' in HTML
    d = _strings_id()
    assert d["Metadata: use my settings"] == "Metadata: ikuti pengaturan"
    assert d["Thumbnail: use my settings"] == "Thumbnail: ikuti pengaturan"


def test_ux10_jmeta_contrast_and_offline_banner():
    jmeta = CSS[CSS.index(".job .jmeta {"):CSS.index("}", CSS.index(".job .jmeta {"))]
    assert "color: var(--muted);" in jmeta
    assert 'id="offlineBanner"' in HTML
    assert "function setEngineOffline(" in APP
    assert "if (JOBS_FAILS >= 2) setEngineOffline(true, e);" in APP
    assert "if (ENGINE_OFFLINE) setEngineOffline(false);" in APP
    assert "setEngineOffline(true, err);" in APP


def test_ux15_css_typography_and_token_fixes():
    amoled = CSS[CSS.index('html[data-theme="amoled"] {'):]
    amoled = amoled[:amoled.index("}")]
    assert amoled.count("--lamp:") == 1
    assert "--lamp: transparent;" in amoled
    assert "--smoked-glass-strong" not in CSS
    subcount = CSS[CSS.index(".subbtn .subcount {"):]
    subcount = subcount[:subcount.index("}")]
    assert "var(--glass-bg-strong)" in subcount
    linkbtn = CSS[CSS.index(".linkbtn {"):CSS.index("}", CSS.index(".linkbtn {"))]
    assert "gap: 5px;" in linkbtn
    assert "@media (max-width: 420px)" in CSS
    assert "#setGeoCountry, #setExtractorArgs" in CSS
    yt = CSS[CSS.index('.card[data-livery="youtube"] {'):]
    yt = yt[:yt.index("}")]
    assert "#ff5252" not in yt


def test_ux16_touch_targets_offline_version_and_clean_title():
    coarse = CSS[CSS.index("@media (pointer: coarse) {\n"):]
    coarse_block = coarse[:coarse.index("\n}")]
    assert 'input[type="checkbox"],' not in coarse_block.split("min-height: 44px")[0]
    assert ".linkbtn { min-width: 44px; justify-content: center; }" in coarse_block
    assert ".help::after" in coarse_block
    assert 'document.title = t("suravidl")' in APP
    assert "🐴" not in APP
    upd_fn = _fn(APP, "function renderUpdateRow()")
    assert 't("you have v{v} · offline"' in upd_fn
    assert 't("you have v{v}"' in upd_fn


def test_ux22_copy_links_and_raw_hint_shortcut():
    he = _fn(APP, "function humanErr(")
    assert "Settings → Storage" not in he
    assert "Settings → Device" in he
    assert "free some space on the download drive" in he
    assert "Download as files (.vtt)" in he
    assert "\u201csidecar\u201d" not in he
    assert 'id="openAdvancedBtn"' in HTML
    assert 'data-i18n="Open Settings → Advanced →"' in HTML
    assert 'showSettingsTab("advanced")' in APP
    assert 'id="diagOpen" class="btn sm" type="button" data-i18n="Copy support info"' in HTML
    assert 'id="copyDiag" class="btn sm" type="button" data-i18n="Copy support info"' in HTML


# --- C: Queue & Settings (UX-07, UX-08, UX-11, UX-12, UX2-05) --------------

def test_ux08_stopped_filter_qstat_and_danger_delete():
    assert 'data-qfilter="stopped"' in HTML
    assert 'id="queueClearFiled" class="btn sm danger hidden"' in HTML
    assert 'el("span", "qstat")' in APP
    assert ".qstate .qstat" in CSS
    assert "white-space: nowrap" in CSS[CSS.index(".qstate .qstat"):
                                         CSS.index("}", CSS.index(".qstate .qstat"))]
    # Execute renderQueueActions() in node to confirm Stopped pill visibility & counts
    fn = _fn(APP, "function renderQueueActions(")
    sum_fn = _fn(APP, "function sumActiveSpeed(")
    hb_fn = _fn(APP, "function humanBytes(")
    bucket_fn = _fn(APP, "function queueBucket(")
    script = f"""
const QUEUE_BUCKETS = {{ filed: ["completed"], error: ["error", "interrupted"], stopped: ["cancelled", "paused"] }};
const ACTIVE = new Set(["queued", "downloading", "merging"]);
const LANG = "en";
let QFILTER = "all";
const t = (s, v) => v ? Object.entries(v).reduce((a, [k, val]) => a.replace("{{" + k + "}}", val), s) : s;
const ANDROID = () => false;
const mk = (extra = {{}}) => ({{
  dataset: {{}}, textContent: "", title: "", children: [],
  classList: {{ _s: new Set(), toggle(c, on) {{ on ? this._s.add(c) : this._s.delete(c); }}, contains(c) {{ return this._s.has(c); }} }},
  append(...ns) {{ this.children.push(...ns); }},
  replaceChildren(...ns) {{ this.children = [...ns]; }},
  ...extra,
}});
const el = (tag, cls, text) => mk({{ tag, cls, textContent: text || "" }});
const btns = ["all", "active", "filed", "error", "stopped"].map((k) => mk({{ dataset: {{ qfilter: k, i18n: k[0].toUpperCase() + k.slice(1) }} }}));
btns[4].classList._s.add("hidden");
const map = {{
  queueFilters: mk({{ querySelectorAll: () => btns }}),
  queueState: mk(),
  queueActions: mk(),
  queuePauseAll: mk(),
  queueResumeAll: mk(),
  queueRetryFailed: mk(),
  queueClearFiled: mk(),
  queueClearHistory: mk(),
}};
const $ = (id) => map[id] || null;
{bucket_fn}
{hb_fn}
{sum_fn}
{fn}
renderQueueActions([
  {{ status: "downloading" }},
  {{ status: "queued" }},
  {{ status: "paused" }},
  {{ status: "paused" }},
]);
console.log(JSON.stringify({{
  stoppedHidden: btns[4].classList.contains("hidden"),
  stoppedText: btns[4].textContent,
  pauseAll: map.queuePauseAll.textContent,
  pauseAllHidden: map.queuePauseAll.classList.contains("hidden"),
  resumeAll: map.queueResumeAll.textContent,
  resumeAllHidden: map.queueResumeAll.classList.contains("hidden"),
  qstats: map.queueState.children.filter((c) => c.cls === "qstat").length,
}}));
"""
    out = json.loads(_run_node(script))
    assert out == {
        "stoppedHidden": False,
        "stoppedText": "Stopped 2",
        "pauseAll": "Pause all (2)",
        "pauseAllHidden": False,
        "resumeAll": "Resume all (2)",
        "resumeAllHidden": False,
        "qstats": 2,
    }


def test_ux11_quick_share_gated_and_dirty_save_bar():
    assert 'class="field hidden" id="quickShareField"' in HTML
    assert '$("quickShareField").classList.remove("hidden")' in APP
    assert 'id="setDiscard"' in HTML
    assert 'data-i18n="Look &amp; language · applies immediately"' in HTML
    dirty = _fn(APP, "function markSettingsDirty(")
    assert "is-dirty" in dirty and "is-clean" in dirty
    assert 't("Unsaved changes · applies to new downloads")' in dirty
    assert '$("setDiscard").onclick' in APP


def test_ux12_duplicate_selector_and_dependent_controls():
    assert 'id="setDupMode"' in HTML
    assert 'id="setSkipDuplicates"' not in HTML
    assert 'id="setArchive"' not in HTML
    assert 'id="subChildrenField"' in HTML
    assert "function syncMediaDeps()" in APP
    payload = _fn(APP, "function settingsFormPayload()")
    assert 'skip_duplicates: $("setDupMode") ? $("setDupMode").value !== "off" : true' in payload
    assert 'archive: $("setDupMode") ? $("setDupMode").value === "archive" : false' in payload
    check_css = CSS[CSS.index(".check {"):CSS.index("}", CSS.index(".check {"))]
    assert "align-items: flex-start" in check_css


def test_ux2_05_paused_progress_contextual_actions_and_bulk_pause_resume():
    assert "fill paused" in APP
    assert 't("{bytes} saved"' in APP
    assert 't("Open Authentication →")' in APP
    assert 'id="queuePauseAll"' in HTML
    assert 'id="queueResumeAll"' in HTML
    assert "async function pauseAllJobs()" in APP
    assert "async function resumeAllJobs()" in APP
    edit = _fn(APP, "function editAndRetry(")
    assert '$("ovBlock").open = hasOv;' in edit
    assert '$("url").focus(' in edit
    assert "doProbe();" in edit
