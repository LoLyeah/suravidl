"""Regression pins for UI/UX Round 2 — Native track (Android + extension + desktop shell)."""
from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KT = ROOT / "android" / "app" / "src" / "main" / "java" / "com" / "suravidl" / "app"
MAIN_KT = (KT / "MainActivity.kt").read_text(encoding="utf-8")
BROWSER_KT = (KT / "BrowserActivity.kt").read_text(encoding="utf-8")
ENGINE_KT = (KT / "EngineService.kt").read_text(encoding="utf-8")
EXT = ROOT / "extension"


# ---------- A. UX-18 rough-edge hotfix (BrowserActivity.kt) ----------

def test_ux18_top_bar_only_close_url_go_and_nav_on_chip_row():
    build_ui = BROWSER_KT[BROWSER_KT.index("private fun buildUi()"):]
    top_seg = build_ui[:build_ui.index("root.addView(bar)")]
    assert "closeChip" in top_seg
    assert "urlField" in top_seg
    assert "goChip" in top_seg
    assert '"‹"' not in top_seg and '"›"' not in top_seg and '"⟳"' not in top_seg

    rail_seg = build_ui[build_ui.index("chipRow = row"):build_ui.index("root.addView(chipRoll")]
    for glyph in ('"‹"', '"›"', '"⟳"'):
        assert glyph in rail_seg
    assert "minWidth = dp(48)" in BROWSER_KT and "minHeight = dp(48)" in BROWSER_KT
    assert "minimumWidth = dp(48)" in BROWSER_KT and "minimumHeight = dp(48)" in BROWSER_KT


def test_ux18_apply_theme_refreshes_empty_start_page():
    apply_fn = BROWSER_KT[BROWSER_KT.index("private fun applyTheme("):]
    apply_fn = apply_fn[:apply_fn.index("\n    private fun signinHintText")]
    assert "if (currentPage.isEmpty()) loadStartPage()" in apply_fn


def test_ux18_browser_activity_uses_app_language_not_system_locale():
    assert "Locale.getDefault()" not in BROWSER_KT
    assert 'prefs().getString("language", "en")' in BROWSER_KT
    assert "fun applyLanguageChrome()" in BROWSER_KT
    assert 'json.optString("language", "en")' in BROWSER_KT


def test_ux18_browser_activity_uses_onbackpresseddispatcher():
    assert "override fun onBackPressed()" not in BROWSER_KT
    assert "androidx.activity.OnBackPressedCallback" in BROWSER_KT
    assert "onBackPressedDispatcher.addCallback" in BROWSER_KT


# ---------- B. UX-19 Android cold boot, notification permission, idle Quit ----------

def test_ux19_main_activity_post_house_tokens_and_splash():
    assert "const val BG_DARK = 0xFF0F1216.toInt()" in MAIN_KT
    assert "const val BG_LIGHT = 0xFFE7E4DE.toInt()" in MAIN_KT
    assert "const val BG_AMOLED = 0xFF000000.toInt()" in MAIN_KT
    assert "0xFF06080F" not in MAIN_KT
    assert "0xFFEEF1F7" not in MAIN_KT

    assert "private fun splashHtml(" in MAIN_KT
    assert "Starting suravidl…" in MAIN_KT
    assert "Menyiapkan suravidl…" in MAIN_KT
    assert "First start sets up the engine — takes a few seconds" in MAIN_KT
    assert "4000" in MAIN_KT
    assert "M 62 8 H 194" in MAIN_KT and "M 90 48 H 166" in MAIN_KT


def test_ux19_post_notifications_deferred_past_oncreate():
    on_create = MAIN_KT[MAIN_KT.index("override fun onCreate("):]
    on_create = on_create[:on_create.index("private fun maybeRequestNotificationPermission()")]
    assert "ActivityCompat.requestPermissions" not in on_create
    assert "maybeRequestNotificationPermission()" in on_create
    assert "engineUiRequested" in on_create
    assert "shouldShowRequestPermissionRationale" in MAIN_KT
    assert "Download notifications" in MAIN_KT


def test_ux19_engine_service_idle_notification_has_quit_action():
    start_cmd = ENGINE_KT[ENGINE_KT.index("override fun onStartCommand("):]
    before_guard = start_cmd[:start_cmd.index("if (engineStarted)")]
    assert "ACTION_QUIT" in before_guard
    assert "quitService()" in before_guard
    assert "START_NOT_STICKY" in before_guard

    update_fn = ENGINE_KT[ENGINE_KT.index("private fun updateCount(jobs:"):]
    update_fn = update_fn[:update_fn.index("private fun buildNotification(")]
    assert "allowQuit = true" in update_fn
    assert 'if (isId) "Keluar" else "Quit"' in ENGINE_KT


# ---------- C. UX2-09 (Android half) Pause action in notification shade ----------

def test_ux2_09_engine_service_notification_pause_action():
    start_cmd = ENGINE_KT[ENGINE_KT.index("override fun onStartCommand("):]
    before_guard = start_cmd[:start_cmd.index("if (engineStarted)")]
    assert "ACTION_PAUSE" in before_guard
    assert "pauseJob(" in before_guard
    assert "/jobs/$id/pause" in ENGINE_KT

    build_prog = ENGINE_KT[ENGINE_KT.index("private fun buildProgress("):]
    build_prog = build_prog[:build_prog.index("private fun updateCount()")]
    assert "pauseIntent(j.id)" in build_prog
    assert "ic_media_pause" in build_prog
    assert 'if (isId) "Jeda" else "Pause"' in build_prog
    assert "cancelIntent(j.id)" in build_prog


# ---------- D. UX2-01 Extension failed status, ID strings, header door ----------

def test_ux2_01_extension_error_status_i18n_and_header_door():
    popup_js = (EXT / "popup.js").read_text(encoding="utf-8")
    popup_css = (EXT / "popup.css").read_text(encoding="utf-8")
    popup_html = (EXT / "popup.html").read_text(encoding="utf-8")
    i18n_js = (EXT / "i18n.js").read_text(encoding="utf-8")

    assert 'error: "Failed"' in popup_js
    assert 'failed: "Failed"' in popup_js
    assert ".recent-row.st-error .rdot" in popup_css
    assert '<button type="button" class="engine" id="engine"' in popup_html
    assert 'openSuravidl()' in popup_js
    for key, val in [
        ("{n} audio", "{n} audio"),
        ("Hide the separate streams", "Sembunyikan stream terpisah"),
        ("Show the {n} separate streams", "Tampilkan {n} stream terpisah"),
        ("Open suravidl", "Buka suravidl"),
    ]:
        assert f'"{key}": "{val}"' in i18n_js


# ---------- E. UX-20 Desktop shell splash, quit guard, unified tray labels ----------

def test_ux20_splash_html_branded_svg_and_subtitle():
    from suravidl_engine import desktop_shell as ds

    dark = ds._splash_html("dark")
    light = ds._splash_html("light")
    amoled = ds._splash_html("amoled")
    for html in (dark, light, amoled):
        assert "<svg" in html
        assert "M 62 8 H 194" in html
        assert "M 90 48 H 166" in html
        assert "suravidl" in html
        assert "Starting engine…" in html
    assert "#F2E9D8" in dark and "#14493C" in dark
    assert "#14493C" in light and "#F2E9D8" in light
    assert "#000000" in amoled
    assert "#e7e4de" in light
    assert "#0f1216" in dark


class _FakeEvents:
    def __init__(self):
        self.closing_handlers = []

        class _Hook:
            def __init__(self, target):
                self._target = target

            def __iadd__(self, fn):
                self._target.append(fn)
                return self

        self.closing = _Hook(self.closing_handlers)


class _GuardWindow:
    def __init__(self, js_result="clicked", dialog_result=False):
        self.restored = 0
        self.shown = 0
        self.destroyed = 0
        self.js_calls = []
        self.dialog_calls = []
        self.js_result = js_result
        self.dialog_result = dialog_result
        self.events = _FakeEvents()

    def restore(self):
        self.restored += 1

    def show(self):
        self.shown += 1

    def destroy(self):
        self.destroyed += 1

    def evaluate_js(self, code):
        self.js_calls.append(code)
        if isinstance(self.js_result, Exception):
            raise self.js_result
        return self.js_result

    def create_confirmation_dialog(self, title, message):
        self.dialog_calls.append((title, message))
        return self.dialog_result


def test_ux20_request_quit_guards_active_downloads(monkeypatch):
    from suravidl_engine import desktop_shell as ds

    monkeypatch.setattr(ds, "_TRAY", {})
    monkeypatch.setattr(ds, "_QUIT_CONFIRMED", False)

    # 1) Active downloads + in-page #quitBtn present -> restores window, clicks #quitBtn, does NOT destroy
    monkeypatch.setattr(ds, "read_active", lambda *_a, **_kw: 2)
    win = _GuardWindow(js_result="clicked")
    proceeded = ds._request_quit(win, "http://127.0.0.1:8787/", "tok")
    assert proceeded is False
    assert win.destroyed == 0
    assert win.restored == 1 and win.shown == 1
    assert any("quitBtn" in c for c in win.js_calls)

    # 2) Active downloads + page missing -> native fallback dialog declined -> does NOT destroy
    win2 = _GuardWindow(js_result="missing", dialog_result=False)
    proceeded2 = ds._request_quit(win2, "http://127.0.0.1:8787/", "tok")
    assert proceeded2 is False
    assert win2.destroyed == 0
    assert win2.dialog_calls == [("Quit suravidl", ds._QUIT_PROMPT_TEXT)]

    # 3) Active downloads + native fallback dialog confirmed -> destroys
    win3 = _GuardWindow(js_result="missing", dialog_result=True)
    proceeded3 = ds._request_quit(win3, "http://127.0.0.1:8787/", "tok")
    assert proceeded3 is True
    assert win3.destroyed == 1

    # 4) No active downloads -> destroys immediately without dialog
    monkeypatch.setattr(ds, "_QUIT_CONFIRMED", False)
    monkeypatch.setattr(ds, "read_active", lambda *_a, **_kw: 0)
    win4 = _GuardWindow()
    proceeded4 = ds._request_quit(win4, "http://127.0.0.1:8787/", "tok")
    assert proceeded4 is True
    assert win4.destroyed == 1
    assert not win4.js_calls and not win4.dialog_calls


def test_ux20_close_guard_blocks_closing_when_active(monkeypatch):
    from suravidl_engine import desktop_shell as ds

    monkeypatch.setattr(ds, "_TRAY", {})
    monkeypatch.setattr(ds, "_QUIT_CONFIRMED", False)
    monkeypatch.setattr(ds, "read_active", lambda *_a, **_kw: 1)

    win = _GuardWindow(js_result="clicked")
    ds._attach_close_guard(win, "http://127.0.0.1:8787/", "tok")
    assert len(win.events.closing_handlers) == 1
    assert win.events.closing_handlers[0]() is False
    assert win.restored == 1 and win.shown == 1
    assert any("quitBtn" in c for c in win.js_calls)

    # Once user confirms via in-page #quitBtn -> _confirmed_destroy lets closing pass
    ds._confirmed_destroy(win)
    assert win.destroyed == 1
    assert win.events.closing_handlers[0]() is True


def test_ux20_tray_menus_unified_across_all_modes(monkeypatch, tmp_path):
    from suravidl_engine import desktop_shell as ds

    class _Item:
        def __init__(self, text, action, default=False):
            self.text = text
            self.action = action
            self.default = default

    class _Menu:
        def __init__(self, *items):
            self.items = items

    class _Icon:
        def __init__(self, name, image, title, menu):
            self.menu = menu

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
    monkeypatch.setattr(ds, "_TRAY", {})

    expected = ["Show suravidl", "Open downloads folder", "Quit suravidl"]

    win_icon = ds._make_window_tray(_GuardWindow(), download_dir=tmp_path)
    assert [i.text for i in win_icon.menu.items] == expected

    browser_icon = ds._try_tray("http://127.0.0.1:8787/", tmp_path)
    assert [i.text for i in browser_icon.menu.items] == expected

    # macOS menu-bar source check
    src = (ROOT / "src" / "suravidl_engine" / "desktop_shell.py").read_text(encoding="utf-8")
    mac_seg = src[src.index("def _install_tray_item("):src.index("def _darwin_minimize_action(")]
    for label in expected:
        assert f'"{label}"' in mac_seg
    assert '"openDownloads:"' in mac_seg
