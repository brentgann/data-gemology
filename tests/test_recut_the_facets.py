"""Regression tests for skills/recut-the-facets/scripts/simpson_scan.py.

Every fixture is synthetic and written to a temp folder at test time. The
kidney stone counts are the published ones (Charig et al., BMJ, 1986).
"""

import csv
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "recut-the-facets" / "scripts" / "simpson_scan.py"

KIDNEY = [
    ("open", "small", 1, 81), ("open", "small", 0, 6), ("open", "large", 1, 192), ("open", "large", 0, 71),
    ("pcnl", "small", 1, 234), ("pcnl", "small", 0, 36), ("pcnl", "large", 1, 55), ("pcnl", "large", 0, 25),
]


def write(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def run(*args):
    p = subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def slice_line(out, slicer):
    """The SLICE heading line for one slicer."""
    for line in out.splitlines():
        if line.startswith(f"SLICE {slicer}"):
            return line
    return ""


def level_status(out, level):
    """The status word printed for one level, from the first slice block that lists it."""
    for line in out.splitlines():
        m = re.match(r"^  (\S.*?)\s{2,}(FLIPPED|same direction|within noise|too thin)", line)
        if m and m.group(1).strip() == level:
            return m.group(2)
    return None


class RecutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    # ---- kept: what worked in v1.0 ----

    def test_kidney_numbers_reproduce_and_are_honest_about_noise(self):
        path = self.dir / "kidney.csv"
        write(path, ["treatment", "stone_size", "success", "count"], KIDNEY)
        code, out = run(path, "--group", "treatment", "--outcome", "success", "--weight", "count", "--slice", "stone_size")
        self.assertEqual(code, 0, out)
        for text in ["82.6%   n=350", "78.0%   n=350",
                     "pcnl: 68.8% (n=80, 23% of pcnl)", "open: 73.0% (n=263, 75% of open)",
                     "pcnl: 86.7% (n=270, 77% of pcnl)", "open: 93.1% (n=87, 25% of open)"]:
            self.assertIn(text, out)
        # 350 patients a side: no gap here is bigger than its noise, so no verdict word.
        self.assertNotIn("REVERSAL", out)
        self.assertNotIn("FLIPPED", out)
        self.assertEqual(level_status(out, "large"), "within noise")
        self.assertIn("points the other way", out)

    def test_kidney_at_ten_times_the_counts_is_a_real_reversal(self):
        path = self.dir / "kidney10.csv"
        write(path, ["treatment", "stone_size", "success", "count"], [(t, s, y, n * 10) for t, s, y, n in KIDNEY])
        code, out = run(path, "--group", "treatment", "--outcome", "success", "--weight", "count", "--slice", "stone_size")
        self.assertEqual(code, 0, out)
        self.assertIn("REVERSAL; standardized gap reverses", slice_line(out, "stone_size"))
        self.assertEqual(level_status(out, "large"), "FLIPPED")
        self.assertEqual(level_status(out, "small"), "FLIPPED")
        self.assertIn("pcnl: 68.8% (n=800, 23% of pcnl)", out)

    def test_planted_mix_shift_is_caught(self):
        # Every segment's order value rises from 2025 to 2026, but the mix moves toward the cheap segment.
        rng = random.Random(11)
        rows = []
        for period, mix, lift in (("2025", {"enterprise": 700, "smb": 300}, 0), ("2026", {"enterprise": 300, "smb": 700}, 8)):
            for seg, n in mix.items():
                base = 200 if seg == "enterprise" else 50
                rows += [(period, seg, round(rng.gauss(base + lift, 10), 2)) for _ in range(n)]
        path = self.dir / "orders.csv"
        write(path, ["period", "segment", "order_value"], rows)
        code, out = run(path, "--group", "period", "--outcome", "order_value", "--slice", "segment")
        self.assertEqual(code, 0, out)
        self.assertIn("REVERSAL; standardized gap reverses", slice_line(out, "segment"))
        self.assertEqual(level_status(out, "enterprise"), "FLIPPED")
        self.assertEqual(level_status(out, "smb"), "FLIPPED")

    # ---- defects from the v1.0 evaluations ----

    def test_tiny_gap_pointing_the_other_way_is_not_a_flip(self):
        # Real aggregate gap; one slice has a 0.04 gap the other way, inside a lot of noise.
        rng = random.Random(3)
        rows = []
        for year, (ga, gb) in (("2023", (2.0, 1.0)), ("2024", (1.62, 1.66))):
            rows += [("windy", year, round(rng.gauss(ga, 3.0), 3)) for _ in range(400)]
            rows += [("calm", year, round(rng.gauss(gb, 3.0), 3)) for _ in range(400)]
        path = self.dir / "tiny.csv"
        write(path, ["weather", "season", "to_par"], rows)
        code, out = run(path, "--group", "weather", "--outcome", "to_par", "--slice", "season")
        self.assertEqual(code, 0, out)
        self.assertEqual(level_status(out, "2024"), "within noise")
        self.assertNotIn("FLIPPED", out)
        self.assertNotIn("REVERSAL", out)

    def test_point_one_difference_between_eras_is_not_a_reversal(self):
        # Two eras cover at 63.4% and 63.3%: nothing to reverse, whatever the slices say.
        rng = random.Random(5)
        rows = []
        for era, p in (("2021-25", 0.634), ("2016-19", 0.633)):
            for bucket in ("small", "medium", "large", "huge"):
                rows += [(era, bucket, int(rng.random() < p)) for _ in range(600)]
        path = self.dir / "eras.csv"
        write(path, ["era", "spreadBucket", "covered"], rows)
        code, out = run(path, "--group", "era", "--outcome", "covered", "--slice", "spreadBucket")
        self.assertEqual(code, 0, out)
        self.assertIn("WITHIN NOISE", out)
        self.assertIn("NO AGGREGATE GAP", slice_line(out, "spreadBucket"))
        self.assertNotIn("REVERSAL", out)
        self.assertNotIn("FLIPPED", out)

    def test_three_groups_rank_swap_in_the_middle_is_not_a_flip(self):
        # C is far above B and L; B and L swap places inside each slice, which says nothing about C vs L.
        rng = random.Random(9)
        rows = []
        means = {"C": {"calm": 3.0, "windy": 6.0}, "B": {"calm": 1.2, "windy": 4.4}, "L": {"calm": 1.0, "windy": 4.6}}
        for tier, by in means.items():
            for w, m in by.items():
                rows += [(tier, w, round(rng.gauss(m, 2.0), 3)) for _ in range(500)]
        path = self.dir / "tiers.csv"
        write(path, ["tier", "windy", "to_par"], rows)
        code, out = run(path, "--group", "tier", "--outcome", "to_par", "--slice", "windy")
        self.assertEqual(code, 0, out)
        self.assertIn("== C vs ", out)
        self.assertIn("holds", slice_line(out, "windy"))
        self.assertNotIn("FLIPPED", out)
        # --focus picks the pair; B vs L has no real aggregate gap, so nothing reverses.
        code, out = run(path, "--group", "tier", "--outcome", "to_par", "--slice", "windy", "--focus", "B,L")
        self.assertEqual(code, 0, out)
        self.assertIn("== B vs L", out)
        self.assertNotIn("REVERSAL", out)

    def test_one_comparable_slice_never_makes_a_reversal(self):
        # The aggregate favors a; only one division has both groups with enough rows, and it flips for real.
        rng = random.Random(13)
        rows = []
        rows += [("tournament", "MA1", round(rng.gauss(1.0, 1.0), 3)) for _ in range(300)]
        rows += [("league", "MA1", round(rng.gauss(2.0, 1.0), 3)) for _ in range(300)]
        for div in ("MA2", "MA3", "MP40", "FA1"):
            rows += [("tournament", div, round(rng.gauss(6.0, 1.0), 3)) for _ in range(200)]
            rows += [("league", div, round(rng.gauss(1.0, 1.0), 3)) for _ in range(5)]
        path = self.dir / "divisions.csv"
        write(path, ["kind", "division", "to_par"], rows)
        code, out = run(path, "--group", "kind", "--outcome", "to_par", "--slice", "division")
        self.assertEqual(code, 0, out)
        line = slice_line(out, "division")
        self.assertIn("1 flipped", line)
        self.assertIn("4 too thin", line)
        self.assertIn("partial flip", line)
        self.assertNotIn("REVERSAL", out)

    def test_level_in_one_group_only_is_shown(self):
        rng = random.Random(17)
        rows = []
        for season in ("2023", "2025"):
            for fam in ("Blue", "Red"):
                rows += [(season, fam, round(rng.gauss(2.0, 2.0), 3)) for _ in range(150)]
        rows += [("2025", "Mansion", round(rng.gauss(6.0, 2.0), 3)) for _ in range(120)]
        path = self.dir / "families.csv"
        write(path, ["season", "family", "to_par"], rows)
        code, out = run(path, "--group", "season", "--outcome", "to_par", "--slice", "family")
        self.assertEqual(code, 0, out)
        self.assertIn("1 in one group only", slice_line(out, "family"))
        self.assertRegex(out, r"Mansion\s+only in 2025: n=120, 29% of 2025")
        self.assertIn("Aggregate gap without them", out)

    def test_clustered_n_shows_clusters_and_rows(self):
        # 82 windy rows from 3 events: the n should say 3 events, and the slice is too thin to judge.
        rng = random.Random(19)
        rows = []
        for e in range(40):
            windy = e < 3
            n = 27 if windy else 60
            off = rng.gauss(0, 1.5)
            for i in range(n + (1 if windy and e == 0 else 0)):
                for tier in ("C", "L"):
                    rows.append((f"E{e:02d}", tier, int(windy), round(off + (3 if windy else 0) + (1 if tier == "C" else 0) + rng.gauss(0, 2), 3)))
        path = self.dir / "events.csv"
        write(path, ["event", "tier", "windy", "to_par"], rows)
        code, out = run(path, "--group", "tier", "--outcome", "to_par", "--slice", "windy", "--cluster", "event")
        self.assertEqual(code, 0, out)
        self.assertIn("40 events (", out)
        self.assertIn("resampling whole event clusters", out)
        self.assertRegex(out, r"C: \S+ \(n=82, 3 events,")
        self.assertEqual(level_status(out, "1"), "too thin")

    def test_baseline_col_compares_against_the_expected_value(self):
        # Home teams win by more because they were expected to; against the expectation there's no gap.
        rng = random.Random(23)
        rows = []
        for site, exp_mean in (("home", 6.0), ("neutral", 1.0)):
            for _ in range(800):
                exp = rng.gauss(exp_mean, 5.0)
                rows.append((site, "conf" if rng.random() < 0.5 else "nonconf", round(exp + rng.gauss(0, 12), 2), round(exp, 2)))
        path = self.dir / "games.csv"
        write(path, ["site", "gameType", "margin", "expected"], rows)
        code, out = run(path, "--group", "site", "--outcome", "margin", "--slice", "gameType")
        self.assertIn("REAL", out)
        code, out = run(path, "--group", "site", "--outcome", "margin", "--baseline-col", "expected", "--slice", "gameType")
        self.assertEqual(code, 0, out)
        self.assertIn("outcome 'margin minus expected'", out)
        self.assertIn("WITHIN NOISE", out)


    # ---- round 2 ----

    def test_mix_effect_is_mostly_mix_not_holds(self):
        # Majette N1: the aggregate gap is real, no slice flips, but the standardized gap is a small
        # fraction of it. That's mix, and the summary has to say so, outranking "holds".
        rng = random.Random(61)
        rows = []
        for season, mix in (("2023", {"easy": 400, "hard": 100}), ("2025", {"easy": 100, "hard": 400})):
            for layout, n in mix.items():
                m = 0.0 if layout == "easy" else 6.0
                rows += [(season, layout, round(rng.gauss(m + (0.2 if season == "2025" else 0), 2.0), 3)) for _ in range(n)]
        path = self.dir / "mix.csv"
        write(path, ["season", "layout", "to_par"], rows)
        code, out = run(path, "--group", "season", "--outcome", "to_par", "--slice", "layout")
        self.assertEqual(code, 0, out)
        self.assertTrue(slice_line(out, "layout").startswith("SLICE layout: MOSTLY MIX"), slice_line(out, "layout"))
        summary = out[out.index("SUMMARY"):]
        self.assertIn("MOSTLY MIX: 2025 vs 2023 is", summary)
        self.assertIn("so most of the gap comes from the layout mix.", summary)
        self.assertNotIn("HOLDS", summary)

    def test_borderline_aggregate_still_reports_the_mix(self):
        # Football era scan: the aggregate interval just reaches zero, but standardizing cuts the gap
        # by more than half. The summary has to mention the mix, not just "no aggregate gap".
        rng = random.Random(67)
        rows = []
        for era, n_fcs, n_fbs in (("2020", 6, 94), ("2021-25", 30, 70)):
            for _ in range(n_fcs):
                rows.append((era, "FCS", 1 if rng.random() < 0.95 else 0))
            for _ in range(n_fbs):
                rows.append((era, "FBS", 1 if rng.random() < 0.55 else 0))
        path = self.dir / "border.csv"
        write(path, ["era", "matchup", "homeWin"], rows)
        code, out = run(path, "--group", "era", "--outcome", "homeWin", "--slice", "matchup")
        self.assertEqual(code, 0, out)
        summary = out[out.index("SUMMARY"):]
        if "NO AGGREGATE GAP" in summary:
            self.assertIn("matchup mix accounts for most of the raw difference", summary)
        else:
            self.assertIn("MOSTLY MIX", summary)

    def test_slicer_one_group_sits_inside_is_suspect_not_a_flip(self):
        # Majette N4: league rounds all coded MA1, tournaments spread over many divisions. The MA1
        # slice flips for real, but it isn't like for like, so it can't count.
        rng = random.Random(71)
        rows = [("L", "MA1", round(rng.gauss(0.0, 1.0), 3)) for _ in range(400)]
        rows += [("C", "MA1", round(rng.gauss(-2.0, 1.0), 3)) for _ in range(60)]
        for div in ("MA2", "MA3", "MP40", "FA1", "MA4"):
            rows += [("C", div, round(rng.gauss(4.0, 1.0), 3)) for _ in range(100)]
        path = self.dir / "suspect.csv"
        write(path, ["tier", "division", "to_par"], rows)
        code, out = run(path, "--group", "tier", "--outcome", "to_par", "--slice", "division")
        self.assertEqual(code, 0, out)
        self.assertEqual(level_status(out, "MA1"), None)  # printed as "suspect", not a counted status
        self.assertRegex(out, r"MA1\s+suspect")
        self.assertIn("WARNING: 100% of L's rows are 'MA1'", out)
        self.assertNotIn("FLIPPED", out)
        self.assertNotIn("partial flip", out)
        self.assertIn("Suspect slicer", out[out.index("SUMMARY"):])

    def test_slice_takes_a_comma_list(self):
        rng = random.Random(73)
        rows = [(g, a_, b_, round(rng.gauss(1.0 if g == "x" else 0.0, 1.0), 3))
                for g in ("x", "y") for a_ in ("p", "q") for b_ in ("r", "s") for _ in range(60)]
        path = self.dir / "comma.csv"
        write(path, ["g", "a", "b", "v"], rows)
        code, out = run(path, "--group", "g", "--outcome", "v", "--slice", "a,b")
        self.assertEqual(code, 0, out)
        self.assertTrue(slice_line(out, "a"))
        self.assertTrue(slice_line(out, "b"))
        code, out = run(path, "--group", "g", "--outcome", "v", "--slice", "a,nope")
        self.assertNotEqual(code, 0)
        self.assertIn("Column not found: 'nope'", out)

    def test_three_groups_without_focus_says_which_pair_and_why(self):
        rng = random.Random(79)
        rows = [(e, round(rng.gauss(m, 1.0), 3)) for e, m in (("a", 0.0), ("b", 1.0), ("c", 2.0)) for _ in range(100)]
        path = self.dir / "three.csv"
        write(path, ["era", "v"], [(e, v) for e, v in rows])
        write(path, ["era", "w", "v"], [(e, "k", v) for e, v in rows])
        code, out = run(path, "--group", "era", "--outcome", "v", "--slice", "w")
        self.assertIn("no --focus, so judging the highest and lowest groups in the aggregate: c vs a", out)
        code, out = run(path, "--group", "era", "--outcome", "v", "--slice", "w", "--focus", "b,a")
        self.assertIn("judging b vs a (from --focus).", out)
        self.assertNotIn("pass --focus", out)


if __name__ == "__main__":
    unittest.main()
