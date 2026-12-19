"""v0.50.4 "the frost" — popups keep their glass, startup re-checks.

Two follow-ups: every dialog (and the tour) now keeps the frosted panel at
full strength from the first frame instead of showing the page behind it
through the glass during the open/close animation; and the update check
asks the server on every launch instead of trusting a six-hour "up to date"
memory.
"""
from suravidl_engine import __version__
from suravidl_engine.whatsnew import ENTRIES


def test_the_notes_name_this_release():
    assert __version__ == "0.50.4"
    assert ENTRIES[0]["version"] == __version__
    assert ENTRIES[0]["title"].lower() == "the frost"
    assert len(ENTRIES) == 10
    assert all(len(item) <= 220 for e in ENTRIES for item in e["items"])
