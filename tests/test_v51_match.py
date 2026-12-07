"""v0.51 — yt-dlp URL matching (`match.py` + unauthenticated `POST /match`)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import suravidl_engine.api as api
import suravidl_engine.match as match_mod


@pytest.fixture()
def client(tmp_path):
    app = api.create_app(download_dir=tmp_path, auth_token="secret-token")
    with TestClient(app) as c:
        yield c


def test_supported_sites_match_and_plain_blog_returns_null(client):
    urls = [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://vimeo.com/123456",
        "https://www.facebook.com/reel/1234567890",
        "https://example.com/blog/post",
    ]
    # unauthenticated, like /health
    r = client.post("/match", json={"urls": urls})
    assert r.status_code == 200
    matches = r.json()["matches"]
    assert [m["url"] for m in matches] == urls
    assert matches[0]["extractor"] == "youtube"
    assert matches[1]["extractor"] == "vimeo"
    assert matches[2]["extractor"] == "facebook:reel"
    assert matches[3]["extractor"] is None


def test_order_preserved_and_missing_or_none_url_errors_without_500(client):
    ordered = [
        "https://example.com/a",
        "https://vimeo.com/98765",
        "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
        "https://example.com/b",
    ]
    r = client.post("/match", json={"urls": ordered})
    assert r.status_code == 200
    assert [m["url"] for m in r.json()["matches"]] == ordered
    assert [m["extractor"] for m in r.json()["matches"]] == [None, "vimeo", "youtube", None]

    # missing 'urls' key or None element -> 400 (never 500)
    r_missing = client.post("/match", json={})
    assert r_missing.status_code == 400
    assert "urls" in r_missing.json()["detail"].lower()

    r_none = client.post("/match", json={"urls": [None]})
    assert r_none.status_code == 400
    assert "string" in r_none.json()["detail"].lower()


def test_limit_and_scheme_validation(client):
    too_many = [f"https://example.com/{i}" for i in range(26)]
    r_many = client.post("/match", json={"urls": too_many})
    assert r_many.status_code == 400
    assert "25" in r_many.json()["detail"]

    r_ftp = client.post("/match", json={"urls": ["ftp://example.com/video.mp4"]})
    assert r_ftp.status_code == 400
    assert "http" in r_ftp.json()["detail"].lower()

    r_long = client.post("/match", json={"urls": ["https://example.com/" + "a" * 2048]})
    assert r_long.status_code == 400
    assert "2048" in r_long.json()["detail"]


def test_malformed_url_never_raises():
    for bad in (None, "", "   ", "not-a-url", "http://[::1", 123):
        assert match_mod.match(bad) is None


def test_cache_answers_repeated_url_without_calling_gen_extractors_again(monkeypatch):
    import yt_dlp.extractor as ytdlp_ext

    real_gen = ytdlp_ext.gen_extractors
    calls = 0

    def counted_gen():
        nonlocal calls
        calls += 1
        return real_gen()

    monkeypatch.setattr(ytdlp_ext, "gen_extractors", counted_gen)
    monkeypatch.setattr(match_mod, "_extractors", None)
    match_mod._cache.clear()

    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert match_mod.match(url) == "youtube"
    assert calls == 1

    # Repeated URL hits the LRU cache; neither gen_extractors() nor extractors run again.
    monkeypatch.setattr(match_mod, "_extractors", ())
    assert match_mod.match(url) == "youtube"
    assert calls == 1
