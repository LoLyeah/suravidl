"""The network tab's "?" manual, and steppers that follow the plate.

Two reports from the 0.50.2 screen: the number fields' up/down arrows were
nearly invisible on the dark plates (the native control drew its ink for
the wrong scheme), and the Network tab explained its numbers only through
one-line hints or placeholders — Speed limit and Proxy had no visible hint
at all once something was typed. Now a "?" beside the tab's label opens a
short manual for all four dials, built like the template's.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "suravidl_engine" / "web"
APP = (WEB / "app.js").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")


def rows(name: str) -> dict[str, str]:
    block = re.search(rf"const {name} = \[(.*?)\n\];", APP, re.S)
    assert block, f"{name} moved or lost its rows"
    pairs = re.findall(r'\["([^"]+)",\s*"([^"]+)"\]', block.group(1), re.S)
    return {code: what for code, what in pairs}


def dictionary() -> dict[str, str]:
    m = re.search(r"const STRINGS = \{ en: \{\}, id: \{(.*?)\n\} \};", APP, re.S)
    assert m, "STRINGS block shape changed"
    return json.loads("{" + m.group(1) + "}")


def test_the_network_tab_has_a_question_mark_before_its_fields():
    assert 'id="netHelp"' in HTML
    assert 'aria-controls="netHelpBox"' in HTML
    assert 'id="netHelpBox"' in HTML
    panel = HTML.index('id="spanel-network"')
    button = HTML.index('id="netHelp"')
    first = HTML.index('id="setFragments"')
    assert panel < button < first, "the ? belongs at the top of Network"
    assert HTML.index('id="netHelpBox"') < first


def test_it_wires_open_escape_and_language_switch_like_the_template_manual():
    assert 'wireHelp("tplHelp", "tplHelpBox", fillTemplateHelp);' in APP
    assert 'wireHelp("netHelp", "netHelpBox", fillNetworkHelp);' in APP
    assert 'el("p", "hp-note", t("Saved changes apply to downloads that start after you press Save."))' in APP
    # the language switch clears and rebuilds both manuals
    switch = APP[APP.index("async function setLanguage("):]
    switch = switch[:switch.index("async function", 10)]
    assert '["netHelpBox", fillNetworkHelp]' in switch
    assert '["tplHelpBox", fillTemplateHelp]' in switch
    # Escape closes the panel and returns focus to its button
    wire = APP[APP.index("function wireHelp("):]
    wire = wire[:wire.index("\n}\n")]
    assert 'e.key !== "Escape"' in wire
    assert "btn.focus();" in wire


def test_it_explains_every_control_that_changes_network_behaviour():
    help_rows = rows("NET_HELP")
    for label in ("Parallel fragments", "Retries", "Speed limit", "Proxy"):
        assert label in help_rows, label
        assert len(help_rows[label]) > 60, label
    assert "Saved changes apply to downloads that start after you press Save." in APP


def test_the_manual_is_written_in_both_languages():
    said = list(rows("NET_HELP").keys()) + list(rows("NET_HELP").values())
    said += [
        "The four dials behind how downloads use the network.",
        "Saved changes apply to downloads that start after you press Save.",
        "What these do",
        "what the network controls do",
    ]
    d = dictionary()
    missing = [s for s in said if s not in d]
    assert not missing, missing


def test_the_stepper_arrows_follow_the_theme():
    # dark + amoled draw light arrows; the daylight theme draws dark ones
    assert 'input[type="number"] { color-scheme: dark; }' in CSS
    assert 'html[data-theme="light"] input[type="number"] { color-scheme: light; }' in CSS
