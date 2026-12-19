"""v0.50.3 — the yt-dlp tab can't report a version the app isn't running.

Field report (2026-12-19): a Windows install that had been upgraded in place
from 0.50.1 to 0.50.2 showed "Installed: 2026.10.26 (bundled)" and the
header "yt-dlp 2026.10.26", while tapping "Update yt-dlp" answered
"already latest (2026.12.12)". Both were true from their own source:
Inno Setup overwrote the files the new version ships but left the old
_internal/yt_dlp-2026.10.26.dist-info beside the new 2026.12.12 one, and
importlib.metadata returned the stale folder while yt_dlp/version.py
(the code actually running) already said 2026.12.12.

Fixes pinned here:
- the frozen build ships `bundled_ytdlp.txt`, written by suravidl.spec from
  the build environment's metadata, and bundled_version() trusts it first;
- without a stamp, duplicate yt-dlp distributions resolve to the NEWEST;
- the Windows installer wipes `{app}\\_internal` before copying on upgrade;
- `[hidden]` wins over author display rules (the remove row is a
  `.field.row` with display:flex and was visible with `hidden` set).
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = (ROOT / "suravidl.spec").read_text(encoding="utf-8")
ISS = (ROOT / "packaging" / "windows" / "suravidl.iss").read_text(encoding="utf-8")
CSS = (ROOT / "src" / "suravidl_engine" / "web" / "style.css").read_text(encoding="utf-8")


class _Dist:
    def __init__(self, name, version):
        self.metadata = {"Name": name}
        self.version = version


def test_bundled_version_prefers_the_build_stamp(tmp_path, monkeypatch):
    from suravidl_engine import ytdlp_update as yu

    (tmp_path / "bundled_ytdlp.txt").write_text("2026.12.12\n", encoding="utf-8")
    monkeypatch.setattr(yu, "__file__", str(tmp_path / "ytdlp_update.py"))

    import importlib.metadata as md

    def _boom(*a, **k):
        raise AssertionError("metadata must not be consulted when the stamp is there")

    monkeypatch.setattr(md, "distributions", _boom)
    monkeypatch.setattr(md, "version", _boom)
    assert yu.bundled_version() == "2026.12.12"


def test_bundled_version_without_stamp_takes_the_newest_of_duplicates(tmp_path, monkeypatch):
    from suravidl_engine import ytdlp_update as yu

    monkeypatch.setattr(yu, "__file__", str(tmp_path / "ytdlp_update.py"))
    import importlib.metadata as md

    dists = [_Dist("yt-dlp", "2026.10.26"), _Dist("fastapi", "0.168.3"),
             _Dist("yt_dlp", "2026.12.12"), _Dist("suravidl-engine", "0.50.2")]
    monkeypatch.setattr(md, "distributions", lambda *a, **k: iter(dists))
    assert yu.bundled_version() == "2026.12.12", (
        "the stale leftover dist-info must never outrank the newer one")


def test_bundled_version_still_falls_back_to_metadata_version(tmp_path, monkeypatch):
    from suravidl_engine import ytdlp_update as yu

    monkeypatch.setattr(yu, "__file__", str(tmp_path / "ytdlp_update.py"))
    import importlib.metadata as md

    monkeypatch.setattr(md, "distributions", lambda *a, **k: iter([]))
    monkeypatch.setattr(md, "version", lambda name: "2026.12.12")
    assert yu.bundled_version() == "2026.12.12"


def test_spec_ships_the_bundled_yt_dlp_version_stamp():
    assert "bundled_ytdlp.txt" in SPEC
    assert 'version as _dist_version' in SPEC
    assert '"suravidl_engine"' in SPEC
    assert "_ytdlp_stamp" in SPEC
    # the stamp must actually reach Analysis.datas
    assert re.search(r"_ytdlp_meta\s*\n?\s*\+\s*_ytdlp_stamp", SPEC)


def test_windows_installer_wipes_the_old_internal_tree_on_upgrade():
    section = ISS[ISS.index("[InstallDelete]"):]
    assert re.search(r'Type:\s*filesandordirs;\s*Name:\s*"\{app\}\\_internal"', section)


def test_hidden_attribute_beats_author_display_rules():
    assert re.search(r"\[hidden\]\s*\{\s*display:\s*none\s*!important;\s*\}", CSS)


def test_the_remove_row_is_hidden_when_there_is_no_downloaded_copy():
    html = (ROOT / "src" / "suravidl_engine" / "web" / "index.html").read_text()
    assert re.search(r'<div class="field row" id="ytdlpRemoveRow" hidden>', html)
