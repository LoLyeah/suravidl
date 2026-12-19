"""The ffmpeg row's "Check now": ask upstream, say what this app can install.

Upstream builds are pinned by sha256 in tools.TOOLS, so the engine may only
fetch the version this release was taught to verify. The check reports both
facts separately: whether a newer build exists upstream, and whether the
pinned build is newer than the copy on disk (then the Download button becomes
Update and the normal verified path replaces it).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from suravidl_engine import tools

ROOT = Path(__file__).resolve().parents[1]

AUTH = {"Authorization": "Bearer t"}


class _FakeResp:
    def __init__(self, url: str):
        self._url = url

    def geturl(self) -> str:
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _web(name: str) -> str:
    return (ROOT / "src" / "suravidl_engine" / "web" / name).read_text(encoding="utf-8")


def _app(tmp_path):
    import suravidl_engine.api as api

    return api.create_app(download_dir=tmp_path / "dl", auth_token="t",
                          db_path=tmp_path / "jobs.db")


def _installed(tmp_path, monkeypatch, version: str) -> None:
    monkeypatch.setenv("SURAVIDL_TOOLS_DIR", str(tmp_path / "tools"))
    (tmp_path / "tools").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tools" / "ffmpeg").write_bytes(b"x")
    (tmp_path / "tools" / "ffmpeg.version").write_text(version + "\n", encoding="utf-8")


def test_version_tags_compare_numerically():
    assert tools._vcmp("b6.1.1", "b6.0") == 1
    assert tools._vcmp("b6.1.1", "b6.1") == 1
    assert tools._vcmp("b6.1.1", "b6.1.1") == 0
    assert tools._vcmp("b6.1.10", "b6.1.2") == 1
    assert tools._vcmp("", "b6.1.1") == 0
    assert tools._vcmp("nightly", "b6.1.1") == 0


def test_latest_tag_comes_from_the_release_redirect(monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout=0):
        seen["url"] = req.full_url
        return _FakeResp("https://github.com/eugeneware/ffmpeg-static/releases/tag/b6.2")

    monkeypatch.setattr(tools.urllib.request, "urlopen", fake_urlopen)
    assert tools.latest_upstream_tag() == "b6.2"
    assert seen["url"] == tools.LATEST


def test_latest_tag_without_a_redirect_is_an_error(monkeypatch):
    monkeypatch.setattr(tools.urllib.request, "urlopen",
                        lambda req, timeout=0: _FakeResp("https://github.com/other"))
    with pytest.raises(ValueError):
        tools.latest_upstream_tag()


def test_up_to_date_when_upstream_matches_the_installed_build(tmp_path, monkeypatch):
    _installed(tmp_path, monkeypatch, tools.VERSION)
    monkeypatch.setattr(tools, "latest_upstream_tag", lambda: tools.VERSION)
    res = tools.check_update()
    assert res["installed"] is True
    assert res["latest"] == tools.VERSION
    assert res["update_available"] is False
    assert res["can_install"] is False
    assert res["error"] is None


def test_a_pinned_build_newer_than_the_copy_is_installable(tmp_path, monkeypatch):
    _installed(tmp_path, monkeypatch, "b6.0")
    monkeypatch.setattr(tools, "latest_upstream_tag", lambda: tools.VERSION)
    res = tools.check_update()
    assert res["update_available"] is True
    assert res["can_install"] is True
    assert res["pinned"] == tools.VERSION


def test_an_upstream_build_newer_than_the_pin_is_reported_but_not_fetched(tmp_path, monkeypatch):
    _installed(tmp_path, monkeypatch, tools.VERSION)
    monkeypatch.setattr(tools, "latest_upstream_tag", lambda: "b7.0")
    res = tools.check_update()
    assert res["latest"] == "b7.0"
    assert res["update_available"] is True
    assert res["can_install"] is False, "only builds with pinned sha256 may be fetched"


def test_a_failed_lookup_is_an_error_not_a_guess(tmp_path, monkeypatch):
    _installed(tmp_path, monkeypatch, tools.VERSION)

    def boom():
        raise OSError("offline")

    monkeypatch.setattr(tools, "latest_upstream_tag", boom)
    res = tools.check_update()
    assert res["latest"] is None
    assert res["update_available"] is False
    assert "offline" in res["error"]


def test_the_endpoint_answers_with_the_check(tmp_path, monkeypatch):
    _installed(tmp_path, monkeypatch, tools.VERSION)
    monkeypatch.setattr(tools, "latest_upstream_tag", lambda: tools.VERSION)
    c = TestClient(_app(tmp_path))
    r = c.get("/tools/ffmpeg/check", headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["update_available"] is False
    assert body["pinned"] == tools.VERSION


def test_the_row_has_its_check_button_and_note():
    html = _web("index.html")
    assert 'id="ffCheck"' in html
    assert 'id="ffNote"' in html
    row = html[html.index('id="ffmpegField"'):]
    assert row.index('id="ffCheck"') < row.index('id="ffRemove"') < row.index('id="ffGet"')


def test_the_button_wires_to_the_check_endpoint_and_both_languages():
    app = _web("app.js")
    assert 'api("/tools/ffmpeg/check")' in app
    assert "function renderFfmpegCheck(" in app
    assert 't("update available: {version}", { version: r.pinned })' in app
    assert 't("Update ({size})", { size: "~25 MB" })' in app
    m = re.search(r"const STRINGS = \{ en: \{\}, id: \{(.*?)\n\} \};", app, re.S)
    assert m, "STRINGS block shape changed"
    d = json.loads("{" + m.group(1) + "}")
    for key in ("update available: {version}", "Update ({size})",
                "newer build available: {version} — it comes with a suravidl update",
                "Check now", "up to date", "could not check"):
        assert key in d, key
    for k in ("update available: {version}", "Update ({size})",
              "newer build available: {version} — it comes with a suravidl update"):
        assert set(re.findall(r"\{[^}]*\}", k)) == set(re.findall(r"\{[^}]*\}", d[k]))
