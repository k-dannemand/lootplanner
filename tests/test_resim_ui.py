"""Resim UI behavior tests (issue #14).

Runs the verbatim "job status / resim" JS section from www/index.html in node
inside a DOM/fetch/timer stub environment with a virtual clock
(tests/resim_ui_harness.mjs) and asserts the UX contract:

- after a 202, the UI polls until the run becomes visible (or the state file's
  started_at changes — a fully-cached run can start and finish between polls)
  instead of going dead on a stale status;
- when idle within the 30-minute rate-limit window, the Resim button shows a
  live countdown and re-enables at zero;
- 429/409 sync the UI from /api/status instead of dumping a raw error;
- everything degrades gracefully when /api/status is unavailable (staging).

Requires node (present on GitHub Actions ubuntu runners and kd's machines);
skipped when absent so CI never fails on a missing binary.
"""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / 'www' / 'index.html'
HARNESS = Path(__file__).resolve().parent / 'resim_ui_harness.mjs'
NODE = shutil.which('node')

pytestmark = pytest.mark.skipif(
    NODE is None or not INDEX.exists(),
    reason='node or www/index.html not available',
)


def test_resim_ui_scenarios():
    result = subprocess.run(
        [NODE, str(HARNESS), str(INDEX)],
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'FAIL ' not in result.stdout, result.stdout
    # the harness prints a JSON summary as its last line
    assert result.stdout.strip().endswith('"failures":[]}'), result.stdout
