"""Regression tests for startup performance changes (Changes 0–7)."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from suravidl_engine import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_boot_trace_noop_write_and_error_safe(tmp_path):
    env = dict(os.environ)
    env.pop("SURAVIDL_BOOT_TRACE", None)
    env["PYTHONPATH"] = str(ROOT / "src")
    res = subprocess.run(
        [sys.executable, "-c",
         "from suravidl_engine.boot_trace import mark; mark('noop')"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert res.returncode == 0

    trace = tmp_path / "boot.log"
    env["SURAVIDL_BOOT_TRACE"] = str(trace)
    res2 = subprocess.run(
        [sys.executable, "-c",
         "from suravidl_engine.boot_trace import mark; mark('a'); mark('b')"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert res2.returncode == 0
    lines = trace.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2 and lines[0].endswith(" a") and lines[1].endswith(" b")

    # Unwritable path (directory) must never raise.
    env["SURAVIDL_BOOT_TRACE"] = str(tmp_path)
    res3 = subprocess.run(
        [sys.executable, "-c",
         "from suravidl_engine.boot_trace import mark; mark('ignored')"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert res3.returncode == 0


def test_boot_endpoints_do_not_import_yt_dlp_or_curl_cffi(tmp_path):
    code = f"""
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from suravidl_engine.api import create_app

dl = Path({str(tmp_path / 'dl')!r})
db = Path({str(tmp_path / 'jobs.db')!r})
app = create_app(download_dir=dl, auth_token="tok", db_path=db)
with TestClient(app) as c:
    h = {{"Authorization": "Bearer tok"}}
    assert c.get("/").status_code == 200
    v = c.get("/version", headers=h)
    assert v.status_code == 200 and v.json()["yt_dlp"]
    assert c.get("/jobs", headers=h).status_code == 200
    assert c.get("/settings", headers=h).status_code == 200

assert "yt_dlp" not in sys.modules, "yt_dlp imported during boot"
assert "curl_cffi" not in sys.modules, "curl_cffi imported during boot"
print("LAZY_OK")
"""
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    res = subprocess.run(
        [sys.executable, "-c", code],
        env=env, capture_output=True, text=True, timeout=60,
    )
    assert res.returncode == 0, res.stderr + res.stdout
    assert "LAZY_OK" in res.stdout


def test_settings_boot_load_with_impersonate_skips_curl_cffi_import(tmp_path):
    sp = tmp_path / "settings.json"
    sp.write_text(json.dumps({"impersonate": "chrome", "raw_args": ""}),
                  encoding="utf-8")
    code = f"""
import sys
from suravidl_engine.settings import Settings
s = Settings({str(sp)!r})
assert s.get()["raw_args"] == ""
assert "yt_dlp" not in sys.modules
assert "curl_cffi" not in sys.modules
print("SETTINGS_LAZY_OK")
"""
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    res = subprocess.run(
        [sys.executable, "-c", code],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert res.returncode == 0, res.stderr + res.stdout
    assert "SETTINGS_LAZY_OK" in res.stdout


def test_versioned_assets_and_fonts_cache_immutable_and_cfg_has_version(tmp_path):
    from suravidl_engine.api import create_app

    app = create_app(download_dir=tmp_path / "dl", auth_token="tok")
    with TestClient(app) as c:
        r_idx = c.get("/")
        assert r_idx.status_code == 200
        assert f'"version": "{__version__}"' in r_idx.text

        r_ver = c.get(f"/static/style.css?v={__version__}")
        assert r_ver.status_code == 200
        assert r_ver.headers.get("cache-control") == (
            "public, max-age=31536000, immutable")

        r_unver = c.get("/static/style.css")
        assert r_unver.status_code == 200
        assert r_unver.headers.get("cache-control") == "no-store"

        r_font = c.get("/static/fonts/archivo-var.woff2")
        assert r_font.status_code == 200
        assert r_font.headers.get("cache-control") == (
            "public, max-age=31536000, immutable")


def test_trust_fingerprint_skips_redundant_rebuild(tmp_path, monkeypatch):
    import certifi
    from suravidl_engine import trust

    orig_where = certifi.where
    monkeypatch.setattr(certifi, "where", orig_where)
    for var in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        # delenv() on an absent var records nothing, so the direct os.environ
        # write inside install() would leak; setitem() records NOTSET instead.
        monkeypatch.setitem(os.environ, var, os.environ.get(var, ""))
    monkeypatch.setenv("SURAVIDL_HOME", str(tmp_path))
    monkeypatch.delenv("SURAVIDL_CA_BUNDLE", raising=False)
    monkeypatch.setattr(trust, "_INSTALL_CACHE", {})
    base = tmp_path / "base.pem"
    base.write_text("-----BEGIN CERTIFICATE-----\nAAA=\n-----END CERTIFICATE-----\n")
    monkeypatch.setattr(trust, "_certifi_path", lambda: base)
    monkeypatch.setattr(trust, "system_bundles", lambda: [])

    dest1 = trust.install()
    mtime1 = dest1.stat().st_mtime_ns
    calls = []
    orig = trust._pem_blocks
    monkeypatch.setattr(trust, "_pem_blocks", lambda p: (calls.append(p), orig(p))[1])

    dest2 = trust.install()
    assert dest2 == dest1
    assert calls == []
    assert dest2.stat().st_mtime_ns == mtime1

    # Adding an extra CA invalidates the fingerprint and forces rebuild.
    ext = trust.extra_path()
    ext.write_text("-----BEGIN CERTIFICATE-----\nBBB=\n-----END CERTIFICATE-----\n")
    trust.install()
    assert len(calls) >= 1
    assert "BBB=" in dest1.read_text(encoding="utf-8")


def test_job_store_defers_stat_and_gates_cookie_scrub(tmp_path, monkeypatch):
    from suravidl_engine import job_store, jobs

    db = tmp_path / "jobs.db"
    dl = tmp_path / "dl"
    dl.mkdir()
    f = dl / "done.mp4"
    f.write_bytes(b"12345678")

    mgr = jobs.JobManager(download_dir=dl, db_path=db)
    con = sqlite3.connect(db)
    con.execute(
        "INSERT INTO jobs (id, url, status, filepath, download_dir, created_at) "
        "VALUES ('j1', 'http://example.invalid/v', 'completed', ?, ?, '2026-01-01')",
        (str(f), str(dl)),
    )
    con.commit()
    con.close()

    stats = []
    scrubs = []
    orig_stat = job_store._stat_size
    orig_scrub = job_store.scrub_persisted_cookies
    monkeypatch.setattr(jobs, "_stat_size", lambda j: (stats.append(j["id"]), orig_stat(j))[1])
    monkeypatch.setattr(job_store, "scrub_persisted_cookies",
                        lambda c: (scrubs.append(1), orig_scrub(c))[1])

    mgr2 = jobs.JobManager(download_dir=dl, db_path=db)
    assert stats == []
    assert scrubs == []
    assert mgr2.get("j1")["size_bytes"] == 8
    assert mgr2.list()[0]["size_bytes"] == 8


def test_desktop_shell_theme_splash_glass_and_badge(tmp_path, monkeypatch):
    from suravidl_engine import desktop_shell as ds

    sp = tmp_path / "settings.json"
    sp.write_text(json.dumps({"theme": "light"}), encoding="utf-8")
    assert ds._read_boot_theme(tmp_path / "jobs.db") == "light"
    assert "#e7e4de" in ds._splash_html("light")
    assert "#0f1216" in ds._splash_html("dark")
    assert "#000000" in ds._splash_html("amoled")

    # _badge_watch sleeps before its first poll.
    class _Stop(Exception):
        pass

    events = []

    def _sleep(s):
        events.append(("sleep", s))
        raise _Stop()

    monkeypatch.setattr(ds.time, "sleep", _sleep)
    monkeypatch.setattr(ds, "_badge_once", lambda *a: events.append(("poll",)))
    try:
        ds._badge_watch(None, "http://127.0.0.1:8787/", "tok")
    except _Stop:
        pass
    assert events == [("sleep", ds._BADGE_EVERY)]


def test_spec_and_release_yml_onedir_and_trim():
    spec = (ROOT / "suravidl.spec").read_text(encoding="utf-8")
    yml = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "suravidl_engine.boot_trace" in spec
    assert 'BUNDLE(\n        coll,' in spec
    assert 'name="suravidl-onedir"' in spec
    assert "watchfiles" in spec and "httptools" in spec and "uvloop" in spec
    assert "upx=False" in spec
    assert "binary: suravidl.app/Contents/MacOS/suravidl" in yml
    assert "pip install . pyinstaller pywebview" in yml


def test_splash_error_escapes_and_fresh_update_cache_contract():
    from suravidl_engine import desktop_shell as ds

    err = ds._splash_html("dark", note="the engine could not start: <boom>")
    assert "the engine could not start:" in err
    assert "<boom>" not in err and "&lt;boom&gt;" in err

    app = (ROOT / "src" / "suravidl_engine" / "web" / "app.js").read_text(
        encoding="utf-8")
    check = app.split("async function checkAppUpdate(force, fresh)")[1][:700]
    assert "!prev.available" in check, \
        "skip the check only when the cached answer was 'up to date'"
    assert "if (!force && !fresh)" in check, \
        "the boot check revalidates; the cache only guards other callers"
    assert "setTimeout(() => checkAppUpdate(false, true), 3500);" in app, \
        "startup must ask the server, not trust a six-hour-old answer"
    assert "UPD_STATE = { current: CFG.version" in check
    assert "renderUpdateRow();" in check
