"""Thin entry point + headless Android boundary for suravidl_engine.

Android's EngineService.kt loads `suravidl_engine.__main__` and calls
`start_server(...)`, while desktop builds invoke `main()` (which lazily
imports `desktop_shell`). Keeping `desktop_shell` out of top-level imports
allows packaging Android without desktop GUI modules.
"""
from .server import (
    _CONSOLES_HIDDEN,
    _CREATE_NO_WINDOW,
    _ENGINE_PORT,
    _PORT_LADDER_SPAN,
    _ensure_log_targets,
    _harden,
    _hidden_popen_init,
    _hide_child_consoles,
    _impersonation_probe,
    _port_candidates,
    find_free_port,
    load_or_create_page_key,
    load_or_create_token,
    page_key_path,
    self_test,
    start_server,
    token_path,
)


def main() -> None:
    from .desktop_shell import main as _main

    return _main()


def __getattr__(name: str):
    if name.startswith("__") and name.endswith("__"):
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    try:
        from . import desktop_shell
    except ImportError:
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}"
        ) from None

    return getattr(desktop_shell, name)


if __name__ == "__main__":
    main()
