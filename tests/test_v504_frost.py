"""v0.50.4 "the frost" — popups keep their glass, startup re-checks.

Shipped earlier; v0.51.0 "the sheen" supersedes it in the newest slot.
"""
from suravidl_engine.whatsnew import ENTRIES


def test_the_notes_have_moved_past_this_release():
    # v0.51.0 retired the oldest entry; this one stays as history
    assert len(ENTRIES) == 10
    assert all(e["version"] != "0.49.12" for e in ENTRIES)
    assert all(e["title"].lower() != "the handle" for e in ENTRIES)
