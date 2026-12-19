"""English boots skip applyStaticI18n(); the raw markup must already speak English.

Since the startup pass, app.js calls applyStaticI18n() only for non-English
boots — the page's own text is the English copy. That makes the fallback text
inside every `data-i18n` element, and the static aria-label/title/placeholder
beside every `data-i18n-*` attribute, the source of truth on an English window.

The companion-extension guide drifted exactly here: its get-it step still read
"Chrome or Edge from the release zip (load unpacked)" while the data-i18n key
(and every other language) already said Chrome is on the Chrome Web Store.
This test keeps the markup and its keys in step, and keeps the store link true.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "suravidl_engine" / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
APP = (WEB / "app.js").read_text(encoding="utf-8")

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "param", "source", "track", "wbr"}
ATTR_FOR = {"data-i18n-ph": "placeholder", "data-i18n-title": "title",
            "data-i18n-aria": "aria-label"}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


class _Markup(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[dict] = []
        self.text_mismatch: list[tuple[str, str, str, str]] = []
        self.attr_mismatch: list[tuple[str, str, str]] = []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        for data_attr, real_attr in ATTR_FOR.items():
            if data_attr in d and d.get(real_attr) != d[data_attr]:
                self.attr_mismatch.append(
                    (tag, data_attr, f"{d.get(real_attr, '')!r} != {d[data_attr]!r}"))
        if tag not in VOID:
            self.stack.append({"tag": tag, "attrs": d, "text": []})

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                node = self.stack.pop(i)
                if "data-i18n" in node["attrs"]:
                    text = _norm("".join(node["text"]))
                    key = _norm(node["attrs"]["data-i18n"])
                    if text != key:
                        self.text_mismatch.append(
                            (node["tag"], node["attrs"].get("id", ""), key[:80], text[:80]))
                break

    def handle_data(self, data):
        for n in self.stack:
            n["text"].append(data)


def _scan() -> _Markup:
    p = _Markup()
    p.feed(HTML)
    return p


def test_every_data_i18n_element_carries_its_own_key_as_text():
    bad = _scan().text_mismatch
    assert not bad, (
        "English boots skip applyStaticI18n(), so the fallback text must match "
        f"the data-i18n key exactly; drifted: {bad}")


def test_every_data_i18n_attribute_has_a_matching_static_attribute():
    bad = _scan().attr_mismatch
    assert not bad, (
        "aria-label/title/placeholder must exist in the markup for English "
        f"boots (the JS pass does not run there); drifted: {bad}")


def test_english_boot_still_skips_the_pass_that_this_markup_stands_in_for():
    assert 'if (LANG !== "en") applyStaticI18n();' in APP
    assert 'aria-label="what can go in the template"' in HTML
    assert 'aria-label="what the network controls do"' in HTML


def test_the_extension_guide_points_at_the_live_stores():
    assert "chrome from the chrome web store" in HTML.lower()
    assert "chromewebstore.google.com/detail/suravidl/" in APP
    assert "openExternal(EXT_CWS)" in APP
    assert 'id="extGetChrome"' in HTML
    block = HTML[HTML.index('id="extGetChrome"'):]
    block = block[:block.index("</button>")]
    assert "Chrome Web Store" in block
    modal = HTML[HTML.index('id="extModal"'):HTML.index('id="tourShade"')]
    assert "release zip" not in modal.lower()
