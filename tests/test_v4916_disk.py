"""v0.49.16: the queue stops when the disk stops.

A full drive pauses jobs with a reason ("disk") and a plain-words note naming
the folder and real numbers, blocks queued jobs behind it until space returns,
re-checks on the existing 30 s watchdog tick, and surfaces the block on /health
and the queue banner without touching user-paused rows.
"""
from __future__ import annotations

import errno
import json
import re
import threading
import time
from collections import namedtuple
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from suravidl_engine import jobs as jobs_mod
from suravidl_engine.api import create_app

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "suravidl_engine" / "web"
Usage = namedtuple("usage", "total used free")


def _manager(tmp_path, *, max_concurrent: int = 1):
    return jobs_mod.JobManager(
        download_dir=tmp_path / "dl",
        db_path=str(tmp_path / "jobs.db"),
        max_concurrent=max_concurrent,
    )


def _wait(pred, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.02)
    return False


def test_below_floor_at_creation_pauses_without_downloading(tmp_path, monkeypatch):
    monkeypatch.setattr(
        jobs_mod.shutil, "disk_usage",
        lambda _p: Usage(10**9, 10**9, 96 * 1024 * 1024),
    )
    calls = []
    monkeypatch.setattr(
        jobs_mod, "extract_info",
        lambda *a, **k: calls.append(a) or {},
    )

    mgr = _manager(tmp_path)
    job = mgr.create("https://example.com/v.mp4")

    assert job["status"] == "paused"
    assert job["paused_reason"] == "disk"
    note = job.get("note") or ""
    assert "96 MB" in note
    assert "0.3 GB" in note
    assert str(tmp_path / "dl") in note
    assert calls == []


def test_gaining_space_auto_resumes_within_one_recheck(tmp_path, monkeypatch):
    free_bytes = [96 * 1024 * 1024]
    monkeypatch.setattr(
        jobs_mod.shutil, "disk_usage",
        lambda _p: Usage(2 * 10**9, 10**9, free_bytes[0]),
    )
    out = tmp_path / "dl" / "ok.mp4"
    calls = []

    def fake_extract(opts, url, **kwargs):
        calls.append(url)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"video")
        return {"title": "ok", "filepath": str(out),
                "requested_downloads": [{"filepath": str(out)}]}

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)

    mgr = _manager(tmp_path)
    job = mgr.create("https://example.com/v.mp4")
    assert job["status"] == "paused"
    assert job["paused_reason"] == "disk"
    assert calls == []

    # space comes back; drive the re-check directly without sleeping 30 s
    free_bytes[0] = 800 * 1024 * 1024
    resumed = mgr.recheck_disk()
    assert resumed == [job["id"]]

    assert _wait(lambda: mgr.get(job["id"])["status"] == "completed")
    done = mgr.get(job["id"])
    assert done["paused_reason"] is None
    assert not (done.get("note") or "").startswith("waiting for space")
    assert calls == ["https://example.com/v.mp4"]


def test_enospc_pauses_job_names_folder_and_blocks_next_job(tmp_path, monkeypatch):
    monkeypatch.setattr(
        jobs_mod.shutil, "disk_usage",
        lambda _p: Usage(2 * 10**9, 10**9, 500 * 1024 * 1024),
    )
    entered_first = threading.Event()
    calls = []

    def fake_extract(opts, url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            entered_first.set()
            raise OSError(errno.ENOSPC, "No space left on device")
        out = tmp_path / "dl" / "second.mp4"
        out.write_bytes(b"ok")
        return {"title": "second", "filepath": str(out),
                "requested_downloads": [{"filepath": str(out)}]}

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)

    mgr = _manager(tmp_path, max_concurrent=1)
    j1 = mgr.create("https://example.com/1.mp4")
    j2 = mgr.create("https://example.com/2.mp4")

    assert entered_first.wait(timeout=3.0)
    assert _wait(lambda: mgr.get(j1["id"])["status"] == "paused")

    s1 = mgr.get(j1["id"])
    assert s1["paused_reason"] == "disk"
    assert str(tmp_path / "dl") in (s1.get("note") or "")

    # give the worker loop a beat to prove the second job stays queued
    time.sleep(0.1)
    s2 = mgr.get(j2["id"])
    assert s2["status"] == "queued"
    assert calls == ["https://example.com/1.mp4"]


def test_tool_text_disk_full_also_pauses_for_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(
        jobs_mod.shutil, "disk_usage",
        lambda _p: Usage(2 * 10**9, 10**9, 500 * 1024 * 1024),
    )
    monkeypatch.setattr(
        jobs_mod, "extract_info",
        lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("ERROR: ffmpeg: [Errno 28] No space left on device")
        ),
    )

    mgr = _manager(tmp_path, max_concurrent=1)
    job = mgr.create("https://example.com/1.mp4")
    assert _wait(lambda: mgr.get(job["id"])["status"] == "paused")
    got = mgr.get(job["id"])
    assert got["paused_reason"] == "disk"
    assert str(tmp_path / "dl") in (got.get("note") or "")


def test_health_reports_disk_status_and_blocked_count(tmp_path, monkeypatch):
    free_bytes = [120 * 1024 * 1024]
    calls = []

    def fake_usage(path):
        calls.append(path)
        return Usage(10**9, 10**9, free_bytes[0])

    monkeypatch.setattr(jobs_mod.shutil, "disk_usage", fake_usage)
    monkeypatch.setattr(jobs_mod, "extract_info", lambda *a, **k: {})

    app = create_app(
        download_dir=tmp_path / "dl",
        auth_token="tok",
        db_path=tmp_path / "jobs.db",
    )
    c = TestClient(app)

    h0 = c.get("/health").json()
    assert h0["disk"] == {
        "free_bytes": 120 * 1024 * 1024,
        "floor_bytes": jobs_mod.DISK_FLOOR_BYTES,
        "blocked": 0,
    }

    r = c.post("/jobs", headers={"Authorization": "Bearer tok"},
               json={"url": "https://example.com/v.mp4"})
    assert r.status_code == 200
    assert r.json()["status"] == "paused"
    assert r.json()["paused_reason"] == "disk"

    calls.clear()
    h1 = c.get("/health").json()
    assert h1["disk"] == {
        "free_bytes": 120 * 1024 * 1024,
        "floor_bytes": jobs_mod.DISK_FLOOR_BYTES,
        "blocked": 1,
    }
    assert len(calls) == 1


def test_user_paused_job_stays_paused_across_disk_recovery(tmp_path, monkeypatch):
    free_bytes = [800 * 1024 * 1024]
    monkeypatch.setattr(
        jobs_mod.shutil, "disk_usage",
        lambda _p: Usage(2 * 10**9, 10**9, free_bytes[0]),
    )
    started = threading.Event()
    release = threading.Event()

    def fake_extract(opts, url, **kwargs):
        started.set()
        release.wait(timeout=3.0)
        for hook in opts.get("progress_hooks") or []:
            hook({"status": "downloading", "downloaded_bytes": 10})
        return {}

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)

    mgr = _manager(tmp_path, max_concurrent=1)
    user_job = mgr.create("https://example.com/user.mp4")
    assert started.wait(timeout=3.0)
    paused_user = mgr.pause(user_job["id"])
    assert paused_user["status"] == "paused"
    assert paused_user["paused_reason"] == "user"
    release.set()
    assert _wait(lambda: user_job["id"] not in mgr._running)

    # now disk drops below floor and another job pauses for disk
    free_bytes[0] = 64 * 1024 * 1024
    disk_job = mgr.create("https://example.com/disk.mp4")
    assert disk_job["status"] == "paused"
    assert disk_job["paused_reason"] == "disk"

    # space comes back: disk job resumes, user-paused job stays paused
    free_bytes[0] = 800 * 1024 * 1024
    out = tmp_path / "dl" / "done.mp4"
    monkeypatch.setattr(
        jobs_mod, "extract_info",
        lambda opts, url, **kw: (
            out.write_bytes(b"ok"),
            {"title": "done", "filepath": str(out),
             "requested_downloads": [{"filepath": str(out)}]},
        )[1],
    )
    resumed = mgr.recheck_disk()
    assert resumed == [disk_job["id"]]
    assert _wait(lambda: mgr.get(disk_job["id"])["status"] == "completed")

    still_user = mgr.get(user_job["id"])
    assert still_user["status"] == "paused"
    assert still_user["paused_reason"] == "user"


def test_muxing_headroom_pauses_before_merge_when_sized(tmp_path, monkeypatch):
    # enough to pass the 300 MB floor, not enough for a 450 MB mux temp file
    free_bytes = [350 * 1024 * 1024]
    monkeypatch.setattr(
        jobs_mod.shutil, "disk_usage",
        lambda _p: Usage(2 * 10**9, 10**9, free_bytes[0]),
    )
    merged_ran = []

    def fake_extract(opts, url, **kwargs):
        part = tmp_path / "dl" / "clip.mp4"
        part.parent.mkdir(parents=True, exist_ok=True)
        for h in opts.get("progress_hooks") or []:
            h({
                "status": "downloading",
                "filename": str(part),
                "downloaded_bytes": 100 * 1024 * 1024,
                "total_bytes": 450 * 1024 * 1024,
                "info_dict": {"vcodec": "h264", "acodec": "none"},
            })
        merged_ran.append(True)
        return {}

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)

    mgr = _manager(tmp_path, max_concurrent=1)
    job = mgr.create("https://example.com/mux.mp4", preset="video-mp4-1080")
    assert _wait(lambda: mgr.get(job["id"])["status"] == "paused")

    got = mgr.get(job["id"])
    assert got["paused_reason"] == "disk"
    assert not merged_ran


def test_batch_stops_when_earlier_job_fills_drive(tmp_path, monkeypatch):
    free_bytes = [400 * 1024 * 1024]
    monkeypatch.setattr(
        jobs_mod.shutil, "disk_usage",
        lambda _p: Usage(2 * 10**9, 10**9, free_bytes[0]),
    )
    calls = []

    def fake_extract(opts, url, **kwargs):
        calls.append(url)
        # first job consumes space so the drive drops below 300 MB
        free_bytes[0] = 150 * 1024 * 1024
        out = tmp_path / "dl" / "first.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"ok")
        return {"title": "first", "filepath": str(out),
                "requested_downloads": [{"filepath": str(out)}]}

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)

    mgr = _manager(tmp_path, max_concurrent=1)
    j1 = mgr.create("https://example.com/1.mp4")
    j2 = mgr.create("https://example.com/2.mp4")
    j3 = mgr.create("https://example.com/3.mp4")

    assert _wait(lambda: mgr.get(j1["id"])["status"] == "completed")
    assert _wait(lambda: mgr.get(j2["id"])["status"] == "paused")
    time.sleep(0.1)

    assert mgr.get(j2["id"])["paused_reason"] == "disk"
    assert mgr.get(j3["id"])["status"] == "queued"
    assert calls == ["https://example.com/1.mp4"]


def test_manual_resume_retries_when_space_returns(tmp_path, monkeypatch):
    free_bytes = [80 * 1024 * 1024]
    monkeypatch.setattr(
        jobs_mod.shutil, "disk_usage",
        lambda _p: Usage(2 * 10**9, 10**9, free_bytes[0]),
    )
    out = tmp_path / "dl" / "resumed.mp4"
    monkeypatch.setattr(
        jobs_mod, "extract_info",
        lambda opts, url, **kw: (
            out.parent.mkdir(parents=True, exist_ok=True),
            out.write_bytes(b"ok"),
            {"title": "resumed", "filepath": str(out),
             "requested_downloads": [{"filepath": str(out)}]},
        )[2],
    )

    mgr = _manager(tmp_path, max_concurrent=1)
    job = mgr.create("https://example.com/v.mp4")
    assert job["status"] == "paused"
    assert job["paused_reason"] == "disk"

    with pytest.raises(ValueError, match="80 MB free"):
        mgr.resume(job["id"])

    free_bytes[0] = 600 * 1024 * 1024
    resumed = mgr.resume(job["id"])
    assert resumed["id"] == job["id"]
    assert _wait(lambda: mgr.get(job["id"])["status"] == "completed")


def test_ui_disk_banner_and_translations():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "style.css").read_text(encoding="utf-8")

    assert 'id="diskBanner"' in html
    assert 'role="status"' in html.split('id="diskBanner"')[1][:80]
    assert html.index('id="diskBanner"') < html.index('id="jobs"')
    assert ".disk-banner" in css

    assert "paused_reason" in app
    assert 'fetch("/health"' in app
    assert "renderDiskBanner" in app

    m = re.search(r"const STRINGS = \{ en: \{\}, id: \{(.*?)\n\} \};", app, re.S)
    assert m
    d = json.loads("{" + m.group(1) + "}")
    banner_key = (
        "The disk is full — {free} free in {dir}, {needed} needed. "
        "Downloads continue by themselves once space is free."
    )
    assert banner_key in d
    assert "waiting for space" in d
