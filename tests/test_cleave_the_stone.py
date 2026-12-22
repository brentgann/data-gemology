"""Regression tests for skills/cleave-the-stone/scripts/cleave.py.

Every fixture is synthetic and written to a temp folder at test time.
"""

import csv
import random
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "cleave-the-stone" / "scripts" / "cleave.py"


def write(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def run(*args):
    p = subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def section(out, title):
    """Text from a ## heading to the next ## heading."""
    m = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", out, re.S | re.M)
    return m.group(1) if m else ""


class CleaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    # ---- kept: planted structure is found, noise isn't ----

    def test_planted_threshold_is_found(self):
        rng = random.Random(51)
        rows = []
        for _ in range(2000):
            x = rng.uniform(0, 100)
            rows.append((round(x, 2), int(rng.random() < (0.2 if x < 60 else 0.6))))
        path = self.dir / "thr.csv"
        write(path, ["tenure", "churned"], rows)
        code, out = run("threshold", path, "--driver", "tenure", "--outcome", "churned")
        self.assertEqual(code, 0, out)
        body = section(out, "Thresholds")
        self.assertNotIn("None found", body)
        cut = float(re.search(r"(?m)^\| (\d+(?:\.\d+)?) \|", body).group(1))
        self.assertTrue(55 <= cut <= 65, cut)
        self.assertIn("(rows)", out)

    def test_noise_has_no_threshold(self):
        rng = random.Random(53)
        rows = [(round(rng.uniform(0, 100), 2), round(rng.gauss(0, 1), 3)) for _ in range(2000)]
        path = self.dir / "noise.csv"
        write(path, ["x", "y"], rows)
        code, out = run("threshold", path, "--driver", "x", "--outcome", "y")
        self.assertEqual(code, 0, out)
        self.assertIn("None found", section(out, "Thresholds"))

    def test_straight_line_is_not_cut(self):
        rng = random.Random(55)
        rows = []
        for _ in range(2000):
            x = rng.uniform(0, 20)
            rows.append((round(x, 2), round(0.3 * x + rng.gauss(0, 1), 3)))
        path = self.dir / "line.csv"
        write(path, ["wind", "to_par"], rows)
        code, out = run("threshold", path, "--driver", "wind", "--outcome", "to_par")
        self.assertEqual(code, 0, out)
        self.assertIn("None found", section(out, "Thresholds"))
        self.assertIn("moves gradually", out)

    def test_planted_change_point_is_found_and_noise_is_not(self):
        rng = random.Random(57)
        start = date(2024, 1, 1)
        shift = [((start + timedelta(days=i)).isoformat(), round(rng.gauss(100 if i < 200 else 120, 5), 2)) for i in range(365)]
        flat = [((start + timedelta(days=i)).isoformat(), round(rng.gauss(100, 5), 2)) for i in range(365)]
        p1, p2 = self.dir / "shift.csv", self.dir / "flat.csv"
        write(p1, ["date", "value"], shift)
        write(p2, ["date", "value"], flat)
        code, out = run("changepoints", p1, "--date", "date", "--value", "value", "--period", "week")
        self.assertEqual(code, 0, out)
        body = section(out, "Change points")
        self.assertNotIn("None found", body)
        self.assertRegex(body, r"2024-07")
        code, out = run("changepoints", p2, "--date", "date", "--value", "value", "--period", "week")
        self.assertEqual(code, 0, out)
        self.assertIn("None found", section(out, "Change points"))

    def test_carryover_note_names_the_period(self):
        # Football #9: yearly change points said "week-to-week carryover".
        rng = random.Random(59)
        rows = [(date(2001 + y, 9, 1).isoformat(), round(rng.gauss(10, 2), 2)) for y in range(25) for _ in range(30)]
        path = self.dir / "yearly.csv"
        write(path, ["date", "value"], rows)
        code, out = run("changepoints", path, "--date", "date", "--value", "value", "--period", "year")
        self.assertEqual(code, 0, out)
        self.assertIn("year-to-year carryover", out)
        self.assertNotIn("week-to-week", out)

    def test_planted_breaks_and_clusters_are_found_and_noise_is_not(self):
        rng = random.Random(59)
        bimodal = [(round(rng.gauss(20, 4), 2),) for _ in range(800)] + [(round(rng.gauss(80, 4), 2),) for _ in range(800)]
        unimodal = [(round(rng.gauss(50, 10), 2),) for _ in range(1600)]
        p1, p2 = self.dir / "bi.csv", self.dir / "uni.csv"
        write(p1, ["v"], bimodal)
        write(p2, ["v"], unimodal)
        code, out = run("breaks", p1, "--col", "v")
        self.assertEqual(code, 0, out)
        self.assertNotRegex(out, r"(?m)^None\.")
        code, out = run("breaks", p2, "--col", "v")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"(?m)^None\.")

        blobs = []
        for cx, cy in ((0, 0), (10, 0), (5, 9)):
            blobs += [(round(rng.gauss(cx, 1), 3), round(rng.gauss(cy, 1), 3)) for _ in range(300)]
        cloud = [(round(rng.gauss(0, 1), 3), round(rng.gauss(0, 1), 3)) for _ in range(900)]
        p3, p4 = self.dir / "blobs.csv", self.dir / "cloud.csv"
        write(p3, ["a", "b"], blobs)
        write(p4, ["a", "b"], cloud)
        code, out_blobs = run("clusters", p3, "--cols", "a,b")
        self.assertEqual(code, 0, out_blobs)
        code, out_cloud = run("clusters", p4, "--cols", "a,b")
        self.assertEqual(code, 0, out_cloud)
        self.assertIn("Best k = 3", out_blobs)
        self.assertNotIn("No clusters worth naming", out_blobs)
        self.assertIn("No clusters worth naming", out_cloud)

    # ---- defect: shuffles treated rows as independent ----

    def test_cluster_shuffle_rejects_a_split_that_rows_alone_would_accept(self):
        # 40 events, each with one driver value shared by all its rows and its own random offset.
        # Rows within an event move together, so a row shuffle overstates the evidence.
        rng = random.Random(61)
        rows = []
        for e in range(40):
            x = round(rng.uniform(0, 20), 2)
            off = rng.gauss(0, 2.0)
            rows += [(f"E{e:02d}", x, round(off + rng.gauss(0, 1), 3)) for _ in range(100)]
        path = self.dir / "events.csv"
        write(path, ["event", "wind", "to_par"], rows)
        code, out_cl = run("threshold", path, "--driver", "wind", "--outcome", "to_par", "--cluster", "event")
        self.assertEqual(code, 0, out_cl)
        self.assertIn("40 event clusters from 4,000 rows", out_cl)
        self.assertIn("whole event clusters", out_cl)
        self.assertIn("None found", section(out_cl, "Thresholds"))
        code, out_rows = run("threshold", path, "--driver", "wind", "--outcome", "to_par")
        self.assertEqual(code, 0, out_rows)
        self.assertIn("rows are treated as independent", out_rows)
        self.assertNotIn("None found", section(out_rows, "Thresholds"))

    def test_changepoints_collapse_each_cluster(self):
        rng = random.Random(63)
        start = date(2024, 1, 1)
        rows = []
        for e in range(52):
            d = start + timedelta(weeks=e)
            n = 500 if e == 10 else 20
            rows += [(f"E{e:02d}", d.isoformat(), round(rng.gauss(100, 5), 2)) for _ in range(n)]
        path = self.dir / "ev.csv"
        write(path, ["event", "date", "value"], rows)
        code, out = run("changepoints", path, "--date", "date", "--value", "value", "--period", "week", "--cluster", "event")
        self.assertEqual(code, 0, out)
        self.assertIn("collapsed to one value per week", out)
        self.assertIn("(52 clusters)", out)


if __name__ == "__main__":
    unittest.main()
