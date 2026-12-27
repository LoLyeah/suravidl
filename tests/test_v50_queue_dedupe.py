"""Searchable/sortable queue and duplicate-library skipping."""
import json
import re
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from suravidl_engine import api
from suravidl_engine import jobs as jobs_mod
from suravidl_engine.jobs import JobManager
from suravidl_engine.settings import DEFAULTS, Settings

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "suravidl_engine" / "web"
APP = (WEB / "app.js").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")
AUTH = {"Authorization": "Bearer t"}


def _dict():
    m = re.search(r"const STRINGS = \{ en: \{\}, id: \{(.*?)\n\} \};", APP, re.S)
    assert m, "STRINGS block shape changed"
    return json.loads("{" + m.group(1) + "}")


def _seg(start: str, end: str = "\nfunction ") -> str:
    body = APP.split(start, 1)[1]
    return body.split(end, 1)[0]


def _wait_settled(mgr: JobManager, job_id: str, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        j = mgr.get(job_id)
        if j["status"] not in ("queued", "downloading", "merging"):
            return j
        time.sleep(0.03)
    raise AssertionError(f"job {job_id} did not settle: {mgr.get(job_id)}")


# ---------- Feature 1: queue search and sort -------------------------------


def test_queue_search_markup_wiring_and_fields():
    assert 'id="queueSearch"' in HTML
    assert 'type="search"' in HTML
    assert 'id="queueSort"' in HTML

    hay = _seg("function jobSearchHaystack(")
    for field in ("j.title", "j.url", "j.note", "j.error", "j.filepath", "j.video_id"):
        assert field in hay, f"missing searchable field: {field}"
    assert "baseName(j.filepath)" in hay
    assert ".toLowerCase()" in hay

    flt = _seg("function applyQueueFilter(")
    assert "LAST_JOBS" in flt
    assert "words.every(" in flt
    assert 'No downloads match "{q}".' in flt
    assert "api(" not in flt and "fetch(" not in flt

    wire = _seg("function wireQueueFilters(")
    assert '$("queueSearch")' in wire and "search.oninput" in wire
    assert '$("queueSort")' in wire and "sortSel.onchange" in wire
    assert 'QSEARCH = ""' in wire
    assert 'row.querySelector(\'[data-qfilter="all"]\').click()' in wire

    assert "let QSEARCH = \"\";" in APP
    assert "let QSORT = \"new\";" in APP
    assert "queueSearch" not in DEFAULTS and "queueSort" not in DEFAULTS


def test_queue_sort_options_and_rank_precedence():
    sort_block = re.search(r'<select id="queueSort"[^>]*>(.*?)</select>', HTML, re.S)
    assert sort_block, "missing #queueSort select"
    values = re.findall(r'<option value="([^"]+)"', sort_block.group(1))
    assert values == ["new", "old", "big", "name"]

    cmp_fn = _seg("function compareJobsBySort(")
    assert 'QSORT === "old"' in cmp_fn
    assert 'QSORT === "big"' in cmp_fn and "size_bytes" in cmp_fn
    assert 'QSORT === "name"' in cmp_fn and "baseName(a.filepath)" in cmp_fn

    sort_fn = _seg("function sortQueueJobs(")
    assert sort_fn.index("rank(a) - rank(b)") < sort_fn.index("compareJobsBySort(a, b)")

    resort_fn = _seg("function applyQueueSort(")
    assert "sortQueueJobs(LAST_JOBS)" in resort_fn
    assert "box.insertBefore(g, firstFailed)" in resort_fn
    assert "applyQueueFilter()" in resort_fn


def test_new_ui_strings_have_indonesian_entries():
    d = _dict()
    expected = (
        "Search queue…",
        "Search queue",
        "Sort queue",
        "Newest first",
        "Oldest first",
        "Largest first",
        "Name A–Z",
        'No downloads match "{q}".',
        "Don't download a video you already have",
    )
    for key in expected:
        assert key in d and d[key], f"missing Indonesian translation for {key!r}"
        assert set(re.findall(r"\{[^}]*\}", key)) == set(re.findall(r"\{[^}]*\}", d[key])), key


# ---------- Feature 2: skip duplicates already in the library --------------


def test_skip_duplicates_setting_validation_and_ui(tmp_path):
    assert DEFAULTS["skip_duplicates"] is True
    s = Settings(path=tmp_path / "settings.json")
    assert s.get()["skip_duplicates"] is True

    s.update({"skip_duplicates": False})
    assert s.get()["skip_duplicates"] is False
    assert Settings(path=s.path).get()["skip_duplicates"] is False

    s.update({"skip_duplicates": True})
    assert s.get()["skip_duplicates"] is True

    for bad in ("yes", "false", 1, 0, None, []):
        with pytest.raises(ValueError):
            s.update({"skip_duplicates": bad})

    media_panel = HTML.split('id="spanel-media"', 1)[1].split('id="spanel-presets"', 1)[0]
    # UX-12 consolidated both duplicate toggles into one 3-state selector
    assert 'id="setDupMode"' in media_panel
    for val in ('value="disk"', 'value="archive"', 'value="off"'):
        assert val in media_panel
    assert "setDupMode" in APP
    assert "skip_duplicates" in APP

    app = api.create_app(download_dir=tmp_path / "dl", auth_token="t",
                         db_path=tmp_path / "jobs.db",
                         settings_path=tmp_path / "settings.json")
    with TestClient(app) as c:
        assert c.get("/settings", headers=AUTH).json()["skip_duplicates"] is True
        assert c.post("/settings", headers=AUTH,
                      json={"skip_duplicates": "nope"}).status_code == 400
        r = c.post("/settings", headers=AUTH, json={"skip_duplicates": False})
        assert r.status_code == 200 and r.json()["skip_duplicates"] is False


def test_duplicate_video_is_skipped_without_writing_a_new_file(tmp_path, monkeypatch):
    out = tmp_path / "dl"
    out.mkdir()
    orig = out / "a.mp4"
    orig.write_bytes(b"original-video-bytes")

    mgr = JobManager(download_dir=out, db_path=tmp_path / "jobs.db")
    first = mgr.add_take(title="Clip A", url="https://example.invalid/a",
                         filepath=str(orig), video_id="vid1")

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
        # reached only when the hook did not abort the duplicate download
        candidate.write_bytes(b"duplicate-video-bytes")
        return {
            "id": "vid1",
            "title": "Clip A",
            "requested_downloads": [{"filepath": str(candidate)}],
        }

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)

    second = mgr.create("https://example.invalid/a-again")
    settled = _wait_settled(mgr, second["id"])

    assert calls == 1
    assert settled["status"] == "completed"
    assert settled["filepath"] is None
    assert settled["video_id"] == "vid1"
    assert settled["duplicate_of"] == first["id"]
    assert settled["note"] == "already in the library — a.mp4"
    assert str(out) not in (settled["note"] or "")
    assert not candidate.exists()
    assert not candidate_part.exists()

    # persists across a manager restart
    reopened = JobManager(download_dir=out, db_path=tmp_path / "jobs.db")
    persisted = reopened.get(second["id"])
    assert persisted["filepath"] is None
    assert persisted["duplicate_of"] == first["id"]
    assert persisted["note"] == "already in the library — a.mp4"


def test_duplicate_downloads_normally_when_skip_duplicates_is_off(tmp_path, monkeypatch):
    out = tmp_path / "dl"
    out.mkdir()
    orig = out / "a.mp4"
    orig.write_bytes(b"original-video-bytes")

    mgr = JobManager(download_dir=out, db_path=tmp_path / "jobs.db",
                     skip_duplicates=False)
    mgr.add_take(title="Clip A", url="https://example.invalid/a",
                 filepath=str(orig), video_id="vid1")

    candidate = out / "b.mp4"

    def fake_extract(opts, url, **kw):
        for hook in opts.get("progress_hooks") or ():
            hook({
                "status": "downloading",
                "filename": str(candidate),
                "downloaded_bytes": 0,
                "info_dict": {"id": "vid1", "title": "Clip A"},
            })
        candidate.write_bytes(b"fresh-copy")
        return {
            "id": "vid1",
            "title": "Clip A",
            "requested_downloads": [{"filepath": str(candidate)}],
        }

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)

    second = mgr.create("https://example.invalid/a-again")
    settled = _wait_settled(mgr, second["id"])

    assert settled["status"] == "completed"
    assert settled["filepath"] == str(candidate)
    assert settled["duplicate_of"] is None
    assert candidate.read_bytes() == b"fresh-copy"


def test_deleting_skipped_row_keeps_original_file(tmp_path, monkeypatch):
    out = tmp_path / "dl"
    out.mkdir()
    orig = out / "a.mp4"
    orig.write_bytes(b"original-video-bytes")

    mgr = JobManager(download_dir=out, db_path=tmp_path / "jobs.db")
    mgr.add_take(title="Clip A", url="https://example.invalid/a",
                 filepath=str(orig), video_id="vid1")

    def fake_extract(opts, url, **kw):
        for hook in opts.get("progress_hooks") or ():
            hook({
                "status": "downloading",
                "filename": str(out / "b.mp4"),
                "downloaded_bytes": 0,
                "info_dict": {"id": "vid1", "title": "Clip A"},
            })
        raise AssertionError("hook should have aborted duplicate download")

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)

    second = mgr.create("https://example.invalid/a-again")
    settled = _wait_settled(mgr, second["id"])
    assert settled["filepath"] is None

    res = mgr.delete_job(second["id"])
    assert res["deleted"] == 0
    assert orig.exists()
    assert orig.read_bytes() == b"original-video-bytes"


def test_running_job_or_missing_file_does_not_trigger_skip(tmp_path, monkeypatch):
    out = tmp_path / "dl"
    out.mkdir()
    deleted_orig = out / "gone.mp4"
    deleted_orig.write_bytes(b"temp")
    deleted_orig.unlink()

    mgr = JobManager(download_dir=out, db_path=tmp_path / "jobs.db",
                     max_concurrent=2)
    # completed row whose file was deleted from disk -> should NOT skip
    mgr.add_take(title="Gone", url="https://example.invalid/gone",
                 filepath=str(deleted_orig), video_id="vid_gone")

    entered = threading.Event()
    release = threading.Event()
    out_running = out / "running.mp4"
    out_second = out / "second.mp4"
    out_redown = out / "redownloaded.mp4"

    def fake_extract(opts, url, **kw):
        if url.endswith("/first"):
            for hook in opts.get("progress_hooks") or ():
                hook({
                    "status": "downloading",
                    "filename": str(out_running),
                    "downloaded_bytes": 0,
                    "info_dict": {"id": "vid_live", "title": "Live"},
                })
            entered.set()
            release.wait(5)
            out_running.write_bytes(b"first")
            return {"id": "vid_live", "title": "Live",
                    "requested_downloads": [{"filepath": str(out_running)}]}
        if url.endswith("/second"):
            for hook in opts.get("progress_hooks") or ():
                hook({
                    "status": "downloading",
                    "filename": str(out_second),
                    "downloaded_bytes": 0,
                    "info_dict": {"id": "vid_live", "title": "Live"},
                })
            out_second.write_bytes(b"second")
            return {"id": "vid_live", "title": "Live",
                    "requested_downloads": [{"filepath": str(out_second)}]}
        for hook in opts.get("progress_hooks") or ():
            hook({
                "status": "downloading",
                "filename": str(out_redown),
                "downloaded_bytes": 0,
                "info_dict": {"id": "vid_gone", "title": "Gone"},
            })
        out_redown.write_bytes(b"redown")
        return {"id": "vid_gone", "title": "Gone",
                "requested_downloads": [{"filepath": str(out_redown)}]}

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)

    j_redown = mgr.create("https://example.invalid/gone")
    assert _wait_settled(mgr, j_redown["id"])["filepath"] == str(out_redown)

    j1 = mgr.create("https://example.invalid/first", video_id="vid_live")
    assert entered.wait(5)
    j2 = mgr.create("https://example.invalid/second")
    s2 = _wait_settled(mgr, j2["id"])
    assert s2["filepath"] == str(out_second)
    assert s2["duplicate_of"] is None
    release.set()
    _wait_settled(mgr, j1["id"])


def test_api_toggle_skip_duplicates_updates_live_manager(tmp_path, monkeypatch):
    out = tmp_path / "dl"
    out.mkdir()
    orig = out / "a.mp4"
    orig.write_bytes(b"original")
    dup_out = out / "b.mp4"

    def fake_extract(opts, url, **kw):
        target = orig if url.endswith("/one") else dup_out
        for hook in opts.get("progress_hooks") or ():
            hook({
                "status": "downloading",
                "filename": str(target),
                "downloaded_bytes": 0,
                "info_dict": {"id": "vid_api", "title": "API Clip"},
            })
        target.write_bytes(b"video")
        return {
            "id": "vid_api",
            "title": "API Clip",
            "requested_downloads": [{"filepath": str(target)}],
        }

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)
    app = api.create_app(download_dir=out, auth_token="t",
                         db_path=tmp_path / "jobs.db",
                         settings_path=tmp_path / "settings.json")
    with TestClient(app) as c:
        j1 = c.post("/jobs", headers=AUTH,
                    json={"url": "https://example.invalid/one"}).json()
        for _ in range(100):
            if c.get(f"/jobs/{j1['id']}", headers=AUTH).json()["status"] == "completed":
                break
            time.sleep(0.03)

        # default on -> second job skips
        j2 = c.post("/jobs", headers=AUTH,
                    json={"url": "https://example.invalid/two"}).json()
        for _ in range(100):
            s2 = c.get(f"/jobs/{j2['id']}", headers=AUTH).json()
            if s2["status"] == "completed":
                break
            time.sleep(0.03)
        assert s2["filepath"] is None
        assert s2["duplicate_of"] == j1["id"]

        # toggle off via /settings -> third job downloads normally
        assert c.post("/settings", headers=AUTH,
                      json={"skip_duplicates": False}).status_code == 200
        j3 = c.post("/jobs", headers=AUTH,
                    json={"url": "https://example.invalid/three"}).json()
        for _ in range(100):
            s3 = c.get(f"/jobs/{j3['id']}", headers=AUTH).json()
            if s3["status"] == "completed":
                break
            time.sleep(0.03)
        assert s3["filepath"] == str(dup_out)
        assert s3["duplicate_of"] is None
