"""Tests for the five rescue audit fixes (F7, F7.1, F8a, F8b, F9)."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import suravidl_engine.api as api_mod
from suravidl_engine import jobs as jobs_mod
from suravidl_engine.jobs import JobManager

MEDIA = "https://cdn.example/v.mp4"
PAGE = "https://site.example/reel/1"


def _mgr(tmp_path: Path) -> JobManager:
    out = tmp_path / "dl"
    out.mkdir(exist_ok=True)
    mgr = JobManager(download_dir=out, db_path=tmp_path / "jobs.db")
    mgr._enqueue = lambda *a, **k: None
    return mgr


def test_f8a_page_and_audio_url_strip_secrets_at_rest(tmp_path):
    mgr = _mgr(tmp_path)
    dirty_page = "https://user:pw@site.example/x?v=1#access_token=abc"
    dirty_audio = "https://u:p@cdn.example:8443/a.m4a?t=2#secret=xyz"
    clean_page = "https://site.example/x?v=1"
    clean_audio = "https://cdn.example:8443/a.m4a?t=2"

    job = mgr.create(MEDIA, page_url=dirty_page, audio_url=dirty_audio)
    assert job["page_url"] == clean_page
    assert job["audio_url"] == clean_audio

    reopened = JobManager(download_dir=tmp_path / "dl",
                          db_path=tmp_path / "jobs.db")
    assert reopened.get(job["id"])["page_url"] == clean_page

    normal = mgr.create("https://cdn.example/v2.mp4",
                        page_url=clean_page, audio_url=clean_audio)
    assert normal["page_url"] == clean_page
    assert normal["audio_url"] == clean_audio


def test_f8b_page_url_cleared_on_completed_but_kept_on_non_completed(
        tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    made = tmp_path / "dl" / "done.mp4"
    made.write_bytes(b"x")

    def fake(opts, url, **kw):
        if url == "https://cdn.example/fail.mp4":
            raise RuntimeError("This video is unavailable")
        return {"requested_downloads": [{"filepath": str(made)}],
                "id": "vid1", "title": "Done"}

    monkeypatch.setattr(jobs_mod, "extract_info", fake)

    done_job = mgr.create(MEDIA, page_url=PAGE)
    mgr._execute(mgr._jobs[done_job["id"]], None, None)
    assert mgr.get(done_job["id"])["status"] == "completed"
    assert mgr.get(done_job["id"])["page_url"] is None

    err_job = mgr.create("https://cdn.example/fail.mp4", page_url=PAGE)
    mgr._execute(mgr._jobs[err_job["id"]], None, None)
    assert mgr.get(err_job["id"])["status"] == "error"
    assert mgr.get(err_job["id"])["page_url"] == PAGE

    paused_job = mgr.create("https://cdn.example/p.mp4", page_url=PAGE)
    mgr.pause(paused_job["id"])
    assert mgr.get(paused_job["id"])["page_url"] == PAGE

    cancelled_job = mgr.create("https://cdn.example/c.mp4", page_url=PAGE)
    mgr.cancel(cancelled_job["id"])
    assert mgr.get(cancelled_job["id"])["page_url"] == PAGE

    reopened = JobManager(download_dir=tmp_path / "dl",
                          db_path=tmp_path / "jobs.db")
    assert reopened.get(done_job["id"])["page_url"] is None
    assert reopened.get(err_job["id"])["page_url"] == PAGE
    assert reopened.get(paused_job["id"])["page_url"] == PAGE
    assert reopened.get(cancelled_job["id"])["page_url"] == PAGE


def test_f7_1_retry_waits_for_running_before_creating_successor(
        tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    monkeypatch.setattr(jobs_mod, "RUNNING_EXIT_WAIT", 0.02)

    job = mgr.create(MEDIA, page_url=PAGE)
    jid = job["id"]
    with mgr._lock:
        mgr._jobs[jid]["status"] = "error"
        mgr._jobs[jid]["error"] = "failed"
    mgr._save(mgr._jobs[jid])

    mgr._running.add(jid)
    with pytest.raises(ValueError,
                       match="cancel this download before retrying it"):
        mgr.retry(jid)
    assert len(mgr.list()) == 1
    assert mgr.get(jid).get("replaced_by") is None

    mgr._running.discard(jid)
    successor = mgr.retry(jid)
    assert successor["id"] != jid
    assert mgr.get(jid)["replaced_by"] == successor["id"]


def test_f9_batch_jobs_carry_page_url(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_mod.JobManager, "_enqueue", lambda *a, **k: None)
    app = api_mod.create_app(
        download_dir=tmp_path / "dl",
        db_path=tmp_path / "jobs.db",
        auth_token="t",
    )
    auth = {"Authorization": "Bearer t"}
    with TestClient(app) as c:
        r_with = c.post("/jobs/batch", headers=auth, json={
            "urls": ["https://cdn.example/1.mp4", "https://cdn.example/2.mp4"],
            "page_url": PAGE,
        })
        assert r_with.status_code == 200, r_with.text
        jobs_with = r_with.json()["jobs"]
        assert len(jobs_with) == 2
        assert all(j["page_url"] == PAGE for j in jobs_with)

        r_without = c.post("/jobs/batch", headers=auth, json={
            "urls": ["https://cdn.example/3.mp4", "https://cdn.example/4.mp4"],
        })
        assert r_without.status_code == 200, r_without.text
        jobs_without = r_without.json()["jobs"]
        assert len(jobs_without) == 2
        assert all(j["page_url"] is None for j in jobs_without)


def test_f7_namesake_after_rescue_uses_page_url_and_redacts_rescued_url(
        tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    mgr._download_opts = lambda target_dir, **kw: {
        "outtmpl": str(target_dir / "%(title)s.%(ext)s"),
    }
    existing = tmp_path / "dl" / "Clip.mp4"
    existing.write_bytes(b"old")
    landed = tmp_path / "dl" / "Clip [new2].mp4"
    landed.write_bytes(b"new")
    seen_urls: list[str] = []

    def fake(opts, url, **kw):
        seen_urls.append(url)
        if url == MEDIA:
            raise RuntimeError("HTTP Error 403: Forbidden")
        assert url == PAGE
        if "%(id)s" in str(opts.get("outtmpl") or ""):
            return {"requested_downloads": [{"filepath": str(landed)}],
                    "id": "new2", "title": "Clip"}
        return {"requested_downloads": [{
                    "filepath": str(existing), "__real_download": False}],
                "id": "new2", "title": "Clip"}

    monkeypatch.setattr(jobs_mod, "extract_info", fake)
    job = mgr.create(MEDIA, page_url=PAGE)
    live = mgr._jobs[job["id"]]
    mgr._execute(live, None, None)

    assert seen_urls == [MEDIA, PAGE, PAGE]
    done = mgr.get(job["id"])
    assert done["status"] == "completed"
    assert done["filepath"] == str(landed)
    assert "_rescued_url" not in live

    redacted = jobs_mod.redact_job({
        "id": "j1",
        "url": MEDIA,
        "_rescued_url": PAGE,
        "_page_retry": True,
        "_page_carried": True,
    })
    assert "_rescued_url" not in redacted
    assert "_page_retry" not in redacted
    assert "_page_carried" not in redacted
