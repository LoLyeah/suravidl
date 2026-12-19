"""Quarantine for yt-dlp private internals, postprocessors, and undocumented hooks.

Every undocumented yt-dlp attribute or internal API the engine touches lives
here so yt-dlp upgrades only ever require auditing one module.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading

import yt_dlp
from yt_dlp.postprocessor.ffmpeg import (
    FFmpegPostProcessor,
    FFmpegVideoRemuxerPP,
    resolve_mapping,
)
from yt_dlp.utils import replace_extension

from .download_opts import generic_url_id, short_id


# ---- covers that arrive without a usable name (v0.45.6) --------------------
#
# The file's first bytes claim its type; the name is made to agree before
# any reader runs. yt-dlp itself corrects a wrong *webp* extension inside
# the embedder (#25687) — but only webp, and only after it has already read
# the name once. This runs earlier and wider: any unusable extension
# (missing, `.image`, anything unknown) is renamed to what the bytes say.
# Files whose extension is already a known one are left exactly as they
# are, so nothing that worked before changes behaviour.

_IMAGE_MAGIC = (
    (b"\xff\xd8\xff", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
    (b"BM", "bmp"),
)
_KNOWN_IMAGE_EXTS = frozenset(("jpg", "jpeg", "png", "webp", "gif", "bmp", "avif"))


def _sniff_image_ext(head: bytes):
    """The extension the file's own first bytes claim, or None."""
    for magic, ext in _IMAGE_MAGIC:
        if head.startswith(magic):
            return ext
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in (b"avif", b"avis"):
        return "avif"
    return None


class ThumbnailExtFixPP(yt_dlp.postprocessor.PostProcessor):
    """Gives a thumbnail file the extension its own bytes claim."""

    def run(self, info):
        for thumb in info.get("thumbnails") or []:
            path = thumb.get("filepath")
            if not path:
                continue
            current = os.path.splitext(path)[1].lstrip(".").lower()
            if current in _KNOWN_IMAGE_EXTS:
                continue
            try:
                with open(path, "rb") as fh:
                    head = fh.read(16)
            except OSError:
                continue
            real = _sniff_image_ext(head)
            if real is None:
                continue
            fixed = os.path.splitext(path)[0] + "." + real
            try:
                os.replace(path, fixed)
            except OSError:
                continue
            self.to_screen(f'Correcting thumbnail "{path}" extension to {real}')
            thumb["filepath"] = fixed
            moves = info.get("__files_to_move")
            if isinstance(moves, dict) and path in moves:
                moves[fixed] = os.path.splitext(moves.pop(path))[0] + "." + real
        return [], info


class StreamCopyFixPP(FFmpegPostProcessor):
    """Drops streams that cannot survive a `-c copy` into an mp4.

    HLS (mpegts) downloads can carry a second audio stream whose headers
    never arrive — ffmpeg reads it as `mp3, 0 channels`, the decoder
    spams `Header missing`. yt-dlp's own metadata pass copies EVERY
    stream (`-map 0 -c copy`), the mp4 muxer refuses the headerless one
    (`Could not write header ... Invalid argument`) and the whole job
    dies after a full download (2026-10-07 report: a 953 MB stream in,
    nothing out). This drops only the unusable streams, by remuxing
    once — before the metadata pass sees the file — and leaves every
    healthy stream as it was.

    The verdict comes from ffmpeg's own input dump, NEVER ffprobe: the
    app ships a probe-only binary built `--disable-everything` with no
    decoders, and it reads EVERY audio stream as `0 channels` — junk
    and healthy alike (rebuilt its exact minimal config to prove it,
    2026-10-07; the desktop ffprobe is a full build, which is why the
    lie hid locally and cost a release). ffmpeg's dump is also the
    honest oracle: it is the same binary whose copy dies on a broken
    stream, so it cannot disagree with itself. A healthy file pays one
    ffmpeg pass and nothing else. Modelled on the thumbnail fixer:
    best-effort, guarded, never fatal.
    """

    @staticmethod
    def _parse_stream_dump(err: str):
        """Stream table {index: (kind, codec)} + broken indices, from `ffmpeg -i`.

        Stream lines look like:
          Stream #0:1[0x101]: Audio: mp3, 0 channels, s16p, start 0.167667
          Stream #0:2[0x102](und): Audio: aac (LC), 44100 Hz, stereo, 92 kb/s
        — the optional `[0x101]` pid and `(und)` language tags both appear
        in the wild; a line the regex fails to read makes the parse count
        come up short, and the caller then refuses to act (v0.45.15: a
        missed line once meant a "keep" list without the video and a
        silent, audio-only output — the remux now maps ALL streams minus
        the named ones, so this parse can only ever decide WHAT TO REMOVE,
        never what to keep).
        """
        streams: dict = {}
        bad: set = set()
        for m in re.finditer(
                r"Stream #0:(\d+)(?:\[[^\]]*\])?(?:\([^)]*\))?: (\w+): ([^,\n]+)", err):
            codec = m.group(3).strip().split(" ")[0]
            streams[int(m.group(1))] = (m.group(2), codec)
        for m in re.finditer(r"Could not find codec parameters for stream (\d+)", err):
            bad.add(int(m.group(1)))
        for m in re.finditer(
                r"Stream #0:(\d+)(?:\[[^\]]*\])?(?:\([^)]*\))?: Audio: ([^\n]+)", err):
            if re.search(r"(^|,)\s*0 (channels|Hz)", m.group(2)):
                bad.add(int(m.group(1)))
        return streams, bad

    def _streams_by_ffmpeg(self, path: str):
        """(streams, bad) — or () for no ffmpeg, None for an unreadable dump."""
        ffmpeg = getattr(self, "executable", None)
        if not ffmpeg:
            return ()
        # No output file: ffmpeg prints the input dump and exits with
        # "At least one output file must be specified" — that is expected.
        try:
            proc = subprocess.run(
                [ffmpeg, "-hide_banner", "-v", "info", "-i", path],
                capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            return None
        err = proc.stderr or ""
        streams, bad = self._parse_stream_dump(err)
        if not streams:
            return None
        # completeness: every stream INDEX the dump mentions must have
        # parsed. Unique-set compare so a diagnostic that repeats an index
        # cannot fake a shortfall (v0.45.17, audit A/F4); a partial read
        # must never drive a removal (v0.45.15).
        mentioned = {int(i) for i in re.findall(r"Stream #0:(\d+)", err)}
        if set(streams) != mentioned:
            return None
        return streams, bad

    def _remux(self, path: str, drop: list, convert_subs: bool = True) -> bool:
        ffmpeg = getattr(self, "executable", None)
        if not ffmpeg:
            return False
        ext = os.path.splitext(path)[1].lstrip(".").lower() or "mp4"
        # unique temp name: two jobs racing the same output path must not
        # share one scratch file (v0.45.17, audit A/F12)
        stamp = f"{os.getpid():x}{threading.get_ident() % 0x10000:04x}"
        tmp = f"{path}.streamfix.{stamp}.{ext}"
        # `-map 0` maps EVERY stream ffmpeg sees; the negative maps remove
        # only the ones we explicitly named. A stream the parse never saw
        # is kept, never silently lost (v0.45.15). `-dn -ignore_unknown`
        # mirror yt-dlp's own metadata pass so this command is exactly as
        # tolerant as the pass it protects (v0.45.17, audit A/F5); data
        # and unknown-codec streams are dropped by the mux itself.
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", path, "-map", "0"]
        for idx in drop:
            cmd += ["-map", f"-0:{idx}"]
        cmd += ["-dn", "-ignore_unknown", "-c", "copy"]
        if ext in ("mp4", "m4v", "mov", "m4a"):
            # the mp4 muxer cannot copy text subtitles; convert them the
            # way yt-dlp's own embedder does (mov_text). NOTE: the app's
            # minimal ffmpeg cannot materialize that encoder at all —
            # `--enable-encoder=mov_text` is accepted yet the binary
            # reports "no encoders for it are available" (probed
            # 2026-10-07) — so the ladder's final rung retries without
            # the conversion and with the unconvertible subtitles dropped,
            # named, instead of leaving the file unfixed. The full desktop
            # build converts properly.
            if convert_subs:
                cmd += ["-c:s", "mov_text"]
            cmd += ["-movflags", "+faststart"]
        cmd += [tmp]
        # a hung ffmpeg must not hold a worker slot forever; a copy of a
        # multi-GB file on a phone is slow, so the cap is generous
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=1800)
        except subprocess.TimeoutExpired:
            self.report_warning(
                "stream-copy fix timed out — the file is left as-is")
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return False
        if proc.returncode != 0 or not os.path.isfile(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return False
        try:
            os.replace(tmp, path)
        except OSError:
            # Windows can hold a read handle on the destination (player,
            # indexer, AV) — WinError 32; never crash the job for it
            try:
                os.unlink(tmp)
            except OSError:
                pass
            self.report_warning(
                "stream-copy fix could not replace the file (it is open?) "
                "— left as-is")
            return False
        return True

    def fix_file(self, path: str) -> bool:
        """Probe -> drop the unusable streams -> replace the file, once.

        Shared by the post-process pass and the finished-download hook —
        the hook is what saves a FRESH download: yt-dlp runs its per-info
        fixups (`additional_pps + self._pps` in run_all_pps) AHEAD of
        every attached post-processor, so FixupM3u8's own `-map 0 -c
        copy` meets the broken stream first and dies, and the attached
        PP never gets a turn (first-download repro, 2026-10-07: our PP
        entered zero times). The hook cleans the file before ANY
        post-process pass runs; the PP remains for paths that skip the
        hook and as a harmless second pass (clean file -> fast exit).
        """
        self.last_notice = None   # fresh per call; the finished hook reads it
        if not path or not os.path.isfile(path):
            return False
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return False
        fixed = getattr(self, "_fixed", None)
        if fixed is None:
            fixed = self._fixed = {}
        if fixed.get(path) == mtime:
            return False       # already fixed this run (hook then PP)
        got = self._streams_by_ffmpeg(path)
        if got is None:
            self.report_warning(
                "stream check could not read ffmpeg's report — "
                "leaving the file as-is")
            return False
        if not got:
            return False                 # no ffmpeg — nothing we can do
        streams, bad = got
        if not bad:
            fixed[path] = mtime
            return False                 # nothing flagged — fast path out
        for drop, real, convert in self._attempt_ladder(streams, bad):
            if len(drop) == len(streams):
                continue                 # nothing would be left — skip
            if self._remux(path, drop, convert):
                if real:
                    names = ", ".join(
                        f"{i}:{streams[i][0]}/{streams[i][1]}" for i in sorted(real))
                    self.to_screen(
                        f"Dropped {len(real)} unusable stream(s) "
                        f"before the metadata pass ({names})")
                    self.last_notice = (
                        f"{len(real)} unusable stream(s) were removed "
                        f"before saving ({names})")
                try:
                    fixed[path] = os.path.getmtime(path)
                except OSError:
                    pass
                return True
        self.report_warning(
            "stream-copy fix could not apply — the file is left as-is")
        return False

    @staticmethod
    def _attempt_ladder(streams: dict, bad: set):
        """Removal attempts, gentlest first, each judged by the mux itself.

        The dump's warnings are NOT trustable as removals: with the
        analyzeduration/probesize values this app runs with, `Could not
        find codec parameters` appears on perfectly copyable streams —
        healthy video, healthy audio (reproduced 2026-10-07 twice: once
        losing a video to a warning-driven drop, once flagging both audio
        tracks of a file whose only broken stream was one of them). Only
        the mux knows what the mux can carry, so:

          1. keep EVERYTHING (the remux itself carries yt-dlp's
             -dn -ignore_unknown, so data/unknown streams never need a
             drop decision of ours) — succeeds for the false-alarm case,
             one fast header-phase failure when it doesn't;
          2. drop EACH flagged stream alone, one rung each — a false
             alarm on one track must never drag a healthy one out with it
             (audit A/F2, A/F9: the old single "drop flagged audio" rung
             could silence a file whose only problem was one bad track);
          3. only then the full flagged set — the honest named last
             resort for genuinely dead streams.

        Each failed attempt dies at mux-header time (fast); only the
        attempt that succeeds copies the payload. Returns
        [(drop_indices, reported_drops)].
        """
        flagged = sorted(bad)
        ladder = [([], set(), True)]
        for i in flagged:
            ladder.append(([i], {i}, True))
        if len(flagged) > 1:
            ladder.append((flagged, set(flagged), True))
        # the last resort: subtitle tracks the mp4 muxer cannot copy and
        # the minimal build cannot convert (mov_text absent there, probed
        # 2026-10-07) — dropped WITH their names, so a captioned file
        # still gets fixed instead of failing every rung
        subs = [i for i, (kind, codec) in sorted(streams.items())
                if kind == "Subtitle" and codec != "mov_text"]
        if subs:
            ladder.append((flagged + subs, set(flagged) | set(subs), False))
        # dedupe by drop set while keeping the most informative report
        seen, out = {}, []
        for drop, real, convert in ladder:
            key = frozenset(drop)
            if key in seen:
                idx = seen[key]
                if len(real) > len(out[idx][1]):
                    out[idx] = (out[idx][0], real, out[idx][2])
                continue
            seen[key] = len(out)
            out.append((sorted(drop), real, convert))
        return out

    def run(self, info):
        try:
            self.fix_file(info.get("filepath") or "")
            return [], info
        except Exception as exc:  # noqa: BLE001 — best-effort, like the thumb fixer
            self.report_warning(f"stream-copy fix skipped: {exc}")
            return [], info


def _deliver_notice(owner, info, note: str) -> None:
    """The road a PP-side caveat travels to the card (v0.46.17).

    Downloads run process_info on a COPY of the video dict — yt-dlp's
    process_video_result builds `new_info = self._copy_infodict(info_dict)`
    and returns the ORIGINAL (YoutubeDL.py:3118) — so a note appended to a
    postprocessor's info dict never reaches the caller; the namesake
    round found the v0.45.29 channel's PP-side writers (thumbnail embed,
    stream fix) had been writing into a dict nobody reads for downloads.
    The shared list on the opts dict is reachable from every copy
    (jobs.py plants it and reads it back); the info-dict append stays for
    the flows where the note does arrive (unit callers, skip paths).
    `owner` is the PP instance or the YoutubeDL itself.
    """
    owner = getattr(owner, "_downloader", owner)
    params = getattr(owner, "params", None)
    out = params.get("__sv_notices_out") if isinstance(params, dict) else None
    if isinstance(out, list):
        out.append(note)
    if isinstance(info, dict):
        try:
            info.setdefault("__sv_notices", []).append(note)
        except Exception:  # noqa: BLE001 — a caveat is never fatal
            pass


class ShortIdPP(yt_dlp.postprocessor.PostProcessor):
    """A filename id must be a tag, not a paragraph (v0.46.18) or a repeat.

    Some extractors hand the whole signed URL back as the id — HLS
    "master" playlists are the field case (`master.m3u8?token=…`, which
    made a 70+ character name). `pre_process` runs BEFORE the output name
    is computed (process_video_result calls it before `prepare_filename`),
    so the id is normalized here and every naming path downstream — the
    template, the skip escape, the remux guard, `names.looks_opaque` — sees
    the short form. For yt-dlp's Generic extractor, a compact id comes from
    the URL basename (repeating the title and colliding across different
    paths like `/v1/video.mp4` vs `/v2/video.mp4`), so it is replaced with
    a stable 12-hex digest of the canonical source URL (query/fragment
    stripped). Non-Generic compact ids pass verbatim; the rewrite is
    deterministic, so the same video always wears the same tag.
    """

    def run(self, info):
        try:
            if isinstance(info, dict) and info.get("id"):
                raw = str(info["id"])
                compact = short_id(raw)
                if (compact == raw
                        and info.get("extractor_key") == "Generic"
                        and not info.get("__sv_short_id_done")):
                    params = getattr(self._downloader, "params", None) or {}
                    src = (params.get("__sv_source_url")
                           or info.get("webpage_url")
                           or info.get("original_url")
                           or info.get("url") or "")
                    derived = generic_url_id(src)
                    if derived:
                        info["id"] = derived
                        info["__sv_short_id_done"] = True
                        return [], info
                info["id"] = short_id(info["id"])
        except Exception:  # noqa: BLE001 — a naming nicety is never fatal
            pass
        return [], info


class SafeRemuxPP(FFmpegVideoRemuxerPP):
    """A remux that must never land on another video's file (v0.46.17).

    FFmpegVideoConvertorPP converts straight onto the target name — the
    ffmpeg invocation under it overwrites whatever is already there, and
    nothing in the chain checks for one. With two same-title videos and a
    container setting, that silently replaced the older file: an mkv
    remuxed to mp4 landed on the existing mp4 and the old video was gone
    (reproduced against the engine's own opts, 2026-10-14). When the
    target is occupied and the owner oracle does NOT name it as this
    video's, the conversion lands beside it under an id-suffixed name and
    the card says so — the older file is never touched. Without the
    oracle (other callers), the parent's behaviour is kept exactly.
    """

    def run(self, info):
        try:
            owner = (getattr(self._downloader, "params", None) or {}).get(
                "__sv_path_owner")
            if owner:
                escaped = self._escape_namesake(info, owner)
                if escaped is not None:
                    return escaped
        except Exception:  # noqa: BLE001 — guarded; the parent stays the fallback
            pass
        return super().run(info)

    def _escape_namesake(self, info, owner):
        """Remux to an id-suffixed neighbour — or None to use the parent."""
        filename = str(info.get("filepath") or "")
        if not filename or not os.path.isfile(filename):
            return None
        source_ext = str(info.get("ext") or "").lower()
        target_ext, skip_msg = resolve_mapping(source_ext, self.mapping)
        if skip_msg or not target_ext:
            return None
        target = replace_extension(filename, target_ext, source_ext)
        vid = str(info.get("id") or "")
        if not os.path.exists(target) or owner(target, vid):
            return None
        stem, ext = os.path.splitext(target)
        base = f"{stem} [{short_id(vid)}]" if vid else stem
        landed = f"{base}{ext}"
        n = 2
        while os.path.exists(landed) and not owner(landed, vid):
            landed = f"{base} ({n}){ext}"
            n += 1
        self.to_screen(f'{self._ACTION.title()} video from {source_ext} '
                       f'to {target_ext}; Destination: {landed}')
        self.run_ffmpeg(filename, landed, self._options(target_ext))
        info["filepath"] = landed
        info["format"] = info["ext"] = target_ext
        if os.path.normcase(landed) != os.path.normcase(target):
            _deliver_notice(self, info,
                            f"the name “{os.path.basename(target)}” already "
                            f"belonged to a different video — saved as "
                            f"“{os.path.basename(landed)}”")
        return [filename], info


def _install_safe_thumbnail_embed(ydl) -> None:
    """The thumbnail embed must never kill a finished job.

    yt-dlp falls back to ffmpeg for mp4 covers (mutagen/AtomicParsley do
    not ship in this app), and that ffmpeg must READ the thumbnail's
    bytes — the phone build has no webp decoder while reddit serves webp,
    so the embed crashed the WHOLE job after its video had already
    downloaded ("Unable to embed using ffprobe & ffmpeg; Conversion
    failed!", 2026-10-10). The engine swaps in a subclass whose failure
    warns and lands on the card as a caveat (__sv_notices) instead.
    """
    try:
        from yt_dlp.postprocessor.embedthumbnail import EmbedThumbnailPP

        class SafeThumbnailEmbedPP(EmbedThumbnailPP):  # noqa: F811
            def run(self, info):
                try:
                    return super().run(info)
                except Exception as e:  # noqa: BLE001 - a cover is not the job
                    self.report_warning(f"thumbnail embed skipped: {e}")
                    try:
                        _deliver_notice(
                            self, info,
                            "the thumbnail could not be embedded (this phone's "
                            "ffmpeg cannot read its image format) — the video "
                            "itself is complete")
                    except Exception:  # noqa: BLE001
                        pass
                    return [], info

        chain = ydl._pps.get("post_process") or []
        for idx, pp in enumerate(list(chain)):
            if type(pp) is EmbedThumbnailPP:
                chain[idx] = SafeThumbnailEmbedPP(
                    ydl,
                    already_have_thumbnail=getattr(
                        pp, "_already_have_thumbnail", False
                    ),
                )
    except Exception:  # noqa: BLE001 - best-effort, never fatal
        pass


def _attach_stream_copy_fix(ydl) -> None:
    """Insert the stream-copy fixer beside the thumbnail fixer, at the head
    of the post-process chain — the metadata pass must never meet a stream
    it cannot copy. `_pps` is private; guarded, ordering is best-effort.

    v0.45.13: the chain head is not enough on a fresh download — yt-dlp's
    per-info fixups run AHEAD of every attached PP (run_all_pps: the
    `additional_pps` list first), and FixupM3u8's own `-map 0 -c copy`
    dies on the same broken stream before our fixer is ever reached. A
    progress hook at `finished` cleans the file before ANY post-process
    pass sees it; the PP stays for retries and as a harmless second pass.
    """
    try:
        pp = StreamCopyFixPP(ydl)
        ydl.add_post_processor(pp, when="post_process")
        chain = ydl._pps.get("post_process")
        if chain and chain[-1] is pp and len(chain) > 1:
            chain.remove(pp)
            chain.insert(0, pp)

        def _finished_hook(d):
            try:
                if d.get("status") == "finished" and d.get("filename"):
                    pp.fix_file(d["filename"])
                    note = getattr(pp, "last_notice", None)
                    if note:
                        # the job still succeeds; the card must say what
                        # was removed (owner's request, 2026-10-10)
                        _deliver_notice(ydl, d.get("info_dict"), note)
            except Exception:  # noqa: BLE001 — never break a download
                pass

        ydl.add_progress_hook(_finished_hook)
    except Exception:  # noqa: BLE001 - best-effort ordering, never fatal
        pass


def _attach_thumbnail_ext_fix(ydl) -> None:
    """Insert the fixer at the head of the post-process chain.

    The embedder converts — and tears the whole job down — on a lying
    extension, so the truth has to run first. `_pps` is private and yt-dlp
    offers no public ordering hook; guarded, so a future yt-dlp can only
    cost the ordering, never a job.
    """
    try:
        pp = ThumbnailExtFixPP(ydl)
        ydl.add_post_processor(pp, when="post_process")
        chain = ydl._pps.get("post_process")
        if chain and chain[-1] is pp and len(chain) > 1:
            chain.remove(pp)
            chain.insert(0, pp)
    except Exception:  # noqa: BLE001 - best-effort ordering, never fatal
        pass


def _attach_short_id(ydl) -> None:
    """Attach the id normalizer at pre_process (download path only):
    the name every later step sees wears the short form (v0.46.18)."""
    try:
        ydl.add_post_processor(ShortIdPP(ydl), when="pre_process")
    except Exception:  # noqa: BLE001 - best-effort, never fatal
        pass


def _guard_remux_overwrites(ydl) -> None:
    """Swap the container remuxer for the one that never lands on another
    video's file (v0.46.17 "the namesake"). Instances are built by
    YoutubeDL from the settings' postprocessors list — the swap happens
    right after construction, like the other fixers; `preferedformat`
    rides over. Guarded, so a future yt-dlp can only cost the guard,
    never the job."""
    try:
        chain = ydl._pps.get("post_process") or []
        for idx, pp in enumerate(list(chain)):
            if type(pp) is FFmpegVideoRemuxerPP:
                chain[idx] = SafeRemuxPP(ydl, preferedformat=pp.mapping)
    except Exception:  # noqa: BLE001 - best-effort, never fatal
        pass


def install_download_hooks(ydl) -> None:
    """Attach all engine post-processing guards and fixes to a YoutubeDL instance."""
    _attach_thumbnail_ext_fix(ydl)
    _attach_stream_copy_fix(ydl)
    _install_safe_thumbnail_embed(ydl)
    _guard_remux_overwrites(ydl)
    _attach_short_id(ydl)


def was_skipped_existing(req: dict | None) -> bool:
    """True when yt-dlp skipped an existing output without downloading."""
    return isinstance(req, dict) and req.get("__real_download") is False


def fetch_range_bytes(
    url: str,
    start: int,
    end: int,
    opts: dict,
    *,
    ydl_factory=None,
    expect_status: int | None = None,
) -> tuple[int, bytes] | None:
    """Fetch an HTTP byte range [start, end] using yt-dlp's networking stack."""
    try:
        length = end - start + 1
        if start < 0 or length <= 0:
            return None
        from yt_dlp.networking.common import Request

        factory = ydl_factory or yt_dlp.YoutubeDL
        req = Request(url, headers={"Range": f"bytes={start}-{end}"})
        ydl = factory(dict(opts or {}))
        with ydl:
            resp = ydl.urlopen(req)
            try:
                status = getattr(resp, "status", None) or resp.getcode()
                if status is None:
                    return None
                code = int(status)
                if expect_status is not None and code != expect_status:
                    return code, b""
                body = resp.read(length)
            finally:
                close = getattr(resp, "close", None)
                if close is not None:
                    close()
        return code, body
    except Exception:  # noqa: BLE001 - any probe failure returns None
        return None


def supported_cookie_browsers() -> frozenset[str]:
    """Return yt-dlp's supported browser names for cookie extraction."""
    from yt_dlp.cookies import SUPPORTED_BROWSERS

    return frozenset(SUPPORTED_BROWSERS)


def parse_browser_cookies_spec(browser: str, profile: str | None) -> tuple:
    """Parse (browser, profile) into yt-dlp's cookiesfrombrowser tuple."""
    from yt_dlp.cookies import _parse_browser_specification

    return _parse_browser_specification(browser, profile, None, None)


def curlcffi_supported() -> bool:
    """True if yt-dlp's curl_cffi networking backend imports cleanly."""
    try:
        import yt_dlp.networking._curlcffi  # noqa: F401
    except Exception:  # noqa: BLE001 - the import IS the compatibility check
        return False
    return True


def impersonate_target(name: str):
    """Build a yt-dlp ImpersonateTarget for `name`."""
    from yt_dlp.networking.impersonate import ImpersonateTarget

    return ImpersonateTarget(name)


def iter_cli_options() -> list[dict]:
    """Return raw yt-dlp CLI option metadata from its optparse parser."""
    from yt_dlp.options import create_parser

    parser = create_parser()
    groups = [("General", parser)]
    groups += [(g.title or "Other", g) for g in parser.option_groups]

    out: list[dict] = []
    for title, group in groups:
        for opt in list(getattr(group, "option_list", None) or []):
            longs = [s for s in opt._long_opts if s.startswith("--")]
            if not longs:
                continue
            help_text = " ".join((opt.help or "").split())
            out.append({
                "group": title,
                "name": longs[0],
                "flags": sorted(set(opt._long_opts) | set(opt._short_opts)),
                "metavar": opt.metavar,
                "takes_value": bool(opt.takes_value()),
                "help": help_text,
            })
    return out


def iter_named_extractors(skip: frozenset[str] = frozenset()) -> tuple:
    """Return yt-dlp extractors whose IE_NAME is not in `skip`."""
    import yt_dlp.extractor

    return tuple(
        ie for ie in yt_dlp.extractor.gen_extractors()
        if getattr(ie, "IE_NAME", None) not in skip
    )
