#!/usr/bin/env python3
"""Run every test in tests/. Exits nonzero if any fail.

    python3 -I tests/run_tests.py            # everything
    python3 -I tests/run_tests.py gemcore    # only test_gemcore.py
"""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    pattern = f"test_{sys.argv[1]}*.py" if len(sys.argv) > 1 else "test_*.py"
    suite = unittest.defaultTestLoader.discover(str(HERE), pattern=pattern, top_level_dir=str(HERE))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    ran = result.testsRun
    bad = len(result.failures) + len(result.errors)
    print(f"\n{ran} tests, {ran - bad - len(result.skipped)} passed, "
          f"{len(result.failures)} failed, {len(result.errors)} errors, {len(result.skipped)} skipped")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
