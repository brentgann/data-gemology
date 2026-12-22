"""Regression tests for skills/scratch-test/scripts/scratch.py.

Every fixture is synthetic and written to a temp folder at test time.
"""

import csv
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "scratch-test" / "scripts" / "scratch.py"


def write(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def run(*args):
    p = subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def hardness(out):
    for line in out.splitlines():
        if line.startswith("**Hardness:"):
            return line
    return ""


def scratch_row(out, name):
    """The verdict column of one table row."""
    for line in out.splitlines():
        if line.startswith(f"| {name}"):
            return [c.strip() for c in line.strip("|").split("|")]
    return None


def players(rng, effect):
    """Players with their own skill. Weak players play mostly tier C, strong ones mostly league.

    effect is the true tier C penalty for the same player.
    """
    rows = []
    start = date(2023, 1, 1)
    for p in range(80):
        skill = rng.gauss(0, 3)
        weak = skill > 0
        n_c, n_l = (12, 4) if weak else (4, 12)
        for tier, n in (("C", n_c), ("L", n_l)):
            for _ in range(n):
                d = start + timedelta(days=rng.randrange(700))
                y = skill + (effect if tier == "C" else 0) + rng.gauss(0, 2)
                rows.append((tier, f"P{p:03d}", f"E{rng.randrange(60):02d}", d.isoformat(), round(y, 3)))
    return rows


class ScratchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_composition_artifact_is_caught_by_the_within_unit_scratch(self):
        path = self.dir / "composition.csv"
        write(path, ["tier", "player", "event", "date", "to_par"], players(random.Random(29), effect=0.0))
        code, out = run(path, "--group", "tier", "--outcome", "to_par", "--a", "C", "--b", "L",
                        "--date", "date", "--unit-id", "player")
        self.assertEqual(code, 0, out)
        row = scratch_row(out, "Within the same player")
        self.assertIsNotNone(row, out)
        self.assertEqual(row[4], "breaks")
        self.assertIn("80 players", row[5])
        self.assertIn("Hardness: Breaks", hardness(out))
        self.assertNotIn("every scratch", hardness(out))
        self.assertIn("which players are in each group", out)
        # The baseline gap itself is large and survives the old scratches.
        self.assertEqual(scratch_row(out, "Bootstrap 95% interval, rows")[4], "holds")

    def test_real_effect_holds_within_unit(self):
        path = self.dir / "real.csv"
        write(path, ["tier", "player", "event", "date", "to_par"], players(random.Random(29), effect=6.0))
        code, out = run(path, "--group", "tier", "--outcome", "to_par", "--a", "C", "--b", "L",
                        "--date", "date", "--unit-id", "player")
        self.assertEqual(code, 0, out)
        self.assertEqual(scratch_row(out, "Within the same player")[4], "holds")
        self.assertNotIn("Breaks", hardness(out))

    def test_unit_alone_does_not_run_within_unit_but_names_the_column(self):
        # v1.1 round 1 silently ran within-unit on --unit. Now --unit means leave-one-out and the unit
        # bootstrap only, and the script names the column with the most units in both groups.
        path = self.dir / "composition.csv"
        write(path, ["tier", "player", "event", "date", "to_par"], players(random.Random(29), effect=0.0))
        code, out = run(path, "--group", "tier", "--outcome", "to_par", "--a", "C", "--b", "L", "--unit", "event")
        self.assertEqual(code, 0, out)
        self.assertIsNone(scratch_row(out, "Within the same"))
        self.assertIn("pass --unit-id player", out)

    def test_within_unit_counts_units_not_rows(self):
        path = self.dir / "composition.csv"
        write(path, ["tier", "player", "event", "date", "to_par"], players(random.Random(29), effect=0.0))
        code, out = run(path, "--group", "tier", "--outcome", "to_par", "--a", "C", "--b", "L", "--unit-id", "player")
        self.assertEqual(code, 0, out)
        row = scratch_row(out, "Within the same player")
        self.assertRegex(row[1], r"^\d+ players$")
        self.assertEqual(row[1], row[2])

    def test_few_units_with_a_sizable_gap_is_inconclusive_not_breaks(self):
        # Majette N2: 25 events, within-event gap about 40% of the baseline, interval just spans zero.
        # Eight events have both kinds of rows; their own gaps average +1.5 with a wide spread.
        rng = random.Random(41)
        rows = []
        for e, d in enumerate((6, -6, 5, -5, 4, -4, 3, -3)):
            base_e = rng.gauss(0, 3.0)
            rows += [("1", f"p{e}", round(base_e + 1.5 + d, 3)) for _ in range(4)]
            rows += [("0", f"p{e}", round(base_e, 3)) for _ in range(4)]
        # The rest of the gap is composition: windy events are simply other events.
        for e in range(40):
            windy = e % 2 == 1
            rows += [("1" if windy else "0", f"u{e}", round(rng.gauss(4.0 if windy else 0.0, 1.0), 3)) for _ in range(20)]
        path = self.dir / "fewunits.csv"
        write(path, ["windy", "event", "to_par"], rows)
        code, out = run(path, "--group", "windy", "--outcome", "to_par", "--a", "1", "--b", "0", "--unit-id", "event")
        self.assertEqual(code, 0, out)
        row = scratch_row(out, "Within the same event")
        self.assertEqual(row[4], "inconclusive", out)
        self.assertNotIn("Breaks", hardness(out))
        self.assertNotIn("the gap disappears", out)
        self.assertIn("8 events", row[1])

    def test_scratch_just_under_the_bar_is_not_holds(self):
        # Football #6: +1.662 against a +1.665 bar was called holds. Same sign and over half the
        # baseline, but under the smallest gap worth calling real, is weakens.
        rng = random.Random(43)
        ya = [round(rng.gauss(2.0, 1.0), 4) for _ in range(800)]
        yb = [round(rng.gauss(0.0, 1.0), 4) for _ in range(800)]
        path = self.dir / "bar.csv"
        write(path, ["g", "y"], [("a", y) for y in ya] + [("b", y) for y in yb])
        code, out = run(path, "--group", "g", "--outcome", "y", "--a", "a", "--b", "b", "--min-effect", "1.99")
        self.assertEqual(code, 0, out)
        self.assertIn("is at least +1.99", out)
        for r in out.splitlines():
            if r.startswith("| ") and not r.startswith("| Scratch") and not r.startswith("|---"):
                cells = [c.strip() for c in r.strip("|").split("|")]
                try:
                    dv = float(cells[3])
                except ValueError:
                    continue
                if 0 < dv < 1.99:
                    self.assertNotEqual(cells[4], "holds", r)

    def test_alt_takes_a_comma_list(self):
        path = self.dir / "alt.csv"
        rng = random.Random(47)
        rows = [("a" if i % 2 else "b", rng.random() + (1 if i % 2 else 0), rng.random(), rng.random()) for i in range(200)]
        write(path, ["g", "y", "y2", "y3"], rows)
        code, out = run(path, "--group", "g", "--outcome", "y", "--alt", "y2,y3")
        self.assertEqual(code, 0, out)
        self.assertIsNotNone(scratch_row(out, "Outcome defined as y2"))
        self.assertIsNotNone(scratch_row(out, "Outcome defined as y3"))

    def test_cluster_bootstrap_catches_a_gap_that_is_only_event_noise(self):
        # Six events a side, each with its own shared offset; no true difference between the groups.
        offs_a = [2.0, -1.0, 1.5, -0.5, 0.8, 0.2]
        offs_b = [-2.0, 1.0, -1.5, 0.5, -0.8, -0.2]
        rng = random.Random(31)
        rows = []
        for g, offs in (("a", offs_a), ("b", offs_b)):
            for i, off in enumerate(offs):
                rows += [(g, f"{g}{i}", round(off + rng.gauss(0, 1), 3)) for _ in range(100)]
        path = self.dir / "events.csv"
        write(path, ["group", "event", "y"], rows)
        code, out = run(path, "--group", "group", "--outcome", "y", "--cluster", "event")
        self.assertEqual(code, 0, out)
        self.assertIn("Independent units: 12 event clusters (1,200 rows)", out)
        self.assertEqual(scratch_row(out, "Bootstrap 95% interval, rows")[4], "holds")
        self.assertEqual(scratch_row(out, "Bootstrap 95% interval, whole event clusters")[4], "breaks")
        self.assertIn("Hardness: Breaks", hardness(out))

    def test_tiny_gap_is_within_noise_even_when_the_interval_excludes_zero(self):
        rng = random.Random(37)
        rows = [("a", round(rng.gauss(0.03, 1), 4)) for _ in range(40000)]
        rows += [("b", round(rng.gauss(0.0, 1), 4)) for _ in range(40000)]
        path = self.dir / "tiny.csv"
        write(path, ["group", "y"], rows)
        code, out = run(path, "--group", "group", "--outcome", "y", "--iterations", "300")
        self.assertEqual(code, 0, out)
        self.assertIn("Smallest gap worth calling real", out)
        self.assertEqual(scratch_row(out, "Bootstrap 95% interval, rows")[4], "breaks")
        self.assertIn("Hardness: Breaks", hardness(out))

    # ---- kept: what worked in v1.0 ----

    def test_clean_effect_holds_under_every_scratch(self):
        rng = random.Random(41)
        start = date(2024, 1, 1)
        rows = []
        for g, m in (("West", 110.0), ("East", 100.0)):
            for i in range(1500):
                d = start + timedelta(days=rng.randrange(365))
                rows.append((g, f"S{rng.randrange(40):02d}", d.isoformat(), round(rng.gauss(m, 15), 2)))
        path = self.dir / "orders.csv"
        write(path, ["region", "store", "date", "order_value"], rows)
        code, out = run(path, "--group", "region", "--outcome", "order_value", "--a", "West", "--b", "East",
                        "--date", "date", "--unit", "store")
        self.assertEqual(code, 0, out)
        self.assertIn("Holds under every scratch", hardness(out))

    def test_one_store_carrying_the_gap_is_caught(self):
        rng = random.Random(43)
        rows = []
        for g in ("West", "East"):
            for s in range(10):
                store = f"{g[0]}{s:02d}"
                m = 400.0 if store == "W07" else 100.0
                rows += [(g, store, round(rng.gauss(m, 15), 2)) for _ in range(150)]
        path = self.dir / "onestore.csv"
        write(path, ["region", "store", "order_value"], rows)
        code, out = run(path, "--group", "region", "--outcome", "order_value", "--a", "West", "--b", "East", "--unit", "store")
        self.assertEqual(code, 0, out)
        self.assertNotIn("every scratch", hardness(out))
        self.assertIn("W07", out)


if __name__ == "__main__":
    unittest.main()
