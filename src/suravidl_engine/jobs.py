"""Job manager: background downloads, live progress, SQLite persistence."""
from __future__ import annotations

import logging
import os
import shutil
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from . import job_files, job_intents, job_rescue, job_runner, job_store
from .job_intents import (
    FORMAT_INTENTS, NO_FFMPEG_PICK, _AlreadyInLibrary, _Cancelled, _DiskFull,
    _MUX_PPS, _PP_LABELS, _default_format, _drop_subtitles, _is_chain_error,
    _is_disk_error, _is_expiry_error, _is_subtitle_error, _pp_note,
    _stop_requested, _subtitle_files, _subtitle_reason, declares_no_audio,
    ffmpeg_opts, preset_opts,
)
from .job_store import (
    ACTIVE_STATUSES, ALLOWED_HEADER_KEYS, DISK_FLOOR_BYTES, REDACTED,
    SCHEMA_VERSION, URL_MAX, _PLAYLIST_ITEMS_RE, _SCHEMA, _disk_note,
    _fmt_free, _fmt_needed, _redacted_headers, _reg_size, _safe_headers,
    _same_file, _scrub_url, redact_job,
)

log = logging.getLogger("suravidl.jobs")

POOL_SIZE = 4
MAX_QUEUE = 500
STALL_LIMIT = 8 * 60.0     # seconds with no progress/postprocessor event
STALL_POLL = 30.0          # watchdog cadence
STALE_TICK_WAIT = 10.0     # "silent for this long" in the delete fast-path
RUNNING_EXIT_WAIT = 15.0   # wait for an unwinding worker before resume/retry


def _disk_free(path: Path | str) -> int | None:
    """Free bytes for `path` using live `jobs.shutil.disk_usage`."""
    return job_store._disk_free(path, disk_usage_fn=shutil.disk_usage)


def _stat_size(job: dict) -> int | None:
    """Bytes on disk for a job's files."""
    return job_store._stat_size(job)


def __getattr__(name: str):
    if name == "yt_dlp":
        import yt_dlp as _yt_dlp
        globals()["yt_dlp"] = _yt_dlp
        return _yt_dlp
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def extract_info(*args, **kwargs):
    from .extract import extract_info as _real
    return _real(*args, **kwargs)


def _tail_matches(part: Path, url: str, opts: dict) -> bool:
    """Range probe using live `jobs.yt_dlp.YoutubeDL`."""
    ydl_mod = globals().get("yt_dlp") or __getattr__("yt_dlp")
    return job_rescue._tail_matches(part, url, opts, ydl_factory=ydl_mod.YoutubeDL)


class JobManager:
    _WIN_BAD = job_files._WIN_BAD
    _WIN_RESERVED = job_files._WIN_RESERVED
    SIDECAR_SUFFIXES = job_files.SIDECAR_SUFFIXES
    SUBTITLE_SUFFIXES = job_files.SUBTITLE_SUFFIXES

    def __init__(self, download_dir, db_path=None, max_concurrent: int = 2,
                 auto_resume: bool = False, cookie_session=None,
                 download_opts=None, skip_duplicates: bool = True):
        self.download_dir = Path(download_dir)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = str(db_path) if db_path else ":memory:"
        self._db_lock = threading.Lock()
        self._con = job_store.open_db_connection(self.db_path)
        self._jobs: dict[str, dict] = {}
        self._sizes: dict[str, tuple] = {}
        self._lock = threading.Lock()
        self._deleted: set[str] = set()
        self._persisted_ids: set[str] = set()
        self._cap_cv = threading.Condition(threading.Lock())
        self._capacity = max(1, int(max_concurrent))
        self._active = 0
        self._running: set[str] = set()
        self._pending: deque = deque()
        self._workers: list[threading.Thread] = []
        self._last_tick: dict[str, float] = {}
        self.on_complete = None
        self._cookie_session = cookie_session
        self._download_opts = download_opts
        self._skip_duplicates = bool(skip_duplicates)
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
                j.get("download_dir") or self.download_dir, DISK_FLOOR_BYTES)
        if disk_paused:
            self._ensure_workers()
        if auto_resume:
            self.resume_interrupted()

    # -- persistence -------------------------------------------------------
    def _init_db(self):
        with self._db_lock:
            job_store.init_db(
                self._con, self.db_path, jobs_out=self._jobs,
                persisted_ids=self._persisted_ids,
                row_to_job_fn=lambda r: job_store.row_to_job(
                    r, stat_size_fn=lambda _: None))

    def _scrub_persisted_cookies(self) -> bool:
        return job_store.scrub_persisted_cookies(self._con)

    @staticmethod
    def _row_to_job(row: dict) -> dict:
        return job_store.row_to_job(row, stat_size_fn=_stat_size)

    def _save(self, job: dict):
        job_store.save_job(
            self._con, self._db_lock, self._persisted_ids,
            self._deleted, self.download_dir, job)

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
               # v0.47.0+: LAST on purpose — older callers pass earlier args positionally
               xor_key: str | None = None,
               audio_url: str | None = None,
               page_url: str | None = None) -> dict:
        (url, playlist_items, raw_args, xor_key, overrides, page_url,
         audio_url, preset, extra_headers) = job_intents.validate_create_inputs(
            url, fmt, preset, playlist_items, raw_args, overrides, xor_key,
            page_url, audio_url, extra_headers,
            url_max=URL_MAX, playlist_items_re=_PLAYLIST_ITEMS_RE,
            scrub_url_fn=_scrub_url, safe_headers_fn=_safe_headers)
        with self._cap_cv:
            pending_count = len(self._pending)
        if pending_count >= MAX_QUEUE:
            raise ValueError(
                f"the queue is full ({MAX_QUEUE} waiting) — let some "
                "downloads finish first")
        target_dir = Path(str(download_dir or self.download_dir))
        free = _disk_free(target_dir)
        disk_low = free is not None and free < DISK_FLOOR_BYTES
        job_id = uuid.uuid4().hex[:12]
        job = {
            "id": job_id, "url": url, "fmt": fmt, "preset": preset,
            "playlist_items": playlist_items, "raw_args": raw_args,
            "overrides": overrides, "headers": extra_headers,
            "xor_key": xor_key or None,
            "status": "paused" if disk_low else "queued",
            "paused_reason": "disk" if disk_low else None,
            "note": (_disk_note(target_dir, free, DISK_FLOOR_BYTES)
                     if disk_low else None),
            "title": None, "filepath": None,
            "partials": list(partials) if partials else None,
            "error": None,
            "progress": {"downloaded_bytes": 0, "total_bytes": None,
                         "speed": None, "eta": None},
            "created_at": datetime.now(timezone.utc).isoformat(),
            "download_dir": str(download_dir or self.download_dir),
            "live": bool(live),
            "video_id": (video_id or None),
            "follow_id": (follow_id or None),
            "duplicate_of": None,
            "audio_url": audio_url, "page_url": page_url,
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
        """File an existing local file (e.g. a cut) as a completed job row."""
        job_id = uuid.uuid4().hex[:12]
        now = datetime.now(timezone.utc).isoformat()
        job = {
            "id": job_id, "url": url, "fmt": None, "preset": None,
            "playlist_items": None, "raw_args": None, "overrides": None,
            "headers": None, "status": "completed", "title": title,
            "filepath": filepath, "partials": None, "error": None,
            "progress": {"downloaded_bytes": 0, "total_bytes": None,
                         "speed": None, "eta": None},
            "created_at": now, "completed_at": now, "files": [filepath],
            "download_dir": str(download_dir or self.download_dir),
            "live": False, "video_id": video_id or None, "follow_id": None,
        }
        if note:
            job["note"] = note
        with self._lock:
            self._jobs[job_id] = job
        self._save(job)
        return self.get(job_id)

    def _publish_terminal(self, job: dict, **fields) -> None:
        """Durable first, visible second."""
        self._save({**job, **fields})
        job.update(fields)

    def get(self, job_id: str) -> dict:
        with self._lock:
            job = dict(self._jobs[job_id])
        job.pop("_requeue_claim", None)
        job.pop("_disk_needed", None)
        job["size_bytes"] = _stat_size(job)
        return job

    def has_video(self, video_id: str) -> bool:
        """Was this exact video completed before, however it was grabbed?"""
        if not video_id:
            return False
        with self._lock:
            return any(
                j.get("video_id") == video_id and j.get("status") == "completed"
                for j in self._jobs.values()
            )

    def library_copy(self, video_id: str,
                     exclude_job_id: str | None = None) -> dict | None:
        """Return the existing completed job id and filename if its file is on disk."""
        if not video_id:
            return None
        with self._lock:
            candidates = [
                {"id": j["id"], "filepath": j.get("filepath"),
                 "files": list(j.get("files") or [])}
                for j in self._jobs.values()
                if j.get("id") != exclude_job_id
                and j.get("video_id") == video_id
                and j.get("status") == "completed"
                and j.get("filepath")
            ]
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
        self, job: dict, *, video_id: str, existing_id: str, filename: str,
        title: str | None = None, part_target: str | None = None,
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
        job_files.cleanup_duplicate_partials(job, self.download_dir, *extra_paths)

    def list(self) -> list[dict]:
        with self._lock:
            jobs = [dict(j) for j in self._jobs.values()]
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
            self._publish_terminal(job, status="cancelled")
        return self.get(job_id)

    def pause(self, job_id: str) -> dict:
        """Stop a running job without discarding partial bytes."""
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
                live_job.pop("_page_retry", None)
                if (live_job.get("note") or "").startswith("waiting for space"):
                    live_job["note"] = None
                live_job["progress"]["speed"] = None
                live_job["progress"]["eta"] = None
            self._save(live_job)
            self._enqueue(live_job, live_job.get("fmt"), live_job.get("headers"))
            return self.get(job_id)
        return self._requeue(src)

    def retry(self, job_id: str, patch: dict | None = None) -> dict:
        """Re-run a terminal job as a new one, optionally with edits."""
        self._wait_not_running(job_id, "retrying")
        src = self.get(job_id)
        if src["status"] not in ("error", "interrupted", "cancelled", "paused"):
            raise ValueError(f"cannot retry job in status '{src['status']}'")
        return self._requeue(src, patch)

    def _requeue(self, src: dict, patch: dict | None = None) -> dict:
        """Create a new job from an old row, with optional edits applied."""
        with self._lock:
            live_src = self._jobs.get(src["id"])
            if live_src is None:
                raise ValueError("that job is gone")
            if live_src.get("replaced_by"):
                raise ValueError(
                    "this job already has a newer attempt — open that one")
            if live_src.get("_requeue_claim"):
                raise ValueError(
                    "this job is already being resumed — open the new attempt")
            claimed = uuid.uuid4().hex[:12]
            live_src["_requeue_claim"] = claimed
        patch = dict(patch or {})
        if "overrides" in patch:
            overrides = patch.get("overrides") or None
        else:
            overrides = src.get("overrides") or None
        fmt = patch.get("fmt", src.get("fmt"))
        preset = patch.get("preset", src.get("preset"))
        if "fmt" in patch and "preset" not in patch:
            preset = None
        if "preset" in patch and "fmt" not in patch:
            fmt = None
        try:
            job = self.create(
                src["url"], fmt=fmt,
                extra_headers=patch.get("headers", src.get("headers")),
                xor_key=src.get("xor_key"), preset=preset,
                playlist_items=src.get("playlist_items"),
                raw_args=patch.get("raw_args", src.get("raw_args")),
                overrides=overrides, download_dir=src.get("download_dir"),
                partials=src.get("partials"), page_url=src.get("page_url"))
        except BaseException:
            with self._lock:
                live_src2 = self._jobs.get(src["id"])
                if (live_src2 is not None
                        and live_src2.get("_requeue_claim") == claimed):
                    live_src2.pop("_requeue_claim", None)
            raise
        live = None
        with self._lock:
            live = self._jobs.get(src["id"])
            if live is not None and live.get("_requeue_claim") == claimed:
                live["filepath"] = None
                live["partials"] = None
                live["files"] = None
                live["replaced_by"] = job["id"]
                live.pop("_requeue_claim", None)
            elif live is not None:
                raise ValueError(
                    "this job already has a newer attempt — open that one")
        if live is not None:
            self._save(live)
        return job

    def clear_completed(self) -> int:
        """Forget completed jobs while keeping errored/cancelled rows for retry."""
        with self._lock:
            gone = [jid for jid, j in self._jobs.items()
                    if j["status"] == "completed"]
            for jid in gone:
                self._jobs.pop(jid, None)
        if gone:
            with self._db_lock, self._con:
                self._deleted.update(gone)
                self._persisted_ids.difference_update(gone)
                self._con.execute(
                    "DELETE FROM jobs WHERE status = 'completed'")
        return len(gone)

    # -- file helpers & delegators ----------------------------------------
    @classmethod
    def check_name(cls, name: str) -> str:
        return job_files.check_name(name)

    def _apply_finish_meta(self, job: dict) -> None:
        job_files.apply_finish_meta(
            job, save_fn=self._save, sidecars_fn=self._sidecars_for)

    def _retitle(self, job: dict, title: str) -> None:
        job_files.retitle(
            job, title, save_fn=self._save, sidecars_fn=self._sidecars_for)

    def _write_tags(self, path: Path, title: str, artist: str) -> None:
        job_files.write_tags(path, title, artist)

    def _split_chapters(self, src: Path, chapters: list) -> list[Path]:
        return job_files.split_chapters(src, chapters)

    def rename_job(self, job_id: str, name: str) -> dict:
        """Rename a finished download — the file and its sidecars together."""
        try:
            job = self.get(job_id)
        except KeyError:
            raise KeyError(job_id) from None
        renamed = job_files.rename_files(job, name, save_fn=lambda _: None)
        with self._lock:
            live = self._jobs.get(job_id)
            if live is not None:
                live["files"] = renamed["files"]
                live["filepath"] = renamed["filepath"]
                live["title"] = renamed["title"]
                self._sizes.pop(job_id, None)
        self._save(live if live is not None else renamed)
        return self.get(job_id) if live is not None else renamed

    def _require_inside(self, path: Path, job: dict | None = None) -> None:
        job_files.require_inside(path, self.download_dir, job)

    def _sidecars_for(self, path: Path) -> list[Path]:
        return job_files.sidecars_for(path)

    def _partials_for(self, path: Path) -> list[Path]:
        return job_files.partials_for(path)

    def _job_file_targets(self, job: dict) -> list[Path]:
        return job_files.job_file_targets(job, self.download_dir)

    def delete_job(self, job_id: str) -> dict:
        """Delete one download: its file, its sidecars, and its row."""
        try:
            job = self.get(job_id)
        except KeyError:
            raise KeyError(job_id) from None
        deadline = time.monotonic() + 15
        soft = time.monotonic() + 5
        while True:
            with self._lock:
                live = job_id in self._running
                cur = self._jobs.get(job_id)
                if cur is not None:
                    job = dict(cur)
            status = job.get("status")
            blocked = status in ("queued", "downloading", "merging") or live
            if not blocked:
                break
            if status not in ACTIVE_STATUSES and time.monotonic() > soft:
                tick = self._last_tick.get(job_id)
                if tick is None or time.monotonic() - tick > STALE_TICK_WAIT:
                    break
            if not live or time.monotonic() > deadline:
                raise ValueError("cancel this download before deleting it")
            time.sleep(0.2)
        targets = self._job_file_targets(job)
        deleted, freed, note = job_files.delete_targets(
            targets, self.download_dir, job)
        with self._lock:
            self._jobs.pop(job_id, None)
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
        """Re-queue jobs marked 'interrupted' (e.g. killed mid-download)."""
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
        """One job, one call — the seam the pool invokes per queued item."""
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
                self._disk_blocked_dirs.get(key, 0), need)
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
                error=None, note=note)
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
        return {"free_bytes": free, "floor_bytes": DISK_FLOOR_BYTES,
                "blocked": blocked}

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
        by_dir = job_store.group_disk_blocked_jobs(
            blocked_dirs, disk_paused, self.download_dir, self._dir_key)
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
                    if (j["id"] in self._running
                            or j.get("status") != "paused"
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

    def _stall_watch(self) -> None:
        """Fail jobs whose source stopped producing anything."""
        while True:
            time.sleep(STALL_POLL)
            now = time.monotonic()
            with self._lock:
                running = list(self._running)
            for jid in running:
                with self._lock:
                    job = self._jobs.get(jid)
                    if not job or job.get("status") != "downloading" or job.get("live"):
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
                self._reap_stalled(jid)
            try:
                self.recheck_disk()
            except Exception:  # noqa: BLE001 - watchdog must keep ticking
                pass

    def _reap_stalled(self, jid: str) -> None:
        """Free a stalled worker's slot and put a spare on duty."""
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
        """Is the file at *path* demonstrably *video_id*'s? (v0.46.17)"""
        try:
            path = str(path or "")
            vid = str(video_id or "")
            if not path or not vid:
                return False
            from .download_opts import short_id

            if f"[{short_id(vid)}]" in os.path.basename(path):
                return True
            key = os.path.normcase(path)
            with self._lock:
                snap = list(self._jobs.values())
            for other in snap:
                owned = list(other.get("files") or [])
                if other.get("filepath"):
                    owned.append(other["filepath"])
                if any(os.path.normcase(str(f)) == key for f in owned):
                    return (other.get("video_id") or "") == vid
        except Exception:  # noqa: BLE001 — bookkeeping must never kill a job
            return False
        return False

    # -- rescue & execution delegators -------------------------------------
    def _escape_namesake(self, opts: dict, existing: str, info: dict,
                         job: dict, run_url: str | None = None) -> dict | None:
        return job_rescue.escape_namesake(
            opts, existing, info, job, run_url=run_url,
            path_belongs_to_fn=self._path_belongs_to, extract_fn=extract_info)

    @staticmethod
    def _note(job: dict, text: str) -> None:
        job["note"] = "; ".join(filter(None, [job.get("note"), text]))

    def _ffprobe_exe(self) -> str:
        return job_files.ffprobe_exe()

    def _probe_file(self, path) -> dict | None:
        return job_files.probe_file(path)

    def _ffprobe_audio(self, path) -> bool | None:
        return job_files.ffprobe_audio(path)

    def _should_pin_partial(self, target: Path, partial_path: Path,
                            probe: dict | None, probe_opts: dict) -> bool:
        return job_rescue.should_pin_partial(
            target, partial_path, probe, probe_opts,
            tail_matches_fn=_tail_matches)

    def _extract_expired_through_page(self, job: dict, opts: dict,
                                      err: BaseException) -> dict | None:
        return job_rescue.extract_expired_through_page(
            job, opts, err, extract_fn=extract_info,
            tail_matches_fn=_tail_matches, note_fn=self._note,
            should_pin_fn=self._should_pin_partial)

    def _retry_with_page(self, job: dict, opts: dict, target_dir: Path,
                         _probe_out: list | None = None) -> bool:
        return job_rescue.retry_with_page(
            job, opts, target_dir, extract_fn=extract_info,
            probe_fn=self._probe_file, note_fn=self._note, _probe_out=_probe_out)

    def _join_audio(self, job: dict, opts: dict, target_dir: Path) -> None:
        job_rescue.join_audio(
            job, opts, target_dir, extract_fn=extract_info,
            disk_free_fn=_disk_free, note_fn=self._note)

    def _execute(self, job: dict, fmt: str | None, extra_headers: dict | None):
        job_runner.execute_job(
            self, job, fmt, extra_headers, extract_fn=extract_info,
            stat_size_fn=_stat_size, disk_free_fn=_disk_free)
