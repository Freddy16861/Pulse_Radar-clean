"""Run the scheduled supervisor without allocating a Windows console."""

import subprocess
from pathlib import Path


scripts = Path(__file__).resolve().parent
root = scripts.parent
runtime = root / '.local-server'
runtime.mkdir(exist_ok=True)

with (runtime / 'public-supervisor.stderr.log').open('ab') as errors:
    result = subprocess.run(
        ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
         '-File', str(scripts / 'public-supervisor.ps1')],
        cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=errors, creationflags=subprocess.CREATE_NO_WINDOW,
    )
raise SystemExit(result.returncode)
