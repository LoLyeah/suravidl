"""Tests for single-snapshot phone polling, disk-truth dedupe, and probe removal."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from suravidl_engine import api
from suravidl_engine import follows as follows_mod
from suravidl_engine import jobs as jobs_mod
from suravidl_engine.jobs import JobManager

ROOT = Path(__file__).resolve().parents[1]
APP_JS = (ROOT / "src" / "suravidl_engine" / "web" / "app.js").read_text(encoding="utf-8")
SERVICE_KT = (
    ROOT / "android" / "app" / "src" / "main" / "java" / "com" / "suravidl" / "app" / "EngineService.kt"
).read_text(encoding="utf-8")
AUTH = {"Authorization": "Bearer t"}


def _wait_settled(mgr: JobManager, job_id: str, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        j = mgr.get(job_id)
        if j["status"] not in ("queued", "downloading", "merging"):
            return j
        time.sleep(0.03)
    raise AssertionError(f"job {job_id} did not settle: {mgr.get(job_id)}")


def _extract_js_block(src: str, signature: str) -> str:
    start = src.index(signature)
    brace = src.index("{", start)
    depth = 0
    for idx in range(brace, len(src)):
        ch = src[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[start:idx + 1]
    raise AssertionError(f"unterminated block for {signature}")


def _extract_kt_block(src: str, signature: str) -> str:
    return _extract_js_block(src, signature)


# ---------- 1. library_copy checks disk truth and completed status ----------


def test_library_copy_checks_disk_truth_and_status(tmp_path, monkeypatch):
    out = tmp_path / "dl"
    out.mkdir()
    orig = out / "a.mp4"
    orig.write_bytes(b"video-bytes")

    mgr = JobManager(download_dir=out, db_path=tmp_path / "jobs.db")
    first = mgr.add_take(
        title="Clip A",
        url="https://example.invalid/a",
        filepath=str(orig),
        video_id="vid1",
    )

    assert mgr.library_copy("vid1") == {"id": first["id"], "filename": "a.mp4"}

    orig.unlink()
    assert mgr.library_copy("vid1") is None

    entered = threading.Event()
    release = threading.Event()
    live_file = out / "live.mp4"

    def fake_extract(opts, url, **kw):
        live_file.write_bytes(b"partial")
        for hook in opts.get("progress_hooks") or ():
            hook({
                "status": "downloading",
                "filename": str(live_file),
                "downloaded_bytes": 7,
                "info_dict": {"id": "vid_live", "title": "Live"},
            })
        entered.set()
        release.wait(5)
        return {
            "id": "vid_live",
            "title": "Live",
            "requested_downloads": [{"filepath": str(live_file)}],
        }

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)
    running = mgr.create("https://example.invalid/live", video_id="vid_live")
    assert entered.wait(5)
    try:
        assert mgr.library_copy("vid_live") is None
    finally:
        release.set()
        _wait_settled(mgr, running["id"])


# ---------- 2. watch list uses library_copy (disk truth) -------------------


def test_watch_list_requeues_deleted_copy_and_skips_present_copy(tmp_path, monkeypatch):
    out = tmp_path / "dl"
    out.mkdir()
    keep_file = out / "keep.mp4"
    keep_file.write_bytes(b"keep-bytes")
    gone_file = out / "gone.mp4"
    gone_file.write_bytes(b"gone-bytes")

    entries_box = [[{"id": "vid_seed", "url": "https://example.invalid/seed", "title": "Seed"}]]
    monkeypatch.setattr(
        follows_mod,
        "flat_entries",
        lambda url, settings, cap=100: (list(entries_box[0]), "Watch Feed"),
    )

    regrab_file = out / "gone_regrab.mp4"

    def fake_extract(opts, url, **kw):
        regrab_file.write_bytes(b"regrab-bytes")
        return {
            "id": "vid_gone",
            "title": "Gone",
            "requested_downloads": [{"filepath": str(regrab_file)}],
        }

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)

    app = api.create_app(download_dir=out, auth_token="t", db_path=tmp_path / "jobs.db")
    with TestClient(app) as c:
        follow = c.post(
            "/follows",
            headers=AUTH,
            json={"url": "https://example.invalid/feed"},
        ).json()

        mgr = app.state.manager
        mgr.add_take(
            title="Keep",
            url="https://example.invalid/keep",
            filepath=str(keep_file),
            video_id="vid_keep",
        )
        mgr.add_take(
            title="Gone",
            url="https://example.invalid/gone",
            filepath=str(gone_file),
            video_id="vid_gone",
        )
        gone_file.unlink()

        entries_box[0] = [
            {"id": "vid_seed", "url": "https://example.invalid/seed", "title": "Seed"},
            {"id": "vid_keep", "url": "https://example.invalid/keep", "title": "Keep"},
            {"id": "vid_gone", "url": "https://example.invalid/gone", "title": "Gone"},
        ]
        check = c.post(f"/follows/{follow['id']}/check", headers=AUTH).json()
        assert check["checked"] is True
        assert check["new"] == 2
        assert check["queued"] == 1

        jobs = c.get("/jobs", headers=AUTH).json()["jobs"]
        queued_from_follow = [j for j in jobs if j.get("follow_id") == follow["id"]]
        assert len(queued_from_follow) == 1
        assert queued_from_follow[0]["video_id"] == "vid_gone"
        _wait_settled(mgr, queued_from_follow[0]["id"])


# ---------- 3 & 4. pre-extract vs hook dedupe paths agree ------------------


def test_known_video_id_skips_without_calling_extractor(tmp_path, monkeypatch):
    out = tmp_path / "dl"
    out.mkdir()
    orig = out / "a.mp4"
    orig.write_bytes(b"original-bytes")

    mgr = JobManager(download_dir=out, db_path=tmp_path / "jobs.db")
    first = mgr.add_take(
        title="Clip A",
        url="https://example.invalid/a",
        filepath=str(orig),
        video_id="vid1",
    )

    calls = 0

    def fake_extract(opts, url, **kw):
        nonlocal calls
        calls += 1
        target = out / f"extra_{calls}.mp4"
        target.write_bytes(b"fresh")
        return {
            "id": "vid1",
            "title": "Clip A",
            "requested_downloads": [{"filepath": str(target)}],
        }

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)

    known = mgr.create("https://example.invalid/a-known", video_id="vid1")
    settled = _wait_settled(mgr, known["id"])

    assert calls == 0
    assert settled["status"] == "completed"
    assert settled["filepath"] is None
    assert settled["files"] is None
    assert settled["video_id"] == "vid1"
    assert settled["duplicate_of"] == first["id"]
    assert settled["note"] == "already in the library — a.mp4"

    # Existing guards remain intact: archive_ignore and playlist_items still call extract_info.
    bypass = mgr.create(
        "https://example.invalid/a-archive-ignore",
        video_id="vid1",
        overrides={"archive_ignore": True},
    )
    assert _wait_settled(mgr, bypass["id"])["duplicate_of"] is None
    assert calls == 1

    pl = mgr.create(
        "https://example.invalid/a-playlist",
        video_id="vid1",
        playlist_items="1",
    )
    assert _wait_settled(mgr, pl["id"])["duplicate_of"] is None
    assert calls == 2


def test_unknown_video_id_learned_in_hook_still_skips_and_matches(tmp_path, monkeypatch):
    out = tmp_path / "dl"
    out.mkdir()
    orig = out / "a.mp4"
    orig.write_bytes(b"original-bytes")

    mgr = JobManager(download_dir=out, db_path=tmp_path / "jobs.db")
    first = mgr.add_take(
        title="Clip A",
        url="https://example.invalid/a",
        filepath=str(orig),
        video_id="vid1",
    )

    calls = 0
    candidate = out / "b.mp4"
    candidate_part = out / "b.mp4.part"

    def fake_extract(opts, url, **kw):
        nonlocal calls
        calls += 1
        candidate_part.write_bytes(b"")
        for hook in opts.get("progress_hooks") or ():
            hook({
                "status": "downloading",
                "filename": str(candidate),
                "tmpfilename": str(candidate_part),
                "downloaded_bytes": 0,
                "info_dict": {"id": "vid1", "title": "Clip A"},
            })
        raise AssertionError("hook should have aborted duplicate download")

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)

    pre = _wait_settled(mgr, mgr.create("https://example.invalid/pre", video_id="vid1")["id"])
    assert calls == 0

    in_hook = _wait_settled(mgr, mgr.create("https://example.invalid/hook")["id"])
    assert calls == 1

    for key in ("status", "filepath", "files", "video_id", "duplicate_of", "note"):
        assert in_hook[key] == pre[key]
    assert in_hook["duplicate_of"] == first["id"]
    assert in_hook["note"] == "already in the library — a.mp4"
    assert not candidate.exists()
    assert not candidate_part.exists()


# ---------- 5. Android notifier fetches /jobs once per tick ----------------


def test_android_notifier_fetches_jobs_once_per_tick():
    assert SERVICE_KT.count('ENGINE_PORT/jobs").openConnection()') == 1

    fetch_fn = _extract_kt_block(SERVICE_KT, "private fun fetchJobs(): JSONArray")
    assert 'ENGINE_PORT/jobs").openConnection()' in fetch_fn

    imp_fn = _extract_kt_block(SERVICE_KT, "private fun importCompleted(jobs: JSONArray)")
    assert "openConnection" not in imp_fn
    assert "/jobs" not in imp_fn

    wake_fn = _extract_kt_block(SERVICE_KT, "private fun syncWakeLock(active: List<JobBit>?)")
    assert "openConnection" not in wake_fn
    assert "activeJobs" not in wake_fn
    # a tick the engine misses must leave the lock alone: releasing it would let
    # the CPU sleep mid-download
    assert "if (active == null) return" in wake_fn

    loop = _extract_kt_block(SERVICE_KT, 'thread(name = "notifier")')
    assert loop.count("fetchJobs()") == 1
    assert "activeJobs(it)" in loop
    assert "updateCount(active)" in loop
    assert "importCompleted(snapshot ?: JSONArray())" in loop
    assert "syncWakeLock(active)" in loop
    assert "catch (_: Throwable)" in loop


# ---------- 6. Web checkHandoff skips hidden pages and Android -------------


def test_web_check_handoff_skips_hidden_and_android_while_interval_stays():
    assert "setInterval(checkHandoff, 2600);" in APP_JS
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available")

    fn_src = _extract_js_block(APP_JS, "async function checkHandoff()")
    script = (
        "let apiCalls = 0;\n"
        "async function api(path) { apiCalls++; return { items: [] }; }\n"
        "function handoffSeen() { return []; }\n"
        "const document = { hidden: false };\n"
        "const window = {};\n"
        + fn_src
        + "\n(async () => {\n"
        "  const out = [];\n"
        "  document.hidden = true; await checkHandoff(); out.push(apiCalls);\n"
        "  document.hidden = false; window.AndroidHost = {}; await checkHandoff(); out.push(apiCalls);\n"
        "  delete window.AndroidHost; await checkHandoff(); out.push(apiCalls);\n"
        "  console.log(JSON.stringify(out));\n"
        "})();\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=20, env=env)
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout) == [0, 0, 1]
