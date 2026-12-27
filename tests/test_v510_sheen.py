"""v0.51.0 "the sheen" — the UI/UX round: id truth, previews, queue, settings.

Shipped earlier; v0.51.1 "the varnish" supersedes it in the newest slot.
"""
from suravidl_engine.whatsnew import ENTRIES


def test_the_notes_have_moved_past_this_release():
    # v0.51.1 retired the oldest entry; this one stays as history
    assert len(ENTRIES) == 10
    assert any(e["version"] == "0.51.0" and e["title"].lower() == "the sheen"
               for e in ENTRIES)
