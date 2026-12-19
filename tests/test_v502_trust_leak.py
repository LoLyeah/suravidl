"""v0.50.2 — a trust test must not poison the downloads that come after it.

test_install_points_every_trust_hook_at_the_merge points trust.install() at a
tmp bundle; install() assigns certifi.where and the *_CA_BUNDLE env vars
directly. When the test did not register those globals with monkeypatch first,
the sandbox kept looking at the deleted tmp file: every later YoutubeDL in
that pytest worker built its SSL context against a missing PEM, the Urllib
handler died with "[X509] PEM lib", and yt-dlp quietly fell back to curl_cffi
— which does not carry the per-job Cookie header. test_security's
test_jobs_db_never_stores_cookie_values then failed on CI whenever the two
tests shared an xdist worker.

This pins that exact order in one fresh process: the install test first, the
cookie download second.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_the_install_test_does_not_poison_the_next_download(tmp_path):
    env = {k: v for k, v in os.environ.items()
           if k not in ("NODE_OPTIONS", "PYTEST_CURRENT_TEST")}
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in (str(ROOT / "src"), env.get("PYTHONPATH", "")) if p)
    env["HOME"] = str(tmp_path)
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "tests/test_v4719_witness.py::test_install_points_every_trust_hook_at_the_merge",
         "tests/test_security.py::test_jobs_db_never_stores_cookie_values"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=90,
    )
    assert proc.returncode == 0, (
        proc.stdout[-2000:] + "\n--- stderr ---\n" + proc.stderr[-800:])
