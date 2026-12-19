"""Headless engine bootstrap: server startup, ports, tokens, self-test."""
import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path


# Windows hides consoles with this spawn flag (subprocess.CREATE_NO_WINDOW;
# spelled out so the constant exists on every platform for the tests).
_CREATE_NO_WINDOW = 0x08000000
_CONSOLES_HIDDEN: list[bool] = []


def _hidden_popen_init(orig_init):
    """Wrap a Popen.__init__ so every child spawns without a console."""

    def _init(self, *args, **kwargs):
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | _CREATE_NO_WINDOW
        orig_init(self, *args, **kwargs)

    return _init


def _hide_child_consoles() -> None:
    """Windows: no console windows for anything we spawn.

    The build is windowed (``console=False`` in the spec), so a
    console-subsystem child — ffmpeg during a merge, pip during a yt-dlp
    update — would otherwise flash a black window on screen. One wrapper at
    subprocess.Popen covers every spawner, the bundled yt-dlp's included.
    No-op off Windows; idempotent.
    """
    if os.name != "nt" or _CONSOLES_HIDDEN:
        return
    import subprocess

    _CONSOLES_HIDDEN.append(True)
    subprocess.Popen.__init__ = _hidden_popen_init(subprocess.Popen.__init__)


def _ensure_log_targets(log_path: Path) -> None:
    """A windowed build boots with ``sys.stdout = None``: every print() would
    vanish and a crash would leave no trail. Point them at a log file."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        log_path.parent.mkdir(mode=0o700, exist_ok=True)
        if log_path.exists() and log_path.stat().st_size > 1_000_000:
            log_path.write_text("", encoding="utf-8")  # one boot's trail is enough
        stream = open(log_path, "a", encoding="utf-8", errors="replace",
                      buffering=1)
    except OSError:
        return
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


_ENGINE_PORT = 8787
_PORT_LADDER_SPAN = 5      # the engine may sit on 8787..8792 — see PORT_LADDER
                           # in extension/background.js; a test pins both sides


def _port_candidates(preferred: int) -> list[int]:
    """The fixed ladder the engine is allowed to sit on: the preferred port,
    then its neighbours. Never a random port — the extension walks the same
    ladder to find the app (the "suravidl isn't running" bug: a busy 8787
    used to move the engine somewhere nothing would ever look)."""
    return list(range(preferred, preferred + _PORT_LADDER_SPAN + 1))


def find_free_port(preferred: int) -> int:
    """First free port on the ladder, else whichever the OS offers."""
    def bindable(p: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            # the server itself binds with SO_REUSEADDR (uvicorn sets it in
            # its config); without it here, a restart inside the TIME_WAIT
            # window skipped healthy rungs and rapid restarts could exhaust
            # the ladder into an ephemeral port the extensions never scan
            # (v0.45.17 audit B/F9)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", p))
                return True
            except OSError:
                return False

    if preferred != 0:
        for p in _port_candidates(preferred):
            if bindable(p):
                return p
    # port 0 asked for, or six engines on one machine: any free port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def token_path() -> Path:
    return Path.home() / ".suravidl" / "token"


def load_or_create_token() -> str:
    """The engine's token: `SURAVIDL_TOKEN` when set, else the token file.

    An env var that is set is a decision: it wins, and it is never written
    to disk. Both entry points honour it — the README documents pinning a
    token this way.
    """
    env = os.environ.get("SURAVIDL_TOKEN", "").strip()
    if env:
        return env
    p = token_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    _harden(p.parent, 0o700)
    if p.exists():
        t = p.read_text(encoding="utf-8").strip()
        if t:
            _harden(p, 0o600)
            return t
    t = secrets.token_hex(16)
    # born 0600 (v0.43.2 audit): a write-then-chmod pair leaves a window in
    # which a watcher on the same machine can read the token
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(t)
    _harden(p, 0o600)   # belt: an exotic umask or filesystem may need it
    return t


def page_key_path() -> Path:
    return Path.home() / ".suravidl" / "page_key"


def load_or_create_page_key() -> str:
    """The key that gates `GET /` — `SURAVIDL_PAGE_KEY` when set, else the
    key file, born 0600 like the token.

    v0.46.10 audit B/F1: the page inlines the API token, and loopback is
    shared — the CORS regex admits every extension origin by design (the
    extension calls the API from its own origin), so ANY browser extension
    or local program could fetch `GET /` and read the token. Android gated
    the page since v0.21.1; the desktop opens it with a key now too, so a
    bare request gets 401 instead of the token.
    """
    env = os.environ.get("SURAVIDL_PAGE_KEY", "").strip()
    if env:
        return env
    p = page_key_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    _harden(p.parent, 0o700)
    if p.exists():
        k = p.read_text(encoding="utf-8").strip()
        if k:
            _harden(p, 0o600)
            return k
    k = secrets.token_hex(16)
    # born 0600 — the same window the token loader closes (v0.43.2 audit)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(k)
    _harden(p, 0o600)
    return k


def _harden(path: Path, mode: int) -> None:
    """Best-effort chmod: the token and its directory are for us only."""
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def default_cache_dir() -> Path:
    """Where yt-dlp's own cache belongs.

    The shell decides: Android exports `SURAVIDL_CACHE_DIR` pointing at the
    app's cache bucket, so the system's Clear-cache button governs it and
    storage pressure may evict it. Without a shell it is the XDG cache home
    — the same place yt-dlp would use anyway, except the engine now owns the
    directory and can count and clear it (v0.24.9).
    """
    env = os.environ.get("SURAVIDL_CACHE_DIR", "").strip()
    if env:
        return Path(env)
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(xdg) if xdg else Path.home() / ".cache"
    return base / "suravidl"


def start_server(download_dir, token: str, port: int, db_path=None,
                 desktop_actions: dict | None = None,
                 page_key: str | None = None, cache_dir=None,
                 ready_event: threading.Event | None = None):
    """Start uvicorn in a daemon thread; returns the server (for shutdown).

    `page_key` gates `GET /` (see create_app): the Android shell sets it so
    the page that carries the API token is not readable by every other app
    that can open a socket to the loopback port (v0.21.1 audit).

    `cache_dir` is where yt-dlp's cache lives; None means the engine's
    default resolution (the shell's `SURAVIDL_CACHE_DIR`, else the XDG
    cache home). The Android shell exports the env var before Python starts,
    so it needs no extra argument here.
    """
    # trust what the device's browser trusts, not only certifi (v0.47.19):
    # a phone that plays a stream in Chrome was failing here on a CA that
    # certifi does not ship but the system store does
    from .boot_trace import mark as _boot_mark
    from . import trust

    try:
        trust.install()
    except Exception:  # noqa: BLE001 - trust setup must never block the engine
        pass
    _boot_mark("trust_done")

    # v0.43.0: a staged yt-dlp update (the PyPI wheel copy) must be ahead of
    # the bundled one on sys.path BEFORE anything imports yt_dlp — the sweep
    # right below imports the updater, and the updater imports yt_dlp.
    try:
        from .ytdlp_update import activate_safe

        activate_safe(db_path)
    except Exception:  # noqa: BLE001 - a boot must never fail here
        pass
    # a previous session's staged update can never be applied again (its
    # state died with that process) — clear it before serving; this also
    # cleans up right after a self-update on every platform that stages
    # into the cache (v0.42.1)
    try:
        from .updater import sweep_stale_downloads
        sweep_stale_downloads()
    except Exception:  # noqa: BLE001 - housekeeping must never block a boot
        pass
    _boot_mark("sweep_done")
    import uvicorn
    _boot_mark("uvicorn_imported")

    from .api import create_app
    _boot_mark("api_imported")

    app = create_app(download_dir=download_dir, auth_token=token, db_path=db_path,
                     desktop_actions=desktop_actions, page_key=page_key,
                     cache_dir=cache_dir)
    _boot_mark("app_created")

    config = uvicorn.Config(
        app,
        host="127.0.0.1", port=port, log_level="warning",
        loop="asyncio", http="h11", ws="none", lifespan="off",
    )

    class _SignalingServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started and ready_event is not None:
                ready_event.set()
                _boot_mark("server_bound")

    server = _SignalingServer(config)
    threading.Thread(target=server.run, daemon=True).start()
    return server


def _impersonation_probe() -> tuple[bool, str]:
    """Can this build really impersonate a browser? (v0.27.0)

    Constructing the session loads the bundled libcurl-impersonate, so this
    proves the whole chain travelled — the Python package AND its shared
    library. The desktop release smoke test sets SURAVIDL_EXPECT_IMPERSONATE=1
    so a build that lost curl_cffi fails in CI instead of on a user's Mac.
    """
    try:
        import curl_cffi.requests

        curl_cffi.requests.Session(impersonate="chrome")
        return True, f"curl_cffi {getattr(curl_cffi, '__version__', '?')}, chrome target loads"
    except Exception as e:  # noqa: BLE001 - any failure means "no"
        return False, f"{e.__class__.__name__}: {e}"


def self_test(download_dir, port: int = 0, timeout_s: float = 20) -> bool:
    """Boot the full app on a free port and poll /health. CI verification."""
    import urllib.request

    port = find_free_port(port)
    token = load_or_create_token()
    start_server(download_dir=download_dir, token=token, port=port,
                 db_path=Path(download_dir) / "jobs.db")
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/health", timeout=2) as r:
                if r.status == 200:
                    imp_ok, imp_detail = _impersonation_probe()
                    print(f"SELFTEST_IMPERSONATE "
                          f"{'ok' if imp_ok else 'missing'} — {imp_detail}")
                    if (os.environ.get("SURAVIDL_EXPECT_IMPERSONATE") == "1"
                            and not imp_ok):
                        print("SELFTEST_FAIL (impersonation was expected, "
                              "but this build cannot do it)")
                        return False
                    print(f"SELFTEST_OK http://127.0.0.1:{port}/")
                    return True
        except Exception:
            time.sleep(0.3)
    print("SELFTEST_FAIL")
    return False
