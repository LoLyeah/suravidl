"""Pin the headless/desktop split of suravidl_engine.__main__."""
import ast
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "suravidl_engine"

_FORBIDDEN_IN_SERVER = (
    "webview",
    "webbrowser",
    "AppKit",
    "Foundation",
    "objc",
    "pystray",
    "PIL",
    "desktop_shell",
)


def test_server_has_no_desktop_gui_imports_or_references():
    src = (SRC / "server.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.add(node.module.split(".")[0])
            for alias in node.names:
                imported.add(alias.name)
    for name in _FORBIDDEN_IN_SERVER:
        assert name not in imported, f"server.py imported {name}"
        assert name not in src, f"server.py references {name}"


def test_main_entry_is_thin_and_does_not_load_desktop_shell():
    main_lines = (SRC / "__main__.py").read_text(encoding="utf-8").splitlines()
    assert len(main_lines) < 80

    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    code = (
        "import sys, suravidl_engine.__main__ as m; "
        "assert 'suravidl_engine.desktop_shell' not in sys.modules; "
        "assert hasattr(m, 'start_server')"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res.returncode == 0, res.stderr


def test_main_succeeds_when_desktop_shell_is_absent_like_android(tmp_path):
    staged_pkg = tmp_path / "suravidl_engine"
    shutil.copytree(
        SRC,
        staged_pkg,
        ignore=shutil.ignore_patterns("desktop_shell.py", "__pycache__", "*.pyc"),
    )
    assert not (staged_pkg / "desktop_shell.py").exists()

    env = dict(os.environ, PYTHONPATH=str(tmp_path))
    code = (
        "import suravidl_engine.__main__ as m; "
        "from suravidl_engine.__main__ import start_server, self_test; "
        "assert m.start_server is start_server; "
        "assert m.self_test is self_test; "
        "assert not hasattr(m, 'nonexistent_attr_abc'); "
        "assert getattr(m, 'nonexistent_attr_abc', 'fallback') == 'fallback'"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res.returncode == 0, res.stderr


def test_main_lazy_getattr_forwards_desktop_symbols_and_rejects_missing():
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    code = (
        "import pytest, suravidl_engine.__main__ as m\n"
        "from suravidl_engine.__main__ import _windows_apply_command\n"
        "assert callable(_windows_apply_command)\n"
        "assert hasattr(m, '_make_apply_update_action')\n"
        "with pytest.raises(AttributeError):\n"
        "    _ = m.definitely_missing_attr_xyz\n"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res.returncode == 0, res.stderr


def test_spec_and_android_gradle_include_and_exclude_split_modules():
    spec = (ROOT / "suravidl.spec").read_text(encoding="utf-8")
    assert "suravidl_engine.server" in spec
    assert "suravidl_engine.desktop_shell" in spec

    gradle = (ROOT / "android" / "app" / "build.gradle").read_text(encoding="utf-8")
    assert "exclude 'suravidl_engine/desktop_shell.py'" in gradle
