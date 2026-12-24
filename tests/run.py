#!/usr/bin/env python3
"""Runs every test: python3.12 tests/run.py. Each file is a process of its own; the ones that need an engine or a model that is
not there are skipped with the reason. Extra arguments go to unittest."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FILES = sorted([*ROOT.glob('tests/test_*.py'), *ROOT.glob('voice/*/tests/test_*.py')])

failed = [path for path in FILES
          if print(f'\n== {path.relative_to(ROOT).as_posix()}', flush=True) or subprocess.run([sys.executable, str(path), '-v', *sys.argv[1:]]).returncode]
sys.exit(f'\nfailed: {", ".join(path.name for path in failed)}' if failed else None)
