"""v0.49.6 "the gate" — no start control for a link the probe refused.

The owner pasted a page with no extractor, the probe said so, and both
"Download now" and START stayed live: two buttons that would only fail.

The gate is narrow on purpose — it fires only when the engine calls the link
UNSUPPORTED (the browser-and-Scan route is the answer). A 403 or a TLS failure
is "could not read it now"; a retry with cookies or another network is still
legitimate, so those stay live. Editing the box clears the refusal.
"""
import pathlib

from suravidl_engine import __version__
from suravidl_engine.whatsnew import ENTRIES

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = (ROOT / "src" / "suravidl_engine" / "web" / "app.js").read_text()


def test_the_gate_has_left_the_rolling_card():
    # ten entries only: 0.49.6 was retired when 0.49.16 landed. What must not
    # retire is the behaviour — the tests below pin it directly.
    assert len(ENTRIES) == 10
    assert all(e["version"] != "0.49.6" for e in ENTRIES)


def test_a_refused_link_arms_the_gate():
    assert "let PROBE_FAILED_URL" in APP
    assert "PROBE_FAILED_URL = unsupported ? url : \"\";" in APP
    # v0.49.8 widened it: the gate now also reads the sentence on screen
    assert "browserOnlySay($(\"probeSay\").textContent.trim())" in APP


def test_both_start_controls_die_together():
    fn = APP[APP.index("function syncStartState()"):]
    fn = fn[:fn.index("\n}")]
    assert '$("bestBtn").disabled = dead;' in fn
    # UX-01: quickBtn stays live for unread URLs (auto-probes) but dies on empty/refused
    assert '$("quickBtn").disabled = empty || refused;' in fn
    assert 'for (const id of ["quickBtn", "bestBtn"])' in fn


def test_no_path_queues_a_refused_link():
    assert 'if (url === PROBE_FAILED_URL) {' in APP


def test_editing_the_box_clears_the_gate():
    assert 'PROBE_FAILED_URL = "";       // a new link is an unknown link' in APP
