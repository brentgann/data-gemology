"""Regression tests for skills/disclose-the-treatments/scripts/treatment_scan.py.

Fixtures are synthetic and built here at test time. Each defect test fails on
v1.0 behavior; the keep tests hold the v1.0 planted detections.
Run with: python3 -I tests/run_tests.py disclose
"""

import csv
import math
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "disclose-the-treatments" / "scripts" / "treatment_scan.py"


def write(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)


def run(path, *args):
    p = subprocess.run([sys.executable, "-I", str(SCRIPT), str(path), *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise AssertionError(p.stderr)
    return p.stdout


def section(out, title):
    body = out.split(f"## {title}", 1)[1].split("\n## ", 1)[0]
    return [ln for ln in body.splitlines() if ln.startswith("- **")]


def flagged(out, col, check=None):
    return [ln for ln in section(out, "Suspected treatments")
            if ln.startswith(f"- **{col}**") and (check is None or f": {check}:" in ln)]


def noted(out, col, check):
    return [ln for ln in section(out, "Checked, below threshold")
            if ln.startswith(f"- **{col}**") and f": {check}:" in ln]


class TestDefects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        rnd = random.Random(7)

        # Betting lines: one row per game, sorted by score, no time column.
        # Spreads are posted in halves; a median of two books lands on quarters.
        cls.lines = d / "lines.csv"
        rows = []
        gid = 400000000
        for i in range(2000):
            gid += rnd.randint(1, 900)
            books = [rnd.randint(-60, 60) / 2 for _ in range(rnd.choice([1, 1, 1, 2, 3]))]
            if len(books) == 2 and rnd.random() < 0.5:
                books[1] = books[0] + 0.5
            spread = sorted(books)[len(books) // 2] if len(books) % 2 else sum(books) / 2
            rows.append([gid, rnd.randint(0, 70), rnd.randint(0, 60), spread])
        rows.sort(key=lambda r: r[1])
        write(cls.lines, ["id", "homePoints", "awayPoints", "spread_median"], rows)
        cls.l = run(cls.lines)

        # Rounds: many players per date, sorted by finishing place within each
        # event. Weather joined per date. rating_now is today's rating on every row.
        cls.rounds = d / "rounds.csv"
        players = [f"Player {i}" for i in range(120)]
        rating_now = {p: rnd.randint(750, 1050) for p in players}
        rows = []
        day = date(2021, 3, 7)
        for e in range(60):
            day += timedelta(days=7)
            temp = round(rnd.uniform(5, 35), 1)
            field = rnd.sample(players, 40)
            scored = []
            for p in field:
                total = 54 + rnd.randint(-8, 20)
                scored.append((total, p))
            scored.sort()
            for total, p in scored:
                rr = 1000 - (total - 54) * 10 + rnd.randint(-3, 3)
                cloud = rnd.choice([0, 100]) if rnd.random() < 0.3 else round(rnd.uniform(1, 99), 1)
                rows.append([e, day.isoformat(), p, rating_now[p], rr, total, total - 54, temp, cloud])
        write(cls.rounds, ["event", "date", "player", "rating_now", "round_rating", "total", "to_par",
                           "wx_temperature", "wx_cloud_cover"], rows)
        cls.r = run(cls.rounds, "--time", "date")

        # Games: attendance piles at 0 for games nobody counted.
        cls.games = d / "games.csv"
        rows = []
        for i in range(1500):
            att = 0 if rnd.random() < 0.03 else rnd.randint(8000, 100000)
            rows.append([(date(2020, 9, 1) + timedelta(days=i // 10)).isoformat(), f"Team {i % 60}", att])
        write(cls.games, ["gameDate", "homeTeam", "attendance"], rows)
        cls.g = run(cls.games, "--time", "gameDate")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_no_fill_or_interp_on_unordered_rows(self):
        self.assertEqual(flagged(self.l, "homePoints"), [])
        self.assertIn("| homePoints | fill, interp, smooth | no --time column", self.l)

    def test_no_coverage_finding_from_an_id(self):
        self.assertEqual(flagged(self.l, "id"), [])
        self.assertIn("| id | value checks |", self.l)

    def test_no_order_checks_across_entities_on_a_panel(self):
        for c in ("total", "to_par", "round_rating", "wx_temperature", "event"):
            for check in ("fill", "interp", "smooth"):
                self.assertEqual(flagged(self.r, c, check), [], (c, check))

    def test_weather_joined_per_date_is_a_note_not_fill(self):
        self.assertEqual(flagged(self.r, "wx_temperature"), [])
        self.assertEqual(len(noted(self.r, "wx_temperature", "per-time")), 1)

    def test_bounded_limits_are_not_clipping(self):
        self.assertEqual(flagged(self.r, "wx_cloud_cover", "clip"), [])

    def test_zero_pile_far_below_the_range_is_a_placeholder(self):
        # cfb v1.1 rerun #8: attendance zeros were still labeled "clip". Every
        # other value here is 8,000 or more, so 0 is standing in for "not counted".
        self.assertEqual(flagged(self.g, "attendance", "clip"), [])
        hits = flagged(self.g, "attendance", "zero placeholder")
        self.assertEqual(len(hits), 1, section(self.g, "Suspected treatments"))
        self.assertIn("0 likely means not recorded", hits[0])
        self.assertIn("spot-the-synthetic", hits[0])

    def test_zero_pile_at_the_low_end_of_the_range_stays_clip(self):
        # A count whose real values start at 1 or 2: a pile at 0 is a floor, not a placeholder.
        rnd = random.Random(4)
        rows = [[(date(2024, 1, 1) + timedelta(days=i)).isoformat(),
                 0 if rnd.random() < 0.05 else rnd.randint(1, 30)] for i in range(600)]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "orders.csv"
            write(p, ["day", "orders"], rows)
            out = run(p, "--time", "day")
        self.assertEqual(flagged(out, "orders", "zero placeholder"), [])

    def test_entity_guess_skips_near_unique_columns(self):
        # pdga v1.1 rerun N5: with no --entity it picked `scores` (one row each).
        self.assertIn("Shape: panel (player by date; guessed player", self.r)
        self.assertIn("pass --entity to choose", self.r)

    def test_entity_guess_never_picks_a_one_row_per_value_column(self):
        rnd = random.Random(8)
        rows = []
        for e in range(40):
            day = (date(2022, 1, 1) + timedelta(days=7 * e)).isoformat()
            for p in rnd.sample(range(60), 25):
                for rd in (1, 2):
                    rows.append([day, f"{rnd.randint(40, 70)}-{e}-{p}-{rd}", f"Player {p}", rnd.randint(40, 70)])
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "two_rounds.csv"
            write(path, ["date", "scores", "player", "total"], rows)
            out = run(path, "--time", "date")
        self.assertIn("guessed player", out)
        self.assertIn("share a date with another row of the same value", out)
        self.assertNotIn("guessed scores", out)

    def test_averaged_quarter_points_found(self):
        hits = flagged(self.l, "spread_median", "averaged")
        self.assertEqual(len(hits), 1, section(self.l, "Suspected treatments"))
        self.assertIn(".25", hits[0])

    def test_snapshot_rating_found(self):
        hits = flagged(self.r, "rating_now", "snapshot")
        self.assertEqual(len(hits), 1, section(self.r, "Suspected treatments"))
        self.assertIn("player", hits[0])
        self.assertEqual(flagged(self.r, "round_rating", "snapshot"), [])

    def test_shape_and_roles_are_printed(self):
        self.assertIn("Roles: ", self.r)
        self.assertIn("Shape: panel", self.r)
        self.assertIn("Shape: unordered", self.l)


class TestKeeps(unittest.TestCase):
    def test_planted_series_treatments(self):
        rnd = random.Random(5)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "daily.csv"
            rows = []
            day = date(2023, 1, 1)
            raw = [100 + 10 * math.sin(i / 20) + rnd.gauss(0, 3) for i in range(1000)]
            smooth = [sum(raw[max(0, i - 6):i + 1]) / len(raw[max(0, i - 6):i + 1]) for i in range(1000)]
            mean_rev = 0
            vals = [round(rnd.gauss(200, 40), 2) for _ in range(1000)]
            mean_rev = round(sum(vals) / len(vals), 2)
            for i in range(1000):
                sales = round(raw[i], 2)
                if 300 <= i < 310:
                    sales = round(raw[299], 2)              # forward fill
                level = round(50 + i * 0.1 + rnd.gauss(0, 2), 2)
                if 500 <= i < 512:
                    level = round(50 + 500 * 0.1 + (i - 500) * 0.5, 2)   # interpolated
                capped = min(round(rnd.gauss(100, 30), 2), 150.0)
                revenue = mean_rev if i % 15 == 0 else vals[i]
                price = round(rnd.uniform(10, 100), 2) if i % 3 else round(rnd.uniform(10, 100), 6)
                rows.append([(day + timedelta(days=i)).isoformat(), sales, round(smooth[i], 4), level, capped,
                             revenue, price, 1000 + 5 * i])
            write(p, ["date", "sales", "smoothed", "level", "capped", "revenue", "price", "ticket_seq"], rows)
            out = run(p, "--time", "date")
        self.assertIn("Shape: series", out)
        self.assertEqual(len(flagged(out, "sales", "fill")), 1, section(out, "Suspected treatments"))
        self.assertEqual(len(flagged(out, "level", "interp")), 1)
        self.assertEqual(len(flagged(out, "smoothed", "smooth")), 1)
        self.assertEqual(flagged(out, "sales", "smooth"), [])
        self.assertEqual(len(flagged(out, "capped", "clip")), 1)
        self.assertEqual(len(flagged(out, "revenue", "impute")), 1)
        self.assertEqual(len(flagged(out, "price", "precision")), 1)
        self.assertEqual(len(flagged(out, "(file)", "no-missing")), 1)
        self.assertEqual(len(flagged(out, "(file)", "round-n")), 1)

    def test_fill_found_within_one_entity_of_a_panel(self):
        rnd = random.Random(9)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sensors.csv"
            rows = []
            for s in range(6):
                for i in range(200):
                    v = round(20 + rnd.gauss(0, 2), 2)
                    if s == 2 and 50 <= i < 70:
                        v = 21.37
                    rows.append([(date(2024, 1, 1) + timedelta(days=i)).isoformat(), f"sensor-{s}", v])
            rnd.shuffle(rows)
            write(p, ["date", "sensor", "temp"], rows)
            out = run(p, "--time", "date")
        self.assertIn("Shape: panel (sensor by date; guessed sensor", out)
        hits = flagged(out, "temp", "fill")
        self.assertEqual(len(hits), 1, out)
        self.assertIn("within each sensor", hits[0])

    def test_quota_and_every_nth_sample(self):
        rnd = random.Random(2)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sample.csv"
            rows = [[f"region-{i % 4}", 1000 + 5 * i, round(rnd.uniform(1, 9), 2)] for i in range(400)]
            write(p, ["region", "ticket_seq", "score"], rows)
            out = run(p)
        self.assertEqual(len(flagged(out, "region", "quota")), 1)
        hits = flagged(out, "ticket_seq", "coverage")
        self.assertEqual(len(hits), 1, out)
        self.assertIn("every-5th", hits[0])


if __name__ == "__main__":
    unittest.main()
