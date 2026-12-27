"""v0.51.0 "the sheen" — the UI/UX round: id truth, previews, queue, settings.

Big polish release: direct-link generic ids become a 12-hex source URL tag,
Settings → Media gains a live filename preview, the queue, settings, batch,
probe, URL entry and shortcuts get the Round 1-3 UX fixes, and the popup
frost + startup check + Android/extension/desktop surfaces keep their fixes.
"""
from suravidl_engine import __version__
from suravidl_engine.whatsnew import ENTRIES


def test_the_notes_name_this_release():
    assert __version__ == "0.51.0"
    assert ENTRIES[0]["version"] == __version__
    assert ENTRIES[0]["title"].lower() == "the sheen"
    assert len(ENTRIES) == 10
    assert all(len(item) <= 220 for e in ENTRIES for item in e["items"])
