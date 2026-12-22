"""Tests for lib/gemcore.py. Run with: python3 -I tests/run_tests.py"""

import argparse
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import gemcore as g  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def load(name):
    return g.read_csv(FIX / name)


class TestImportPath(unittest.TestCase):
    def test_parents3_from_a_skill_script_is_repo_root(self):
        script = ROOT / "skills" / "any-skill" / "scripts" / "x.py"
        self.assertEqual(script.resolve().parents[3] / "lib", ROOT / "lib")
        self.assertTrue((ROOT / "lib" / "gemcore.py").exists())


class TestReading(unittest.TestCase):
    def test_bom_and_ragged(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "b.csv"
            p.write_bytes("﻿a,b\n1,2\n3\n4,5,6\n".encode("utf-8"))
            rows, cols, ragged = g.read_csv_with_ragged(p)
            self.assertEqual(cols, ["a", "b"])
            self.assertEqual(ragged, 2)
            self.assertEqual(rows[1], {"a": "3", "b": ""})
            self.assertEqual(rows[2], {"a": "4", "b": "5"})

    def test_to_number(self):
        self.assertEqual(g.to_number("1,000.50"), 1000.5)
        self.assertEqual(g.to_number("$12"), 12.0)
        self.assertEqual(g.to_number("45%"), 45.0)
        self.assertEqual(g.to_number("true"), 1.0)
        self.assertEqual(g.to_number("No"), 0.0)
        self.assertEqual(g.to_number("-9"), -9.0)
        self.assertIsNone(g.to_number("N/A"))
        self.assertIsNone(g.to_number("abc"))
        self.assertIsNone(g.to_number("nan"))


class TestDatetime(unittest.TestCase):
    def test_milliseconds_z(self):
        self.assertEqual(g.parse_datetime("2025-08-23T16:00:00.000Z"), datetime(2025, 8, 23, 16, 0))

    def test_other_iso(self):
        self.assertEqual(g.parse_datetime("2025-08-23T16:00:00.123456Z").microsecond, 123456)
        self.assertEqual(g.parse_datetime("2025-08-23T16:00:00.123456789Z").microsecond, 123456)
        self.assertEqual(g.parse_datetime("2025-08-23T11:00:00-05:00"), datetime(2025, 8, 23, 16, 0))
        self.assertEqual(g.parse_datetime("2025-08-23T21:30:00+0530"), datetime(2025, 8, 23, 16, 0))
        self.assertEqual(g.parse_datetime("2025-08-23 16:00"), datetime(2025, 8, 23, 16, 0))
        self.assertEqual(g.parse_datetime("2025-08-23"), datetime(2025, 8, 23))

    def test_slash_formats(self):
        self.assertEqual(g.parse_datetime("2025/08/23"), datetime(2025, 8, 23))
        self.assertEqual(g.parse_datetime("8/23/2025"), datetime(2025, 8, 23))
        self.assertEqual(g.parse_datetime("8/23/2025 4:05 PM"), datetime(2025, 8, 23, 16, 5))

    def test_rejects(self):
        for v in ["", "2025", "not a date", "2025-13-40", "12345678", None]:
            self.assertIsNone(g.parse_datetime(v), v)

    def test_fixture_parses_every_real_format(self):
        rows, _ = load("timestamps.csv")
        parsed = [g.parse_datetime(r["value"]) for r in rows]
        self.assertEqual(sum(p is not None for p in parsed), 10)


class TestRoles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows, cols = load("games_like.csv")
        cls.games = g.classify_columns(rows, cols)
        rows, cols = load("rounds_like.csv")
        cls.rounds = g.classify_columns(rows, cols)

    def test_margin_with_minus_1_and_minus_9_is_signed(self):
        self.assertEqual(self.games["margin"], "signed")
        self.assertEqual(self.rounds["to_par"], "signed")

    def test_probability_is_bounded(self):
        self.assertEqual(self.games["homeWinProb"], "bounded")

    def test_yes_no_columns_are_boolean(self):
        for c in ("neutralSite", "conferenceGame", "homeWin", "windy"):
            role = self.games.get(c) or self.rounds.get(c)
            self.assertEqual(role, "boolean", c)

    def test_four_boolean_columns_in_one_table(self):
        rows = [{"a": str(i % 2), "b": "true" if i % 3 else "false", "c": "yes" if i % 5 else "no",
                 "d": "Y" if i % 2 else "N"} for i in range(40)]
        roles = g.classify_columns(rows, ["a", "b", "c", "d"])
        self.assertEqual(set(roles.values()), {"boolean"})

    def test_season_is_category_not_measure(self):
        self.assertEqual(self.games["season"], "category")
        rows = [{"yr": str(2000 + i % 20)} for i in range(200)]
        self.assertEqual(g.classify_columns(rows, ["yr"])["yr"], "category")
        self.assertNotIn(self.games["season"], g.MEASURE_ROLES)

    def test_ordinal_labels_are_category(self):
        self.assertEqual(self.games["week"], "category")
        self.assertEqual(self.rounds["round"], "category")

    def test_ids(self):
        self.assertEqual(self.games["id"], "id")
        self.assertEqual(self.games["venueId"], "id")
        self.assertEqual(self.rounds["event"], "id")

    def test_counts_and_measures(self):
        self.assertEqual(self.games["attendance"], "count")
        self.assertEqual(self.rounds["total"], "count")
        self.assertEqual(self.rounds["wind"], "measure")

    def test_text_category_constant_empty_datetime(self):
        self.assertEqual(self.games["homeTeam"], "category")
        self.assertEqual(self.games["completed"], "constant")
        self.assertEqual(self.games["startDate"], "datetime")
        rows = [{"note": f"free text comment number {i} about something", "e": "", "slug": f"k{i:05d}x"}
                for i in range(60)]
        roles = g.classify_columns(rows, ["note", "e", "slug"])
        self.assertEqual(roles, {"note": "text", "e": "empty", "slug": "id"})

    def test_percent_by_name_and_sign(self):
        rows = [{"cloud_cover": str(i % 101), "share": f"{i % 90}%"} for i in range(300)]
        roles = g.classify_columns(rows, ["cloud_cover", "share"])
        self.assertEqual(roles, {"cloud_cover": "bounded", "share": "bounded"})

    def test_overrides_and_parse_roles(self):
        rows, cols = load("rounds_like.csv")
        roles = g.classify_columns(rows, cols, overrides=g.parse_roles("pdga=id,wind=signed"))
        self.assertEqual(roles["pdga"], "id")
        self.assertEqual(roles["wind"], "signed")
        self.assertEqual(g.parse_roles(["a=id", "b=count"]), {"a": "id", "b": "count"})
        with self.assertRaises(ValueError):
            g.parse_roles("a=nonsense")
        with self.assertRaises(ValueError):
            g.parse_roles("a")


class TestShape(unittest.TestCase):
    def test_series(self):
        rows, _ = load("daily_series.csv")
        self.assertEqual(g.detect_shape(rows, "date")["shape"], "series")

    def test_panel_and_entity(self):
        rows, _ = load("rounds_like.csv")
        res = g.detect_shape(rows, "date")
        self.assertEqual(res["shape"], "panel")
        self.assertEqual(set(res["entity_cols"]), {"round", "player"})
        self.assertEqual(res["collisions"], 0)
        self.assertEqual(res["median_rows_per_time"], 90)

    def test_panel_with_ms_timestamps(self):
        rows, _ = load("games_like.csv")
        res = g.detect_shape(rows, "startDate")
        self.assertEqual(res["shape"], "panel")
        self.assertEqual(res["entity_cols"], ["id"])

    def test_given_entity(self):
        rows, _ = load("rounds_like.csv")
        res = g.detect_shape(rows, "date", entity_cols=["player"])
        self.assertEqual(res["entity_cols"], ["player"])
        self.assertGreater(res["collisions"], 0)

    def test_unordered(self):
        rows, _ = load("noise_gap.csv")
        self.assertEqual(g.detect_shape(rows, "group")["shape"], "unordered")
        self.assertEqual(g.detect_shape(rows, None)["shape"], "unordered")

    def test_iter_series_sorted_per_entity(self):
        rows, _ = load("rounds_like.csv")
        out = list(g.iter_series(rows, "date", ["player", "round"]))
        self.assertEqual(len(out), 240)
        for _, seq in out:
            ds = [r["date"] for r in seq]
            self.assertEqual(ds, sorted(ds))


class TestClusters(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rounds, _ = load("rounds_like.csv")

    def test_cluster_ci_wider_than_row_ci(self):
        a = g.group_diff_bootstrap(self.rounds, "windy", "to_par", "1", "0", cluster=None, iters=500)
        b = g.group_diff_bootstrap(self.rounds, "windy", "to_par", "1", "0", cluster="event", iters=500)
        self.assertAlmostEqual(a["estimate"], b["estimate"])
        self.assertGreater(b["high"] - b["low"], 2 * (a["high"] - a["low"]))
        self.assertEqual(b["n_units"], 40)
        self.assertEqual(a["unit"], "rows")
        self.assertIn("independent", a["note"])

    def test_generic_bootstrap_matches_fast_path_roughly(self):
        def stat(rs):
            w = [float(r["to_par"]) for r in rs if r["windy"] == "1"]
            c = [float(r["to_par"]) for r in rs if r["windy"] == "0"]
            return (sum(w) / len(w) - sum(c) / len(c)) if w and c else None
        gen = g.cluster_bootstrap(self.rounds, stat, cluster="event", iters=200)
        fast = g.group_diff_bootstrap(self.rounds, "windy", "to_par", "1", "0", cluster="event", iters=200)
        self.assertAlmostEqual(gen["estimate"], fast["estimate"])
        self.assertLess(abs((gen["high"] - gen["low"]) - (fast["high"] - fast["low"])), 1.5)

    def test_permutation_between_clusters(self):
        res = g.cluster_permutation_test(self.rounds, "windy", "to_par", "1", "0", cluster="event", iters=500)
        self.assertEqual(res["scheme"], "between clusters")
        self.assertEqual(res["n_units"], 40)
        rows_res = g.cluster_permutation_test(self.rounds, "windy", "to_par", "1", "0", iters=500)
        self.assertEqual(rows_res["scheme"], "rows")
        self.assertGreaterEqual(res["p"], rows_res["p"])

    def test_permutation_within_clusters(self):
        res = g.cluster_permutation_test(self.rounds, "division", "to_par", "MA1", "MA3",
                                         cluster="event", iters=300)
        self.assertEqual(res["scheme"], "within clusters")
        self.assertLess(res["p"], 0.01)

    def test_permutation_null(self):
        rows, _ = load("noise_gap.csv")
        tiny = [r for r in rows if r["case"] == "tiny"]
        res = g.cluster_permutation_test(tiny, "group", "y", "a", "b", iters=500)
        self.assertGreater(res["p"], 0.05)

    def test_n_label(self):
        self.assertEqual(g.n_label(self.rounds, "event"), "40 events (3,600 rows)")
        self.assertEqual(g.n_label(self.rounds), "3,600 rows")
        self.assertEqual(g.n_label(self.rounds, "player", unit_name="player"), "120 players (3,600 rows)")
        self.assertEqual(g.n_label(self.rounds[:1], "event"), "1 event (1 row)")


class TestNoise(unittest.TestCase):
    def setUp(self):
        rows, _ = load("noise_gap.csv")
        self.tiny = [r for r in rows if r["case"] == "tiny"]
        self.solid = [r for r in rows if r["case"] == "solid"]

    def test_tiny_gap_within_noise(self):
        b = g.group_diff_bootstrap(self.tiny, "group", "y", "a", "b", iters=1000)
        me = g.suggest_min_effect(r["y"] for r in self.tiny)
        self.assertEqual(g.gap_verdict(b["estimate"], b["low"], b["high"], me), "within noise")

    def test_solid_gap_real(self):
        b = g.group_diff_bootstrap(self.solid, "group", "y", "a", "b", iters=1000)
        me = g.suggest_min_effect(r["y"] for r in self.solid)
        self.assertEqual(g.gap_verdict(b["estimate"], b["low"], b["high"], me), "real")

    def test_rule(self):
        self.assertEqual(g.gap_verdict(0.04, -0.12, 0.2, 0.0), "within noise")
        self.assertEqual(g.gap_verdict(0.04, 0.01, 0.07, 0.1), "within noise")
        self.assertEqual(g.gap_verdict(-1.0, -1.3, -0.7, 0.1), "real")
        self.assertEqual(g.gap_verdict(0.5, 0.2, 0.8), "real")
        self.assertEqual(g.gap_verdict(None, None, None), "within noise")

    def test_suggest_min_effect(self):
        self.assertEqual(g.suggest_min_effect(["0", "1", "1", "true"]), 0.02)
        self.assertAlmostEqual(g.suggest_min_effect([0, 2, 4]), 0.1 * 1.632993, places=4)
        self.assertEqual(g.suggest_min_effect([]), 0.0)


class TestFormatting(unittest.TestCase):
    def test_ids_in_full(self):
        self.assertEqual(g.fmt_value(401756846.0), "401756846")
        self.assertEqual(g.fmt_value(4.01756846e8, role="id"), "401756846")
        self.assertEqual(g.fmt_value(12345678901234), "12345678901234")
        self.assertNotIn("e", g.fmt_value(1.5e7 + 0.5))

    def test_floats(self):
        self.assertEqual(g.fmt_value(12345.6), "12345.6")
        self.assertEqual(g.fmt_value(2.25), "2.25")
        self.assertEqual(g.fmt_value(0.0425), "0.0425")
        self.assertEqual(g.fmt_value(0.00001234), "0.00001234")
        self.assertEqual(g.fmt_value(-0.0), "0")
        self.assertEqual(g.fmt_value(None), "")
        self.assertEqual(g.fmt_value("Sanford"), "Sanford")

    def test_fmt_count(self):
        self.assertEqual(g.fmt_count(7325), "7,325")


class TestSkipped(unittest.TestCase):
    def test_render_and_lookup(self):
        s = g.Skipped()
        self.assertEqual(s.render(), "")
        self.assertFalse(s)
        s.add("homeTeam", "variants", "1,302 distinct values")
        s.add("id", "heaping", "role is id")
        self.assertEqual(len(s), 2)
        self.assertTrue(s.was_skipped("homeTeam"))
        self.assertTrue(s.was_skipped("id", "heaping"))
        self.assertFalse(s.was_skipped("id", "benford"))
        self.assertEqual(s.columns(), ["homeTeam", "id"])
        out = s.render()
        self.assertIn("## Skipped", out)
        self.assertIn("| homeTeam | variants | 1,302 distinct values |", out)


class TestArgs(unittest.TestCase):
    def test_common_args(self):
        p = g.add_common_args(argparse.ArgumentParser())
        a = p.parse_args(["--cluster", "event", "--roles", "pdga=id", "--roles", "x=count",
                          "--min-effect", "0.5", "--seed", "3", "--iters", "100"])
        self.assertEqual(a.cluster, "event")
        self.assertEqual(g.parse_roles(a.roles), {"pdga": "id", "x": "count"})
        self.assertEqual((a.min_effect, a.seed, a.iters), (0.5, 3, 100))
        d = p.parse_args([])
        self.assertEqual((d.cluster, d.roles, d.min_effect, d.seed, d.iters), (None, [], None, 7, 2000))

    def test_cluster_key(self):
        self.assertIsNone(g.cluster_key(None))
        k = g.cluster_key("a,b")
        self.assertEqual(k({"a": "1", "b": "2"}), ("1", "2"))
        self.assertEqual(g.cluster_key("a")({"a": "x"}), "x")


if __name__ == "__main__":
    unittest.main()
