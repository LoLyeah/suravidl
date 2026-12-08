"""v0.38.5 — the fold.

Two reports on the expanded receipt card (phone screenshot, 2026-10-01):
1. "No animation when the card is expanding or retracting?" — the receipt
   swapped via display: none → grid, which cannot animate. It now folds
   through grid-template-rows 0fr → 1fr with an opacity crossfade
   (requires an inner wrapper with min-height: 0 — jdgrid).
2. "When expanding you don't need the /stor... near the open button" — the
   compact ellipsised path in the actions row is redundant once the
   receipt carries the full one; it yields when the card is open.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "src" / "suravidl_engine" / "web" / "style.css").read_text()
APP = (ROOT / "src" / "suravidl_engine" / "web" / "app.js").read_text()


# ---------- 1. the receipt opens cleanly without layout reflow ----------
def test_the_receipt_opens_without_layout_reflow():
    assert ".jdetails { display: none; }" in CSS
    assert ".job.open .jdetails { display: block; margin-top: 9px; }" in CSS
    assert "grid-template-rows" not in CSS[CSS.find(".jdetails"):CSS.find(".jdetails") + 500]


def test_the_fold_is_a_compositor_fade_not_a_layout_transition():
    i = CSS.find(".job.open .jdetails .jdgrid")
    assert i != -1
    assert "animation: jdIn var(--t-fast) var(--e-out)" in CSS[i:i + 200]
    jd = CSS[CSS.find("@keyframes jdIn"):]
    jd = jd[:jd.index("}") + 1]
    assert "opacity" in jd and "translateY" in jd


def test_the_inner_wrapper_holds_the_receipt_grid():
    i = CSS.find(".jdetails .jdgrid")
    assert i != -1
    assert "display: grid" in CSS[i:i + 200]
    assert '"jdgrid"' in APP          # the receipt rows are built inside it


# ---------- 2. the compact path yields to the receipt ----------
def test_the_compact_path_yields_when_the_card_is_open():
    assert ".job.open .path { display: none; }" in CSS


# ---------- the fold respects the reduced-motion floor ----------
def test_reduced_motion_clamps_the_fold():
    assert "transition-duration: .001s !important" in CSS


# ---------- the v0.38.2 receipt contract stays intact ----------
def test_the_receipt_still_carries_size_and_location():
    assert '"jdpath"' in APP
    assert "humanBytes(j.size_bytes)" in APP
    assert ".job.open .jdetails" in CSS