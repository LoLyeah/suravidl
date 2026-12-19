"""Single-job execution pipeline: progress hook, option assembly, and finalization."""
from __future__ import annotations

import logging
import time
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path

from . import trust
from .auth import explain_download_error
from .job_intents import (
    NO_FFMPEG_PICK,
    _AlreadyInLibrary,
    _Cancelled,
    _DiskFull,
    _MUX_PPS,
    _default_format,
    _drop_subtitles,
    _is_chain_error,
    _is_disk_error,
    _is_subtitle_error,
    _pp_note,
    _stop_requested,
    _subtitle_files,
    _subtitle_reason,
    declares_no_audio,
    ffmpeg_opts,
    preset_opts,
)
from .job_store import DISK_FLOOR_BYTES
from .obfuscated import maybe_materialize

log = logging.getLogger("suravidl.jobs")


def make_progress_hook(mgr, job: dict, target_dir: Path, opts: dict,
                       skip_dups: bool, dup_state: dict,
                       *, stat_size_fn, disk_free_fn):
    """Build the yt-dlp progress/postprocessor hook for one job execution."""
    last_save = time.monotonic()
    last_partials_len = len(job.get("partials") or [])
    last_had_fp = bool(job.get("filepath"))

    def _will_mux(d_info: dict) -> bool:
        if (opts.get("postprocessors") or opts.get("merge_output_format")
                or job.get("audio_url")):
            return True
        if len(d_info.get("requested_formats") or []) > 1:
            return True
        return (d_info.get("acodec") == "none"
                and d_info.get("vcodec") != "none")

    def hook(d):
        nonlocal last_save, last_partials_len, last_had_fp
        now = time.monotonic()
        mgr._last_tick[job["id"]] = now
        if not job.get("live") and (d.get("info_dict") or {}).get("is_live"):
            job["live"] = True
        if _stop_requested(job):  # stop requested mid-run
            raise _Cancelled()
        d_info = d.get("info_dict") or {}
        if _pp_note(job, d):     # a postprocessor step, not a download
            if (d.get("status") == "started"
                    and d.get("postprocessor") in _MUX_PPS):
                mux_bytes = (stat_size_fn(job)
                             or job["progress"].get("total_bytes") or 0)
                if mux_bytes and mux_bytes > 0:
                    free = disk_free_fn(target_dir)
                    if free is not None and free < mux_bytes:
                        raise _DiskFull(mux_bytes, free)
            mgr._save(job)
            last_save = now
            return
        if (not dup_state["checked"] and skip_dups
                and job.get("playlist_items") is None
                and d.get("status") == "downloading"):
            vid = str(d_info.get("id") or job.get("video_id") or "").strip()
            if vid:
                dup_state["checked"] = True
                dup = mgr.library_copy(vid, exclude_job_id=job["id"])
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
                free = disk_free_fn(target_dir)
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
                mgr._save(job)
                last_save = now
                last_partials_len = cur_partials_len
                last_had_fp = cur_had_fp
        elif d["status"] == "finished":
            if _will_mux(d_info):
                mux_bytes = (stat_size_fn(job)
                             or d.get("total_bytes")
                             or job["progress"].get("total_bytes") or 0)
                if mux_bytes and mux_bytes > 0:
                    free = disk_free_fn(target_dir)
                    if free is not None and free < mux_bytes:
                        raise _DiskFull(mux_bytes, free)
            job["status"] = "merging"
            mgr._save(job)
            last_save = now

    return hook


def build_execute_opts(mgr, job: dict, target_dir: Path,
                       fmt: str | None, extra_headers: dict | None,
                       hook, *, opts: dict | None = None) -> tuple[dict, list[str]]:
    """Assemble yt-dlp options and initial caveat notices for a job."""
    if opts is None:
        opts = {}
    opts.update({
        "quiet": True,
        "no_warnings": True,
        "outtmpl": str(target_dir / "%(title).100B [%(id)s].%(ext)s"),
        "progress_hooks": [hook],
        "postprocessor_hooks": [hook],
    })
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
    if mgr._download_opts:
        settings_opts = dict(mgr._download_opts(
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
    opts["__sv_path_owner"] = mgr._path_belongs_to
    # the caveat channel PP-side notes ride in (v0.46.17): yt-dlp
    # copies the opts dict, but this list OBJECT is shared with every
    # copy — it is how a fixed/caveat note reaches the card when the
    # returned info dict cannot carry it (see ytdlp_adapter._deliver_notice)
    opts["__sv_notices_out"] = []
    # Stable source URL for GenericIE id hashing — obfuscated HLS streams run
    # through an ephemeral 127.0.0.1:<port>/master.m3u8 proxy, whose port
    # changes on every retry.
    opts["__sv_source_url"] = job.get("url") or ""
    return opts, notices


def finalize_playlist(mgr, job: dict, info: dict, opts: dict) -> None:
    """Record playlist outputs and verify at least one entry landed."""
    entries = [e for e in (info.get("entries") or []) if e]
    job["title"] = info.get("title") or "playlist"
    job["filepath"] = str(mgr.download_dir)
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


def finalize_single(mgr, job: dict, info: dict, opts: dict,
                    target_dir: Path, run_url: str, skip_dups: bool) -> dict:
    """Handle single-file skips, audio join, finish-meta, and audio/length probes."""
    req = (info.get("requested_downloads") or [{}])[0]
    job["title"] = info.get("title")
    job["filepath"] = req.get("filepath") or info.get("filepath")
    if not job["filepath"] and opts.get("download_archive"):
        # a URL already in the archive is skipped by design
        job["note"] = "already in the archive — skipped"
        job["filepath"] = str(mgr.download_dir)
    if not job["filepath"]:
        raise RuntimeError("download finished but no filepath reported")
    # v0.46.9 "the cut": yt-dlp skips an existing output and
    # still exits 0 — verified live, requested_downloads[0]
    # carries the skip flag on the skip and points at
    # the PRE-EXISTING file. A ranged "download" that fetched
    # nothing must not read as a section delivered (critique
    # round 3's P0: 0.216s, 0 bytes, "Filed").
    from .ytdlp_adapter import was_skipped_existing

    if was_skipped_existing(req) and not opts.get("download_archive"):
        if opts.get("download_ranges"):
            raise RuntimeError(
                "nothing was fetched — the file already exists "
                "on disk, so the section was never cut. Use the "
                "player's Cut this take, or delete the file to "
                "fetch the section fresh.")
        # v0.46.17 "the namesake": the file at that name may belong
        # to a DIFFERENT video — a skip is only "already downloaded"
        # when the file is really this video's
        escaped = mgr._escape_namesake(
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
                dup = (mgr.library_copy(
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
        mgr._join_audio(job, opts, target_dir)
    # this download only: rename/tag/split it (v0.47.29)
    try:
        mgr._apply_finish_meta(job)
    except Exception as e:  # noqa: BLE001 - never fail a good download
        log.warning("finish-meta failed for %s: %s", job.get("id"), e)
    # A silent file is worse than a visible failure (Gemini 4 Neon,
    # 2026-11-22): ask the file itself whether it has a sound
    # track, retry once through the page when it does not, and say
    # so on the card when even that cannot find one.
    probe = mgr._probe_file(job.get("filepath"))
    if probe is not None:
        if not probe["audio"]:
            if declares_no_audio(info):
                # the site said so before we asked: a muted clip
                # is not a failed download
                mgr._note(job, "this video has no sound track")
            else:
                retried_probe: list = []
                if mgr._retry_with_page(job, opts, target_dir,
                                        _probe_out=retried_probe):
                    probe = (retried_probe[0] if retried_probe
                             else mgr._probe_file(job.get("filepath")))
                else:
                    mgr._note(job, "downloaded without sound — the "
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
                    and not (job.get("overrides") or {}).get("split_chapters")):
                mgr._note(job, "the file is shorter than the "
                               f"source ({int(got)} s of "
                               f"{int(expected)} s)")
    return info


def execute_job(mgr, job: dict, fmt: str | None, extra_headers: dict | None,
                *, extract_fn, stat_size_fn, disk_free_fn) -> None:
    """Execute one download job end-to-end with recovery, dedupe, and persistence."""
    if _stop_requested(job):  # cancelled or paused while queued
        return
    # the job's own folder, not "whatever Settings says today": a row
    # resumed after a download-folder change must find its .part again
    # (v0.45.17 audit B/F3)
    target_dir = Path(job.get("download_dir") or mgr.download_dir)
    start_needed = max(DISK_FLOOR_BYTES, int(job.get("_disk_needed") or 0))
    start_free = disk_free_fn(target_dir)
    if mgr._is_dir_blocked(target_dir) or (
            start_free is not None and start_free < start_needed):
        mgr._pause_for_disk(
            job, target_dir, needed=start_needed, free=start_free
        )
        return
    # A worker has taken this job — say so at once. The label used to
    # flip only on yt-dlp's first progress event, so a download that
    # stalled inside the network layer before its first byte sat at
    # QUEUED for its entire run (2026-10-08 field report: "why is it
    # still queued?" — the job had been claimed and was hanging).
    with mgr._lock:
        # flip only a row that is still waiting: a job pushed to a
        # terminal state between enqueue and claim (cancelled, or a
        # retry-lane switch that failed it first) must keep the word
        # it was given — v0.45.21's flip clobbered it back to
        # "downloading" and a retry then answered "cannot retry job
        # in status 'downloading'" (caught under the loaded suite)
        if not _stop_requested(job) and job.get("status") == "queued":
            job["status"] = "downloading"
        mgr._last_tick[job["id"]] = time.monotonic()
    mgr._save(job)

    dup_state = {"checked": False}
    overrides = job.get("overrides") or {}
    skip_dups = bool(overrides.get("skip_duplicates", mgr._skip_duplicates))
    if overrides.get("archive_ignore"):
        # "download even if archived" also means bypass library dedupe
        skip_dups = False
    if skip_dups and job.get("playlist_items") is None:
        pre_vid = str(job.get("video_id") or "").strip()
        if pre_vid:
            dup = mgr.library_copy(pre_vid, exclude_job_id=job["id"])
            if dup is not None:
                mgr._finish_duplicate(
                    job,
                    video_id=pre_vid,
                    existing_id=dup["id"],
                    filename=dup["filename"],
                )
                mgr._save(job)
                mgr._fire_complete(job)
                return

    opts: dict = {}
    hook = make_progress_hook(
        mgr, job, target_dir, opts, skip_dups, dup_state,
        stat_size_fn=stat_size_fn, disk_free_fn=disk_free_fn,
    )
    opts, notices = build_execute_opts(
        mgr, job, target_dir, fmt, extra_headers, hook, opts=opts,
    )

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
        with (mgr._cookie_session() if mgr._cookie_session
              else nullcontext()) as cookie_opts:
            if cookie_opts:
                opts.update(cookie_opts)
            try:
                info = extract_fn(opts, run_url, download=True, retry_refresh=True) or {}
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
                    info = extract_fn(opts, run_url, download=True,
                                      retry_refresh=True) or {}
                elif _is_subtitle_error(e):
                    # a subtitle sidecar is not the download: when the site
                    # refuses to serve captions (YouTube throttles them
                    # hard), retry once without them instead of losing the
                    # media
                    subs_skipped = _subtitle_reason(e)
                    _drop_subtitles(opts)
                    info = extract_fn(opts, run_url, download=True,
                                      retry_refresh=True) or {}
                elif (rescued := mgr._extract_expired_through_page(job, opts, e)) is not None:
                    info = rescued
                    mgr._note(job, "the link had expired — continued from the page"
                              if job.pop("_page_carried", False)
                              else "the link had expired — fetched it again from the page")
                else:
                    raise
        if subs_skipped:
            job["note"] = (f"subtitles could not be fetched ({subs_skipped})"
                           " — downloaded without them")
        if (not dup_state["checked"] and skip_dups
                and job.get("playlist_items") is None
                and not opts.get("download_archive")
                and not opts.get("download_ranges")
                and (info or {}).get("_type") != "playlist"):
            vid = str((info or {}).get("id") or job.get("video_id") or "").strip()
            req0 = ((info or {}).get("requested_downloads") or [{}])[0]
            reported = req0.get("filepath") or (info or {}).get("filepath")
            if vid and not reported:
                dup = mgr.library_copy(vid, exclude_job_id=job["id"])
                if dup is not None:
                    raise _AlreadyInLibrary(
                        vid,
                        dup["id"],
                        dup["filename"],
                        title=(info or {}).get("title"),
                    )
        if (info or {}).get("_type") == "playlist":
            finalize_playlist(mgr, job, info, opts)
        else:
            info = finalize_single(
                mgr, job, info, opts, target_dir, run_url, skip_dups)
        with mgr._lock:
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
            mgr._publish_terminal(
                job, status="completed",
                completed_at=datetime.now(timezone.utc).isoformat())
    except _AlreadyInLibrary as e:
        mgr._finish_duplicate(
            job,
            video_id=e.video_id,
            existing_id=e.existing_id,
            filename=e.filename,
            title=e.title,
            part_target=e.part_target,
            tmp_target=e.tmp_target,
        )
    except _DiskFull as e:
        mgr._pause_for_disk(job, target_dir, needed=e.needed, free=e.free)
    except _Cancelled:
        if not _stop_requested(job):   # keep the word the user asked for
            mgr._publish_terminal(job, status="cancelled")
        with mgr._lock:
            job["error"] = ("paused by user" if job["status"] == "paused"
                            else "cancelled by user")
    except Exception as e:  # noqa: BLE001 - surfaced to the UI
        if _stop_requested(job):  # raced with cancel/pause
            with mgr._lock:
                job["error"] = ("paused by user" if job["status"] == "paused"
                                else "cancelled by user")
        elif _is_disk_error(e):
            mgr._pause_for_disk(
                job, target_dir, needed=DISK_FLOOR_BYTES,
                free=disk_free_fn(target_dir), enospc=True,
            )
        else:
            # name the layer that broke, not just the symptom (v0.47.21)
            note = None
            raw = str(e).lower()
            if any(k in raw for k in ("timed out", "timeout", "connection",
                                      "name or service", "resolve", "refused",
                                      "ssl", "certificate", "network",
                                      "no route", "unreachable")):
                try:
                    from .diagnose import note_for

                    note = note_for(job["url"], timeout=4.0)
                except Exception:  # noqa: BLE001 - a probe must never fail a job
                    pass
            if note:
                with mgr._lock:
                    job["note"] = note
            mgr._publish_terminal(
                job, status="error", error=explain_download_error(str(e)))
    finally:
        job.pop("_rescued_url", None)
        if hls is not None:
            hls.stop()
        mgr._save(job)
    mgr._fire_complete(job)
