"""Resim UI behavior tests for the backend job queue.

Runs the verbatim "job status / resim" JS section from www/index.html in node
inside a DOM/fetch/timer stub environment with a virtual clock
(tests/resim_ui_harness.mjs) and asserts the UX contract:

- a 202 disables the button with queue position + ETA, polls /api/queue, then
  hands a current job to the existing status/progress flow and reloads on finish;
- a 409 dedupe response is friendly and keeps watching until the job leaves the
  queue, while a group budget 429 still syncs status and shows its own error;
- page-load queue checks restore pending/current jobs after a reload;
- waitForRunning still handles stale status and fully-cached runs;
- everything degrades gracefully when the APIs are unavailable (staging).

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
