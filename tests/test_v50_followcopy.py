"""A link the watch list cannot follow says what to paste instead.

Found while testing the feature end to end: a bare video URL extracts fine
(one title, zero entries), so the door refused it — but with a sentence that
named the symptom, not the cure.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from suravidl_engine.api import create_app

AUTH = {"Authorization": "Bearer t"}


def test_a_link_that_lists_no_videos_says_what_to_follow(tmp_path, monkeypatch):
    from suravidl_engine import follows as follows_mod

    monkeypatch.setattr(follows_mod, "flat_entries",
                        lambda url, settings, cap=100: ([], ""))
    app = create_app(download_dir=tmp_path / "dl", auth_token="t",
                     db_path=tmp_path / "jobs.db")
    with TestClient(app) as c:
        got = c.post("/follows", headers=AUTH,
                     json={"url": "https://cdn.example/one-video.mp4"})
    assert got.status_code == 400
    detail = got.json()["detail"]
    assert "lists no videos" in detail
    assert "playlist or a channel" in detail
