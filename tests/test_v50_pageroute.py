"""The page a sniffed find came from must outlive the process (v0.50.1).

The route lived in memory only, so a restart — or any pause, whose resume
builds a successor row from the old one — dropped it. The successor then
downloaded a signed CDN URL with no way back to the page, and when the URL
expired the `.part` bytes were stranded. These pin the row, the migration and
the resume.
"""
import sqlite3
from pathlib import Path

from suravidl_engine.jobs import JobManager

PAGE = "https://example.invalid/watch/the-clip"


def _quiet(tmp_path: Path) -> JobManager:
    """A manager whose queue never starts a download: this is about the row."""
    out = tmp_path / "dl"
    out.mkdir(exist_ok=True)
    mgr = JobManager(download_dir=out, db_path=tmp_path / "jobs.db")
    mgr._enqueue = lambda *a, **k: None      # no worker, no network
    return mgr


def test_the_page_rides_the_row_and_survives_a_restart(tmp_path):
    mgr = _quiet(tmp_path)
    job = mgr.create("https://example.invalid/v.mp4", page_url=PAGE)
    assert job["page_url"] == PAGE

    reopened = JobManager(download_dir=tmp_path / "dl",
                          db_path=tmp_path / "jobs.db")
    got = reopened.get(job["id"])
    assert got is not None
    assert got["page_url"] == PAGE


def test_a_resume_carries_the_page_to_the_successor(tmp_path):
    mgr = _quiet(tmp_path)
    job = mgr.create("https://example.invalid/v.mp4", page_url=PAGE)
    mgr.pause(job["id"])

    successor = mgr.resume(job["id"])
    assert successor["id"] != job["id"]
    assert successor["page_url"] == PAGE


def test_an_old_database_gains_the_column_and_keeps_its_rows(tmp_path):
    mgr = _quiet(tmp_path)
    job = mgr.create("https://example.invalid/v.mp4", page_url=PAGE)

    # put the database back the way 0.49 left it: no page_url column at all
    mgr._con.execute("ALTER TABLE jobs DROP COLUMN page_url")
    mgr._con.commit()

    reopened = JobManager(download_dir=tmp_path / "dl",
                          db_path=tmp_path / "jobs.db")
    cols = {r[1] for r in reopened._con.execute("PRAGMA table_info(jobs)")}
    assert "page_url" in cols
    # the row survives; the route it never had reads as None, not an error
    assert reopened.get(job["id"])["page_url"] is None


def test_without_a_page_the_column_stays_null(tmp_path):
    mgr = _quiet(tmp_path)
    job = mgr.create("https://example.invalid/plain.mp4")
    assert job["page_url"] is None
    with sqlite3.connect(tmp_path / "jobs.db") as con:
        raw = con.execute("SELECT page_url FROM jobs WHERE id = ?",
                          (job["id"],)).fetchone()[0]
    assert raw is None


def test_jobs_inherits_tab_url_from_handoff(tmp_path, monkeypatch):
    import time
    from fastapi.testclient import TestClient
    import suravidl_engine.api as api_mod

    calls = []

    class Manager:
        def __init__(self, *a, **k):
            self.download_dir = tmp_path

        def create(self, url, **kw):
            calls.append(kw)
            return {"id": "j9", "url": url, "status": "queued", "title": "t",
                    "filepath": None, "page_url": kw.get("page_url")}

        def list(self):
            return []

        def get(self, jid):
            return None

        def cancel(self, jid):
            return None

    monkeypatch.setattr(api_mod, "JobManager", Manager)
    app = api_mod.create_app(download_dir=tmp_path / "dl", auth_token="t",
                             handoff_probe_fn=lambda u, h, k=None: {"formats": []})
    auth = {"Authorization": "Bearer t"}
    with TestClient(app) as c:
        hid = c.post("/handoff", headers=auth, json={
            "url": "https://cdn.example/x.mp4",
            "tab_url": PAGE,
        }).json()["id"]
        bad_hid = c.post("/handoff", headers=auth, json={
            "url": "https://cdn.example/y.mp4",
            "tab_url": "chrome://extensions",
        }).json()["id"]
        deadline = time.time() + 3
        while time.time() < deadline:
            items = {it["id"]: it for it in c.get("/handoff", headers=auth).json()["items"]}
            if items[hid]["status"] != "probing" and items[bad_hid]["status"] != "probing":
                break
            time.sleep(0.02)

        r1 = c.post("/jobs", headers=auth, json={
            "url": "https://cdn.example/x.mp4", "handoff_id": hid})
        assert r1.status_code == 200
        assert r1.json()["page_url"] == PAGE

        # Explicit page_url wins over the handoff's tab_url.
        explicit = "https://example.invalid/watch/explicit"
        r2 = c.post("/jobs", headers=auth, json={
            "url": "https://cdn.example/x.mp4", "handoff_id": hid,
            "page_url": explicit})
        assert r2.status_code == 200
        assert r2.json()["page_url"] == explicit

        # Non-http(s) tab_url is never promoted to page_url.
        r3 = c.post("/jobs", headers=auth, json={
            "url": "https://cdn.example/y.mp4", "handoff_id": bad_hid})
        assert r3.status_code == 200
        assert r3.json()["page_url"] is None

    assert calls[0]["page_url"] == PAGE
    assert calls[1]["page_url"] == explicit
    assert calls[2]["page_url"] is None
