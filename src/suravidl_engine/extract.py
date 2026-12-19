"""One extraction call for the whole engine, with the two refusals that are
worth a second attempt handled in ONE place.

TikTok's web front refuses a fraction of fetches from any given network
("Unexpected response from webpage request" — the challenge page never
arrives); yt-dlp's own tracker treats it as intermittent: "roughly a third
of requests fail ... the same videos download fine individually, and that's
what the repeated passes are for" (yt-dlp/yt-dlp#17604). Two more attempts
turn that refusal into a non-event — and they step aside from the exact
request that was refused: a refusal is per-fingerprint, so three identical
requests earn three identical answers. Each retry wears a different user
agent (the served-when-different workaround the tracker documents).

The second: signed CDN links rotate mid-transfer. A download that dies on an
HTTP 403/410 *after bytes had arrived* was not refused — its link expired
while it ran. cobalt calls the cure a transplant (it rewrites the running
stream); here it falls out of re-running the extraction: yt-dlp's own
`continuedl` resumes the `.part` from where it stopped, with a fresh URL
under it. The transplant is offered once, and only when bytes actually
arrived — a 403 before any progress is the site's answer, and is passed
through untouched.

Third: covers that arrive without a usable name. TikTok serves cover
images from URLs that end in `.image` — the file lands as `<title>.image`
while its bytes are a plain JPEG. When the thumbnail is embedded, yt-dlp
reads that name, decides it cannot be jpg/jpeg/png, and converts — and the
conversion hands ffmpeg an extensionless name no build can map to a codec
("Error opening output files: Invalid argument", seen on Android first,
2026-10-05; the desktop failed identically). The file's bytes know what it
is, so the name is corrected before any reader runs.

Every other error raises on the spot — a retry must never paper over a real
answer.
"""
from __future__ import annotations

import time
from urllib.parse import urlparse

from .download_opts import tiktok_safe_format

_ADAPTER_EXPORTS = frozenset({
    "SafeRemuxPP", "ShortIdPP", "StreamCopyFixPP", "ThumbnailExtFixPP",
    "_attach_short_id", "_attach_stream_copy_fix", "_attach_thumbnail_ext_fix",
    "_deliver_notice", "_guard_remux_overwrites",
    "_install_safe_thumbnail_embed", "_sniff_image_ext",
    "install_download_hooks",
})


def __getattr__(name: str):
    if name == "yt_dlp":
        import yt_dlp as _yt_dlp

        globals()["yt_dlp"] = _yt_dlp
        return _yt_dlp
    if name in _ADAPTER_EXPORTS:
        from . import ytdlp_adapter

        val = getattr(ytdlp_adapter, name)
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _yt_dlp():
    mod = globals().get("yt_dlp")
    return mod if mod is not None else __getattr__("yt_dlp")

TIKTOK_FLAKE_PHRASES = (
    # the webpage came back with neither challenge nor hydration data
    "unexpected response from webpage request",
    # the challenge page arrived but its payload could not be read / solved
    "unable to extract challenge data",
    "unable to solve js challenge",
    # challenge solved, but the second fetch still carried no hydration data
    "unable to extract universal data for rehydration",
)

REFRESH_PHRASES = (
    "http error 403",   # the signature rotated mid-transfer
    "http error 410",   # the link is gone
    "expired",
    "signature",
)

ATTEMPTS = 3
BACKOFF = (0.8, 2.0)
REFRESH_PAUSE = 0.5

# The faces the TikTok retries wear. Attempt one is exactly what the caller
# asked for; a refusal is per-fingerprint (the same request earns the same
# answer), so the retries step aside from it the way the community does —
# a user agent that does not match the impersonated browser is served where
# the newest Chrome profile is turned away (yt-dlp/yt-dlp#17604).
RETRY_USER_AGENTS = (
    None,   # attempt 1: the caller's own options, untouched
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:154.0) Gecko/20100101 Firefox/154.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36 OPR/118.0.0.0",
)


def _with_user_agent(opts: dict, ua: str) -> dict:
    """A copy of opts whose request wears the given User-Agent."""
    headers = dict(opts.get("http_headers") or {})
    headers["User-Agent"] = ua
    return {**opts, "http_headers": headers}


def is_tiktok_flake(error: object) -> bool:
    """Is this failure TikTok's intermittent refusal (safe to retry)?"""
    text = str(error).lower()
    return any(phrase in text for phrase in TIKTOK_FLAKE_PHRASES)


def is_expired_link(error: object) -> bool:
    """Did a download die on a link that expired while it ran?"""
    text = str(error).lower()
    return any(phrase in text for phrase in REFRESH_PHRASES)


def _watching_progress(opts: dict, seen: dict) -> dict:
    """opts with a progress note chained in front of the caller's hooks.

    The note is how the transplant knows bytes had arrived; the caller's hooks
    keep their order, their events, and their right to raise (a cancel still
    cancels). The caller's dict is copied, never mutated.
    """
    hooks = list(opts.get("progress_hooks") or [])

    def note(d):
        if (d.get("status") in ("downloading", "finished")
                and (d.get("downloaded_bytes") or 0) > 0):
            seen["bytes"] = True
        for h in hooks:
            h(d)

    return {**opts, "progress_hooks": [note]}


def extract_info(opts: dict, url: str, *, download: bool, sleep=time.sleep,
                 retry_refresh: bool = False):
    """ydl.extract_info with a second (and third) chance for TikTok, and one
    re-extraction for a download that outlived its link (the transplant).

    `retry_refresh=True` is for downloads: after a refusal that arrived *after*
    bytes had been written, the extraction is re-run once for fresh links and
    yt-dlp's own `continuedl` resumes the `.part`. `sleep` is injectable so
    tests never actually wait.
    """
    # TikTok's "audio" is the video's music file, not its soundtrack — for
    # licensed songs a 60 s preview (v0.45.7: "the audio cut after a
    # minute"). Every pick gets its audio side made safe before it runs.
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        host = ""
    if host == "tiktok.com" or host.endswith(".tiktok.com"):
        opts = {**opts, "format": tiktok_safe_format(opts.get("format"))}

    seen = {"bytes": False}
    refresh_left = 1 if (download and retry_refresh) else 0
    tiktok_left = ATTEMPTS - 1
    while True:
        face = RETRY_USER_AGENTS[ATTEMPTS - 1 - tiktok_left]
        base = _with_user_agent(opts, face) if face else opts
        run_opts = _watching_progress(base, seen) if download else base
        seen["bytes"] = False
        ydl_mod = _yt_dlp()
        try:
            with ydl_mod.YoutubeDL(run_opts) as ydl:
                if download:
                    from .ytdlp_adapter import install_download_hooks

                    install_download_hooks(ydl)
                return ydl.sanitize_info(ydl.extract_info(url, download=download))
        except ydl_mod.utils.YoutubeDLError as exc:
            if (refresh_left and seen["bytes"] and is_expired_link(exc)
                    and not is_tiktok_flake(exc)):
                refresh_left -= 1
                print("[link refresh] the download hit a refused/expired link "
                      "after bytes had arrived — re-extracting for fresh links "
                      "and resuming", flush=True)
                sleep(REFRESH_PAUSE)
                continue
            if tiktok_left <= 0 or not is_tiktok_flake(exc):
                raise
            print(f"[TikTok] refused the attempt "
                  f"({ATTEMPTS - tiktok_left}/{ATTEMPTS}) — retrying the "
                  "webpage fetch", flush=True)
            sleep(BACKOFF[ATTEMPTS - 1 - tiktok_left])
            tiktok_left -= 1
