"""Regression tests for skills/spot-the-synthetic/scripts/synthetic_scan.py.

Fixtures are synthetic and built here at test time. Each defect test fails on
v1.0 behavior; the keep tests hold the v1.0 planted detections.
Run with: python3 -I tests/run_tests.py spot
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
SCRIPT = ROOT / "skills" / "spot-the-synthetic" / "scripts" / "synthetic_scan.py"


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


def flags(out):
    """Lines under 'Worth asking about'."""
    body = out.split("## Worth asking about", 1)[1].split("\n## ", 1)[0]
    return [ln for ln in body.splitlines() if ln.startswith("- **")]


def flagged(out, col, check=None):
    return [ln for ln in flags(out) if ln.startswith(f"- **{col}**") and (check is None or f": {check}:" in ln)]


def games_fixture(path, seed=7):
    """A football-like table: booleans, a signed margin with -1 and -9, a
    probability, a season, attendance with two venues repeating one exact
    figure, and seasons where attendance is 0 because nobody recorded it."""
    rnd = random.Random(seed)
    venues = [f"Stadium {i}" for i in range(20)]
    cap = {v: rnd.randint(20000, 100000) for v in venues}
    cols = ["id", "season", "gameDate", "neutralSite", "conferenceGame", "completed", "homeWin", "venue",
            "attendance", "margin", "homeWinProbability"]
    rows = []
    gid = 400000000
    for season in range(2010, 2024):
        d0 = date(season, 9, 1)
        for g in range(200):
            gid += rnd.randint(1, 50)
            v = rnd.choice(venues)
            if v in ("Stadium 0", "Stadium 1") and rnd.random() < 0.7:
                att = cap[v]
            else:
                att = int(cap[v] * rnd.uniform(0.5, 1.0))
            if season in (2014, 2015):
                att = 0
            elif rnd.random() < 0.01:
                att = 0
            margin = rnd.choice([-1, -9]) if rnd.random() < 0.06 else rnd.randint(-40, 40) or 3
            rows.append([gid, season, (d0 + timedelta(days=g // 30 * 7)).isoformat(),
                         1 if rnd.random() < 0.05 else 0, 1 if rnd.random() < 0.6 else 0, 0 if rnd.random() < 0.03 else 1,
                         1 if margin > 0 else 0, v, att, margin, f"{rnd.random():.6f}"])
    write(path, cols, rows)


def rounds_fixture(path, seed=11):
    """A disc-golf-like table: round, month, par, to_par with -1, weather with
    wind direction 99 inside 0-360, precipitation mostly 0, cloud cover piled at
    0 and 100, plus one bulk timestamp."""
    rnd = random.Random(seed)
    cols = ["event", "round", "month", "season", "par", "total", "to_par", "wx_wind_direction",
            "wx_precipitation", "wx_cloud_cover", "card_updated_utc"]
    rows = []
    for i in range(3000):
        par = rnd.choice([54, 56, 58, 60, 62, 64, 66, 68, 70, 72])
        to_par = -1 if rnd.random() < 0.08 else rnd.randint(-12, 25)
        wind = 99 if rnd.random() < 0.02 else rnd.randint(0, 360)
        precip = 0 if rnd.random() < 0.6 else round(rnd.uniform(0.001, 0.3), 3)
        cloud = rnd.choice([0, 100]) if rnd.random() < 0.3 else round(rnd.uniform(0.2, 99.8), 1)
        ts = "2021-10-05 14:10:13" if rnd.random() < 0.06 else \
            f"2022-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d} {rnd.randint(8, 20):02d}:{rnd.randint(0, 59):02d}:{rnd.randint(0, 59):02d}"
        rows.append([100000 + i // 40, rnd.randint(1, 3), rnd.randint(1, 12), rnd.choice([2021, 2022, 2023]), par,
                     par + to_par, to_par, wind, precip, cloud, ts])
    write(path, cols, rows)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.games = d / "games.csv"
        cls.rounds = d / "rounds.csv"
        games_fixture(cls.games)
        rounds_fixture(cls.rounds)
        cls.g = run(cls.games)
        cls.r = run(cls.rounds)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class TestDefects(Base):
    def test_boolean_zero_is_not_a_sentinel(self):
        for c in ("neutralSite", "conferenceGame", "homeWin"):
            self.assertEqual(flagged(self.g, c, "sentinel"), [], c)

    def test_signed_minus_one_and_nine_are_not_sentinels(self):
        self.assertEqual(flagged(self.g, "margin", "sentinel"), [])
        self.assertEqual(flagged(self.r, "to_par", "sentinel"), [])

    def test_no_benford_on_a_probability(self):
        self.assertEqual(flagged(self.g, "homeWinProbability", "benford"), [])
        self.assertIn("| homeWinProbability | benford |", self.g)

    def test_no_straight_lining_on_boolean_columns(self):
        self.assertNotIn("straight: ", self.g)

    def test_no_low_variance_on_a_season(self):
        self.assertEqual(flagged(self.g, "season", "low-var"), [])
        self.assertEqual(flagged(self.r, "season", "low-var"), [])

    def test_no_heaping_on_round_month_or_par(self):
        for c in ("round", "month", "par"):
            self.assertEqual(flagged(self.r, c, "heaping"), [], c)

    def test_wind_direction_99_inside_its_range_is_not_a_sentinel(self):
        self.assertEqual(flagged(self.r, "wx_wind_direction", "sentinel"), [])

    def test_weather_zeros_and_bounds_are_not_sentinels(self):
        self.assertEqual(flagged(self.r, "wx_precipitation"), [])
        self.assertEqual(flagged(self.r, "wx_cloud_cover"), [])

    def test_repeated_capacity_found_with_a_guessed_entity(self):
        hits = flagged(self.g, "attendance", "repeated")
        self.assertEqual(len(hits), 1, flags(self.g))
        self.assertIn("Stadium 0", hits[0])
        self.assertIn("Stadium 1", hits[0])
        self.assertIn("venue (guessed from the column name)", self.g)

    def test_repeated_capacity_with_entity_option(self):
        out = run(self.games, "--entity", "venue")
        self.assertEqual(len(flagged(out, "attendance", "repeated")), 1)

    def test_roles_are_printed(self):
        self.assertIn("Roles: ", self.g)
        self.assertIn("margin (signed)", self.g)
        self.assertIn("neutralSite (boolean)", self.g)


class TestKeeps(Base):
    def test_same_time_bulk_import_still_flagged(self):
        hits = flagged(self.r, "card_updated_utc", "same-time")
        self.assertEqual(len(hits), 1)
        self.assertIn("2021-10-05 14:10:13", hits[0])

    def test_zero_clustered_in_seasons_flagged(self):
        hits = flagged(self.g, "attendance", "sentinel")
        self.assertEqual(len(hits), 1, flags(self.g))
        self.assertIn("2014-2015", hits[0])

    def test_benford_declined_on_narrow_attendance(self):
        self.assertEqual(flagged(self.g, "attendance", "benford"), [])
        self.assertIn("| attendance | benford |", self.g)

    def test_planted_value_checks(self):
        rnd = random.Random(3)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "planted.csv"
            rows = []
            for i in range(1200):
                good = round(10 ** rnd.uniform(0, 4), 2)            # Benford-like
                flat = rnd.randint(100, 999) * 10 ** rnd.randint(0, 2)  # uniform first digit
                weight = rnd.choice(range(60, 200, 5)) if rnd.random() < 0.7 else rnd.randint(60, 200)
                code = -999 if i % 40 == 0 else rnd.randint(1, 500)
                name = "test" if i % 100 == 0 else f"name {rnd.randint(1, 900)}"
                dob = "1900-01-01" if i % 50 == 0 else f"{rnd.randint(1950, 2005)}-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}"
                q = [rnd.randint(1, 5) for _ in range(5)]
                if i % 8 == 0:
                    q = [3] * 5
                rows.append([i + 1, good, flat, weight, code, name, dob] + q)
            rows += rows[:10]
            write(p, ["id", "good", "flat", "weight", "code", "name", "dob", "q1", "q2", "q3", "q4", "q5"], rows)
            out = run(p, "--items", "q1,q2,q3,q4,q5")
        self.assertEqual(len(flagged(out, "flat", "benford")), 1, flags(out))
        self.assertEqual(flagged(out, "good", "benford"), [])
        self.assertEqual(len(flagged(out, "weight", "heaping")), 1)
        self.assertEqual(len(flagged(out, "code", "sentinel")), 1)
        self.assertEqual(len(flagged(out, "name", "sentinel")), 1)
        self.assertEqual(len(flagged(out, "dob", "sentinel")), 1)
        self.assertEqual(len(flagged(out, "(rows)", "straight")), 1)
        self.assertEqual(len(flagged(out, "(rows)", "duplicates")), 1)

    def test_auto_straight_lining_on_a_real_scale(self):
        rnd = random.Random(5)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "survey.csv"
            rows = []
            for i in range(400):
                q = [rnd.randint(1, 7) for _ in range(4)]
                if i % 5 == 0:
                    q = [4] * 4
                rows.append(q)
            write(p, ["a1", "a2", "a3", "a4"], rows)
            out = run(p)
        hits = flagged(out, "(rows)", "straight")
        self.assertEqual(len(hits), 1)
        self.assertIn("auto-detected", hits[0])


if __name__ == "__main__":
    unittest.main()
