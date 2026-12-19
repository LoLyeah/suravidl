"""FastAPI app exposing the engine over HTTP."""
import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Security
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (HTMLResponse, JSONResponse, Response,
                               StreamingResponse)
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__
from .auth import (check_auth, cookie_session, explain_download_error,
                   unsupported_error)
from .classify import blocked_reason, classify, patterns, rank
from .download_opts import probe_extra_opts
from .handoff import HandoffStore
from .jobs import ACTIVE_STATUSES, JobManager, redact_job
from .obfuscated import maybe_materialize
from .probe import probe, scrub_secrets
from . import site_memory


def _load_tools():
    """The ffmpeg fetcher, or None where it does not ship.

    The fetcher is desktop-only: the Android build stages the engine without
    `tools.py` (v0.47.15) because the phone already carries ffmpeg in
    nativeLibraryDir. Its absence is the platform, not a fault — so the
    Settings routes answer plainly instead of raising ImportError.
    """
    try:
        from . import tools
    except ImportError:
        return None
    return tools


class JobRequest(BaseModel):
    url: str
    fmt: str | None = None
    # a live recording (v0.46.1): the probe knew, the job carries it
    live: bool = False
    headers: dict | None = None
    preset: str | None = None
    playlist_items: str | None = None
    raw_args: str | None = None
    # "this download only": a validated patch over the saved settings
    overrides: dict | None = None
    # a browser handoff's captured headers ride on the job (v0.39.0)
    handoff_id: str | None = None
    # the sniffer's captured decode key for scrambled playlists (v0.47.0)
    xor_key: str | None = None
    # a feed serves picture and sound as two files; the extension sends the
    # pair, and the engine joins them into one download (v0.5.24)
    audio_url: str | None = None
    # the page this find came from: when a download lands silent, the engine
    # retries once through the page itself, where yt-dlp reads the whole
    # manifest instead of one sniffed address (unreleased)
    page_url: str | None = None


class OpenUrlRequest(BaseModel):
    url: str


class ProbeRequest(BaseModel):
    url: str
    headers: dict[str, str] | None = None
    # scrambled playlists: the extension's captured decode key (v0.47.0)
    xor_key: str | None = None


class ClassifyRequest(BaseModel):
    url: str
    headers: dict | None = None


class RankRequest(BaseModel):
    urls: list[str] = []


class ShapeRequest(BaseModel):
    urls: list[str] = []
    headers: dict[str, str] = {}
    xor_key: str | None = None


class HandoffRequest(BaseModel):
    """What the browser extension hands over (v0.39.0).

    `url` is the stream the popup chose; `urls` are its siblings, tried in
    order when a probe fails; `tab_url` is only a label for the reader.
    `xor_key` (v0.47.0) is the decode key the sniffer lifted from the
    page — present only when the site scrambles its playlists.
    """
    url: str
    urls: list[str] = []
    headers: dict[str, str] | None = None
    tab_url: str | None = None
    xor_key: str | None = None


class HandoffAckRequest(BaseModel):
    id: str = ""


class AuthCheckRequest(BaseModel):
    url: str | None = None
    # transient cookie fields: the test checks the form on screen without
    # committing it (v0.44.x audit — it used to save every dirty panel first)
    cookies_file: str | None = None
    cookies_from_browser: str | None = None


class FilesClearRequest(BaseModel):
    """The bulk wipe is destructive: it takes the word, not just a button."""
    confirm: str = ""


class JobsForgetRequest(BaseModel):
    """Clearing history is one-way: it takes the word too (v0.47.7)."""
    confirm: str = ""


class JobRenameRequest(BaseModel):
    """The pencil on a finished card (v0.47.7)."""
    name: str = ""


class BatchJobRequest(BaseModel):
    """Several links in one go — the "paste 10 links, queue them all" flow."""
    urls: list[str]
    fmt: str | None = None
    headers: dict | None = None
    # per-link captured headers (the extension's quick door, v0.43.2);
    # `headers` stays as the flat fallback for links with no entry here
    headers_by_url: dict | None = None
    preset: str | None = None
    playlist_items: str | None = None
    raw_args: str | None = None
    overrides: dict | None = None
    # one tab, one key: the sniffer's decode key applies to every link
    # in the batch (v0.47.0)
    xor_key: str | None = None
    # the page all links in the batch came from (tab URL)
    page_url: str | None = None


class ArchiveForgetRequest(BaseModel):
    entry: str = ""


class RetryRequest(BaseModel):
    """Edits for a retry: anything left out is reused from the original job."""
    fmt: str | None = None
    preset: str | None = None
    overrides: dict | None = None
    raw_args: str | None = None


BATCH_MAX = 20

# What an extension must be to talk to this engine (unreleased). The two are
# updated on different clocks — a store build is reviewed for days while the
# desktop app updates itself — and a half-old pair fails in ways that look like
# bugs. The engine advertises both numbers in /health, and refuses a request
# that declares an older extension rather than quietly doing half the job.
API_LEVEL = 2
MIN_EXTENSION = "0.5.24"
FEATURES = ("audio_url", "page_url", "page_retry", "diagnostics", "ext_version")


# Nothing here accepts an upload: every request body is a small JSON
# document (the largest is a 20-URL batch). A ceiling turns "how big can a
# request get" from "as big as the machine's memory" into a number
# (v0.43.2 audit).
MAX_BODY_BYTES = 16 * 1024 * 1024


class PayloadTooLarge(Exception):
    """Raised mid-stream when a body crosses MAX_BODY_BYTES."""


class BodyLimitMiddleware:
    """Pure-ASGI body ceiling (v0.43.2 audit).

    A Content-Length over the cap is refused before a byte is read; a body
    that crosses the cap mid-stream (chunked, or a header that lied) trips
    `PayloadTooLarge`, which the app answers as 413.
    """

    def __init__(self, app, max_bytes: int = MAX_BODY_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        for key, value in scope.get("headers") or []:
            if key == b"content-length":
                try:
                    too_big = int(value) > self.max_bytes
                except ValueError:
                    too_big = False
                if too_big:
                    return await _send_413(send)
                break
        seen = 0

        async def guarded_receive():
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body") or b"")
                if seen > self.max_bytes:
                    raise PayloadTooLarge()
            return message

        return await self.app(scope, guarded_receive, send)


async def _send_413(send) -> None:
    body = b'{"detail": "request body too large"}'
    await send({"type": "http.response.start", "status": 413,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})

_MEDIA_TYPES = {
    ".mp4": "video/mp4", ".m4v": "video/x-m4v", ".webm": "video/webm",
    ".mkv": "video/x-matroska", ".mov": "video/quicktime",
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac",
    ".opus": "audio/ogg", ".ogg": "audio/ogg", ".flac": "audio/flac",
    ".wav": "audio/wav",
    ".srt": "text/plain; charset=utf-8", ".vtt": "text/vtt",
}


def _media_type(path: Path) -> str:
    return _MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")


def _range_span(size: int, header: str | None) -> tuple[int, int] | None:
    """Parse a single `Range: bytes=…` header into an inclusive (start, end).

    `None` means "serve the whole file". A syntactically valid but
    unsatisfiable range raises ValueError so the caller can answer 416.

    This exists because Starlette only learned to honour Range in its
    `FileResponse` at 0.39 — and the Android build pins `fastapi==0.99.1`,
    i.e. starlette 0.27, where a Range request quietly gets the WHOLE body
    with 200 (verified against 0.27.0 in a scratch venv). On that stack the
    in-app player could not seek at all: every scrub replayed from byte 0.
    """
    if not header:
        return None
    m = re.match(r"bytes=(\d*)-(\d*)\s*$", header.strip())
    if not m or (m.group(1) == "" and m.group(2) == ""):
        return None                      # unknown form: serve the whole file
    first, last = m.group(1), m.group(2)
    if first == "":                      # suffix range: the final N bytes
        n = int(last)
        if n <= 0 or size == 0:
            raise ValueError("empty or unsatisfiable range")
        return (max(0, size - n), size - 1)
    start = int(first)
    if start >= size:
        raise ValueError("range starts past the end")
    if last == "":
        return (start, size - 1)
    end = min(int(last), size - 1)
    if end < start:
        raise ValueError("inverted range")
    return (start, end)


def _stream_file(path: Path, request: Request):
    """One file, streamed with Range support (v0.22 review #10).

    Range is implemented here rather than handed to `FileResponse`, because
    the Android build's starlette (0.27, via fastapi 0.99.1) ignores Range
    and would answer every seek with the whole file. Both the job player and
    the folder sheet stream through this.
    """
    size = path.stat().st_size
    try:
        span = _range_span(size, request.headers.get("range"))
    except ValueError:
        return Response(status_code=416,
                        headers={"Content-Range": f"bytes */{size}",
                                 "Accept-Ranges": "bytes"})
    if span is None:
        start, end, status = 0, size - 1, 200
        headers = {"Accept-Ranges": "bytes"}
    else:
        start, end = span
        status = 206
        headers = {"Accept-Ranges": "bytes",
                   "Content-Range": f"bytes {start}-{end}/{size}"}
    headers["Content-Length"] = str(max(0, end - start + 1))
    # HTTP headers are latin-1: a raw non-ASCII name (CJK, Cyrillic, emoji)
    # made starlette raise UnicodeEncodeError and the file could not be
    # opened at all. RFC 5987: an ASCII fallback plus the UTF-8 form.
    from urllib.parse import quote

    ascii_name = path.name.encode("ascii", "replace").decode("ascii")
    headers["Content-Disposition"] = (
        f'inline; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(path.name)}")

    def body():
        with path.open("rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = fh.read(min(64 * 1024, left))
                if not chunk:
                    break
                left -= len(chunk)
                yield chunk

    return StreamingResponse(body(), status_code=status, headers=headers,
                             media_type=_media_type(path))


# What the folder sheet calls media, subtitles, and everything else — and
# what it refuses to call a download at all: work files (a partial download,
# yt-dlp's control files) and the sidecars it wrote for itself (thumbnails,
# info json). A subtitle the user asked for IS a download and stays.
_FILE_KINDS = {
    "video": {".mp4", ".webm", ".mkv", ".mov", ".m4v", ".3gp", ".avi", ".flv",
              ".ts"},
    "audio": {".m4a", ".mp3", ".opus", ".ogg", ".oga", ".wav", ".aac", ".flac",
              ".weba"},
    "subtitle": {".srt", ".vtt", ".ass", ".lrc"},
}
_FILE_SKIP_SUFFIXES = (".part", ".ytdl", ".temp", ".json", ".description",
                       ".xml", ".jpg", ".jpeg", ".png", ".webp")
FILE_LIST_MAX = 400                          # a page of files, not the disk


def _file_kind(path: Path) -> str:
    ext = path.suffix.lower()
    for kind, exts in _FILE_KINDS.items():
        if ext in exts:
            return kind
    return "other"


def _scandir_files(root: Path):
    """Yield (DirEntry, rel_posix) recursively using one scandir walk."""
    if not root.is_dir():
        return
    stack = [(root, "")]
    while stack:
        cur, prefix = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            sub = f"{prefix}{entry.name}/"
                            stack.append((Path(entry.path), sub))
                        elif entry.is_file(follow_symlinks=False):
                            yield entry, f"{prefix}{entry.name}"
                    except OSError:
                        continue
        except OSError:
            continue


def _file_entries(root: Path) -> dict:
    """The download folder's own files, newest first, for the folder sheet.

    Android/data is closed to every file manager on Android 11+, so "open
    folder" has to show the folder inside the app (2026-09-27 report). The
    list is capped: an opaque folder with thousands of files is not more
    useful than its newest page in a phone-sized sheet.
    """
    out: list[dict] = []
    for entry, rel in _scandir_files(root):
        name = entry.name
        if (name.startswith(".") or name.endswith(_FILE_SKIP_SUFFIXES)
                or ".part-" in name):
            continue
        try:
            st = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        out.append({"name": rel,
                    "path": entry.path, "bytes": st.st_size,
                    "mtime": st.st_mtime, "kind": _file_kind(Path(name))})
    out.sort(key=lambda f: f["mtime"], reverse=True)
    return {"total": len(out), "files": out[:FILE_LIST_MAX]}


def _looks_like_url(text: str) -> bool:
    """Is this paste item even a link?

    The single-link box can afford to hand yt-dlp anything (it answers with
    its own "not a valid URL"), but a paste of twenty lines usually carries a
    stray word or a blank: those are named and skipped instead of queued to
    fail later.
    """
    if not text or any(ch.isspace() for ch in text):
        return False
    if re.match(r"^[a-z][a-z0-9+.\-]*://", text, re.I):     # https://, ftp://
        return True
    if re.match(r"^[a-z][a-z0-9+.\-]*:[^/\s]", text, re.I):  # magnet:, ytsearch:
        return True
    return "." in text.split("/")[0]                        # bare host/path


def _web_dir() -> Path:
    """Location of the bundled web UI (differs in PyInstaller-frozen builds)."""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
        for cand in (base / "suravidl_engine" / "web", base / "web"):
            if (cand / "index.html").exists():
                return cand
    return Path(__file__).parent / "web"


from .server import default_cache_dir  # noqa: F401 - moved for lazy boot, re-exported here

_INDEX_HTML_CACHE: dict[tuple[str, str], str] = {}


def _index_template() -> str:
    wdir = _web_dir()
    key = (str(wdir), __version__)
    cached = _INDEX_HTML_CACHE.get(key)
    if cached is None:
        html = (wdir / "index.html").read_text(encoding="utf-8")
        # Stamp the asset URLs with the version: embedded WebViews (Android,
        # pywebview) happily keep old styles.css/app.js cached under the same
        # URL, which showed a v0.13 HTML wearing the v0.11 CSS. A new URL per
        # release makes a stale copy impossible.
        for asset in ("style.css", "app.js", "icon.png"):
            html = html.replace(f"/static/{asset}",
                                f"/static/{asset}?v={__version__}")
        _INDEX_HTML_CACHE[key] = html
        cached = html
    return cached


# one writer at a time on the archive rewrite (read, filter, replace): the
# archive appender is yt-dlp itself, so this locks OUR side of the pen; an
# unlocked concurrent forget would lose entries.
_ARCHIVE_LOCK = threading.Lock()


def create_app(download_dir, auth_token: str | None = None,
               db_path=None, max_concurrent: int = 2,
               update_fn=None, update_check_fn=None,
               update_download_fn=None,
               handoff_probe_fn=None,
               settings_path=None, desktop_actions: dict | None = None,
               page_key: str | None = None, cache_dir=None) -> FastAPI:
    from .settings import Settings
    from .presets import PresetStore, split_patch

    # every embedded start (tests, the phone's service) gets the merged store
    try:
        from . import trust

        trust.install()
    except Exception:  # noqa: BLE001
        pass
    app = FastAPI(title="suravidl engine")
    app.add_middleware(
        CORSMiddleware,
        # both extension families talk to the engine: Chrome MV3 sends
        # `chrome-extension://<id>`, the Firefox build `moz-extension://<uuid>`
        # (the v0.21.2 audit found the Firefox origin getting a 400 preflight;
        # the uuid alphabet is Firefox's to choose, so match the shape — a
        # page cannot forge a moz-extension:// origin anyway. v0.39.2)
        allow_origin_regex=r"^(chrome-extension://[a-p]{32}|moz-extension://[0-9a-zA-Z-]{6,64})$",
        allow_credentials=False,
        # DELETE is a real method here: `DELETE /presets/{name}`
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    # outermost on purpose (added last): refuse an oversized body before it
    # is buffered anywhere at all
    app.add_middleware(BodyLimitMiddleware)
    app.add_exception_handler(
        PayloadTooLarge,
        lambda request, exc: JSONResponse(
            {"detail": "request body too large"}, status_code=413))
    # The last line of defense (added last: outermost): any unhandled
    # exception answers with its own name and message as JSON instead of a
    # bare FastAPI 500. The UI can only render a bare 500 as the string
    # "500", which told the owner nothing ("could not delete: 500", twice,
    # 2026-10-08, and no traceback anywhere). The full traceback goes to
    # the engine's log buffer (Settings -> View log), through the same
    # channel yt-dlp's lines use.
    @app.middleware("http")
    async def _unhandled_errors_are_honest(request, call_next):
        try:
            return await call_next(request)
        except Exception as e:  # noqa: BLE001 - the last line of defense
            import traceback

            from . import logcap

            logcap.logger().error(
                f"engine error on {request.method} {request.url.path}: "
                f"{type(e).__name__}: {e}\n{traceback.format_exc()}")
            return JSONResponse(
                {"detail": f"engine error ({type(e).__name__}): {e}"},
                status_code=500)
    if settings_path is None and db_path:
        settings_path = Path(db_path).parent / "settings.json"
    settings = Settings(path=settings_path, default_download_dir=download_dir,
                        default_max_concurrent=max_concurrent)
    archive_path = (Path(db_path).parent / "archive.txt") if db_path else None
    # The engine's cache directory. Never created here: yt-dlp makes it when
    # it first caches something, and a test run must not leave a
    # ~/.cache/suravidl behind just by building an app.
    cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
    presets = PresetStore(
        (Path(settings_path).parent / "presets.json") if settings_path else None)

    def _download_opts(dl_dir, raw_args=None, overrides=None):
        from .download_opts import build_download_opts

        effective = settings.get()
        if overrides:
            # a per-download ("this download only") or preset-supplied patch
            # wins over the saved settings for this job alone
            effective = {**effective, **overrides}
        return build_download_opts(effective, dl_dir,
                                   archive_path=archive_path,
                                   raw_args=raw_args,
                                   cache_dir=cache_dir)

    manager = JobManager(
        download_dir=settings.get()["download_dir"],
        db_path=db_path,
        max_concurrent=settings.get()["max_concurrent"],
        auto_resume=settings.get()["auto_resume"],
        cookie_session=lambda: cookie_session(settings.get()),
        download_opts=_download_opts,
        skip_duplicates=settings.get()["skip_duplicates"],
    )
    from .boot_trace import mark as _boot_mark

    _boot_mark("jobs_init_done")
    _boot_flags = {"index": False, "version": False, "jobs": False}
    # the watch list (v0.46.2 "the follower"): its store lives beside the
    # jobs database and the checker runs on the engine's own lifetime —
    # on Android that is the app's lifetime, and the panel says so
    from .follows import FollowChecker, FollowStore, check_one, flat_entries

    follows_path = (Path(db_path).with_name("follows.db") if db_path
                    else ":memory:")
    follows_store = FollowStore(follows_path)

    def _follow_fetch(url: str):
        return flat_entries(url, settings.get())

    def _follow_queue(entry: dict, follow: dict):
        if manager.library_copy(entry["id"]) is not None:
            return None                # already had this one: never re-grab
        job = manager.create(entry["url"], preset=follow.get("preset"),
                             video_id=entry["id"], follow_id=follow["id"])
        return job["id"]

    follow_checker = FollowChecker(follows_store, _follow_fetch, _follow_queue)
    follow_checker.start()

    acts = desktop_actions or {}

    def remember_site_quality(url: str, fmt: str | None) -> None:
        """A quality pick is also a preference for that site (M20).

        Memory is a nicety: a broken settings file must never fail a download,
        so write failures are swallowed and the offer simply stays as it was.
        """
        try:
            cur = settings.get().get("site_quality") or {}
            memory = site_memory.record(cur, url, fmt)
            if memory is not None and (memory != cur or list(memory) != list(cur)):
                settings.update({"site_quality": memory})
        except (ValueError, OSError):
            pass

    if acts.get("reveal"):
        def _maybe_reveal(job):
            if settings.get()["open_dir_on_complete"] and job.get("filepath"):
                acts["reveal"](job["filepath"])

        manager.on_complete = _maybe_reveal

    def require_auth(
        creds: HTTPAuthorizationCredentials | None = Security(HTTPBearer(auto_error=False)),
    ):
        if auth_token and (creds is None or not secrets.compare_digest(
                creds.credentials, auth_token)):
            raise HTTPException(status_code=401, detail="unauthorized")
        return manager

    @app.get("/health")
    def health():
        # v0.46.10 audit A/F10: this route is deliberately unauthenticated
        # (the extension and the shells use it for engine discovery) — it
        # must not hand the host's folder layout to every local socket.
        # The UI learns the folder from /settings, which needs the token.
        #
        # It DOES say what this engine can do, and which extension it needs
        # (unreleased): a store build and a desktop build update on different
        # clocks, and "silently older half" was the source of three separate
        # support rounds.
        return {"ok": True, "version": __version__, "api": API_LEVEL,
                "min_extension": MIN_EXTENSION, "features": FEATURES,
                "disk": manager.disk_status()}

    MATCH_MAX = 25
    MATCH_URL_MAX = 2048

    @app.post("/match")
    def match_urls(body: dict | None = None):
        """Return the yt-dlp extractor name for each URL (offline, no auth)."""
        if not isinstance(body, dict) or not isinstance(body.get("urls"), list):
            raise HTTPException(
                status_code=400,
                detail="send a JSON object with a 'urls' list")
        urls = body["urls"]
        if len(urls) > MATCH_MAX:
            raise HTTPException(
                status_code=400,
                detail=f"too many URLs ({len(urls)}); send at most {MATCH_MAX}")
        for idx, u in enumerate(urls):
            if not isinstance(u, str):
                raise HTTPException(
                    status_code=400,
                    detail=f"URL at index {idx} is not a string")
            if len(u) > MATCH_URL_MAX:
                raise HTTPException(
                    status_code=400,
                    detail=f"URL at index {idx} exceeds {MATCH_URL_MAX} characters")
            try:
                scheme = urlsplit(u).scheme.lower()
            except ValueError:
                raise HTTPException(
                    status_code=400,
                    detail=f"URL at index {idx} is not a valid http or https URL") from None
            if scheme not in ("http", "https"):
                raise HTTPException(
                    status_code=400,
                    detail=f"URL at index {idx} must use an http or https scheme")
        from .match import match as match_url

        return {
            "matches": [{"url": u, "extractor": match_url(u)} for u in urls],
        }

    # -- the handshake (unreleased) --------------------------------------
    def _ext_version(request: Request) -> str:
        return (request.headers.get("x-suravidl-extension") or "").strip()

    def _vtuple(text: str) -> tuple:
        parts = [int(x) for x in re.findall(r"\d+", text or "")[:3]]
        return tuple(parts + [0] * (3 - len(parts)))

    def _extension_gate(request: Request) -> None:
        """Refuse an extension older than this engine supports, loudly.

        Silently doing half the job is what turned three bugs into support
        rounds: the old shell does not send the audio track, the new engine
        cannot pair what it never received.
        """
        declared = _ext_version(request)
        if declared and _vtuple(declared) < _vtuple(MIN_EXTENSION):
            raise HTTPException(
                status_code=409,
                detail=(f"this browser extension is too old ({declared}); the "
                        f"app needs {MIN_EXTENSION} or newer — update it where "
                        "you installed it, then reopen the popup"))

    @app.get("/", response_class=HTMLResponse)
    def index(k: str | None = None):
        # The page inlines the API token, and loopback is shared: on Android
        # any other installed app can open a socket to 127.0.0.1:8787. When the
        # shell sets a page key, only a request carrying it gets the page, so
        # the token stops being readable by whoever asks (v0.21.1 audit). The
        # desktop shells keep today's behaviour by not setting one.
        if page_key and k != page_key:
            # v0.46.10 audit B/F1: with the desktop setting a key too, a
            # user can now reach this by opening the bare address — the
            # sentence has to tell them how to get in.
            raise HTTPException(
                status_code=401,
                detail="open suravidl from its app window — the page "
                       "carries the API token, so this address needs the "
                       "key the app opens it with")
        html = _index_template()
        cfg = json.dumps({"token": auth_token or "",
                          "downloadDir": str(manager.download_dir),
                          "theme": settings.get()["theme"],
                          "glass": settings.get()["glass"],
                          "accent": settings.get()["accent"],
                          "language": settings.get()["language"],
                          "version": __version__})
        # < and & are escaped so a download folder containing "</script>" can
        # never close the element it is inlined into (v0.21.1 audit; json.dumps
        # alone escapes quotes only)
        cfg = cfg.replace("<", "\\u003c").replace("&", "\\u0026")
        if not _boot_flags["index"]:
            _boot_flags["index"] = True
            _boot_mark("index_served")
        return HTMLResponse(html.replace('"__CFG__"', cfg))

    @app.middleware("http")
    async def _no_store_ui_assets(request, call_next):
        """Cache version-stamped assets and fonts; keep unversioned fresh."""
        resp = await call_next(request)
        path = request.url.path
        if path.startswith("/static/"):
            if (request.query_params.get("v") == __version__
                    or path.startswith("/static/fonts/")):
                resp.headers["Cache-Control"] = (
                    "public, max-age=31536000, immutable")
            else:
                resp.headers["Cache-Control"] = "no-store"
        return resp

    app.mount("/static", StaticFiles(directory=str(_web_dir())), name="static")

    @app.get("/options")
    def list_options(_mgr: JobManager = Depends(require_auth)):
        """The full yt-dlp option catalogue (generated, never hand-written)."""
        from .options_catalogue import build_catalogue

        catalogue = build_catalogue()
        return JSONResponse({"count": len(catalogue), "options": catalogue})

    @app.get("/version")
    def version(_mgr: JobManager = Depends(require_auth)):
        from . import ytdlp_update

        ytdlp_ver = None
        try:
            ytdlp_ver = ytdlp_update.active_version_fast(db_path)
        except Exception:  # noqa: BLE001 - fall back to importing yt_dlp
            ytdlp_ver = None
        if not ytdlp_ver:
            import yt_dlp.version

            ytdlp_ver = yt_dlp.version.__version__

        try:
            staged = ytdlp_update.pending_version(db_path)
            source = ytdlp_update.active_source(db_path)
            remove_pending = ytdlp_update.removal_pending(db_path)
        except Exception:  # noqa: BLE001 - a hint must never 500 the tab
            staged = source = None
            remove_pending = False
        if not _boot_flags["version"]:
            _boot_flags["version"] = True
            _boot_mark("version_served")
        return {"engine": __version__, "yt_dlp": ytdlp_ver,
                "staged": staged, "source": source,
                "remove_pending": remove_pending}

    @app.post("/ytdlp/remove")
    def ytdlp_remove(_mgr: JobManager = Depends(require_auth)):
        """Delete the downloaded yt-dlp copy (v0.43.1). A staged copy is
        canceled at once; an active one hands back to the bundle on the
        next start. The was_active flag is read BEFORE the delete so the
        UI can word the toast from what was actually running."""
        from . import ytdlp_update

        was_active = ytdlp_update.active_source(db_path) == "downloaded"
        result = ytdlp_update.remove_shadow(db_path)
        return {**result, "was_active": was_active}

    @app.post("/update")
    def update(_mgr: JobManager = Depends(require_auth)):
        from . import updater

        # sync endpoint -> runs in FastAPI's worker thread; pip may take a
        # while, and the wheel path downloads a few MB (v0.43.0)
        if update_fn:
            return update_fn()
        return updater.self_update(db_path=db_path)

    @app.get("/update-check")
    def update_check(_mgr: JobManager = Depends(require_auth)):
        from . import updater

        if update_check_fn:
            return update_check_fn()
        result = updater.check_update(__version__)
        # a frozen build bundles yt-dlp and has no pip: the UI must be able to
        # say so instead of offering an update that cannot run (v0.40.10)
        result["bundled"] = not updater.updates_possible()
        return result

    @app.post("/update/download")
    def update_download(_mgr: JobManager = Depends(require_auth)):
        """Stage this platform's release asset into the engine cache."""
        from . import updater

        if update_download_fn:
            return update_download_fn()
        return updater.start_update_download(__version__)

    @app.get("/update/status")
    def update_status_endpoint(_mgr: JobManager = Depends(require_auth)):
        from . import updater

        return updater.update_status()

    @app.get("/tools/ffmpeg")
    def ffmpeg_status(_mgr: JobManager = Depends(require_auth)):
        """Is there an ffmpeg, where is it, and is one downloading (v0.47.13)."""
        tools = _load_tools()
        if tools is None:
            # the Android build ships no fetcher at all (v0.47.15): answer the
            # row's question honestly instead of failing the import
            return {"platform": "android", "supported": False,
                    "installed": True, "path": "", "size": 0, "version": "",
                    "note": "ffmpeg ships inside the Android app",
                    "download": {"state": "idle", "pct": 0, "error": None}}
        return tools.status()

    @app.post("/tools/ffmpeg")
    def ffmpeg_fetch(_mgr: JobManager = Depends(require_auth)):
        """Download a static ffmpeg into the app's own folder (pinned by sha256)."""
        tools = _load_tools()
        if tools is None:
            raise HTTPException(
                status_code=501, detail="ffmpeg ships inside the Android app")
        if tools.on_android():
            # belt and braces for builds that still carry the module: the APK
            # already ships ffmpeg in nativeLibraryDir; "linux-arm64" here
            # means Android's linux, and a glibc build can never run under
            # bionic (v0.47.14, audit V-04)
            raise HTTPException(
                status_code=501, detail="ffmpeg ships inside the Android app")
        return tools.start_download()

    @app.get("/tools/ffmpeg/check")
    def ffmpeg_check(_mgr: JobManager = Depends(require_auth)):
        """Ask upstream whether a newer ffmpeg is out; say what we can install."""
        tools = _load_tools()
        if tools is None:
            return {"installed": True, "version": "", "pinned": "",
                    "latest": None, "update_available": False,
                    "can_install": False,
                    "error": "ffmpeg ships inside the Android app"}
        return tools.check_update()

    @app.post("/tools/ffmpeg/remove")
    def ffmpeg_remove(_mgr: JobManager = Depends(require_auth)):
        """Delete the app's own copy — a system ffmpeg is never touched."""
        tools = _load_tools()
        if tools is None:
            raise HTTPException(
                status_code=501, detail="ffmpeg ships inside the Android app")
        return tools.remove()

    @app.post("/update/cancel")
    def update_cancel(_mgr: JobManager = Depends(require_auth)):
        """Abort a staged download in flight (the row's Cancel button)."""
        from . import updater

        return updater.cancel_update_download()

    @app.post("/update/apply")
    def update_apply(mgr: JobManager = Depends(require_auth)):
        """Hand the staged file to the desktop shell's applier — the shell
        spawns the installer and shuts the app down. Android has no applier
        here: its UI drives the system installer through the Kotlin bridge."""
        from . import updater

        act = acts.get("apply_update")
        if not act:
            return {"ok": False,
                    "reason": "this build has no installer applier"}
        st = updater.update_status()
        if st.get("status") != "ready" or not st.get("path"):
            return {"ok": False, "reason": "nothing staged yet"}
        # the installer restarts the app, killing in-flight transfers: a
        # live download deserves a clear refusal, not a truncated file
        # (audit finding 8)
        active = [j for j in mgr.list() if j.get("status") in ACTIVE_STATUSES]
        if active:
            return {"ok": False,
                    "reason": f"{len(active)} download(s) still running; "
                              "finish or cancel them before the app restarts"}
        verdict = act(st["path"])
        if verdict is False:
            return {"ok": False, "reason": "the applier refused to run"}
        if isinstance(verdict, str):
            return {"ok": False, "reason": verdict}   # the applier's words
        return {"ok": True, "mode": "desktop"}

    @app.get("/whats-new")
    def whats_new(_mgr: JobManager = Depends(require_auth)):
        """The release notes behind the UI's one-time card after an update."""
        from . import whatsnew

        return whatsnew.payload()

    @app.get("/settings")
    def get_settings(_mgr: JobManager = Depends(require_auth)):
        return settings.get()

    @app.post("/settings")
    def post_settings(body: dict, _mgr: JobManager = Depends(require_auth)):
        if "default_preset" in body:
            name = str(body.get("default_preset") or "").strip()
            if name and presets.get(name) is None:
                raise HTTPException(
                    status_code=400,
                    detail=f"unknown preset: {name!r} (Settings → Presets)")
        try:
            updated = settings.update(body)
        except (ValueError, TypeError) as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if "download_dir" in body:
            manager.set_download_dir(updated["download_dir"])
        if "max_concurrent" in body:
            manager.set_capacity(updated["max_concurrent"])
        if "skip_duplicates" in body:
            manager.set_skip_duplicates(updated["skip_duplicates"])
        return updated

    @app.get("/app/info")
    def app_info(_mgr: JobManager = Depends(require_auth)):
        return {"desktop": bool(acts.get("quit") or acts.get("minimize")),
                "can_minimize": bool(acts.get("minimize")),
                "can_pick_file": bool(acts.get("pick_file")),
                "can_pick_folder": bool(acts.get("pick_folder")),
                "can_open_url": bool(acts.get("open_url"))}

    def _window_action(name: str):
        fn = acts.get(name)
        if not fn:
            raise HTTPException(status_code=501,
                                detail="not running in the desktop app")
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - the window may be gone
            # a dead window is not a server error: say what happened (501,
            # same as an unwired action) instead of a 500 stack trace
            raise HTTPException(
                status_code=501,
                detail=f"the desktop window could not {name}: {e}") from e
        return {"ok": True}

    @app.post("/app/minimize")
    def app_minimize(_mgr: JobManager = Depends(require_auth)):
        return _window_action("minimize")

    @app.post("/app/focus")
    def app_focus(_mgr: JobManager = Depends(require_auth)):
        """Bring the window forward — handoffs arrive while you are browsing."""
        fn = acts.get("focus")
        if not fn:
            raise HTTPException(status_code=501,
                                detail="not running in a desktop app")
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - the shell's window is best-effort
            raise HTTPException(status_code=502,
                                detail=f"could not focus the window: {e}") from e
        return {"ok": True}

    @app.post("/app/quit")
    def app_quit(_mgr: JobManager = Depends(require_auth)):
        return _window_action("quit")

    @app.post("/app/pick-file")
    def app_pick_file(_mgr: JobManager = Depends(require_auth)):
        """Native file picker (desktop app only). Returns {"path": str|None}."""
        fn = acts.get("pick_file")
        if not fn:
            raise HTTPException(status_code=501,
                                detail="file picking is only available in the desktop app")
        try:
            return {"path": fn()}
        except Exception:  # noqa: BLE001 - a cancelled/broken dialog is not an error
            return {"path": None}

    @app.post("/app/pick-folder")
    def app_pick_folder(_mgr: JobManager = Depends(require_auth)):
        """Native folder picker (desktop app only) — the Download folder row."""
        fn = acts.get("pick_folder")
        if not fn:
            raise HTTPException(status_code=501,
                                detail="folder picking is only available in the desktop app")
        try:
            return {"path": fn()}
        except Exception:  # noqa: BLE001 - a cancelled/broken dialog is not an error
            return {"path": None}

    @app.post("/app/reveal-dir")
    def app_reveal_dir(_mgr: JobManager = Depends(require_auth)):
        """Open the download folder in the OS file manager (desktop only).

        Android cannot do this — no file manager may open Android/data — so
        the UI falls back to the folder sheet there (2026-09-27 report:
        "Add the open folder button too, below copy path").
        """
        fn = acts.get("reveal")
        if not fn:
            raise HTTPException(status_code=501,
                                detail="no file manager on this shell")
        try:
            fn(str(manager.download_dir))
        except Exception as e:  # noqa: BLE001 - the shell's dialog is best-effort
            raise HTTPException(
                status_code=501,
                detail=f"the file manager could not be opened: {e}") from e
        return {"ok": True}

    @app.post("/app/open-url")
    def app_open_url(body: OpenUrlRequest,
                     _mgr: JobManager = Depends(require_auth)):
        """Open an https link in the user's real browser (desktop only).

        pywebview windows cannot honour target=_blank, and Android WebViews
        have no tabs — this is the way out of the app shell for links like
        release pages.
        """
        from urllib.parse import urlparse

        url = str(body.url or "").strip()
        if len(url) > 500 or urlparse(url).scheme != "https" \
                or not urlparse(url).hostname:
            raise HTTPException(status_code=400,
                                detail="only https links can be opened")
        fn = acts.get("open_url")
        if not fn:
            raise HTTPException(status_code=501,
                                detail="not running in the desktop app")
        try:
            fn(url)
        except Exception as e:  # noqa: BLE001 - report, don't crash the app
            raise HTTPException(status_code=502,
                                detail=f"could not open the browser: {e}") from e
        return {"opened": url}

    def _probe_with(url: str, headers: dict | None,
                    xor_key: str | None = None) -> dict:
        """ONE probe path for the UI and for browser handoffs (v0.39.0).

        Same option builder either way; the site's remembered quality rides
        along as an offer (M20): the caller marks that chip, the user still
        decides.

        The link-local gate rides here too (v0.43.2): classify judged the
        URL, but /probe and the handoff probe went straight to yt-dlp —
        this is the one seam both of them share.

        Scrambled playlists (v0.47.0 "the veil"): with a captured key the
        tree is decoded behind a loopback server first and the probe reads
        that; None back from maybe_materialize means there was nothing to
        lift, and the URL probes as-is.
        """
        why = blocked_reason(url)
        if why:
            raise ValueError(why)
        hls = maybe_materialize(url, headers=headers, xor_key=xor_key)
        try:
            probe_url = hls.url if hls is not None else url
            with cookie_session(settings.get()) as cookie_opts:
                info = probe(probe_url, extra_headers=headers,
                             cookie_opts=cookie_opts,
                             extra_opts=probe_extra_opts(settings.get()))
        finally:
            if hls is not None:
                hls.stop()
        site = site_memory.host_of(url)
        if site:
            info["site"] = site
            info["site_quality"] = site_memory.clean(
                settings.get().get("site_quality") or {}).get(site)
        if info.get("formats"):
            from .download_opts import quality_estimates
            # v0.40.5: what each quality pick weighs — the engine owns the
            # sum so every shell shows the same numbers
            info["quality_estimates"] = quality_estimates(info["formats"])
        return scrub_secrets(info)   # a shell reads this; captures stay home

    # Browser handoffs (v0.39.0): the extension's find becomes a probe here,
    # with the captured request headers, held until a window picks it up.
    handoffs = HandoffStore(probe_fn=handoff_probe_fn or _probe_with)

    @app.post("/probe")
    def probe_endpoint(body: ProbeRequest, mgr: JobManager = Depends(require_auth)):
        try:
            return _probe_with(body.url, body.headers, body.xor_key)
        except Exception as e:  # noqa: BLE001 - error goes to the client
            # one explanation for every shell: the engine owns the "this looks
            # like a sign-in wall" judgement, the UI does not guess
            raise HTTPException(status_code=400,
                                detail=(unsupported_error(str(e))
                                        or explain_download_error(str(e))
                                        or str(e))) from e

    @app.post("/classify")
    def classify_endpoint(body: ClassifyRequest,
                          mgr: JobManager = Depends(require_auth)):
        """What is this URL? A sniffer asks before it shows anything."""
        try:
            return classify(body.url, headers=body.headers)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.get("/sniff/patterns")
    def sniff_patterns(mgr: JobManager = Depends(require_auth)):
        """The one media-pattern list: shells prefilter, the engine decides."""
        return patterns()

    @app.post("/sniff/rank")
    def sniff_rank(body: RankRequest, mgr: JobManager = Depends(require_auth)):
        """Which of these finds is worth showing? (manifest over fragments)

        Every shell asks the same question, so the answer lives here: fragments
        whose playlist was among the finds are hidden, with a reason, and
        nothing else is touched.
        """
        return rank(body.urls[:200])

    @app.post("/sniff/shape")
    def sniff_shape(body: ShapeRequest, mgr: JobManager = Depends(require_auth)):
        from .classify import manifest_shape
        return manifest_shape(body.urls[:50], headers=body.headers or None,
                              xor_key=body.xor_key)

    @app.post("/handoff")
    def create_handoff(body: HandoffRequest, request: Request,
                       _mgr: JobManager = Depends(require_auth)):
        """The extension hands over a find; the probe runs here, engine-side."""
        _extension_gate(request)
        url = str(body.url or "").strip()
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400,
                                detail="only http(s) links can be handed over")
        why = blocked_reason(url)
        if why:
            raise HTTPException(status_code=400, detail=why)
        item = handoffs.add(url, urls=body.urls,
                            headers=body.headers, tab_url=body.tab_url,
                            xor_key=body.xor_key)
        return {"ok": True, "id": item["id"], "status": item["status"]}

    @app.get("/handoff")
    def list_handoffs(_mgr: JobManager = Depends(require_auth)):
        """What a window should pick up — never the captured headers."""
        return {"items": handoffs.list()}

    @app.post("/handoff/ack")
    def ack_handoff(body: HandoffAckRequest,
                    _mgr: JobManager = Depends(require_auth)):
        return {"ok": handoffs.ack(str(body.id or ""))}

    @app.post("/auth/check")
    def auth_check(body: AuthCheckRequest, mgr: JobManager = Depends(require_auth)):
        """Test cookies: is anything configured, and does it actually work?

        With a URL the answer is proven by a real extraction; without one only
        the cookies file itself can be read (values never leave the engine).
        The cookie fields ride as transient overrides — the test must check
        the form on screen without committing it (v0.44.x audit).
        """
        s = settings.get()          # already a copy — safe to overlay
        if body.cookies_file is not None:
            s["cookies_file"] = body.cookies_file.strip()
        if body.cookies_from_browser is not None:
            s["cookies_from_browser"] = body.cookies_from_browser.strip()
        return check_auth(s, (body.url or "").strip() or None)

    def _queue_one(body: JobRequest, mgr: JobManager) -> dict:
        """Validate and queue one job — the shared heart of /jobs and /jobs/batch.

        Both paths must enforce the identical rules (raw-args gate, preset
        expansion, override whitelist): a batch endpoint that skips them is a
        way around the gate.
        """
        s = settings.get()
        raw = body.raw_args
        if raw is not None and not s["raw_args_enabled"]:
            raise HTTPException(
                status_code=400,
                detail="raw yt-dlp arguments are disabled in Settings → Advanced")
        if raw is None and s["raw_args_enabled"]:
            # snapshot the global arguments onto the job so retry/resume
            # re-run exactly what ran the first time
            raw = s["raw_args"] or None
        preset = body.preset
        overrides = body.overrides or None
        # v0.36.0: the DEFAULT preset (a Settings → Presets choice) is the
        # baseline of every job that does not name its own: its options sit
        # UNDER whatever the job itself says, and its format intent yields to
        # an explicit pick — a per-job preset's intent, or a format chip —
        # while the rest of its bundle keeps riding.
        d_intent = None
        d_patch: dict = {}
        d_name = str(s.get("default_preset") or "").strip()
        if d_name:
            d_entry = presets.get(d_name)
            if d_entry is not None:
                # a preset deleted since cannot brick downloads: it just
                # quietly stops riding (the Settings UI shows it as gone)
                d_intent, d_patch = split_patch(d_entry["patch"])
        overrides = {**d_patch, **(overrides or {})} or None
        if preset:
            entry = presets.get(preset)
            if entry is None:
                raise HTTPException(
                    status_code=400,
                    detail=f"unknown preset: {preset!r}")
            # v0.29.0: built-in and user presets expand the same way — an
            # intent preset is {"preset": name}, a bundle carries its options,
            # and both become (intent, per-job patch). Before this, a built-in
            # that was not a bare intent would have died as an unknown preset.
            intent, patch = split_patch(entry["patch"])
            preset = intent
            overrides = {**(overrides or {}), **patch} or None
        elif d_intent and not body.fmt:
            preset = d_intent
        headers = body.headers
        xor_key = body.xor_key
        page_url = body.page_url
        if body.handoff_id:
            # a browser handoff's captured headers (cookies included) ride on
            # the job without ever passing through the UI (v0.39.0) — and so
            # does its decode key, when the sniffer captured one (v0.47.0)
            held = handoffs.headers_for(body.handoff_id)
            if held:
                headers = {**held, **(headers or {})}
            if not xor_key:
                xor_key = handoffs.xor_key_for(body.handoff_id)
            page_url = page_url or handoffs.tab_url_for(body.handoff_id)
        job = mgr.create(body.url, fmt=body.fmt,
                         extra_headers=headers,
                         xor_key=xor_key,
                         preset=preset,
                         playlist_items=body.playlist_items,
                         raw_args=raw,
                         overrides=overrides,
                         live=body.live,
                         audio_url=body.audio_url,
                         page_url=page_url)
        remember_site_quality(body.url, body.fmt)
        return redact_job(job)

    @app.post("/jobs")
    def create_job(body: JobRequest, request: Request,
                   mgr: JobManager = Depends(require_auth)):
        _extension_gate(request)
        try:
            return _queue_one(body, mgr)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/jobs/batch")
    def create_jobs(body: BatchJobRequest, request: Request,
                    mgr: JobManager = Depends(require_auth)):
        """Queue several links at once (the v0.22 feature review's #5).

        One bad link must not cost the user the good ones: each is queued on
        its own and the refusals come back in `skipped`, with the reason.
        """
        _extension_gate(request)
        urls = [str(u or "").strip() for u in body.urls]
        urls = [u for u in urls if u]
        if not urls:
            raise HTTPException(status_code=400,
                                detail="no links found in that paste")
        if len(urls) > BATCH_MAX:
            raise HTTPException(
                status_code=400,
                detail=f"at most {BATCH_MAX} links at a time "
                       f"(you sent {len(urls)})")
        # Body-level refusals fail the whole batch: they are about the request,
        # not about one link — and POST /jobs answers them the same way. Only
        # per-link problems become `skipped` entries.
        s = settings.get()
        if body.raw_args is not None and not s["raw_args_enabled"]:
            raise HTTPException(
                status_code=400,
                detail="raw yt-dlp arguments are disabled in Settings → Advanced")
        if body.preset and presets.get(body.preset) is None:
            raise HTTPException(
                status_code=400, detail=f"unknown preset: {body.preset!r}")
        created: list[dict] = []
        skipped: list[dict] = []
        for url in urls:
            if not _looks_like_url(url):
                skipped.append({"url": url[:200],
                                "error": "not a link — expecting something "
                                         "like https://…"})
                continue
            try:
                hdrs = (body.headers_by_url or {}).get(url) or body.headers
                created.append(_queue_one(
                    JobRequest(url=url, fmt=body.fmt, headers=hdrs,
                               preset=body.preset,
                               playlist_items=body.playlist_items,
                               raw_args=body.raw_args, overrides=body.overrides,
                               xor_key=body.xor_key,
                               page_url=body.page_url),
                    mgr))
            except (ValueError, HTTPException) as e:
                detail = e.detail if isinstance(e, HTTPException) else str(e)
                skipped.append({"url": url[:200], "error": str(detail)})
        return {"jobs": created, "skipped": skipped}

    @app.get("/presets")
    def list_presets(_mgr: JobManager = Depends(require_auth)):
        # defaults + the per-job key list ride along so the UI can offer
        # "save the settings that differ from the defaults as a preset"
        from .download_opts import QUALITY_PRESETS
        from .settings import DEFAULTS, PER_JOB_KEYS

        return {"presets": presets.list(),
                "per_job_keys": list(PER_JOB_KEYS),
                "qualities": list(QUALITY_PRESETS),
                "defaults": {k: DEFAULTS[k] for k in PER_JOB_KEYS}}

    @app.post("/presets")
    def save_preset(body: dict, _mgr: JobManager = Depends(require_auth)):
        try:
            return presets.save(body.get("name", ""), body.get("patch") or {})
        except (ValueError, TypeError) as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.delete("/presets/{name}")
    def delete_preset(name: str, _mgr: JobManager = Depends(require_auth)):
        try:
            if not presets.delete(name):
                raise HTTPException(status_code=404,
                                    detail=f"no such preset: {name!r}")
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True}

    def _dir_stats(root: Path) -> tuple[int, int]:
        """(files, bytes) under a root; a file that vanished mid-walk is just
        not counted."""
        count = total = 0
        for entry, _ in _scandir_files(root):
            try:
                total += entry.stat(follow_symlinks=False).st_size
                count += 1
            except OSError:
                pass
        return count, total

    def _wipe_dir(root: Path) -> tuple[int, int]:
        """Delete every file under `root` (deepest first) and the directories
        they leave empty. Returns (files, bytes); the root itself stays."""
        deleted = freed = 0
        if not root.exists():
            return deleted, freed
        try:
            entries = sorted(root.rglob("*"), key=lambda q: len(q.parts),
                             reverse=True)
        except OSError:
            return deleted, freed
        for p in entries:
            if p.is_file():
                try:
                    freed += p.stat().st_size
                    p.unlink()
                    deleted += 1
                except OSError:
                    pass
            elif p.is_dir():
                try:
                    p.rmdir()
                except OSError:
                    pass
        return deleted, freed

    def _cache_owns_downloads() -> bool:
        """True when the cache root contains (or equals) the download folder.

        The dangerous direction of overlap: wiping such a root would sweep
        the user's downloads as if they were cache. That is a config mistake,
        so the cache sweep stands down — the folder sweep owns those files."""
        try:
            c = Path(cache_dir).resolve()
            d = Path(manager.download_dir).resolve()
        except OSError:
            return True          # cannot tell: do not touch the cache
        return d == c or d.is_relative_to(c)

    @app.get("/files/summary")
    def files_summary(_mgr: JobManager = Depends(require_auth)):
        """How much lives in the download folder and in the app cache (the UI
        shows both before a wipe)."""
        files, total = _dir_stats(Path(manager.download_dir))
        cache_files, cache_total = _dir_stats(Path(cache_dir))
        return {"dir": str(manager.download_dir), "files": files, "bytes": total,
                "cache_dir": str(cache_dir), "cache_files": cache_files,
                "cache_bytes": cache_total}

    def _archive_lines() -> list[str]:
        if not archive_path or not Path(archive_path).exists():
            return []
        try:
            text = Path(archive_path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        return [ln.strip() for ln in text.splitlines() if ln.strip()]

    @app.get("/archive")
    def get_archive(_mgr: JobManager = Depends(require_auth)):
        """What the download archive remembers (the v0.22 review's #7).

        It used to be a black box: once a video was in it, that video could
        never be downloaded again — not even after deleting the file. The
        list is bounded because an archive can hold tens of thousands of
        lines while the UI shows a page of them.
        """
        lines = _archive_lines()
        return {"path": str(archive_path) if archive_path else None,
                "count": len(lines), "entries": lines[-200:]}

    @app.get("/diagnostics")
    def get_diagnostics(request: Request, mgr: JobManager = Depends(require_auth)):
        """The one-paste bug report (v0.46.0): versions, the ffmpeg probe
        summary, redacted settings, the log tail, a jobs summary.

        Redaction happens engine-side (diagnostics.build_payload) — the UI
        never holds the secrets, so it cannot leak them. The handshake fields
        are added here: which extension asked, and which one this engine
        expects (unreleased) — the mismatch is the first thing a report shows.
        """
        from . import diagnostics, logcap

        payload = diagnostics.build_payload(
            settings=settings.get(), logs=logcap.lines(), jobs=mgr.list())
        payload.update({"api": API_LEVEL, "min_extension": MIN_EXTENSION,
                        "extension": _ext_version(request) or None})
        return payload

    @app.get("/logs")
    def get_logs(_mgr: JobManager = Depends(require_auth)):
        """The last lines yt-dlp said — the detail behind the verbose switch.

        Bounded and in-memory (see logcap): it dies with the process, and the
        engine's own token is the wall, like every other endpoint.
        """
        from . import logcap

        return {"lines": logcap.lines(), "verbose": bool(settings.get()["verbose"])}

    @app.post("/archive/forget")
    def forget_archive(body: ArchiveForgetRequest,
                       _mgr: JobManager = Depends(require_auth)):
        """Forget one archived entry so that video can be downloaded again."""
        entry = (body.entry or "").strip()
        if not entry:
            raise HTTPException(status_code=400, detail="nothing to forget")
        if not archive_path or not Path(archive_path).exists():
            raise HTTPException(status_code=404, detail="no archive yet")
        with _ARCHIVE_LOCK:                 # read → filter → replace, one pen
            lines = _archive_lines()
            kept = [ln for ln in lines if ln != entry]
            removed = len(lines) - len(kept)
            if not removed:
                raise HTTPException(status_code=404,
                                    detail="that entry is not in the archive")
            path = Path(archive_path)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text("\n".join(kept) + "\n", encoding="utf-8")
            os.replace(tmp, path)
        return {"removed": removed}

    @app.post("/files/clear")
    def files_clear(body: FilesClearRequest | None = None,
                    mgr: JobManager = Depends(require_auth)):
        """Delete every downloaded file (sidecars included).

        This exists because on Android the download folder is app-private —
        a file manager cannot open Android/data, so the app has to offer the
        cleanup itself. Completed job rows go with their files; errored jobs
        stay so they can be retried.

        Destructive enough to need the word, not just a button: the UI already
        asks, and this makes the engine refuse a stray call too (the v0.21.1
        audit found a bare POST wiped the folder).

        Since v0.29.0 this does exactly what it says and no more: the app
        cache has its own endpoint (/cache/clear) and its own button — the
        v0.24.9 bundling made "delete" quietly do two things.
        """
        if (body.confirm if body else "") != "delete":
            raise HTTPException(
                status_code=400,
                detail='this deletes every downloaded file — send '
                       '{"confirm": "delete"} to proceed')
        active = [j for j in mgr.list()
                  if j["status"] in ("queued", "downloading", "merging")]
        if active:
            # unlinking a `.part` under a live worker makes yt-dlp die on the
            # final rename, and the download is lost for nothing (v0.21.2)
            raise HTTPException(
                status_code=409,
                detail=f"{len(active)} download(s) still running — "
                       "cancel them before clearing the folder")
        # v0.46.10 audit A/F12: a paused or cancelled row can still have its
        # worker mid-unwind — the status already flipped but the thread is
        # writing its last `.part` bytes. Wait for the pool to go quiet
        # (the same bounded wait delete_job uses) before unlinking.
        deadline = time.monotonic() + 15
        while mgr._running:                       # noqa: SLF001
            if time.monotonic() > deadline:
                raise HTTPException(
                    status_code=409,
                    detail="a download just stopped and is still winding "
                           "down — try again in a moment")
            time.sleep(0.2)
        d = Path(manager.download_dir)
        deleted, freed = _wipe_dir(d)
        pruned = mgr.clear_completed()
        return {"deleted": deleted, "freed_bytes": freed,
                "cleared_jobs": pruned, "dir": str(d)}

    @app.post("/cache/clear")
    def cache_clear(body: FilesClearRequest | None = None,
                    _mgr: JobManager = Depends(require_auth)):
        """Free only the app cache — yt-dlp's player/signature data (v0.29.0).

        Nothing here is a download: yt-dlp re-fetches what it needs, so this
        is safe to run any time (and unlike /files/clear it never refuses for
        a running job — nothing it deletes can be a `.part` or a finished
        file). The one thing it will not do is run on a config mistake: a
        cache root that contains the download folder stands down, because
        wiping it would sweep the user's downloads as if they were cache.
        """
        if (body.confirm if body else "") != "delete":
            raise HTTPException(
                status_code=400,
                detail='this clears the app cache — send '
                       '{"confirm": "delete"} to proceed')
        if _cache_owns_downloads():
            return {"deleted": 0, "freed_bytes": 0, "dir": str(cache_dir),
                    "stood_down": True}
        deleted, freed = _wipe_dir(Path(cache_dir))
        return {"deleted": deleted, "freed_bytes": freed, "dir": str(cache_dir),
                "stood_down": False}

    @app.get("/jobs")
    def list_jobs(mgr: JobManager = Depends(require_auth)):
        if not _boot_flags["jobs"]:
            _boot_flags["jobs"] = True
            _boot_mark("jobs_first_served")
        # bypass fastapi's recursive jsonable_encoder: every field on a
        # redacted job is already a JSON primitive
        return JSONResponse({"jobs": [redact_job(j) for j in mgr.list()]})

    @app.post("/jobs/forget")
    def forget_completed(body: JobsForgetRequest | None = None,
                         mgr: JobManager = Depends(require_auth)):
        """Clear the history and keep the files (v0.47.7).

        The bulk wipe (/files/clear) takes the rows AND the downloads; this
        one takes the rows only — the files stay where they are, which on
        the desktop is a folder the user can open and on the phone is not
        (hence the button lives in the desktop UI). History is not
        recoverable, so it still asks for the word.
        """
        if (body.confirm if body else "") != "forget":
            raise HTTPException(
                status_code=400,
                detail='this clears the download history — send '
                       '{"confirm": "forget"} to proceed')
        return {"cleared_jobs": mgr.clear_completed()}

    @app.post("/jobs/{job_id}/rename")
    def rename_job_endpoint(job_id: str, body: JobRenameRequest,
                            mgr: JobManager = Depends(require_auth)):
        """The pencil: rename a finished download and its sidecars."""
        try:
            return mgr.rename_job(job_id, body.name)
        except KeyError:
            raise HTTPException(status_code=404, detail="job not found") from None
        except (ValueError, PermissionError) as e:
            raise HTTPException(status_code=409, detail=str(e)) from None
        except OSError as e:
            raise HTTPException(
                status_code=409,
                detail=f"could not rename: {e}") from None

    @app.get("/jobs/{job_id}")
    def get_job(job_id: str, mgr: JobManager = Depends(require_auth)):
        try:
            return redact_job(mgr.get(job_id))
        except KeyError:
            raise HTTPException(status_code=404, detail="job not found") from None

    @app.post("/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, mgr: JobManager = Depends(require_auth)):
        try:
            return redact_job(mgr.cancel(job_id))
        except KeyError:
            raise HTTPException(status_code=404, detail="job not found") from None
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e)) from None

    @app.post("/jobs/{job_id}/pause")
    def pause_job(job_id: str, mgr: JobManager = Depends(require_auth)):
        """Stop a job and keep its partial file (v0.22.0 review #6)."""
        try:
            return redact_job(mgr.pause(job_id))
        except KeyError:
            raise HTTPException(status_code=404, detail="job not found") from None
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e)) from None

    @app.post("/jobs/{job_id}/resume")
    def resume_job(job_id: str, mgr: JobManager = Depends(require_auth)):
        try:
            return redact_job(mgr.resume(job_id))
        except KeyError:
            raise HTTPException(status_code=404, detail="job not found") from None
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e)) from None

    @app.post("/jobs/{job_id}/retry")
    def retry_job(job_id: str, body: RetryRequest | None = None,
                  mgr: JobManager = Depends(require_auth)):
        """Retry a failed job — optionally with edits (v0.22.0 review #11).

        A 403 or a missing format will fail the same way every time, so the
        body may carry {fmt, preset, overrides, raw_args} for the new attempt;
        anything it leaves out is reused from the original job.
        """
        patch = None
        if body is not None:
            raw = body.raw_args
            if raw is not None and not settings.get()["raw_args_enabled"]:
                raise HTTPException(
                    status_code=400,
                    detail="raw yt-dlp arguments are disabled in Settings → Advanced")
            if body.fmt and body.preset:
                raise HTTPException(
                    status_code=400,
                    detail="pass either 'preset' or 'fmt', not both")
            patch = {"fmt": body.fmt, "preset": body.preset,
                     "overrides": body.overrides, "raw_args": raw}
            patch = {k: v for k, v in patch.items() if v is not None}
            if "preset" in patch:
                # expand exactly like /jobs does: a preset is a named patch,
                # not a name to hand `create` raw. Before this, a bundle or
                # saved preset died as "unknown preset" and a preset->format
                # edit tripped create's "not both" refusal (v0.32.1 audit).
                try:
                    entry = presets.get(patch["preset"])
                except ValueError as e:
                    raise HTTPException(status_code=400, detail=str(e)) from None
                if entry is None:
                    raise HTTPException(
                        status_code=400,
                        detail=f"unknown preset: {patch['preset']!r}")
                intent, extra = split_patch(entry["patch"])
                patch["preset"] = intent
                merged = {**(body.overrides or {}), **extra}
                patch["overrides"] = merged or None
        try:
            return redact_job(mgr.retry(job_id, patch))
        except KeyError:
            raise HTTPException(status_code=404, detail="job not found") from None
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e)) from None

    @app.post("/jobs/{job_id}/reveal")
    def reveal_job(job_id: str, mgr: JobManager = Depends(require_auth)):
        try:
            job = mgr.get(job_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="job not found") from None
        if not job.get("filepath"):
            raise HTTPException(status_code=409,
                                detail="this job has no file yet")
        if not acts.get("reveal"):
            raise HTTPException(status_code=501,
                                detail="not running in the desktop app")
        acts["reveal"](job["filepath"])
        return {"ok": True}

    def require_auth_media(
        token: str | None = None,
        creds: HTTPAuthorizationCredentials | None = Security(
            HTTPBearer(auto_error=False)),
    ):
        """Auth for the endpoint an HTML media element has to reach.

        `<video src=…>` cannot send an Authorization header, so the stream
        route also accepts the token as a query parameter: the same token the
        page already holds, over loopback, for the user's own file. Everything
        else keeps the header-only rule.
        """
        supplied = token or (creds.credentials if creds else "")
        if auth_token and (not supplied
                           or not secrets.compare_digest(supplied, auth_token)):
            raise HTTPException(status_code=401, detail="unauthorized")
        return manager

    @app.get("/files/list")
    def files_list(_mgr: JobManager = Depends(require_auth)):
        """What "open folder" shows: the folder's own files, newest first.

        A file manager can open Downloads on desktop; nothing can open
        Android/data on Android 11+, so the app lists the folder itself
        (2026-09-27 report: "Add the open folder button too").
        """
        root = Path(manager.download_dir)
        return {"dir": str(root), **_file_entries(root)}

    @app.get("/files/stream")
    def files_stream(request: Request, path: str = "",
                     mgr: JobManager = Depends(require_auth_media)):
        """Play one file from the download folder (the folder sheet's Play).

        The path is relative to the folder and must resolve inside it — the
        same guard the delete path uses, so neither the sheet nor a crafted
        URL becomes a way to read host files.
        """
        rel = (path or "").strip()
        if not rel or rel.startswith("/") or ".." in Path(rel).parts:
            raise HTTPException(status_code=404, detail="no such file")
        target = Path(manager.download_dir) / rel
        try:
            mgr._require_inside(target, None)       # noqa: SLF001
        except PermissionError:
            raise HTTPException(
                status_code=403,
                detail="that file is outside the download folder") from None
        if not target.is_file():
            raise HTTPException(status_code=404, detail="no such file")
        return _stream_file(target, request)

    @app.get("/jobs/{job_id}/stream")
    def stream_job(request: Request, job_id: str, name: str | None = None,
                   mgr: JobManager = Depends(require_auth_media)):
        """Play a finished download in the page (the v0.22 review's #10).

        `name` plays one entry of a playlist row by basename — the list the
        job recorded is the whitelist, so the parameter can never reach any
        other file (2026-09-27 report: playlist rows had no Play at all).
        """
        try:
            job = mgr.get(job_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="job not found") from None
        if job["status"] != "completed":
            raise HTTPException(status_code=409,
                                detail="this download is not finished")
        raw = job.get("filepath")
        path = Path(str(raw)) if raw else None
        if name:
            if "/" in name or "\\" in name or name.strip() in ("", ".", ".."):
                raise HTTPException(status_code=404, detail="no such file")
            match = next((str(f) for f in (job.get("files") or [])
                          if Path(str(f)).name == name), None)
            if not match:
                raise HTTPException(
                    status_code=404,
                    detail="no such file in this download") from None
            path = Path(match)
        if not path or path.is_dir() or not path.is_file():
            raise HTTPException(status_code=404,
                                detail="no playable file for this job")
        try:
            # the same guard the delete path uses: a job row is not a licence
            # to read arbitrary host files
            mgr._require_inside(path, job)          # noqa: SLF001
        except PermissionError:
            raise HTTPException(
                status_code=403,
                detail="that file is outside the download folder") from None
        return _stream_file(path, request)

    @app.post("/jobs/{job_id}/delete")
    def delete_job_endpoint(job_id: str, mgr: JobManager = Depends(require_auth)):
        """The trash button: delete one download's file(s) and forget its row."""
        try:
            return mgr.delete_job(job_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="job not found") from None
        except (ValueError, PermissionError) as e:
            raise HTTPException(status_code=409, detail=str(e)) from None
        except OSError as e:
            # a file operation on the storage layer: actionable, not a 500
            raise HTTPException(
                status_code=409,
                detail=f"could not delete: {e}") from None
        except Exception as e:  # noqa: BLE001 - never a bare 500 with no cause
            # anything unforeseen still answers with a cause the UI can
            # show; "could not delete: 500" told the owner nothing
            # (2026-10-08)
            raise HTTPException(
                status_code=409,
                detail=f"could not delete: {type(e).__name__}: {e}") from None

    # -- the watch list (v0.46.2 "the follower") ---------------------------
    class FollowRequest(BaseModel):
        url: str
        cadence_hours: float | None = None
        preset: str | None = None
        auto_queue: bool | None = None

    class CutRequest(BaseModel):
        """The player's marks: two clock readings ('1:23' / '0:12:34')."""
        start: str = ""
        end: str = ""

    @app.post("/jobs/{job_id}/cut")
    def cut_job(job_id: str, body: CutRequest,
                mgr: JobManager = Depends(require_auth)):
        """Trim a filed take locally (v0.46.9 "the cut").

        The player's marks produce a real file: ffmpeg copies the range
        out of the file already on disk — no network, no second
        download. A stream copy snaps to the nearest keyframes; the
        take's note says so. The result files as its own completed take.
        """
        from .cut import clip_label, cut_file, parse_time

        try:
            job = mgr.get(job_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="job not found") from None
        raw = job.get("filepath")
        if not raw:
            raise HTTPException(status_code=409,
                                detail="this take has no file to cut")
        src = Path(str(raw))
        try:
            # the job's own folder, not just today's: a take downloaded
            # before a Settings folder change must stay playable, deletable
            # and cuttable (stream/delete already pass the job — v0.46.10
            # audit A/F3 caught the cut refusing them with a 403)
            mgr._require_inside(src, job)        # noqa: SLF001
        except PermissionError:
            raise HTTPException(
                status_code=403,
                detail="that file is outside the download folder") from None
        if not src.is_file():
            raise HTTPException(status_code=404, detail="the file is gone")
        start = parse_time(body.start)
        end = parse_time(body.end)
        if start is None or end is None:
            raise HTTPException(
                status_code=400,
                detail="the marks must look like 1:23 or 0:12:34")
        if end <= start:
            raise HTTPException(status_code=400,
                                detail="the out must come after the in")
        out_dir = Path(job.get("download_dir") or mgr.download_dir)
        try:
            # the output folder gets the same wall as the source (v0.46.10
            # audit A/F8): a corrupted row must never aim ffmpeg outside
            mgr._require_inside(out_dir, job)   # noqa: SLF001
            out = cut_file(src, start, end, out_dir)
        except RuntimeError as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        take = mgr.add_take(
            title=f"{(job.get('title') or src.stem)} — clip "
                  f"{clip_label(start, end)}",
            url=job.get("url") or str(src),
            filepath=str(out),
            download_dir=str(out_dir),
            video_id=job.get("video_id"),
            note="cut locally at the nearest keyframes",
        )
        return {"job": take}

    @app.get("/follows")
    def list_follows(_mgr: JobManager = Depends(require_auth)):
        return {"follows": follows_store.list()}

    @app.post("/follows")
    def add_follow(body: FollowRequest,
                   _mgr: JobManager = Depends(require_auth)):
        """Follow a playlist/channel. Following starts from NOW: every
        current entry is seeded as seen, so the first check never queues
        a hundred-back backlog (the panel says the same sentence)."""
        url = (body.url or "").strip()
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400,
                                detail="a follow needs a page URL")
        if any(f["url"] == url for f in follows_store.list()):
            raise HTTPException(status_code=409,
                                detail="already following this page")
        try:
            entries, title = _follow_fetch(url)
        except Exception as e:  # noqa: BLE001 - the reason goes to the client
            raise HTTPException(status_code=400,
                                detail=f"could not read that page: {e}") from e
        if not entries:
            raise HTTPException(
                status_code=400,
                detail="that link lists no videos — follow a playlist or a "
                       "channel")
        cadence = (body.cadence_hours
                   if body.cadence_hours and body.cadence_hours > 0 else 6.0)
        return follows_store.add(
            url, label=title, cadence_hours=cadence, preset=body.preset,
            auto_queue=(body.auto_queue is not False),
            seed=[e["id"] for e in entries])

    @app.post("/follows/{fid}/check")
    def check_follow(fid: str, _mgr: JobManager = Depends(require_auth)):
        """Check now: one bounded pass, the answer inline (the manual
        button in the panel waits for exactly this)."""
        f = follows_store.get(fid)
        if not f:
            raise HTTPException(status_code=404, detail="no such follow")
        return check_one(f, follows_store, fetch=_follow_fetch,
                         queue=_follow_queue)

    @app.post("/follows/{fid}/delete")
    def remove_follow(fid: str, _mgr: JobManager = Depends(require_auth)):
        if not follows_store.remove(fid):
            raise HTTPException(status_code=404, detail="no such follow")
        return {"ok": True}

    app.state.manager = manager
    app.state.download_dir = Path(manager.download_dir)
    app.state.follows = follows_store
    return app


def main() -> None:  # console entry: python -m suravidl_engine.api
    import uvicorn

    p = argparse.ArgumentParser(description="suravidl engine server")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--download-dir", default=Path.home() / "Downloads")
    p.add_argument("--db", default=Path.home() / ".suravidl" / "jobs.db")
    args = p.parse_args()
    token = os.environ.get("SURAVIDL_TOKEN") or secrets.token_hex(16)
    if not os.environ.get("SURAVIDL_TOKEN"):
        print(f"Generated API token: {token}")
    uvicorn.run(
        create_app(download_dir=args.download_dir, auth_token=token,
                   db_path=args.db),
        host=args.host, port=args.port,
    )


if __name__ == "__main__":
    main()
