"""Which yt-dlp extractor owns a URL, offline and cached."""
from __future__ import annotations

from collections import OrderedDict
import threading
from urllib.parse import urlsplit

_SKIP_IES = frozenset({"generic", "DRM"})
_CACHE_MAX = 2000

_lock = threading.Lock()
_extractors: tuple | None = None
_cache: OrderedDict[str, str | None] = OrderedDict()


def _get_extractors() -> tuple:
    global _extractors
    if _extractors is None:
        import yt_dlp.extractor

        _extractors = tuple(
            ie for ie in yt_dlp.extractor.gen_extractors()
            if getattr(ie, "IE_NAME", None) not in _SKIP_IES
        )
    return _extractors


def match(url: str) -> str | None:
    """Return the matching yt-dlp extractor's ``IE_NAME``, or ``None``.

    Skips ``generic`` and ``DRM``. Never raises on a malformed URL.
    """
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if not parsed.scheme:
        return None

    with _lock:
        if url in _cache:
            _cache.move_to_end(url)
            return _cache[url]
        extractors = _get_extractors()

    result: str | None = None
    for ie in extractors:
        try:
            if ie.suitable(url):
                name = getattr(ie, "IE_NAME", None)
                result = name if isinstance(name, str) and name else None
                break
        except Exception:  # noqa: BLE001 - malformed URL or extractor quirk
            continue

    with _lock:
        _cache[url] = result
        _cache.move_to_end(url)
        while len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
    return result
