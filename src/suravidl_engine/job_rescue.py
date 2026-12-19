"""Recovery helpers: stale-link page rescue, silent-file page retry, audio join, namesake escape."""
from __future__ import annotations

import logging
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from .job_intents import (
    _AlreadyInLibrary,
    _Cancelled,
    _DiskFull,
    _is_disk_error,
    _is_expiry_error,
)

log = logging.getLogger("suravidl.jobs")


def _tail_matches(part: Path, url: str, opts: dict,
                  *, ydl_factory=None) -> bool:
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
        from .ytdlp_adapter import fetch_range_bytes

        got = fetch_range_bytes(url, start, size - 1, opts,
                                ydl_factory=ydl_factory,
                                expect_status=206)
        if got is None:
            return False
        status, body = got
        return status == 206 and len(body) == n and body == tail
    except Exception:  # noqa: BLE001 - any probe failure leaves the pin off
        return False


def should_pin_partial(target: Path, partial_path: Path,
                       probe: dict | None, probe_opts: dict,
                       *, tail_matches_fn=_tail_matches) -> bool:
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
    return tail_matches_fn(partial_path, stream_url, probe_opts)


def extract_expired_through_page(job: dict, opts: dict, err: BaseException,
                                 *, extract_fn, tail_matches_fn,
                                 note_fn,
                                 should_pin_fn=None) -> dict | None:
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
            probe = extract_fn(probe_opts, page, download=False)
            pinned_ok = (
                should_pin_fn(target, partial_path, probe, probe_opts)
                if should_pin_fn is not None
                else should_pin_partial(
                    target, partial_path, probe, probe_opts,
                    tail_matches_fn=tail_matches_fn,
                )
            )
            if pinned_ok:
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
        info = extract_fn(retry, page, download=True)
    except (_Cancelled, _AlreadyInLibrary, _DiskFull):
        raise
    except Exception as e:  # noqa: BLE001 - a retry that fails leaves the error
        if _is_disk_error(e):
            raise
        log.warning("page rescue failed for %s: %s", job.get("id"), e)
        note_fn(job, "the page could not be fetched either")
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


def retry_with_page(job: dict, opts: dict, target_dir: Path,
                    *, extract_fn, probe_fn, note_fn,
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
        info = extract_fn(retry, page, download=True) or {}
        got = (info.get("requested_downloads") or [{}])[0]
        made = Path(str(got.get("filepath") or info.get("filepath") or ""))
        probe = probe_fn(made) if made.is_file() else None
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
        note_fn(job, "the sniffed address had no sound — fetched the page itself")
        return True
    except Exception as e:  # noqa: BLE001 - a retry that fails leaves the picture
        log.warning("page retry failed for %s: %s", job.get("id"), e)
        return False


def join_audio(job: dict, opts: dict, target_dir: Path,
               *, extract_fn, disk_free_fn, note_fn) -> None:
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
        note_fn(job, "downloaded without sound — ffmpeg is not installed"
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
        info = extract_fn(a_opts, job["audio_url"], download=True) or {}
        got = (info.get("requested_downloads") or [{}])[0]
        audio = Path(str(got.get("filepath") or info.get("filepath") or ""))
        if not audio.is_file():
            raise RuntimeError("the audio track did not arrive")
        mux_bytes = video.stat().st_size + audio.stat().st_size
        free = disk_free_fn(target_dir)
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
        note_fn(job, f"downloaded without sound — {e}")
    finally:
        if audio is not None:
            audio.unlink(missing_ok=True)


def escape_namesake(opts: dict, existing: str, info: dict, job: dict,
                    *, run_url: str | None = None,
                    path_belongs_to_fn, extract_fn) -> dict | None:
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
    if path_belongs_to_fn(existing, vid):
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
    info2 = extract_fn({**opts, "outtmpl": outtmpl},
                       run_url or job["url"],
                       download=True, retry_refresh=True) or {}
    if info2.get("_type") == "playlist" or not info2.get("requested_downloads"):
        return None
    req2 = (info2.get("requested_downloads") or [{}])[0]
    from .ytdlp_adapter import was_skipped_existing

    if was_skipped_existing(req2):
        return None                 # the variant is taken too — skip stands
    landed = Path(str(req2.get("filepath") or info2.get("filepath") or ""))
    job["note"] = (f"the name “{Path(existing).name}” already belonged "
                   f"to a different video — saved beside it as "
                   f"“{landed.name}”")
    return info2
