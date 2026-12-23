"""wowsimcli wrapper with PawnScale-compatible recovery for armory gear."""
from __future__ import annotations

import copy
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

CLI = Path('/opt/pawnscale/wowsimcli')


class SimEngine:
    """Run individual sim requests and return their average raid DPS."""

    def __init__(
        self,
        cli_path: str | Path = CLI,
        workdir: str | Path | None = None,
        timeout: int = 1800,
    ):
        self.cli_path = Path(cli_path)
        self.workdir = Path(workdir) if workdir is not None else None
        self.timeout = timeout
        self.last_warnings: list[str] = []

    def run(self, settings: dict[str, Any]) -> float:
        """Run at most 3 attempts, dropping enchants then suffixes on DB gaps.

        The error matching and retry order are deliberately the same as the
        production PawnScale implementation. The caller's request is never
        mutated; retry mutations apply only to a deep copy.
        """
        request = copy.deepcopy(settings)
        warnings: list[str] = []
        drop_enchants = False
        drop_suffixes = False
        with tempfile.TemporaryDirectory(
            prefix='lootplanner-sim-', dir=self.workdir,
        ) as temp_dir:
            infile = Path(temp_dir) / 'request.json'
            outfile = Path(temp_dir) / 'result.json'
            for _attempt in range(3):
                infile.write_text(json.dumps(request))
                process = subprocess.run(
                    [str(self.cli_path), 'sim', '--infile', str(infile),
                     '--outfile', str(outfile)],
                    capture_output=True, text=True, timeout=self.timeout,
                )
                error = ''
                if process.returncode == 0:
                    try:
                        result = json.loads(outfile.read_text())
                    except (OSError, json.JSONDecodeError) as exc:
                        error = f'Invalid sim output: {exc}'
                    else:
                        if result.get('raidMetrics') is not None:
                            self.last_warnings = warnings
                            return float(result['raidMetrics']['dps']['avg'])
                        raw_error = result.get('error', {})
                        error = (raw_error.get('message', '')
                                 if isinstance(raw_error, dict) else str(raw_error))
                else:
                    error = process.stderr[:300]

                if ('No item with id' in error or 'No random suffix' in error
                        or 'No enchant' in error):
                    if 'enchant' in error and not drop_enchants:
                        drop_enchants = True
                        warnings.append(f'dropper enchants ({error.splitlines()[0]})')
                        request = copy.deepcopy(request)
                        for item in self._equipment_items(request):
                            item.pop('enchant', None)
                        continue
                    if 'No random suffix' in error and not drop_suffixes:
                        drop_suffixes = True
                        warnings.append(f'dropper suffixes ({error.splitlines()[0]})')
                        request = copy.deepcopy(request)
                        for item in self._equipment_items(request):
                            item.pop('randomSuffix', None)
                        continue
                first_line = error.splitlines()[0] if error else 'ukendt'
                raise RuntimeError(f'sim fejlede: {first_line}')
        self.last_warnings = warnings
        raise RuntimeError('sim gav op efter 3 forsoeg')

    @staticmethod
    def _equipment_items(request: dict[str, Any]) -> list[dict[str, Any]]:
        return request['raid']['parties'][0]['players'][0]['equipment']['items']
