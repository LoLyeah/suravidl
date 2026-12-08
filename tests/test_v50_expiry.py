"""An expired link is not the end of the download (v0.50.1).

A signed CDN address lasts minutes. The job remembers its page (v0.50.1), so
when the address answers 403/410 the worker extracts from the page inside the
active `_execute` cookie session, returning the info dict to the normal
completion pipeline. Once, never a loop.
"""
from __future__ import annotations

from contextlib import contextmanager
import http.server
import threading
from pathlib import Path

from suravidl_engine import jobs as jobs_mod
from suravidl_engine.jobs import JobManager

PAGE = "https://site.example/reel/1"
MEDIA = "https://cdn.example/v.mp4"


def _mgr(tmp_path) -> JobManager:
    out = tmp_path / "dl"
    out.mkdir(exist_ok=True)
    mgr = JobManager(download_dir=out, db_path=tmp_path / "jobs.db")
    mgr._enqueue = lambda *a, **k: None
    return mgr


def _job(**kw) -> dict:
    job = {"id": "j1", "url": MEDIA, "page_url": PAGE, "filepath": None}
    job.update(kw)
    return job


def test_a_stale_link_is_only_rescued_when_the_error_says_so(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    calls = []
    monkeypatch.setattr(jobs_mod, "extract_info",
                        lambda *a, **k: calls.append(a) or {})
    job = _job()
    assert mgr._extract_expired_through_page(
        job, {}, RuntimeError("This video is unavailable")) is None
    assert calls == []
    assert "_page_retry" not in job


def test_without_a_page_there_is_nowhere_to_go(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    monkeypatch.setattr(jobs_mod, "extract_info",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("must not be called")))
    assert mgr._extract_expired_through_page(
        _job(page_url=None), {},
        RuntimeError("HTTP Error 403: Forbidden")) is None


def test_the_rescue_happens_once(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    monkeypatch.setattr(jobs_mod, "extract_info",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("must not be called")))
    assert mgr._extract_expired_through_page(
        _job(_page_retry=True), {},
        RuntimeError("HTTP Error 403: Forbidden")) is None


def test_the_page_is_asked_and_the_name_is_pinned(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    made = tmp_path / "dl" / "the take.mp4"
    made.write_bytes(b"x")
    (tmp_path / "dl" / "the take.mp4.part").write_bytes(b"p" * 128)
    seen = {}
    expected = {"requested_downloads": [{"filepath": str(made)}], "id": "vid9"}

    def fake(opts, url, **kw):
        if not kw.get("download"):
            return {"url": "https://cdn.example/fresh.mp4", "ext": "mp4"}
        seen["url"] = url
        seen["outtmpl"] = opts.get("outtmpl")
        seen["format"] = opts.get("format")
        return expected

    monkeypatch.setattr(jobs_mod, "extract_info", fake)
    monkeypatch.setattr(jobs_mod, "_tail_matches", lambda *a: True)
    job = _job(filepath=str(tmp_path / "dl" / "the take.mp4"))

    got = mgr._extract_expired_through_page(
        job, {"outtmpl": "ignored.%(ext)s"},
        RuntimeError("HTTP Error 403: Forbidden"))

    assert got == expected
    assert seen["url"] == PAGE
    assert seen["outtmpl"] == str(tmp_path / "dl" / "the take.%(ext)s")
    # _extract_expired_through_page returns the info dict without touching
    # the completion fields — the normal _execute pipeline handles those.
    assert "title" not in job
    assert "files" not in job
    assert "note" not in job
    assert "status" not in job
    assert "video_id" not in job


def test_the_users_own_format_survives_the_rescue(tmp_path, monkeypatch):
    """An audio-only pick must not come back as video+audio: the page speaks
    the same selectors, so the only selector to distrust is a raw CDN id."""
    mgr = _mgr(tmp_path)
    made = tmp_path / "dl" / "take.m4a"
    made.write_bytes(b"x")
    seen = []

    def fake(opts, url, **kw):
        seen.append((url, opts.get("format")))
        if url == MEDIA:
            raise RuntimeError("HTTP Error 403: Forbidden")
        return {"requested_downloads": [{"filepath": str(made)}], "title": "Take"}

    monkeypatch.setattr(jobs_mod, "extract_info", fake)

    audio_only = _job(fmt=None)
    mgr._extract_expired_through_page(
        audio_only, {"format": "bestaudio/best"},
        RuntimeError("HTTP Error 403"))
    assert seen[-1] == (PAGE, "bestaudio/best")

    raw = _job(fmt="137+140", id="j3")
    mgr._extract_expired_through_page(raw, {"format": "137+140"},
                                      RuntimeError("HTTP Error 410"))
    assert seen[-1] == (PAGE, "bv*+ba/b")

    # End-to-end through _execute: preset keeps bestaudio/best; raw fmt falls back.
    seen.clear()
    preset_job = mgr.create(MEDIA, preset="audio-native", page_url=PAGE)
    mgr._execute(mgr._jobs[preset_job["id"]], None, None)
    assert seen[-1] == (PAGE, "bestaudio/best")
    assert mgr.get(preset_job["id"])["status"] == "completed"

    seen.clear()
    raw_job = mgr.create(MEDIA, fmt="137", page_url=PAGE)
    mgr._execute(mgr._jobs[raw_job["id"]], "137", None)
    assert seen[-1] == (PAGE, "bv*+ba/b")
    assert mgr.get(raw_job["id"])["status"] == "completed"


def test_a_carried_partial_says_continued_and_a_fresh_one_says_fetched(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    made = tmp_path / "dl" / "take.mp4"
    made.write_bytes(b"x")

    def fake(opts, url, **kw):
        if url == PAGE:
            if not kw.get("download"):
                return {"url": "https://cdn.example/take.mp4", "ext": "mp4"}
            # yt-dlp renames the .part to the final name when it finishes a
            # download that continued one — that disappearance is the proof
            (tmp_path / "dl" / "take.mp4.part").unlink(missing_ok=True)
            return {"requested_downloads": [{"filepath": str(made)}], "title": "Take"}
        raise RuntimeError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(jobs_mod, "extract_info", fake)
    monkeypatch.setattr(jobs_mod, "_tail_matches", lambda *a: True)

    (tmp_path / "dl" / "take.mp4.part").write_bytes(b"h" * 128)
    carried = mgr.create(MEDIA, page_url=PAGE, partials=[str(made)])
    mgr._execute(mgr._jobs[carried["id"]], None, None)
    assert "continued from the page" in (mgr.get(carried["id"])["note"] or "")

    (tmp_path / "dl" / "take.mp4.part").unlink(missing_ok=True)
    fresh = mgr.create(MEDIA, page_url=PAGE, partials=[str(made)])
    mgr._execute(mgr._jobs[fresh["id"]], None, None)
    assert "fetched it again from the page" in (mgr.get(fresh["id"])["note"] or "")


def test_successor_with_partials_and_brackets_continues_from_the_page(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    payload = b"partial-bytes" * 20
    target = tmp_path / "dl" / "Take [abc123].mp4"
    part = tmp_path / "dl" / "Take [abc123].mp4.part"
    part.write_bytes(payload)
    seen = {}

    class RangeHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            rng = self.headers.get("Range") or ""
            if rng.startswith("bytes="):
                s, e = rng[6:].split("-", 1)
                start = int(s)
                end = int(e) if e else len(payload) - 1
                chunk = payload[start:end + 1]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        media_url = f"http://127.0.0.1:{srv.server_address[1]}/media.mp4"

        def fake(opts, url, **kw):
            if url == PAGE:
                if not kw.get("download"):
                    return {"url": media_url, "ext": "mp4"}
                seen["outtmpl"] = opts.get("outtmpl")
                part.unlink(missing_ok=True)      # the carried .part is consumed
                target.write_bytes(b"complete-bytes")
                return {"requested_downloads": [{"filepath": str(target)}],
                        "id": "abc123", "title": "Take"}
            raise RuntimeError("HTTP Error 403: Forbidden")

        monkeypatch.setattr(jobs_mod, "extract_info", fake)
        successor = mgr.create(MEDIA, page_url=PAGE, partials=[str(target)])
        assert successor["filepath"] is None

        mgr._execute(mgr._jobs[successor["id"]], None, None)

        done = mgr.get(successor["id"])
        assert done["status"] == "completed"
        assert seen["outtmpl"] == str(tmp_path / "dl" / "Take [abc123].%(ext)s")
        assert "continued from the page" in (done["note"] or "")
    finally:
        srv.shutdown()


def test_page_is_fetched_while_cookie_session_is_open(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    made = tmp_path / "dl" / "guarded.mp4"
    made.write_bytes(b"x")
    ck = tmp_path / "session" / "cookies.txt"

    @contextmanager
    def fake_cookie_session():
        ck.parent.mkdir(parents=True, exist_ok=True)
        ck.write_text("# Netscape HTTP Cookie File\n")
        try:
            yield {"cookiefile": str(ck)}
        finally:
            ck.unlink(missing_ok=True)

    mgr._cookie_session = fake_cookie_session

    def fake(opts, url, **kw):
        if url == PAGE:
            assert Path(opts["cookiefile"]).is_file()
            return {"requested_downloads": [{"filepath": str(made)}],
                    "id": "g1", "title": "Guarded"}
        raise RuntimeError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(jobs_mod, "extract_info", fake)
    job = mgr.create(MEDIA, page_url=PAGE)
    mgr._execute(mgr._jobs[job["id"]], None, None)

    assert mgr.get(job["id"])["status"] == "completed"
    assert not ck.exists()


def test_split_selector_does_not_pin_outtmpl(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    target = tmp_path / "dl" / "Take [abc123].mp4"
    (tmp_path / "dl" / "Take [abc123].mp4.part").write_bytes(b"half")
    made = tmp_path / "dl" / "Page Take [abc123].mp4"
    made.write_bytes(b"full")
    seen = {}

    def fake(opts, url, **kw):
        if url == PAGE:
            seen["outtmpl"] = opts.get("outtmpl")
            seen["format"] = opts.get("format")
            return {"requested_downloads": [{"filepath": str(made)}],
                    "id": "abc123", "title": "Page Take"}
        raise RuntimeError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(jobs_mod, "extract_info", fake)
    job = mgr.create(MEDIA, page_url=PAGE, partials=[str(target)])
    mgr._execute(mgr._jobs[job["id"]], "bv*+ba/b", None)

    done = mgr.get(job["id"])
    assert done["status"] == "completed"
    assert seen["format"] == "bv*+ba/b"
    assert seen["outtmpl"] != str(tmp_path / "dl" / "Take [abc123].%(ext)s")
    assert "fetched it again from the page" in (done["note"] or "")
    assert "continued from the page" not in (done["note"] or "")


def test_pause_during_rescue_ends_paused(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    made = tmp_path / "dl" / "paused.mp4"
    made.write_bytes(b"x")
    job = mgr.create(MEDIA, page_url=PAGE)

    def fake(opts, url, **kw):
        if url == PAGE:
            mgr.pause(job["id"])
            return {"requested_downloads": [{"filepath": str(made)}],
                    "id": "p1", "title": "Paused"}
        raise RuntimeError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(jobs_mod, "extract_info", fake)
    mgr._execute(mgr._jobs[job["id"]], None, None)

    paused = mgr.get(job["id"])
    assert paused["status"] == "paused"


def test_the_worker_finishes_the_job_and_runs_normal_pipeline(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    made = tmp_path / "dl" / "finished.mp4"
    made.write_bytes(b"x")
    sub = tmp_path / "dl" / "finished.en.srt"
    sub.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n")

    def fake(opts, url, **kw):
        if url == PAGE:
            return {
                "requested_downloads": [{"filepath": str(made)}],
                "requested_subtitles": {"en": {"filepath": str(sub)}},
                "id": "vid1",
                "title": "Finished Title",
            }
        raise RuntimeError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(jobs_mod, "extract_info", fake)
    job = mgr.create(MEDIA, page_url=PAGE)
    # the live dict, as the pool hands it over — get() returns a copy
    mgr._execute(mgr._jobs[job["id"]], None, None)

    done = mgr.get(job["id"])
    assert done["status"] == "completed"
    assert done["title"] == "Finished Title"
    assert done["filepath"] == str(made)
    assert str(made) in (done["files"] or [])
    assert str(sub) in (done["files"] or [])
    assert "expired" in (done["note"] or "")


def test_cross_origin_headers_are_stripped_but_same_origin_kept(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)
    seen = []

    def fake(opts, url, **kw):
        seen.append(opts.get("http_headers"))
        return {"requested_downloads": [{"filepath": str(tmp_path / "dl" / "a.mp4")}]}

    monkeypatch.setattr(jobs_mod, "extract_info", fake)

    orig_headers = {
        "cookie": "cdn=secret",
        "Origin": "https://cdn.example",
        "REFERER": "https://cdn.example/embed",
        "User-Agent": "CustomUA/1.0",
    }
    opts = {"http_headers": orig_headers}

    # Cross-origin: Cookie, Origin, Referer stripped; User-Agent kept; opts untouched.
    mgr._extract_expired_through_page(
        _job(url="https://cdn.example/v.mp4", page_url="https://site.example/watch"),
        opts, RuntimeError("HTTP Error 403"))
    assert seen[-1] == {"User-Agent": "CustomUA/1.0"}
    assert "cookie" in orig_headers

    # Same-origin: headers preserved.
    mgr._extract_expired_through_page(
        _job(id="j2", url="https://site.example/v.mp4",
             page_url="https://site.example/watch"),
        opts, RuntimeError("HTTP Error 403"))
    assert seen[-1] == orig_headers


def test_failed_rescue_notes_and_surfaces_original_error(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)

    def fake(opts, url, **kw):
        if url == PAGE:
            raise RuntimeError("HTTP Error 404: Not Found")
        raise RuntimeError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(jobs_mod, "extract_info", fake)
    job = mgr.create(MEDIA, page_url=PAGE)
    mgr._execute(mgr._jobs[job["id"]], None, None)

    failed = mgr.get(job["id"])
    assert failed["status"] == "error"
    assert "the page could not be fetched either" in (failed["note"] or "")


def test_control_exceptions_in_rescue_are_not_swallowed(tmp_path, monkeypatch):
    mgr = _mgr(tmp_path)

    def fake(opts, url, **kw):
        if url == PAGE:
            raise jobs_mod._DiskFull(1000, 10)
        raise RuntimeError("HTTP Error 403: Forbidden")

    monkeypatch.setattr(jobs_mod, "extract_info", fake)
    job = mgr.create(MEDIA, page_url=PAGE)
    mgr._execute(mgr._jobs[job["id"]], None, None)

    paused = mgr.get(job["id"])
    assert paused["status"] == "paused"
    assert paused["paused_reason"] == "disk"
    assert "the page could not be fetched either" not in (paused["note"] or "")


def test_a_part_left_behind_is_not_called_continued(tmp_path, monkeypatch):
    """A `.part` on disk is not proof: if the page's file never consumed it,
    the note must not claim the bytes were kept."""
    mgr = _mgr(tmp_path)
    target = tmp_path / "dl" / "take.mp4"
    (tmp_path / "dl" / "take.mp4.part").write_bytes(b"half")

    def fake(opts, url, **kw):
        if url != PAGE:
            raise RuntimeError("HTTP Error 403: Forbidden")
        target.write_bytes(b"x")              # finished, but the .part stays
        return {"requested_downloads": [{"filepath": str(target)}]}

    monkeypatch.setattr(jobs_mod, "extract_info", fake)
    job = mgr.create(MEDIA, page_url=PAGE, partials=[str(target)])
    mgr._execute(mgr._jobs[job["id"]], None, None)
    assert "fetched it again from the page" in (mgr.get(job["id"])["note"] or "")


def test_the_error_class_hears_the_other_dialects():
    err = jobs_mod._is_expiry_error
    # yt-dlp, wrapped
    wrapped = RuntimeError("ERROR: unable to download video data")
    wrapped.__cause__ = OSError("HTTP Error 401: Unauthorized")
    assert err(wrapped) is True
    # ffmpeg's own words (HLS sections)
    assert err(RuntimeError("Server returned 403 Forbidden (access denied)")) is True
    assert err(RuntimeError("Request has expired")) is True
    # a refusal the page cannot fix must not spend the user's data
    assert err(RuntimeError("HTTP Error 403: Forbidden — removed by the uploader")) is False
    assert err(RuntimeError("HTTP Error 403: not available in your country")) is False
    assert err(RuntimeError("This video is private")) is False


def test_engine_bookkeeping_never_reaches_the_api(tmp_path):
    mgr = _mgr(tmp_path)
    job = mgr.create(MEDIA, page_url=PAGE)
    live = mgr._jobs[job["id"]]
    live["_page_retry"] = True
    live["_page_carried"] = True
    seen = jobs_mod.redact_job(live)
    assert "_page_retry" not in seen and "_page_carried" not in seen
    assert "page_url" in seen


def test_the_page_take_drops_the_dead_audio_pair(tmp_path, monkeypatch):
    """The page delivered picture and sound muxed; fetching the paired audio
    address again would fail (same expiry) and stamp 'without sound' on a file
    that has sound."""
    mgr = _mgr(tmp_path)
    made = tmp_path / "dl" / "take.mp4"
    made.write_bytes(b"x")
    monkeypatch.setattr(jobs_mod, "extract_info",
                        lambda opts, url, **kw: (
                            {"requested_downloads": [{"filepath": str(made)}]}
                            if url == PAGE else
                            (_ for _ in ()).throw(RuntimeError("HTTP Error 403"))))
    job = mgr.create(MEDIA, page_url=PAGE)
    live = mgr._jobs[job["id"]]
    live["audio_url"] = "https://cdn.example/audio.m4a"
    mgr._execute(live, None, None)
    assert mgr.get(job["id"])["status"] == "completed"
    assert mgr._jobs[job["id"]].get("audio_url") is None


def test_a_disk_pause_resume_may_try_the_page_again(tmp_path):
    mgr = _mgr(tmp_path)
    job = mgr.create(MEDIA, page_url=PAGE)
    live = mgr._jobs[job["id"]]
    live["status"] = "paused"
    live["paused_reason"] = "disk"
    live["_page_retry"] = True
    mgr.resume(job["id"])
    assert "_page_retry" not in mgr._jobs[job["id"]]
