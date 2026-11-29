"""v0.49.16: the filename template says what may go in it.

The field carried one hint ("must contain %(ext)s") and the grammar was left to
a search engine. A "?" beside the label now opens the short list: the fields
worth knowing, the two ways to shape one, and what happens on a name clash.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "suravidl_engine" / "web"
APP = (WEB / "app.js").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")


def rows(name: str) -> dict[str, str]:
    block = re.search(rf"const {name} = \[(.*?)\n\];", APP, re.S)
    assert block, f"{name} moved or lost its rows"
    pairs = re.findall(r'\["([^"]+)",\s*"([^"]+)"\]', block.group(1), re.S)
    return {code: what for code, what in pairs}


def dictionary() -> dict[str, str]:
    m = re.search(r"const STRINGS = \{ en: \{\}, id: \{(.*?)\n\} \};", APP, re.S)
    assert m, "STRINGS block shape changed"
    return json.loads("{" + m.group(1) + "}")


def test_the_template_field_has_a_question_mark():
    assert 'id="tplHelp"' in HTML
    assert 'aria-controls="tplHelpBox"' in HTML
    assert 'id="tplHelpBox"' in HTML
    assert 'class="help"' in HTML
    # it must sit with the label it explains, not float at the panel's foot
    start = HTML.index('id="setTemplate"')
    assert HTML.index('id="tplHelp"') < start


def test_it_names_the_fields_that_actually_matter():
    fields = rows("TPL_HELP")
    for code in ("%(title)s", "%(uploader)s", "%(id)s", "%(ext)s",
                 "%(upload_date)s", "%(resolution)s", "%(playlist_index)s"):
        assert code in fields, code
    # the two ways to shape a value, and the relative folder
    shapes = rows("TPL_SHAPES")
    assert "%(title).100B" in shapes
    assert "%(title).40s" in shapes
    assert any(code.startswith("channel/") for code in shapes)


def test_the_manual_says_what_happens_on_a_clash():
    assert "Without %(id)s" in APP
    assert "nothing is overwritten" in APP


def test_the_manual_is_written_in_both_languages():
    said = list(rows("TPL_HELP").values()) + list(rows("TPL_SHAPES").values())
    said += [
        "The name is built from what the site says about the video. These are the fields worth knowing.",
        "Shaping a field",
        "Without %(id)s, a collision with a different video gets the id slipped in before the extension, so nothing is overwritten.",
        "what can go in the template",
    ]
    d = dictionary()
    missing = [s for s in said if s not in d]
    assert not missing, missing

def test_the_template_box_takes_the_whole_row():
    """It kept the browser's default width, so on a wide window the hint sat
    beside it and the template was cut at "%(id)s].%(" (2026-11-29)."""
    assert 'class="field tplfield"' in HTML
    css = (WEB / "style.css").read_text(encoding="utf-8")
    block = re.search(r'\.tplfield > input\[type="text"\] \{(.*?)\}', css, re.S)
    assert block, "the template field lost its rule"
    rule = block.group(1)
    assert "display: block" in rule
    assert "width: 100%" in rule
