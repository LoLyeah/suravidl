"""Format intents, postprocessor labels, and error-classification helpers for jobs."""
from __future__ import annotations

import errno
import re
import time
from pathlib import Path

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


# A refusal a page cannot fix: the take is gone or not for this country, so
# asking the page again only spends mobile data and risks its fallback player.
_NOT_EXPIRY = ("not available in your country", "geo-restricted",
               "geo restricted", "blocked in your country",
               "removed by the uploader", "has been removed", "was deleted",
               "video unavailable", "this video is private")

# The ways a signed address says "too late": a CDN link that outlived its
# minutes. Deliberately narrow — a 403 can also mean geo or login, and the
# page route is only worth a try when the address itself is the problem.
_EXPIRY_MARKERS = ("http error 401", "http error 403", "http error 410",
                   "403: forbidden", "410: gone", "401: unauthorized",
                   "server returned 401", "server returned 403",
                   "server returned 410", "request has expired",
                   "signature expired", "url has expired", "link has expired",
                   "token has expired")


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


def _stop_requested(job: dict) -> bool:
    """Did the user ask this job to stop — cancel or pause?

    Both share the same cooperative stop: the worker returns at its next
    progress hook, which is also what keeps the partial `.part` file on disk.
    `cancelled` means "I do not want this"; `paused` means "not now, keep the
    bytes" (v0.22.0 feature review #6).
    """
    return job["status"] in ("cancelled", "paused")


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


def validate_create_inputs(
    url: str,
    fmt: str | None,
    preset: str | None,
    playlist_items: str | None,
    raw_args: str | None,
    overrides: dict | None,
    xor_key: str | None,
    page_url: str | None,
    audio_url: str | None,
    extra_headers: dict | None,
    *,
    url_max: int,
    playlist_items_re,
    scrub_url_fn,
    safe_headers_fn,
) -> tuple[str, str | None, str | None, str | None, dict | None, str | None, str | None, str | None, dict | None]:
    """Validate and normalize inputs for JobManager.create()."""
    from .classify import blocked_reason
    from .settings import validate_overrides

    url = (url or "").strip()
    if not url:
        raise ValueError("a job needs a URL")
    if len(url) > url_max:
        raise ValueError(f"that URL is too long (max {url_max} characters)")
    why = blocked_reason(url)
    if why:
        raise ValueError(why)

    page_url = scrub_url_fn(page_url)
    if page_url:
        if len(page_url) > url_max:
            raise ValueError("that page URL is too long")
        why = blocked_reason(page_url)
        if why:
            raise ValueError(why)

    audio_url = scrub_url_fn(audio_url)
    if audio_url:
        if len(audio_url) > url_max:
            raise ValueError("that audio URL is too long")
        why = blocked_reason(audio_url)
        if why:
            raise ValueError(why)

    overrides = (validate_overrides(overrides) or None) if overrides else None
    if preset and fmt:
        raise ValueError("pass either 'preset' or 'fmt', not both")
    if preset:
        preset_opts(preset)
    if playlist_items is not None:
        playlist_items = str(playlist_items).strip()
        if playlist_items and not playlist_items_re.match(playlist_items):
            raise ValueError(
                "playlist_items must look like '1-10', '2', '1,3,5-9' "
                "or be empty for the whole playlist")
    if raw_args is not None:
        raw_args = str(raw_args).strip() or None
        if raw_args:
            from .download_opts import parse_raw_args

            parse_raw_args(raw_args)
    extra_headers = safe_headers_fn(extra_headers)
    if xor_key is not None:
        from .obfuscated import decode_key

        xor_key = str(xor_key).strip() or None
        if xor_key:
            decode_key(xor_key)
    return (url, playlist_items, raw_args, xor_key, overrides,
            page_url, audio_url, preset, extra_headers)
