"""Filesystem, sidecar, partial cleanup, ffprobe, and post-download file ops for jobs."""
from __future__ import annotations

import errno
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .job_intents import _LANG_TAG_RE
from .job_store import _same_file

# -- renaming a finished download (v0.47.7) -------------------------------
_WIN_BAD = '<>:"/\\|?*'
_WIN_RESERVED = frozenset({"con", "prn", "aux", "nul",
                           *(f"com{i}" for i in range(1, 10)),
                           *(f"lpt{i}" for i in range(1, 10))})

# -- deleting one download (the trash button) -----------------------------
SIDECAR_SUFFIXES = (".info.json", ".description", ".annotations.xml",
                    ".jpg", ".jpeg", ".png", ".webp", ".vtt", ".srt",
                    ".ass", ".lrc", ".live_chat.json")
# no bare ".json": that is a user-document name, not a yt-dlp artifact
# (yt-dlp writes .info.json) — deleting a job once took a user's
# presentation.json with it (v0.45.17 audit B/F1)
# the sidecars that carry language tags (`Name.en.vtt`): see the tagged
# pass in `sidecars_for`
SUBTITLE_SUFFIXES = (".vtt", ".srt", ".ass", ".lrc")


def check_name(name: str) -> str:
    """A name Windows accepts and the card can show (v0.47.7)."""
    clean = (name or "").strip()
    if not clean:
        raise ValueError("the name cannot be empty")
    if len(clean) > 150:
        raise ValueError("the name is too long — keep it under 150 characters")
    if any(c in _WIN_BAD for c in clean) or any(ord(c) < 32 for c in clean):
        raise ValueError('the name cannot contain \\ / : * ? " < > |')
    if clean != clean.rstrip(". "):
        raise ValueError("the name cannot end with a dot or a space")
    if clean.split(".")[0].lower() in _WIN_RESERVED:
        raise ValueError("that name is reserved by Windows — pick another")
    return clean


def require_inside(path: Path, download_dir: Path | str,
                   job: dict | None = None) -> None:
    """A job row is not a licence to delete arbitrary paths.

    Allowed: anything inside the engine's current download folder, or
    inside the folder the job was created under (`job["download_dir"]`).
    The second root matters because changing the download folder in
    Settings used to make every earlier download undeletable — the file
    was "outside the download folder" for ever after (v0.21.2 audit).
    """
    roots = [Path(download_dir)]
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


def sidecars_for(path: Path) -> list[Path]:
    """Return sidecar and language-tagged subtitle files belonging to `path`."""
    out: list[Path] = []
    for suffix in SIDECAR_SUFFIXES:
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
        for suffix in SUBTITLE_SUFFIXES:
            if name.endswith(suffix):
                if _LANG_TAG_RE.fullmatch(name[len(stem):-len(suffix)]):
                    out.append(cand)
                break
    return out


def partials_for(path: Path) -> list[Path]:
    """yt-dlp's work-in-progress files hang off the FULL name, not the
    stem: `clip.mp4` in flight is `clip.mp4.part` (and `.ytdl`). The
    v0.21.2 audit found cancelled downloads keeping both forever."""
    out: list[Path] = []
    for suffix in (".part", ".ytdl", ".part-Frag0", ".temp"):
        cand = path.with_name(path.name + suffix)
        if cand.exists() and cand.is_file():
            out.append(cand)
    return out


def job_file_targets(job: dict, download_dir: Path | str) -> list[Path]:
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
        require_inside(p, download_dir, job)
        if p.is_file():
            out.append(p)
            out.extend(sidecars_for(p))
        out.extend(partials_for(p))
    # the entries `files` never learned: a cancelled playlist's in-flight
    # target lives only in `partials`, and its `.part` is exactly what a
    # delete must not leave behind (v0.26.0)
    for p in parts:
        require_inside(p, download_dir, job)
        out.extend(partials_for(p))
    return out


def cleanup_duplicate_partials(job: dict, download_dir: Path | str,
                               *extra_paths: str | None) -> None:
    """Remove any .part/temp files this attempt touched, never real media."""
    seen: set[Path] = set()
    for raw in [job.get("filepath"), *(job.get("partials") or []), *extra_paths]:
        if not raw:
            continue
        p = Path(str(raw))
        try:
            require_inside(p, download_dir, job)
        except (PermissionError, ValueError):
            continue
        # only remove partial suffixes so an existing target with the same
        # name as the skipped duplicate is never unlinked
        if p.name.endswith((".part", ".ytdl", ".temp")) or ".part-Frag" in p.name:
            if p.is_file():
                seen.add(p)
        for part in partials_for(p):
            seen.add(part)
    for part in seen:
        part.unlink(missing_ok=True)


def ffprobe_exe() -> str:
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


def probe_file(path) -> dict | None:
    """What the finished file actually is: its streams and its length.

    One call answers three questions that used to reach the person as a
    "completed" card: is there sound, is there a picture, and is it as long
    as the source said. None when ffprobe cannot answer — never a guess.
    """
    target = Path(str(path or ""))
    if not target.is_file():
        return None
    exe = ffprobe_exe()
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


def ffprobe_audio(path) -> bool | None:
    """Does this file carry a sound track? None when it cannot be asked."""
    probe = probe_file(path)
    return None if probe is None else bool(probe["audio"])


# -- what "this download only" does after the bytes land (v0.47.29) --------
def apply_finish_meta(job: dict, *, save_fn, sidecars_fn=sidecars_for) -> None:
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
            retitle(job, title, save_fn=save_fn, sidecars_fn=sidecars_fn)
            primary = Path(str(job["filepath"]))
        except Exception as e:  # noqa: BLE001
            job["note"] = "; ".join(filter(None, [job.get("note"),
                                                  f"could not rename: {e}"]))
    elif title and split:
        # the sections are named from the file they are cut out of, so the
        # rename has to happen BEFORE the cut (the owner asked for this
        # title on every chapter)
        try:
            retitle(job, title, save_fn=save_fn, sidecars_fn=sidecars_fn)
            primary = Path(str(job["filepath"]))
        except Exception as e:  # noqa: BLE001
            job["note"] = "; ".join(filter(None, [job.get("note"),
                                                  f"could not rename: {e}"]))

    made: list[Path] = []
    if split:
        try:
            made = split_chapters(primary, chapters)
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
                    if Path(str(p)).suffix.lower() in SIDECAR_SUFFIXES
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
                    write_tags(f, title, artist)
            except Exception as e:  # noqa: BLE001
                job["note"] = "; ".join(filter(None, [
                    job.get("note"), f"could not write tags on {f.name}: {e}"]))
                break


def retitle(job: dict, title: str, *, save_fn,
            sidecars_fn=sidecars_for) -> None:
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
    clean = check_name(title + tag)
    if clean == primary.stem:
        return
    files = [Path(str(p)) for p in (job.get("files") or []) if p] or [primary]
    if primary not in files:
        files.insert(0, primary)
    for side in sidecars_fn(primary):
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
    save_fn(job)


def write_tags(path: Path, title: str, artist: str) -> None:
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
        proc = subprocess.run(cmd, capture_output=True, text=True,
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


def split_chapters(src: Path, chapters: list) -> list[Path]:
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
    probe_exe = ffprobe_exe()
    if probe_exe:
        try:
            probe = subprocess.run(
                [probe_exe, "-v", "error", "-show_entries",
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
        proc = subprocess.run(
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


def rename_files(job: dict, name: str, *, save_fn) -> dict:
    """Rename a finished download — the file and its sidecars together.

    The STEM is what changes: `Movie.mp4`, `Movie.en.srt` and `Movie.jpg`
    all follow, keeping their suffix (and the language tag) — renaming
    the video alone would orphan its subtitles. Only a completed row may
    be renamed, a collision is a refusal (never an overwrite), and a
    half-done move is rolled back.
    """
    if job.get("status") != "completed":
        raise ValueError("only a finished download can be renamed")
    clean = check_name(name)
    files = [Path(str(p)) for p in (job.get("files") or []) if p]
    primary = Path(str(job["filepath"])) if job.get("filepath") else None
    if primary is not None and primary.suffix and primary not in files:
        files.insert(0, primary)
    if not files:
        raise ValueError("this row has no file on disk to rename")
    if primary is None or not primary.suffix:
        primary = next((p for p in files
                        if p.suffix.lower() not in SIDECAR_SUFFIXES),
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
    save_fn(job)
    return job


def delete_targets(targets: list[Path], download_dir: Path | str,
                   job: dict) -> tuple[int, int, str | None]:
    """Unlink owned targets and remove empty subfolders inside download roots."""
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
    for r in (Path(download_dir), job.get("download_dir")):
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
    return deleted, freed, note
