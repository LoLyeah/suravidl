"""Tail-byte guard before pinning a `.part` during stale-link page rescue."""
from __future__ import annotations

import http.server
import threading
from pathlib import Path

import pytest

from suravidl_engine import jobs as jobs_mod
from suravidl_engine.jobs import JobManager, _tail_matches

FIXTURES = Path(__file__).parent / "fixtures"
MEDIA_BYTES = (FIXTURES / "tiny.mp4").read_bytes()
# Same length as MEDIA_BYTES, with distinct bytes throughout.
OTHER_BYTES = bytes(b ^ 0x5A for b in MEDIA_BYTES)


class _TailServerHandler(http.server.BaseHTTPRequestHandler):
    requests: list[tuple[str, str | None]] = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        rng = self.headers.get("Range")
        type(self).requests.append((path, rng))

        if path == "/expired.mp4":
            self.send_response(403)
            self.end_headers()
            return

        if path in ("/page.html", "/page_other.html", "/page_200.html"):
            target_media = {
                "/page.html": "/media.mp4",
                "/page_other.html": "/other.mp4",
                "/page_200.html": "/no_range.mp4",
            }[path]
            body = (
                f"<html><head><title>PageTake</title></head>"
                f"<body><video src=\"{target_media}\"></video></body></html>"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        media_routes = {
            "/media.mp4": (MEDIA_BYTES, True),
            "/other.mp4": (OTHER_BYTES, True),
            "/no_range.mp4": (MEDIA_BYTES, False),
        }
        if path not in media_routes:
            self.send_response(404)
            self.end_headers()
            return

        data, allow_range = media_routes[path]
        if allow_range and rng and rng.startswith("bytes="):
            spec = rng[6:].split(",", 1)[0]
            s, e = spec.split("-", 1)
            start = int(s) if s else 0
            end = int(e) if e else len(data) - 1
            end = min(end, len(data) - 1)
            chunk = data[start:end + 1]
            self.send_response(206)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
            self.send_header("Content-Length", str(len(chunk)))
            self.end_headers()
            self.wfile.write(chunk)
            return

        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture()
def media_server():
    _TailServerHandler.requests = []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _TailServerHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", _TailServerHandler.requests
    srv.shutdown()


def _mgr(tmp_path: Path) -> JobManager:
    out = tmp_path / "dl"
    out.mkdir(exist_ok=True)
    mgr = JobManager(download_dir=out, db_path=tmp_path / "jobs.db")
    mgr._enqueue = lambda *a, **k: None
    return mgr


def test_matching_partial_tail_pins_outtmpl_and_continues_from_page(
    tmp_path, monkeypatch, media_server
):
    base, requests = media_server
    mgr = _mgr(tmp_path)
    target = tmp_path / "dl" / "Stale [old1].mp4"
    part = tmp_path / "dl" / "Stale [old1].mp4.part"
    part.write_bytes(MEDIA_BYTES[:20_000])

    seen_calls: list[tuple[bool, str | None]] = []
    real_extract = jobs_mod.extract_info

    def spy_extract(opts, url, **kw):
        seen_calls.append((bool(kw.get("download")), opts.get("outtmpl")))
        return real_extract(opts, url, **kw)

    monkeypatch.setattr(jobs_mod, "extract_info", spy_extract)

    job = mgr.create(
        f"{base}/expired.mp4",
        page_url=f"{base}/page.html",
        partials=[str(target)],
    )
    mgr._execute(mgr._jobs[job["id"]], None, None)

    done = mgr.get(job["id"])
    assert done["status"] == "completed"
    assert "continued from the page" in (done["note"] or "")
    assert not part.exists()
    assert target.read_bytes() == MEDIA_BYTES

    # Phase 1 resolved without downloading, probe asked Range on /media.mp4,
    # and Phase 3 received the pinned outtmpl.
    page_dl_calls = [out for dl, out in seen_calls if dl]
    assert page_dl_calls[-1] == str(tmp_path / "dl" / "Stale [old1].%(ext)s")
    assert any(p == "/media.mp4" and r == "bytes=19744-19999" for p, r in requests)


def test_same_length_different_bytes_does_not_pin_and_keeps_partial(
    tmp_path, monkeypatch, media_server
):
    base, requests = media_server
    mgr = _mgr(tmp_path)
    target = tmp_path / "dl" / "Stale [old2].mp4"
    part = tmp_path / "dl" / "Stale [old2].mp4.part"
    part.write_bytes(MEDIA_BYTES[:20_000])

    seen_dl_outtmpl: list[str | None] = []
    real_extract = jobs_mod.extract_info

    def spy_extract(opts, url, **kw):
        if kw.get("download") and url == f"{base}/page_other.html":
            seen_dl_outtmpl.append(opts.get("outtmpl"))
        return real_extract(opts, url, **kw)

    monkeypatch.setattr(jobs_mod, "extract_info", spy_extract)

    job = mgr.create(
        f"{base}/expired.mp4",
        page_url=f"{base}/page_other.html",
        partials=[str(target)],
    )
    mgr._execute(mgr._jobs[job["id"]], None, None)

    done = mgr.get(job["id"])
    assert done["status"] == "completed"
    assert "fetched it again from the page" in (done["note"] or "")
    assert "continued from the page" not in (done["note"] or "")
    assert seen_dl_outtmpl == [str(tmp_path / "dl" / "%(title).100B [%(id)s].%(ext)s")]
    # Partial was left untouched and the row still owns it.
    assert part.is_file()
    assert part.read_bytes() == MEDIA_BYTES[:20_000]
    assert str(target) in (mgr._jobs[job["id"]].get("partials") or [])
    assert part in mgr._job_file_targets(mgr._jobs[job["id"]])
    assert any(p == "/other.mp4" and r == "bytes=19744-19999" for p, r in requests)


def test_server_200_on_range_request_does_not_pin(
    tmp_path, monkeypatch, media_server
):
    base, requests = media_server
    mgr = _mgr(tmp_path)
    target = tmp_path / "dl" / "Stale [old3].mp4"
    part = tmp_path / "dl" / "Stale [old3].mp4.part"
    part.write_bytes(MEDIA_BYTES[:20_000])

    seen_dl_outtmpl: list[str | None] = []
    real_extract = jobs_mod.extract_info

    def spy_extract(opts, url, **kw):
        if kw.get("download") and url == f"{base}/page_200.html":
            seen_dl_outtmpl.append(opts.get("outtmpl"))
        return real_extract(opts, url, **kw)

    monkeypatch.setattr(jobs_mod, "extract_info", spy_extract)

    job = mgr.create(
        f"{base}/expired.mp4",
        page_url=f"{base}/page_200.html",
        partials=[str(target)],
    )
    mgr._execute(mgr._jobs[job["id"]], None, None)

    done = mgr.get(job["id"])
    assert done["status"] == "completed"
    assert "fetched it again from the page" in (done["note"] or "")
    assert seen_dl_outtmpl == [str(tmp_path / "dl" / "%(title).100B [%(id)s].%(ext)s")]
    assert any(p == "/no_range.mp4" and r == "bytes=19744-19999" for p, r in requests)


@pytest.mark.parametrize(
    "probe_payload",
    [
        {"_type": "playlist", "entries": [{"url": "{base}/media.mp4", "ext": "mp4"}]},
        {"entries": [{"url": "{base}/media.mp4", "ext": "mp4"}]},
        {
            "requested_formats": [{"url": "{base}/media.mp4", "ext": "mp4"}],
            "url": "{base}/media.mp4",
            "ext": "mp4",
        },
        {"format_id": "137+140", "url": "{base}/media.mp4", "ext": "mp4"},
        {"url": "{base}/master.m3u8?token=sig", "ext": "mp4"},
        {"url": "{base}/dash/stream.mpd", "ext": "mp4"},
        {"url": "{base}/api/manifest?id=1", "ext": "mp4"},
        {"url": "{base}/media.mp4", "ext": "webm"},
        {"url": "ftp://cdn.example/media.mp4", "ext": "mp4"},
    ],
)
def test_ineligible_phase1_info_skips_probe_and_does_not_pin(
    tmp_path, monkeypatch, media_server, probe_payload
):
    base, requests = media_server
    mgr = _mgr(tmp_path)
    target = tmp_path / "dl" / "Take [x].mp4"
    (tmp_path / "dl" / "Take [x].mp4.part").write_bytes(MEDIA_BYTES[:1024])
    made = tmp_path / "dl" / "Fresh [x].mp4"
    made.write_bytes(b"fresh")

    def _fill(obj):
        if isinstance(obj, str):
            return obj.format(base=base)
        if isinstance(obj, list):
            return [_fill(x) for x in obj]
        if isinstance(obj, dict):
            return {k: _fill(v) for k, v in obj.items()}
        return obj

    filled_probe = _fill(probe_payload)
    seen_dl_outtmpl: list[str | None] = []
    page_url = f"{base}/page.html"

    def fake_extract(opts, url, **kw):
        if url == page_url:
            if not kw.get("download"):
                return filled_probe
            seen_dl_outtmpl.append(opts.get("outtmpl"))
            return {"requested_downloads": [{"filepath": str(made)}], "title": "Fresh"}
        raise RuntimeError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)
    requests.clear()

    job = mgr.create(f"{base}/expired.mp4", page_url=page_url, partials=[str(target)])
    mgr._execute(mgr._jobs[job["id"]], None, None)

    assert seen_dl_outtmpl == [str(tmp_path / "dl" / "%(title).100B [%(id)s].%(ext)s")]
    assert requests == []
    assert "fetched it again from the page" in (mgr.get(job["id"])["note"] or "")


def test_tail_matches_unit_cases(tmp_path, monkeypatch, media_server):
    base, requests = media_server
    url = f"{base}/media.mp4"

    # Fewer than 64 bytes -> False without issuing any network request.
    short = tmp_path / "short.mp4.part"
    short.write_bytes(MEDIA_BYTES[:63])
    requests.clear()
    assert _tail_matches(short, url, {"quiet": True}) is False
    assert requests == []

    # Exact 64 bytes match -> True.
    exact64 = tmp_path / "exact64.mp4.part"
    exact64.write_bytes(MEDIA_BYTES[:64])
    assert _tail_matches(exact64, url, {"quiet": True}) is True
    assert requests[-1] == ("/media.mp4", "bytes=0-63")

    # Exact tail match (> 256 bytes requests only last 256 bytes) -> True.
    prefix = tmp_path / "prefix.mp4.part"
    prefix.write_bytes(MEDIA_BYTES[:2048])
    assert _tail_matches(prefix, url, {"quiet": True}) is True
    assert requests[-1] == ("/media.mp4", "bytes=1792-2047")

    # Exception inside urlopen -> False.
    class BoomYDL:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def urlopen(self, req):
            raise RuntimeError("network reset")

    monkeypatch.setattr(jobs_mod.yt_dlp, "YoutubeDL", BoomYDL)
    assert _tail_matches(prefix, url, {}) is False


def test_phase1_failure_leaves_job_on_unpinned_download_path(
    tmp_path, monkeypatch, media_server
):
    base, _ = media_server
    mgr = _mgr(tmp_path)
    target = tmp_path / "dl" / "Take [err].mp4"
    (tmp_path / "dl" / "Take [err].mp4.part").write_bytes(MEDIA_BYTES[:1024])
    made = tmp_path / "dl" / "Fallback [err].mp4"
    made.write_bytes(b"ok")
    seen_dl_outtmpl: list[str | None] = []
    page_url = f"{base}/page.html"

    def fake_extract(opts, url, **kw):
        if url == page_url:
            if not kw.get("download"):
                raise RuntimeError("phase-1 probe failed")
            seen_dl_outtmpl.append(opts.get("outtmpl"))
            return {"requested_downloads": [{"filepath": str(made)}], "title": "Fallback"}
        raise RuntimeError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)
    job = mgr.create(f"{base}/expired.mp4", page_url=page_url, partials=[str(target)])
    mgr._execute(mgr._jobs[job["id"]], None, None)

    done = mgr.get(job["id"])
    assert done["status"] == "completed"
    assert seen_dl_outtmpl == [str(tmp_path / "dl" / "%(title).100B [%(id)s].%(ext)s")]
    assert "fetched it again from the page" in (done["note"] or "")


def test_no_partial_skips_phase1_and_f_suffix_is_stripped_on_pin(
    tmp_path, monkeypatch
):
    mgr = _mgr(tmp_path)
    calls: list[bool] = []
    made = tmp_path / "dl" / "100% Real.mp4"
    made.write_bytes(b"ok")

    def fake_extract(opts, url, **kw):
        calls.append(bool(kw.get("download")))
        if not kw.get("download"):
            return {"url": "https://cdn.example/stream.mp4", "ext": "mp4"}
        return {"requested_downloads": [{"filepath": str(made)}], "outtmpl_seen": opts.get("outtmpl")}

    monkeypatch.setattr(jobs_mod, "extract_info", fake_extract)
    monkeypatch.setattr(jobs_mod, "_tail_matches", lambda *a: True)

    # Without a .part, phase 1 (download=False) is skipped entirely.
    no_part_job = {"id": "j0", "url": "https://cdn.example/v.mp4",
                   "page_url": "https://site.example/p", "filepath": str(made)}
    mgr._extract_expired_through_page(
        no_part_job, {"outtmpl": "orig.%(ext)s"}, RuntimeError("HTTP Error 403"))
    assert calls == [True]

    # With a `.f137.mp4.part` and `%` in the stem, `.f137` is stripped and `%` escaped.
    calls.clear()
    f_target = tmp_path / "dl" / "100% Real.f137.mp4"
    (tmp_path / "dl" / "100% Real.f137.mp4.part").write_bytes(b"x" * 128)
    f_job = {"id": "j1", "url": "https://cdn.example/v.mp4",
             "page_url": "https://site.example/p", "filepath": str(f_target)}
    res = mgr._extract_expired_through_page(
        f_job, {"outtmpl": "orig.%(ext)s"}, RuntimeError("HTTP Error 403"))
    assert calls == [False, True]
    assert res["outtmpl_seen"] == str(tmp_path / "dl" / "100%% Real.%(ext)s")
