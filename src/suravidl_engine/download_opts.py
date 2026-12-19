"""Settings -> yt-dlp download options.

yt-dlp's CLI translates flags like --embed-metadata / --embed-thumbnail /
--embed-subs / --sponsorblock-remove into postprocessors; the Python API does
NOT — postprocessors must be listed explicitly. This module mirrors the CLI's
translation (yt_dlp/__init__.py::get_postprocessors) for the options suravidl
exposes, including its ordering rules:

    FFmpegEmbedSubtitle must run before ModifyChapters (subtitles already in
    the container when chapters get cut), ModifyChapters before FFmpegMetadata
    (so chapter metadata reflects the cut), metadata before thumbnail embed.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from .cut import ffmpeg_exe      # one resolver for the whole engine (v0.47.12)

SUBTITLE_MODES = ("off", "sidecar", "embed")

# Encoder capability of the ffmpeg this engine will actually run, per
# (binary, encoder). The Android build ACCEPTS --enable-encoder=mov_text
# in its configure line yet the binary never materializes it (probed
# 2026-10-10 on the shipped build's replica: aac/flac/srt/webvtt are
# real, mov_text is not) — and a chain that needs a missing encoder
# fails the whole post-process pass with "Error opening output files:
# Encoder not found" (the owner's reddit job died exactly there).
# Probe the BINARY, never the build script (.18 doctrine).
_FF_ENCODER_CACHE: dict[tuple[str, str], bool] = {}


def ffmpeg_can_encode(name: str) -> bool:
    """True when the engine's ffmpeg provides `name` as an encoder.

    No ffmpeg found or a failed probe answers True: never silently
    degrade a chain when unsure — the failure itself is honest.
    """
    exe = ffmpeg_exe()
    if not exe:
        return True
    key = (exe, name)
    got = _FF_ENCODER_CACHE.get(key)
    if got is not None:
        return got
    can = True
    try:
        proc = subprocess.run([exe, "-hide_banner", "-encoders"],
                              capture_output=True, text=True, timeout=15)
        can = re.search(rf"^\s*[A-Z.]{{5,6}}\s+{re.escape(name)}\b",
                        proc.stdout or "", re.M) is not None
    except Exception:  # noqa: BLE001 - uncertain means capable
        can = True
    _FF_ENCODER_CACHE[key] = can
    return can
CONTAINERS = ("auto", "mp4", "mkv")
SUBFOLDER_MODES = ("off", "playlist", "site")
SPONSORBLOCK_MODES = ("off", "mark", "remove")
SPONSORBLOCK_CATEGORIES = (
    "sponsor", "intro", "outro", "selfpromo", "preview", "filler",
    "interaction", "music_offtopic",
)
PROXY_SCHEMES = ("http", "https", "socks4", "socks4a", "socks5", "socks5h")
IP_VERSIONS = ("auto", "ipv4", "ipv6")
_SOURCE_ADDRESS = {"ipv4": "0.0.0.0", "ipv6": "::"}   # yt-dlp's own mapping
SLEEP_REQUESTS_MAX = 30.0

# Impersonation (v0.27.0): sites that fingerprint HTTP headers — Facebook
# answers "Cannot parse data" even WITH valid cookies — only work when
# yt-dlp wears a real browser's TLS/header profile. That is yt-dlp's
# `impersonate` option, fulfilled by the curl_cffi package. Four clients,
# spelled the way yt-dlp's own CLI spells them (its parser resolves each to
# a concrete target version).
IMPERSONATE_CLIENTS = ("chrome", "firefox", "safari", "edge")


def impersonate_available() -> bool:
    """Is the impersonation backend (curl_cffi) present in this build?

    Checked at settings-save time (refuse clearly) and again when options are
    built (fail loudly — a job must never quietly download WITHOUT the
    impersonation the user asked for).
    """
    import importlib.util

    if importlib.util.find_spec("curl_cffi") is None:
        return False
    # a module that yt-dlp refuses (it caps supported curl_cffi versions) is
    # not a working backend: the download would fail at impersonation time
    # (2026-10-26: curl_cffi 0.17.0 with yt-dlp 2026.10.21)
    from .ytdlp_adapter import curlcffi_supported

    return curlcffi_supported()


def _curl_targets() -> list[str]:
    """The concrete impersonation targets the installed curl_cffi can serve.

    Read from the package's own Literal, so a version that renames or drops
    aliases shows up here instead of at download time. 2026-10-26: curl_cffi
    0.17.0 dropped the bare "chrome" alias, and every impersonated job and
    probe started failing with "Impersonate target ... is not available".
    """
    try:
        import typing

        from curl_cffi.requests.session import BrowserTypeLiteral

        return [t for t in typing.get_args(BrowserTypeLiteral) if isinstance(t, str)]
    except Exception:  # noqa: BLE001 - an unknown shape means "ask yt-dlp"
        return []


def resolve_impersonate(client: str) -> str:
    """The name handed to yt-dlp: the alias if this build knows it, else the
    newest concrete target for that browser (chrome142, firefox135, …)."""
    targets = _curl_targets()
    if not targets or client in targets:
        return client

    def version(target: str) -> int:
        head = target[len(client):].split("_")[0]
        digits = "".join(ch for ch in head if ch.isdigit())
        return int(digits) if digits else -1

    candidates = [t for t in targets
                  if t.startswith(client) and version(t) >= 0
                  and not t.endswith(("_android", "_ios"))]
    return max(candidates, key=version) if candidates else client

# One-click quality picks, expressed the way yt-dlp recommends: a capped
# video stream paired with the best audio when the site serves them apart
# (`bv*` + `ba`), falling back to the best single file (`b`). The engine owns
# these strings so every shell gets the same presets — and so a test can prove
# yt-dlp itself accepts each one.
QUALITY_PRESETS = (
    {"key": "best", "label": "Best", "fmt": "bv*+ba/b"},
    {"key": "2160", "label": "2160p", "fmt": "bv*[height<=2160]+ba/b[height<=2160]/b"},
    {"key": "1440", "label": "1440p", "fmt": "bv*[height<=1440]+ba/b[height<=1440]/b"},
    {"key": "1080", "label": "1080p", "fmt": "bv*[height<=1080]+ba/b[height<=1080]/b"},
    {"key": "720", "label": "720p", "fmt": "bv*[height<=720]+ba/b[height<=720]/b"},
    {"key": "480", "label": "480p", "fmt": "bv*[height<=480]+ba/b[height<=480]/b"},
)

QUALITY_KEYS = tuple(p["key"] for p in QUALITY_PRESETS)

# Reverse lookup, so a finished pick can be recognised again ("this job used
# the 720p expression" → "720", the per-site memory and the UI both use it).
QUALITY_BY_FMT = {p["fmt"]: p["key"] for p in QUALITY_PRESETS}


def quality_estimates(formats: list[dict]) -> dict:
    """What each quality pick would weigh, near enough (v0.40.5).

    The site's own advertised sizes, added up the way the pick works: the
    tallest video row at or under the cap (the one yt-dlp would take) plus
    the best separate audio row when that video carries no sound of its
    own. A quality whose numbers are not knowable is left out — an
    estimate that is really a guess is worse than none.
    """
    def size(f: dict) -> int:
        return int(f.get("filesize") or f.get("filesize_approx") or 0)

    def has_video(f: dict) -> bool:
        return bool(f.get("vcodec")) and f.get("vcodec") != "none"

    def has_audio(f: dict) -> bool:
        return bool(f.get("acodec")) and f.get("acodec") != "none"

    videos = [f for f in formats
              if has_video(f) and f.get("height") and size(f)]
    audios = [f for f in formats
              if not has_video(f) and has_audio(f) and size(f)]
    audios.sort(key=lambda f: f.get("abr") or 0, reverse=True)
    best_audio = size(audios[0]) if audios else 0

    out: dict[str, int] = {}
    for preset in QUALITY_PRESETS:
        key = preset["key"]
        cap = int(key) if key.isdigit() else None
        pool = [f for f in videos if cap is None or f["height"] <= cap]
        if not pool:
            continue
        vid = max(pool, key=lambda f: f["height"])
        total = size(vid)
        if not has_audio(vid):
            total += best_audio
        out[key] = total
    return out

# A concrete stream id ("137", "140-22"): the UI builds "137+bestaudio/best"
# for these when it pairs the site's audio, and the no-sound choice must be
# able to name exactly the stream again.
_CONCRETE_ID = re.compile(r"^\d+$")


def strip_audio_pairing(fmt: str) -> str:
    """`137+bestaudio/best` → `137`: the same expression, audio taken out.

    The shells build "this video stream + the best audio" expressions, and
    the per-job no_audio override (a user asking for a silent video) must
    undo exactly that pairing — nothing else:

    - a concrete stream id falls back to nothing, because keeping the
      `/best` ladder would quietly hand back a file with sound;
    - a selector keeps its own ladder so a site without video-only streams
      still yields a file: `bv*+ba/b` → `bv*/b`;
    - an audio-only expression has nothing to strip and comes back as it is.

    Pure and total: whatever string arrives, something valid goes back
    (each form is asserted against yt-dlp's own parser in the tests).
    """
    raw = str(fmt or "").strip()
    if not raw:
        return raw
    steps = [s.strip() for s in raw.split("/") if s.strip()]
    heads = [s.split("+", 1)[0].strip() for s in steps]
    if steps and _CONCRETE_ID.match(heads[0]):
        return heads[0]
    return "/".join(h for h in heads if h)

def tiktok_safe_format(fmt) -> str:
    """The same pick, with TikTok's music file excluded from the audio side.

    yt-dlp's TikTok `audio` format is the video's SOUND — `music.playUrl` —
    not the file's own soundtrack, and for licensed songs it is a ~60 s
    preview with no duration attached (report 2026-10-05: "the audio cut
    after a minute": one minute of song under a ten-minute video). The
    video's complete soundtrack lives inside the muxed formats, so
    excluding the music track makes the pick fall back to those whenever
    no real audio-only stream exists — TikTok offers no other one today,
    so nothing better is ever skipped. No `format` means the yt-dlp
    default (`bestvideo*+bestaudio/best`, a video intent): it becomes the
    safe best. Audio-only expressions pair no `+ba` and pass untouched.

    Pure: whatever string arrives, a valid one goes back.
    """
    if not fmt:
        return "bv*+ba[format_id!=audio]/b"
    f = str(fmt)
    if "+ba[" in f:
        f = f.replace("+ba[", "+ba[format_id!=audio][")
    if "+ba/" in f:
        f = f.replace("+ba/", "+ba[format_id!=audio]/")
    return f


# The curated groups the yt-dlp tab exposes as named controls (as opposed to
# raw arguments). Kept here so the UI, the engine and the tests share one list.
CURATED_KEYS = (
    "verbose",             # verbosity
    "ip_version", "no_check_certificates", "sleep_requests",   # workarounds
    "geo_bypass", "geo_bypass_country",                        # geo
    "extractor_args",                                          # extractor
)

# extractor:key=value[,value][;extractor:key=value…] — yt-dlp's --extractor-args
# syntax, parsed here so nothing ever reaches a shell.
_EXTRACTOR_ARG_RE = re.compile(
    r"^([A-Za-z0-9_.-]+):([A-Za-z0-9_-]+)=([^=;:]+(?:,[^=;:]+)*)$")


def parse_extractor_args(value: str | None) -> dict:
    """'youtube:player_client=web_safari,ios' ->
    {'youtube': {'player_client': ['web_safari', 'ios']}}

    Same shape yt-dlp's own --extractor-args produces (asserted against its
    CLI in tests/test_curated.py). Values must be literal: anything that
    doesn't match `extractor:key=value,values` is refused instead of guessed at.
    """
    text = str(value or "").strip()
    if not text:
        return {}
    out: dict[str, dict[str, list[str]]] = {}
    for chunk in text.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        m = _EXTRACTOR_ARG_RE.match(chunk)
        if not m:
            raise ValueError(
                "extractor_args must look like 'extractor:key=value' "
                f"(got {chunk!r})")
        extractor, key, values = m.group(1), m.group(2), m.group(3)
        parsed = [v.strip() for v in values.split(",") if v.strip()]
        if not parsed:
            raise ValueError(f"extractor_args value is empty in {chunk!r}")
        out.setdefault(extractor, {})[key] = parsed
    return out


def curated_settings_opts(settings: dict) -> dict:
    """The curated groups as yt-dlp options (no defaults: inert when unused)."""
    opts: dict = {}
    if settings.get("verbose"):
        opts["verbose"] = True
        opts["quiet"] = False
        opts["no_warnings"] = False
        # the switch must have somewhere to read (v0.44.x audit): the Log
        # card in the app reads this bounded in-memory capture
        from . import logcap

        opts["logger"] = logcap.logger()
    ip_version = settings.get("ip_version", "auto")
    if ip_version in _SOURCE_ADDRESS:
        opts["source_address"] = _SOURCE_ADDRESS[ip_version]
    if settings.get("no_check_certificates"):
        opts["nocheckcertificate"] = True
    try:
        sleep_requests = float(settings.get("sleep_requests") or 0)
    except (TypeError, ValueError):
        sleep_requests = 0.0
    if sleep_requests > 0:
        opts["sleep_interval_requests"] = sleep_requests
    if settings.get("geo_bypass"):
        opts["geo_bypass"] = True
    country = str(settings.get("geo_bypass_country") or "").strip().upper()
    if len(country) == 2 and country.isalpha():
        opts["geo_bypass_country"] = country
    # retries / how much of a playlist to take: inert at the yt-dlp defaults
    try:
        retries = int(settings.get("retries", 10))
    except (TypeError, ValueError):
        retries = 10
    if retries != 10:
        opts["retries"] = retries
    try:
        max_downloads = int(settings.get("max_downloads", 0) or 0)
    except (TypeError, ValueError):
        max_downloads = 0
    if max_downloads > 0:
        opts["max_downloads"] = max_downloads
    extractor_args = parse_extractor_args(settings.get("extractor_args"))
    if extractor_args:
        opts["extractor_args"] = extractor_args
    target = str(settings.get("impersonate") or "").strip().lower()
    if target:
        if target not in IMPERSONATE_CLIENTS:
            raise ValueError(
                f"impersonate must be one of {list(IMPERSONATE_CLIENTS)}")
        if not impersonate_available():
            raise ValueError(
                "impersonate is set but this build has no curl_cffi — "
                "impersonation ships with the desktop builds; install "
                "curl_cffi or turn impersonate off in Settings → Authentication")
        from .ytdlp_adapter import impersonate_target

        opts["impersonate"] = impersonate_target(resolve_impersonate(target))
    return opts


def probe_extra_opts(settings: dict) -> dict:
    """Which curated options a *probe* may honour.

    Network/geo only: a region-locked or IPv6-broken video can then at least
    be listed, while nothing download-shaped leaks into an extraction.
    """
    curated = curated_settings_opts(settings)
    allowed = ("geo_bypass", "geo_bypass_country", "source_address",
               "nocheckcertificate", "extractor_args", "impersonate")
    out = {k: curated[k] for k in allowed if k in curated}
    proxy = str(settings.get("proxy") or "").strip()
    if proxy:
        out["proxy"] = proxy
    return out

# Raw arguments (Advanced tier) may not touch flags the engine owns, nor
# anything that runs programs or abandons the job model. Checked twice:
# a pre-scan (some flags break the parse itself — --batch-file reads files,
# --exec is translated into a postprocessor and never shows up as a key)
# and a post-parse diff (indirect effects, e.g. --dump-json implies
# simulate). Maps flag/key -> why it is refused.
DENIED_RAW_FLAGS: dict[str, str] = {
    "--exec": "runs programs",
    "--exec-before-download": "runs programs",
    "--external-downloader": "runs external programs",
    "--downloader": "runs external programs",
    "--ffmpeg-location": "the app manages ffmpeg",
    "--batch-file": "the engine owns the job list",
    # the output path is the app's decision: `-o/-P` would write anywhere
    # the user can write (v0.21.2 audit)
    "-o": "the app decides where downloads go",
    "--output": "the app decides where downloads go",
    "-P": "the app decides where downloads go",
    "--paths": "the app decides where downloads go",
    "--config-locations": "config files are app-managed",
    "--plugin-dirs": "plugins run code",
    "--load-info-json": "the engine owns the job model",
    "--simulate": "nothing would be downloaded",
    "--skip-download": "nothing would be downloaded",
    "--dump-json": "implies --simulate",
    "--dump-single-json": "implies --simulate",
    "--download-archive": "the archive is a settings feature",
    "--cookies": "auth lives in Settings → Authentication",
    "--cookies-from-browser": "auth lives in Settings → Authentication",
    "--flat-playlist": "playlists are a first-class feature",
    "--playlist-items": "playlists are a first-class feature",
    "--no-playlist": "playlists are a first-class feature",
    "--yes-playlist": "playlists are a first-class feature",
    # --print-to-file writes to any path the process can write; --print and
    # the postprocessor-args family only make sense outside the app's control
    # (v0.40.10 audit — the denylist was missing exactly these)
    "--print": "prints instead of downloading",
    "--print-to-file": "writes files the app does not manage",
    "--postprocessor-args": "postprocessor arguments are app-managed",
    "--ppa": "postprocessor arguments are app-managed",
    # v0.46.10 audit A/F5: these hand raw argv to child processes the same
    # way --postprocessor-args does — the denylist missed the pair
    # (live probe: `--downloader-args ffmpeg:-loglevel quiet` passed)
    "--downloader-args": "downloader arguments are app-managed",
    "--external-downloader-args": "downloader arguments are app-managed",
}

DENIED_RAW_KEYS: dict[str, str] = {
    "exec_cmd": "--exec",
    "outtmpl": "-o",
    "paths": "-P",
    "exec_before_dl_cmd": "--exec-before-download",
    "external_downloader": "--external-downloader",
    "ffmpeg_location": "--ffmpeg-location",
    "batchfile": "--batch-file",
    "batchurls": "--batch-file",
    "config_locations": "--config-locations",
    "plugin_dirs": "--plugin-dirs",
    "load_info_json": "--load-info-json",
    "simulate": "--simulate",
    "skip_download": "--skip-download",
    "download_archive": "--download-archive",
    "cookiefile": "--cookies",
    "cookiesfrombrowser": "--cookies-from-browser",
    "extract_flat": "--flat-playlist",
    "playlist_items": "--playlist-items",
    "noplaylist": "--no-playlist",
    "progress_hooks": "internal hooks",
    "postprocessor_hooks": "internal hooks",
    "print": "--print",
    "print_to_file": "--print-to-file",
    "postprocessor_args": "--postprocessor-args",
    "external_downloader_args": "--external-downloader-args",
}

# The default output name (v0.46.17 "the namesake"): the title alone let two
# different videos share one filename — the second was silently skipped as
# "already on disk", or (with a container conversion) replaced the older
# file outright. The site's own id rides along, so a name is unique per
# video by construction; re-downloads of the same video still land on the
# same name (the dedupe the skip message relies on).
DEFAULT_TEMPLATE = "%(title).100B [%(id)s].%(ext)s"

# A filename id must stay a TAG, not a paragraph (v0.46.18 "the nickname"):
# some extractors hand back whole signed URLs as the id — HLS "master"
# playlists carry `master.m3u8?token=…` (field report 2026-10-14: a name
# 70+ characters long). Long or URL-sludge ids collapse to a stable
# 12-hex digest; compact ids pass verbatim (YouTube's 11 chars, TikTok's
# digits). Deterministic, so the same video always wears the same tag —
# the skip/dedupe and the owner checks rely on that.
SHORT_ID_MAX = 30
_SHORT_ID_JUNK = frozenset("?&=%#:/\\ \t\n\r")
_SHORT_ID_HEX = 12


def short_id(value) -> str:
    """The id as a filename wears it — verbatim when compact, else a digest."""
    v = str(value or "")
    if len(v) <= SHORT_ID_MAX and not (set(v) & _SHORT_ID_JUNK):
        return v
    return hashlib.sha256(v.encode("utf-8")).hexdigest()[:_SHORT_ID_HEX]


def generic_url_id(url: str) -> str:
    """Stable 12-hex digest of a direct-media URL's origin + path.

    Strips query and fragment so rotating CDN signatures (?token=…, ?e=…)
    keep the same id across retries and duplicate checks, while distinct
    paths (/v1/video.mp4 vs /v2/video.mp4, /a/index.m3u8 vs /b/index.m3u8)
    get distinct ids instead of repeating the basename.
    """
    raw = str(url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.netloc:
        return ""
    canonical = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{parsed.path}"
    return short_id(canonical)  # always contains "://", so always 12-hex

_RATE_RE = re.compile(r"^\d+(?:\.\d+)?[kKmMgG]?$")
_SUFFIX = {"k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}


def parse_rate_limit(value: str | None) -> int | None:
    """'2M' -> 2097152 bytes per second. None for empty, ValueError for junk."""
    v = (value or "").strip()
    if not v:
        return None
    if not _RATE_RE.match(v):
        raise ValueError("rate_limit must look like 500K, 2M, 1.5M or a plain number")
    mult = _SUFFIX.get(v[-1].lower(), 1)
    num = float(v[:-1]) if v[-1].isalpha() else float(v)
    return int(num * mult)


def parse_langs(value: str | None) -> list[str]:
    return [s.strip() for s in (value or "").replace(";", ",").split(",")
            if s.strip()]


def _clock_seconds(part: str) -> float:
    pieces = [p.strip() for p in part.split(":")]
    if len(pieces) > 3 or not pieces:
        raise ValueError(f"bad time: {part.strip()!r}")
    total = 0.0
    for piece in pieces:
        if not piece.isdigit():
            raise ValueError(f"bad time: {part.strip()!r}")
        total = total * 60 + int(piece)
    return total


def _clock(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def parse_sections(value: str | None) -> tuple[str, str]:
    """`1:30-2:45` (or yt-dlp's `*00:01:30-00:02:45`) -> a canonical pair.

    The v0.22.0 review's #2: wanting a 30-second clip of a 3-hour podcast
    meant downloading all of it. Only the plain time-range form is offered —
    no chapter or date syntax — and junk is refused with a message the user
    can act on.
    """
    text = (value or "").strip().lstrip("*").strip()
    if not text:
        raise ValueError("a clip needs a start and an end, e.g. 00:01:30-00:02:45")
    start_text, sep, end_text = text.partition("-")
    if not sep or not start_text.strip() or not end_text.strip():
        raise ValueError("use START-END, e.g. 00:01:30-00:02:45")
    start, end = _clock_seconds(start_text), _clock_seconds(end_text)
    if end <= start:
        raise ValueError("the clip must end after it starts")
    if end - start > 24 * 3600:
        raise ValueError("that clip is longer than 24 hours")
    return _clock(start), _clock(end)


def subfolder_prefix(mode: str | None) -> str:
    """The folder a download lands in, inside the download folder.

    The review's #1 finding: everything landed flat, so "Episode 1.mp4" from
    three different courses collided and Android's `Movies/suravidl` became
    one pile. `%(playlist_title&{}/|)s` is yt-dlp's conditional-field syntax:
    the folder appears only when the field has a value.
    """
    if mode == "site":
        return "%(webpage_url_domain)s/"
    if mode == "playlist":
        return "%(playlist_title&{}/|)s"
    return ""


def validate_template(value: str) -> str:
    """A filename template, now with optional RELATIVE subfolders.

    The v0.22.0 feature review found every playlist and channel download
    landing flat in one folder — "Episode 1.mp4" from three different courses
    collides, and on Android `Movies/suravidl` becomes a swamp. Relative
    segments (`channel/%(title)s.%(ext)s`) are allowed now; anything that can
    climb out of the download folder is still refused.
    """
    v = (value or "").strip()
    if not v:
        raise ValueError("filename_template cannot be empty")
    if len(v) > 200:
        raise ValueError("filename_template is too long")
    if "\\" in v or "\x00" in v:
        raise ValueError("filename_template must use '/' as the separator")
    if v.startswith("/"):
        raise ValueError("filename_template must be a relative path "
                         "(no leading '/')")
    for segment in v.split("/"):
        if segment in ("", ".", ".."):
            raise ValueError("filename_template cannot contain empty or "
                             "'..' path segments")
        # a Windows drive prefix (`D:sub`) re-roots pathlib's join and escapes
        # the download folder (v0.40.10 audit)
        if len(segment) >= 2 and segment[1] == ":" and segment[0].isalpha():
            raise ValueError("filename_template cannot use a drive letter")
    if "%(ext)s" not in v:
        raise ValueError("filename_template must contain %(ext)s")
    return v


def disambiguating_template(template: str) -> str | None:
    """The same template with the site's id worn before the extension.

    The escape hatch for a name collision with a DIFFERENT video (v0.46.17):
    when a download lands on a file that belongs to another video, it is
    re-run under this variant, so the user's chosen template stays
    recognizable and the name is escaped by the one string every site makes
    unique. None when the template already carries %(id)s (a collision then
    means the file IS this video's) or has no final %(ext)s to sit before.
    """
    if "%(id)s" in template:
        return None
    head, token, tail = template.rpartition("%(ext)s")
    if not token or tail.strip():
        return None
    base = head.rstrip("._- ")
    sep = head[len(base):]
    return f"{base} [%(id)s]{sep}{token}"


def validate_proxy(value: str) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    if any(c.isspace() for c in v):
        raise ValueError("proxy must not contain spaces")
    parsed = urlparse(v)
    if parsed.scheme not in PROXY_SCHEMES or not parsed.hostname:
        raise ValueError(f"proxy must be one of {PROXY_SCHEMES}, "
                         f"e.g. socks5://127.0.0.1:1080")
    return v


def validate_sponsorblock_categories(value: str) -> str:
    cats = parse_langs(value)
    unknown = [c for c in cats if c not in SPONSORBLOCK_CATEGORIES]
    if unknown:
        raise ValueError(f"unknown sponsorblock categories: {unknown} "
                         f"(known: {list(SPONSORBLOCK_CATEGORIES)})")
    return ", ".join(cats)


_BASELINE_OPTS: dict | None = None


def _same(a, b) -> bool:
    """Structural equality; opaque objects (DateRange etc.) compare by str()."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return set(a) == set(b) and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, (str, int, float, bool, type(None))):
        return a == b
    return str(a) == str(b)


def _baseline_opts() -> dict:
    """The full option dump yt-dlp produces for an EMPTY argument list."""
    global _BASELINE_OPTS
    if _BASELINE_OPTS is None:
        import yt_dlp

        _BASELINE_OPTS = yt_dlp.parse_options([]).ydl_opts
    return _BASELINE_OPTS


def parse_raw_args(raw: str | None) -> dict:
    """Parse a raw yt-dlp argument string into YoutubeDL options.

    Uses yt-dlp's own parser (shlex-split, never a shell). The parser returns
    a FULL option dump with every default filled in; merging that wholesale
    would silently clobber the engine's choices, so only options the
    arguments actually changed (versus an empty argv) are kept. Flags the
    engine owns are refused with ValueError naming them.
    """
    import shlex
    from optparse import OptParseError

    import yt_dlp

    raw = (raw or "").strip()
    if not raw:
        return {}
    try:
        argv = shlex.split(raw)
    except ValueError as e:
        raise ValueError(f"could not parse raw arguments: {e}") from e

    banned = sorted({f.split("=", 1)[0] for f in argv
                     if f.split("=", 1)[0] in DENIED_RAW_FLAGS})
    if banned:
        reasons = "; ".join(f"{f} ({DENIED_RAW_FLAGS[f]})" for f in banned)
        raise ValueError(f"these arguments are not allowed: {reasons}")

    try:
        parsed = yt_dlp.parse_options(argv).ydl_opts
    except (OptParseError, SystemExit) as e:
        text = str(e).strip()
        msg = text.splitlines()[-1].strip() if text else "invalid arguments"
        raise ValueError(f"yt-dlp rejected those arguments: {msg}") from e

    baseline = _baseline_opts()
    opts: dict = {}
    for key, value in parsed.items():
        if _same(value, baseline.get(key)):
            continue  # untouched default
        if key in DENIED_RAW_KEYS:
            flag = DENIED_RAW_KEYS[key]
            raise ValueError(f"these arguments are not allowed: {flag}")
        opts[key] = value
    return opts


def build_download_opts(settings: dict, download_dir, archive_path=None,
                        raw_args: str | None = None,
                        cache_dir=None) -> dict:
    """yt-dlp options derived from user settings (no per-job overrides here)."""
    opts: dict = {}
    pps: list[dict] = []

    # the stored template wins; an untouched default follows the chosen
    # title budget, so "long" is not silently capped at the default's 100B
    from .names import limit_for, template_for, title_filter

    template = settings.get("filename_template") or ""
    if not template or template == DEFAULT_TEMPLATE:
        template = template_for(settings)
    outtmpl = str(Path(download_dir) / (subfolder_prefix(settings.get("subfolders"))
                                        + template))

    # -- clip: download only a section (review #2) -------------------------
    sections = (settings.get("download_sections") or "").strip()
    if sections:
        # yt-dlp's download_range_func takes SECONDS (its CLI parses the
        # "mm:ss" text into floats first) — passing the text makes the
        # downloader die with "Unknown format code 'f'" (v0.22.0)
        from yt_dlp.utils import download_range_func, parse_duration

        start, end = parse_sections(sections)
        opts["download_ranges"] = download_range_func(
            None, [(parse_duration(start), parse_duration(end))])
        opts["force_keyframes_at_cuts"] = True

    # -- live streams (v0.22.0 review #8) -----------------------------------
    # Recording from the beginning needs the site to still serve it; when the
    # stream is long past, yt-dlp records from "now" instead of failing.
    if settings.get("live_from_start"):
        opts["live_from_start"] = True

    # things the settings asked for but this ffmpeg cannot do: the job
    # still succeeds and the finished card quotes these (owner's request,
    # 2026-10-10 — a caveat must never ride silently)
    notices: list[str] = []
    # -- the container the job will actually wear (v0.47.5 "the carrier") --
    # "auto" picks what the requested work needs: embedding text subtitles
    # is a copy in MKV and a lossy encode (mov_text) in MP4 — and some
    # builds cannot encode it at all. An explicit choice always wins.
    container = settings.get("video_container") or "auto"
    sub_mode = settings.get("subtitles_mode", "off")
    if container == "auto" and sub_mode == "embed":
        container = "mkv"
        notices.append(
            "auto picked MKV so subtitles embed cleanly — MP4 would convert "
            "them (lossily, and some builds cannot at all)")

    # -- subtitles ---------------------------------------------------------
    if sub_mode != "off":
        opts["writesubtitles"] = True
        if settings.get("subtitles_auto"):
            opts["writeautomaticsub"] = True
        langs = parse_langs(settings.get("subtitles_langs")) or ["en"]
        opts["subtitleslangs"] = langs
        if settings.get("subtitles_to_srt"):
            # TVs and most players want .srt, not YouTube's .vtt (review #4)
            opts["subtitlesformat"] = "srt"
            pps.append({"key": "FFmpegSubtitlesConvertor", "format": "srt",
                        "when": "before_dl"})
        if sub_mode == "embed":
            # Embedding text subs into an MP4 converts them to mov_text —
            # an ENCODE the phone's ffmpeg cannot do (see the probe above).
            # MKV carries text subs by COPY, so it needs no encoder. When
            # neither holds, the subs stay what writesubtitles already
            # made them: sidecar files beside the video, instead of the
            # whole post-process pass dying on "Encoder not found"
            # (2026-10-10 field report).
            if container == "mkv" or \
                    ffmpeg_can_encode("mov_text"):
                pps.append({"key": "FFmpegEmbedSubtitle",
                            "already_have_subtitle": True})
            else:
                notices.append(
                    "subtitles are kept as files beside the video — this "
                    "phone's ffmpeg cannot embed them into MP4 (the MKV "
                    "container can)")

    # -- sponsorblock (mirrors CLI: SponsorBlock then ModifyChapters) ------
    sb_mode = settings.get("sponsorblock_mode", "off")
    if sb_mode != "off":
        cats = set(parse_langs(settings.get("sponsorblock_categories"))) & \
            set(SPONSORBLOCK_CATEGORIES)
        if cats:
            pps.append({"key": "SponsorBlock", "categories": cats,
                        "when": "after_filter"})
            pps.append({"key": "ModifyChapters",
                        "remove_sponsor_segments":
                            cats if sb_mode == "remove" else set()})

    # -- metadata ----------------------------------------------------------
    if settings.get("embed_metadata"):
        pps.append({"key": "FFmpegMetadata", "add_metadata": True})

    # -- thumbnail ---------------------------------------------------------
    if settings.get("embed_thumbnail"):
        opts["writethumbnail"] = True
        # don't write playlist-level thumbnails (the CLI does the same)
        outtmpl = {"default": outtmpl, "pl_thumbnail": ""}
        pps.append({"key": "EmbedThumbnail", "already_have_thumbnail": True})

    # -- network -----------------------------------------------------------
    ratelimit = parse_rate_limit(settings.get("rate_limit"))
    if ratelimit:
        opts["ratelimit"] = ratelimit
    fragments = int(settings.get("fragments") or 1)
    if fragments > 1:
        opts["concurrent_fragment_downloads"] = fragments
    proxy = (settings.get("proxy") or "").strip()
    if proxy:
        opts["proxy"] = proxy

    # -- archive -----------------------------------------------------------
    if settings.get("archive") and archive_path and \
            not settings.get("archive_ignore"):
        # archive_ignore is a per-job escape hatch: the review's #7 — once a
        # video is in the archive the user could never download it again
        # (deleted by mistake, or they want a better quality now)
        opts["download_archive"] = str(archive_path)

    # -- cache location (v0.24.9) ------------------------------------------
    # yt-dlp's own cache (player JS, signature data — always re-fetchable)
    # had no owner: nothing counted it, nothing cleared it, and on Android
    # the default landed in app *data*, where even the system's Clear-cache
    # button cannot reach it. Pointed at a directory the engine owns, so
    # Settings can show it and the delete buttons can free it.
    if cache_dir:
        opts["cachedir"] = str(cache_dir)

    # -- curated groups (verbosity · workarounds · geo · extractor args) ---
    opts.update(curated_settings_opts(settings))

    # -- container (review #3) ---------------------------------------------
    # MKV/WebM will not open in QuickTime, iOS Files, many Smart TVs or
    # WhatsApp, so a "successful" download can look corrupt to a casual user.
    # Remux repackages without re-encoding — the streams keep their quality.
    if container in ("mp4", "mkv"):
        opts["merge_output_format"] = container
        if ffmpeg_exe():
            pps.append({"key": "FFmpegVideoRemuxer", "preferedformat": container})
        else:
            # v0.47.12: a remux is an ffmpeg pass. Asking for one on a box
            # without ffmpeg turns a finished download into a failed job.
            notices.append(
                f"the file keeps its original container — repacking it as "
                f"{container} needs ffmpeg")

    opts["outtmpl"] = outtmpl
    # A title that is a token, or longer than the preset, is rewritten before
    # yt-dlp prepares the file name — no post-download rename, and `[id]`
    # still keeps the file unique (v0.49.12)
    opts["match_filter"] = title_filter(limit_for(settings))
    if pps:
        opts["postprocessors"] = pps
    if notices:
        # jobs pops this before yt-dlp sees the opts; the finished card
        # quotes it (see _execute)
        opts["__sv_notices"] = notices

    # -- raw arguments (Advanced tier, default-OFF) ------------------------
    # Applied last: a power user's explicit flags win over the settings they
    # overlap with (job-level format/preset still override afterwards).
    if raw_args is None and settings.get("raw_args_enabled"):
        raw_args = settings.get("raw_args") or ""
    if raw_args:
        extra = parse_raw_args(raw_args)
        extra_pps = extra.pop("postprocessors", None)
        opts.update(extra)
        if extra_pps:
            opts["postprocessors"] = list(opts.get("postprocessors") or []) + \
                list(extra_pps)
    return opts
