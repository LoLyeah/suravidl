"""SQLite persistence, redaction, disk-space checks, and file-size helpers for jobs."""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import stat
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

# below this much free space, jobs pause for disk instead of running into a
# wall; unknown totals stay at this floor and never guess.
DISK_FLOOR_BYTES = 300 * 1024 * 1024

# Bumped when the migration block in `init_db` changes shape.
SCHEMA_VERSION = 3   # raised at v0.45.26: dbs stamped 1 need the replaced_by ALTER to run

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


def _disk_free(path: Path | str, *, disk_usage_fn=shutil.disk_usage) -> int | None:
    """Free bytes for `path`, walking up only if `path` does not exist yet."""
    p = Path(str(path))
    try:
        return disk_usage_fn(str(p)).free
    except OSError:
        for parent in p.parents:
            if parent.exists():
                try:
                    return disk_usage_fn(str(parent)).free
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


def scrub_persisted_cookies(con: sqlite3.Connection) -> bool:
    """Redact cookie values already in old rows. True if anything changed."""
    changed = False
    for row in con.execute(
            "SELECT id, headers FROM jobs WHERE headers IS NOT NULL"):
        try:
            h = json.loads(row["headers"])
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(h, dict):
            continue
        if any(str(k).lower() == "cookie" and v != REDACTED
               for k, v in h.items()):
            con.execute("UPDATE jobs SET headers=? WHERE id=?",
                        (json.dumps(_redacted_headers(h)), row["id"]))
            changed = True
    return changed


def row_to_job(row: dict, *, stat_size_fn=_stat_size) -> dict:
    """Hydrate a SQLite row into an in-memory job dict."""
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
    job["size_bytes"] = stat_size_fn(job)
    return job


def init_db(con: sqlite3.Connection, db_path: str, *, jobs_out: dict,
            persisted_ids: set, row_to_job_fn=row_to_job) -> None:
    """Create/migrate the jobs table, scrub persisted cookies, and load rows."""
    if db_path != ":memory:":
        # WAL: several workers write progress at once, and a reader
        # must never be the one that waits on them; :memory: dbs
        # have no journal to mode. A filesystem that refuses WAL is
        # not worth a failed boot.
        try:
            con.execute("PRAGMA journal_mode=WAL")
            # wal is crash-safe under synchronous=normal without an
            # fsync per progress write
            con.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:  # pragma: no cover - fs-dependent
            pass
    with con:
        con.executescript(_SCHEMA)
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
        version = con.execute("PRAGMA user_version").fetchone()[0]
        cols = {r[1] for r in con.execute("PRAGMA table_info(jobs)")}
        if "headers" not in cols:
            con.execute("ALTER TABLE jobs ADD COLUMN headers TEXT")
        if "xor_key" not in cols:
            con.execute("ALTER TABLE jobs ADD COLUMN xor_key TEXT")
        if "preset" not in cols:
            con.execute("ALTER TABLE jobs ADD COLUMN preset TEXT")
        if "playlist_items" not in cols:
            con.execute(
                "ALTER TABLE jobs ADD COLUMN playlist_items TEXT")
        if "raw_args" not in cols:
            con.execute("ALTER TABLE jobs ADD COLUMN raw_args TEXT")
        if "overrides" not in cols:
            con.execute(
                "ALTER TABLE jobs ADD COLUMN overrides TEXT")
        if "files" not in cols:
            con.execute("ALTER TABLE jobs ADD COLUMN files TEXT")
        if "partials" not in cols:
            # every target yt-dlp named while downloading (v0.26.0):
            # a playlist cancelled between entries strands the
            # in-flight one's `.part` under a name `files` never
            # learns, and the delete could not find it
            con.execute(
                "ALTER TABLE jobs ADD COLUMN partials TEXT")
        if "replaced_by" not in cols:
            # the successor row's id: one paused row can only be
            # resumed once, restart included (v0.45.17 audit B/F2)
            con.execute(
                "ALTER TABLE jobs ADD COLUMN replaced_by TEXT")
        if "live" not in cols:
            # a live recording (v0.46.1 "the recorder"): the stall
            # watchdog must never write it off — a quiet stream is
            # not a wedge, it is a stream between segments
            con.execute(
                "ALTER TABLE jobs ADD COLUMN live INTEGER DEFAULT 0")
        if "video_id" not in cols:
            # the site's own id for this video (v0.46.2 "the
            # follower"): the watch list's dedupe key — a video
            # already downloaded any other way is never re-grabbed
            con.execute(
                "ALTER TABLE jobs ADD COLUMN video_id TEXT")
        if "follow_id" not in cols:
            # which watch-list entry grabbed this (v0.46.2): the
            # card wears a quiet tag and the panel can count
            con.execute(
                "ALTER TABLE jobs ADD COLUMN follow_id TEXT")
        # a caveat note (v0.45.29) — and the cut's own attribution
        # (v0.46.9) — ride the row now; before this they lived only
        # in memory and died on reboot (v0.46.10 audit A/F1)
        if "note" not in cols:
            con.execute("ALTER TABLE jobs ADD COLUMN note TEXT")
        if "download_dir" not in cols:
            # the folder this job downloaded into: a later settings
            # change must not make its files undeletable (v0.21.2)
            con.execute(
                "ALTER TABLE jobs ADD COLUMN download_dir TEXT")
        if "paused_reason" not in cols:
            # why a row is paused ("disk" vs "user"): only disk pauses
            # auto-resume when space returns
            con.execute(
                "ALTER TABLE jobs ADD COLUMN paused_reason TEXT")
        if "duplicate_of" not in cols:
            # id of the completed job whose on-disk file caused a skip
            con.execute(
                "ALTER TABLE jobs ADD COLUMN duplicate_of TEXT")
        if "page_url" not in cols:
            # the page a sniffed find came from (v0.50.1): the route
            # a silent result retries through. It lived in memory
            # only, so a restart — or any pause, whose resume builds
            # a new row from the old one — dropped it and stranded
            # the .part bytes behind an expired CDN URL
            con.execute(
                "ALTER TABLE jobs ADD COLUMN page_url TEXT")
        scrubbed = False
        if version < SCHEMA_VERSION:
            # scrub cookie values persisted by earlier versions once per bump
            scrubbed = scrub_persisted_cookies(con)
            # raise the stamp for carried-forward databases; the gate stays
            # for future versioned steps, which cannot be the only home of a
            # column
            con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        # crash recovery: anything active when we died is interrupted
        con.execute(
            "UPDATE jobs SET status='interrupted', "
            "error='engine restarted before job finished' "
            "WHERE status IN (?, ?, ?)", ACTIVE_STATUSES,
        )
    if scrubbed:
        if db_path != ":memory:":
            # WAL: the pre-scrub page images still sit in the sidecar;
            # a truncating checkpoint brings the scrubbed pages home
            # and empties it, then VACUUM rewrites the file so the old
            # bytes are gone, not just the row.
            try:
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:  # pragma: no cover - fs-dependent
                pass
        con.execute("VACUUM")
    if db_path != ":memory:":
        # the WAL sidecars hold the same private rows as the db
        # (v0.43.3 audit note: SQLite creates them with the db's
        # own 0600, and the parent dir is 0700 — this loop is belt)
        for suffix in ("-wal", "-shm"):
            side = Path(db_path + suffix)
            if side.exists():
                try:
                    os.chmod(side, 0o600)
                except OSError:
                    pass
    for row in con.execute("SELECT * FROM jobs"):
        if row_to_job_fn is row_to_job:
            jobs_out[row["id"]] = row_to_job(row, stat_size_fn=lambda _: None)
        else:
            jobs_out[row["id"]] = row_to_job_fn(row)
        persisted_ids.add(row["id"])


def save_job(con: sqlite3.Connection, db_lock, persisted_ids: set,
             deleted: set, download_dir: Path, job: dict) -> None:
    """Persist a job row (fast UPDATE when already stored, UPSERT otherwise)."""
    with db_lock, con:
        # a deleted job must stay deleted: a late write from the worker
        # thread (progress, completion) must not resurrect the row
        jid = job["id"]
        if jid in deleted:
            return
        prog = job["progress"]
        files_json = json.dumps(job["files"]) if job.get("files") else None
        parts_json = json.dumps(job["partials"]) if job.get("partials") else None
        dl_dir = job.get("download_dir") or str(download_dir)
        live_int = 1 if job.get("live") else 0
        if jid in persisted_ids:
            cur = con.execute(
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
        con.execute(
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
        persisted_ids.add(jid)


def open_db_connection(db_path: str) -> sqlite3.Connection:
    """Open the shared jobs SQLite connection with private permissions."""
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path, check_same_thread=False)
    con.execute("PRAGMA secure_delete=ON")
    con.row_factory = sqlite3.Row
    if db_path != ":memory:":
        try:
            os.chmod(db_path, 0o600)
        except OSError:
            pass
    return con


def group_disk_blocked_jobs(blocked_dirs: dict[str, int],
                            disk_paused: list[dict],
                            default_dir: Path,
                            dir_key_fn) -> dict[str, tuple[Path, list[dict], int]]:
    """Group blocked directories and disk-paused jobs by normalized folder key."""
    by_dir: dict[str, tuple[Path, list[dict], int]] = {}
    for key, need in blocked_dirs.items():
        by_dir[key] = (Path(key), [], max(DISK_FLOOR_BYTES, need))
    for j in disk_paused:
        d = Path(str(j.get("download_dir") or default_dir))
        key = dir_key_fn(d)
        need = max(DISK_FLOOR_BYTES, int(j.get("_disk_needed") or 0))
        if key in by_dir:
            sample, lst, cur_need = by_dir[key]
            lst.append(j)
            by_dir[key] = (d if lst else sample, lst, max(cur_need, need))
        else:
            by_dir[key] = (d, [j], need)
    return by_dir
