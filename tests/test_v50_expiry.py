"""An expired link is not the end of the download (v0.50.1).

A signed CDN address lasts minutes. The job remembers its page (v0.50.1), so
when the address answers 403/410 the worker points yt-dlp at the page with the
output name pinned to the file the failed attempt began — the bytes in the
`.part` are kept and only the rest is fetched. Once, never a loop.
"""
from __future__ import annotations

from pathlib import Path

from suravidl_engine import jobs as jobs_mod
from suravidl_engine.jobs import JobManager

PAGE = "https://site.example/reel/1"
MEDIA = "https://cdn.example/v.mp4"


def _mgr(tmp_path) -> JobManager:
    out = tmp_path / "dl"
    out.mkdir(exist_ok=True)
    mgr = JobManager(download_dir=out, db_path=tmp_path / "jobs.db")
    mgr._enqueue = lambda *a, **k: None
    return mgr


def _job(**kw) -> dict:
    job = {"id": "j1", "url": MEDIA, "page_url": PAGE, "filepath": None}
    job.update(kw)
    return job


def test_a_stale_link_is_only_rescued_when_the_error_says_so(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    calls = []
    monkeypatch.setattr(jobs_mod, "extract_info",
                        lambda *a, **k: calls.append(a) or {})
    assert mgr._resume_expired_through_page(
        _job(), {}, tmp_path, RuntimeError("This video is unavailable")) is None
    assert calls == []


def test_without_a_page_there_is_nowhere_to_go(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    monkeypatch.setattr(jobs_mod, "extract_info",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("must not be called")))
    assert mgr._resume_expired_through_page(
        _job(page_url=None), {}, tmp_path,
        RuntimeError("HTTP Error 403: Forbidden")) is None


def test_the_rescue_happens_once(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    monkeypatch.setattr(jobs_mod, "extract_info",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("must not be called")))
    assert mgr._resume_expired_through_page(
        _job(_page_retry=True), {}, tmp_path,
        RuntimeError("HTTP Error 403: Forbidden")) is None


def test_the_page_is_asked_and_the_name_is_pinned(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    made = tmp_path / "dl" / "the take.mp4"
    made.write_bytes(b"x")
    seen = {}

    def fake(opts, url, **kw):
        seen["url"] = url
        seen["outtmpl"] = opts.get("outtmpl")
        seen["format"] = opts.get("format")
        return {"requested_downloads": [{"filepath": str(made)}], "id": "vid9"}

    monkeypatch.setattr(jobs_mod, "extract_info", fake)
    job = _job(filepath=str(tmp_path / "dl" / "the take.mp4"))

    got = mgr._resume_expired_through_page(
        job, {"outtmpl": "ignored.%(ext)s"}, tmp_path,
        RuntimeError("HTTP Error 403: Forbidden"))

    assert got == made
    assert seen["url"] == PAGE
    assert seen["outtmpl"] == str(tmp_path / "dl" / "the take.%(ext)s")
    assert job["video_id"] == "vid9"


def test_the_users_own_format_survives_the_rescue(tmp_path, monkeypatch):
    """An audio-only pick must not come back as video+audio: the page speaks
    the same selectors, so the only selector to distrust is a raw CDN id."""
    mgr = _mgr(tmp_path)
    made = tmp_path / "dl" / "take.m4a"
    made.write_bytes(b"x")
    seen = {}

    def fake(opts, url, **kw):
        seen["format"] = opts.get("format")
        return {"requested_downloads": [{"filepath": str(made)}]}

    monkeypatch.setattr(jobs_mod, "extract_info", fake)

    audio_only = _job(fmt=None)
    mgr._resume_expired_through_page(
        audio_only, {"format": "bestaudio/best"}, tmp_path,
        RuntimeError("HTTP Error 403"))
    assert seen["format"] == "bestaudio/best"

    raw = _job(fmt="137+140", id="j3")
    mgr._resume_expired_through_page(raw, {"format": "137+140"}, tmp_path,
                                     RuntimeError("HTTP Error 410"))
    assert seen["format"] == "bv*+ba/b"


def test_a_carried_partial_says_continued_and_a_fresh_one_says_fetched(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    made = tmp_path / "dl" / "take.mp4"
    made.write_bytes(b"x")
    monkeypatch.setattr(jobs_mod, "extract_info",
                        lambda *a, **k: {"requested_downloads": [{"filepath": str(made)}]})

    carried = _job(filepath=str(made))
    (tmp_path / "dl" / "take.mp4.part").write_bytes(b"half")
    mgr._resume_expired_through_page(carried, {}, tmp_path,
                                     RuntimeError("HTTP Error 403"))
    assert "continued from the page" in carried["note"]

    fresh = _job(filepath=str(made), id="j2")
    (tmp_path / "dl" / "take.mp4.part").unlink()
    mgr._resume_expired_through_page(fresh, {}, tmp_path,
                                     RuntimeError("HTTP Error 410: Gone"))
    assert "fetched it again from the page" in fresh["note"]


def test_the_worker_finishes_the_job_instead_of_failing_it(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    made = tmp_path / "dl" / "finished.mp4"
    made.write_bytes(b"x")

    def fake(opts, url, **kw):
        if url == PAGE:
            return {"requested_downloads": [{"filepath": str(made)}], "id": "vid1"}
        raise RuntimeError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(jobs_mod, "extract_info", fake)
    job = mgr.create(MEDIA, page_url=PAGE)
    # the live dict, as the pool hands it over — get() returns a copy
    mgr._execute(mgr._jobs[job["id"]], None, None)

    done = mgr.get(job["id"])
    assert done["status"] == "completed"
    assert done["filepath"] == str(made)
    assert "expired" in (done["note"] or "")
