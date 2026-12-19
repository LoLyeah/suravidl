"""Opt-in startup timing trace (enabled only via SURAVIDL_BOOT_TRACE=<file>).

Stdlib-only and silent no-op when unset; never raises on I/O errors.
"""
from __future__ import annotations

import os
import time

_T0 = time.perf_counter()
_PATH = os.environ.get("SURAVIDL_BOOT_TRACE", "").strip()


def mark(label: str) -> None:
    """Append `<ms> <label>` to the trace file when SURAVIDL_BOOT_TRACE is set."""
    if not _PATH:
        return
    try:
        ms = (time.perf_counter() - _T0) * 1000.0
        with open(_PATH, "a", encoding="utf-8") as fh:
            fh.write(f"{ms:8.2f} {label}\n")
    except OSError:
        pass
