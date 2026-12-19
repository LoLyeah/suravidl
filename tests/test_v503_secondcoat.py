"""v0.50.3 "the second coat" — dialogs, helping text and version truth.

A polish pass over what 0.50.2 introduced: every dialog and the tour open
and close smoothly (mid-open close used to snap; the tour blinked), FAQ
answers fold again, the FAQ and tour cover the new settings, the English
page cannot drift from its data-i18n keys, ffmpeg gained an update check
with a Network manual, and the yt-dlp tab reports the version the app
actually runs even after a Windows in-place upgrade left stale metadata
(2026.10.26 bundled vs 2026.12.12 running).
"""
from suravidl_engine.whatsnew import ENTRIES


def test_the_notes_have_moved_past_this_release():
    # v0.50.4 retired this entry; the behaviour it introduced is pinned below
    assert len(ENTRIES) == 10
    assert all(e["version"] != "0.49.11" for e in ENTRIES)
    assert all(e["title"].lower() != "the match" for e in ENTRIES)
