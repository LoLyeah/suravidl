"""Quarantine, line-budget, packaging, and unit tests for `ytdlp_adapter` and `jobs` split."""
from __future__ import annotations

import re
from pathlib import Path

import yt_dlp
from yt_dlp.networking.impersonate import ImpersonateTarget
from yt_dlp.postprocessor.embedthumbnail import EmbedThumbnailPP
from yt_dlp.postprocessor.ffmpeg import FFmpegVideoRemuxerPP

from suravidl_engine import ytdlp_adapter

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src" / "suravidl_engine"

QUARANTINED_TOKENS = (
    "_pps",
    "_downloader",
    "_parse_browser_specification",
    "yt_dlp.cookies",
    "SUPPORTED_BROWSERS",
    "yt_dlp.networking._curlcffi",
    "yt_dlp.networking.common",
    "yt_dlp.networking.impersonate",
    "ImpersonateTarget",
    "yt_dlp.options",
    "create_parser",
    "yt_dlp.extractor",
    "gen_extractors",
    "yt_dlp.postprocessor",
    "__real_download",
    "__files_to_move",
    "_long_opts",
    "_short_opts",
    "FFmpegPostProcessor",
    "FFmpegVideoRemuxerPP",
    "EmbedThumbnailPP",
    "resolve_mapping",
)


def test_quarantine_boundary_outside_ytdlp_adapter():
    """No file outside ytdlp_adapter.py may reference quarantined yt_dlp internals."""
    patterns = {
        tok: re.compile(r"\b" + re.escape(tok) + r"\b")
        for tok in QUARANTINED_TOKENS
    }
    violations: list[str] = []
    for path in sorted(SRC_DIR.glob("*.py")):
        if path.name == "ytdlp_adapter.py":
            continue
        text = path.read_text(encoding="utf-8")
        for tok, pat in patterns.items():
            if pat.search(text):
                violations.append(f"{path.name}: {tok}")
    assert violations == [], f"quarantine violations: {violations}"


def test_line_count_bounds_after_split():
    """Verify coordinator and submodule line-count budgets."""
    assert len((SRC_DIR / "jobs.py").read_text(encoding="utf-8").splitlines()) < 900
    assert len((SRC_DIR / "extract.py").read_text(encoding="utf-8").splitlines()) < 220
    for mod in sorted(SRC_DIR.glob("job_*.py")):
        lines = len(mod.read_text(encoding="utf-8").splitlines())
        assert lines < 650, f"{mod.name} has {lines} lines (limit < 650)"


def test_suravidl_spec_includes_all_six_new_modules():
    spec = (ROOT / "suravidl.spec").read_text(encoding="utf-8")
    for mod in (
        "suravidl_engine.ytdlp_adapter",
        "suravidl_engine.job_store",
        "suravidl_engine.job_intents",
        "suravidl_engine.job_files",
        "suravidl_engine.job_rescue",
        "suravidl_engine.job_runner",
    ):
        assert f'"{mod}"' in spec, f"{mod} missing from suravidl.spec hiddenimports"


def test_was_skipped_existing():
    assert ytdlp_adapter.was_skipped_existing({"__real_download": False}) is True
    assert ytdlp_adapter.was_skipped_existing({"__real_download": True}) is False
    assert ytdlp_adapter.was_skipped_existing({}) is False
    assert ytdlp_adapter.was_skipped_existing(None) is False
    assert ytdlp_adapter.was_skipped_existing("not-a-dict") is False  # type: ignore[arg-type]


def test_fetch_range_bytes_success_and_error():
    seen: list[tuple[str, str | None]] = []

    class FakeResp:
        status = 206

        def __init__(self):
            self.closed = False

        def read(self, n: int) -> bytes:
            return b"0123456789"[:n]

        def close(self):
            self.closed = True

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def urlopen(self, req):
            seen.append((req.url, req.headers.get("Range")))
            return FakeResp()

    got = ytdlp_adapter.fetch_range_bytes(
        "https://cdn.example/video.mp4", 10, 15, {"quiet": True}, ydl_factory=FakeYDL
    )
    assert got == (206, b"012345")
    assert seen == [("https://cdn.example/video.mp4", "bytes=10-15")]

    # Invalid range -> None without calling ydl_factory
    assert ytdlp_adapter.fetch_range_bytes(
        "https://cdn.example/video.mp4", 10, 5, {}, ydl_factory=FakeYDL
    ) is None

    class BoomYDL(FakeYDL):
        def urlopen(self, req):
            raise RuntimeError("boom")

    assert ytdlp_adapter.fetch_range_bytes(
        "https://cdn.example/video.mp4", 0, 3, {}, ydl_factory=BoomYDL
    ) is None


def test_cookie_browser_helpers():
    browsers = ytdlp_adapter.supported_cookie_browsers()
    assert isinstance(browsers, frozenset)
    assert "chrome" in browsers and "firefox" in browsers
    spec = ytdlp_adapter.parse_browser_cookies_spec("chrome", None)
    assert isinstance(spec, tuple)
    assert spec[0] == "chrome"


def test_curlcffi_supported_and_impersonate_target(monkeypatch):
    assert isinstance(ytdlp_adapter.curlcffi_supported(), bool)
    target = ytdlp_adapter.impersonate_target("chrome")
    assert isinstance(target, ImpersonateTarget)

    real_import = __import__

    def fail_curlcffi(name, *a, **k):
        if name.startswith("yt_dlp.networking._curlcffi"):
            raise ImportError("incompatible curl_cffi")
        return real_import(name, *a, **k)

    monkeypatch.setattr("builtins.__import__", fail_curlcffi)
    assert ytdlp_adapter.curlcffi_supported() is False


def test_iter_cli_options():
    opts = ytdlp_adapter.iter_cli_options()
    assert isinstance(opts, list) and len(opts) > 50
    by_name = {o["name"]: o for o in opts}
    assert "--format" in by_name
    fmt = by_name["--format"]
    assert set(fmt.keys()) == {"group", "name", "flags", "metavar", "takes_value", "help"}
    assert fmt["takes_value"] is True
    assert "-f" in fmt["flags"]


def test_iter_named_extractors():
    skip = frozenset({"generic", "DRM"})
    ies = ytdlp_adapter.iter_named_extractors(skip)
    assert isinstance(ies, tuple) and len(ies) > 100
    names = {getattr(ie, "IE_NAME", None) for ie in ies}
    assert "generic" not in names
    assert "DRM" not in names
    assert "youtube" in names


def test_install_download_hooks_wires_all_five_guards():
    ydl = yt_dlp.YoutubeDL({"quiet": True})
    ydl.add_post_processor(EmbedThumbnailPP(ydl), when="post_process")
    ydl.add_post_processor(FFmpegVideoRemuxerPP(ydl, preferedformat="mp4"), when="post_process")

    ytdlp_adapter.install_download_hooks(ydl)

    pp_chain = ydl._pps.get("post_process") or []
    pre_chain = ydl._pps.get("pre_process") or []
    pp_types = [type(pp).__name__ for pp in pp_chain]
    assert "ThumbnailExtFixPP" in pp_types
    assert "StreamCopyFixPP" in pp_types
    assert pp_types.index("StreamCopyFixPP") < pp_types.index("SafeThumbnailEmbedPP")
    assert "SafeRemuxPP" in pp_types
    assert "FFmpegVideoRemuxerPP" not in pp_types
    assert any(isinstance(pp, ytdlp_adapter.ShortIdPP) for pp in pre_chain)


def test_safe_thumbnail_embed_preserves_already_have_thumbnail_and_idempotent():
    ydl = yt_dlp.YoutubeDL({"quiet": True})
    ydl.add_post_processor(
        EmbedThumbnailPP(ydl, already_have_thumbnail=True), when="post_process"
    )
    ytdlp_adapter.install_download_hooks(ydl)
    ytdlp_adapter.install_download_hooks(ydl)

    chain = ydl._pps.get("post_process") or []
    embeds = [pp for pp in chain if type(pp).__name__ == "SafeThumbnailEmbedPP"]
    assert len(embeds) == 1
    assert embeds[0]._already_have_thumbnail is True


def test_fetch_range_bytes_skips_body_read_on_unexpected_status():
    read_calls = 0

    class Non206Resp:
        status = 200

        def read(self, n: int) -> bytes:
            nonlocal read_calls
            read_calls += 1
            return b"x" * n

        def close(self):
            pass

    class FakeYDL:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def urlopen(self, req):
            return Non206Resp()

    assert ytdlp_adapter.fetch_range_bytes(
        "https://cdn.example/v.mp4", 0, 15, {},
        ydl_factory=FakeYDL, expect_status=206,
    ) == (200, b"")
    assert read_calls == 0


def test_cleanup_duplicate_partials_ignores_outside_paths(tmp_path):
    from suravidl_engine import job_files

    outside = tmp_path / "outside.mp4.part"
    outside.write_bytes(b"keep-me")
    dl = tmp_path / "dl"
    dl.mkdir()
    job_files.cleanup_duplicate_partials(
        {"filepath": None, "partials": []}, dl, str(outside)
    )
    assert outside.exists()


def test_rename_job_updates_in_memory_cache_and_size(tmp_path):
    from suravidl_engine.jobs import JobManager

    dl = tmp_path / "dl"
    dl.mkdir()
    src = dl / "Old.mp4"
    src.write_bytes(b"12345678")
    mgr = JobManager(download_dir=dl, db_path=tmp_path / "jobs.db")
    job = {
        "id": "ren1", "url": "http://example.invalid/v", "status": "completed",
        "title": "Old", "filepath": str(src), "files": [str(src)],
        "download_dir": str(dl), "created_at": "2026-12-01T00:00:00+00:00",
        "progress": {"downloaded_bytes": 8, "total_bytes": 8, "speed": None, "eta": None},
        "partials": None, "overrides": None, "headers": None,
    }
    with mgr._lock:
        mgr._jobs["ren1"] = job
    mgr._save(job)
    assert mgr.list()[0]["title"] == "Old"

    renamed = mgr.rename_job("ren1", "New")
    assert renamed["title"] == "New"
    assert mgr.get("ren1")["title"] == "New"
    assert mgr.get("ren1")["filepath"].endswith("New.mp4")
    listed = mgr.list()[0]
    assert listed["title"] == "New"
    assert listed["filepath"].endswith("New.mp4")
    assert listed["size_bytes"] == 8


def test_split_chapters_job_not_flagged_as_shorter_than_source(tmp_path, monkeypatch):
    from suravidl_engine import job_runner
    from suravidl_engine.jobs import JobManager

    dl = tmp_path / "dl"
    dl.mkdir()
    part0 = dl / "Full - 01 - Ch1.mp4"
    part0.write_bytes(b"x" * 16)
    mgr = JobManager(download_dir=dl, db_path=tmp_path / "jobs.db")
    job = {
        "id": "spl1", "url": "http://example.invalid/v", "status": "downloading",
        "title": None, "filepath": None, "files": None,
        "download_dir": str(dl), "overrides": {"split_chapters": True, "chapters": [[0, 10, "Ch1"]]},
        "progress": {"downloaded_bytes": 0, "total_bytes": None, "speed": None, "eta": None},
    }
    monkeypatch.setattr(mgr, "_apply_finish_meta", lambda j: j.update({
        "filepath": str(part0), "files": [str(part0)],
    }))
    monkeypatch.setattr(mgr, "_probe_file", lambda _p: {"audio": True, "video": True, "duration": 10.0})

    job_runner.finalize_single(
        mgr, job,
        {"title": "Full", "duration": 120.0, "requested_downloads": [{"filepath": str(part0)}]},
        {}, dl, "http://example.invalid/v", False,
    )
    assert "shorter than the source" not in (job.get("note") or "")
