"""Regression pins for the owner-approved UI/UX Top 10 fixes (NEON-UX-REVIEW.md)."""
import html as html_lib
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
MAIN_KT = (ROOT / "android/app/src/main/java/com/suravidl/app/MainActivity.kt").read_text(encoding="utf-8")
BROWSER_KT = (ROOT / "android/app/src/main/java/com/suravidl/app/BrowserActivity.kt").read_text(encoding="utf-8")
EXT = ROOT / "extension"


def _run_node(script: str) -> str:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=20, env=env)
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


# --- UX-01: quickStart auto-probes before queueing ---

def test_ux01_quickbtn_enabled_for_unread_and_tooltip_updated():
    assert 'data-i18n-title="Check the link and queue best quality right away"' in HTML
    assert "Queue it with your default quality — no format list" not in HTML
    fn = _fn(APP, "function syncStartState()")
    assert '$("bestBtn").disabled = dead;' in fn
    assert '$("quickBtn").disabled = empty || refused;' in fn


def test_ux01_quickstart_probes_then_queues_and_aborts_on_failure():
    qs = _fn(APP, "async function quickStart()")
    script = f"""
let PROBE_OK_URL = "";
let PROBE_FAILED_URL = "";
let probeOutcome = "ok";
const events = [];
const classes = (arr) => ({{
  add(c) {{ if (!arr.includes(c)) arr.push(c); }},
  remove(c) {{ const i = arr.indexOf(c); if (i >= 0) arr.splice(i, 1); }},
  contains(c) {{ return arr.includes(c); }},
}});
const els = {{
  url: {{ value: "https://example.com/v", focus() {{}} }},
  quickBtn: {{ disabled: false, textContent: "Download now", _c: [], classList: null }},
}};
els.quickBtn.classList = classes(els.quickBtn._c);
const $ = (id) => els[id];
const t = (s) => s;
const toast = (m, k) => events.push(["toast", m, k]);
const showTab = (tab) => events.push(["tab", tab]);
const syncStartState = () => events.push(["sync"]);
const doProbe = async () => {{
  events.push(["probe", els.quickBtn.textContent, els.quickBtn.classList.contains("busy")]);
  if (probeOutcome === "ok") PROBE_OK_URL = els.url.value.trim();
  else PROBE_FAILED_URL = els.url.value.trim();
}};
const startJob = async (url) => {{ events.push(["start", url]); return true; }};
const window = {{}};
{qs}
(async () => {{
  // 1) unread URL -> probes first (busy Checking link…), then queues and opens queue
  const ok1 = await quickStart();
  const ev1 = events.splice(0);
  // 2) failed probe -> does not queue
  PROBE_OK_URL = "";
  PROBE_FAILED_URL = "";
  probeOutcome = "fail";
  const ok2 = await quickStart();
  const ev2 = events.splice(0);
  // 3) refused URL -> guarded, does not re-probe or queue
  const ok3 = await quickStart();
  const ev3 = events.splice(0);
  console.log(JSON.stringify({{ ok1, ev1, ok2, ev2, ok3, ev3, label: els.quickBtn.textContent }}));
}})();
"""
    out = json.loads(_run_node(script))
    assert out["ok1"] is True
    assert out["ev1"][0] == ["probe", "Checking link…", True]
    assert ["start", "https://example.com/v"] in out["ev1"]
    assert ["tab", "queue"] in out["ev1"]
    assert out["label"] == "Download now"
    assert out["ok2"] is False
    assert not any(e[0] == "start" for e in out["ev2"])
    assert out["ok3"] is False
    assert not any(e[0] in ("probe", "start") for e in out["ev3"])


# --- UX-17: Android Back dispatcher + window.suravidlBack() ---

def test_ux17_android_uses_onbackpresseddispatcher():
    assert "androidx.activity.OnBackPressedCallback" in MAIN_KT
    assert "onBackPressedDispatcher.addCallback" in MAIN_KT
    assert "window.suravidlBack" in MAIN_KT
    assert "override fun onBackPressed()" not in MAIN_KT


def test_ux17_suravidl_back_handles_tour_modals_tabs_and_exit():
    start = APP.index("window.suravidlBack = () => {")
    end = APP.index("\n};", start) + 3
    hook = APP[start:end]
    script = f"""
const window = {{}};
let TOUR_ON = true;
let wnVersion = "0.50.4";
let openList = [];
const actions = [];
const mkModal = (id) => ({{ id, classList: {{ contains: () => false }} }});
const confirmModal = mkModal("confirmModal");
const whatsNewModal = mkModal("whatsNewModal");
const playModal = mkModal("playModal");
const faqModal = mkModal("faqModal");
const confirmNo = {{ click() {{ actions.push("confirmNo"); }} }};
const map = {{ confirmModal, whatsNewModal, playModal, faqModal, confirmNo }};
const $ = (id) => map[id] || null;
const topOverlay = (list) => list.includes(confirmModal) ? confirmModal : (list[list.length - 1] || null);
const tourEnd = () => {{ TOUR_ON = false; actions.push("tourEnd"); }};
const dismissWhatsNew = (v) => actions.push("dismissWN:" + v);
const closePlayer = () => actions.push("closePlayer");
const closeModal = (m) => actions.push("closeModal:" + m.id);
const showTab = (tab) => {{ document.body.dataset.tab = tab; actions.push("tab:" + tab); }};
const document = {{
  body: {{ dataset: {{ tab: "settings" }} }},
  querySelectorAll: () => openList,
}};
{hook}
const rTour = window.suravidlBack();
openList = [faqModal, confirmModal];
const rConfirm = window.suravidlBack();
openList = [whatsNewModal];
const rWN = window.suravidlBack();
openList = [playModal];
const rPlay = window.suravidlBack();
openList = [faqModal];
const rFaq = window.suravidlBack();
openList = [];
const rTab = window.suravidlBack();
const rHome = window.suravidlBack();
console.log(JSON.stringify({{ rTour, rConfirm, rWN, rPlay, rFaq, rTab, rHome, actions }}));
"""
    out = json.loads(_run_node(script))
    assert out["rTour"] == "handled"
    assert out["rConfirm"] == "handled"
    assert out["rWN"] == "handled"
    assert out["rPlay"] == "handled"
    assert out["rFaq"] == "handled"
    assert out["rTab"] == "handled"
    assert out["rHome"] == "unhandled"
    assert out["actions"] == [
        "tourEnd", "confirmNo", "dismissWN:0.50.4", "closePlayer",
        "closeModal:faqModal", "tab:download",
    ]


# --- UX-18: BrowserActivity light theme, collapsible pane, Close, 48dp, pref ---

def test_ux18_browser_activity_theme_collapsible_close_and_targets():
    assert "0xFF0F1216" in BROWSER_KT and "0xFFE7E4DE" in BROWSER_KT and "0xFF000000" in BROWSER_KT
    assert "0x33E8A33E" in BROWSER_KT
    assert "0x33818CF8" not in BROWSER_KT
    assert "Color.WHITE" not in BROWSER_KT
    assert "dp(232)" not in BROWSER_KT
    assert "0.40f" in BROWSER_KT and "MeasureSpec.AT_MOST" in BROWSER_KT
    assert "findingsBar" in BROWSER_KT and "findingsScroll" in BROWSER_KT
    assert "0 found · press play, then Scan" in BROWSER_KT
    assert 'chip("✕") { finish() }' in BROWSER_KT
    assert "minWidth = dp(48)" in BROWSER_KT and "minHeight = dp(48)" in BROWSER_KT
    assert "minimumWidth = dp(48)" in BROWSER_KT and "minimumHeight = dp(48)" in BROWSER_KT
    assert "signin_hint_dismissed" in BROWSER_KT


# --- UX-02: fresh-install What's new does not open modal ---

def test_ux02_fresh_install_seeds_silently_and_upgrade_opens():
    wn_for = _fn(APP, "function whatsNewFor(")
    v_tuple = _fn(APP, "function versionTuple(")
    v_cmp = _fn(APP, "function versionCmp(")
    maybe = _fn(APP, "async function maybeShowWhatsNew()")
    script = f"""
const WN = {{ seen: "suravidl.whatsnew.seen", MAX: 3 }};
const CFG = {{ version: "0.50.4" }};
const store = {{}};
const updStore = {{ get: (k, d) => k in store ? store[k] : d, set: (k, v) => {{ store[k] = v; }} }};
const shown = [];
const api = async () => ({{
  version: "0.50.4",
  entries: [
    {{ version: "0.50.4", title: "Latest", items: ["a"] }},
    {{ version: "0.50.3", title: "Prev", items: ["b"] }},
  ],
}});
const showWhatsNew = (entries, ver) => shown.push({{ ver, versions: entries.map((e) => e.version) }});
{v_tuple}
{v_cmp}
{wn_for}
{maybe}
(async () => {{
  await maybeShowWhatsNew();
  const afterFresh = {{ seen: store[WN.seen], shownCount: shown.length }};
  store[WN.seen] = "0.50.3";
  await maybeShowWhatsNew();
  console.log(JSON.stringify({{ afterFresh, shown }}));
}})();
"""
    out = json.loads(_run_node(script))
    assert out["afterFresh"] == {"seen": "0.50.4", "shownCount": 0}
    assert out["shown"] == [{"ver": "0.50.4", "versions": ["0.50.4"]}]
    assert 't("Release notes are in English")' in _fn(APP, "function showWhatsNew(")


# --- UX-21: extension pairing/options/oldext ---

def test_ux21_extension_copy_and_flat_save():
    popup_html = (EXT / "popup.html").read_text(encoding="utf-8")
    opts_html = (EXT / "options.html").read_text(encoding="utf-8")
    opts_css = (EXT / "options.css").read_text(encoding="utf-8")
    opts_js = (EXT / "options.js").read_text(encoding="utf-8")
    assert "Show token" not in popup_html and "Show token" not in opts_html
    assert "API token → Copy" in popup_html and "API token → Copy" in opts_html
    assert 'id="oldextHead"' in popup_html and 'id="oldextHint"' in popup_html
    assert "background: var(--accent);" in opts_css
    assert "linear-gradient(" not in opts_css
    assert "/version" in opts_js and "data.engine" in opts_js


# --- UX-03: stale #extOffer hidden on new/valid probe ---

def test_ux03_failed_then_valid_probe_hides_both_offers():
    do_probe = _fn(APP, "async function doProbe()")
    render_probe = _fn(APP, "function renderProbe(")
    assert do_probe.index('$("extOffer").classList.add("hidden")') < do_probe.index('api("/probe"')
    assert '$("browserOffer").classList.add("hidden")' in render_probe
    assert '$("extOffer").classList.add("hidden")' in render_probe


# --- UX-04: tour Back trap on narrow viewports ---

def test_ux04_tour_prefilters_hidden_targets_and_back_skips_backward():
    tour_block = re.search(r"const TOUR = \[.*?\n\];", APP, re.S).group(0)
    steps_fn = _fn(APP, "function tourSteps()")
    app_fn = _fn(APP, "function tourApplicableSteps()")
    place_fn = _fn(APP, "function tourPlace()")
    show_fn = _fn(APP, "function tourShow(")
    next_fn = _fn(APP, "function tourNext()")
    back_fn = _fn(APP, "function tourBack()")
    script = f"""
const window = {{ innerWidth: 390, innerHeight: 844 }};
let TOUR_ON = true, TOUR_STEP = 0, TOUR_DIR = 1, TOUR_ACTIVE = [], TOUR_RAF = 0, TOUR_STEP_T = 0;
const rects = {{}};
const mkEl = (id) => ({{
  id,
  disabled: false,
  textContent: "",
  style: {{}},
  classList: {{ add() {{}}, remove() {{}}, contains: (c) => id === "dlEmpty" && c === "hidden" }},
  focus() {{}},
  scrollIntoView() {{}},
  getBoundingClientRect: () => rects[id] || {{ left: 10, top: 10, width: 100, height: 40, bottom: 50 }},
}});
const els = {{
  tourTitle: mkEl("tourTitle"),
  tourBody: mkEl("tourBody"),
  tourCount: mkEl("tourCount"),
  tourBack: mkEl("tourBack"),
  tourNext: mkEl("tourNext"),
  tourRing: mkEl("tourRing"),
  tourCard: mkEl("tourCard"),
}};
const dom = {{}};
const $ = (id) => els[id] || dom[id] || null;
const t = (s, v) => v ? s.replace(/\\{{(\\w+)\\}}/g, (_, k) => v[k]) : s;
const motionMs = () => 0;
const showTab = () => {{}};
const showSettingsTab = () => {{}};
const tourEnd = () => {{ TOUR_ON = false; }};
const requestAnimationFrame = (fn) => {{ fn(); return 1; }};
const cancelAnimationFrame = () => {{}};
const document = {{
  querySelector: (sel) => {{
    if (sel === "#binsRail") return {{ getBoundingClientRect: () => ({{ width: 0, height: 0 }}) }};
    if (sel === "#dlEmpty") return mkEl("dlEmpty");
    return mkEl(sel);
  }},
}};
{tour_block}
{steps_fn}
{app_fn}
{place_fn}
{show_fn}
{next_fn}
{back_fn}
TOUR_ACTIVE = tourApplicableSteps();
const hasBins = TOUR_ACTIVE.some((s) => s.sel === "#binsRail");
const hasDlEmpty = TOUR_ACTIVE.some((s) => s.sel === "#dlEmpty");
tourShow(false, 1);
const backDisabledOnFirst = els.tourBack.disabled;
const firstCount = els.tourCount.textContent;
// Test dynamic hidden target on Back: pretend #jobs suddenly collapses to 0x0
const jobsIdx = TOUR_ACTIVE.findIndex((s) => s.sel === "#jobs");
rects["#jobs"] = {{ width: 0, height: 0 }};
TOUR_STEP = jobsIdx + 1;
tourShow(false, 1);
const beforeBackSel = TOUR_ACTIVE[TOUR_STEP].sel;
tourBack();
const afterBackSel = TOUR_ACTIVE[TOUR_STEP].sel;
console.log(JSON.stringify({{ hasBins, hasDlEmpty, backDisabledOnFirst, firstCount, len: TOUR_ACTIVE.length, beforeBackSel, afterBackSel }}));
"""
    out = json.loads(_run_node(script))
    assert out["hasBins"] is False
    assert out["hasDlEmpty"] is False
    assert out["backDisabledOnFirst"] is True
    assert out["firstCount"] == f"1 of {out['len']}"
    assert out["beforeBackSel"] != "#jobs"
    assert out["afterBackSel"] != "#jobs"
    assert out["afterBackSel"] != out["beforeBackSel"]


# --- UX-13: complete STRINGS.id coverage, ffmpeg relabel, toast dedupe ---

def test_ux13_all_html_and_js_i18n_keys_exist_in_indonesian_dict():
    d = _strings_id()
    missing_html = []
    for attr in ("data-i18n", "data-i18n-ph", "data-i18n-title", "data-i18n-aria"):
        for m in re.finditer(rf'{attr}="([^"]*)"', HTML):
            val = html_lib.unescape(m.group(1))
            if not val.strip():
                continue
            if val not in d and val not in missing_html:
                missing_html.append(val)
    missing_js = []
    for m in re.finditer(r'\bt\(\s*("(?:[^"\\]|\\.)*")', APP):
        val = json.loads(m.group(1))
        if val not in d and val not in missing_js:
            missing_js.append(val)
    assert not missing_html, f"Missing HTML keys in STRINGS.id: {missing_html}"
    assert not missing_js, f"Missing JS t() keys in STRINGS.id: {missing_js}"


def test_ux13_relabel_rerenders_ffmpeg_and_appearance_toasts_dedupe():
    relabel = _fn(APP, "function relabelUI()")
    assert "if (FF_STATE) renderFfmpeg(FF_STATE);" in relabel
    ff_line = next(line for line in HTML.splitlines() if 'id="ffState"' in line)
    assert "data-i18n=" not in ff_line
    assert "renderFfmpeg(st)" in _fn(APP, "async function refreshFfmpeg()")
    assert 'key: "appearance"' in _fn(APP, "async function setAppearance(")
    assert 'key: "appearance"' in _fn(APP, "async function setLanguage(")

    d = _strings_id()
    render_ff = _fn(APP, "function renderFfmpeg(")
    render_chk = _fn(APP, "function renderFfmpegCheck(")
    toast_fn = _fn(APP, "function toast(")
    script = f"""
const LANG = "id";
const STRINGS = {{ en: {{}}, id: {json.dumps(d, ensure_ascii=False)} }};
function t(s, vars) {{
  const dict = STRINGS[LANG];
  let out = (dict && dict[s] != null) ? dict[s] : s;
  if (vars) for (const k in vars) out = out.split("{{" + k + "}}").join(String(vars[k]));
  return out;
}}
const mk = () => {{
  const c = [];
  const o = {{
    textContent: "", className: "", dataset: {{}}, children: [],
    classList: {{
      add(x) {{ if (!c.includes(x)) c.push(x); }},
      remove(x) {{ const i = c.indexOf(x); if (i >= 0) c.splice(i, 1); }},
      toggle(x, on) {{ if (on) this.add(x); else this.remove(x); }},
      contains(x) {{ return c.includes(x); }},
    }},
    append(...ns) {{ o.children.push(...ns); }},
    querySelector(sel) {{ return sel === ".tmsg" ? o.children.find((ch) => ch.className === "tmsg") : null; }},
    querySelectorAll(sel) {{ return sel === ".toast" ? o.children : []; }},
  }};
  return o;
}};
const els = {{ ffState: mk(), ffGet: mk(), ffRemove: mk(), ffMeta: mk(), ffCheck: mk(), ffNote: mk(), toasts: mk() }};
let FF_CHECK = null;
const $ = (id) => els[id];
const el = (tag, cls, txt) => {{ const n = mk(); n.className = cls || ""; if (txt) n.textContent = txt; return n; }};
const syncToastLane = () => {{}};
const dismiss = () => {{}};
{render_chk}
{render_ff}
{toast_fn}
renderFfmpeg({{ installed: false, supported: true, download: {{ state: "idle" }} }});
const ffState = els.ffState.textContent;
const ffMeta = els.ffMeta.textContent;
const ffGet = els.ffGet.textContent;
toast("Tema: Gelap", "info", {{ key: "appearance" }});
toast("Tema: Terang", "info", {{ key: "appearance" }});
const toastCount = els.toasts.children.length;
const toastText = els.toasts.children[0].children[1].textContent;
console.log(JSON.stringify({{ ffState, ffMeta, ffGet, toastCount, toastText }}));
"""
    out = json.loads(_run_node(script))
    assert out["ffState"] == "belum terpasang"
    assert "kualitas terbaik" in out["ffMeta"]
    assert "Unduh (~25 MB)" == out["ffGet"]
    assert out["toastCount"] == 1
    assert out["toastText"] == "Tema: Terang"


# --- UX-09: Player marks decoupled from #ovClipStart/#ovClipEnd ---

def test_ux09_player_marks_do_not_leak_into_ov_clip_fields():
    mark_fn = _fn(APP, "function markClip(")
    say_fn = _fn(APP, "function renderMarkSay()")
    cut_fn = _fn(APP, "async function cutTake()")
    open_fn = _fn(APP, "function openPlayerSrc(")
    close_fn = _fn(APP, "function closePlayer()")
    assert "ovClipStart" not in mark_fn and "ovClipEnd" not in mark_fn
    assert "ovClipStart" not in say_fn and "ovClipEnd" not in say_fn
    assert "ovClipStart" not in cut_fn and "ovClipEnd" not in cut_fn
    assert 'PLAY_MARK = { in: "", out: "" };' in open_fn
    assert 'PLAY_MARK = { in: "", out: "" };' in close_fn

    script = f"""
let PLAY_NODE = {{ currentTime: 12.9 }};
let PLAY_JOB = {{ id: "j1", filepath: "/tmp/a.mp4" }};
let PLAY_MARK = {{ in: "", out: "" }};
const els = {{
  ovClipStart: {{ value: "" }},
  ovClipEnd: {{ value: "" }},
  markSay: {{ textContent: "" }},
  cutTake: {{ classList: {{ add() {{}}, remove() {{}} }} }},
}};
let cutBody = null;
const $ = (id) => els[id];
const t = (s, v) => v ? s.replace(/\\{{(\\w+)\\}}/g, (_, k) => v[k]) : s;
const toast = () => {{}};
const refreshJobs = () => {{}};
const clock = (sec) => {{
  const m = Math.floor(sec / 60), s = Math.floor(sec % 60);
  return m + ":" + String(s).padStart(2, "0");
}};
const api = async (_path, opts) => {{ cutBody = JSON.parse(opts.body); return {{ job: {{ title: "clip" }} }}; }};
{mark_fn}
{say_fn}
{cut_fn}
(async () => {{
  markClip("in");
  PLAY_NODE.currentTime = 47.2;
  markClip("out");
  const say = els.markSay.textContent;
  await cutTake();
  console.log(JSON.stringify({{
    say, cutBody, ovStart: els.ovClipStart.value, ovEnd: els.ovClipEnd.value,
  }}));
}})();
"""
    out = json.loads(_run_node(script))
    assert out["say"] == "clip 0:12–0:48"
    assert out["cutBody"] == {"start": "0:12", "end": "0:48"}
    assert out["ovStart"] == "" and out["ovEnd"] == ""


# --- UX-14: mobile landscape transport + trimmed bottom padding ---

def test_ux14_mobile_layout_rules():
    short = CSS[CSS.index("@media (max-height: 480px)"):][:450]
    assert "#panel-settings .modal-foot" in short
    assert "#panel-ytdlp .foot-row" in short
    assert ".transport" in short
    assert "position: static;" in short
    mobile = CSS[CSS.index("@media (max-width: 899px)"):]
    assert "main { padding: 12px 12px 32px; }" in mobile
    assert "footer.meta { padding: 10px 14px 28px; }" in mobile
