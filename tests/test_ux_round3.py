"""Regression and behavior tests for UI/UX Round 3 (R3-01..R3-08, UX3-01..UX3-07)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "suravidl_engine" / "web"
APP = (WEB / "app.js").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")
ENGINE_KT = (
    ROOT / "android" / "app" / "src" / "main" / "java" / "com" / "suravidl" / "app" / "EngineService.kt"
).read_text(encoding="utf-8")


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


# --- R3-01: editAndRetry & window.suravidlShared ----------------------------

def test_r3_01_edit_and_retry_and_shared_sync_subtab_and_url_actions():
    edit_fn = _fn(APP, "function editAndRetry(")
    assert 'showSub("link");' in edit_fn
    assert "syncUrlActions();" in edit_fn
    assert "syncStartState();" in edit_fn

    shared_fn = _fn(APP, "window.suravidlShared =")
    assert 'showSub("link");' in shared_fn
    assert "syncUrlActions();" in shared_fn
    assert "syncStartState();" in shared_fn


# --- R3-02: Settings search flex layout & clean section matching ------------

def test_r3_02_settings_search_css_and_clean_section_matching():
    assert "#subwrap.is-searching .field.row.search-match { flex-wrap: wrap; }" in CSS
    tag_blk = CSS.split("#subwrap.is-searching .field.row.search-match .search-tag {")[1].split("}")[0]
    assert "flex: 0 0 100%;" in tag_blk
    assert "grid-column" not in tag_blk

    fn = _fn(APP, "function filterSettings()")
    script = f"""
const mkCls = (init = []) => ({{
  _s: new Set(init),
  add(...cs) {{ cs.forEach((c) => this._s.add(c)); }},
  remove(...cs) {{ cs.forEach((c) => this._s.delete(c)); }},
  toggle(c, on) {{ if (on === undefined) {{ this._s.has(c) ? this._s.delete(c) : this._s.add(c); }} else {{ on ? this._s.add(c) : this._s.delete(c); }} }},
  contains(c) {{ return this._s.has(c); }},
}});
const mkField = (text, ctrls = []) => {{
  const textNode = {{ textContent: text }};
  const f = {{
    childNodes: [textNode],
    tag: null,
    get textContent() {{ return this.childNodes.map((n) => n.textContent || "").join(" "); }},
    classList: mkCls(["field"]),
    firstChild: textNode,
    insertBefore(node) {{
      f.tag = node;
      f.childNodes = [node, ...f.childNodes.filter((n) => n !== node)];
      f.firstChild = node;
    }},
    querySelector(sel) {{ return sel === ":scope > .search-tag" ? f.tag : null; }},
    querySelectorAll(sel) {{ return sel === "input, select, textarea" ? ctrls : []; }},
  }};
  return f;
}};
const netProxy = mkField("Proxy socks5");
const mediaSubs = mkField("Subtitles track");
const panels = [
  {{ id: "spanel-network", classList: mkCls(["spanel", "hidden"]), fields: [netProxy], querySelectorAll: () => [netProxy] }},
  {{ id: "spanel-media", classList: mkCls(["spanel", "hidden"]), fields: [mediaSubs], querySelectorAll: () => [mediaSubs] }},
];
const stabs = {{
  network: {{ dataset: {{ stab: "network" }}, textContent: "Network", classList: mkCls(["stab"]) }},
  media: {{ dataset: {{ stab: "media" }}, textContent: "Media", classList: mkCls(["stab"]) }},
}};
const els = {{
  settingsSearch: {{ value: "" }},
  subwrap: {{ classList: mkCls(), querySelectorAll: () => panels }},
  settingsTabs: {{ classList: mkCls() }},
  settingsSearchEmpty: {{ classList: mkCls(["hidden"]) }},
}};
const $ = (id) => els[id] || null;
const el = (tag, cls, text) => {{
  const node = {{
    tag, cls, textContent: text || "",
    remove() {{
      for (const p of panels) for (const f of p.fields) {{
        if (f.tag === node) {{
          f.childNodes = f.childNodes.filter((n) => n !== node);
          f.tag = null;
        }}
      }}
    }},
  }};
  return node;
}};
const document = {{
  querySelector(sel) {{
    const m = sel.match(/data-stab="([^"]+)"/);
    return m ? stabs[m[1]] : null;
  }},
}};
const showSettingsTab = () => {{}};
{fn}
els.settingsSearch.value = "network";
filterSettings();
const freshNetwork = {{
  netMatch: netProxy.classList.contains("search-match"),
  mediaMatch: mediaSubs.classList.contains("search-match"),
}};
els.settingsSearch.value = "media";
filterSettings();
const afterSwitchMedia = {{
  netMatch: netProxy.classList.contains("search-match"),
  mediaMatch: mediaSubs.classList.contains("search-match"),
}};
console.log(JSON.stringify({{ freshNetwork, afterSwitchMedia }}));
"""
    out = json.loads(_run_node(script))
    assert out["freshNetwork"] == {"netMatch": True, "mediaMatch": False}
    assert out["afterSwitchMedia"] == {"netMatch": False, "mediaMatch": True}


# --- R3-03: tourShow switches to Link subtab for download steps -------------

def test_r3_03_tour_show_switches_to_link_subtab():
    tour_fn = _fn(APP, "function tourShow(")
    assert 'if (step.tab === "download" && typeof showSub === "function") showSub("link");' in tour_fn


# --- R3-04: resetUrlEntry clears scopes and single-video overrides ----------

def test_r3_04_reset_url_entry_clears_scopes_and_overrides():
    fn = _fn(APP, "function resetUrlEntry()")
    assert 'src: "—"' in fn
    assert 'fmt: "—"' in fn
    assert 'size: "—"' in fn
    for oid in ("ovTitle", "ovArtist", "ovClipStart", "ovClipEnd"):
        assert f'$("{oid}")' in fn
    assert "renderOvCount()" in fn


# --- R3-05: yt-dlp Save bar parity & Discard --------------------------------

def test_r3_05_ytdlp_save_bar_parity():
    assert 'class="foot-row is-clean"' in HTML
    assert 'id="ytdlpDiscard"' in HTML
    assert "#panel-ytdlp .foot-row.is-clean" in CSS
    dirty_fn = _fn(APP, "function markSettingsDirty(")
    assert 'yfoot.classList.toggle("is-clean", !on);' in dirty_fn
    assert '$("ytdlpDiscard")' in dirty_fn
    assert '$("ytdlpDiscard").onclick = discardSettingsChanges;' in APP


# --- R3-06: renderBins includes LANG in sig ---------------------------------

def test_r3_06_render_bins_includes_lang_in_sig():
    bins_fn = _fn(APP, "function renderBins(")
    assert '+ "|" + LANG;' in bins_fn


# --- R3-07: Global drag-drop banner & `/` visibility guard ------------------

def test_r3_07_global_drop_banner_and_slash_visibility():
    assert 'id="globalDropBanner"' in HTML
    assert ".global-drop-banner" in CSS
    init_fn = _fn(APP, "function initUrlActions()")
    assert "globalDropBanner" in init_fn
    assert "card.offsetParent !== null" in init_fn

    sc_fn = _fn(APP, "function handleAppShortcut(")
    assert "target && target.offsetParent !== null" in sc_fn
    script = f"""
const TABS = ["download", "queue", "settings", "ytdlp"];
let TOUR_ON = false;
let SETTINGS_DIRTY = false;
let SUBTAB = "link";
let focused = 0;
const els = {{
  queueSearch: {{ offsetParent: null, focus() {{ focused += 1; }} }},
}};
const $ = (id) => els[id] || null;
const document = {{
  body: {{ dataset: {{ tab: "queue" }} }},
  querySelector: () => null,
}};
const showTab = () => {{}};
const openFaq = () => {{}};
const toast = () => {{}};
{sc_fn}
const e = {{ key: "/", ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,
            target: {{ tagName: "BODY" }}, prevented: false, preventDefault() {{ this.prevented = true; }} }};
const handled = handleAppShortcut(e);
console.log(JSON.stringify({{ handled, prevented: e.prevented, focused }}));
"""
    out = json.loads(_run_node(script))
    assert out == {"handled": False, "prevented": False, "focused": 0}


# --- R3-08: EngineService ID strings & desktop _try_tray quit guard ---------

def test_r3_08_android_notifications_localized():
    assert 'if (isId) "menyelesaikan" else "finishing up"' in ENGINE_KT
    assert 'if (isId) "mengunduh…" else "downloading…"' in ENGINE_KT
    assert 'if (isId) "suravidl — ${jobs.size} mengunduh" else "suravidl — ${jobs.size} downloading"' in ENGINE_KT
    assert 'if (isId) "suravidl — mengunduh" else "suravidl — downloading"' in ENGINE_KT
    assert 'if (isId) "menyiapkan mesin…" else "starting engine…"' in ENGINE_KT
    assert 'if (isId) "mesin berjalan — tidak ada unduhan aktif"' in ENGINE_KT


def test_r3_08_try_tray_quit_guards_active_jobs(monkeypatch, tmp_path):
    from suravidl_engine import desktop_shell as ds

    stopped = []
    exited = []
    opened = []

    class _Item:
        def __init__(self, text, action, default=False):
            self.text = text
            self.action = action

    class _Menu:
        def __init__(self, *items):
            self.items = items

    class _Icon:
        def __init__(self, name, image, title, menu):
            self.menu = menu

        def stop(self):
            stopped.append(True)

    fake_pystray = types.ModuleType("pystray")
    fake_pystray.MenuItem = _Item
    fake_pystray.Menu = _Menu
    fake_pystray.Icon = _Icon
    fake_pil = types.ModuleType("PIL")
    fake_img = types.ModuleType("PIL.Image")
    fake_img.open = lambda path: ("img", str(path))
    fake_pil.Image = fake_img
    monkeypatch.setitem(sys.modules, "pystray", fake_pystray)
    monkeypatch.setitem(sys.modules, "PIL", fake_pil)
    monkeypatch.setitem(sys.modules, "PIL.Image", fake_img)
    monkeypatch.setattr(ds.webbrowser, "open", lambda u: opened.append(u))
    monkeypatch.setattr(os, "_exit", lambda code: exited.append(code))

    # Active jobs -> decline quit, open browser UI
    monkeypatch.setattr(ds, "read_active", lambda url, tok: 2)
    icon = ds._try_tray("http://127.0.0.1:8787/", tmp_path, token="tok123")
    quit_item = [i for i in icon.menu.items if i.text == "Quit suravidl"][0]
    quit_item.action(icon, quit_item)
    assert stopped == [] and exited == []
    assert opened == ["http://127.0.0.1:8787/"]

    # Zero active jobs -> stop tray and exit
    monkeypatch.setattr(ds, "read_active", lambda url, tok: 0)
    quit_item.action(icon, quit_item)
    assert stopped == [True] and exited == [0]


# --- UX3-01: Un-stick clean Save bars & beforeunload ------------------------

def test_ux3_01_clean_save_bars_static_and_beforeunload():
    clean_block = re.search(
        r"#panel-settings \.modal-foot\.is-clean,\s*#panel-ytdlp \.foot-row\.is-clean\s*\{([^}]+)\}",
        CSS,
    )
    assert clean_block and "position: static;" in clean_block.group(1)
    dirty_block = re.search(
        r"#panel-settings \.modal-foot\.is-dirty,\s*#panel-ytdlp \.foot-row\.is-dirty\s*\{([^}]+)\}",
        CSS,
    )
    assert dirty_block and "position: sticky;" in dirty_block.group(1)
    assert 'window.addEventListener("beforeunload"' in APP
    assert "!ANDROID() && SETTINGS_DIRTY" in APP


# --- UX3-02: Toast lane re-sync & 3-toast non-sticky cap --------------------

def test_ux3_02_toast_cap_preserves_sticky_and_resyncs():
    show_tab = _fn(APP, "function showTab(")
    render_probe = _fn(APP, "function renderProbe(")
    assert "syncToastLane();" in show_tab
    assert "syncToastLane();" in render_probe
    assert "#panel-ytdlp .foot-row" in _fn(APP, "function syncToastLane()")

    toast_fn = _fn(APP, "function toast(")
    script = f"""
const mkNode = (cls = "", text = "") => {{
  const set = new Set(cls ? cls.split(/\\s+/) : []);
  const n = {{
    _cls: cls,
    dataset: {{}},
    children: [],
    get className() {{ return [...set].join(" "); }},
    set className(v) {{ set.clear(); v.split(/\\s+/).filter(Boolean).forEach((c) => set.add(c)); }},
    textContent: text,
    classList: {{
      add: (c) => set.add(c),
      remove: (c) => set.delete(c),
      contains: (c) => set.has(c),
    }},
    append(...xs) {{ this.children.push(...xs); }},
    querySelector(sel) {{ return sel === ".tmsg" ? this.children.find((c) => c.className === "tmsg") : null; }},
    querySelectorAll(sel) {{ return sel === ".toast" ? this.children.filter((c) => !c.classList.contains("leaving")) : []; }},
  }};
  return n;
}};
const lane = mkNode();
const $ = (id) => (id === "toasts" ? lane : null);
const el = (tag, cls, text) => mkNode(cls, text || "");
const syncToastLane = () => {{}};
const dismiss = (n) => {{ n.classList.add("leaving"); }};
{toast_fn}
toast("update ready", "ok", {{ sticky: true }});
toast("info 1", "info");
toast("ok 2", "ok");
toast("ok 3", "ok");
toast("ok 4", "ok");
const alive = lane.children.filter((c) => !c.classList.contains("leaving"));
const texts = alive.map((c) => c.children[1].textContent);
toast("clip: A", "ok", {{ key: "clip" }});
toast("clip: B", "ok", {{ key: "clip" }});
const afterKey = lane.children.filter((c) => !c.classList.contains("leaving")).map((c) => c.children[1].textContent);
console.log(JSON.stringify({{ texts, afterKey }}));
"""
    out = json.loads(_run_node(script))
    assert "update ready" in out["texts"]
    assert "info 1" not in out["texts"]
    assert out["texts"] == ["update ready", "ok 2", "ok 3", "ok 4"]
    assert out["afterKey"].count("clip: B") == 1
    assert "clip: A" not in out["afterKey"]


# --- UX3-03: Aggregate Queue throughput -------------------------------------

def test_ux3_03_aggregate_queue_speed():
    sum_fn = _fn(APP, "function sumActiveSpeed(")
    hb_fn = _fn(APP, "function humanBytes(")
    script = f"""
const ACTIVE = new Set(["queued", "downloading", "merging"]);
{hb_fn}
{sum_fn}
const total = sumActiveSpeed([
  {{ status: "downloading", progress: {{ speed: 2.5 * 1024 * 1024 }} }},
  {{ status: "downloading", progress: {{ speed: 3.6 * 1024 * 1024 }} }},
  {{ status: "paused", progress: {{ speed: 9 * 1024 * 1024 }} }},
  {{ status: "completed", progress: {{ speed: 12 * 1024 * 1024 }} }},
  {{ status: "downloading", progress: {{}} }},
]);
console.log(JSON.stringify({{ total, formatted: humanBytes(total) + "/s" }}));
"""
    out = json.loads(_run_node(script))
    assert out["formatted"] == "6.1 MB/s"
    assert '"{n} running · {speed}"' in APP
    assert _strings_id()["{n} running · {speed}"] == "{n} berjalan · {speed}"


# --- UX3-04: Reset to defaults + clean Ctrl/Cmd+S ---------------------------

def test_ux3_04_reset_defaults_preserves_user_prefs_and_clean_ctrl_s():
    from suravidl_engine.settings import DEFAULTS

    assert 'id="resetDefaultsBtn"' in HTML
    m = re.search(r"const SETTINGS_RESET_DEFAULTS = \{([^}]+)\};", APP)
    assert m, "SETTINGS_RESET_DEFAULTS missing"
    block = m.group(1)
    for keep in ("download_dir", "theme", "glass", "accent", "language", "cookies_file"):
        assert f"{keep}:" not in block
    assert f'filename_template: "{DEFAULTS["filename_template"]}"' in block
    assert f'retries: {DEFAULTS["retries"]}' in block

    sc_fn = _fn(APP, "function handleAppShortcut(")
    script = f"""
const TABS = ["download", "queue", "settings", "ytdlp"];
let TOUR_ON = false;
let SETTINGS_DIRTY = false;
let SUBTAB = "link";
const toasts = [];
const $ = () => null;
const t = (s) => s;
const toast = (m, k, o) => toasts.push({{ m, k, o }});
const document = {{ body: {{ dataset: {{ tab: "settings" }} }}, querySelector: () => null }};
const showTab = () => {{}};
const openFaq = () => {{}};
{sc_fn}
const e = {{ key: "s", ctrlKey: true, metaKey: false, altKey: false, shiftKey: false,
            target: {{ tagName: "BODY" }}, prevented: false, preventDefault() {{ this.prevented = true; }} }};
const handled = handleAppShortcut(e);
console.log(JSON.stringify({{ handled, prevented: e.prevented, toasts }}));
"""
    out = json.loads(_run_node(script))
    assert out["handled"] is True
    assert out["prevented"] is True
    assert out["toasts"][0]["m"] == "Already saved"
    assert out["toasts"][0]["o"]["key"] == "saved"


# --- UX3-05: Session-only recent links --------------------------------------

def test_ux3_05_recent_links_session_only():
    assert 'id="urlRecentBtn"' in HTML
    assert 'id="recentPopover"' in HTML
    assert 'id="recentClearBtn"' in HTML
    assert "sessionStorage" in _fn(APP, "function loadRecentLinks()")
    assert "sessionStorage" in _fn(APP, "function saveRecentLinks(")
    assert "localStorage" not in _fn(APP, "function loadRecentLinks()")
    assert "localStorage" not in _fn(APP, "function saveRecentLinks(")
    assert "localStorage" not in _fn(APP, "function clearRecentLinks()")

    fns = "\n".join([
        'const RECENT_LINKS_KEY = "suravidl.recent_links";',
        "const RECENT_LINKS_MAX = 5;",
        _fn(APP, "function loadRecentLinks()"),
        _fn(APP, "function saveRecentLinks("),
        _fn(APP, "function recordRecentLink("),
    ])
    script = f"""
const store = {{}};
const sessionStorage = {{
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => {{ store[k] = v; }},
  removeItem: (k) => {{ delete store[k]; }},
}};
const renderRecentLinks = () => {{}};
const syncUrlActions = () => {{}};
{fns}
for (let i = 1; i <= 7; i++) recordRecentLink("https://example.com/" + i, "Title " + i);
recordRecentLink("https://example.com/5", "Updated 5");
const list = loadRecentLinks();
console.log(JSON.stringify({{ count: list.length, first: list[0], last: list[4] }}));
"""
    out = json.loads(_run_node(script))
    assert out["count"] == 5
    assert out["first"] == {"url": "https://example.com/5", "title": "Updated 5"}
    assert out["last"] == {"url": "https://example.com/3", "title": "Title 3"}


# --- UX3-06: Shortcut hints, ? FAQ jump, Mark in/out tooltips ---------------

def test_ux3_06_shortcuts_tooltips_and_faq_jump():
    assert 'title="Probe (Enter)"' in HTML
    assert 'title="Download now (Ctrl+Enter)"' in HTML
    assert 'title="Save (Ctrl+S)"' in HTML
    assert 'title="Mark trim start"' in HTML
    assert 'title="Mark trim end"' in HTML
    assert "write the player's clock into the clip start" not in HTML
    assert "write the player's clock into the clip end" not in HTML

    sc_fn = _fn(APP, "function handleAppShortcut(")
    assert 'openFaq({ section: "shortcuts" });' in sc_fn
    assert 'it.dataset.faqKey = "shortcuts";' in _fn(APP, "function buildFaqList()")


# --- UX3-07: Mobile collapsible probe secondary options ---------------------

def test_ux3_07_mobile_probe_more_options():
    assert 'id="probeMoreBtn"' in HTML
    assert 'id="probeMoreBody"' in HTML
    assert 'aria-controls="probeMoreBody"' in HTML
    body_start = HTML.index('id="probeMoreBody"')
    body_end = HTML.index('id="playlistRow"')
    seg = HTML[body_start:body_end]
    for rid in ('id="audioLangRow"', 'id="subsRow"', 'id="chapterRow"'):
        assert rid in seg
    assert ".probe-more-body { display: contents; }" in CSS
    assert "@media (max-width: 599px)" in CSS


# --- EN/ID parity for all new Round-3 strings -------------------------------

def test_round3_id_dictionary_entries():
    d = _strings_id()
    required = [
        "{n} running · {speed}",
        "Defaults",
        "Reset to defaults",
        "Settings reset to defaults",
        "Already saved",
        "Recent links",
        "Clear recent",
        "recent links cleared",
        "Probe (Enter)",
        "Download now (Ctrl+Enter)",
        "Save (Ctrl+S)",
        "Mark trim start",
        "Mark trim end",
        "More options",
        "Less options",
    ]
    for k in required:
        assert k in d and d[k], f"missing ID translation for {k!r}"
