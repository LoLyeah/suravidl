"""yt-dlp's real option surface, generated from the installed parser.

Never hand-maintained: the catalogue is built via ``iter_cli_options()``
in ``ytdlp_adapter`` so it is complete by construction and cannot drift from
the installed version.
"""
from __future__ import annotations

from .ytdlp_adapter import iter_cli_options

# yt-dlp marks switches it no longer wants to advertise with this sentinel
# (deprecated flags: --call-home, --include-ads, --write-annotations, …).
# Its own --help hides them; a catalogue that prints "SUPPRESSHELP" as the
# description does not (v0.49.7).
_HELP_HIDDEN = "SUPPRESSHELP"
_CATALOGUE_CACHE: list[dict] | None = None


def build_catalogue() -> list[dict]:
    """Every long option, grouped the way yt-dlp's own CLI groups them."""
    global _CATALOGUE_CACHE
    if _CATALOGUE_CACHE is not None:
        return _CATALOGUE_CACHE
    entries = [
        entry for entry in iter_cli_options()
        if entry["help"] != _HELP_HIDDEN
    ]
    entries.sort(key=lambda e: (e["group"], e["name"]))
    _CATALOGUE_CACHE = entries
    return entries
