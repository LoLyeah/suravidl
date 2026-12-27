"""v0.43.1 "the undo" — the downloaded yt-dlp copy can be removed again.

v0.43.0 gave packaged builds a second copy that shadows the bundled one
while it is newer. v0.43.1 makes that reversible by hand: a staged copy
is canceled, an active one hands back to the bundle on the next start,
and the tab says where the running copy comes from so the state is never
ambiguous. The bundle itself is never touched by any of this — the
downloaded copy is the only thing that ever lives or dies here.
"""
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from suravidl_engine import __version__
from suravidl_engine.api import create_app


def _future_version() -> str:
    """A staged version that always beats the installed yt-dlp.

    A fixed date is a time bomb: when CI's fresh install passed 2026.9.9,
    activate() correctly discarded the stage as stale and five tests went
    red (2026-10-24). One major ahead of whatever is installed cannot age.
    """
    try:
        from yt_dlp.version import __version__ as have
    except Exception:  # noqa: BLE001 - a bare runtime still gets a version
        have = "2026.1.1"
    return f"{int(str(have).split('.')[0]) + 1}.1.1"


FUTURE = _future_version()

ROOT = Path(__file__).parent.parent
ENGINE = ROOT / "src" / "suravidl_engine"
APPJS = (ENGINE / "web" / "app.js").read_text()
HTML = (ENGINE / "web" / "index.html").read_text()
AUTH = {"Authorization": "Bearer t"}


def _plant_shadow(base, version):
    """A copy as stage_update leaves it on disk (same shape as v0.43.0)."""
    sh = base / "ytdlp"
    pkg = sh / "yt_dlp"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("from .version import __version__\n")
    (pkg / "version.py").write_text(f'__version__ = "{version}"\n')
    di = sh / f"yt_dlp-{version}.dist-info"
    di.mkdir()
    (di / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: yt-dlp\nVersion: {version}\n")
    (sh / "staged.json").write_text(json.dumps({
        "version": version, "baseline": "2026.1.1", "app": __version__}))
    return sh


def _client(tmp_path):
    app = create_app(download_dir=tmp_path / "dl", auth_token="t",
                     db_path=tmp_path / "jobs.db")
    return TestClient(app)


# -- engine: the removal itself ----------------------------------------------

def test_remove_shadow_deletes_the_downloaded_copy(tmp_path):
    from suravidl_engine import ytdlp_update as yu

    sh = _plant_shadow(tmp_path, FUTURE)
    r = yu.remove_shadow(db_path=tmp_path / "jobs.db")
    assert r["ok"] is True and r["removed"] is True
    assert r["version"] == FUTURE
    assert not sh.exists()


def test_remove_shadow_with_nothing_downloaded_is_a_quiet_noop(tmp_path):
    from suravidl_engine import ytdlp_update as yu

    r = yu.remove_shadow(db_path=tmp_path / "jobs.db")
    assert r == {"ok": True, "removed": False, "pending": False,
                 "version": None}


def test_remove_shadow_also_cleans_stage_scratch(tmp_path):
    from suravidl_engine import ytdlp_update as yu

    _plant_shadow(tmp_path, FUTURE)
    (tmp_path / "ytdlp.old").mkdir()
    (tmp_path / "ytdlp.whl.part").write_bytes(b"half")
    (tmp_path / "ytdlp.stage.x").mkdir()
    yu.remove_shadow(db_path=tmp_path / "jobs.db")
    for leftover in ("ytdlp", "ytdlp.old", "ytdlp.whl.part", "ytdlp.stage.x"):
        assert not (tmp_path / leftover).exists(), leftover


def test_removing_an_active_copy_schedules_and_keeps_the_path_entry(tmp_path, monkeypatch):
    # an ACTIVE copy cannot be unlinked mid-run (v0.43.2): yt-dlp imports
    # extractors from its directory lazily, so the removal is scheduled —
    # a marker drops it at the next start instead
    from suravidl_engine import ytdlp_update as yu

    sh = _plant_shadow(tmp_path, FUTURE)
    monkeypatch.setattr(sys, "path", list(sys.path))
    assert yu.activate(db_path=tmp_path / "jobs.db") == FUTURE
    body = yu.remove_shadow(db_path=tmp_path / "jobs.db")
    assert body["pending"] is True and body["removed"] is False
    assert (sh / "remove-pending").exists()
    assert str(sh) in sys.path        # loaded modules still need it


def test_after_removal_the_bundle_takes_over(tmp_path, monkeypatch):
    from suravidl_engine import ytdlp_update as yu

    sh = _plant_shadow(tmp_path, FUTURE)
    monkeypatch.setattr(sys, "path", list(sys.path))
    assert yu.activate(db_path=tmp_path / "jobs.db") == FUTURE
    yu.remove_shadow(db_path=tmp_path / "jobs.db")
    assert sh.is_dir()                # still serving THIS session
    # what the next start sees: the marker honored, nothing on the path
    monkeypatch.setattr(sys, "path", [p for p in sys.path if p != str(sh)])
    assert yu.activate(db_path=tmp_path / "jobs.db") is None
    assert not sh.exists()


def test_active_source_names_the_running_copy(tmp_path, monkeypatch):
    from suravidl_engine import ytdlp_update as yu

    monkeypatch.setattr(sys, "path", list(sys.path))
    src = yu.active_source(db_path=tmp_path / "jobs.db")
    assert src in ("environment", "bundled")  # not frozen in the test venv
    _plant_shadow(tmp_path, FUTURE)
    assert yu.activate(db_path=tmp_path / "jobs.db") == FUTURE
    assert yu.active_source(db_path=tmp_path / "jobs.db") == "downloaded"


# -- api: /version says where the copy comes from; /ytdlp/remove deletes -----

def test_version_reports_the_source_and_the_stage(tmp_path):
    with _client(tmp_path) as c:
        v = c.get("/version", headers=AUTH).json()
        assert v["source"] in ("environment", "bundled")
        assert v["staged"] is None
        assert v["remove_pending"] is False
        _plant_shadow(tmp_path, FUTURE)
        v2 = c.get("/version", headers=AUTH).json()
        # on disk but not yet active: staged, and the source is unchanged
        assert v2["staged"] == FUTURE
        assert v2["source"] == v["source"]


def test_remove_endpoint_requires_auth(tmp_path):
    with _client(tmp_path) as c:
        r = c.post("/ytdlp/remove")
        assert r.status_code in (401, 403)


def test_remove_endpoint_cancels_a_stage(tmp_path):
    _plant_shadow(tmp_path, FUTURE)
    with _client(tmp_path) as c:
        r = c.post("/ytdlp/remove", headers=AUTH)
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True and body["removed"] is True
        assert body["version"] == FUTURE
        assert body["was_active"] is False
        assert not (tmp_path / "ytdlp").exists()
        assert c.get("/version", headers=AUTH).json()["staged"] is None


def test_remove_endpoint_takes_over_from_an_active_copy(tmp_path, monkeypatch):
    from suravidl_engine import ytdlp_update as yu

    _plant_shadow(tmp_path, FUTURE)
    monkeypatch.setattr(sys, "path", list(sys.path))
    assert yu.activate(db_path=tmp_path / "jobs.db") == FUTURE
    with _client(tmp_path) as c:
        v = c.get("/version", headers=AUTH).json()
        assert v["source"] == "downloaded"
        body = c.post("/ytdlp/remove", headers=AUTH).json()
        # active copy: scheduled, not unlinked (v0.43.2) — the next start
        # drops it before anything can import from it
        assert body["was_active"] is True
        assert body["pending"] is True and body["removed"] is False
        assert c.get("/version", headers=AUTH).json()["remove_pending"] is True
    sh = tmp_path / "ytdlp"
    monkeypatch.setattr(sys, "path", [p for p in sys.path if p != str(sh)])
    assert yu.activate(db_path=tmp_path / "jobs.db") is None
    assert not sh.exists()


# -- web: the tab carries the undo --------------------------------------------

def test_the_ytdlp_tab_has_a_remove_control_wired_to_the_endpoint():
    assert 'id="removeBtn"' in HTML
    assert 'id="ytdlpRemoveRow"' in HTML
    assert 'id="ytdlpSrc"' in HTML
    assert "Remove downloaded copy" in HTML
    assert "/ytdlp/remove" in APPJS
    # the confirm must say what actually happens — back to the bundle
    assert "bundled with the app" in APPJS


def test_the_remove_row_stays_hidden_until_something_is_downloaded():
    i = HTML.index('id="ytdlpRemoveRow"')
    seg = HTML[i:i + 300]
    assert "hidden" in seg[:200]


def test_the_versions_line_shows_where_the_copy_comes_from():
    assert 'id="ytdlpSrc"' in HTML
    for marker in ('"(downloaded)"', '"(bundled)"'):
        assert marker in APPJS


def test_the_rolling_card_keeps_ten_and_the_retired_stay_retired():
    """Ten entries max — v0.47.19's entry pushed out "The ghost"
    (0.47.9); earlier retirements stay retired. No half-entry
    may remain."""
    from suravidl_engine import whatsnew

    versions = [e["version"] for e in whatsnew.ENTRIES]
    titles = [e["title"] for e in whatsnew.ENTRIES]
    assert len(versions) == 10
    assert versions[0] == "0.51.1"
    # v0.51.1 retired the oldest: "The take" (0.49.13)
    assert "0.49.13" not in versions
    assert "The take" not in titles
    # v0.51.0 retired the oldest: "The handle" (0.49.12)
    assert "0.49.12" not in versions
    assert "The handle" not in titles
    # v0.50.4 retired the oldest: "The match" (0.49.11)
    assert "0.49.11" not in versions
    assert "The match" not in titles
    # v0.50.3 retired the oldest: "The soundtrack" (0.49.10)
    assert "0.49.10" not in versions
    assert "The soundtrack" not in titles
    # v0.50.2 retired the oldest: "The formality" (0.49.9)
    assert "0.49.9" not in versions
    assert "The formality" not in titles
    # v0.50.1 retired "The dead end" (0.49.8)
    assert "0.49.8" not in versions
    assert "The dead end" not in titles
    # v0.50.0 retired "The index" (0.49.7)
    assert "0.49.7" not in versions
    assert "The index" not in titles
    # v0.49.16 retired "The gate" (0.49.6)
    assert "0.49.6" not in versions
    assert "The gate" not in titles
    # v0.49.15 retired "The gap" (0.49.5) before it
    assert "0.49.5" not in versions
    assert "The gap" not in titles
    # v0.49.14 retired "The day" (0.49.4) before it
    assert "0.49.4" not in versions
    assert "The day" not in titles
    # v0.49.13 retired "The ellipsis" (0.49.3) before it
    assert "0.49.3" not in versions
    assert "The ellipsis" not in titles
    # v0.49.12 retired "The cue" (0.49.2) before it
    assert "0.49.2" not in versions
    assert "The cue" not in titles
    # v0.49.11 retired "The thumb" (0.49.1) before it
    assert "0.49.1" not in versions
    assert "The thumb" not in titles
    # v0.49.10 retired "The landing" (0.49.0) before it
    assert "0.49.0" not in versions
    assert "The landing" not in titles
    assert "0.47.20" not in versions
    assert "The layer" not in titles
    assert "0.47.19" not in versions
    assert "The witness" not in titles
    assert "0.47.18" not in versions
    assert "The twin" not in titles
    assert "0.47.17" not in versions
    assert "The hoist" not in titles
    assert "0.47.16" not in versions
    assert "The catch" not in titles
    assert "0.47.15" not in versions
    assert "The spare" not in titles
    assert "0.47.14" not in versions
    assert "The seal" not in titles
    assert "0.47.13" not in versions
    assert "The fetch" not in titles
    assert "0.47.12" not in versions
    assert "The whole" not in titles
    assert "0.47.11" not in versions
    assert "The sheet" not in titles
    assert "0.47.10" not in versions
    assert "The trim" not in titles
    assert "0.47.9" not in versions
    assert "The ghost" not in titles
    assert "0.47.8" not in versions
    assert "The path" not in titles
    assert "0.47.7" not in versions
    assert "The drawer" not in titles
    assert "0.47.6" not in versions
    assert "The clock" not in titles
    assert "0.47.5" not in versions
    assert "The carrier" not in titles
    assert "0.47.4" not in versions
    assert "The minutes" not in titles
    assert "0.41.0" not in versions
    assert "The courier" not in titles
    assert "0.41.1" not in versions
    assert "The delivery" not in titles
    assert "0.42.0" not in versions
    assert "The crossing" not in titles
    assert "0.42.1" not in versions
    assert "The glide" not in titles
    assert "0.43.0" not in versions
    assert "The refresh" not in titles
    assert "0.43.1" not in versions
    assert "The undo" not in titles
    assert "0.43.2" not in versions
    assert "The rake" not in titles
    assert "0.43.3" not in versions
    assert "The stitch" not in titles
    assert "0.43.4" not in versions
    assert "The level" not in titles
    assert "0.44.0" not in versions
    assert "The phrasebook" not in titles
    assert "0.45.3" not in versions
    assert "The summons" not in titles
    assert "0.45.4" not in versions
    assert "0.45.5" not in versions
    assert "0.45.6" not in versions
    assert "0.45.7" not in versions
    assert "0.45.8" not in versions
    assert "0.45.9" not in versions
    assert "The handoff" not in titles
    assert "0.45.10" not in versions
    assert "The ring" not in titles
    assert "0.45.11" not in versions
    assert "The strip" not in titles
    assert "0.45.12" not in versions
    assert "The merge" not in titles
    assert "0.45.13" not in versions
    assert "The hook" not in titles
    assert "0.45.14" not in versions
    assert "The oracle" not in titles
    assert "0.45.15" not in versions
    assert "The keeper" not in titles
    assert "0.45.16" not in versions
    assert "The proof" not in titles
    assert "0.45.17" not in versions
    assert "The audit" not in titles
    assert "0.45.18" not in versions
    assert "The fallback" not in titles
    assert "0.45.19" not in versions
    assert "The shadow" not in titles
    assert "0.45.20" not in versions
    assert "0.45.21" not in versions
    assert "The start" not in titles
    assert "0.45.22" not in versions
    assert "The watch" not in titles
    assert "0.45.23" not in versions
    assert "The wait" not in titles
    assert "0.45.24" not in versions
    assert "0.45.25" not in versions
    assert "The trace" not in titles
    assert "0.45.26" not in versions
    assert "The column" not in titles
    assert "0.45.27" not in versions
    assert "The silence" not in titles
    assert "0.45.28" not in versions
    assert "The captions" not in titles
    assert "0.45.29" not in versions
    assert "The note" not in titles
    assert "0.45.30" not in versions
    assert "The poster" not in titles
    assert "0.45.31" not in versions
    assert "The frames" not in titles
    assert "0.45.32" not in versions
    assert "The slideshow" not in titles
    assert "0.46.0" not in versions
    assert "The toolbox" not in titles
    assert "0.46.1" not in versions
    assert "The recorder" not in titles
    assert "0.46.2" not in versions
    assert "The follower" not in titles
    assert "0.46.4" not in versions
    assert "The comeback" not in titles
    assert "0.46.5" not in versions
    assert "The desk" not in titles
    assert "0.46.6" not in versions
    assert "The flare" not in titles
    assert "0.46.7" not in versions
    assert "The brief" not in titles
    assert "0.46.8" not in versions
    assert "The guide" not in titles
    assert "0.46.9" not in versions
    assert "The cut" not in titles
    assert "0.46.10" not in versions
    assert "0.46.11" not in versions
    assert "The solder" not in titles
    assert "0.46.12" not in versions
    assert "The walk" not in titles
    assert "0.46.13" not in versions
    assert "The still" not in titles
    assert "0.46.14" not in versions
    assert "The round" not in titles
    assert "0.46.15" not in versions
    assert "The settle" not in titles
    assert "0.46.16" not in versions
    assert "The pickup" not in titles
    assert "0.46.17" not in versions
    assert "The namesake" not in titles
    assert "0.46.18" not in versions
    assert "The nickname" not in titles
    assert "0.46.19" not in versions
    assert "The knock" not in titles
    assert "0.47.0" not in versions
    assert "The veil" not in titles
    assert "0.47.1" not in versions
    assert "The pocket" not in titles
    assert "0.47.2" not in versions
    assert "The masquerade" not in titles
    assert "0.47.3" not in versions
    assert "The legend" not in titles
    assert "The reach" not in titles
    assert "The sound" not in titles
    assert "The cover" not in titles
    assert "The disguise" not in titles
    assert "The answers" not in titles
    assert "0.45.2" not in versions
    assert "The measure" not in titles
    assert "0.45.1" not in versions
    assert "The pane" not in titles
    assert "0.45.0" not in versions
    assert "The ledger" not in titles
    assert "0.40.11" not in versions
    assert "The shelf" not in titles
    assert "0.40.9" not in versions and "The front door" not in titles
    assert "0.40.8" not in versions and "0.40.7" not in versions
