"""Regression tests for skills/look-for-inclusions/scripts/inclusions.py.

One test per defect from the v1.0 evaluations, plus tests for what already
worked. Fixtures are synthetic and built into a temp dir at test time.
Run with: python3 -I tests/run_tests.py look_for_inclusions

The runtime check on a 113,000-row file lives in tests/bench_inclusions.py,
so the suite stays fast.
"""

import csv
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "look-for-inclusions" / "scripts" / "inclusions.py"
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
import make_inclusions_fixtures as fx  # noqa: E402

TODAY = "2026-12-18"


def run(*args, ok=True):
    p = subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True, timeout=120)
    if ok and p.returncode != 0:
        raise AssertionError(f"inclusions.py failed ({p.returncode}):\n{p.stderr}")
    return p.stdout if ok else p


def findings(out):
    """Table rows as (severity, check, column, rows)."""
    res = []
    for line in out.splitlines():
        m = re.match(r"\| (high|medium|low|info) \| (.*?) \| (.*?) \| ([\d,]+) \|", line)
        if m:
            res.append((m.group(1), m.group(2), m.group(3), int(m.group(4).replace(",", ""))))
    return res


def has(out, check_part, column, severity=None):
    return any(check_part in c and col == column and (severity is None or s == severity)
               for s, c, col, _ in findings(out))


def no_findings(out):
    m = re.search(r"No findings in: (.*)", out)
    return [c.strip() for c in m.group(1).split(",")] if m else []


class InclusionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        cls.d = Path(d)
        cls.f = {fn.__name__: fn(d) for fn in fx.ALL}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def write(self, name, header, rows):
        path = self.d / name
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
        return path

    # ---- defects

    def test_millisecond_timestamps_drive_the_by_month_check(self):
        # cfb #2: with --date startDate (ms ISO), the by-month check silently did nothing
        out = run(self.f["games"], "--today", TODAY, "--date", "startDate")
        self.assertIn("Time axis for blank checks: startDate (by month and by year)", out)
        self.assertTrue(has(out, "Blanks cluster in some months", "attendance"))

    def test_unreadable_date_column_says_so(self):
        # cfb #2 follow-up: say loudly when --date doesn't parse
        out = run(self.f["games"], "--today", TODAY, "--date", "homeTeam")
        self.assertIn("--date homeTeam: only 0 of 1,200 values read as dates", out)

    def test_spacing_variants_are_one_category(self):
        # cfb #3: 'DraftKings' / 'Draft Kings' missed
        out = run(self.f["games"], "--today", TODAY)
        self.assertTrue(has(out, "Same category spelled different ways", "provider"))
        self.assertIn("'DraftKings' / 'Draft Kings'", out)

    def test_high_cardinality_columns_are_checked(self):
        # cfb #3: homeTeam (over 200 values) was skipped yet listed under "No findings in"
        out = run(self.f["games"], "--today", TODAY)
        self.assertTrue(has(out, "Same category spelled different ways", "homeTeam"))
        self.assertRegex(out, r"'Hardin-Simmons' / 'Hardin Simmons'|'Hardin Simmons' / 'Hardin-Simmons'")
        self.assertRegex(out, r"'DePauw' / 'Depauw'|'Depauw' / 'DePauw'")
        self.assertNotIn("homeTeam", no_findings(out))

    def test_skipped_columns_never_listed_as_clean(self):
        # cfb #3: anything skipped goes under Skipped, never "No findings in"
        rows = [[i, "0.0" if i % 4 else f"{i / 10:.1f}"] for i in range(200)]
        path = self.write("rain.csv", ["k", "rain_mm"], rows)
        out = run(path, "--today", TODAY, "--roles", "rain_mm=measure")
        self.assertIn("## Skipped", out)
        self.assertRegex(out, r"\| rain_mm \| far outliers \|")
        self.assertNotIn("rain_mm", no_findings(out))

    def test_scheduled_future_rows_are_info(self):
        # cfb #8: scheduled games flagged "high: check for typos" though completed=0 on all of them
        out = run(self.f["games"], "--today", TODAY)
        self.assertTrue(has(out, "Future dates that look scheduled", "startDate", "info"))
        self.assertFalse(any(s == "high" and "after" in c for s, c, col, _ in findings(out)))

    def test_scheduled_rows_are_not_counted_again_as_blank_clusters(self):
        # cfb v1.1 rerun #5: 27 scheduled games drove nine "blanks cluster" findings.
        # The file here was pulled on Dec. 15 and read on Dec. 20, so games dated
        # Dec. 16-20 are unplayed too: they should be reported once, with the
        # future rows, and left out of the by-month blank check.
        import random as _r
        rnd = _r.Random(5)
        rows = []
        for m in range(1, 13):
            for day in range(1, 29):
                played = (m, day) <= (12, 15)
                rows.append([f"2026-{m:02d}-{day:02d}", 1 if played else 0,
                             rnd.randint(0, 50) if played else "", rnd.randint(0, 50) if played else ""])
        path = self.write("pulled_early.csv", ["date", "completed", "home_pts", "away_pts"], rows)
        out = run(path, "--today", "2026-12-20")
        self.assertFalse([f for f in findings(out) if "cluster" in f[1]], findings(out))
        info = [f for f in findings(out) if f[0] == "info" and "look scheduled" in f[1]]
        self.assertEqual(len(info), 1, findings(out))
        self.assertEqual(info[0][3], 13)  # 8 after --today, 5 pulled before they were played
        self.assertIn("Another 5 rows dated on or before 2026-12-20", info[0][1])
        self.assertIn("13 rows that look scheduled or not yet played", out)

    def test_future_date_without_schedule_signal_stays_high(self):
        out = run(self.f["typo_future"], "--today", TODAY)
        self.assertTrue(has(out, "Date after 2026-12-18", "day", "high"))

    def test_no_scale_jump_on_id_columns(self):
        # cfb #8: id/homeId/awayId got "scale jump"
        rows = [[i, 2 + i * 9 if i % 50 else 1000000 + i, (i % 20) + 1] for i in range(300)]
        path = self.write("ids.csv", ["gameId", "awayId", "qty"], rows)
        out = run(path, "--today", TODAY, "--roles", "awayId=id")
        self.assertFalse(any("Scale jump" in c or "outlier" in c for _, c, _, _ in findings(out)))

    def test_nonneg_accepts_comma_lists(self):
        # cfb #8: --nonneg a,b errored
        rows = [[i, -1 if i == 3 else i, -2 if i == 4 else i * 2] for i in range(50)]
        path = self.write("neg.csv", ["k", "alpha", "beta"], rows)
        out = run(path, "--today", TODAY, "--nonneg", "alpha,beta")
        self.assertTrue(has(out, "Negative where it can't be", "alpha", "high"))
        self.assertTrue(has(out, "Negative where it can't be", "beta", "high"))

    def test_zero_where_zero_cant_be_real(self):
        # pdga #6: course length 0 on 36 rows went unreported
        out = run(self.f["pdga_like"], "--today", TODAY, "--date", "date", "--roles", "pdga=id")
        self.assertTrue(has(out, "Zero where it can't be", "length"))

    def test_positive_flag_marks_zero_high(self):
        out = run(self.f["pdga_like"], "--today", TODAY, "--positive", "length", "--roles", "pdga=id")
        self.assertTrue(has(out, "Zero where it can't be", "length", "high"))

    def test_far_outlier(self):
        # pdga #6: a round of 187 against a typical 58
        out = run(self.f["pdga_like"], "--today", TODAY, "--roles", "pdga=id")
        self.assertTrue(has(out, "Far outlier", "total", "low"))
        self.assertIn("'187'", out)

    def test_blank_trend_by_year(self):
        # pdga #6: rating_now blanks fell from about half to under a tenth across years
        out = run(self.f["pdga_like"], "--today", TODAY, "--date", "date", "--roles", "pdga=id")
        self.assertTrue(has(out, "Blank rate trends over the years", "rating_now"))

    def test_one_name_two_ids(self):
        # pdga #6: one player name with two PDGA numbers
        out = run(self.f["pdga_like"], "--today", TODAY, "--roles", "pdga=id")
        self.assertTrue(has(out, "One player with two or more pdga values", "player+pdga"))
        self.assertIn("10015, 99999", out)
        self.assertTrue(has(out, "One pdga with two or more player values", "player+pdga"))

    def test_id_pair_flag_without_roles(self):
        out = run(self.f["pdga_like"], "--today", TODAY, "--id-pair", "player=pdga")
        self.assertTrue(has(out, "One player with two or more pdga values", "player+pdga"))

    def test_digit_strings_are_not_spelling_variants(self):
        # '3/10/0/0' and '31/0/0/0' are different scores, not one value spelled two ways
        out = run(self.f["games"], "--today", TODAY)
        self.assertFalse(has(out, "Same category spelled different ways", "homeQuarters"))

    def test_real_long_history_is_not_a_1900_default(self):
        out = run(self.f["long_history"], "--today", TODAY)
        self.assertFalse(any("1900" in c for _, c, _, _ in findings(out)))
        self.assertIn("starts in 1869", out)

    def test_bad_option_values_fail_clearly(self):
        p = run(self.f["clean"], "--nonneg", "nope", ok=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Column not found: nope", p.stderr)

    # ---- things that worked in v1.0 and must keep working

    def test_keeps_v10_catches_on_dirty_orders(self):
        o = self.f["orders"]
        out = run(o, "--key", "order_id", "--today", TODAY, "--ref", self.d / "customers.csv", "--ref-key", "customer_id=id")
        expected = [
            ("Duplicate key", "order_id"), ("Exact duplicate rows", "(row)"), ("Negative where it can't be", "qty"),
            ("Percentage outside 0 to 1", "margin_pct"), ("Date after 2026-12-18", "order_date"),
            ("Date on or before 1900-01-01", "order_date"), ("Mixed date formats", "order_date"),
            ("Same category spelled different ways", "state"), ("Encoding junk", "city"),
            ("Placeholder text standing in for blank", "price"), ("Mixed unit suffixes", "weight"),
            ("Scale jump", "price"), ("Blanks cluster in some months", "coupon"), ("Key not found in", "customer_id"),
        ]
        for check, col in expected:
            self.assertTrue(has(out, check, col), f"missing: {check} on {col}")
        self.assertIn("'NY'", out)  # abbreviation matched by initials

    def test_keeps_stray_double_space(self):
        rows = [[i, "St Ambrose University  Iowa" if i == 7 else f"Team {i % 9}"] for i in range(60)]
        out = run(self.write("ws.csv", ["k", "team"], rows), "--today", TODAY)
        self.assertTrue(has(out, "Stray whitespace", "team"))

    def test_clean_file_has_no_findings(self):
        out = run(self.f["clean"], "--key", "key", "--today", TODAY)
        self.assertIn("No inclusions found by these checks.", out)
        self.assertEqual(no_findings(out), ["key", "day", "color", "units", "amount"])

    def test_roles_are_printed(self):
        out = run(self.f["clean"], "--today", TODAY, "--roles", "units=category")
        self.assertIn("Roles used", out)
        self.assertIn("units*", out)


if __name__ == "__main__":
    unittest.main()
