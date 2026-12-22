#!/usr/bin/env python3
"""Time look-for-inclusions and read-the-rough on a generated 113,000-row by 40-column CSV.

    python3 -I tests/bench_inclusions.py

Target: under 15 seconds for inclusions.py. Not part of run_tests.py, so the suite stays fast.
"""

import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
import make_inclusions_fixtures as fx  # noqa: E402

SCRIPTS = {
    "inclusions.py": [ROOT / "skills" / "look-for-inclusions" / "scripts" / "inclusions.py", "--today", "2026-12-18"],
    "rough.py": [ROOT / "skills" / "read-the-rough" / "scripts" / "rough.py"],
}


def main():
    with tempfile.TemporaryDirectory() as d:
        t = time.perf_counter()
        path = fx.wide_timing(d)
        print(f"generated {path.name}: 113,000 rows x 40 columns in {time.perf_counter() - t:.1f}s")
        worst = 0.0
        for name, (script, *extra) in SCRIPTS.items():
            t = time.perf_counter()
            p = subprocess.run([sys.executable, "-I", str(script), str(path), *extra], capture_output=True, text=True)
            took = time.perf_counter() - t
            if p.returncode:
                sys.exit(f"{name} failed:\n{p.stderr}")
            print(f"{name}: {took:.1f}s")
            if name == "inclusions.py":
                worst = took
        sys.exit(0 if worst < 15 else 1)


if __name__ == "__main__":
    main()
