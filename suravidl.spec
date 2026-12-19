# PyInstaller spec for suravidl desktop binaries.
# Usage: pyinstaller suravidl.spec  (run from repo root)
import os
import sys
from pathlib import Path

ROOT = Path(SPECPATH)
SEP = ";" if sys.platform == "win32" else ":"

try:  # bundle only this OS's pywebview backend when the package is installed
    from PyInstaller.utils.hooks import collect_submodules

    _all_wv_backends = (
        "cocoa", "winforms", "edgechromium", "mshtml",
        "gtk", "qt", "cef", "android",
    )
    if sys.platform == "darwin":
        _keep_wv = {"cocoa"}
    elif sys.platform == "win32":
        _keep_wv = {"winforms", "edgechromium", "mshtml"}
    else:
        _keep_wv = {"gtk", "qt"}
    _drop_wv_prefixes = tuple(
        f"webview.platforms.{b}" for b in _all_wv_backends if b not in _keep_wv
    )
    _webview_hidden = [
        m for m in collect_submodules("webview")
        if not m.startswith(_drop_wv_prefixes)
    ]
except Exception:  # noqa: BLE001 - pywebview is optional
    _webview_hidden = []

try:  # impersonation: curl_cffi and its libcurl-impersonate travel along when
    # installed at build time (the release workflow installs it, and its smoke
    # test asserts --selftest can still construct an impersonating session)
    from PyInstaller.utils.hooks import collect_all

    _cffi_datas, _cffi_binaries, _cffi_hidden = collect_all("curl_cffi")
except Exception:  # noqa: BLE001 - the engine works without it; Android too
    _cffi_datas, _cffi_binaries, _cffi_hidden = [], [], []

try:  # TLS trust: the frozen app carries certifi's CA bundle (its absence on
    # macOS is why the packaged app's update check failed with
    # CERTIFICATE_VERIFY_FAILED — see suravidl_engine/net.py)
    from PyInstaller.utils.hooks import collect_data_files

    _certifi_datas = collect_data_files("certifi")
except Exception:  # noqa: BLE001 - the engine works without it (system store)
    _certifi_datas = []

try:  # yt-dlp's metadata must travel: the v0.43.0 boot compares a staged
    # in-app update against the bundled copy by version, and without the
    # dist-info that comparison falls back to the app-stamp heuristic
    # (see suravidl_engine/ytdlp_update.py)
    from PyInstaller.utils.hooks import copy_metadata

    _ytdlp_meta = copy_metadata("yt-dlp")
except Exception:  # noqa: BLE001 - the fallback still works without it
    _ytdlp_meta = []

# v0.50.3: the exact bundled yt-dlp version as a tiny data file. In a frozen
# app importlib.metadata may find a stale dist-info left by an older install
# (a Windows in-place upgrade kept yt_dlp-2026.10.26.dist-info next to the
# new 2026.12.12 one and reported 2026.10.26 while the code was already
# 2026.12.12). bundled_version() reads this stamp first.
_ytdlp_stamp = []
try:
    from importlib.metadata import version as _dist_version

    _ytdlp_stamp_text = _dist_version("yt-dlp")
except Exception:  # noqa: BLE001 - absence simply leaves the stamp out
    _ytdlp_stamp_text = ""
if _ytdlp_stamp_text:
    try:
        _stamp_dir = Path(workpath)
        _stamp_dir.mkdir(parents=True, exist_ok=True)
        _stamp_path = _stamp_dir / "bundled_ytdlp.txt"
        _stamp_path.write_text(_ytdlp_stamp_text + "\n", encoding="utf-8")
        _ytdlp_stamp = [(str(_stamp_path), "suravidl_engine")]
    except Exception:  # noqa: BLE001 - a missing stamp must not break the build
        _ytdlp_stamp = []

a = Analysis(
    ["scripts/entry.py"],
    pathex=[str(ROOT / "src")],
    binaries=_cffi_binaries,
    datas=[(str(ROOT / "src" / "suravidl_engine" / "web"),
            "suravidl_engine/web"),
           (str(ROOT / "src" / "suravidl_engine" / "macos_swap.sh"),
            "suravidl_engine")] + _cffi_datas + _certifi_datas + _ytdlp_meta
          + _ytdlp_stamp,
    hiddenimports=["suravidl_engine.__main__", "suravidl_engine.server",
                   "suravidl_engine.boot_trace",
                   "suravidl_engine.desktop_shell",
                   "suravidl_engine.ytdlp_adapter",
                   "suravidl_engine.job_store",
                   "suravidl_engine.job_intents",
                   "suravidl_engine.job_files",
                   "suravidl_engine.job_rescue",
                   "suravidl_engine.job_runner",
                   "certifi"] + _webview_hidden + _cffi_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=(
        ["watchfiles", "wsproto", "httptools", "uvloop", "yaml", "dotenv",
         "pytest", "unittest", "pydoc", "doctest", "tkinter", "_tkinter"]
        + (["PIL", "pystray"] if sys.platform == "darwin" else [])
    ),
    noarchive=False,
)
pyz = PYZ(a.pure)

# Two Windows flavors from one spec (v0.46.16): the default single-file
# exe is the PORTABLE download; SURAVIDL_WINDOWS_FLAVOR=onedir emits the
# FOLDER the installer installs. The installed app used to be the
# single-file exe too — it unpacked itself into %TEMP%\_MEIxxxxx at every
# launch, and the first launch after an update could lose a file in that
# unpack ("Failed to load Python DLL ...\python311.dll" — antivirus
# scanning the fresh update is the classic cause; field report
# 2026-10-12). A folder has no unpack, and the app starts faster.
_win_onedir = (sys.platform == "win32" and
               os.environ.get("SURAVIDL_WINDOWS_FLAVOR", "").strip().lower()
               == "onedir")
_onedir = _win_onedir or (sys.platform == "darwin")
_exe_opts = dict(
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    # A console is for CI logs and terminal launches (kept on
    # mac/linux); the Windows user double-clicking the app gets a GUI
    # process instead — and every child it spawns is flat quiet.
    console=(sys.platform != "win32"),
    icon=str(ROOT / ("assets/icon.ico" if sys.platform == "win32"
                     else "assets/logo.png")),
)
if _onedir:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True,
              name="suravidl", **_exe_opts)
    if _win_onedir:
        coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False,
                       upx_exclude=[], name="suravidl-onedir")
    else:
        coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False,
                       upx_exclude=[], name="suravidl")
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [],
              name="suravidl", **_exe_opts)

# macOS: wrap the onedir collection in a real .app bundle (avoids onefile
# unpack into /var/folders/.../_MEIxxxxx on every launch).
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="suravidl.app",
        icon=str(ROOT / "assets/icon.icns"),
        bundle_identifier="com.suravidl.app",
        info_plist={
            "CFBundleShortVersionString": "0.50.2",
            "CFBundleName": "suravidl",
            "NSHighResolutionCapable": True,
        },
    )
