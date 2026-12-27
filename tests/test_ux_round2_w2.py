"""Regression tests for UI/UX Round 2, Web Wave 2 (download deck + power tools)."""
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


# --- UX2-02: Batch isolation + preset picker + toast button ----------------

def test_ux2_02_batch_isolated_from_link_overrides_and_has_preset_picker():
    assert 'id="batchPresetRow"' in HTML
    assert 'id="batchPreset"' in HTML
    assert 'id="batchDefaultBadge"' in HTML
    batch_fn = _fn(APP, "function initBatch()")
    assert "OV.preset" not in batch_fn
    assert "readOv()" not in batch_fn
    assert "clearOv()" not in batch_fn
    assert "buildBatchPayload(urls)" in batch_fn
    assert 't("Show queue")' in batch_fn

    build_fn = _fn(APP, "function buildBatchPayload(")
    script = f"""
const els = {{ batchPreset: {{ value: "" }} }};
const $ = (id) => els[id] || null;
const OV = {{ preset: "audio-mp3", patch: {{ meta_title: "Custom", download_sections: "0:10-0:20", split_chapters: true }} }};
const readOv = () => ({{ ...OV.patch }});
{build_fn}
const a = buildBatchPayload(["https://example.com/a", "https://example.com/b"]);
els.batchPreset.value = "audio-flac";
const b = buildBatchPayload(["https://example.com/a"]);
console.log(JSON.stringify({{ a, b }}));
"""
    out = json.loads(_run_node(script))
    assert out["a"] == {"urls": ["https://example.com/a", "https://example.com/b"]}
    assert out["b"] == {"urls": ["https://example.com/a"], "preset": "audio-flac"}
    assert "overrides" not in out["a"] and "overrides" not in out["b"]


def test_ux2_02_batch_presets_populate_and_show_default_badge():
    fn = _fn(APP, "function renderBatchPresets()")
    script = f"""
const mk = (tag, cls, text) => ({{
  tag, cls, textContent: text || "", value: "", innerHTML: "", label: "",
  children: [], options: [],
  classList: {{ _s: new Set(), add(c) {{ this._s.add(c); }}, remove(c) {{ this._s.delete(c); }}, contains(c) {{ return this._s.has(c); }} }},
  append(...ns) {{
    for (const n of ns) {{
      this.children.push(n);
      if (n.tag === "option") this.options.push(n);
      if (n.children) this.options.push(...n.children.filter((c) => c.tag === "option"));
    }}
  }},
}});
const el = (tag, cls, text) => mk(tag, cls, text);
const document = {{ createElement: (t) => mk(t) }};
const els = {{ batchPreset: mk("select"), batchDefaultBadge: mk("span") }};
els.batchDefaultBadge.classList.add("hidden");
const $ = (id) => els[id] || null;
const t = (s, v) => v ? Object.entries(v).reduce((a, [k, val]) => a.replace("{{" + k + "}}", val), s) : s;
const PRESETS = [
  {{ name: "audio-mp3", builtin: true, description: "mp3 192k" }},
  {{ name: "podcast", builtin: false, description: "voice" }},
];
let SETTINGS_SNAPSHOT = {{ default_preset: "audio-mp3" }};
{fn}
renderBatchPresets();
const withDef = {{
  badge: els.batchDefaultBadge.textContent,
  badgeHidden: els.batchDefaultBadge.classList.contains("hidden"),
  firstOpt: els.batchPreset.children[0].textContent,
  firstVal: els.batchPreset.children[0].value,
  optVals: els.batchPreset.options.map((o) => o.value),
}};
SETTINGS_SNAPSHOT = {{ default_preset: "" }};
renderBatchPresets();
console.log(JSON.stringify({{
  withDef,
  noDefHidden: els.batchDefaultBadge.classList.contains("hidden"),
}}));
"""
    out = json.loads(_run_node(script))
    assert out["withDef"]["badge"] == "Default preset: audio-mp3"
    assert out["withDef"]["badgeHidden"] is False
    assert out["withDef"]["firstOpt"] == "Use my settings"
    assert out["withDef"]["firstVal"] == ""
    assert out["withDef"]["optVals"] == ["", "audio-mp3", "podcast"]
    assert out["noDefHidden"] is True


# --- UX2-03: Probe truth for quality chips + media identity ----------------

def test_ux2_03_quality_row_filters_by_probe_truth():
    fn = _fn(APP, "function renderQualityRow(")
    script = f"""
const mk = (tag, cls, text) => ({{
  tag, cls, textContent: text || "", title: "", innerHTML: "", dataset: {{}},
  children: [],
  classList: {{ _s: new Set(["hidden"]), add(c) {{ this._s.add(c); }}, remove(c) {{ this._s.delete(c); }}, contains(c) {{ return this._s.has(c); }} }},
  append(c) {{ this.children.push(c); }},
}});
const el = (tag, cls, text) => mk(tag, cls, text);
const els = {{ qualityRow: mk("div"), qualityBtns: mk("span") }};
const $ = (id) => els[id] || null;
const t = (s, v) => v ? Object.entries(v).reduce((a, [k, val]) => a.replace("{{" + k + "}}", val), s) : s;
const humanBytes = (n) => n + "B";
const QUALITY_EST = {{}};
const LAST_PROBE = null;
const hasVideo = (f) => !!(f.vcodec && f.vcodec !== "none") || !!f.height;
const OV = {{ qualities: [
  {{ key: "best", label: "Best", fmt: "bv*+ba/b" }},
  {{ key: "2160", label: "2160p", fmt: "bv*[height<=2160]+ba/b" }},
  {{ key: "1440", label: "1440p", fmt: "bv*[height<=1440]+ba/b" }},
  {{ key: "1080", label: "1080p", fmt: "bv*[height<=1080]+ba/b" }},
  {{ key: "720", label: "720p", fmt: "bv*[height<=720]+ba/b" }},
  {{ key: "480", label: "480p", fmt: "bv*[height<=480]+ba/b" }},
] }};
{fn}
renderQualityRow("u", "", [{{ format_id: "1", ext: "mp4", vcodec: "h264", height: 1080 }}]);
const singleHidden = els.qualityRow.classList.contains("hidden");
renderQualityRow("u", "", [
  {{ format_id: "1", ext: "m4a", vcodec: "none", acodec: "aac" }},
  {{ format_id: "2", ext: "opus", vcodec: "none", acodec: "opus" }},
]);
const audioOnlyHidden = els.qualityRow.classList.contains("hidden");
renderQualityRow("u", "", [
  {{ format_id: "18", ext: "mp4", vcodec: "h264", height: 360 }},
  {{ format_id: "135", ext: "mp4", vcodec: "h264", height: 480 }},
]);
const max480Hidden = els.qualityRow.classList.contains("hidden");
const max480Labels = els.qualityBtns.children.map((b) => b.textContent);
console.log(JSON.stringify({{ singleHidden, audioOnlyHidden, max480Hidden, max480Labels }}));
"""
    out = json.loads(_run_node(script))
    assert out["singleHidden"] is True
    assert out["audioOnlyHidden"] is True
    assert out["max480Hidden"] is False
    assert out["max480Labels"] == ["Best", "480p"]


def test_ux2_03_probe_header_has_lazy_thumb_and_uploader():
    assert 'id="probeThumb"' in HTML
    assert 'loading="lazy"' in HTML
    assert 'referrerpolicy="no-referrer"' in HTML
    assert 'id="probeUploader"' in HTML
    assert ".probe-thumb" in CSS
    assert "width: 88px; height: 50px;" in CSS
    rp = _fn(APP, "function renderProbe(")
    assert "/^https?:\\/\\//i.test(rawThumb)" in rp
    assert "thumb.onerror" in rp
    assert "info.uploader || info.channel" in rp


# --- UX-05: Playlist deck honesty + single starter -------------------------

def test_ux05_display_extractor_playlist_headers_and_single_starter():
    fn = _fn(APP, "function displayExtractor(")
    script = f"""
{fn}
console.log(JSON.stringify([
  displayExtractor("youtube:tab"),
  displayExtractor("youtube:playlist"),
  displayExtractor("youtube"),
  displayExtractor("tiktok:playlist"),
  displayExtractor("generic"),
  displayExtractor(""),
]));
"""
    assert json.loads(_run_node(script)) == [
        "YouTube", "YouTube", "YouTube", "TikTok", "generic", "",
    ]
    assert 'id="playlistBtn" class="btn sm hidden" hidden aria-hidden="true" tabindex="-1"' in HTML
    assert "function setFormatsHead(isPlaylist)" in APP
    assert 'ths[0].textContent = "#";' in APP
    assert 't("Title")' in APP and 't("Duration")' in APP
    assert 't("START · {n} items"' in APP
    assert 't("START · {n} selected"' in APP
    d = _strings_id()
    assert d["Duration"] == "Durasi"
    assert d["START · {n} items"] == "MULAI · {n} item"
    assert d["START · {n} selected"] == "MULAI · {n} dipilih"


# --- UX2-04: Zero-friction URL entry ---------------------------------------

def test_ux2_04_url_clear_paste_and_drag_drop():
    assert 'id="urlPasteBtn"' in HTML
    assert 'id="urlClearBtn"' in HTML
    assert 'id="dropHint"' in HTML
    assert ".paste-card.drop-active" in CSS
    assert "navigator.clipboard.readText" in APP
    assert 'window.addEventListener("dragover"' in APP
    assert 'window.addEventListener("drop"' in APP
    fn = _fn(APP, "function extractUrlsFromText(")
    script = f"""
const BARE_HOST = /^[a-z0-9-]+(\\.[a-z0-9-]+)+(:\\d+)?(\\/\\S*)?$/i;
{fn}
console.log(JSON.stringify({{
  one: extractUrlsFromText("https://youtu.be/abc123"),
  two: extractUrlsFromText("https://youtu.be/a\\nhttps://example.com/v.mp4"),
  bare: extractUrlsFromText("youtu.be/xyz not-a-link"),
  empty: extractUrlsFromText("just random words"),
}}));
"""
    out = json.loads(_run_node(script))
    assert out["one"] == ["https://youtu.be/abc123"]
    assert out["two"] == ["https://youtu.be/a", "https://example.com/v.mp4"]
    assert out["bare"] == ["youtu.be/xyz"]
    assert out["empty"] == []
    reset_fn = _fn(APP, "function resetUrlEntry()")
    assert 'PROBE_FAILED_URL = "";' in reset_fn
    assert 'PROBE_OK_URL = "";' in reset_fn
    assert "inp.focus();" in reset_fn


# --- UX2-06: Chapters toggle + Studio preset immediate apply ---------------

def test_ux2_06_chapter_toggle_and_immediate_preset_apply():
    assert 'id="ovApply"' not in HTML
    assert 'id="ovClear"' in HTML
    init_ov = _fn(APP, "function initOverrides()")
    assert '$("ovPreset").onchange =' in init_ov
    assert "applyOvPreset();" in init_ov
    assert "ovApply" not in init_ov
    assert "syncChapterChipState" in _fn(APP, "function renderChapterChips(")
    assert "aria-pressed" in _fn(APP, "function syncChapterChipState()")
    assert 'toast(t("clip cleared"), "ok", { key: "clip" })' in _fn(APP, "function renderChapterChips(")


# --- UX2-07: Show-queue toast action + live tab title ----------------------

def test_ux2_07_show_queue_toast_and_live_title():
    start_fn = _fn(APP, "async function startJob(")
    assert 't("Show queue")' in start_fn
    assert "_SUPPRESS_QUEUE_TOAST" in start_fn
    quick_fn = _fn(APP, "async function quickStart()")
    assert "_SUPPRESS_QUEUE_TOAST = true;" in quick_fn
    title_fn = _fn(APP, "function updateDocumentTitle(")
    script = f"""
let _ANDROID = false;
const ANDROID = () => _ANDROID;
const ACTIVE = new Set(["queued", "downloading", "merging"]);
let JOBS_ACTIVE_NOW = false;
const t = (s) => s;
const progressPct = (j) => (j.progress && j.progress.total_bytes) ? (j.progress.downloaded_bytes / j.progress.total_bytes) * 100 : 0;
const document = {{ title: "suravidl" }};
let _TITLE_HAD_ACTIVE = false;
let _TITLE_DONE_UNTIL = 0;
let _TITLE_DONE_TIMER = null;
const setTimeout = () => 1;
const clearTimeout = () => {{}};
{title_fn}
updateDocumentTitle([]);
const idle = document.title;
updateDocumentTitle([
  {{ status: "downloading", progress: {{ downloaded_bytes: 50, total_bytes: 100 }} }},
  {{ status: "downloading", progress: {{ downloaded_bytes: 34, total_bytes: 100 }} }},
]);
const active = document.title;
updateDocumentTitle([{{ status: "completed" }}]);
const done = document.title;
_ANDROID = true;
document.title = "android-owned";
updateDocumentTitle([{{ status: "downloading", progress: {{ downloaded_bytes: 10, total_bytes: 100 }} }}]);
const androidUnchanged = document.title;
console.log(JSON.stringify({{ idle, active, done, androidUnchanged }}));
"""
    out = json.loads(_run_node(script))
    assert out == {
        "idle": "suravidl",
        "active": "(2) 42% · suravidl",
        "done": "✓ Done · suravidl",
        "androidUnchanged": "android-owned",
    }


# --- UX2-08: Desktop keyboard shortcuts + FAQ entry ------------------------

def test_ux2_08_keyboard_shortcuts_and_faq_entry():
    fn = _fn(APP, "function handleAppShortcut(")
    script = f"""
const TABS = ["download", "queue", "settings", "ytdlp"];
let TOUR_ON = false;
let SETTINGS_DIRTY = false;
let SUBTAB = "link";
const events = [];
const mkEl = (name) => ({{
  name,
  focus() {{ events.push("focus:" + name); }},
  click() {{ events.push("click:" + name); }},
}});
const els = {{
  url: mkEl("url"),
  batchUrls: mkEl("batchUrls"),
  followUrl: mkEl("followUrl"),
  queueSearch: mkEl("queueSearch"),
  settingsSearch: mkEl("settingsSearch"),
  optionsSearch: mkEl("optionsSearch"),
  setSave: mkEl("setSave"),
  ytdlpSave: mkEl("ytdlpSave"),
}};
const $ = (id) => els[id] || null;
const document = {{
  body: {{ dataset: {{ tab: "download" }} }},
  querySelector: () => null,
}};
const showTab = (t) => {{ document.body.dataset.tab = t; events.push("tab:" + t); }};
const t = (s) => s;
const toast = (m) => events.push("toast:" + m);
const openFaq = (opts) => events.push("faq:" + ((opts && opts.section) || ""));
{fn}
const fire = (opts) => {{
  const e = {{ key: "", ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,
               target: {{ tagName: "BODY" }}, prevented: false,
               preventDefault() {{ this.prevented = true; }}, ...opts }};
  const r = handleAppShortcut(e);
  return {{ r, prevented: e.prevented }};
}};
const rSlashDl = fire({{ key: "/" }});
const rAlt2 = fire({{ key: "2", altKey: true }});
const rSlashQ = fire({{ key: "/" }});
const rTyping = fire({{ key: "/", target: {{ tagName: "INPUT" }} }});
const rAlt3 = fire({{ key: "3", altKey: true }});
const rCleanSave = fire({{ key: "s", ctrlKey: true, target: {{ tagName: "INPUT" }} }});
SETTINGS_DIRTY = true;
const rDirtySave = fire({{ key: "s", ctrlKey: true, target: {{ tagName: "INPUT" }} }});
const rAlt4 = fire({{ key: "4", altKey: true }});
const rYtdlpSave = fire({{ key: "s", metaKey: true, target: {{ tagName: "TEXTAREA" }} }});
console.log(JSON.stringify({{ events, rSlashDl, rAlt2, rSlashQ, rTyping, rCleanSave, rDirtySave, rYtdlpSave }}));
"""
    out = json.loads(_run_node(script))
    assert out["events"] == [
        "focus:url", "tab:queue", "focus:queueSearch", "tab:settings",
        "toast:Already saved", "click:setSave", "tab:ytdlp", "click:ytdlpSave",
    ]
    assert out["rSlashDl"]["prevented"] is True
    assert out["rTyping"]["r"] is False
    assert out["rCleanSave"]["r"] is True
    assert out["rCleanSave"]["prevented"] is True
    assert out["rDirtySave"]["prevented"] is True
    assert out["rYtdlpSave"]["prevented"] is True

    assert '"Keyboard shortcuts"' in APP
    d = _strings_id()
    assert d["Keyboard shortcuts"] == "Pintasan keyboard"


# --- UX2-09: Cross-section Settings search ---------------------------------

def test_ux2_09_settings_search_filters_live_dom_and_restores():
    assert 'id="settingsSearch"' in HTML
    assert 'id="settingsSearchEmpty"' in HTML
    assert '"settingsSearch"' in APP
    assert "function filterSettings()" in APP
    assert "cloneNode" not in _fn(APP, "function filterSettings()")

    fn = _fn(APP, "function filterSettings()")
    script = f"""
const mkCls = (init = []) => ({{
  _s: new Set(init),
  add(...cs) {{ cs.forEach((c) => this._s.add(c)); }},
  remove(...cs) {{ cs.forEach((c) => this._s.delete(c)); }},
  toggle(c, on) {{ if (on === undefined) {{ this._s.has(c) ? this._s.delete(c) : this._s.add(c); }} else {{ on ? this._s.add(c) : this._s.delete(c); }} }},
  contains(c) {{ return this._s.has(c); }},
}});
const mkField = (text, hidden = false, ctrls = []) => {{
  const f = {{
    textContent: text,
    tag: null,
    classList: mkCls(hidden ? ["field", "hidden"] : ["field"]),
    firstChild: null,
    insertBefore(node) {{ f.tag = node; f.firstChild = node; }},
    querySelector(sel) {{ return sel === ":scope > .search-tag" ? f.tag : null; }},
    querySelectorAll(sel) {{ return sel === "input, select, textarea" ? ctrls : []; }},
  }};
  return f;
}};
const netProxy = mkField("Proxy socks5");
const authCookies = mkField("Cookies file", false, [{{ placeholder: "cookies.txt", title: "", getAttribute: () => null }}]);
const hiddenQuick = mkField("Quick share proxy", true);
const panels = [
  {{ id: "spanel-network", classList: mkCls(["spanel", "hidden"]), fields: [netProxy], querySelectorAll: () => [netProxy] }},
  {{ id: "spanel-auth", classList: mkCls(["spanel", "hidden"]), fields: [authCookies], querySelectorAll: () => [authCookies] }},
  {{ id: "spanel-general", classList: mkCls(["spanel"]), fields: [hiddenQuick], querySelectorAll: () => [hiddenQuick] }},
  {{ id: "spanel-device", classList: mkCls(["spanel", "hidden"]), fields: [], querySelectorAll: () => [] }},
];
const stabs = {{
  network: {{ dataset: {{ stab: "network" }}, textContent: "Network", classList: mkCls(["stab"]) }},
  auth: {{ dataset: {{ stab: "auth" }}, textContent: "Authentication", classList: mkCls(["stab"]) }},
  general: {{ dataset: {{ stab: "general" }}, textContent: "General", classList: mkCls(["stab", "active"]) }},
  device: {{ dataset: {{ stab: "device" }}, textContent: "Device", classList: mkCls(["stab", "hidden"]) }},
}};
const els = {{
  settingsSearch: {{ value: "" }},
  subwrap: {{ classList: mkCls(), querySelectorAll: () => panels }},
  settingsTabs: {{ classList: mkCls() }},
  settingsSearchEmpty: {{ classList: mkCls(["hidden"]) }},
}};
const $ = (id) => els[id] || null;
const el = (tag, cls, text) => ({{
  tag, cls, textContent: text || "",
  remove() {{
    for (const p of panels) for (const f of p.fields) if (f.tag === this) f.tag = null;
  }},
}});
const document = {{
  querySelector(sel) {{
    if (sel === "#settingsTabs .stab.active") return stabs.general;
    const m = sel.match(/data-stab="([^"]+)"/);
    return m ? stabs[m[1]] : null;
  }},
}};
let restored = null;
const showSettingsTab = (name) => {{
  restored = name;
  panels.forEach((p) => p.classList.toggle("hidden", p.id !== "spanel-" + name));
}};
{fn}
els.settingsSearch.value = "proxy";
filterSettings();
const proxyRes = {{
  searching: els.subwrap.classList.contains("is-searching"),
  netHidden: panels[0].classList.contains("hidden"),
  netMatch: netProxy.classList.contains("search-match"),
  netTag: netProxy.tag && netProxy.tag.textContent,
  hiddenStillHidden: hiddenQuick.classList.contains("hidden") && !hiddenQuick.classList.contains("search-match"),
  authHidden: panels[1].classList.contains("hidden"),
  emptyHidden: els.settingsSearchEmpty.classList.contains("hidden"),
}};
els.settingsSearch.value = "zzzz-no-match";
filterSettings();
const emptyRes = {{ emptyHidden: els.settingsSearchEmpty.classList.contains("hidden") }};
els.settingsSearch.value = "";
filterSettings();
const clearRes = {{
  restored,
  searching: els.subwrap.classList.contains("is-searching"),
  netTagGone: netProxy.tag === null,
  generalVisible: !panels[2].classList.contains("hidden"),
  netHiddenAgain: panels[0].classList.contains("hidden"),
}};
console.log(JSON.stringify({{ proxyRes, emptyRes, clearRes }}));
"""
    out = json.loads(_run_node(script))
    assert out["proxyRes"] == {
        "searching": True,
        "netHidden": False,
        "netMatch": True,
        "netTag": "Network",
        "hiddenStillHidden": True,
        "authHidden": True,
        "emptyHidden": True,
    }
    assert out["emptyRes"] == {"emptyHidden": False}
    assert out["clearRes"] == {
        "restored": "general",
        "searching": False,
        "netTagGone": True,
        "generalVisible": True,
        "netHiddenAgain": True,
    }
