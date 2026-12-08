"""Job manager: background downloads, live progress, SQLite persistence."""
from __future__ import annotations

import errno
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import threading
import time
import uuid
from collections import deque
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, urlsplit, urlunsplit

log = logging.getLogger("suravidl.jobs")

# below this much free space, jobs pause for disk instead of running into a
# wall; unknown totals stay at this floor and never guess.
DISK_FLOOR_BYTES = 300 * 1024 * 1024

_DISK_ERROR_RE = re.compile(
    r"no space left on device|errno 28|\[errno 28\]", re.IGNORECASE
)

_MUX_PPS = frozenset({
    "FFmpegMerger",
    "FFmpegVideoRemuxer",
    "FFmpegVideoConvertor",
    "FFmpegExtractAudio",
    "FFmpegEmbedSubtitle",
    "FFmpegMetadata",
    "FFmpegFixupStretched",
    "FFmpegFixupM4a",
    "FFmpegFixupM3u8",
})


class _DiskFull(Exception):
    """Raised mid-run when free space drops below what the step needs."""

    def __init__(self, needed: int, free: int | None):
        super().__init__("disk full")
        self.needed = int(needed)
        self.free = free


class _AlreadyInLibrary(Exception):
    """Raised mid-run when a completed on-disk copy already exists."""

    def __init__(self, video_id: str, existing_id: str, filename: str,
                 *, title: str | None = None,
                 part_target: str | None = None,
                 tmp_target: str | None = None):
        super().__init__("already in the library")
        self.video_id = video_id
        self.existing_id = existing_id
        self.filename = filename
        self.title = title
        self.part_target = part_target
        self.tmp_target = tmp_target


class _Cancelled(Exception):
    """Raised mid-run from a hook when stop/pause was requested."""


def _disk_free(path: Path | str) -> int | None:
    """Free bytes for `path`, walking up only if `path` does not exist yet."""
    p = Path(str(path))
    try:
        return shutil.disk_usage(str(p)).free
    except OSError:
        for parent in p.parents:
            if parent.exists():
                try:
                    return shutil.disk_usage(str(parent)).free
                except OSError:
                    return None
        return None


def _fmt_free(n: int) -> str:
    """Plain-word free space, matching the queue banner."""
    if n < 1024 ** 3:
        return f"{max(0, int(n)) // (1024 ** 2)} MB"
    return f"{n / (1024 ** 3):.1f} GB"


def _fmt_needed(n: int) -> str:
    """Plain-word required space (0.3 GB for the 300 MB floor)."""
    if n < 100 * 1024 * 1024:
        return f"{max(0, int(n)) // (1024 ** 2)} MB"
    return f"{n / (1024 ** 3):.1f} GB"


def _disk_note(target_dir: Path | str, free: int | None, needed: int,
               *, enospc: bool = False) -> str:
    """Human note for a disk-paused job, naming the folder and real numbers."""
    if free is None:
        return (f"waiting for space in {target_dir} — the disk is full "
                f"({_fmt_needed(needed)} needed)")
    if enospc and free >= needed:
        return (f"waiting for space in {target_dir} — the disk ran out of "
                f"space ({_fmt_free(free)} free)")
    return (f"waiting for space in {target_dir} — {_fmt_free(free)} free "
            f"({_fmt_needed(needed)} needed)")


# A refusal a page cannot fix: the take is gone or not for this country, so
# asking the page again only spends mobile data and risks its fallback player.
_NOT_EXPIRY = ("not available in your country", "geo-restricted",
               "geo restricted", "blocked in your country",
               "removed by the uploader", "has been removed", "was deleted",
               "video unavailable", "this video is private")


def _is_expiry_error(err: BaseException) -> bool:
    """True when the address itself went stale (a signed link outliving its
    minutes), not when the site refused us (geo, login, removed).

    Walks the chain like `_is_disk_error`: yt-dlp wraps the HTTP error in a
    DownloadError, and ffmpeg reports the same refusal in its own words.
    """
    seen: set[int] = set()
    stack: list[BaseException] = [err]
    while stack:
        cur = stack.pop()
        if id(cur) in seen:
            continue
        seen.add(id(cur))
        raw = str(cur).lower()
        if any(k in raw for k in _NOT_EXPIRY):
            return False
        if any(k in raw for k in _EXPIRY_MARKERS):
            return True
        for nxt in (getattr(cur, "__cause__", None),
                    getattr(cur, "__context__", None)):
            if isinstance(nxt, BaseException):
                stack.append(nxt)
    return False


def _is_disk_error(err: BaseException) -> bool:
    """True for ENOSPC anywhere in the exception chain or tool error text."""
    seen: set[int] = set()
    stack: list[BaseException] = [err]
    while stack:
        cur = stack.pop()
        if id(cur) in seen:
            continue
        seen.add(id(cur))
        if isinstance(cur, OSError) and getattr(cur, "errno", None) == errno.ENOSPC:
            return True
        if _DISK_ERROR_RE.search(str(cur)):
            return True
        exc_info = getattr(cur, "exc_info", None)
        if isinstance(exc_info, tuple) and len(exc_info) >= 2 and isinstance(exc_info[1], BaseException):
            stack.append(exc_info[1])
        for nxt in (getattr(cur, "__cause__", None), getattr(cur, "__context__", None)):
            if isinstance(nxt, BaseException):
                stack.append(nxt)
    return False

import yt_dlp

from .auth import explain_download_error
from . import trust
from .classify import blocked_reason
from .extract import extract_info
from .obfuscated import maybe_materialize


def _tail_matches(part: Path, url: str, opts: dict) -> bool:
    """True when the remote stream returns 206 with the partial's last bytes.

    Proves a `.part` on disk belongs to the stream the page now offers before
    pinning `outtmpl` to resume it. Never logs `url` (may carry a signature).
    """
    try:
        p = Path(part)
        size = p.stat().st_size
        n = min(256, size)
        if n < 64:
            return False
        start = size - n
        with p.open("rb") as fh:
            fh.seek(start)
            tail = fh.read(n)
        if len(tail) != n:
            return False
        # yt-dlp's own request type: cookies, headers and impersonation come
        # from the opts, and `urllib.request.Request` is deprecated here
        from yt_dlp.networking.common import Request

        req = Request(url, headers={"Range": f"bytes={start}-{size - 1}"})
        ydl = yt_dlp.YoutubeDL(dict(opts or {}))
        with ydl:
            resp = ydl.urlopen(req)
            try:
                status = getattr(resp, "status", None) or resp.getcode()
                if status != 206:
                    return False
                body = resp.read(n)
            finally:
                close = getattr(resp, "close", None)
                if close is not None:
                    close()
        return len(body) == n and body == tail
    except Exception:  # noqa: BLE001 - any probe failure leaves the pin off
        return False

# How many worker threads serve the queue. It equals the settings ceiling for
# `max_concurrent` (1..4, settings.py), so a raised capacity always has a
# worker to use; waiting jobs sit in a deque, not on a thread each (v0.40.0:
# a 20-link batch used to park 20 sleeping threads).
POOL_SIZE = 4

# A ceiling on waiting jobs (v0.43.2 audit): a caller could append to the
# queue forever — the pool stays saturated, the deque (and every job's row)
# does not. Past this, create() refuses and the caller backs off.
MAX_QUEUE = 500

# Bumped when the migration block in `_init_db` changes shape.
SCHEMA_VERSION = 2   # raised at v0.45.26: dbs stamped 1 need the replaced_by ALTER to run

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    fmt TEXT,
    preset TEXT,
    playlist_items TEXT,
    raw_args TEXT,
    overrides TEXT,
    headers TEXT,
    xor_key TEXT,
    status TEXT NOT NULL,
    title TEXT,
    filepath TEXT,
    error TEXT,
    downloaded_bytes INTEGER DEFAULT 0,
    total_bytes INTEGER,
    speed REAL,
    eta INTEGER,
    created_at TEXT,
    completed_at TEXT,
    files TEXT,
    partials TEXT,
    download_dir TEXT,
    live INTEGER DEFAULT 0,
    video_id TEXT,
    note TEXT,
    follow_id TEXT,
    paused_reason TEXT,
    duplicate_of TEXT,
    page_url TEXT
)
"""

ACTIVE_STATUSES = ("queued", "downloading", "merging")

# The ways a signed address says "too late": a CDN link that outlived its
# minutes. Deliberately narrow — a 403 can also mean geo or login, and the
# page route is only worth a try when the address itself is the problem.
_EXPIRY_MARKERS = ("http error 401", "http error 403", "http error 410",
                   "403: forbidden", "410: gone", "401: unauthorized",
                   "server returned 401", "server returned 403",
                   "server returned 410", "request has expired",
                   "signature expired", "url has expired", "link has expired",
                   "token has expired")

# v0.47.6 "the clock": every postprocessor step names itself. The merge of a
# big episode is minutes of ffmpeg copy-mux with no numbers anywhere — the
# card sat on a dead "MERGING" bar (2026-10-18 field screenshot) while the
# disk was working the whole time.
_PP_LABELS = {
    "FFmpegMerger": "joining video and audio",
    "FFmpegVideoRemuxer": "repacking the file",
    "FFmpegVideoConvertor": "repacking the file",
    "FFmpegEmbedSubtitle": "embedding subtitles",
    "FFmpegMetadata": "writing the details",
    "EmbedThumbnail": "attaching the thumbnail",
    "FFmpegFixupStretched": "tidying the audio",
    "FFmpegFixupM4a": "tidying the audio",
    "FFmpegFixupM3u8": "tidying the audio",
    "MoveFiles": "filing the result",
}


def _pp_note(job: dict, d: dict) -> bool:
    """Fold a postprocessor event onto the job; True when `d` was one.

    Both kinds of hook event say "finished", so the download branches must
    never read a postprocessor event — the caller returns on True.
    """
    pp = d.get("postprocessor")
    if not pp:
        return False
    status = d.get("status")
    if status == "started":
        job["phase"] = {
            "label": _PP_LABELS.get(pp, "finishing the file"),
            "postprocessor": pp,
            "started": time.time(),
        }
    elif status == "finished":
        job["phase"] = None
    job["status"] = "merging"
    return True

# A download that produces no event for STALL_LIMIT seconds is failed as
# stalled: yt-dlp only bounds socket reads, and Android's resolver (netd)
# has no bound at all, so a source that answers nothing could hold a
# worker for hours while the row looked alive (2026-10-08 field report).
# The worker thread may take a while longer to unwind; the ROW goes
# honest at once and the app stays usable.
STALL_LIMIT = 8 * 60.0     # seconds with no progress/postprocessor event
STALL_POLL = 30.0          # watchdog cadence
STALE_TICK_WAIT = 10.0     # "silent for this long" in the delete fast-path
RUNNING_EXIT_WAIT = 15.0   # wait for an unwinding worker before resume/retry


def _stop_requested(job: dict) -> bool:
    """Did the user ask this job to stop — cancel or pause?

    Both share the same cooperative stop: the worker returns at its next
    progress hook, which is also what keeps the partial `.part` file on disk.
    `cancelled` means "I do not want this"; `paused` means "not now, keep the
    bytes" (v0.22.0 feature review #6).
    """
    return job["status"] in ("cancelled", "paused")


def _same_file(a, b) -> bool:
    """True when two paths are the same file (a case-only rename on a
    case-insensitive filesystem is not a collision)."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _reg_size(path) -> int | None:
    """File size in one stat syscall; None when missing or not a regular file."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_size if stat.S_ISREG(st.st_mode) else None


def _stat_size(job: dict) -> int | None:
    """Bytes on disk for a job's files — what the expanded queue card shows.

    A single-file row reads its filepath (the record's true size when the
    download is finished — a merged download's `files` also lists the muxed
    fragments, so summing would double-count). A playlist row's filepath is
    a folder, so its finished entries are summed instead. None while nothing
    is on disk (v0.38.2 report: "show us the file size and the location").
    """
    path = job.get("filepath")
    split = bool((job.get("overrides") or {}).get("split_chapters"))
    # a split row's filepath is only its FIRST section: summing is the
    # only honest answer there (v0.47.29 audit)
    if path and not split:
        sz = _reg_size(path)
        if sz is not None:
            return sz

    total, found = 0, False
    for f in job.get("files") or []:
        if f == path and not split:
            continue
        sz = _reg_size(f)
        if sz is not None:
            total += sz
            found = True
    # v0.46.10 audit A/F9: a transfer in flight leaves its bytes in a
    # `.part` (the hook records the name in `partials`; `filepath` does
    # not exist until the final rename) — disk is the truth for live
    # recordings too, not just for finished files. Before this, every
    # active live recording answered size_bytes: null all night.
    if not found:
        for p in job.get("partials") or []:
            for cand in (str(p), str(p) + ".part"):
                sz = _reg_size(cand)
                if sz is not None:
                    total += sz
                    found = True
                    break
    return total if found else None

# A URL longer than this is junk, not a link (the audit found the engine
# happily storing 5000 characters of "xxxx…" as a job).
URL_MAX = 4096

# Only these captured browser headers are forwarded to yt-dlp.
ALLOWED_HEADER_KEYS = {"cookie", "user-agent", "referer", "origin",
                       "accept", "accept-language"}

# playlist item selections: '1-10', '2', '1,3,5-9'; empty = whole playlist
_PLAYLIST_ITEMS_RE = re.compile(r"^[\d,\-\s]+$")

# Cookie values are never written to disk: the live value stays in memory for
# the running job (and in-session retries); anything persisted is redacted.
REDACTED = "<redacted>"


def _redacted_headers(h: dict | None) -> dict | None:
    if not h:
        return None
    return {k: (REDACTED if str(k).lower() == "cookie" else v)
            for k, v in h.items()}


def redact_job(job: dict) -> dict:
    """Copy of a job safe to send to clients / store: cookie values removed."""
    out = dict(job)
    # engine bookkeeping, not a fact about the job
    out.pop("_page_retry", None)
    out.pop("_page_carried", None)
    out.pop("_rescued_url", None)
    if out.get("headers"):
        out["headers"] = _redacted_headers(out["headers"])
    # the UI needs to know a row is a set of chapter files: its filepath is
    # the first section, so the "is this a playlist folder?" test alone would
    # hide chapters 2..N behind a single Play button (v0.47.29 audit)
    out["split"] = bool((job.get("overrides") or {}).get("split_chapters"))
    return out


def _scrub_url(raw: str | None) -> str | None:
    """Strip fragment (#...) and userinfo (user:pass@) without rejecting."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    try:
        parts = urlsplit(cleaned)
    except ValueError:
        return cleaned
    netloc = (parts.netloc.rsplit("@", 1)[-1]
              if "@" in parts.netloc else parts.netloc)
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, "")) or None


def _safe_headers(h: dict | None) -> dict | None:
    if not h:
        return None
    return {k: v for k, v in h.items() if str(k).lower() in ALLOWED_HEADER_KEYS}


NO_FFMPEG_PICK = ("no ffmpeg here — the best single-file stream was chosen; "
                  "a separate video+audio pick needs it")


def _default_format(ffmpeg: bool) -> str | None:
    """The format expression when the user picked nothing.

    None means "leave yt-dlp's own default alone" — `bestvideo*+bestaudio/best`
    with the best quality the site has. Without ffmpeg that default can only
    end at a failed merge, so it becomes the best stream that is already
    whole (progressive mp4 first: it plays everywhere).
    """
    return None if ffmpeg else "best[ext=mp4]/best"


# One-click download intents that don't fit the per-format table.
# audio-native keeps the source stream untouched (no ffmpeg anywhere);
# the convert variants run yt-dlp's FFmpegExtractAudio post-processor.
FORMAT_INTENTS: dict[str, dict] = {
    "audio-native": {"format": "bestaudio/best"},
    "audio-m4a": {
        "format": "bestaudio/best",
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "m4a"},
        ],
    },
    "audio-mp3": {
        "format": "bestaudio/best",
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
             "preferredquality": "192"},
        ],
    },
    # the v0.22.0 feature review (#9): 192k was the only MP3, and the native
    # Opus / lossless FLAC that YouTube and Bandcamp actually serve had no
    # path except raw arguments. The Android build's ffmpeg already carries
    # the mp3/flac/opus encoders and muxers, so all of these work on a phone.
    "audio-mp3-320": {
        "format": "bestaudio/best",
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
             "preferredquality": "320"},
        ],
    },
    "audio-mp3-128": {
        "format": "bestaudio/best",
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
             "preferredquality": "128"},
        ],
    },
    "audio-flac": {
        "format": "bestaudio/best",
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "flac"},
        ],
    },
    "audio-opus": {
        "format": "bestaudio/best",
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "opus"},
        ],
    },
    # v0.29.0: the video side of the same idea. "MP4" here means "this file
    # must open on a TV, an iPhone or WhatsApp": prefer H.264 + AAC streams
    # when the site has them, keep the app's usual capped ladder for the
    # sites that don't, and repackage whatever arrives into an mp4 container
    # (FFmpegVideoRemuxer repacks, it never re-encodes).
    "video-mp4-1080": {
        "format": "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/b[height<=1080][ext=mp4]"
                  "/bv*[height<=1080]+ba/b[height<=1080]/b",
        "merge_output_format": "mp4",
        "postprocessors": [
            {"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"},
        ],
    },
    "video-mp4-720": {
        "format": "bv*[height<=720][vcodec^=avc1]+ba[ext=m4a]/b[height<=720][ext=mp4]"
                  "/bv*[height<=720]+ba/b[height<=720]/b",
        "merge_output_format": "mp4",
        "postprocessors": [
            {"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"},
        ],
    },
}


def preset_opts(preset: str | None) -> dict:
    """yt-dlp options for a preset intent; ValueError on unknown names."""
    if not preset:
        return {}
    if preset not in FORMAT_INTENTS:
        raise ValueError(f"unknown preset: {preset!r}")
    spec = FORMAT_INTENTS[preset]
    opts: dict = {"format": spec["format"]}
    if spec.get("merge_output_format"):
        opts["merge_output_format"] = spec["merge_output_format"]
    if spec.get("postprocessors"):
        opts["postprocessors"] = [dict(pp) for pp in spec["postprocessors"]]
    return opts


def ffmpeg_opts() -> dict:
    """Point yt-dlp at the ffmpeg this engine resolved.

    The resolver knows about all of them: Android's jniLib (env), the copy
    Settings downloaded into ~/.suravidl/tools, PATH, and — because a
    Finder-launched Mac app has no PATH — Homebrew's prefixes. yt-dlp's own
    lookup only ever sees PATH, so passing the answer explicitly is what
    makes the downloaded copy (and the Mac one) actually reachable
    (v0.47.13).
    """
    from .cut import ffmpeg_exe

    exe = ffmpeg_exe()
    return {"ffmpeg_location": exe} if exe else {}


# A language tag, BCP-47-shaped: `.en`, `.en-US`, `.zh-Hans`, `.es-419`,
# and yt-dlp's own `.en-orig`. The old `[A-Za-z0-9]{2,}` subtag accepted
# `movie.hd-trailer.srt` as a subtitle of movie.mp4, and the trash button
# deleted a file the job never wrote (v0.43.2 audit). A tag outside this
# shape loses nothing: the sidecar simply stays put.
_LANG_TAG_RE = re.compile(
    r"\.[A-Za-z]{2,3}"
    r"(?:-(?:[A-Za-z]{2}|[0-9]{3}|orig|Hans|Hant|Latn|Cyrl|Arab|Deva|Hebr"
    r"|Jpan|Kore|Thai))*")


def _subtitle_files(info) -> list[str]:
    """Subtitle paths a run really produced — under their FINAL names.

    The srt convertor renames `Name.en.vtt` to `Name.en.srt` (and deletes
    the original); only the final info knows the new name, and no progress
    hook fires for a postprocessor's output — the hook recorded the `.vtt`
    instead (v0.32.1 audit). Keep what is actually on disk.
    """
    out: list[str] = []
    subs = (info or {}).get("requested_subtitles") or {}
    for sub in subs.values():
        fp = (sub or {}).get("filepath")
        if fp and Path(fp).is_file() and str(fp) not in out:
            out.append(str(fp))
    return out


# yt-dlp's wording when a caption track will not download; media failures
# say "video data", so the two never collide (v0.34.0: an m4a job died on a
# subtitles-endpoint 429 before the audio ever started)
_SUB_ERROR_MARK = ("unable to download", "subtitle")


def _is_chain_error(e: BaseException) -> bool:
    """A server that forgot its intermediate CA (v0.47.19).

    OpenSSL: "unable to get local issuer certificate" / "unable to verify the
    first certificate". Browsers fetch the issuer from the certificate's AIA
    and carry on; `trust.repair_chain()` does the same here.
    """
    text = str(e).lower()
    return ("unable to get local issuer" in text
            or "unable to verify the first certificate" in text)


def _is_subtitle_error(e: BaseException) -> bool:
    text = str(e).lower()
    return all(m in text for m in _SUB_ERROR_MARK)


def _subtitle_reason(e: BaseException) -> str:
    """The human half of yt-dlp's subtitle error, for the job row."""
    text = str(e)
    if "subtitle" in text.lower():
        # "…video subtitles for 'en': HTTP Error 429: Too Many Requests"
        tail = text.split("subtitles", 1)[1]
        if ":" in tail:
            text = tail.split(":", 1)[1]
    return text.strip()[:120] or "the site refused them"


def _drop_subtitles(opts: dict) -> None:
    """Strip every subtitle option, so a retry fetches media only."""
    for key in ("writesubtitles", "writeautomaticsub", "subtitleslangs",
                "subtitlesformat"):
        opts.pop(key, None)
    pps = opts.get("postprocessors")
    if pps:
        keep = [p for p in pps
                if p.get("key") not in ("FFmpegSubtitlesConvertor",
                                        "FFmpegEmbedSubtitle")]
        if keep:
            opts["postprocessors"] = keep
        else:
            opts.pop("postprocessors", None)


def declares_no_audio(info: dict | None) -> bool:
    """Does the site itself say this video has no sound track?

    A muted clip — a GIF, a silent screen recording — is not a broken
    download, and retrying it through the page would spend a request to prove
    what the site already said. Only an explicit "none" counts: a missing
    field is unknown, and unknown must keep the retry.
    """
    if not isinstance(info, dict):
        return False
    if str(info.get("acodec") or "").lower() == "none":
        return True
    formats = info.get("formats") or []
    return bool(formats) and all(
        str((f or {}).get("acodec") or "none").lower() == "none"
        for f in formats)


class JobManager:
    def __init__(self, download_dir, db_path=None, max_concurrent: int = 2,
                 auto_resume: bool = False, cookie_session=None,
                 download_opts=None, skip_duplicates: bool = True):
        self.download_dir = Path(download_dir)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = str(db_path) if db_path else ":memory:"
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        # one shared connection: with :memory: each connect() would be a fresh db
        self._db_lock = threading.Lock()
        self._con = sqlite3.connect(self.db_path, check_same_thread=False)
        self._con.execute("PRAGMA secure_delete=ON")  # scrubbed rows leave no bytes
        self._con.row_factory = sqlite3.Row
        if self.db_path != ":memory:":
            try:
                os.chmod(self.db_path, 0o600)  # job history is private
            except OSError:
                pass
        self._jobs: dict[str, dict] = {}
        # size_bytes for settled rows: the queue card polls every 1.2s and a
        # finished file does not change size, so stat-ing 500 rows per tick is
        # pure syscall churn (v0.47.31 audit). The key covers filepath + file
        # count, so a rename or a split recomputes.
        self._sizes: dict[str, tuple] = {}
        self._lock = threading.Lock()
        # ids deleted by the user: a worker finishing (or writing progress) a
        # moment later must not write the row back
        self._deleted: set[str] = set()
        # rows already in sqlite can take the direct UPDATE path without
        # re-serializing immutable headers/overrides on every tick
        self._persisted_ids: set[str] = set()
        # adaptive concurrency gate: capacity can change at runtime
        self._cap_cv = threading.Condition(threading.Lock())
        self._capacity = max(1, int(max_concurrent))
        self._active = 0
        # jobs currently executing in a worker: delete must not unlink files
        # out from under a live writer after a cancel (v0.45.17 audit B/F7)
        self._running: set[str] = set()
        # queued work, FIFO: (job, fmt, extra_headers), served by the pool
        self._pending: deque = deque()
        # the pool itself: started at the first enqueue, lives with the engine
        self._workers: list[threading.Thread] = []
        # last engine-side activity per running job — feeds the stall watchdog
        self._last_tick: dict[str, float] = {}
        self.on_complete = None  # optional callable(job) run after success
        # optional callable -> context manager yielding yt-dlp cookie opts
        self._cookie_session = cookie_session
        # optional callable(download_dir) -> settings-derived yt-dlp options
        self._download_opts = download_opts
        self._skip_duplicates = bool(skip_duplicates)
        # folders currently blocked by low disk or ENOSPC -> needed bytes;
        # guarded by self._cap_cv (lock order: _cap_cv -> _lock)
        self._disk_blocked_dirs: dict[str, int] = {}
        self._init_db()
        with self._lock:
            disk_paused = [
                j for j in self._jobs.values()
                if j.get("status") == "paused"
                and j.get("paused_reason") == "disk"
                and not j.get("replaced_by")
            ]
        for j in disk_paused:
            self._mark_dir_blocked(
                j.get("download_dir") or self.download_dir, DISK_FLOOR_BYTES
            )
        if disk_paused:
            self._ensure_workers()
        if auto_resume:
            self.resume_interrupted()

    # -- persistence -------------------------------------------------------
    def _init_db(self):
        with self._db_lock:
            if self.db_path != ":memory:":
                # WAL: several workers write progress at once, and a reader
                # must never be the one that waits on them; :memory: dbs
                # have no journal to mode. A filesystem that refuses WAL is
                # not worth a failed boot.
                try:
                    self._con.execute("PRAGMA journal_mode=WAL")
                    # wal is crash-safe under synchronous=normal without an
                    # fsync per progress write
                    self._con.execute("PRAGMA synchronous=NORMAL")
                except sqlite3.Error:  # pragma: no cover - fs-dependent
                    pass
            with self._con:
                self._con.executescript(_SCHEMA)
                # Column alignment runs on EVERY boot, not only under a
                # version stamp. v0.40.0 stamped user_version = 1 and the
                # constant was never raised, so every column added after
                # the stamp (last: replaced_by, v0.45.17) was skipped on
                # EXISTING databases while fresh ones got it from the
                # CREATE TABLE — and every job save on an upgraded install
                # then died with "table jobs has no column named
                # replaced_by" (2026-10-08 field report: a phone that
                # worked on v0.45.1 bricked itself ever since). The checks
                # are per-column guarded and one PRAGMA deep; running them
                # always means a future release can never forget a bump
                # again. Columns gained over time:
                # headers/preset/playlist_items/raw_args/overrides
                # (v0.22.0), files (v0.21.1), partials (v0.26.0),
                # download_dir (v0.21.2), replaced_by (v0.45.17),
                # xor_key (v0.47.0).
                version = self._con.execute("PRAGMA user_version").fetchone()[0]
                cols = {r[1] for r in self._con.execute("PRAGMA table_info(jobs)")}
                if "headers" not in cols:
                    self._con.execute("ALTER TABLE jobs ADD COLUMN headers TEXT")
                if "xor_key" not in cols:
                    self._con.execute("ALTER TABLE jobs ADD COLUMN xor_key TEXT")
                if "preset" not in cols:
                    self._con.execute("ALTER TABLE jobs ADD COLUMN preset TEXT")
                if "playlist_items" not in cols:
                    self._con.execute(
                        "ALTER TABLE jobs ADD COLUMN playlist_items TEXT")
                if "raw_args" not in cols:
                    self._con.execute("ALTER TABLE jobs ADD COLUMN raw_args TEXT")
                if "overrides" not in cols:
                    self._con.execute(
                        "ALTER TABLE jobs ADD COLUMN overrides TEXT")
                if "files" not in cols:
                    self._con.execute("ALTER TABLE jobs ADD COLUMN files TEXT")
                if "partials" not in cols:
                    # every target yt-dlp named while downloading (v0.26.0):
                    # a playlist cancelled between entries strands the
                    # in-flight one's `.part` under a name `files` never
                    # learns, and the delete could not find it
                    self._con.execute(
                        "ALTER TABLE jobs ADD COLUMN partials TEXT")
                if "replaced_by" not in cols:
                    # the successor row's id: one paused row can only be
                    # resumed once, restart included (v0.45.17 audit B/F2)
                    self._con.execute(
                        "ALTER TABLE jobs ADD COLUMN replaced_by TEXT")
                if "live" not in cols:
                    # a live recording (v0.46.1 "the recorder"): the stall
                    # watchdog must never write it off — a quiet stream is
                    # not a wedge, it is a stream between segments
                    self._con.execute(
                        "ALTER TABLE jobs ADD COLUMN live INTEGER DEFAULT 0")
                if "video_id" not in cols:
                    # the site's own id for this video (v0.46.2 "the
                    # follower"): the watch list's dedupe key — a video
                    # already downloaded any other way is never re-grabbed
                    self._con.execute(
                        "ALTER TABLE jobs ADD COLUMN video_id TEXT")
                if "follow_id" not in cols:
                    # which watch-list entry grabbed this (v0.46.2): the
                    # card wears a quiet tag and the panel can count
                    self._con.execute(
                        "ALTER TABLE jobs ADD COLUMN follow_id TEXT")
                # a caveat note (v0.45.29) — and the cut's own attribution
                # (v0.46.9) — ride the row now; before this they lived only
                # in memory and died on reboot (v0.46.10 audit A/F1)
                if "note" not in cols:
                    self._con.execute("ALTER TABLE jobs ADD COLUMN note TEXT")
                if "download_dir" not in cols:
                    # the folder this job downloaded into: a later settings
                    # change must not make its files undeletable (v0.21.2)
                    self._con.execute(
                        "ALTER TABLE jobs ADD COLUMN download_dir TEXT")
                if "paused_reason" not in cols:
                    # why a row is paused ("disk" vs "user"): only disk pauses
                    # auto-resume when space returns
                    self._con.execute(
                        "ALTER TABLE jobs ADD COLUMN paused_reason TEXT")
                if "duplicate_of" not in cols:
                    # id of the completed job whose on-disk file caused a skip
                    self._con.execute(
                        "ALTER TABLE jobs ADD COLUMN duplicate_of TEXT")
                if "page_url" not in cols:
                    # the page a sniffed find came from (v0.50.1): the route
                    # a silent result retries through. It lived in memory
                    # only, so a restart — or any pause, whose resume builds
                    # a new row from the old one — dropped it and stranded
                    # the .part bytes behind an expired CDN URL
                    self._con.execute(
                        "ALTER TABLE jobs ADD COLUMN page_url TEXT")
                if version < SCHEMA_VERSION:
                    # raise the stamp for carried-forward databases (1 -> 2
                    # at v0.45.26); the gate stays for future versioned
                    # steps, which now cannot be the only home of a column
                    self._con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                # scrub cookie values persisted by earlier versions
                scrubbed = self._scrub_persisted_cookies()
                # crash recovery: anything active when we died is interrupted
                self._con.execute(
                    "UPDATE jobs SET status='interrupted', "
                    "error='engine restarted before job finished' "
                    "WHERE status IN (?, ?, ?)", ACTIVE_STATUSES,
                )
            if scrubbed:
                if self.db_path != ":memory:":
                    # WAL: the pre-scrub page images still sit in the sidecar;
                    # a truncating checkpoint brings the scrubbed pages home
                    # and empties it, then VACUUM rewrites the file so the old
                    # bytes are gone, not just the row.
                    try:
                        self._con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    except sqlite3.Error:  # pragma: no cover - fs-dependent
                        pass
                self._con.execute("VACUUM")
            if self.db_path != ":memory:":
                # the WAL sidecars hold the same private rows as the db
                # (v0.43.3 audit note: SQLite creates them with the db's
                # own 0600, and the parent dir is 0700 — this loop is belt)
                for suffix in ("-wal", "-shm"):
                    side = Path(self.db_path + suffix)
                    if side.exists():
                        try:
                            os.chmod(side, 0o600)
                        except OSError:
                            pass
            for row in self._con.execute("SELECT * FROM jobs"):
                self._jobs[row["id"]] = self._row_to_job(row)
                self._persisted_ids.add(row["id"])

    def _scrub_persisted_cookies(self) -> bool:
        """Redact cookie values already in old rows. True if anything changed."""
        changed = False
        for row in self._con.execute(
                "SELECT id, headers FROM jobs WHERE headers IS NOT NULL"):
            try:
                h = json.loads(row["headers"])
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(h, dict):
                continue
            if any(str(k).lower() == "cookie" and v != REDACTED
                   for k, v in h.items()):
                self._con.execute("UPDATE jobs SET headers=? WHERE id=?",
                                  (json.dumps(_redacted_headers(h)), row["id"]))
                changed = True
        return changed

    @staticmethod
    def _row_to_job(row: dict) -> dict:
        job = dict(row)
        h = json.loads(job["headers"]) if job.get("headers") else None
        if h:
            # a redacted cookie on disk is no cookie at all — never send the
            # placeholder to yt-dlp
            h = {k: v for k, v in h.items()
                 if not (str(k).lower() == "cookie" and v == REDACTED)}
            h = h or None
        job["headers"] = h
        overrides = job.get("overrides")
        if overrides:
            try:
                job["overrides"] = json.loads(overrides)
            except (json.JSONDecodeError, TypeError):
                job["overrides"] = None
        else:
            job["overrides"] = None
        job["progress"] = {
            "downloaded_bytes": job.get("downloaded_bytes") or 0,
            "total_bytes": job.get("total_bytes"),
            "speed": job.get("speed"),
            "eta": job.get("eta"),
        }
        files = job.get("files")
        if files:
            try:
                job["files"] = json.loads(files)
            except (json.JSONDecodeError, TypeError):
                job["files"] = None
        else:
            job["files"] = None
        parts = job.get("partials")
        if parts:
            try:
                job["partials"] = json.loads(parts)
            except (json.JSONDecodeError, TypeError):
                job["partials"] = None
        else:
            job["partials"] = None
        job["replaced_by"] = job.get("replaced_by") or None
        job["live"] = bool(job.get("live"))
        job["video_id"] = job.get("video_id") or None
        job["follow_id"] = job.get("follow_id") or None
        job["page_url"] = job.get("page_url") or None
        # v0.46.10 audit A/F1: a caveat that rides the row must ride the DB
        job["note"] = job.get("note") or None
        job["paused_reason"] = job.get("paused_reason") or None
        job["duplicate_of"] = job.get("duplicate_of") or None
        job["size_bytes"] = _stat_size(job)
        return job

    def _save(self, job: dict):
        with self._db_lock, self._con:
            # a deleted job must stay deleted: a late write from the worker
            # thread (progress, completion) must not resurrect the row
            jid = job["id"]
            if jid in self._deleted:
                return
            prog = job["progress"]
            files_json = json.dumps(job["files"]) if job.get("files") else None
            parts_json = json.dumps(job["partials"]) if job.get("partials") else None
            dl_dir = job.get("download_dir") or str(self.download_dir)
            live_int = 1 if job.get("live") else 0
            if jid in self._persisted_ids:
                cur = self._con.execute(
                    "UPDATE jobs SET status=?, title=?, filepath=?, error=?,"
                    " downloaded_bytes=?, total_bytes=?, speed=?, eta=?,"
                    " completed_at=?, files=?, partials=?, download_dir=?,"
                    " replaced_by=?, live=?, video_id=?, follow_id=?, note=?,"
                    " paused_reason=?, duplicate_of=?, page_url=?"
                    " WHERE id=?",
                    (
                        job["status"], job.get("title"), job.get("filepath"),
                        job.get("error"), prog["downloaded_bytes"],
                        prog["total_bytes"], prog["speed"], prog["eta"],
                        job.get("completed_at"), files_json, parts_json,
                        dl_dir, job.get("replaced_by"), live_int,
                        job.get("video_id"), job.get("follow_id"),
                        job.get("note"), job.get("paused_reason"),
                        job.get("duplicate_of"), job.get("page_url"), jid,
                    ),
                )
                if cur.rowcount:
                    return
            self._con.execute(
                "INSERT INTO jobs (id, url, fmt, preset, playlist_items,"
                " raw_args, overrides, headers, xor_key, status, title,"
                " filepath, error, downloaded_bytes, total_bytes, speed, eta,"
                " created_at, completed_at, files, partials, download_dir,"
                " replaced_by, live, video_id, follow_id, note, paused_reason,"
                " duplicate_of, page_url)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(id) DO UPDATE SET status=excluded.status,"
                " title=excluded.title, filepath=excluded.filepath,"
                " error=excluded.error, downloaded_bytes=excluded.downloaded_bytes,"
                " total_bytes=excluded.total_bytes, speed=excluded.speed,"
                " eta=excluded.eta, completed_at=excluded.completed_at,"
                " files=excluded.files, partials=excluded.partials,"
                " download_dir=excluded.download_dir,"
                " replaced_by=excluded.replaced_by,"
                " live=excluded.live,"
                " video_id=excluded.video_id,"
                " follow_id=excluded.follow_id,"
                " note=excluded.note,"
                " paused_reason=excluded.paused_reason,"
                " duplicate_of=excluded.duplicate_of,"
                " page_url=excluded.page_url",
                (
                    jid, job["url"], job.get("fmt"), job.get("preset"),
                    job.get("playlist_items"),
                    job.get("raw_args"),
                    json.dumps(job["overrides"]) if job.get("overrides") else None,
                    json.dumps(_redacted_headers(job["headers"]))
                    if job.get("headers") else None,
                    job.get("xor_key"),
                    job["status"], job.get("title"), job.get("filepath"),
                    job.get("error"),
                    prog["downloaded_bytes"],
                    prog["total_bytes"], prog["speed"],
                    prog["eta"], job.get("created_at"),
                    job.get("completed_at"),
                    files_json,
                    parts_json,
                    dl_dir,
                    job.get("replaced_by"),
                    live_int,
                    job.get("video_id"),
                    job.get("follow_id"),
                    job.get("note"),
                    job.get("paused_reason"),
                    job.get("duplicate_of"),
                    job.get("page_url"),
                ),
            )
            self._persisted_ids.add(jid)

    # -- public API --------------------------------------------------------
    def create(self, url: str, fmt: str | None = None,
               extra_headers: dict | None = None,
               preset: str | None = None,
               playlist_items: str | None = None,
               raw_args: str | None = None,
               overrides: dict | None = None,
               download_dir: str | None = None,
               partials: list | None = None,
               live: bool = False,
               video_id: str | None = None,
               follow_id: str | None = None,
               # v0.47.0: LAST on purpose — the Android harness and older
               # callers pass the earlier parameters POSITIONALLY (the
               # mid-signature insertion broke them: a headers dict landed
               # on the key and the door refused it, caught by the 16k
               # emulator board)
               xor_key: str | None = None,
               # the feed's separate audio track, paired by the extension
               # (v0.5.24) — appended after xor_key for the same reason
               audio_url: str | None = None,
               # the page the find came from: a silent result retries through
               # it once, where yt-dlp sees the whole manifest (unreleased)
               page_url: str | None = None) -> dict:
        from .settings import validate_overrides

        # a job with no URL is not a job: it would only fail later, in the
        # worker, with an error nobody can act on (found by the v0.21.1 audit)
        url = (url or "").strip()
        if not url:
            raise ValueError("a job needs a URL")
        if len(url) > URL_MAX:
            raise ValueError(f"that URL is too long (max {URL_MAX} characters)")
        # one judgement, every door (v0.43.2): classify rendered it, but a
        # job could still be created straight for a link-local address
        why = blocked_reason(url)
        if why:
            raise ValueError(why)
        # check space at creation, but pause instead of refusing so a batch
        # or later space recovery can pick up without user re-entry
        target_dir = Path(str(download_dir or self.download_dir))
        free = _disk_free(target_dir)
        disk_low = free is not None and free < DISK_FLOOR_BYTES

        # The page a find came from: the route a silent result retries
        # through. It rides the row (v0.50.1) because a restart, a pause, or a
        # crash used to drop it — the successor then had no way back to the
        # page and its .part bytes died behind an expired CDN URL.
        page_url = _scrub_url(page_url)
        if page_url:
            if len(page_url) > URL_MAX:
                raise ValueError("that page URL is too long")
            why = blocked_reason(page_url)
            if why:
                raise ValueError(why)
        audio_url = _scrub_url(audio_url)
        if audio_url:
            if len(audio_url) > URL_MAX:
                raise ValueError("that audio URL is too long")
            why = blocked_reason(audio_url)
            if why:
                raise ValueError(why)
        if len(self._pending) >= MAX_QUEUE:
            raise ValueError(
                f"the queue is full ({MAX_QUEUE} waiting) — let some "
                "downloads finish first")

        if overrides:
            # validated here, before a row exists: a bad patch never queues
            overrides = validate_overrides(overrides) or None
        else:
            overrides = None
        if preset and fmt:
            raise ValueError("pass either 'preset' or 'fmt', not both")
        if preset:
            preset_opts(preset)  # validate up front, before queueing
        if playlist_items is not None:
            playlist_items = str(playlist_items).strip()
            if playlist_items and not _PLAYLIST_ITEMS_RE.match(playlist_items):
                raise ValueError(
                    "playlist_items must look like '1-10', '2', '1,3,5-9' "
                    "or be empty for the whole playlist")
        if raw_args is not None:
            raw_args = str(raw_args).strip() or None
            if raw_args:
                from .download_opts import parse_raw_args

                parse_raw_args(raw_args)  # raises ValueError on junk
        extra_headers = _safe_headers(extra_headers)
        if xor_key is not None:
            # a scrambled-playlist decode key (v0.47.0): validated before a
            # row exists — a junk key must fail at the door, not mid-run
            from .obfuscated import decode_key

            xor_key = str(xor_key).strip() or None
            if xor_key:
                decode_key(xor_key)
        job_id = uuid.uuid4().hex[:12]
        job = {
            "id": job_id,
            "url": url,
            "fmt": fmt,
            "preset": preset,
            "playlist_items": playlist_items,
            "raw_args": raw_args,
            "overrides": overrides,
            "headers": extra_headers,
            "xor_key": xor_key or None,
            "status": "paused" if disk_low else "queued",
            "paused_reason": "disk" if disk_low else None,
            "note": (_disk_note(target_dir, free, DISK_FLOOR_BYTES)
                     if disk_low else None),
            "title": None,
            "filepath": None,
            # a successor inherits the in-flight files it is about to reuse;
            # without this, cancelling it early orphaned the .part forever
            # (v0.45.17 audit B/F5)
            "partials": list(partials) if partials else None,
            "error": None,
            "progress": {"downloaded_bytes": 0, "total_bytes": None,
                         "speed": None, "eta": None},
            "created_at": datetime.now(timezone.utc).isoformat(),
            # remember where this job downloaded: deleting it later must work
            # even after the download folder changes (v0.21.2 audit), and
            # execution must honor it (a job resumed after a Settings folder
            # change keeps its original folder — v0.45.17 audit B/F3)
            "download_dir": str(download_dir or self.download_dir),
            # a live recording (v0.46.1): the card shows REC, the watchdog
            # leaves it alone; yt-dlp's own is_live can also flip this
            # mid-flight (the belt to the UI's suspenders)
            "live": bool(live),
            # the watch list's keys (v0.46.2): the site's own video id and
            # which follow grabbed it (None for a hand-made job)
            "video_id": (video_id or None),
            "follow_id": (follow_id or None),
            "duplicate_of": None,
            # in memory only: a resume after a restart downloads the picture
            # alone rather than failing, which is what it did before
            "audio_url": audio_url,
            "page_url": page_url,
        }
        if disk_low:
            job["_disk_needed"] = DISK_FLOOR_BYTES
        with self._lock:
            self._jobs[job_id] = job
        self._save(job)
        if disk_low:
            self._mark_dir_blocked(target_dir, DISK_FLOOR_BYTES)
            self._ensure_workers()
        else:
            self._enqueue(job, fmt, extra_headers)
        return self.get(job_id)

    def add_take(self, *, title: str, url: str, filepath: str,
                 download_dir: str | None = None,
                 video_id: str | None = None,
                 note: str | None = None) -> dict:
        """A take born local (v0.46.9 "the cut"): a file that already
        exists — trimmed out of another take — files as its own completed
        row, so the bins rail, Play, Delete and the queue treat it like
        any other take. No worker ever runs for it."""
        job_id = uuid.uuid4().hex[:12]
        now = datetime.now(timezone.utc).isoformat()
        job = {
            "id": job_id,
            "url": url,
            "fmt": None,
            "preset": None,
            "playlist_items": None,
            "raw_args": None,
            "overrides": None,
            "headers": None,
            "status": "completed",
            "title": title,
            "filepath": filepath,
            "partials": None,
            "error": None,
            "progress": {"downloaded_bytes": 0, "total_bytes": None,
                         "speed": None, "eta": None},
            "created_at": now,
            "completed_at": now,
            "files": [filepath],
            "download_dir": str(download_dir or self.download_dir),
            "live": False,
            "video_id": video_id or None,
            "follow_id": None,
        }
        if note:
            job["note"] = note
        with self._lock:
            self._jobs[job_id] = job
        self._save(job)
        return self.get(job_id)

    def _publish_terminal(self, job: dict, **fields) -> None:
        """Durable first, visible second.

        `get()` reads this dict, so a status assigned here is visible the
        instant it is written — while the row may still say "downloading".
        A JobManager starting inside that window (a restart, or a test that
        opens one straight after seeing the end state) sweeps the row to
        "interrupted" and the failure is lost (2026-11-01: a job that had
        errored came back as interrupted). So the row is written from a
        snapshot BEFORE the shared dict changes.
        """
        self._save({**job, **fields})
        job.update(fields)

    def get(self, job_id: str) -> dict:
        with self._lock:
            job = dict(self._jobs[job_id])
        # the requeue claim is engine-internal and transient — never handed
        # out with a row (v0.46.10 audit A/F2)
        job.pop("_requeue_claim", None)
        job.pop("_disk_needed", None)
        job["size_bytes"] = _stat_size(job)
        return job

    def has_video(self, video_id: str) -> bool:
        """Was this exact video completed before, however it was grabbed?
        The watch list's dedupe question (v0.46.2)."""
        if not video_id:
            return False
        with self._lock:
            for j in self._jobs.values():
                if j.get("video_id") == video_id and j.get("status") == "completed":
                    return True
        return False

    def library_copy(self, video_id: str,
                     exclude_job_id: str | None = None) -> dict | None:
        """Return the existing completed job id and filename if its file is on disk."""
        if not video_id:
            return None
        with self._lock:
            candidates = [
                {
                    "id": j["id"],
                    "filepath": j.get("filepath"),
                    "files": list(j.get("files") or []),
                }
                for j in self._jobs.values()
                if j.get("id") != exclude_job_id
                and j.get("video_id") == video_id
                and j.get("status") == "completed"
                and j.get("filepath")
            ]
        # stat outside the lock so slow storage never stalls other queue ops
        for cand in reversed(candidates):
            p = Path(str(cand["filepath"]))
            if p.is_file():
                return {"id": cand["id"], "filename": p.name}
            if p.is_dir():
                for f in cand["files"]:
                    fp = Path(str(f))
                    if fp.is_file():
                        return {"id": cand["id"], "filename": fp.name}
        return None

    def _finish_duplicate(
        self,
        job: dict,
        *,
        video_id: str,
        existing_id: str,
        filename: str,
        title: str | None = None,
        part_target: str | None = None,
        tmp_target: str | None = None,
    ) -> None:
        self._cleanup_duplicate_partials(job, part_target, tmp_target)
        with self._lock:
            if _stop_requested(job):
                return
            if not job.get("title") and title:
                job["title"] = title
            job["filepath"] = None
            job["files"] = None
            job["partials"] = None
            job["error"] = None
            job["video_id"] = video_id
            job["duplicate_of"] = existing_id
            job["note"] = f"already in the library — {filename}"
            job["progress"] = {
                "downloaded_bytes": 0, "total_bytes": None,
                "speed": None, "eta": None,
            }
            job["page_url"] = None
            job.pop("_rescued_url", None)
            self._publish_terminal(
                job, status="completed",
                completed_at=datetime.now(timezone.utc).isoformat())

    def _fire_complete(self, job: dict) -> None:
        if job["status"] == "completed" and self.on_complete:
            try:
                self.on_complete(job)
            except Exception:  # noqa: BLE001 - a hook must never kill a job
                pass

    def _cleanup_duplicate_partials(self, job: dict,
                                    *extra_paths: str | None) -> None:
        """Remove any .part/temp files this attempt touched, never real media."""
        seen: set[Path] = set()
        for raw in [job.get("filepath"), *(job.get("partials") or []), *extra_paths]:
            if not raw:
                continue
            p = Path(str(raw))
            try:
                self._require_inside(p, job)
            except ValueError:
                continue
            # only remove partial suffixes so an existing target with the same
            # name as the skipped duplicate is never unlinked
            if p.name.endswith((".part", ".ytdl", ".temp")) or ".part-Frag" in p.name:
                if p.is_file():
                    seen.add(p)
            for part in self._partials_for(p):
                seen.add(part)
        for part in seen:
            part.unlink(missing_ok=True)

    def list(self) -> list[dict]:
        with self._lock:
            jobs = [dict(j) for j in self._jobs.values()]
        # the size on disk is read per call: a listing is how the queue card
        # learns it, and the worker's in-memory dict never stats anything
        # (v0.38.2 — without this the API answered size_bytes: null)
        for j in jobs:
            j.pop("_requeue_claim", None)
            j.pop("_disk_needed", None)
            j["size_bytes"] = self._size_of(j)
        return jobs

    def _size_of(self, job: dict) -> int | None:
        """size_bytes with a memo for rows that will never change again."""
        if job.get("status") in ("queued", "downloading", "merging", "paused"):
            return _stat_size(job)
        key = (job.get("filepath"), len(job.get("files") or []),
               bool((job.get("overrides") or {}).get("split_chapters")))
        hit = self._sizes.get(job.get("id"))
        if hit is not None and hit[0] == key:
            return hit[1]
        size = _stat_size(job)
        self._sizes[job.get("id")] = (key, size)
        return size

    def cancel(self, job_id: str) -> dict:
        """Cancel a queued or running job. Running ones stop at the next hook."""
        with self._lock:
            job = self._jobs[job_id]
            if job["status"] not in ACTIVE_STATUSES:
                raise ValueError(f"cannot cancel job in status '{job['status']}'")
            # queued jobs never start; running ones see the stop at their next
            # hook. Durable before visible, like every terminal state.
            self._publish_terminal(job, status="cancelled")
        return self.get(job_id)

    def pause(self, job_id: str) -> dict:
        """Stop a running job *without* discarding what it already has.

        It is the same cooperative stop cancel uses (the worker returns at its
        next progress hook, which is what keeps the `.part` file on disk), but
        it is recorded as `paused` so the row can be resumed instead of
        retried. Cancel means "I do not want this"; pause means "not now"
        (v0.22.0 feature review #6).
        """
        with self._lock:
            job = self._jobs[job_id]
            if job["status"] not in ACTIVE_STATUSES:
                raise ValueError(f"cannot pause job in status '{job['status']}'")
            job["status"] = "paused"
            job["paused_reason"] = "user"
        self._save(job)
        return self.get(job_id)

    def _wait_not_running(self, job_id: str, action: str) -> None:
        """Wait briefly for an unwinding worker to leave _running before requeuing."""
        deadline = time.monotonic() + RUNNING_EXIT_WAIT
        while True:
            with self._lock:
                live = job_id in self._running
            if not live:
                return
            if time.monotonic() > deadline:
                raise ValueError(f"cancel this download before {action} it")
            time.sleep(min(0.2, RUNNING_EXIT_WAIT))

    def resume(self, job_id: str) -> dict:
        """Continue a paused job: in place for disk pauses, successor otherwise."""
        # v0.46.10 audit A/F2: a pause marks the row but the worker unwinds
        # for a while (yt-dlp stops at its next hook); a resume fired in
        # that window used to queue a SECOND writer on the same .part.
        # delete_job already waits this way — resume now does too.
        self._wait_not_running(job_id, "resuming")
        src = self.get(job_id)
        if src["status"] != "paused":
            raise ValueError(f"cannot resume job in status '{src['status']}'")
        if src.get("paused_reason") == "disk":
            target_dir = Path(src.get("download_dir") or self.download_dir)
            with self._lock:
                live_job = self._jobs[job_id]
                needed = max(DISK_FLOOR_BYTES,
                             int(live_job.get("_disk_needed") or 0))
            free = _disk_free(target_dir)
            if free is not None and free < needed:
                note = _disk_note(target_dir, free, needed)
                with self._lock:
                    live_job["note"] = note
                self._save(live_job)
                raise ValueError(note)
            self._unblock_dir(target_dir)
            with self._lock:
                live_job["status"] = "queued"
                live_job["paused_reason"] = None
                live_job["error"] = None
                live_job.pop("_disk_needed", None)
                # a resume in place is a new attempt: the one page try the
                # previous attempt spent must not bar this one
                live_job.pop("_page_retry", None)
                if (live_job.get("note") or "").startswith("waiting for space"):
                    live_job["note"] = None
                live_job["progress"]["speed"] = None
                live_job["progress"]["eta"] = None
            self._save(live_job)
            self._enqueue(live_job, live_job.get("fmt"), live_job.get("headers"))
            return self.get(job_id)
        return self._requeue(src)

    def retry(self, job_id: str,
              patch: dict | None = None) -> dict:
        """Re-run a terminal job as a new one, optionally with edits.

        `patch` may carry {fmt, preset, overrides, raw_args}: a site that
        answered 403 for one format often works with another, and re-running
        the exact same failing request just loops (v0.22.0 review #11).
        """
        self._wait_not_running(job_id, "retrying")
        src = self.get(job_id)
        if src["status"] not in ("error", "interrupted", "cancelled", "paused"):
            raise ValueError(f"cannot retry job in status '{src['status']}'")
        return self._requeue(src, patch)

    def _requeue(self, src: dict, patch: dict | None = None) -> dict:
        """Create a new job from an old row, with optional edits applied.

        A row keeps one lane — a preset or a raw format, never both (`create`
        refuses that) — so an edit that names one clears the other instead of
        handing `create` a contradiction (v0.32.1 audit). A preset that
        expands to no intent (a pure bundle) clears the lane just the same.
        """
        # v0.46.10 audit A/F2: claim the row under the lock BEFORE building
        # the successor — two concurrent resumes used to both pass this
        # check (each on its own unlocked snapshot) and queue two writers on
        # the same .part file (live repro: two successors, replaced_by None)
        with self._lock:
            live_src = self._jobs.get(src["id"])
            if live_src is None:
                raise ValueError("that job is gone")
            if live_src.get("replaced_by"):
                raise ValueError(
                    "this job already has a newer attempt — open that one")
            if live_src.get("_requeue_claim"):
                # another resume/retry is building its successor right now:
                # a second builder would be a second writer on the same .part
                raise ValueError(
                    "this job is already being resumed — open the new attempt")
            claimed = uuid.uuid4().hex[:12]
            live_src["_requeue_claim"] = claimed
        patch = dict(patch or {})
        # an edit that names overrides REPLACES them: merging could never
        # clear a failed override ({} merged over the old set is the old
        # set; v0.45.17 audit B/F6)
        if "overrides" in patch:
            overrides = patch.get("overrides") or None
        else:
            overrides = src.get("overrides") or None
        fmt = patch.get("fmt", src.get("fmt"))
        preset = patch.get("preset", src.get("preset"))
        if "fmt" in patch and "preset" not in patch:
            preset = None               # a raw format asked for by name
        if "preset" in patch and "fmt" not in patch:
            fmt = None
        try:
            job = self.create(src["url"],
                              fmt=fmt,
                              extra_headers=patch.get("headers", src.get("headers")),
                              xor_key=src.get("xor_key"),
                              preset=preset,
                              playlist_items=src.get("playlist_items"),
                              raw_args=patch.get("raw_args", src.get("raw_args")),
                              overrides=overrides,
                              download_dir=src.get("download_dir"),
                              partials=src.get("partials"),
                              # the route, not just the file (v0.50.1): a
                              # resumed sniffed job must still know the page
                              # it came from
                              page_url=src.get("page_url"))
        except BaseException:
            # a failed build must not leave the claim set: the row would
            # look "being resumed" forever (queue full, bad patch)
            with self._lock:
                live_src2 = self._jobs.get(src["id"])
                if (live_src2 is not None
                        and live_src2.get("_requeue_claim") == claimed):
                    live_src2.pop("_requeue_claim", None)
            raise
        # The successor owns everything on disk now: the source row keeps its
        # story (error, progress) but loses its claim on files — trashing the
        # stale card later must not take the successor's finished download
        # with it (v0.40.10 audit; pause→resume reproduced the data loss).
        live = None
        with self._lock:
            live = self._jobs.get(src["id"])
            if live is not None and live.get("_requeue_claim") == claimed:
                live["filepath"] = None
                live["partials"] = None
                live["files"] = None
                # one row, one successor: a second resume/retry of the same
                # paused row used to queue a second writer on the same
                # .part file (v0.45.17 audit B/F2)
                live["replaced_by"] = job["id"]
                live.pop("_requeue_claim", None)
            elif live is not None:
                # unreachable with the fail-fast claim above; stay loud
                raise ValueError(
                    "this job already has a newer attempt — open that one")
        if live is not None:
            self._save(live)
        return job

    def clear_completed(self) -> int:
        """Forget completed jobs (their files are gone after /files/clear).

        Errored/cancelled rows stay so they can still be retried.
        """
        with self._lock:
            gone = [jid for jid, j in self._jobs.items()
                    if j["status"] == "completed"]
            for jid in gone:
                self._jobs.pop(jid, None)
        if gone:
            # the same rule as deleting one row: the DB work happens under the
            # database lock, and the ids join `_deleted` in that same section
            # so a write that was already in flight cannot bring a cleared row
            # back (`_save` checks that set under the same lock)
            with self._db_lock, self._con:
                self._deleted.update(gone)
                self._persisted_ids.difference_update(gone)
                self._con.execute(
                    "DELETE FROM jobs WHERE status = 'completed'")
        return len(gone)

    # -- renaming a finished download (v0.47.7) ---------------------------
    _WIN_BAD = '<>:"/\\|?*'
    _WIN_RESERVED = frozenset({"con", "prn", "aux", "nul",
                               *(f"com{i}" for i in range(1, 10)),
                               *(f"lpt{i}" for i in range(1, 10))})

    @classmethod
    def check_name(cls, name: str) -> str:
        """A name Windows accepts and the card can show (v0.47.7)."""
        clean = (name or "").strip()
        if not clean:
            raise ValueError("the name cannot be empty")
        if len(clean) > 150:
            raise ValueError("the name is too long — keep it under 150 characters")
        if any(c in cls._WIN_BAD for c in clean) or any(ord(c) < 32 for c in clean):
            raise ValueError('the name cannot contain \\ / : * ? " < > |')
        if clean != clean.rstrip(". "):
            raise ValueError("the name cannot end with a dot or a space")
        if clean.split(".")[0].lower() in cls._WIN_RESERVED:
            raise ValueError("that name is reserved by Windows — pick another")
        return clean

    # -- what "this download only" does after the bytes land (v0.47.29) -----
    def _apply_finish_meta(self, job: dict) -> None:
        """Rename, tag and/or split a finished download.

        Everything here is optional and per-job (`overrides.meta_title`,
        `.meta_artist`, `.split_chapters`, `.chapters`). It runs once, after
        the files are known, and every step is guarded: a missing ffmpeg or a
        refused rename must leave a playable file behind, never a broken row.
        """
        ov = job.get("overrides") or {}
        title = str(ov.get("meta_title") or "").strip()
        artist = str(ov.get("meta_artist") or "").strip()
        chapters = ov.get("chapters") or []
        split = bool(ov.get("split_chapters")) and bool(chapters)
        primary = Path(str(job.get("filepath"))) if job.get("filepath") else None
        if primary is None or not primary.exists():
            return

        if title and not split:
            try:
                self._retitle(job, title)
                primary = Path(str(job["filepath"]))
            except Exception as e:  # noqa: BLE001
                job["note"] = "; ".join(filter(None, [job.get("note"),
                                                      f"could not rename: {e}"]))
        elif title and split:
            # the sections are named from the file they are cut out of, so the
            # rename has to happen BEFORE the cut (the owner asked for this
            # title on every chapter)
            try:
                self._retitle(job, title)
                primary = Path(str(job["filepath"]))
            except Exception as e:  # noqa: BLE001
                job["note"] = "; ".join(filter(None, [job.get("note"),
                                                      f"could not rename: {e}"]))

        made: list[Path] = []
        if split:
            try:
                made = self._split_chapters(primary, chapters)
            except Exception as e:  # noqa: BLE001 - the file is already good
                job["note"] = "; ".join(filter(None, [job.get("note"),
                                                      f"could not split by chapters: {e}"]))
                made = []
            if made:
                # the source is what the sections were cut from: leaving it
                # would orphan a file the row no longer owns (delete missed
                # it, and the next download of the same URL saw "already on
                # disk") — so it goes once every section exists
                try:
                    src_path = Path(str(job.get("filepath")))
                    if src_path.exists() and src_path not in made:
                        src_path.unlink()
                except OSError:
                    pass
                keep = [p for p in (job.get("files") or [])
                        if Path(str(p)).suffix.lower() in self.SIDECAR_SUFFIXES
                        and Path(str(p)).exists()]
                job["files"] = [str(x) for x in made] + [str(p) for p in keep]
                job["filepath"] = str(made[0])
                job["note"] = "; ".join(filter(None, [
                    job.get("note"), f"split into {len(made)} chapter files"]))
                primary = made[0]

        if title or artist:
            targets = [Path(str(x)) for x in (job.get("files") or [])] or [primary]
            for f in targets:
                try:
                    if f.exists():
                        self._write_tags(f, title, artist)
                except Exception as e:  # noqa: BLE001
                    job["note"] = "; ".join(filter(None, [
                        job.get("note"), f"could not write tags on {f.name}: {e}"]))
                    break

    def _retitle(self, job: dict, title: str) -> None:
        """Rename the download and its sidecars, keeping the [id] that makes
        two takes of the same video distinguishable."""
        primary = Path(str(job["filepath"]))
        stem = primary.stem
        tag = ""
        m = re.search(r"\[([^\]]{1,32})\]\s*$", stem)
        if m:
            tag = f" [{m.group(1)}]"
        if tag and title.rstrip().endswith(tag):
            title = title.rstrip()[: -len(tag)].rstrip()
        clean = self.check_name(title + tag)
        if clean == primary.stem:
            return
        files = [Path(str(p)) for p in (job.get("files") or []) if p] or [primary]
        if primary not in files:
            files.insert(0, primary)
        for side in self._sidecars_for(primary):
            if side not in files:
                files.append(side)
        moves = []
        for p in files:
            if not p.exists():
                continue
            if not (p.name == stem + p.suffix or p.name.startswith(stem + ".")):
                continue                      # not this download's stem
            dst = p.with_name(clean + p.name[len(stem):])
            if dst.exists() and not _same_file(p, dst):
                raise ValueError(f"{dst.name} is already there")
            moves.append((p, dst))
        done = []
        try:
            for src, dst in moves:
                src.rename(dst)
                done.append((src, dst))
        except OSError:
            for src, dst in reversed(done):
                try:
                    dst.rename(src)
                except OSError:
                    pass
            raise
        job["filepath"] = str(Path(str(job["filepath"])).with_name(
            primary.name.replace(stem, clean, 1)))
        moved = {src for src, _ in moves}
        # new paths for what moved, untouched paths for what did not (a
        # sidecar that was not ours to rename must survive in the list, or a
        # later delete leaves it behind)
        job["files"] = [str(dst) for _, dst in moves] + [
            str(p) for p in files if p not in moved]
        job["title"] = title          # the row shows the name, not the [id]
        self._save(job)

    def _write_tags(self, path: Path, title: str, artist: str) -> None:
        """Rewrite title/artist in place with a stream copy (one fast pass)."""
        from .cut import ffmpeg_exe

        exe = ffmpeg_exe()
        if not exe:
            raise RuntimeError("no ffmpeg on this machine")
        tmp = path.with_name(path.stem + ".tagtmp" + path.suffix)
        # -map 0 keeps secondary audio and subtitle tracks: ffmpeg's default
        # selection takes one stream per type and would drop them
        cmd = [exe, "-y", "-v", "error", "-i", str(path), "-map", "0",
               "-c", "copy"]
        if title:
            cmd += ["-metadata", f"title={title}"]
        if artist:
            cmd += ["-metadata", f"artist={artist}",
                    "-metadata", f"album_artist={artist}"]
        cmd.append(str(tmp))
        try:
            proc = __import__("subprocess").run(cmd, capture_output=True, text=True,
                                                timeout=180)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        if (proc.returncode != 0 or not tmp.exists()
                or tmp.stat().st_size == 0):
            tmp.unlink(missing_ok=True)
            raise RuntimeError((proc.stderr or "ffmpeg failed").strip().splitlines()[-1]
                               if proc.stderr else "ffmpeg wrote nothing")
        try:
            os.replace(tmp, path)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

    def _split_chapters(self, src: Path, chapters: list) -> list[Path]:
        """Cut the finished file at its chapters, one stream copy per section."""
        from .cut import ffmpeg_exe

        exe = ffmpeg_exe()
        if not exe:
            raise RuntimeError("no ffmpeg on this machine")
        out: list[Path] = []
        base = src.stem
        # what the file actually holds: a chapter that starts past the end is
        # a note, not an empty file (and an end past it is clamped)
        duration = 0.0
        try:
            probe = __import__("subprocess").run(
                [exe.replace("ffmpeg", "ffprobe"), "-v", "error", "-show_entries",
                 "format=duration", "-of", "default=nw=1:nk=1", str(src)],
                capture_output=True, text=True, timeout=60)
            duration = float((probe.stdout or "0").strip() or 0)
        except Exception:  # noqa: BLE001 - unknown length: let ffmpeg decide
            duration = 0.0
        for i, row in enumerate(chapters, 1):
            start, end = float(row[0]), float(row[1])
            if duration > 0:
                if start >= duration - 0.05:
                    continue
                end = min(end, duration)
            name = str(row[2] if len(row) > 2 else "").strip() or f"chapter {i:02d}"
            name = re.sub(r'[\\/:*?"<>|]+', "-", name).strip(" .") or f"chapter {i:02d}"
            # the whole stem must stay inside check_name's 150 characters:
            # a base plus a long chapter title used to walk past it
            room = max(12, 150 - len(base) - 12)
            name = name[:room].strip(" .") or f"chapter {i:02d}"
            dst = src.with_name(f"{base} - {i:02d} - {name}{src.suffix}")
            n = 2
            while dst.exists():
                dst = src.with_name(f"{base} - {i:02d} - {name} ({n}){src.suffix}")
                n += 1
            proc = __import__("subprocess").run(
                [exe, "-y", "-v", "error", "-ss", f"{start:.3f}",
                 "-t", f"{max(0.1, end - start):.3f}", "-i", str(src),
                 "-map", "0",           # a second audio language or subtitle
                                        # track is not the cut's to drop
                 "-c", "copy", "-avoid_negative_ts", "make_zero", str(dst)],
                capture_output=True, text=True, timeout=600)
            if proc.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
                dst.unlink(missing_ok=True)
                for kept in out:            # do not leave half a set behind
                    kept.unlink(missing_ok=True)
                raise RuntimeError((proc.stderr or "ffmpeg split failed")
                                   .strip().splitlines()[-1])
            out.append(dst)
        if not out:
            raise ValueError("no chapter fits inside the file")
        return out

    def rename_job(self, job_id: str, name: str) -> dict:
        """Rename a finished download — the file and its sidecars together.

        The STEM is what changes: `Movie.mp4`, `Movie.en.srt` and `Movie.jpg`
        all follow, keeping their suffix (and the language tag) — renaming
        the video alone would orphan its subtitles. Only a completed row may
        be renamed, a collision is a refusal (never an overwrite), and a
        half-done move is rolled back.
        """
        try:
            job = self.get(job_id)
        except KeyError:
            raise KeyError(job_id) from None
        if job.get("status") != "completed":
            raise ValueError("only a finished download can be renamed")
        clean = self.check_name(name)
        files = [Path(str(p)) for p in (job.get("files") or []) if p]
        primary = Path(str(job["filepath"])) if job.get("filepath") else None
        if primary is not None and primary.suffix and primary not in files:
            files.insert(0, primary)
        if not files:
            raise ValueError("this row has no file on disk to rename")
        if primary is None or not primary.suffix:
            primary = next((p for p in files
                            if p.suffix.lower() not in self.SIDECAR_SUFFIXES),
                           files[0])
        stem = primary.stem
        if stem == clean:
            return job
        moves: list[tuple[Path, Path]] = []
        for p in files:
            if not p.exists():
                continue
            if p.name != stem + p.suffix and not p.name.startswith(stem + "."):
                continue                      # not this download's stem
            target = p.with_name(clean + p.name[len(stem):])
            if target.exists():
                raise ValueError(
                    f'a file named "{target.name}" is already there — '
                    "pick another name")
            moves.append((p, target))
        if not moves:
            raise ValueError("this download's files are no longer on disk")
        done: list[tuple[Path, Path]] = []
        try:
            for src, dst in moves:
                src.rename(dst)
                done.append((src, dst))
        except OSError as e:
            for src, dst in reversed(done):
                try:
                    dst.rename(src)
                except OSError:
                    pass
            if (getattr(e, "winerror", None) in (32, 33)
                    or e.errno in (errno.EACCES, errno.EBUSY)):
                raise ValueError(
                    "another app has this file open — close it and try "
                    "again") from None
            raise ValueError(f"could not rename: {e}") from None
        moved = dict(done)
        job["files"] = [str(moved.get(Path(str(p)), Path(str(p))))
                        for p in (job.get("files") or [])]
        if job.get("filepath"):
            job["filepath"] = str(moved.get(Path(str(job["filepath"])),
                                            Path(str(job["filepath"]))))
        job["title"] = clean
        self._save(job)
        return job

    # -- deleting one download (the trash button) -------------------------
    SIDECAR_SUFFIXES = (".info.json", ".description", ".annotations.xml",
                        ".jpg", ".jpeg", ".png", ".webp", ".vtt", ".srt",
                        ".ass", ".lrc", ".live_chat.json")
    # no bare ".json": that is a user-document name, not a yt-dlp artifact
    # (yt-dlp writes .info.json) — deleting a job once took a user's
    # presentation.json with it (v0.45.17 audit B/F1)
    # the sidecars that carry language tags (`Name.en.vtt`): see the tagged
    # pass in `_sidecars_for`
    SUBTITLE_SUFFIXES = (".vtt", ".srt", ".ass", ".lrc")

    def _require_inside(self, path: Path, job: dict | None = None) -> None:
        """A job row is not a licence to delete arbitrary paths.

        Allowed: anything inside the engine's current download folder, or
        inside the folder the job was created under (`job["download_dir"]`).
        The second root matters because changing the download folder in
        Settings used to make every earlier download undeletable — the file
        was "outside the download folder" for ever after (v0.21.2 audit).
        """
        roots = [Path(self.download_dir)]
        recorded = (job or {}).get("download_dir")
        if recorded:
            roots.append(Path(str(recorded)))
        try:
            resolved = path.resolve()
        except OSError:
            resolved = None
        for root in roots:
            try:
                if resolved is not None and resolved.is_relative_to(root.resolve()):
                    return
            except OSError:
                continue
        raise PermissionError(
            f"refusing to use {path}: it is outside the download folder")

    def _sidecars_for(self, path: Path) -> list[Path]:
        out: list[Path] = []
        for suffix in self.SIDECAR_SUFFIXES:
            sidecar = path.with_name(path.stem + suffix)
            if sidecar.exists() and sidecar.is_file() and sidecar != path:
                out.append(sidecar)
        # Language-tagged subtitles share no stem with the video: yt-dlp
        # writes `Name.en.vtt`, and the srt convertor leaves only the renamed
        # `Name.en.srt` — the hook only ever saw the `.vtt`, so deleting the
        # job left the `.srt` behind (v0.32.1 audit). One directory pass; the
        # tag must look like a language, so `Name.2.vtt` is left alone.
        try:
            entries = list(path.parent.iterdir())
        except OSError:
            return out
        stem = path.stem
        for cand in entries:
            if cand == path or cand in out or not cand.is_file():
                continue
            name = cand.name
            if not name.startswith(stem):
                continue
            for suffix in self.SUBTITLE_SUFFIXES:
                if name.endswith(suffix):
                    if _LANG_TAG_RE.fullmatch(name[len(stem):-len(suffix)]):
                        out.append(cand)
                    break
        return out

    def _partials_for(self, path: Path) -> list[Path]:
        """yt-dlp's work-in-progress files hang off the FULL name, not the
        stem: `clip.mp4` in flight is `clip.mp4.part` (and `.ytdl`). The
        v0.21.2 audit found cancelled downloads keeping both forever."""
        out: list[Path] = []
        for suffix in (".part", ".ytdl", ".part-Frag0", ".temp"):
            cand = path.with_name(path.name + suffix)
            if cand.exists() and cand.is_file():
                out.append(cand)
        return out

    def _job_file_targets(self, job: dict) -> list[Path]:
        """The files a job owns: its path plus sidecars sharing its stem.

        A playlist job's filepath is the download *folder*, so what it owns is
        the list it recorded while downloading (`files`) — never whatever
        happens to be in that folder. The v0.21.1 audit found the trash button
        on a playlist row deleting every other job's downloads; a row from
        before per-file tracking deletes nothing (the note in `delete_job`
        says so) rather than emptying a shared folder.
        """
        listed = [Path(str(p)) for p in (job.get("files") or []) if p]
        raw = job.get("filepath")
        if raw and not listed:
            path = Path(str(raw))
            if not path.is_dir():
                listed = [path]
        parts = [Path(str(p)) for p in (job.get("partials") or []) if p]
        if not listed and not parts:
            return []
        out: list[Path] = []
        for p in listed:
            self._require_inside(p, job)
            if p.is_file():
                out.append(p)
                out.extend(self._sidecars_for(p))
            out.extend(self._partials_for(p))
        # the entries `files` never learned: a cancelled playlist's in-flight
        # target lives only in `partials`, and its `.part` is exactly what a
        # delete must not leave behind (v0.26.0)
        for p in parts:
            self._require_inside(p, job)
            out.extend(self._partials_for(p))
        return out

    def delete_job(self, job_id: str) -> dict:
        """Delete one download: its file, its sidecars, and its row.

        Refuses while the job is still running (cancel first) and for files
        that live outside the download folder — deleting is one-way, so the
        refusal is the feature.
        """
        try:
            job = self.get(job_id)
        except KeyError:
            raise KeyError(job_id) from None
        # cancel is cooperative: the worker returns at its next hook, and
        # its file handles close a beat later. Deleting used to race that
        # window (unlink-while-writing; v0.45.17 audit B/F7) — now the
        # delete waits briefly for the worker to leave before it touches
        # any file, and still refuses a job that genuinely needs a cancel.
        deadline = time.monotonic() + 15
        soft = time.monotonic() + 5
        while True:
            with self._lock:
                live = job_id in self._running
            status = job.get("status")
            blocked = status in ("queued", "downloading", "merging") or live
            if not blocked:
                break
            # A row whose status is no longer active is either unwinding
            # (still ticking, maybe still writing) or wedged (silent on a
            # dead socket). Only the SILENT one may skip the wait — a
            # worker mid-unwind can still create a `.part` after the file
            # scan and the delete would leave it behind (CI caught exactly
            # that on a slow runner, 2026-10-08). Waiting 15 s behind a
            # truly wedged worker made the row effectively undeletable,
            # so silence is the fast path.
            if status not in ACTIVE_STATUSES and time.monotonic() > soft:
                tick = self._last_tick.get(job_id)
                if tick is None or time.monotonic() - tick > STALE_TICK_WAIT:
                    break
            if not live or time.monotonic() > deadline:
                raise ValueError("cancel this download before deleting it")
            time.sleep(0.2)
        targets = self._job_file_targets(job)
        deleted = freed = 0
        for p in targets:
            try:
                if p.is_dir():
                    p.rmdir()
                else:
                    freed += p.stat().st_size
                    p.unlink()
                    deleted += 1
            except OSError:
                pass
        # a playlist that wrote into its own subfolder leaves it behind empty;
        # only a parent strictly INSIDE one of the roots is fair game — the
        # roots themselves are never removed, or a Settings folder change
        # would let deleting a job take the previous download folder with it
        # (v0.32.1 audit, extending the v0.21.2 fix below)
        roots = []
        for r in (Path(self.download_dir), job.get("download_dir")):
            if not r:
                continue
            try:
                resolved_root = Path(str(r)).resolve()
            except OSError:
                continue
            if resolved_root not in roots:
                roots.append(resolved_root)
        for p in {t.parent for t in targets}:
            # resolve BOTH sides: with a relative download_dir (or a symlinked
            # one) the unresolved parent never compared equal to the resolved
            # root, so this removed the download folder itself (v0.21.2 audit)
            try:
                p_resolved = p.resolve()
            except OSError:
                continue
            if any(p_resolved == r for r in roots):
                continue                    # a root itself: never remove it
            if not any(p_resolved.is_relative_to(r) for r in roots):
                continue                    # outside every root: not ours
            try:
                p_resolved.rmdir()
            except OSError:
                pass
        note = None
        if not targets and job.get("filepath"):
            if Path(str(job["filepath"])).is_dir() and not job.get("files"):
                note = ("files kept: this row predates per-file tracking, so "
                        "only the row was removed — clean the folder in "
                        "Settings when you want it gone")
        with self._lock:
            self._jobs.pop(job_id, None)
        # The row goes under the database lock, and `_deleted` is stamped in the
        # same section: `_save` (the worker thread) checks that set under the
        # same lock, so a late write can neither commit in the middle of this
        # transaction — `sqlite3.OperationalError: cannot commit - no
        # transaction is active`, which is how CI caught this on Python 3.10 —
        # nor slip past the check and bring the row back.
        with self._db_lock, self._con:
            self._deleted.add(job_id)
            self._persisted_ids.discard(job_id)
            self._con.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        if self._disk_blocked_dirs:
            self.recheck_disk()
        out = {"deleted": deleted, "freed_bytes": freed,
               "filepath": job.get("filepath")}
        if note:
            out["note"] = note
        return out

    def resume_interrupted(self) -> list[str]:
        """Re-queue jobs marked 'interrupted' (e.g. killed mid-download).

        Restarts them in place — same job id, progress reset — so a process
        death (swipe-away, low-memory kill) doesn't strand downloads.
        Returns the resumed job ids.
        """
        with self._lock:
            stale = [j for j in self._jobs.values()
                     if j["status"] == "interrupted"]
        resumed: list[str] = []
        for job in stale:
            with self._lock:
                job["status"] = "queued"
                job["error"] = None
                job["progress"] = {"downloaded_bytes": 0, "total_bytes": None,
                                   "speed": None, "eta": None}
            self._save(job)
            self._enqueue(job, job.get("fmt"), job.get("headers"))
            resumed.append(job["id"])
        return resumed

    # -- runtime tuning ----------------------------------------------------
    def set_download_dir(self, path) -> None:
        """New jobs land in `path`; in-flight jobs keep their original dir."""
        self.download_dir = Path(path)
        self.download_dir.mkdir(parents=True, exist_ok=True)

    def set_capacity(self, n: int) -> None:
        """Live-adjust how many jobs may run at once (wakes waiters)."""
        with self._cap_cv:
            self._capacity = max(1, int(n))
            self._cap_cv.notify_all()

    def set_skip_duplicates(self, enabled: bool) -> None:
        """Live-toggle duplicate skipping for runs that have not checked yet."""
        self._skip_duplicates = bool(enabled)

    def _ensure_workers(self) -> None:
        """Start the pool once, at the first queued job."""
        with self._lock:
            if self._workers:
                return
            for i in range(POOL_SIZE):
                t = threading.Thread(target=self._worker_loop,
                                     name=f"suravidl-job-{i}", daemon=True)
                t.start()
                self._workers.append(t)
            w = threading.Thread(target=self._stall_watch,
                                 name="suravidl-stall-watch", daemon=True)
            w.start()

    def _enqueue(self, job: dict, fmt: str | None,
                 extra_headers: dict | None) -> None:
        """Hand a job to the pool: one deque entry, no thread of its own."""
        self._ensure_workers()
        with self._cap_cv:
            self._pending.append((job, fmt, extra_headers))
            self._cap_cv.notify_all()

    def _run(self, job: dict, fmt: str | None, extra_headers: dict | None) -> None:
        """One job, one call — the seam the pool invokes per queued item
        (tests stub it to keep the network out of their fixtures)."""
        self._execute(job, fmt, extra_headers)

    # -- disk space blocking and re-checking ------------------------------
    @staticmethod
    def _dir_key(path: Path | str) -> str:
        return os.path.normcase(os.path.abspath(str(path)))

    def _mark_dir_blocked(self, target_dir: Path | str,
                          needed: int = DISK_FLOOR_BYTES) -> None:
        key = self._dir_key(target_dir)
        need = max(DISK_FLOOR_BYTES, int(needed or 0))
        with self._cap_cv:
            self._disk_blocked_dirs[key] = max(
                self._disk_blocked_dirs.get(key, 0), need
            )
            self._cap_cv.notify_all()

    def _unblock_dir(self, target_dir: Path | str) -> None:
        key = self._dir_key(target_dir)
        with self._cap_cv:
            self._disk_blocked_dirs.pop(key, None)
            self._cap_cv.notify_all()

    def _is_dir_blocked(self, target_dir: Path | str) -> bool:
        key = self._dir_key(target_dir)
        with self._cap_cv:
            return key in self._disk_blocked_dirs

    def _pause_for_disk(self, job: dict, target_dir: Path, *,
                        needed: int = DISK_FLOOR_BYTES,
                        free: int | None = None,
                        enospc: bool = False) -> None:
        if free is None:
            free = _disk_free(target_dir)
        needed = max(DISK_FLOOR_BYTES, int(needed or 0))
        note = _disk_note(target_dir, free, needed, enospc=enospc)
        with self._lock:
            if job.get("status") in ("cancelled", "paused"):
                return
            job["_disk_needed"] = needed
            self._publish_terminal(
                job, status="paused", paused_reason="disk",
                error=None, note=note,
            )
        self._mark_dir_blocked(target_dir, needed)

    def disk_status(self) -> dict:
        """Cheap disk summary for /health: one disk_usage call, no walk."""
        free = _disk_free(self.download_dir)
        with self._lock:
            blocked = sum(
                1 for j in self._jobs.values()
                if j.get("status") == "paused"
                and j.get("paused_reason") == "disk"
                and not j.get("replaced_by")
            )
        return {
            "free_bytes": free,
            "floor_bytes": DISK_FLOOR_BYTES,
            "blocked": blocked,
        }

    def recheck_disk(self) -> list[str]:
        """Re-check disk-blocked folders and auto-resume disk-paused jobs."""
        with self._cap_cv:
            blocked_dirs = dict(self._disk_blocked_dirs)
        with self._lock:
            disk_paused = [
                j for j in self._jobs.values()
                if j.get("status") == "paused"
                and j.get("paused_reason") == "disk"
                and not j.get("replaced_by")
            ]
        if not blocked_dirs and not disk_paused:
            return []

        by_dir: dict[str, tuple[Path, list[dict], int]] = {}
        for key, need in blocked_dirs.items():
            by_dir[key] = (Path(key), [], max(DISK_FLOOR_BYTES, need))
        for j in disk_paused:
            d = Path(str(j.get("download_dir") or self.download_dir))
            key = self._dir_key(d)
            need = max(DISK_FLOOR_BYTES, int(j.get("_disk_needed") or 0))
            if key in by_dir:
                sample, lst, cur_need = by_dir[key]
                # keep the original un-normalized folder string for notes
                lst.append(j)
                by_dir[key] = (d if lst else sample, lst, max(cur_need, need))
            else:
                by_dir[key] = (d, [j], need)

        resumed: list[str] = []
        for key, (sample_dir, jobs_in_dir, need) in by_dir.items():
            free = _disk_free(sample_dir)
            if free is None or free < need:
                for j in jobs_in_dir:
                    d = Path(str(j.get("download_dir") or sample_dir))
                    j_need = max(DISK_FLOOR_BYTES, int(j.get("_disk_needed") or 0))
                    new_note = _disk_note(d, free, j_need)
                    with self._lock:
                        if (j.get("status") == "paused"
                                and j.get("paused_reason") == "disk"
                                and j.get("note") != new_note):
                            j["note"] = new_note
                            changed = True
                        else:
                            changed = False
                    if changed:
                        self._save(j)
                continue

            with self._cap_cv:
                self._disk_blocked_dirs.pop(key, None)
                self._cap_cv.notify_all()

            for j in jobs_in_dir:
                with self._lock:
                    if j["id"] in self._running:
                        continue
                    if (j.get("status") != "paused"
                            or j.get("paused_reason") != "disk"):
                        continue
                    j["status"] = "queued"
                    j["paused_reason"] = None
                    j["error"] = None
                    j.pop("_disk_needed", None)
                    if (j.get("note") or "").startswith("waiting for space"):
                        j["note"] = None
                    j["progress"]["speed"] = None
                    j["progress"]["eta"] = None
                self._save(j)
                self._enqueue(j, j.get("fmt"), j.get("headers"))
                resumed.append(j["id"])
        return resumed

    def _next_unblocked(self):
        """Pop the first queued item whose folder is not blocked (under _cap_cv)."""
        for idx, item in enumerate(self._pending):
            job = item[0]
            key = self._dir_key(job.get("download_dir") or self.download_dir)
            if key not in self._disk_blocked_dirs:
                del self._pending[idx]
                return item
        return None

    def _worker_loop(self) -> None:
        """One pool thread: take the next queued job when a slot is free."""
        while True:
            with self._cap_cv:
                while True:
                    if self._pending and self._active < self._capacity:
                        picked = self._next_unblocked()
                        if picked is not None:
                            job, fmt, extra_headers = picked
                            self._active += 1
                            break
                    self._cap_cv.wait()
            with self._lock:
                self._running.add(job["id"])
            try:
                self._run(job, fmt, extra_headers)
            except Exception:  # noqa: BLE001 - a worker must survive a bad job
                pass
            finally:
                with self._lock:
                    was_running = job["id"] in self._running
                    self._running.discard(job["id"])
                    self._last_tick.pop(job["id"], None)
                if was_running:
                    with self._cap_cv:
                        self._active -= 1
                        self._cap_cv.notify_all()
                # a reaped slot (the stall watch freed it and spawned a
                # spare) is not decremented again: double-counting would
                # inflate the capacity the user set

    def _stall_watch(self) -> None:
        """Fail jobs whose source stopped producing anything.

        Only the ROW is rewritten (the worker thread may be wedged in a
        read it cannot interrupt); a transfer that recovers and completes
        later still lands as 'completed' on its final save.
        """
        while True:
            time.sleep(STALL_POLL)
            now = time.monotonic()
            with self._lock:
                running = list(self._running)
            for jid in running:
                with self._lock:
                    job = self._jobs.get(jid)
                    # only the network phase can stall on a silent source;
                    # a merge is local compute and may legitimately run
                    # for many minutes without an event
                    if not job or job.get("status") != "downloading":
                        continue
                    # a live recording is exempt (v0.46.1): a stream between
                    # segments is quiet by nature, and killing the row would
                    # throw away a recording that is working
                    if job.get("live"):
                        continue
                    tick = self._last_tick.get(jid)
                    if tick is not None and now - tick <= STALL_LIMIT:
                        continue
                    self._publish_terminal(
                        job, status="error",
                        error=(f"the source stopped sending data — no "
                               f"progress for {int(STALL_LIMIT)}s; "
                               "the download was stopped"))
                    self._last_tick[jid] = now
                self._save(job)
                self._reap_stalled(jid)
            try:
                self.recheck_disk()
            except Exception:  # noqa: BLE001 - watchdog must keep ticking
                pass

    def _reap_stalled(self, jid: str) -> None:
        """Free a stalled worker's slot and put a spare on duty.

        A wedged thread cannot be killed in Python, and its capacity slot
        would otherwise stay eaten for the life of the process: after two
        stalls the whole queue stops moving — jobs sit at "queued" and
        nothing runs them (the phone's exact shape after a night of
        stalls, 2026-10-08). The zombie thread stays parked (one thread
        and one socket — harmless); the pool replaces it. The worker's
        own `finally` checks membership first, so the slot is never
        counted twice.
        """
        with self._cap_cv:
            with self._lock:
                reaped = jid in self._running
                self._running.discard(jid)
                self._last_tick.pop(jid, None)
            if reaped:
                self._active = max(0, self._active - 1)
                t = threading.Thread(target=self._worker_loop,
                                     name="suravidl-job-spare", daemon=True)
                t.start()
                self._workers.append(t)
            self._cap_cv.notify_all()

    def _path_belongs_to(self, path, video_id) -> bool:
        """Is the file at *path* demonstrably *video_id*'s? (v0.46.17)

        The namesake round's owner oracle, shared by the skip escape and
        the remux guard: a pre-existing file counts as this video's only
        when its own name wears the id, or a queue row that names it
        carries the same id. Anything else — another video's file, or a
        file no row claims — must never be silently skipped or replaced.
        """
        try:
            path = str(path or "")
            vid = str(video_id or "")
            if not path or not vid:
                return False
            from .download_opts import short_id

            if f"[{short_id(vid)}]" in os.path.basename(path):
                return True
            key = os.path.normcase(path)
            for other in list(self._jobs.values()):
                owned = list(other.get("files") or [])
                if other.get("filepath"):
                    owned.append(other["filepath"])
                if any(os.path.normcase(str(f)) == key for f in owned):
                    return (other.get("video_id") or "") == vid
        except Exception:  # noqa: BLE001 — bookkeeping must never kill a job
            return False
        return False

    def _escape_namesake(self, opts: dict, existing: str, info: dict,
                         job: dict, run_url: str | None = None) -> dict | None:
        """A name owned by a DIFFERENT video is not "already downloaded".

        yt-dlp skips any existing output and reports the skip honestly —
        but when the file at that name belongs to another video (two
        videos, one title, one filename), the asked-for download silently
        never happens. v0.46.17 "the namesake": the download is re-run
        ONCE under a template that wears the site's id, so the older file
        is left exactly as it is and the new video lands beside it.
        Returns the re-run's info dict on success, None when the skip
        should stand (the file is this video's, or nothing can change).
        """
        vid = str(info.get("id") or "")
        if not existing or not vid:
            return None
        if self._path_belongs_to(existing, vid):
            return None                 # this video's own file — the skip stands
        from .download_opts import disambiguating_template

        outtmpl = opts.get("outtmpl")
        if isinstance(outtmpl, dict):
            variant = disambiguating_template(outtmpl.get("default") or "")
            if not variant:
                return None
            outtmpl = {**outtmpl, "default": variant}
        else:
            variant = disambiguating_template(outtmpl or "")
            if not variant:
                return None
            outtmpl = variant
        print(f"[namesake] “{Path(existing).name}” belongs to a different "
              "video — re-running with the id in the name", flush=True)
        info2 = extract_info({**opts, "outtmpl": outtmpl},
                             run_url or job["url"],
                             download=True, retry_refresh=True) or {}
        if info2.get("_type") == "playlist" or not info2.get("requested_downloads"):
            return None
        req2 = (info2.get("requested_downloads") or [{}])[0]
        if req2.get("__real_download") is False:
            return None                 # the variant is taken too — skip stands
        landed = Path(str(req2.get("filepath") or info2.get("filepath") or ""))
        job["note"] = (f"the name “{Path(existing).name}” already belonged "
                       f"to a different video — saved beside it as "
                       f"“{landed.name}”")
        return info2

    @staticmethod
    def _note(job: dict, text: str) -> None:
        job["note"] = "; ".join(filter(None, [job.get("note"), text]))

    def _ffprobe_exe(self) -> str:
        """The ffprobe that belongs with this engine's ffmpeg.

        Android exports the exact path (SURAVIDL_FFPROBE) because its binaries
        are `libffmpeg.so` / `libffprobe.so`, not `ffmpeg` / `ffprobe` — and a
        sibling guess that only swaps the extension found nothing there, which
        silently turned the whole check off on the phone (found while
        re-reading the change, 2026-11-22).
        """
        env = os.environ.get("SURAVIDL_FFPROBE", "").strip()
        if env and Path(env).is_file():
            return env
        from .cut import ffmpeg_exe

        exe = ffmpeg_exe()
        if exe:
            path = Path(exe)
            sibling = path.with_name(path.name.replace("ffmpeg", "ffprobe"))
            if sibling.is_file():
                return str(sibling)
        return shutil.which("ffprobe") or ""

    def _probe_file(self, path) -> dict | None:
        """What the finished file actually is: its streams and its length.

        One call answers three questions that used to reach the person as a
        "completed" card: is there sound, is there a picture, and is it as long
        as the source said. None when ffprobe cannot answer — never a guess.
        """
        target = Path(str(path or ""))
        if not target.is_file():
            return None
        exe = self._ffprobe_exe()
        if not exe:
            return None
        try:
            p = subprocess.run(
                [exe, "-v", "error", "-show_entries", "stream=codec_type",
                 "-show_entries", "format=duration", "-of", "json", str(target)],
                capture_output=True, text=True, timeout=60)
            if p.returncode != 0:
                return None
            data = json.loads(p.stdout or "{}")
        except Exception:  # noqa: BLE001 - an unanswerable probe is not a verdict
            return None
        kinds = {str(s.get("codec_type") or "")
                 for s in (data.get("streams") or [])}
        try:
            duration = float((data.get("format") or {}).get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0.0
        return {"audio": "audio" in kinds, "video": "video" in kinds,
                "duration": duration or None}

    def _ffprobe_audio(self, path) -> bool | None:
        """Does this file carry a sound track? None when it cannot be asked."""
        probe = self._probe_file(path)
        return None if probe is None else bool(probe["audio"])

    def _should_pin_partial(self, target: Path, partial_path: Path,
                            probe: dict | None, probe_opts: dict) -> bool:
        """True when a phase-1 info dict is a compatible single-file stream
        whose tail bytes match the partial on disk."""
        if not isinstance(probe, dict):
            return False
        if probe.get("_type") == "playlist" or probe.get("entries") is not None:
            return False
        if probe.get("requested_formats"):
            return False
        if "+" in str(probe.get("format_id") or ""):
            return False
        stream_url = str(probe.get("url") or "").strip()
        parsed = urlparse(stream_url)
        if parsed.scheme.lower() not in ("http", "https"):
            return False
        url_path = parsed.path.lower()
        if ".m3u8" in url_path or ".mpd" in url_path or "/manifest" in url_path:
            return False
        info_ext = str(probe.get("ext") or "").strip().lstrip(".").lower()
        part_name = partial_path.name
        if part_name.endswith(".part"):
            part_name = part_name[:-5]
        target_ext = (Path(part_name).suffix or target.suffix).lstrip(".").lower()
        if not info_ext or not target_ext or info_ext != target_ext:
            return False
        return _tail_matches(partial_path, stream_url, probe_opts)

    def _extract_expired_through_page(self, job: dict, opts: dict,
                                      err: BaseException) -> dict | None:
        """The sniffed address died of old age — extract the take via its page.

        A signed CDN link lasts minutes, not a night. When the worker sees
        403/410/expired and the job still remembers the page it came from
        (v0.50.1), yt-dlp is pointed at the page instead, returning the info
        dict so the normal `_execute` pipeline finishes the job. When a `.part`
        is on disk, phase 1 resolves the page stream without downloading and
        phase 2 verifies its tail bytes via a 256-byte range probe before
        pinning `outtmpl` to resume it. Tried once, never a loop.
        """
        page = str(job.get("page_url") or "").strip()
        if not page or page == job.get("url") or job.get("_page_retry"):
            return None
        if not _is_expiry_error(err):
            return None
        job["_page_retry"] = True

        raw_target = job.get("filepath") or next(
            (p for p in reversed(job.get("partials") or []) if p), None)
        target = Path(str(raw_target)) if raw_target else None
        partial_path = None
        if target is not None and target.name:
            prefix = target.stem + "."
            try:
                partial_path = next(
                    (p for p in target.parent.iterdir()
                     if p.name.startswith(prefix) and p.name.endswith(".part")),
                    None)
            except OSError:
                partial_path = None

        retry = dict(opts)
        if job.get("fmt"):
            # a raw format id names a stream on the old address, not on the
            # page: ask the page for its own best instead of failing on a
            # selector it never had
            retry["format"] = "bv*+ba/b"
        retry.pop("download_archive", None)
        page_host = (urlparse(page).hostname or "").lower()
        job_host = (urlparse(str(job.get("url") or "")).hostname or "").lower()
        if retry.get("http_headers") and page_host != job_host:
            cleaned = {
                k: v for k, v in retry["http_headers"].items()
                if str(k).lower() not in ("cookie", "origin", "referer")
            }
            if cleaned:
                retry["http_headers"] = cleaned
            else:
                retry.pop("http_headers", None)

        pinned = False
        if target is not None and target.name and partial_path is not None:
            probe_opts = dict(retry)
            try:
                probe = extract_info(probe_opts, page, download=False)
                if self._should_pin_partial(target, partial_path, probe, probe_opts):
                    # pin the name: yt-dlp resumes a `.part` only when the
                    # target is the same file, and a page names a take
                    # differently than the address did. `%` is literal in a
                    # path but a template in yt-dlp; strip a trailing `.f<id>`
                    # so a split-stream partial does not bake it into the name.
                    stem = re.sub(
                        r"\.f\d+$", "", target.with_suffix("").as_posix()
                    ).replace("%", "%%")
                    retry["outtmpl"] = stem + ".%(ext)s"
                    pinned = True
            except (_Cancelled, _AlreadyInLibrary, _DiskFull):
                raise
            except Exception as e:  # noqa: BLE001 - guard failure leaves pin off
                if _is_disk_error(e):
                    raise
                pinned = False

        try:
            info = extract_info(retry, page, download=True)
        except (_Cancelled, _AlreadyInLibrary, _DiskFull):
            raise
        except Exception as e:  # noqa: BLE001 - a retry that fails leaves the error
            if _is_disk_error(e):
                raise
            log.warning("page rescue failed for %s: %s", job.get("id"), e)
            self._note(job, "the page could not be fetched either")
            return None
        # the page served the take whole (picture and sound muxed): the
        # separate audio address is dead with the same expiry, and fetching it
        # again would either fail and stamp "downloaded without sound" on a
        # file that has sound, or join a second track onto it
        job["audio_url"] = None
        # "continued" only if the bytes were really reused: yt-dlp renames the
        # `.part` away when it finishes a download that continued one, so its
        # disappearance is the proof — a mere `.part` on disk was not
        job["_page_carried"] = bool(
            pinned and partial_path is not None and not partial_path.exists())
        job["_rescued_url"] = page
        return {} if info is None else info

    def _retry_with_page(self, job: dict, opts: dict, target_dir: Path,
                         _probe_out: list | None = None) -> bool:
        """Fetch the same video through its page, which carries the sound.

        The card door downloads one sniffed address; when that address is a
        picture-only stream the file is silent. yt-dlp on the page URL reads
        the whole manifest and muxes both tracks, so a silent result gets one
        retry there — once, never a loop (Gemini 4 Neon, 2026-11-22).
        """
        page = str(job.get("page_url") or "").strip()
        if not page or page == job.get("url") or job.get("_page_retry"):
            return False
        job["_page_retry"] = True
        try:
            retry = dict(opts)
            retry["format"] = "bv*+ba/b"
            retry["outtmpl"] = str(target_dir / ".sv-page-%(id)s.%(ext)s")
            retry["overwrites"] = True
            retry.pop("download_archive", None)
            info = extract_info(retry, page, download=True) or {}
            got = (info.get("requested_downloads") or [{}])[0]
            made = Path(str(got.get("filepath") or info.get("filepath") or ""))
            probe = self._probe_file(made) if made.is_file() else None
            if not probe or not probe["audio"]:
                made.unlink(missing_ok=True)
                return False
            old = Path(str(job.get("filepath") or ""))
            if old.is_file() and made.suffix.lower() == old.suffix.lower():
                os.replace(made, old)
                job["filepath"] = str(old)
                job["files"] = [str(old)]
            else:
                old.unlink(missing_ok=True)
                job["filepath"] = str(made)
                job["files"] = [str(made)]
            if _probe_out is not None:
                _probe_out.append(probe)
            self._note(job, "the sniffed address had no sound — fetched the page itself")
            return True
        except Exception as e:  # noqa: BLE001 - a retry that fails leaves the picture
            log.warning("page retry failed for %s: %s", job.get("id"), e)
            return False

    def _join_audio(self, job: dict, opts: dict, target_dir: Path) -> None:
        """Fetch the feed's separate audio track and join it to the video.

        A reel arrives as picture and sound in two files, so a job for the
        picture alone is silent — the owner's report, 2026-11-12. The audio
        is small, ffmpeg joins it without re-encoding, and a join that fails
        leaves the video exactly as it came, with a note on the card: never
        an error, because the download itself did work (v0.5.24).
        """
        from .cut import ffmpeg_exe

        video = Path(str(job.get("filepath") or ""))
        if not video.is_file():
            return
        exe = ffmpeg_exe()
        if not exe:
            self._note(job, "downloaded without sound — ffmpeg is not installed"
                        "; Settings can fetch it")
            return
        audio = None
        out = target_dir / (".sv-join-" + str(job.get("id")) + ".mp4")
        try:
            a_opts = dict(opts)
            a_opts["outtmpl"] = str(target_dir / ".sv-audio-%(id)s.%(ext)s")
            a_opts["format"] = "bestaudio/b"
            # the settings' postprocessors belong to the picture (subtitles,
            # thumbnail, metadata on the video), and an archive entry for the
            # audio would make the second run skip it silently
            a_opts.pop("postprocessors", None)
            a_opts.pop("download_archive", None)
            a_opts["progress_hooks"] = []
            a_opts["postprocessor_hooks"] = []
            info = extract_info(a_opts, job["audio_url"], download=True) or {}
            got = (info.get("requested_downloads") or [{}])[0]
            audio = Path(str(got.get("filepath") or info.get("filepath") or ""))
            if not audio.is_file():
                raise RuntimeError("the audio track did not arrive")
            mux_bytes = video.stat().st_size + audio.stat().st_size
            free = _disk_free(target_dir)
            if free is not None and free < mux_bytes:
                raise _DiskFull(mux_bytes, free)
            p = subprocess.run(
                [exe, "-hide_banner", "-loglevel", "error", "-y",
                 "-i", str(video), "-i", str(audio),
                 "-map", "0:v:0", "-map", "1:a:0", "-c", "copy",
                 "-movflags", "+faststart", str(out)],
                capture_output=True, text=True, timeout=900)
            if p.returncode != 0 or not out.is_file() or out.stat().st_size == 0:
                why = (p.stderr or "").strip().splitlines()
                raise RuntimeError(why[-1] if why else "ffmpeg could not join them")
            final = video if video.suffix.lower() == ".mp4" else video.with_suffix(".mp4")
            if final != video:
                video.unlink(missing_ok=True)
            os.replace(out, final)
            job["filepath"] = str(final)
            job["files"] = [str(final)]
        except Exception as e:  # noqa: BLE001 — the picture is still a good file
            out.unlink(missing_ok=True)
            if isinstance(e, _DiskFull) or _is_disk_error(e):
                raise
            self._note(job, f"downloaded without sound — {e}")
        finally:
            if audio is not None:
                audio.unlink(missing_ok=True)

    def _execute(self, job: dict, fmt: str | None, extra_headers: dict | None):
        if _stop_requested(job):  # cancelled or paused while queued
            return
        # the job's own folder, not "whatever Settings says today": a row
        # resumed after a download-folder change must find its .part again
        # (v0.45.17 audit B/F3)
        target_dir = Path(job.get("download_dir") or self.download_dir)
        start_needed = max(DISK_FLOOR_BYTES, int(job.get("_disk_needed") or 0))
        start_free = _disk_free(target_dir)
        if self._is_dir_blocked(target_dir) or (
                start_free is not None and start_free < start_needed):
            self._pause_for_disk(
                job, target_dir, needed=start_needed, free=start_free
            )
            return
        # A worker has taken this job — say so at once. The label used to
        # flip only on yt-dlp's first progress event, so a download that
        # stalled inside the network layer before its first byte sat at
        # QUEUED for its entire run (2026-10-08 field report: "why is it
        # still queued?" — the job had been claimed and was hanging).
        with self._lock:
            # flip only a row that is still waiting: a job pushed to a
            # terminal state between enqueue and claim (cancelled, or a
            # retry-lane switch that failed it first) must keep the word
            # it was given — v0.45.21's flip clobbered it back to
            # "downloading" and a retry then answered "cannot retry job
            # in status 'downloading'" (caught under the loaded suite)
            if not _stop_requested(job) and job.get("status") == "queued":
                job["status"] = "downloading"
            self._last_tick[job["id"]] = time.monotonic()
        self._save(job)

        last_save = time.monotonic()
        last_partials_len = len(job.get("partials") or [])
        last_had_fp = bool(job.get("filepath"))
        dup_checked = False
        overrides = job.get("overrides") or {}
        skip_dups = bool(overrides.get("skip_duplicates", self._skip_duplicates))
        if overrides.get("archive_ignore"):
            # "download even if archived" also means bypass library dedupe
            skip_dups = False
        if skip_dups and job.get("playlist_items") is None:
            pre_vid = str(job.get("video_id") or "").strip()
            if pre_vid:
                dup = self.library_copy(pre_vid, exclude_job_id=job["id"])
                if dup is not None:
                    self._finish_duplicate(
                        job,
                        video_id=pre_vid,
                        existing_id=dup["id"],
                        filename=dup["filename"],
                    )
                    self._save(job)
                    self._fire_complete(job)
                    return

        def _will_mux(d_info: dict) -> bool:
            if (opts.get("postprocessors") or opts.get("merge_output_format")
                    or job.get("audio_url")):
                return True
            if len(d_info.get("requested_formats") or []) > 1:
                return True
            return (d_info.get("acodec") == "none"
                    and d_info.get("vcodec") != "none")

        def hook(d):
            nonlocal last_save, last_partials_len, last_had_fp, dup_checked
            now = time.monotonic()
            self._last_tick[job["id"]] = now
            if not job.get("live") and (d.get("info_dict") or {}).get("is_live"):
                job["live"] = True
            if _stop_requested(job):  # stop requested mid-run
                raise _Cancelled()
            d_info = d.get("info_dict") or {}
            if _pp_note(job, d):     # a postprocessor step, not a download
                if (d.get("status") == "started"
                        and d.get("postprocessor") in _MUX_PPS):
                    mux_bytes = (_stat_size(job)
                                 or job["progress"].get("total_bytes") or 0)
                    if mux_bytes and mux_bytes > 0:
                        free = _disk_free(target_dir)
                        if free is not None and free < mux_bytes:
                            raise _DiskFull(mux_bytes, free)
                self._save(job)
                last_save = now
                return
            if (not dup_checked and skip_dups
                    and job.get("playlist_items") is None
                    and d.get("status") == "downloading"):
                vid = str(d_info.get("id") or job.get("video_id") or "").strip()
                if vid:
                    dup_checked = True
                    dup = self.library_copy(vid, exclude_job_id=job["id"])
                    if dup is not None:
                        raise _AlreadyInLibrary(
                            vid,
                            dup["id"],
                            dup["filename"],
                            title=d_info.get("title"),
                            part_target=d.get("filename"),
                            tmp_target=d.get("tmpfilename"),
                        )
            # Record the target as soon as yt-dlp names it. A cancelled or
            # failed download used to keep `filepath = None`, so deleting the
            # row left its `.part` (and every playlist entry already written)
            # on disk forever (v0.21.2 audit).
            name = d.get("filename")
            if name:
                if not job.get("filepath"):
                    job["filepath"] = str(name)
                if str(name) not in (job.get("partials") or []):
                    # every target yt-dlp has named this run. A playlist runs
                    # its entries one at a time, and a cancel can strand the
                    # current one's `.part` under a name `files` never learns
                    # (only finished entries land there) — the delete used to
                    # leave exactly that file behind (v0.26.0, found by a
                    # random-order suite run).
                    job["partials"] = [*(job.get("partials") or []), str(name)]
                if d["status"] == "finished":
                    made = list(job.get("files") or [])
                    if str(name) not in made:
                        made.append(str(name))
                        job["files"] = made
            if d["status"] == "downloading":
                prev_status = job["status"]
                job["status"] = "downloading"
                total_b = (d.get("total_bytes")
                           or d.get("total_bytes_estimate"))
                done_b = d.get("downloaded_bytes") or 0
                job["progress"] = {
                    "downloaded_bytes": done_b,
                    "total_bytes": total_b,
                    "speed": d.get("speed"),
                    "eta": d.get("eta"),
                    # playlists: which item of how many is running
                    "playlist_index": d_info.get("playlist_index")
                    or d.get("playlist_index"),
                    "playlist_count": d_info.get("n_entries")
                    or d.get("playlist_count"),
                }
                if total_b and total_b > 0:
                    remaining = max(0, int(total_b) - int(done_b))
                    need = remaining + (
                        int(total_b) if _will_mux(d_info) else 0
                    )
                    free = _disk_free(target_dir)
                    if free is not None and free < need:
                        raise _DiskFull(need, free)
                # progress lives in memory for live polls; flush to sqlite on
                # target/status changes or at most once a second
                cur_partials_len = len(job.get("partials") or [])
                cur_had_fp = bool(job.get("filepath"))
                if (prev_status != "downloading"
                        or cur_partials_len != last_partials_len
                        or cur_had_fp != last_had_fp
                        or now - last_save >= 1.0):
                    self._save(job)
                    last_save = now
                    last_partials_len = cur_partials_len
                    last_had_fp = cur_had_fp
            elif d["status"] == "finished":
                if _will_mux(d_info):
                    mux_bytes = (_stat_size(job)
                                 or d.get("total_bytes")
                                 or job["progress"].get("total_bytes") or 0)
                    if mux_bytes and mux_bytes > 0:
                        free = _disk_free(target_dir)
                        if free is not None and free < mux_bytes:
                            raise _DiskFull(mux_bytes, free)
                job["status"] = "merging"
                self._save(job)
                last_save = now

        opts = {
            "quiet": True,
            "no_warnings": True,
            "outtmpl": str(target_dir / "%(title).100B [%(id)s].%(ext)s"),
            "progress_hooks": [hook],
            "postprocessor_hooks": [hook],
        }
        opts.update(ffmpeg_opts())
        # every job keeps yt-dlp's own trail (v0.47.4 "the minutes"): the
        # log card must be able to explain a postprocessing death — the
        # ffmpeg command and its stderr are exactly what a field report
        # cannot reproduce. Bounded, scrubbed, in memory only.
        from . import logcap
        opts["verbose"] = True
        opts["logger"] = logcap.logger()
        # settings-derived options (template, subtitles, embed, network, ...)
        user_pps: list[dict] = []
        notices: list[str] = []
        if self._download_opts:
            settings_opts = dict(self._download_opts(
                target_dir, raw_args=job.get("raw_args"),
                overrides=job.get("overrides")) or {})
            # what the settings asked for but the engine could not do
            # (e.g. subtitle embed without the encoder): the job still
            # succeeds and the card says why the delivery differs
            notices = list(settings_opts.pop("__sv_notices", []) or [])
            user_pps = list(settings_opts.pop("postprocessors", []) or [])
            opts.update(settings_opts)
        # preset postprocessors run first (e.g. extract audio), then the
        # settings ones (embed metadata/thumbnail/subs) on the result
        preset_pps: list[dict] = []
        if job.get("preset"):
            p = preset_opts(job["preset"])
            opts["format"] = p.pop("format")
            preset_pps = list(p.pop("postprocessors", None) or [])
            opts.update(p)   # e.g. merge_output_format on the mp4 intents
        pps = preset_pps + user_pps
        if pps:
            opts["postprocessors"] = pps
        # playlists are opt-in: only an explicit playlist_items (even empty,
        # meaning "everything") unlocks the whole list; a playlist URL
        # without one yields just its first entry (yt-dlp's noplaylist alone
        # does not stop a playlist-only URL).
        if job.get("playlist_items") is not None:
            opts["noplaylist"] = False
            if job["playlist_items"]:
                opts["playlist_items"] = job["playlist_items"]
        else:
            opts["noplaylist"] = True
            opts["playlist_items"] = "1"
        if fmt:
            opts["format"] = fmt
        # v0.47.12 "the fallback": with no pick at all, yt-dlp's own default
        # is `bestvideo*+bestaudio/best` — two tracks that only ffmpeg can
        # join. On a machine without ffmpeg that picks the best streams and
        # then dies at the last step (owner's macOS report, 2026-10-24), so
        # the default degrades to the best stream that is already whole.
        if "format" not in opts and not job.get("preset"):
            from .cut import ffmpeg_exe as _ffmpeg_exe

            choice = _default_format(bool(_ffmpeg_exe()))
            if choice:
                opts["format"] = choice
                notices.append(NO_FFMPEG_PICK)
        # no_audio (per-download): the shells pair a video-only pick with the
        # site's audio by default; this override keeps it silent. It applies
        # to what the app controls — a stream that carries its own audio is
        # left alone — and a bare "best" pairs nothing at all (2026-09-27).
        if (job.get("overrides") or {}).get("no_audio"):
            if "format" not in opts:
                opts["format"] = "bv/b"
            else:
                from .download_opts import strip_audio_pairing

                opts["format"] = strip_audio_pairing(opts["format"])
        if extra_headers:
            opts["http_headers"] = extra_headers
        # the remux guard's owner oracle (v0.46.17 "the namesake"): a
        # container conversion must never land on another video's file
        opts["__sv_path_owner"] = self._path_belongs_to
        # the caveat channel PP-side notes ride in (v0.46.17): yt-dlp
        # copies the opts dict, but this list OBJECT is shared with every
        # copy — it is how a fixed/caveat note reaches the card when the
        # returned info dict cannot carry it (see extract._deliver_notice)
        opts["__sv_notices_out"] = []
        # scrambled playlists (v0.47.0 "the veil"): decode the tree behind a
        # loopback server and hand yt-dlp a URL it can actually eat — the
        # server and its files live exactly as long as this run (a bad or
        # stale key raises, and explain_download_error turns that into
        # "sniff it again from the page")
        hls = None
        run_url = job["url"]
        try:
            hls = maybe_materialize(job["url"], headers=extra_headers,
                                    xor_key=job.get("xor_key"))
            if hls is not None:
                run_url = hls.url
            subs_skipped = None
            with (self._cookie_session() if self._cookie_session
                  else nullcontext()) as cookie_opts:
                if cookie_opts:
                    opts.update(cookie_opts)
                try:
                    info = extract_info(opts, run_url, download=True, retry_refresh=True) or {}
                except (_Cancelled, _AlreadyInLibrary, _DiskFull):
                    raise
                except Exception as e:  # noqa: BLE001 — classified below
                    if _is_chain_error(e) and trust.repair_chain(run_url):
                        # an incomplete chain is the site's omission, not a
                        # reason to fail: fetch the missing issuer once, the
                        # way a browser does, then retry (v0.47.19)
                        job["note"] = ("the server's certificate chain was"
                                       " incomplete — fetched the missing CA"
                                       " and retried")
                        info = extract_info(opts, run_url, download=True,
                                            retry_refresh=True) or {}
                    elif _is_subtitle_error(e):
                        # a subtitle sidecar is not the download: when the site
                        # refuses to serve captions (YouTube throttles them
                        # hard), retry once without them instead of losing the
                        # media
                        subs_skipped = _subtitle_reason(e)
                        _drop_subtitles(opts)
                        info = extract_info(opts, run_url, download=True,
                                            retry_refresh=True) or {}
                    elif (rescued := self._extract_expired_through_page(job, opts, e)) is not None:
                        info = rescued
                        self._note(job, "the link had expired — continued from the page"
                                   if job.pop("_page_carried", False)
                                   else "the link had expired — fetched it again from the page")
                    else:
                        raise
            if subs_skipped:
                job["note"] = (f"subtitles could not be fetched ({subs_skipped})"
                               " — downloaded without them")
            if (not dup_checked and skip_dups
                    and job.get("playlist_items") is None
                    and not opts.get("download_archive")
                    and not opts.get("download_ranges")
                    and (info or {}).get("_type") != "playlist"):
                vid = str((info or {}).get("id") or job.get("video_id") or "").strip()
                req0 = ((info or {}).get("requested_downloads") or [{}])[0]
                reported = req0.get("filepath") or (info or {}).get("filepath")
                if vid and not reported:
                    dup = self.library_copy(vid, exclude_job_id=job["id"])
                    if dup is not None:
                        raise _AlreadyInLibrary(
                            vid,
                            dup["id"],
                            dup["filename"],
                            title=(info or {}).get("title"),
                        )
            if (info or {}).get("_type") == "playlist":
                entries = [e for e in (info.get("entries") or []) if e]
                job["title"] = info.get("title") or "playlist"
                job["filepath"] = str(self.download_dir)
                job["playlist_count"] = len(entries)
                # the folder holds everyone's downloads: remember the ones this
                # job made, so deleting it takes its own files (v0.21.1 audit).
                # Keep what the hook already recorded — a run that was
                # interrupted and retried must not forget earlier entries.
                made = list(job.get("files") or [])
                for e in entries:
                    req = (e.get("requested_downloads") or [{}])[0]
                    fp = req.get("filepath") or e.get("filepath")
                    if fp and str(fp) not in made:
                        made.append(str(fp))
                    for sub_fp in _subtitle_files(e):
                        if sub_fp not in made:
                            made.append(sub_fp)
                job["files"] = made or None
                if not made:
                    if opts.get("download_archive"):
                        job["note"] = ("nothing new — every entry is "
                                       "already in the archive")
                    else:
                        # "completed" over zero files is a lie the user only
                        # discovers by opening the folder (v0.45.17 audit B/F4)
                        raise RuntimeError(
                            "the playlist produced no downloads — "
                            "every entry failed or was skipped")
            else:
                req = (info.get("requested_downloads") or [{}])[0]
                job["title"] = info.get("title")
                job["filepath"] = req.get("filepath") or info.get("filepath")
                if not job["filepath"] and opts.get("download_archive"):
                    # a URL already in the archive is skipped by design
                    job["note"] = "already in the archive — skipped"
                    job["filepath"] = str(self.download_dir)
                if not job["filepath"]:
                    raise RuntimeError("download finished but no filepath reported")
                # v0.46.9 "the cut": yt-dlp skips an existing output and
                # still exits 0 — verified live, requested_downloads[0]
                # carries __real_download: False on the skip and points at
                # the PRE-EXISTING file. A ranged "download" that fetched
                # nothing must not read as a section delivered (critique
                # round 3's P0: 0.216s, 0 bytes, "Filed").
                if (req.get("__real_download") is False
                        and not opts.get("download_archive")):
                    if opts.get("download_ranges"):
                        raise RuntimeError(
                            "nothing was fetched — the file already exists "
                            "on disk, so the section was never cut. Use the "
                            "player's Cut this take, or delete the file to "
                            "fetch the section fresh.")
                    # v0.46.17 "the namesake": the file at that name may belong
                    # to a DIFFERENT video — a skip is only "already downloaded"
                    # when the file is really this video's
                    escaped = self._escape_namesake(
                        opts, str(req.get("filepath")
                                  or info.get("filepath") or ""), info, job,
                        run_url=job.get("_rescued_url") or run_url)
                    if escaped:
                        info = escaped
                        req = (info.get("requested_downloads") or [{}])[0]
                        job["filepath"] = req.get("filepath") or info.get("filepath")
                    else:
                        if skip_dups and job.get("playlist_items") is None:
                            vid = str((info or {}).get("id")
                                      or job.get("video_id") or "").strip()
                            dup = (self.library_copy(
                                vid, exclude_job_id=job["id"]) if vid else None)
                            if dup is not None:
                                raise _AlreadyInLibrary(
                                    vid,
                                    dup["id"],
                                    dup["filename"],
                                    title=(info or {}).get("title"),
                                )
                        job["note"] = "already on disk — nothing was fetched"
                # the finished file (after any conversion) is what the row
                # owns; the hook may also have recorded the pre-conversion
                # name, which is fine — a missing target is skipped on delete
                made = list(job.get("files") or [])
                if str(job["filepath"]) not in made:
                    made.append(str(job["filepath"]))
                for sub_fp in _subtitle_files(info):
                    if sub_fp not in made:
                        made.append(sub_fp)
                job["files"] = made
                # a feed serves picture and sound as two files; the extension
                # pairs them, and the job must still land ONE playable file
                # (v0.5.24)
                if job.get("audio_url"):
                    self._join_audio(job, opts, target_dir)
                # this download only: rename/tag/split it (v0.47.29)
                try:
                    self._apply_finish_meta(job)
                except Exception as e:  # noqa: BLE001 - never fail a good download
                    log.warning("finish-meta failed for %s: %s", job.get("id"), e)
                # A silent file is worse than a visible failure (Gemini 4 Neon,
                # 2026-11-22): ask the file itself whether it has a sound
                # track, retry once through the page when it does not, and say
                # so on the card when even that cannot find one.
                probe = self._probe_file(job.get("filepath"))
                if probe is not None:
                    if not probe["audio"]:
                        if declares_no_audio(info):
                            # the site said so before we asked: a muted clip
                            # is not a failed download
                            self._note(job, "this video has no sound track")
                        else:
                            retried_probe: list = []
                            if self._retry_with_page(job, opts, target_dir,
                                                     _probe_out=retried_probe):
                                probe = (retried_probe[0] if retried_probe
                                         else self._probe_file(job.get("filepath")))
                            else:
                                self._note(job, "downloaded without sound — the "
                                                "site served a picture-only file")
                    if probe is not None:
                        try:
                            expected = float((info or {}).get("duration") or 0)
                        except (TypeError, ValueError):
                            expected = 0.0
                        got = float(probe.get("duration") or 0)
                        # A section download is shorter on purpose, and a
                        # split one is shorter per part: only an untouched
                        # whole-video job can be judged against the source.
                        if (expected > 30 and got and got < expected * 0.9
                                and not opts.get("download_ranges")
                                and not job.get("split")):
                            self._note(job, "the file is shorter than the "
                                            f"source ({int(got)} s of "
                                            f"{int(expected)} s)")
            with self._lock:
                if _stop_requested(job):
                    # a cancel (or pause) that landed while yt-dlp was finishing
                    # is still a stop: claiming "completed" (and firing the
                    # completion action) would contradict the user (v0.21.2)
                    return
                if info and not job.get("video_id"):
                    job["video_id"] = str(info.get("id") or "") or None
                extra = list(dict.fromkeys(
                    notices
                    + list((info or {}).get("__sv_notices") or [])
                    + list(opts.get("__sv_notices_out") or [])))
                if extra:
                    # a finished job with a caveat says so on its card
                    job["note"] = "; ".join(
                        ([job["note"]] if job.get("note") else []) + extra)
                job["page_url"] = None
                job.pop("_rescued_url", None)
                self._publish_terminal(
                    job, status="completed",
                    completed_at=datetime.now(timezone.utc).isoformat())
        except _AlreadyInLibrary as e:
            self._finish_duplicate(
                job,
                video_id=e.video_id,
                existing_id=e.existing_id,
                filename=e.filename,
                title=e.title,
                part_target=e.part_target,
                tmp_target=e.tmp_target,
            )
        except _DiskFull as e:
            self._pause_for_disk(job, target_dir, needed=e.needed, free=e.free)
        except _Cancelled:
            if not _stop_requested(job):   # keep the word the user asked for
                self._publish_terminal(job, status="cancelled")
            job["error"] = ("paused by user" if job["status"] == "paused"
                            else "cancelled by user")
        except Exception as e:  # noqa: BLE001 - surfaced to the UI
            if _stop_requested(job):  # raced with cancel/pause
                job["error"] = ("paused by user" if job["status"] == "paused"
                                else "cancelled by user")
            elif _is_disk_error(e):
                self._pause_for_disk(
                    job, target_dir, needed=DISK_FLOOR_BYTES,
                    free=_disk_free(target_dir), enospc=True,
                )
            else:
                self._publish_terminal(
                    job, status="error", error=explain_download_error(str(e)))
                # name the layer that broke, not just the symptom (v0.47.21)
                raw = str(e).lower()
                if any(k in raw for k in ("timed out", "timeout", "connection",
                                          "name or service", "resolve", "refused",
                                          "ssl", "certificate", "network",
                                          "no route", "unreachable")):
                    try:
                        from .diagnose import note_for

                        note = note_for(job["url"], timeout=4.0)
                        if note:
                            job["note"] = note
                    except Exception:  # noqa: BLE001 - a probe must never fail a job
                        pass
        finally:
            job.pop("_rescued_url", None)
            if hls is not None:
                hls.stop()
            self._save(job)
        self._fire_complete(job)
