#!/usr/bin/env python3
"""Time gemcore on a generated 120,000-row, 40-column CSV. Not part of the test run.

    python3 -I tests/bench_gemcore.py
"""

import csv
import random
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import gemcore as g  # noqa: E402


def make(path, n=120_000):
    rng = random.Random(1)
    cols = (["id", "season", "week", "startDate", "homeTeam", "awayTeam", "neutralSite", "margin",
             "homeWinProb", "attendance", "venueId", "notes"]
            + [f"m{i}" for i in range(14)] + [f"c{i}" for i in range(14)])
    teams = [f"Team {i}" for i in range(1300)]
    t0 = datetime(2001, 8, 30)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for i in range(n):
            t = t0 + timedelta(hours=3 * (i // 8))
            row = [400000000 + i, 2001 + i // 4600, 1 + (i // 300) % 15,
                   t.strftime("%Y-%m-%dT%H:%M:%S.000Z"), rng.choice(teams), rng.choice(teams),
                   rng.random() < 0.08, int(rng.gauss(4, 15)), f"{rng.random():.6f}",
                   rng.randint(0, 105000), 3000 + rng.randint(0, 800), ""]
            row += [f"{rng.gauss(50, 10):.3f}" for _ in range(14)]
            row += [rng.choice("ABCDEFG") for _ in range(14)]
            w.writerow(row)
    return cols


def main():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "big.csv"
        make(p)
        t = time.perf_counter()
        rows, cols = g.read_csv(p)
        t_read = time.perf_counter() - t
        t = time.perf_counter()
        roles = g.classify_columns(rows, cols)
        t_cls = time.perf_counter() - t
        t = time.perf_counter()
        shape = g.detect_shape(rows, "startDate", roles=roles)
        t_shape = time.perf_counter() - t
        t = time.perf_counter()
        b = g.group_diff_bootstrap(rows, "neutralSite", "margin", "False", "True", cluster="venueId", iters=2000)
        t_boot = time.perf_counter() - t
    print(f"{len(rows):,} rows x {len(cols)} columns")
    print(f"read_csv           {t_read:6.2f} s")
    print(f"classify_columns   {t_cls:6.2f} s")
    print(f"detect_shape       {t_shape:6.2f} s   -> {shape['shape']}, entity {shape['entity_cols']}")
    print(f"group_diff_boot    {t_boot:6.2f} s   (2,000 draws over {b['n_units']} venues)")
    print("roles:", {r: sum(1 for v in roles.values() if v == r) for r in sorted(set(roles.values()))})


if __name__ == "__main__":
    main()
