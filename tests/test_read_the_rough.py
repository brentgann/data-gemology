"""Regression tests for skills/read-the-rough/scripts/rough.py.

One test per defect from the v1.0 evaluations, plus tests for what already
worked. Fixtures are synthetic and built into a temp dir at test time.
Run with: python3 -I tests/run_tests.py read_the_rough
"""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "read-the-rough" / "scripts" / "rough.py"
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
import make_inclusions_fixtures as fx  # noqa: E402


def run(*args):
    p = subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise AssertionError(f"rough.py failed ({p.returncode}):\n{p.stderr}")
    return p.stdout


def section(out, title):
    m = re.search(rf"## {title}\n(.*?)(?=\n## |\Z)", out, re.S)
    return m.group(1) if m else ""


class RoughTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        cls.f = {fn.__name__: fn(d) for fn in fx.ALL}
        cls.f["rounds3_dupes"] = fx.rounds3(d, dupes=3)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    # ---- defects

    def test_millisecond_iso_timestamps_are_dates(self):
        # cfb #2: 2025-08-23T16:00:00.000Z wasn't read as a date
        out = run(self.f["iso_ms"])
        self.assertRegex(out, r"\| startDate \| datetime \|")
        dates = section(out, "Dates")
        self.assertIn("startDate: 2025-08-23", dates)
        self.assertNotIn("No date columns", dates)

    def test_ids_print_in_full(self):
        # cfb #7: IDs printed as 4.00869e+08
        out = run(self.f["big_ids"])
        self.assertIn("400868876 to 401160999", out)
        self.assertNotRegex(out, r"\de\+\d")

    def test_three_column_key_found(self):
        # pdga #5: grain of event + round + player wasn't found (pairs only)
        keys = section(run(self.f["rounds3"]), "Candidate keys")
        self.assertRegex(keys, r"3-column.*player \+ event \+ round")

    def test_near_key_reported_with_collision_count(self):
        # pdga #5: when nothing is unique, report the best near-key and how many rows collide
        out = run(self.f["rounds3_dupes"])
        keys = section(out, "Candidate keys")
        self.assertIn("Near-key: player + event + round. 3 of 2,103 rows", keys)
        self.assertIn("Probably one row per player per event per round", section(out, "Grain"))

    def test_near_unique_columns_dont_determine_others(self):
        # pdga #5 and cfb #7: scores -> wx_source, card_updated_utc -> wx_window, attendance -> completed
        hier = section(run(self.f["rounds3"]), r"Hierarchies \(A determines B\)")
        for parent in ("scores", "card_updated_utc", "total"):
            self.assertNotIn(f"- {parent} ->", hier)

    def test_lopsided_child_is_not_a_hierarchy(self):
        # cfb #7: startDate -> homeClassification held only because the label is 97% one value
        hier = section(run(self.f["lopsided"]), r"Hierarchies \(A determines B\)")
        self.assertNotIn("gameDate -> classification", hier)

    def test_key_search_cap_is_stated(self):
        # wide files: the search is capped, and the output says so
        out = run(self.f["wide"], "--max-combos", 50)
        self.assertIn("stopped at --max-combos 50", out)
        self.assertIn("## Skipped", out)  # label columns past the cap are listed

    def test_near_key_needs_to_be_near(self):
        out = run(self.f["wide"], "--max-combos", 50)
        self.assertNotIn("Near-key:", out)
        self.assertIn("Nothing close either", out)

    def test_roles_override_is_honored_and_printed(self):
        out = run(self.f["sales"], "--roles", "units=id")
        self.assertRegex(out, r"\| units \| id \|")
        self.assertIn("set here: units=id", out)

    # ---- things that worked in v1.0 and must keep working

    def test_keeps_store_region_hierarchy(self):
        hier = section(run(self.f["sales"]), r"Hierarchies \(A determines B\)")
        self.assertIn("store_id -> region (12 store_id values roll up to 3 region values)", hier)

    def test_keeps_date_store_grain(self):
        out = run(self.f["sales"])
        self.assertIn("date + store_id", section(out, "Candidate keys"))
        self.assertIn("one row per date per store_id", section(out, "Grain"))

    def test_keeps_percent_scale_and_boolean(self):
        out = run(self.f["sales"])
        self.assertRegex(out, r"\| discount_pct \| bounded \|.*scale looks like 0 to 1")
        self.assertRegex(out, r"\| is_promo \| boolean \|")

    def test_keeps_ambiguous_day_month_warning(self):
        self.assertIn("Ambiguous: every value also reads as day/month swapped", run(self.f["sales"]))

    def test_unique_id_is_the_grain(self):
        self.assertIn("One row per id.", run(self.f["big_ids"]))


if __name__ == "__main__":
    unittest.main()
