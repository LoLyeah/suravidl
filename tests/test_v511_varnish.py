"""v0.51.1 "the varnish" — extension 0.5.36 polish, extras and store refresh.

Extension-only polish release: Neon Top 6 + language sync, desktop focus,
badge/non-web fixes, refreshed CWS screenshots and AMO notes. The app's own
UI is unchanged from 0.51.0; the extension stays 0.5.36.
"""
from suravidl_engine import __version__
from suravidl_engine.whatsnew import ENTRIES


def test_the_notes_name_this_release():
    assert __version__ == "0.51.1"
    assert ENTRIES[0]["version"] == __version__
    assert ENTRIES[0]["title"].lower() == "the varnish"
    assert len(ENTRIES) == 10
    assert all(len(item) <= 220 for e in ENTRIES for item in e["items"])
