"""Regression tests for skills/match-the-pair/scripts/reconcile.py.

Every fixture is synthetic and written to a temp folder at test time.
"""

import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "match-the-pair" / "scripts" / "reconcile.py"


def write(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def run(*args):
    p = subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def section(out, title):
    """The lines of one output block, from its heading to the next blank line."""
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(title):
            block = []
            for nxt in lines[i:]:
                if not nxt.strip():
                    break
                block.append(nxt)
            return "\n".join(block)
    return ""


class MatchThePairTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    # ---- v1.1: non-additive columns

    def model_tables(self):
        """Two copies of a fitted model's coefficient table, the second re-fit."""
        hdr = ["term", "coef", "se"]
        left = [["Intercept", "-2.255", "0.209"], ["Wind speed", "0.268", "0.021"],
                ["Rain", "0.070", "0.050"], ["n / R²", "388", ""]]
        right = [["Intercept", "-2.249", "0.209"], ["Wind speed", "0.266", "0.021"],
                 ["Rain", "0.046", "0.050"], ["n / R²", "386", ""]]
        write(self.d / "a.csv", hdr, left)
        write(self.d / "b.csv", hdr, right)

    def test_no_sum_column_is_compared_but_not_bridged(self):
        self.model_tables()
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "term", "--value", "coef",
                        "--no-sum", "coef", "--tolerance", "0.0005")
        self.assertEqual(code, 0, out)
        self.assertNotIn("BRIDGE for 'coef'", out)
        block = section(out, "COMPARED, NOT BRIDGED: 'coef'")
        self.assertIn("4 keys in both files: 0 within tolerance, 4 over tolerance.", block)
        self.assertIn("Largest difference: n / R²: left 388 vs right 386 (diff -2)", block)
        self.assertIn("No bridge: every value column is --no-sum.", out)
        self.assertNotIn("WARNING", out)

    def test_value_and_key_take_comma_lists(self):
        # Majette N3: --value a,b was read as one column named "a,b".
        write(self.d / "l.csv", ["k1", "k2", "x", "y"], [("a", "1", "10", "0.5"), ("b", "2", "20", "0.25")])
        write(self.d / "r.csv", ["k1", "k2", "x", "y"], [("a", "1", "10", "0.5"), ("b", "2", "21", "0.25")])
        code, out = run(self.d / "l.csv", self.d / "r.csv", "--key", "k1,k2", "--value", "x,y", "--no-sum", "x,y")
        self.assertIn("Key: k1, k2", out)
        self.assertIn("COMPARED, NOT BRIDGED: 'x'", out)
        self.assertIn("COMPARED, NOT BRIDGED: 'y'", out)
        self.assertNotIn("isn't one of the --value columns", out)
        code2, out2 = run(self.d / "l.csv", self.d / "r.csv", "--key", "k1", "--key", "k2", "--value", "x", "--value", "y",
                          "--no-sum", "x", "--no-sum", "y")
        self.assertEqual(code, code2)
        self.assertEqual(out, out2)
        code, out = run(self.d / "l.csv", self.d / "r.csv", "--key", "k1,k2", "--value", "x,y", "--no-sum", "z")
        self.assertIn("--no-sum 'z' isn't one of the --value columns: 'x', 'y'.", out)

    def test_model_term_keys_warn_when_coefficients_are_summed(self):
        self.model_tables()
        # The column name gives nothing away; only the 'Intercept' key does.
        for name in ("a.csv", "b.csv"):
            text = (self.d / name).read_text().replace("term,coef,se", "term,strokes_18,se")
            (self.d / name).write_text(text)
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "term", "--value", "strokes_18",
                        "--tolerance", "0.0005")
        self.assertEqual(code, 0, out)
        self.assertIn("WARNING: 'strokes_18' may not be additive: the keys look like model terms "
                      "(one is 'Intercept')", out)
        self.assertIn("Closing doesn't make 'strokes_18' meaningful as a total", out)

    def test_warns_on_rate_and_rating_names_and_bounded_values(self):
        hdr = ["store", "units", "conv_rate", "starRating", "share"]
        rows = [[f"S{i}", str(10 + i), "0.12", "4", f"0.{i + 1}"] for i in range(8)]
        write(self.d / "a.csv", hdr, rows)
        write(self.d / "b.csv", hdr, rows)
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "store",
                        "--value", "units", "--value", "conv_rate", "--value", "starRating", "--value", "share")
        self.assertEqual(code, 0, out)
        self.assertIn("WARNING: 'conv_rate' may not be additive: its name says 'rate'", out)
        self.assertIn("WARNING: 'starRating' may not be additive: its name says 'rating'", out)
        self.assertIn("WARNING: 'share' may not be additive", out)
        self.assertNotIn("WARNING: 'units'", out)

    def test_roles_override_silences_warning(self):
        hdr = ["store", "ratings"]
        rows = [["S1", "12"], ["S2", "30"]]
        write(self.d / "a.csv", hdr, rows)
        write(self.d / "b.csv", hdr, rows)
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "store", "--value", "ratings")
        self.assertIn("WARNING: 'ratings'", out)
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "store", "--value", "ratings",
                        "--roles", "ratings=count")
        self.assertEqual(code, 0, out)
        self.assertNotIn("WARNING", out)

    def test_additive_bridge_still_closes_next_to_no_sum_column(self):
        hdr = ["id", "amount", "rate"]
        left = [["1", "100.50", "0.5"], ["2", "200", "0.25"], ["3", "50", "0.75"]]
        right = [["1", "100.50", "0.5"], ["2", "210", "0.30"], ["4", "7", "0.1"]]
        write(self.d / "a.csv", hdr, left)
        write(self.d / "b.csv", hdr, right)
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "id", "--value", "amount",
                        "--value", "rate", "--no-sum", "rate", "--tolerance", "0.001")
        self.assertEqual(code, 0, out)
        bridge = section(out, "BRIDGE for 'amount'")
        self.assertIn("350.50", bridge)
        self.assertIn("317.50", bridge)
        self.assertIn("Bridge closes.", bridge)
        self.assertNotIn("BRIDGE for 'rate'", out)
        self.assertIn("2 keys in both files: 1 within tolerance, 1 over tolerance.",
                      section(out, "COMPARED, NOT BRIDGED: 'rate'"))

    def test_no_sum_duplicates_are_not_added_and_conflicts_are_flagged(self):
        hdr = ["id", "amount", "rate"]
        left = [["1", "10", "0.5"], ["1", "5", "0.5"], ["2", "8", "0.2"], ["2", "8", "0.9"]]
        right = [["1", "15", "0.5"], ["2", "16", "0.2"]]
        write(self.d / "a.csv", hdr, left)
        write(self.d / "b.csv", hdr, right)
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "id", "--value", "amount",
                        "--value", "rate", "--no-sum", "rate")
        self.assertEqual(code, 0, out)
        self.assertIn("1 key has copies that disagree on 'rate'", out)
        block = section(out, "COMPARED, NOT BRIDGED: 'rate'")
        self.assertIn("1 within tolerance", block)
        self.assertIn("1 keys not compared: duplicate copies disagree", block)
        self.assertNotIn("rate=1", out)  # 0.5 + 0.5 never summed
        self.assertIn("copies disagree: 0.2, 0.9", out)

    def test_no_sum_must_name_a_value_column(self):
        write(self.d / "a.csv", ["id", "amount"], [["1", "1"]])
        write(self.d / "b.csv", ["id", "amount"], [["1", "1"]])
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "id", "--value", "amount", "--no-sum", "rate")
        self.assertNotEqual(code, 0)
        self.assertIn("--no-sum 'rate' isn't one of the --value columns", out)

    def test_ids_and_large_values_print_in_full(self):
        hdr = ["game_id", "attendance"]
        write(self.d / "a.csv", hdr, [["401756846", "92746"], ["401756847", "1e5"]])
        write(self.d / "b.csv", hdr, [["401756846", "92700"], ["401756848", "100000"]])
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "game_id", "--value", "attendance")
        self.assertEqual(code, 0, out)
        self.assertIn("401756846: left attendance=92,746 vs right attendance=92,700", out)
        self.assertIn("401756847: attendance=100,000", out)
        self.assertNotRegex(out, r"\d\.\d+e[+-]?\d", "scientific notation in output")
        self.assertNotIn("E+", out)

    # ---- v1.0 behaviors that must survive

    def test_v10_bridge_closes_with_normalization_and_blanks(self):
        hdr = ["inv", "amount", "units"]
        left = [["00101", "100.00", "1"], ["102", "50.50", "2"], ["ACME-7 ", "10", "3"],
                ["104", "99.99", "1"], ["105", "1,000.00", ""]]
        right = [["101", "100.00", "1"], ["102", "50.00", "2"], ["acme-7", "10", "3"],
                 ["106", "640.00", "5"], ["105", "1000", "4"]]
        write(self.d / "a.csv", hdr, left)
        write(self.d / "b.csv", hdr, right)
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "inv", "--value", "amount", "--value", "units")
        self.assertEqual(code, 0, out)
        self.assertIn("would match an unmatched left key with --normalize-keys case,space,zeros. Not applied.", out)
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "inv", "--value", "amount", "--value", "units",
                        "--normalize-keys", "case,space,zeros", "--tolerance", "0.01")
        self.assertEqual(code, 0, out)
        self.assertIn("Key normalization ON", out)
        self.assertEqual(out.count("Bridge closes."), 2, out)
        self.assertIn("1 only in left, 1 only in right", out)
        self.assertIn("Blank or unreadable 'units': 1 in left, 0 in right. Left blank, not zero.", out)

    def test_v10_duplicate_keys_are_summed_for_additive_columns(self):
        hdr = ["id", "amount"]
        write(self.d / "a.csv", hdr, [["1", "10"], ["1", "5"]])
        write(self.d / "b.csv", hdr, [["1", "15"]])
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "id", "--value", "amount")
        self.assertEqual(code, 0, out)
        self.assertIn("1 key appears more than once", out)
        self.assertIn("1 matched exactly", out)

    def test_out_writes_detail_files(self):
        hdr = ["id", "amount", "rate"]
        write(self.d / "a.csv", hdr, [["1", "10", "0.1"], ["2", "5", "0.2"]])
        write(self.d / "b.csv", hdr, [["1", "11", "0.1"], ["3", "5", "0.3"]])
        out_dir = self.d / "recon"
        code, out = run(self.d / "a.csv", self.d / "b.csv", "--key", "id", "--value", "amount", "--value", "rate",
                        "--no-sum", "rate", "--out", out_dir)
        self.assertEqual(code, 0, out)
        for name in ("only_left.csv", "only_right.csv", "differences.csv"):
            self.assertTrue((out_dir / name).exists(), name)
        with open(out_dir / "differences.csv") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], ["id", "amount_left", "amount_right", "amount_diff",
                                   "rate_left", "rate_right", "rate_diff"])
        self.assertEqual(rows[1][0], "1")


if __name__ == "__main__":
    unittest.main()
