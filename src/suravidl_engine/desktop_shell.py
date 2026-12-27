"""Desktop shell: serve the engine, open it in a standalone window.

Falls back to the browser when no webview runtime is available (e.g. a
headless server, or a Linux frozen build without GTK bindings).
Runnable as `python -m suravidl_engine` or as a PyInstaller-frozen binary.
"""
import argparse
import base64
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

from .boot_trace import mark as _boot_mark
from .server import (
    _CREATE_NO_WINDOW,
    _ensure_log_targets,
    _hide_child_consoles,
    find_free_port,
    load_or_create_page_key,
    load_or_create_token,
    self_test,
    start_server,
)


def _open_folder(path) -> None:
    """Reveal a downloaded file in the OS file manager."""
    import subprocess
    from pathlib import Path as _Path

    target = _Path(path)
    if sys.platform == "win32":
        import os

        os.startfile(str(target.parent if target.is_file() else target))  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.run(["open", "-R", str(target)], check=False)
    else:
        subprocess.run(["xdg-open", str(target.parent if target.is_file() else target)],
                       check=False)


def _load_webview():
    try:
        import webview  # pywebview

        return webview
    except Exception:  # noqa: BLE001 - optional dependency
        return None


_THEME_BG = {
    "dark": ("#0f1216", "#e8eaed"),
    "light": ("#e7e4de", "#201d18"),
    "amoled": ("#000000", "#eef0f3"),
}
_BOOT_THEME: str | None = None


def _read_boot_theme(db_path) -> str:
    """Fast-read saved UI theme from settings.json without importing Settings."""
    import json

    try:
        sp = Path(db_path).parent / "settings.json" if db_path else None
        if sp and sp.is_file():
            data = json.loads(sp.read_text(encoding="utf-8"))
            theme = str(data.get("theme") or "dark")
            if theme in _THEME_BG:
                return theme
    except (OSError, ValueError, TypeError):
        pass
    return "dark"


def _splash_html(theme: str, note: str | None = None) -> str:
    """Minimal themed shell shown immediately while the local server boots."""
    bg, fg = _THEME_BG.get(theme, _THEME_BG["dark"])
    if theme == "light":
        tile, arrow, muted = "#14493C", "#F2E9D8", "#575248"
    else:
        tile, arrow, muted = "#F2E9D8", "#14493C", "#a8b1bd"
    mark = (
        "<svg viewBox='0 0 256 256' width='48' height='48' aria-hidden='true' "
        "style='display:block;margin:0 auto 14px;animation:breathe 1.6s ease-in-out infinite'>"
        f"<path d='M 62 8 H 194 A 54 54 0 0 1 248 62 V 194 A 54 54 0 0 1 194 248 H 62 A 54 54 0 0 1 8 194 V 62 A 54 54 0 0 1 62 8 Z' fill='{tile}'/>"
        f"<path d='M 90 48 H 166 A 12 12 0 0 1 178 60 V 160 H 216 L 128 224 L 40 160 H 78 V 60 A 12 12 0 0 1 90 48 Z M 104 71 L 104 137 Q 104 148 113 141.6 L 157 110.4 Q 166 104 157 97.6 L 113 66.4 Q 104 60 104 71 Z' fill='{arrow}' fill-rule='evenodd'/>"
        "</svg>"
    )
    if note:
        import html as _html

        sub = (f"<div style='margin-top:8px;opacity:.78;font-size:12px;"
               f"line-height:1.5;max-width:560px'>{_html.escape(note)}</div>")
    else:
        sub = (f"<div style='margin-top:6px;color:{muted};opacity:.65;"
               "font-size:12.5px'>Starting engine…</div>")
    body = (
        "<div style='text-align:center;padding:24px'>"
        f"{mark}"
        "<div style='font-size:18px;font-weight:700;letter-spacing:.2px'>suravidl</div>"
        f"{sub}</div>"
    )
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<style>html,body{{margin:0;height:100%;background:{bg};color:{fg};"
        "font:500 13px -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;"
        "display:flex;align-items:center;justify-content:center;}}"
        "@keyframes breathe{50%{opacity:.72;}}"
        "@media(prefers-reduced-motion:reduce){svg{animation:none!important;}}</style>"
        f"</head><body>{body}</body></html>"
    )


def _try_window(webview, url: str | None = None, html: str | None = None):
    """Create (but don't start) the standalone window; None if impossible."""
    kwargs = {"width": 1100, "height": 780, "min_size": (760, 480)}
    if html is not None:
        kwargs["html"] = html
    # macOS goes transparent so the native glass material can sit behind
    # the page (v0.38.4); other platforms stay opaque.
    try:
        return webview.create_window(
            "suravidl", url, transparent=sys.platform == "darwin", **kwargs,
        )
    except TypeError:  # an older pywebview without the transparent kwarg
        try:
            return webview.create_window("suravidl", url, **kwargs)
        except Exception:  # noqa: BLE001
            return None
    except Exception:  # noqa: BLE001 - e.g. GTK bindings missing
        return None


def _import_appkit():
    """pyobjc is optional even on darwin; (None, None) means no material."""
    try:
        import AppKit
        import Foundation

        return AppKit, Foundation
    except Exception:  # noqa: BLE001 - not macOS, or pyobjc missing
        return None, None


def _find_webview_view(root):
    """Depth-first: the WKWebView pywebview wrapped (its own container first).

    pywebview wraps WKWebView in a `WebKitHost` subclass (v6.2.1), so the
    name check alone never matched and the native material silently never
    inserted (caught by the mac motion probe, v0.39.9). Match the class
    itself — isKindOfClass covers every wrapper — and keep the name check
    as the fallback for the odd shell where the bridge can't look it up."""
    wk = None
    try:
        import objc

        wk = objc.lookUpClass("WKWebView")
    except Exception:  # noqa: BLE001 - no bridge: the name check decides
        pass

    def _match(view):
        return (wk is not None and view.isKindOfClass_(wk)) or (
            type(view).__name__ == "WKWebView")

    def _bfs(node):
        stack = [node]
        while stack:
            view = stack.pop(0)
            if view is not None and _match(view):
                return view
            try:
                stack.extend(view.subviews())
            except Exception:  # noqa: BLE001 - dead view: keep walking
                pass
        return None

    view = _bfs(root)
    if view is not None:
        return view
    # climb (v0.39.10): some shells keep the webview above the contentView
    node, hops = root, 0
    while hops < 3:
        try:
            node = node.superview()
        except Exception:  # noqa: BLE001 - no parent: the walk is done
            return None
        if node is None:
            return None
        hops += 1
        view = _bfs(node)
        if view is not None:
            return view
    return None


MATERIAL_ID = "suravidl.material"   # how a dressed window is recognized
_MATERIAL_LOCK = threading.Lock()   # at most one insert in flight, ever


def _find_material(root):
    """A material view this window already carries, if any — idempotency by
    observation (v0.39.11). An `id()`-keyed set was the first shape, and
    CPython reuses the ids of freed objects, so a brand-new window could be
    mistaken for a dressed one. The hierarchy does not lie.

    v0.39.12: the match is OUR identifier, not a class name — every titled
    NSWindow carries an NSVisualEffectView for its titlebar, and the first
    class-name scan mistook that vibrancy for a dressed window and skipped
    the insert (page transparent, nothing behind it)."""
    stack = [root]
    while stack:
        view = stack.pop(0)
        try:
            if view.identifier() == MATERIAL_ID:
                return view
        except Exception:  # noqa: BLE001 - cannot answer: walk on
            pass
        try:
            stack.extend(view.subviews())
        except Exception:  # noqa: BLE001 - dead view: keep walking
            pass
    return None


def _install_material(window, AppKit, Foundation, theme: str | None = None) -> bool:
    """Insert a real native material behind the page content.

    NSGlassEffectView is Apple's Liquid Glass material (macOS 26+). Older
    systems get the long-established NSVisualEffectView vibrancy in
    behind-window mode — the material the UI's 'frosted' theme imitates.
    Returns True when a layer was actually inserted (or already sits
    there). Idempotent (v0.39.10): the dressing runs on every `loaded`,
    and a second layer behind the page would just stack glass.

    v0.39.12, the audit: the AppKit mutations ride the main thread (view
    allocation and addSubview off-main is how intermittent crashes and
    silent drawing failures start); the JS reads stay on this worker
    thread (evaluate_js marshals to the main loop and waits, so calling it
    on that loop would deadlock); the material tracks resizes; and it
    carries an identifier of our own — a class-name scan had mistaken the
    titlebar's vibrancy view for a dressed window and skipped every insert.
    """
    if AppKit is None:
        return False
    native = getattr(window, "native", None)
    if native is None:
        return False
    try:
        content = native.contentView()
        webview_view = _find_webview_view(content)
        if webview_view is None:
            return False
        glass_cls = getattr(AppKit, "NSGlassEffectView", None)
        if glass_cls is None:
            glass_cls = AppKit.NSVisualEffectView
        # The material must be a SIBLING of the webview, never a child:
        # pywebview makes the WKWebView the contentView, so `content` can BE
        # the webview — addSubview(below: self) degenerates and the glass
        # covers the page (the "I can't see anything" report, v0.39.10's
        # first-ever real insert). Host it in the webview's own superview.
        host = None
        try:
            host = webview_view.superview()
        except Exception:  # noqa: BLE001 - no parent: nothing to host in
            host = None
        if host is None:
            return False
        if _find_material(host) is not None:
            return True   # dressed already — never stack a second layer
        frame = webview_view.frame()
        if theme is None:
            theme = "dark"
            try:
                # follow the page's theme at launch (a mid-session theme switch
                # keeps the material it was born with — restart to re-sync)
                theme = window.evaluate_js(
                    'document.documentElement.dataset.theme') or "dark"
            except Exception:  # noqa: BLE001 - the default stands
                pass
        named = ("NSAppearanceNameDarkAqua"
                 if theme in ("dark", "amoled") else "NSAppearanceNameAqua")
        if not _MATERIAL_LOCK.acquire(blocking=False):
            return True   # an insert is already in flight for this window

        def perform():
            """The AppKit half, on the main thread. No JS from in here: it
            would wait on a main loop that is running this very call."""
            try:
                material = glass_cls.alloc().init()
                if glass_cls is AppKit.NSVisualEffectView:
                    material.setMaterial_(
                        AppKit.NSVisualEffectMaterialUnderWindowBackground)
                    material.setBlendingMode_(
                        AppKit.NSVisualEffectBlendingModeBehindWindow)
                    material.setState_(AppKit.NSVisualEffectStateActive)
                try:
                    material.setIdentifier_(MATERIAL_ID)
                except Exception:  # noqa: BLE001 - the lock still guards us
                    pass
                try:
                    # track the webview on resize: a bare NSView is not
                    # sizable by default, and the glass used to freeze at
                    # boot geometry while the page resized past it
                    material.setAutoresizingMask_(
                        getattr(AppKit, "NSViewWidthSizable", 2)
                        | getattr(AppKit, "NSViewHeightSizable", 16))
                except Exception:  # noqa: BLE001 - decoration
                    pass
                material.setFrame_(frame)
                host.addSubview_positioned_relativeTo_(
                    material, AppKit.NSWindowBelow, webview_view)
                try:
                    # the page composites over the material instead of a
                    # white box
                    webview_view.setValue_forKey_(False, "drawsBackground")
                except Exception:  # noqa: BLE001 - private-ish KVC key
                    pass
                try:
                    material.setAppearance_(
                        AppKit.NSAppearance.appearanceNamed_(named))
                except Exception:  # noqa: BLE001 - decoration, never fatal
                    pass
            except Exception:  # noqa: BLE001 - unknown shells: stay plain
                pass
            finally:
                try:
                    _MATERIAL_LOCK.release()
                except Exception:  # noqa: BLE001
                    pass

        try:
            _on_main(perform)
        except Exception:  # noqa: BLE001 - never leave the lock held
            try:
                _MATERIAL_LOCK.release()
            except Exception:  # noqa: BLE001
                pass
            return False
        return True
    except Exception:  # noqa: BLE001 - unknown shells: stay plain
        return False


def _apply_native_material(window, theme: str | None = None) -> bool:
    """macOS only: the real glass. Windows and Linux keep their own look."""
    if sys.platform != "darwin":
        return False
    AppKit, Foundation = _import_appkit()
    return _install_material(window, AppKit, Foundation, theme=theme)


_CALM_DONE = False   # the flip is a once-per-process affair (v0.39.12)


def _calm_page_visibility(window) -> bool:
    """macOS only, v0.39.9 "the calm": tell WKWebView to stop deciding the
    view is hidden.

    The mac motion probe caught it: the app's page reports
    `document.visibilityState === 'hidden'` while the OS says the window is
    VISIBLE and rAF still ticks — and WebKit skips CSS transitions in
    hidden documents, so every animation jumps to its end state (the v0.38.7
    "no animation" report). The field-proven cure (the Sonoma screensaver
    fix, liquidx/webviewscreensaver) is the WKWebView SPI
    `_setWindowOcclusionDetectionEnabled: NO`. PyObjC hides underscore
    selectors, so the call goes through ctypes objc_msgSend — gated by
    respondsToSelector, darwin-only, and a throw may never take the
    window down (the v0.39.7 law).

    v0.39.12, the audit: the flip stops FUTURE occlusion tracking, but a
    page WebKit already marked hidden stays hidden until the window is
    ordered in again — so the flip is followed by a nudge (orderFront_), it
    all rides the main thread (AppKit belongs there), the objc library
    lookup walks a ladder (find_library can answer None in frozen bundles),
    and it happens exactly once per process."""
    global _CALM_DONE
    if sys.platform != "darwin" or _CALM_DONE:
        return False
    try:
        native = getattr(window, "native", None)
        if native is None:
            return False
        content = native.contentView()
        wk = _find_webview_view(content)
        if wk is None:
            return False
        selector = "_setWindowOcclusionDetectionEnabled:"
        if not wk.respondsToSelector_(selector):
            return False
        import ctypes
        import ctypes.util
        import objc

        lib = None
        for attempt in (lambda: ctypes.CDLL(None),
                        lambda: ctypes.cdll.LoadLibrary(
                            ctypes.util.find_library("objc") or ""),
                        lambda: ctypes.cdll.LoadLibrary(
                            "/usr/lib/libobjc.A.dylib")):
            try:
                lib = attempt()
                break
            except Exception:  # noqa: BLE001 - try the next address
                lib = None
        if lib is None:
            return False
        send = ctypes.CFUNCTYPE(
            None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool,
        )(("objc_msgSend", lib))
        reg = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_char_p)(
            ("sel_registerName", lib))

        def _flip():
            global _CALM_DONE
            try:
                send(objc.pyobjc_id(wk), reg(selector.encode()), False)
            except Exception:  # noqa: BLE001
                pass
            finally:
                _CALM_DONE = True
            # detection off is not retroactive: make the window re-enter
            # its own visibility evaluation
            nudge = getattr(native, "orderFront_", None)
            if nudge is not None:
                try:
                    nudge(None)
                except Exception:  # noqa: BLE001
                    pass

        _on_main(_flip)
        return True
    except Exception:  # noqa: BLE001 - a calm attempt never kills the shell
        return False


def _dress(window, theme: str | None = None) -> None:
    """Calm + material, (re)applied whenever the page lands (v0.39.10).

    pywebview parents the WKWebView into the window only when the FIRST
    navigation finishes (`webView_didFinishNavigation_` ->
    `setContentView_`), so dressing at GUI-start walked an empty hierarchy
    and both the calm and the glass silently no-op'd — the walkabout the
    mac probe caught. The `loaded` event is the moment the view exists;
    it can fire again (reload), so every step is idempotent."""
    try:
        # Ignore the inline splash shell load so glass runs once on the real page.
        get_url = getattr(window, "get_current_url", None)
        if callable(get_url):
            cur = get_url()
            if isinstance(cur, str) and cur and not cur.startswith("http://127.0.0.1:"):
                return
        _boot_mark("page_loaded")
        _ensure_activated(window)   # v0.46.19 "the knock" — belt: the
        # window is definitely real by the time the page has landed
        _calm_page_visibility(window)
        chosen = theme if theme is not None else _BOOT_THEME
        if chosen is not None:
            try:
                ok = _apply_native_material(window, theme=chosen)
            except TypeError:
                ok = _apply_native_material(window)
        else:
            ok = _apply_native_material(window)
        if ok:
            # the body steps aside so the native material shows through
            window.evaluate_js(
                'document.documentElement.dataset.host = "darwin-glass"; true')
        _boot_mark("glass_done")
    except Exception:  # noqa: BLE001 - the plain window still works
        pass


_KNOCKED: dict = {}       # the startup activation ran (v0.46.19, one-shot)


def _ensure_activated(window) -> None:
    """macOS: come to the front and hand the page its clicks (v0.46.19).

    A window used to open dead whenever something else launched the app:
    an update relaunch is spawned by the swap script — no LaunchServices
    activation — and since macOS 14 an app cannot always activate itself,
    so the window sat behind everything and clicks landed nowhere until
    the user switched away and back (field reports 2026-10-14: "I have
    to click the app again", "can't click anything until I alt-tab").
    The sanctioned NSRunningApplication activation goes first (the
    deprecated NSApplication call stays for older systems),
    `orderFrontRegardless` shows the window even if macOS denies the
    activation, and the web view takes first responder — the classic
    cure for a WKWebView that ignores input until it owns the keyboard.
    One-shot (a later reload must not steal focus); every step guarded.
    """
    if sys.platform != "darwin" or _KNOCKED.get("done"):
        return
    AppKit, _Foundation = _import_appkit()
    if AppKit is None:
        return
    native = getattr(window, "native", None)
    if native is None:
        return
    _KNOCKED["done"] = True

    def _act():
        try:
            opts = getattr(AppKit, "NSApplicationActivateAllWindows", 1) | \
                getattr(AppKit, "NSApplicationActivateIgnoringOtherApps", 2)
            AppKit.NSRunningApplication.currentApplication() \
                .activateWithOptions_(opts)
        except Exception:  # noqa: BLE001 - fall through to the classic call
            pass
        try:
            AppKit.NSApplication.sharedApplication() \
                .activateIgnoringOtherApps_(True)
        except Exception:  # noqa: BLE001
            pass
        try:
            native.makeKeyAndOrderFront_(None)
            native.orderFrontRegardless()
        except Exception:  # noqa: BLE001
            pass
        try:
            view = _find_webview_view(native.contentView())
            if view is not None:
                view.window().makeFirstResponder_(view)
        except Exception:  # noqa: BLE001
            pass

    _on_main(_act)


def _native_glass_ready(window, theme: str | None = None,
                        attach_only: bool = False) -> None:
    """webview.start callback: window.native exists only after the GUI is up."""
    try:
        _ensure_activated(window)   # v0.46.19 "the knock"
    except Exception:  # noqa: BLE001 - a dead window beats a dead shell
        pass
    try:
        # the webview is parented at first-load, not at GUI-start (v0.39.10);
        # some shells (and the test fixtures) carry no events object at all
        events = getattr(window, "events", None)
        if events is not None:
            events.loaded += lambda *_: _dress(window, theme=theme)
        elif not attach_only:
            _dress(window, theme=theme)   # test fixtures without events
    except Exception:  # noqa: BLE001 - the plain window still works
        pass


# ---------- the tray (v0.38.7) ----------
# The window's own "−" button is a tray habit, not a Dock habit: on macOS
# the whole app tucks away behind a menu-bar item ("Show suravidl" a click
# away — the Dock icon brings it back too). Windows and Linux hide the
# window behind a real tray icon. Every missing piece — no pyobjc, no
# pystray, no icon file — degrades to the previous plain minimize.

_TRAY: dict = {}          # the live status item / tray icon + its window
_QUIT_CONFIRMED = False    # set once the user confirmed quitting (bypasses close guard)
_QUIT_PROMPT_TEXT = "Quit suravidl? Active downloads will be interrupted."


def _restore_window(window) -> None:
    """Bring the window back to the front (macOS app-hide or pystray hide)."""
    item = _TRAY.get("item")
    if item is not None:
        try:
            item.setVisible_(False)
        except Exception:  # noqa: BLE001
            pass
    appkit = _TRAY.get("AppKit")
    if appkit is not None:
        try:
            app = appkit.NSApplication.sharedApplication()
            app.unhide_(None)
            app.activateIgnoringOtherApps_(True)
        except Exception:  # noqa: BLE001
            pass
    if window is None:
        return
    try:
        window.restore()
    except Exception:  # noqa: BLE001 - window may not be minimized
        pass
    try:
        window.show()
    except Exception:  # noqa: BLE001 - window may be gone
        pass


def _trigger_quit_confirm(window) -> str:
    """Ask the user before destroying while downloads are active.

    Returns:
      - 'page' if the in-window #quitBtn confirmation dialog was triggered
      - 'confirmed' if the native fallback dialog confirmed quitting
      - 'cancelled' if the native fallback dialog was declined or unavailable
    """
    try:
        ev = getattr(window, "evaluate_js", None)
        if callable(ev):
            res = ev(
                "(function(){var b=document.getElementById('quitBtn');"
                "if(b){b.click();return 'clicked';}return 'missing';})()")
            if res == "clicked":
                return "page"
    except Exception:  # noqa: BLE001 - fall back to native confirmation
        pass
    try:
        confirm = getattr(window, "create_confirmation_dialog", None)
        if callable(confirm):
            return "confirmed" if confirm("Quit suravidl", _QUIT_PROMPT_TEXT) else "cancelled"
    except Exception:  # noqa: BLE001
        pass
    return "cancelled"


def _request_quit(window, base_url: str | None = None, token: str | None = None,
                  on_destroy=None) -> bool:
    """Guard tray Quit against silently killing active downloads.

    Returns True if destruction proceeded, False if deferred to confirmation.
    """
    global _QUIT_CONFIRMED
    url = base_url if base_url is not None else _TRAY.get("base_url")
    tok = token if token is not None else _TRAY.get("token")
    active = read_active(url, tok) if (url and tok) else None
    if active is not None and active > 0:
        _restore_window(window)
        outcome = _trigger_quit_confirm(window)
        if outcome != "confirmed":
            return False
    _QUIT_CONFIRMED = True
    if on_destroy is not None:
        on_destroy()
    elif window is not None:
        window.destroy()
    return True


def _confirmed_destroy(window) -> None:
    """Destroy the window after an explicit confirmation (or update apply)."""
    global _QUIT_CONFIRMED
    _QUIT_CONFIRMED = True
    window.destroy()


def _attach_close_guard(window, base_url: str, token: str) -> None:
    """Guard OS window close (titlebar ×) when downloads are active."""
    events = getattr(window, "events", None)
    if events is None or getattr(events, "closing", None) is None:
        return

    def _on_closing(*_args):
        global _QUIT_CONFIRMED
        if _QUIT_CONFIRMED:
            return True
        active = read_active(base_url, token)
        if active is not None and active > 0:
            _restore_window(window)
            outcome = _trigger_quit_confirm(window)
            if outcome == "confirmed":
                _QUIT_CONFIRMED = True
                return True
            return False
        return True

    events.closing += _on_closing


def _downloads_dir_for_tray(download_dir=None) -> Path:
    return Path(download_dir or _TRAY.get("download_dir") or (Path.home() / "Downloads"))


def _on_main(fn) -> None:
    """Run `fn` on the AppKit main thread when we can; inline otherwise."""
    try:
        from PyObjCTools import AppHelper

        AppHelper.callAfter(fn)
    except Exception:  # noqa: BLE001 - tests / non-mac: call it right here
        fn()


def _tray_target(Foundation):
    """The menu's action target: plain methods, worn as objc selectors."""

    class _TrayTarget(Foundation.NSObject):
        def showWindow_(self, _sender):  # noqa: N802 - the objc spelling
            _restore_window(_TRAY.get("window"))

        def openDownloads_(self, _sender):  # noqa: N802
            try:
                _open_folder(_downloads_dir_for_tray())
            except Exception:  # noqa: BLE001
                pass

        def quitApp_(self, _sender):  # noqa: N802
            win = _TRAY.get("window")
            if win is not None:
                _request_quit(win)

    return _TrayTarget


def _install_tray_item(window, AppKit, Foundation, download_dir=None):
    """Create the macOS menu-bar item (hidden until the app tucks away)."""
    if download_dir is not None:
        _TRAY["download_dir"] = download_dir
    if "item" in _TRAY:
        return _TRAY["item"]
    try:
        item = (AppKit.NSStatusBar.systemStatusBar()
                .statusItemWithLength_(AppKit.NSVariableStatusItemLength))
        try:
            img = AppKit.NSImage \
                .imageWithSystemSymbolName_accessibilityDescription_(
                    "arrow.down.circle.fill", "suravidl")
        except Exception:  # noqa: BLE001 - AppKit without SF Symbols
            img = None
        if img is not None:
            img.setTemplate_(True)   # follows the menu bar's own light/dark
            item.button().setImage_(img)
        else:
            item.button().setTitle_("suravidl")
        target = _tray_target(Foundation).alloc().init()
        menu = AppKit.NSMenu.alloc().init()
        show_item = AppKit.NSMenuItem.alloc() \
            .initWithTitle_action_keyEquivalent_(
                "Show suravidl", "showWindow:", "")
        show_item.setTarget_(target)
        folder_item = AppKit.NSMenuItem.alloc() \
            .initWithTitle_action_keyEquivalent_(
                "Open downloads folder", "openDownloads:", "")
        folder_item.setTarget_(target)
        quit_item = AppKit.NSMenuItem.alloc() \
            .initWithTitle_action_keyEquivalent_(
                "Quit suravidl", "quitApp:", "")
        quit_item.setTarget_(target)
        menu.addItem_(show_item)
        menu.addItem_(folder_item)
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        menu.addItem_(quit_item)
        item.setMenu_(menu)
        item.setVisible_(False)
        _TRAY.update(item=item, target=target, window=window, AppKit=AppKit)
        # the item lives exactly as long as the app is tucked away
        try:
            center = Foundation.NSNotificationCenter.defaultCenter()
            center.addObserverForName_object_queue_usingBlock_(
                AppKit.NSApplicationDidHideNotification, None, None,
                lambda _n: item.setVisible_(True))
            center.addObserverForName_object_queue_usingBlock_(
                AppKit.NSApplicationDidUnhideNotification, None, None,
                lambda _n: item.setVisible_(False))
        except Exception:  # noqa: BLE001 - the item still works without
            pass
        return item
    except Exception:  # noqa: BLE001 - no item is not fatal
        return None


def _darwin_minimize_action(window, download_dir=None):
    """macOS "−": tuck the whole app away; the menu-bar item brings it back."""

    def tuck():
        AppKit, Foundation = _import_appkit()
        if AppKit is None:
            window.minimize()   # no pyobjc: exactly the old behaviour
            return

        def worker():
            item = (_TRAY.get("item")
                    or _install_tray_item(window, AppKit, Foundation,
                                          download_dir=download_dir))
            if item is not None:
                item.setVisible_(True)
            # NSApp-level hide, not window.hide(): the Dock icon then
            # restores everything the way every Mac user expects
            AppKit.NSApplication.sharedApplication().hide_(None)

        try:
            _on_main(worker)
        except Exception:  # noqa: BLE001 - last resort, stay useful
            window.minimize()

    return tuck


def _make_window_tray(window, download_dir=None):
    """Windows/Linux: a pystray icon whose menu restores the window."""
    try:
        from PIL import Image
        import pystray
    except Exception:  # noqa: BLE001 - tray is optional
        return None
    icon_file = Path(__file__).parent / "web" / "icon.png"
    if not icon_file.exists():
        return None
    if download_dir is not None:
        _TRAY["download_dir"] = download_dir

    def on_show(_icon, _item):
        _restore_window(window)

    def on_folder(_icon, _item):
        try:
            _open_folder(_downloads_dir_for_tray())
        except Exception:  # noqa: BLE001
            pass

    def on_quit(icon, _item):
        def _finish():
            try:
                icon.stop()
            except Exception:  # noqa: BLE001
                pass
            window.destroy()

        _request_quit(window, on_destroy=_finish)

    menu = pystray.Menu(
        pystray.MenuItem("Show suravidl", on_show, default=True),
        pystray.MenuItem("Open downloads folder", on_folder),
        pystray.MenuItem("Quit suravidl", on_quit),
    )
    return pystray.Icon("suravidl", Image.open(icon_file), "suravidl", menu)


def _tray_minimize_action(window, download_dir=None):
    """Windows/Linux "−": hide the window; the tray icon puts it back."""

    def tuck():
        icon = _TRAY.get("icon")
        if icon is None:
            icon = _make_window_tray(window, download_dir=download_dir)
            if icon is not None:
                try:
                    icon.run_detached()
                except Exception:  # noqa: BLE001 - no tray after all
                    icon = None
                else:
                    _TRAY.update(icon=icon, window=window)
        if icon is None:
            window.minimize()   # no tray: exactly the old behaviour
            return
        try:
            window.hide()
        except Exception:  # noqa: BLE001
            window.minimize()

    return tuck


def _minimize_action(window, tray_ok=True, download_dir=None):
    """The action behind the window's "−" button (v0.38.7)."""
    if not tray_ok:
        return window.minimize
    if sys.platform == "darwin":
        return _darwin_minimize_action(window, download_dir=download_dir)
    return _tray_minimize_action(window, download_dir=download_dir)


# ---------- the tally (v0.40.6) ----------
# The queue should be readable from outside the window: macOS paints the
# Dock tile's badge label, Linux docks that speak Unity's LauncherEntry
# protocol get a count, and everything else wears it in the window title.
# A failed read is silence — never a crash, and never a zero: "unknown"
# must not clear a truthful badge.

_BADGE_EVERY = 2.5       # seconds between queue reads
_BADGE = {"last": None}  # the last count we painted
_BADGE_ENTRY = "suravidl.desktop"   # the launcher entry (the app's own id)


def badge_text(active: int) -> str:
    """The label: "" clears, small counts go verbatim, 100+ caps at 99+."""
    if active <= 0:
        return ""
    if active > 99:
        return "99+"
    return str(active)


def active_count(jobs) -> int:
    """Going jobs only — the same three words the engine and the page use."""
    from .jobs import ACTIVE_STATUSES

    return sum(1 for j in jobs
               if (j.get("status") or "") in ACTIVE_STATUSES)


def title_for(active: int, base: str = "suravidl") -> str:
    """The floor: the title says it where no badge exists."""
    text = badge_text(active)
    if not text:
        return base
    return f"{base} — {text} job" if active == 1 else f"{base} — {text} jobs"


def read_active(base_url: str, token: str, timeout: float = 3.0):
    """How many jobs are going, straight from the engine; None when the
    answer is not knowable (engine busy, port gone, auth refused)."""
    import json
    import urllib.request

    try:
        req = urllib.request.Request(
            base_url.rstrip("/") + "/jobs",
            headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if isinstance(jobs, list):
            return active_count(jobs)
    except Exception:  # noqa: BLE001 - a badge is never worth a crash
        pass
    return None


def _set_dock_badge(text: str) -> bool:
    """macOS: the Dock tile's own label; "" clears it (None to AppKit)."""
    AppKit, _Foundation = _import_appkit()
    if AppKit is None:
        return False

    def paint():
        try:
            AppKit.NSApplication.sharedApplication() \
                .dockTile().setBadgeLabel_(text or None)
        except Exception:  # noqa: BLE001 - a decoration may never crash us
            pass

    _on_main(paint)   # AppKit state rides the main thread
    return True


def _set_launcher_badge(active: int) -> bool:
    """Linux docks that speak Unity's LauncherEntry protocol get a count;
    everywhere else (no dbus bindings, no session bus, no dock) this
    reports False and the title carries it instead."""
    try:
        import dbus  # noqa: PLC0415 - optional on every platform
    except Exception:  # noqa: BLE001 - no bindings, no badge
        return False
    try:
        bus = dbus.SessionBus()
        launcher = dbus.Interface(
            bus.get_object("com.canonical.Unity", "/"),
            "com.canonical.Unity.LauncherEntry")
        launcher.Update(_BADGE_ENTRY, {
            "count": dbus.Int64(active),
            "count-visible": dbus.Boolean(active > 0)})
        return True
    except Exception:  # noqa: BLE001 - no dock listening: title it is
        return False


def _apply_badge(window, active: int) -> None:
    """Put the count where this platform keeps it; the title is the floor."""
    text = badge_text(active)
    try:
        if sys.platform == "darwin" and _set_dock_badge(text):
            return
        if sys.platform.startswith("linux") and _set_launcher_badge(active):
            return
    except Exception:  # noqa: BLE001
        pass
    try:
        window.title = title_for(active)
    except Exception:  # noqa: BLE001 - the window may be gone
        pass


def _badge_once(window, base_url: str, token: str) -> None:
    """One read, one re-dress — split out so a test can take one step."""
    active = read_active(base_url, token)
    if active is None or active == _BADGE["last"]:
        return
    _BADGE["last"] = active
    _apply_badge(window, active)


def _badge_watch(window, base_url: str, token: str) -> None:
    time.sleep(_BADGE_EVERY)
    while True:
        try:
            _badge_once(window, base_url, token)
        except Exception:  # noqa: BLE001 - the watch never dies
            pass
        time.sleep(_BADGE_EVERY)


def _start_badge_poller(window, base_url: str, token: str) -> None:
    """Run the watch off the GUI thread: it sleeps, the app must not."""
    try:
        threading.Thread(target=_badge_watch, args=(window, base_url, token),
                         daemon=True).start()
    except Exception:  # noqa: BLE001
        pass


# ---------- the front door (v0.40.9) ----------
# The AppImage and the Windows exe run from wherever the user put them —
# they show up in no menu at all. One flag puts them there: a desktop entry
# in the user's XDG dirs on Linux (the tally's launcher id, suravidl.desktop,
# is exactly this file's name), a Start Menu shortcut on Windows. Nothing
# outside the user's own folders, no sudo, and installing never boots the
# engine: this is plumbing, not a run.

def app_launch_paths() -> tuple[str, str]:
    """(target, arguments) for a menu entry that points back at this app."""
    if os.environ.get("APPIMAGE"):
        return os.environ["APPIMAGE"], ""          # an AppImage knows itself
    if getattr(sys, "frozen", False):
        return sys.executable, ""                  # the one-file build
    return sys.executable, "-m suravidl_engine"    # a source checkout


def desktop_entry_text(target: str, arguments: str = "") -> str:
    """The freedesktop launcher file, written out in full."""
    exec_line = f'"{target}"'
    if arguments:
        exec_line += f" {arguments}"
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Name=suravidl",
        "Comment=Universal web video downloader",
        f"Exec={exec_line}",
        "Icon=suravidl",
        "Terminal=false",
        "Categories=AudioVideo;Network;",
        "",
    ])


def _applications_dir(home: Path) -> Path:
    return home / ".local" / "share" / "applications"


def _icon_dir(home: Path) -> Path:
    # the shipped tile is 128x128; it is installed as exactly that size
    return home / ".local" / "share" / "icons" / "hicolor" / "128x128" / "apps"


def install_desktop_entry(home: Path | None = None) -> list[Path]:
    """Write the launcher entry + icon; returns what was written."""
    home = home or Path.home()
    target, arguments = app_launch_paths()
    written: list[Path] = []
    entry = _applications_dir(home) / "suravidl.desktop"
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(desktop_entry_text(target, arguments))
    written.append(entry)
    icon_src = Path(__file__).parent / "web" / "icon.png"
    if icon_src.exists():
        icon_dst = _icon_dir(home) / "suravidl.png"
        icon_dst.parent.mkdir(parents=True, exist_ok=True)
        icon_dst.write_bytes(icon_src.read_bytes())
        written.append(icon_dst)
    return written


def remove_desktop_entry(home: Path | None = None) -> list[Path]:
    """Take the entry + icon back out; silence when they were never there."""
    home = home or Path.home()
    removed: list[Path] = []
    for path in (_applications_dir(home) / "suravidl.desktop",
                 _icon_dir(home) / "suravidl.png"):
        try:
            path.unlink()
            removed.append(path)
        except FileNotFoundError:
            pass
    return removed


def _refresh_desktop_db(apps_dir: Path) -> None:
    """Let the desktop notice immediately; the cache is optional."""
    import shutil
    import subprocess

    tool = shutil.which("update-desktop-database")
    if not tool:
        return
    try:
        subprocess.run([tool, str(apps_dir)], check=False,
                       capture_output=True, timeout=10)
    except Exception:  # noqa: BLE001 - a stale cache, nothing more
        pass


def _ps_quote(text) -> str:
    """PowerShell single-quoted literal: an apostrophe doubles."""
    return "'" + str(text).replace("'", "''") + "'"


def windows_shortcut_command(lnk_path, target: str,
                             arguments: str = "") -> list[str]:
    """The PowerShell that stamps a .lnk — present on every Windows."""
    steps = [
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut("
        + _ps_quote(lnk_path) + ")",
        "$s.TargetPath = " + _ps_quote(target),
    ]
    if arguments:
        steps.append("$s.Arguments = " + _ps_quote(arguments))
    steps.append("$s.IconLocation = " + _ps_quote(str(target) + ",0"))
    steps.append("$s.Save()")
    return ["powershell", "-NoProfile", "-NonInteractive",
            "-Command", "; ".join(steps)]


def start_menu_programs_dir(roaming) -> Path:
    """Where per-user Start Menu shortcuts live, under %APPDATA%."""
    return (Path(roaming) / "Microsoft" / "Windows" / "Start Menu" / "Programs")


def _desktop_install_cli(uninstall: bool) -> int:
    """--install-desktop / --uninstall-desktop, per platform, no engine."""
    import subprocess

    if sys.platform == "darwin":
        print("On macOS, the dmg window puts suravidl.app in Applications —"
              " that is already the menu. Nothing to install here.")
        return 0

    if sys.platform == "win32":
        roaming = os.environ.get("APPDATA")
        base = Path(roaming) if roaming else Path.home() / "AppData" / "Roaming"
        lnk = start_menu_programs_dir(base) / "suravidl.lnk"
        if uninstall:
            try:
                lnk.unlink()
                print(f"removed {lnk}")
            except FileNotFoundError:
                print("suravidl is not in the Start Menu — nothing to remove.")
            return 0
        target, arguments = app_launch_paths()
        lnk.parent.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(windows_shortcut_command(lnk, target, arguments),
                                capture_output=True, text=True)
        if result.returncode != 0:
            print("could not create the shortcut — creating one by hand works"
                  " too (right-click suravidl.exe → Send to → Desktop).")
            return 1
        print(f"suravidl is in the Start Menu now — find it any time. ({lnk})")
        return 0

    # linux: the XDG story
    if uninstall:
        gone = remove_desktop_entry()
        _refresh_desktop_db(_applications_dir(Path.home()))
        print("suravidl left your applications menu."
              if gone else "suravidl was not in your applications menu.")
        return 0
    written = install_desktop_entry()
    _refresh_desktop_db(_applications_dir(Path.home()))
    print("suravidl is in your applications menu now — launch it from there"
          f" any time. ({written[0]})")
    return 0


def _try_tray(url: str, open_downloads: Path, token: str | None = None):
    """Tray icon with Open/Quit. Returns the pystray Icon or None.

    When `token` is supplied, Quit checks `read_active(url, token)` first:
    if downloads are running, it declines to exit, logs a notice, and opens
    the web UI so the user can inspect or stop them instead of silently
    killing active jobs.
    """
    try:
        from PIL import Image  # noqa: F401
        import pystray
    except Exception:  # noqa: BLE001 - tray is optional
        return None

    icon_file = Path(__file__).parent / "web" / "icon.png"
    if not icon_file.exists():
        return None
    from PIL import Image

    def on_open(icon, item):
        webbrowser.open(url)

    def on_folder(icon, item):
        import subprocess

        if sys.platform == "win32":
            import os

            os.startfile(open_downloads)
        elif sys.platform == "darwin":
            subprocess.run(["open", str(open_downloads)], check=False)
        else:
            subprocess.run(["xdg-open", str(open_downloads)], check=False)

    def on_quit(icon, item):
        if token:
            active = read_active(url, token)
            if active is not None and active > 0:
                print(
                    f"suravidl: {active} active download(s) — "
                    "opening the app instead of quitting"
                )
                webbrowser.open(url)
                return
        icon.stop()
        import os

        os._exit(0)

    menu = pystray.Menu(
        pystray.MenuItem("Show suravidl", on_open, default=True),
        pystray.MenuItem("Open downloads folder", on_folder),
        pystray.MenuItem("Quit suravidl", on_quit),
    )
    return pystray.Icon("suravidl", Image.open(icon_file), "suravidl", menu)


def _powershell_exe() -> str:
    """PowerShell by its ABSOLUTE path, the bare name as a last resort.

    v0.47.8 "the path": the applier spawned a bare "powershell.exe", which
    Windows resolves through PATH — and the windowed build's PATH is not
    always the shell's. A field report (2026-10-18) had Restart & Install
    fail three times with `[WinError 2] The system cannot find the file
    specified`: the installer was staged and verified, the hand-off program
    simply was not findable. The system's own path cannot be missing.
    """
    root = (os.environ.get("SystemRoot") or os.environ.get("WINDIR")
            or r"C:\Windows")
    cand = (Path(root) / "System32" / "WindowsPowerShell" / "v1.0"
            / "powershell.exe")
    try:
        if cand.is_file():
            return str(cand)
    except OSError:
        pass
    return "powershell.exe"


def _windows_apply_command(installer: str, relaunch: str | None,
                           pid: int | None = None,
                           log_path: str | None = None) -> list[str]:
    """The silent-upgrade invocation the courier rides (v0.41.0; v0.45.9).

    A detached PowerShell script, base64-encoded (`-EncodedCommand`). The
    v0.41 chain handed cmd.exe a multi-command string, and subprocess on
    Windows re-quotes such strings for CreateProcess — the embedded quotes
    come out `\\"`, which cmd does not parse as quoting, so every path
    boundary was a parsing edge: a `&` in %LOCALAPPDATA% broke the chain,
    and a hostile asset NAME could have ridden the gaps (audit). As one
    opaque ASCII argument there is nothing left to re-quote — UTF-16LE
    base64 survives any username, path metacharacter or locale.

    v0.45.9: the chain used to blind-wait two seconds and then start the
    installer. On the 2026-10-06 report that was exactly wrong: the app's
    window is destroyed before the installer runs, so a still-exiting
    process has no window for the Restart Manager to close, the RM close
    "fails", and Setup pops its Abort/Retry/Ignore box — which silent mode
    still shows. Nobody was watching, so it waited forever: the app quit
    and nothing installed. The chain now waits for THIS pid to actually
    vanish first (bounded, like the macOS script waits before swapping),
    passes /SUPPRESSMSGBOXES so no prompt can ever hang unattended, and
    writes a short trail to a log file — a hiccup is never invisible.

    The rest of the promises stand: the installer runs silent (no wizard,
    no restart prompt); the spent setup is deleted the moment the
    installer exits; and even a failed install brings the app back up
    (statements run in order regardless of any one step's outcome).
    """

    def q(s: str) -> str:
        # PowerShell single-quoted literal: '' is the only escape it has
        return "'" + s.replace("'", "''") + "'"

    log = log_path or str(Path.home() / ".suravidl" / "update.log")
    lines = [
        "$ErrorActionPreference = 'SilentlyContinue'",
        f"$log = {q(log)}",
        "\"=== $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss')) ===\""
        " | Out-File -Append -FilePath $log",
    ]
    if pid:
        # the wait is Get-Process polling, not Wait-Process: it must ride
        # out a pid that is already gone, and a detached process has no
        # console (timeout.exe dies instantly without one — v0.41.x audit)
        lines += [
            "# wait for the app to actually exit (bounded): until then its",
            "# exe is locked and the Restart Manager would fight over it",
            "$deadline = (Get-Date).AddSeconds(90)",
            f"while ((Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue) "
            "-and ((Get-Date) -lt $deadline)) {",
            "    Start-Sleep -Milliseconds 250",
            "}",
            "\"app gone at $((Get-Date).ToString('HH:mm:ss'))\""
            " | Out-File -Append -FilePath $log",
        ]
    else:
        # no pid handed over: the old blind wait, kept as a floor
        lines.append("Start-Sleep -Seconds 2")
    lines += [
        f"$p = Start-Process -FilePath {q(installer)} "
        "-ArgumentList '/SILENT','/SP-','/NORESTART','/CLOSEAPPLICATIONS',"
        "'/SUPPRESSMSGBOXES' -Wait -PassThru",
        "\"installer exit: $($p.ExitCode)\" | Out-File -Append -FilePath $log",
        f"Remove-Item -LiteralPath {q(installer)} -Force",
    ]
    if relaunch:
        lines += [
            f"Start-Process -FilePath {q(relaunch)}",
            "\"relaunched\" | Out-File -Append -FilePath $log",
        ]
    script = "\r\n".join(lines)
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return [_powershell_exe(), "-NoProfile", "-NonInteractive",
            "-EncodedCommand", encoded]


def _installed_exe() -> str | None:
    """Where the per-user installer puts the app ("" until it ran once)."""
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if not local:
        return None
    return str(Path(local) / "Programs" / "suravidl" / "suravidl.exe")


def _update_log_trail(lines: list[str]) -> None:
    """The applier's own trail, in the file the PowerShell chain writes.

    v0.45.9 promised a hiccup is never invisible; the refusal path broke
    that promise by returning a bare False. Every refusal now leaves its
    reason on disk (v0.47.3).
    """
    try:
        p = Path.home() / ".suravidl" / "update.log"
        p.parent.mkdir(mode=0o700, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(p, "a", encoding="utf-8", errors="replace") as fh:
            fh.write(f"=== {stamp} ===\n" + "\n".join(lines) + "\n")
    except OSError:
        pass


def _make_apply_update_action(window):
    """The desktop_actions["apply_update"] the courier's /update/apply calls.

    Spawns the staged updater hidden-console (it must outlive us), then destroys
    the window so the app exits and lets its files go — on Windows the
    silent installer, on macOS the bundle-swap script. A refusal with a
    REASON (a translocated or read-only copy) comes back as a string for
    the UI to put into words; everywhere else the action honestly refuses.
    """
    def _apply_update(installer_path=None):
        if not installer_path:
            return "the engine has no staged installer to apply"
        staged = str(installer_path)
        if not Path(staged).is_file():
            _update_log_trail([f"staged file missing: {staged}"])
            return ("the staged installer is gone — download the update "
                    "again")
        import subprocess

        if os.name == "nt":
            relaunch = _installed_exe()
            cmd = _windows_apply_command(staged, relaunch, os.getpid())
            try:
                subprocess.Popen(
                    cmd, close_fds=True,
                    # CREATE_NO_WINDOW alone. DETACHED_PROCESS — with or
                    # without company — is a trap for a console app: the
                    # process spawns, exits 0, and executes NOTHING (probed
                    # on a real Windows machine, 2026-10-06, six modes side
                    # by side; this combo was this app's "Restart & Install
                    # only quits and doesn't install"). A hidden console
                    # keeps the chain genuinely running and still outlives
                    # us: it holds no tie to our console or our exit.
                    creationflags=_CREATE_NO_WINDOW)
            except Exception as e:  # noqa: BLE001 - the UI reports why
                # never a silent refusal (v0.47.3): the reason reaches the
                # toast verbatim and the trail on disk
                _update_log_trail([
                    f"applier refused: {type(e).__name__}: {e}",
                    f"staged: {staged} (exists={Path(staged).is_file()})",
                    f"powershell: {cmd[0]!r} "
                    f"(exists={Path(cmd[0]).is_file()})",
                    f"PATH: {os.environ.get('PATH', '')}",
                    f"pid: {os.getpid()} relaunch: {relaunch!r}",
                ])
                return (f"the updater could not start "
                        f"({type(e).__name__}): {e}")
            _update_log_trail([f"applier spawned for {staged}"])
            _confirmed_destroy(window)   # hand the locks back; the chain does the rest
            return True

        if sys.platform == "darwin":
            from .updater import (app_bundle_from, macos_apply_command,
                                  macos_apply_refusal)
            bundle = app_bundle_from(sys.executable)
            if bundle is None:
                return False
            why = macos_apply_refusal(bundle)
            if why:
                return why   # the UI says this verbatim (translocated etc.)
            cmd = macos_apply_command(bundle, staged, os.getpid())
            try:
                # start_new_session: the swap must keep running after we
                # die — it IS waiting for exactly that (v0.42.0)
                subprocess.Popen(cmd, close_fds=True, start_new_session=True,
                                 stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            except Exception:  # noqa: BLE001
                return False
            _confirmed_destroy(window)   # the script waits for this pid to go
            # the belt to the script's suspenders (v0.46.3 "the comeback"):
            # if threads outlive the window and this process lingers, the
            # swap would wait its bounded time and then reopen into a live
            # old pid. Give the clean teardown a moment; then leave,
            # deliberately. (The report: "update and restart on macOS just
            # shuts down" — 2026-10-10.)
            import threading as _threading
            import time as _time

            def _leave():
                _time.sleep(8)
                os._exit(0)

            _threading.Thread(target=_leave, daemon=True).start()
            return True

        return False

    return _apply_update


def main() -> None:
    global _BOOT_THEME
    _boot_mark("main_enter")
    _hide_child_consoles()
    _ensure_log_targets(Path.home() / ".suravidl" / "app.log")
    p = argparse.ArgumentParser(
        description="suravidl desktop: engine + UI window (+ tray fallback)")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--download-dir", type=Path, default=Path.home() / "Downloads")
    p.add_argument("--db", type=Path, default=Path.home() / ".suravidl" / "jobs.db")
    p.add_argument("--cache-dir", type=Path, default=None,
                   help="where yt-dlp's cache lives "
                        "(default: XDG cache home, ~/.cache/suravidl)")
    p.add_argument("--no-browser", action="store_true",
                   help="don't fall back to opening a browser tab")
    p.add_argument("--no-window", action="store_true",
                   help="force browser mode instead of the app window")
    p.add_argument("--no-tray", action="store_true")
    p.add_argument("--install-desktop", action="store_true",
                   help="put suravidl in your applications menu / Start Menu")
    p.add_argument("--uninstall-desktop", action="store_true",
                   help="take suravidl back out of the menu")
    p.add_argument("--selftest", action="store_true",
                   help="boot, verify /health, exit (CI)")
    args = p.parse_args()

    # v0.43.0: a staged yt-dlp update goes ahead of the bundled copy before
    # any lazy import can reach yt_dlp (start_server does it again; cheap)
    try:
        from .ytdlp_update import activate_safe

        activate_safe(args.db)
    except Exception:  # noqa: BLE001 - never block a launch
        pass
    _boot_mark("activate_done")

    if args.install_desktop or args.uninstall_desktop:
        # plumbing, not a run: no token, no port, no window
        sys.exit(_desktop_install_cli(uninstall=args.uninstall_desktop))

    if args.selftest:
        ok = self_test(download_dir=args.download_dir, port=args.port)
        sys.exit(0 if ok else 1)

    token = load_or_create_token()
    port = find_free_port(args.port)
    url = f"http://127.0.0.1:{port}/"
    # v0.46.10 audit B/F1: the page inlines the API token; every window,
    # tab and tray-open goes through the keyed address so a bare fetch by
    # any other program (or any browser extension) reads 401, not the
    # token. The badge poller keeps the bare `url` — it calls /jobs with
    # the Authorization header and never needs the page.
    page_key = load_or_create_page_key()
    browse_url = f"{url}?k={page_key}"   # `k` — the param the shell has always used

    boot_theme = _read_boot_theme(args.db)
    _BOOT_THEME = boot_theme
    webview = None if args.no_window else _load_webview()
    _boot_mark("webview_imported")
    window = (_try_window(webview, html=_splash_html(boot_theme))
              if webview else None)
    actions = {}
    if window is not None:
        def _pick_file():
            try:
                picked = window.create_file_dialog(webview.OPEN_DIALOG)
            except Exception:  # noqa: BLE001 - dialog cancelled or unsupported
                return None
            return picked[0] if picked else None

        def _pick_folder():
            mode = getattr(webview, "FOLDER_DIALOG", None)
            if mode is None:                 # an old pywebview: no folder mode
                return None
            try:
                picked = window.create_file_dialog(mode)
            except Exception:  # noqa: BLE001 - dialog cancelled or unsupported
                return None
            return picked[0] if picked else None

        def _open_url(url):
            """Open a link in the user's REAL browser: the embedded window
            cannot honour target=_blank, so release pages must go outside."""
            if webbrowser.open(url):
                return
            import subprocess

            opener = "open" if sys.platform == "darwin" else "xdg-open"
            with open(os.devnull, "wb") as sink:
                subprocess.Popen([opener, url], stdout=sink, stderr=sink)

        def _focus_window():
            """Raise the window — a browser handoff just arrived.

            Minimize-to-tray means the window can be hidden (macOS app-hide)
            or iconified (pystray); restore covers both, and on macOS the
            app is also activated so it comes forward over the browser the
            user clicked in.
            """
            try:
                window.restore()
            except Exception:  # noqa: BLE001 - window may be visible already
                pass
            try:
                window.show()
            except Exception:  # noqa: BLE001
                pass
            if sys.platform == "darwin":
                def _activate():
                    """AppKit state belongs on the main thread — this runs
                    on an HTTP worker (the audit)."""
                    try:
                        from AppKit import NSApplication  # noqa: PLC0415

                        NSApplication.sharedApplication().activateIgnoringOtherApps_(
                            True)
                    except Exception:  # noqa: BLE001 - pyobjc is best-effort
                        pass

                _on_main(_activate)

        _TRAY.update(base_url=url, token=token, download_dir=args.download_dir)
        _attach_close_guard(window, url, token)
        actions = {"minimize": _minimize_action(window,
                                                tray_ok=not args.no_tray,
                                                download_dir=args.download_dir),
                   "quit": lambda: _confirmed_destroy(window),
                   "focus": _focus_window,
                   "reveal": _open_folder, "pick_file": _pick_file,
                   "pick_folder": _pick_folder,
                   "open_url": _open_url,
                   "apply_update": _make_apply_update_action(window)}

    ready_event = threading.Event()
    server_box: dict = {"server": None, "error": None}

    def _run_server() -> None:
        _boot_mark("server_start_enter")
        try:
            srv = start_server(
                download_dir=args.download_dir, token=token, port=port,
                db_path=args.db, desktop_actions=actions or None,
                page_key=page_key, cache_dir=args.cache_dir,
                ready_event=ready_event,
            )
            server_box["server"] = srv
        except Exception as exc:  # noqa: BLE001 - surfaced below
            server_box["error"] = exc
            import traceback

            traceback.print_exc()
            ready_event.set()
        _boot_mark("server_start_return")

    if window is not None:
        # Overlap backend boot with pywebview/WebView2/WKWebView startup.
        srv_thread = threading.Thread(target=_run_server, daemon=True)
        srv_thread.start()
        print(f"suravidl starting at {browse_url}  "
              f"(token: {token[:4]}…{token[-4:]})")

        def _ready():
            _boot_mark("gui_ready")
            guilib = getattr(getattr(webview, "guilib", None), "__name__", None)
            if guilib:
                _boot_mark(f"webview_backend:{guilib}")
            if window is None:
                return
            _native_glass_ready(window, theme=boot_theme, attach_only=True)
            ready_event.wait(timeout=15)
            if server_box["error"] is not None:
                try:
                    window.load_html(_splash_html(
                        boot_theme,
                        note=f"the engine could not start: {server_box['error']}"))
                except Exception:  # noqa: BLE001
                    pass
                return
            try:
                window.load_url(browse_url)
            except Exception:  # noqa: BLE001
                pass
            _start_badge_poller(window, url, token)   # v0.40.6: the tally

        _boot_mark("webview_start_enter")
        try:
            webview.start(_ready, private_mode=False,
                          storage_path=str(Path.home() / ".suravidl" / "webview"))
        except Exception:  # noqa: BLE001 - fall back to the browser
            window = None
            # the window never came up (headless host, missing Qt/GTK, …):
            # stop advertising a desktop app we cannot honour, so /app/info
            # says the truth and /app/* answer 501 instead of a 500 from a
            # window that does not exist (v0.21.1 audit)
            actions.clear()
            ready_event.wait(timeout=15)
        else:
            srv = server_box["server"]
            if srv is not None:
                srv.should_exit = True
            print("bye")
            return
    else:
        _run_server()
        if server_box["error"] is not None:
            raise server_box["error"]
        print(f"suravidl running at {browse_url}  "
              f"(token: {token[:4]}…{token[-4:]})")

    if not args.no_browser:
        webbrowser.open(browse_url)

    icon = None if args.no_tray else _try_tray(browse_url, args.download_dir, token=token)
    if icon is not None:
        icon.run_detached()
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
    else:
        # headless or no tray available: serve until Ctrl+C
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            print("bye")
