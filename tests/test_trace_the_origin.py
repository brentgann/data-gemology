"""Regression tests for skills/trace-the-origin/scripts/origin_scan.py.

Fixtures are synthetic and built here at test time. Each defect test fails on
v1.0 behavior; the keep tests hold the v1.0 planted detections.
Run with: python3 -I tests/run_tests.py trace
"""

import csv
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "trace-the-origin" / "scripts" / "origin_scan.py"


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


def findings(out, col):
    body = out.split("## Changes over time", 1)[1].split("\n## ", 1)[0]
    return [ln for ln in body.splitlines() if ln.startswith(f"- **{col}**")]


def steady(out):
    for ln in out.splitlines():
        if ln.startswith("Steady across the range"):
            return ln
    return ""


def build(path, seed=7):
    """One row per game, dated by season start. Attendance starts in 2003, is 0
    (not recorded) for most of 2005 and all of 2008-2009, and drops to a lower
    level from 2022 when small venues join. A win probability starts in 2010 and
    steps down in 2014. 200 conferences, a free-text note, a source code that
    switches in 2015, and a volume step in 2021."""
    rnd = random.Random(seed)
    confs = [f"Conf {i}" for i in range(200)]
    rows = []
    for year in range(2000, 2026):
        n = 300 if year < 2021 else 600
        for g in range(n):
            if year < 2003:
                att = ""
            elif year == 2005 and rnd.random() < 0.9:
                att = 0
            elif year in (2008, 2009):
                att = 0
            elif rnd.random() < 0.02:
                att = 0
            elif year >= 2022 and rnd.random() < 0.45:
                att = rnd.randint(3000, 15000)
            else:
                att = rnd.randint(30000, 55000)
            if year < 2010:
                wp = ""
            else:
                wp = f"{min(1, max(0, rnd.gauss(0.73 if year < 2014 else 0.61, 0.15))):.4f}"
            src = "feed-a" if year < 2015 else "feed-b"
            note = " ".join(rnd.choice(["rain", "late", "kickoff", "delayed", "moved", "neutral", "rivalry", "bowl",
                                        "makeup", "game", "weather", "storm"]) for _ in range(6)) + f" #{rnd.randint(1, 10 ** 6)}"
            rows.append([f"{year}-09-01", rnd.choice(confs), att, wp, src, note])
    write(path, ["seasonDate", "homeConference", "attendance", "winProbability", "source", "notes"], rows)


class TestOrigin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.tmp.name) / "games.csv"
        build(cls.path)
        cls.y = run(cls.path, "--time", "seasonDate", "--period", "year")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    # Defects

    def test_period_year(self):
        self.assertIn("Grouped by year: 26 periods.", self.y)
        self.assertIn("`2004`", self.y)

    def test_zero_as_unknown(self):
        hits = [f for f in findings(self.y, "attendance") if "zero-as-unknown" in f]
        self.assertEqual(len(hits), 1, findings(self.y, "attendance"))
        self.assertIn("2005 (", hits[0])
        self.assertIn("2008 to 2009", hits[0])
        self.assertIn("nonzero again from 2010", hits[0])

    def test_second_level_shift_is_caught(self):
        hits = [f for f in findings(self.y, "attendance") if "level step" in f]
        self.assertTrue(any("between 2021 and 2022" in h for h in hits), findings(self.y, "attendance"))

    def test_unanalyzed_columns_are_never_steady(self):
        line = steady(self.y)
        self.assertNotIn("notes", line)
        self.assertIn("| notes |", self.y)
        if "homeConference" in line:
            self.assertIn("homeConference (200 values;", line)
        else:
            self.assertTrue(findings(self.y, "homeConference"))

    def test_roles_are_printed(self):
        self.assertIn("Roles: ", self.y)

    # Keeps

    def test_starts_and_stops_being_filled(self):
        self.assertTrue(any("starts being filled in 2003" in f for f in findings(self.y, "attendance")))
        self.assertTrue(any("starts being filled in 2010" in f for f in findings(self.y, "winProbability")))

    def test_level_step_in_a_probability(self):
        hits = findings(self.y, "winProbability")
        self.assertTrue(any("level step between 2013 and 2014" in h for h in hits), hits)

    def test_new_and_gone_category_values(self):
        hits = findings(self.y, "source")
        self.assertTrue(any("new value 'feed-b' first appears 2015-09-01" in h for h in hits), hits)
        self.assertTrue(any("value 'feed-a' last appears 2014-09-01" in h for h in hits), hits)

    def test_volume_step(self):
        hits = findings(self.y, "(rows)")
        self.assertTrue(any("volume step between 2020 and 2021" in h for h in hits), hits)

    def test_mark_table_and_quarter_period_still_work(self):
        out = run(self.path, "--time", "seasonDate", "--period", "quarter", "--mark", "2015-01-01")
        self.assertIn("## Before and after 2015-01-01", out)
        self.assertIn("| source | top 'feed-a', 0% blank | top 'feed-b', 0% blank |", out)

    def test_stops_being_filled(self):
        rnd = random.Random(3)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "daily.csv"
            rows = []
            for m in range(1, 13):
                for day in range(1, 29):
                    rows.append([f"2025-{m:02d}-{day:02d}", round(rnd.gauss(50, 5), 2),
                                 "" if m > 8 else f"tag{rnd.randint(1, 3)}"])
            write(p, ["date", "amount", "utm"], rows)
            out = run(p, "--time", "date")
        self.assertTrue(any("stops being filled after 2025-08" in f for f in findings(out, "utm")))
        self.assertIn("amount", steady(out))


def build_season_feed(path, seed=11):
    """A sports feed shaped like the v1.1 football rerun: fall seasons 2010-2025
    with a few January bowl games, rows already scheduled for after --asof,
    120 conferences (one leaves after 2015, one joins in 2018), a spring 2021
    season, attendance that drops in 2024 as small venues join, and a completed
    flag that's true in all but three rows."""
    rnd = random.Random(seed)
    confs = [f"Conf {i}" for i in range(118)]
    rows = []
    for season in range(2010, 2026):
        n = 400 if season < 2024 else 800
        for g in range(n):
            month = 9 + g * 4 // n
            day = 1 + g % 28
            if season <= 2015 and g % 13 == 0:
                conf = "Big Old"
            elif season >= 2018 and g % 13 == 0:
                conf = "New League"
            else:
                conf = rnd.choice(confs)
            att = rnd.randint(30000, 55000) if (season < 2024 or g % 2) else rnd.randint(3000, 15000)
            done = 0 if (season == 2025 and g < 3) else 1
            rows.append([f"{season}-{month:02d}-{day:02d}", "regular", conf, rnd.choice(["fbs", "fcs"]),
                         att, done, 0, season])
        for b in range(6):
            rows.append([f"{season + 1}-01-0{b + 1}", "postseason", rnd.choice(confs), "fbs",
                         rnd.randint(60000, 75000), 1, 1, season])
        if season == 2020:
            for g in range(60):
                rows.append([f"2021-03-{1 + g % 28:02d}", "spring_regular", rnd.choice(confs), "fcs",
                             rnd.randint(3000, 9000), 1, 0, season])
    for b in range(20):
        rows.append([f"2026-12-{12 + b:02d}" if b < 19 else "2027-01-02", "postseason", rnd.choice(confs), "fbs",
                     "", 0, 1, 2026])
    write(path, ["startDate", "seasonType", "conference", "classification", "attendance", "completed",
                 "neutralSite", "season"], rows)


class TestOriginEdges(unittest.TestCase):
    """Round 2: the edges of the data, conferences that come and go, a category
    that isn't a year, and a level shift a seasonal quarter view hides."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.tmp.name) / "feed.csv"
        build_season_feed(cls.path)
        cls.y = run(cls.path, "--time", "startDate", "--period", "year", "--asof", "2026-12-10")
        cls.q = run(cls.path, "--time", "startDate", "--period", "quarter", "--asof", "2026-12-10")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_scheduled_rows_are_reported_once_and_left_out(self):
        self.assertIn("Scheduled: 20 rows are dated after 2026-12-10", self.y)
        for col in ("neutralSite", "completed", "attendance"):
            self.assertFalse([f for f in findings(self.y, col) if "2027" in f], findings(self.y, col))

    def test_thin_last_period_is_not_a_step(self):
        # 2026 holds only the six January bowls, all at neutral sites.
        hits = [f for f in findings(self.y, "neutralSite") if "between 2025 and 2026" in f]
        self.assertFalse(hits, findings(self.y, "neutralSite"))

    def test_values_in_use_at_the_end_dont_end(self):
        self.assertFalse([f for f in findings(self.y, "classification") if "last appears" in f],
                         findings(self.y, "classification"))

    def test_small_share_wobble_is_not_a_step(self):
        self.assertFalse([f for f in findings(self.y, "completed") if "level" in f], findings(self.y, "completed"))

    def test_many_valued_category_tracks_values_that_come_and_go(self):
        hits = findings(self.y, "conference")
        self.assertTrue(any("leave before the end" in h and "'Big Old' last 2015" in h for h in hits), hits)
        self.assertTrue(any("enter after the start" in h and "'New League' from 2018" in h for h in hits), hits)
        self.assertNotIn("conference", steady(self.y))

    def test_season_type_is_not_year_like(self):
        hits = findings(self.y, "seasonType")
        self.assertTrue(any("new value 'spring_regular' first appears 2021-03-01" in h for h in hits), hits)
        self.assertTrue(any("'spring_regular' last appears" in h for h in hits), hits)
        self.assertNotIn("| seasonType |", self.y)
        self.assertIn("| season | new and gone values | year-like", self.y)

    def test_level_drop_caught_by_year(self):
        hits = findings(self.y, "attendance")
        self.assertTrue(any("level step between 2023 and 2024" in h for h in hits), hits)

    def test_level_drop_caught_in_a_seasonal_quarter_view(self):
        hits = findings(self.q, "attendance")
        self.assertTrue(any("level" in h and "between 2023 and 2024" in h for h in hits), hits)


if __name__ == "__main__":
    unittest.main()
