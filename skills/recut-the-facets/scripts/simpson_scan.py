#!/usr/bin/env python3
"""Check whether an aggregate comparison holds up inside each slice of the data.

Standard library plus the plugin's lib/gemcore.py. Reads a CSV, compares two
groups on one outcome, then repeats the comparison inside every level of each
slicer column. A slice only counts as FLIPPED when its gap points the other
way AND is bigger than noise (a bootstrap interval that excludes zero, and at
least --min-effect). A slicer only shows a REVERSAL when most of its
comparable slices flip, and at least two do.

    python3 simpson_scan.py data.csv --group treatment --outcome success \\
        --slice stone_size --slice hospital

    python3 simpson_scan.py rounds.csv --group season --outcome to_par_18 \\
        --focus 2025,2023 --slice layout --cluster event

    python3 simpson_scan.py games.csv --group site --outcome margin \\
        --baseline-col elo_expected_margin --slice conference --cluster game_id

Options worth knowing:
  --outcome       0/1 (true/false, yes/no) gives a rate; numbers give a mean.
  --baseline-col  compare outcome minus this column (an expected value such as
                  an Elo-implied margin or a layout's scoring average). This is
                  the mix-adjusted comparison.
  --focus A,B     the two groups to compare. Default with two groups: both.
                  With three or more: the highest and lowest groups in the
                  aggregate. Set --focus whenever you have three or more groups,
                  since the pair you care about is often not the extremes.
  --pairs all     compare every pair of groups instead.
  --cluster       column holding the independent unit (game, event, player).
                  Intervals resample whole clusters, and n shows clusters and rows.
  --weight        count column for pre-aggregated rows (one row per group and
                  slice with a count). Whole-number counts are expanded to rows.
  --min-n         fewest rows per group inside a slice to compare it (default 20).
  --min-units     with --cluster, fewest clusters per group inside a slice (default 5).

--slice takes a comma list or repeats (--slice a,b or --slice a --slice b).
Numeric slicers with many values are cut into quantile bins (--bins, default 4).

Slicer verdicts, strongest first: REVERSAL, MOSTLY MIX, partial flip,
UNCONFIRMED, holds in direction, holds, NO AGGREGATE GAP. The SUMMARY prints
one self-contained sentence per slicer, safe to repeat as written.
ID, text, and date columns are skipped as slicers and listed as skipped.
"""

import argparse
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import gemcore  # noqa: E402

MAX_EXPANDED_ROWS = 2_000_000
SUSPECT_SHARE = 0.95   # a group with this share of its rows in one level ...
OTHER_SHARE = 0.60     # ... while the other group has under this share there
RANK = ["REVERSAL", "MOSTLY MIX", "partial flip", "UNCONFIRMED", "holds in direction",
        "holds", "NO AGGREGATE GAP", "nothing comparable"]


def plural(word, k):
    return word if k == 1 or word.endswith("s") else word + "s"


def fmt(x, is_rate):
    if x is None:
        return "?"
    return f"{x * 100:.1f}%" if is_rate else gemcore.fmt_value(round(x, 4) if abs(x) < 1e5 else x)


def fmt_gap(x, is_rate):
    if x is None:
        return "?"
    return f"{x * 100:+.1f} pts" if is_rate else f"{x:+.4g}"


def bin_numeric(rows, col, bins):
    """Replace a numeric column's values with quantile-bin labels when it has many levels."""
    vals = sorted(n for n in (gemcore.to_number(r[col]) for r in rows) if n is not None)
    if len(set(vals)) <= max(bins * 2, 8) or len(vals) < len(rows) * 0.9:
        return False
    edges = [vals[int(len(vals) * i / bins)] for i in range(1, bins)]
    for r in rows:
        n = gemcore.to_number(r[col])
        if n is None:
            r[col] = "(blank)"
            continue
        i = sum(n > e for e in edges)
        lo = vals[0] if i == 0 else edges[i - 1]
        hi = edges[i] if i < len(edges) else vals[-1]
        r[col] = f"q{i + 1} [{lo:g}..{hi:g}]"
    return True


def std_bootstrap(recs, a, b, level_of, keyf, iters, seed, alpha=0.05):
    """Directly standardized gap (a minus b) over levels both groups have, with a
    cluster bootstrap interval. Local helper: gemcore's generic cluster_bootstrap
    rebuilds rows every draw, which is too slow for a scan over many slicers.

    Each unit holds per-level [sum_a, n_a, sum_b, n_b]. Weights are the pooled
    row counts of the levels both groups have, recomputed in every draw.
    """
    units = defaultdict(lambda: defaultdict(lambda: [0.0, 0, 0.0, 0]))
    for i, r in enumerate(recs):
        if r["g"] not in (a, b):
            continue
        k = keyf(r["row"]) if keyf else i
        c = units[k][level_of(r)]
        if r["g"] == a:
            c[0] += r["y"]
            c[1] += 1
        else:
            c[2] += r["y"]
            c[3] += 1
    units = [dict(u) for u in units.values()]

    def stat(sample):
        tot = defaultdict(lambda: [0.0, 0, 0.0, 0])
        for u in sample:
            for lvl, c in u.items():
                t = tot[lvl]
                t[0] += c[0]
                t[1] += c[1]
                t[2] += c[2]
                t[3] += c[3]
        num = den = 0.0
        for t in tot.values():
            if t[1] and t[3]:
                w = t[1] + t[3]
                num += (t[0] / t[1] - t[2] / t[3]) * w
                den += w
        return num / den if den else None

    est = stat(units)
    rng = random.Random(seed)
    m = len(units)
    draws = []
    for _ in range(iters):
        v = stat([units[rng.randrange(m)] for _ in range(m)])
        if v is not None:
            draws.append(v)
    draws.sort()
    pct = gemcore._percentile
    return est, pct(draws, alpha / 2), pct(draws, 1 - alpha / 2)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--group", required=True, help="column holding the groups being compared")
    ap.add_argument("--outcome", required=True, help="0/1 column (rate) or numeric column (mean)")
    ap.add_argument("--slice", action="append", default=[],
                    help="slicer column; repeat, or omit to try every other usable column")
    ap.add_argument("--baseline-col", help="compare outcome minus this column (an expected value)")
    ap.add_argument("--focus", help="the two groups to compare, as A,B")
    ap.add_argument("--pairs", choices=["focus", "all"], default="focus",
                    help="'all' compares every pair of groups (default: one pair)")
    ap.add_argument("--weight", help="count column for pre-aggregated rows")
    ap.add_argument("--min-n", type=int, default=20, help="fewest rows per group inside a slice (default 20)")
    ap.add_argument("--min-units", type=int, default=5, help="with --cluster, fewest clusters per group inside a slice (default 5)")
    ap.add_argument("--bins", type=int, default=4)
    ap.add_argument("--max-levels", type=int, default=30, help="skip slicers with more levels than this")
    gemcore.add_common_args(ap)
    ap.set_defaults(iters=1000)
    a = ap.parse_args()
    a.slice = [c.strip() for item in a.slice for c in item.split(",") if c.strip()]

    rows, cols = gemcore.read_csv(a.csv)
    if not rows:
        sys.exit("No rows.")
    named = [a.group, a.outcome] + a.slice + [c for c in (a.weight, a.baseline_col) if c]
    if a.cluster:
        named += [c.strip() for c in a.cluster.split(",")]
    for c in named:
        if c not in cols:
            sys.exit(f"Column not found: {c!r}. Columns: {', '.join(cols)}")

    # Pre-aggregated rows: expand whole-number counts into one row each.
    expanded_from = None
    if a.weight:
        total = 0
        for r in rows:
            w = gemcore.to_number(r[a.weight])
            if w is None or w < 0 or w != int(w):
                sys.exit(f"--weight needs whole-number counts; got {r[a.weight]!r}. "
                         "For fractional weights, pass the unweighted rows instead.")
            total += int(w)
        if total > MAX_EXPANDED_ROWS:
            sys.exit(f"--weight would expand to {total:,} rows; pass the raw rows instead.")
        expanded_from = len(rows)
        rows = [r for r in rows for _ in range(int(gemcore.to_number(r[a.weight])))]

    keyf = gemcore.cluster_key(a.cluster)
    recs, dropped = [], 0
    for r in rows:
        y = gemcore.to_number(r[a.outcome])
        if a.baseline_col:
            base = gemcore.to_number(r[a.baseline_col])
            y = None if (y is None or base is None) else y - base
        g = (r[a.group] or "").strip()
        if y is None or gemcore.is_blank(g):
            dropped += 1
            continue
        recs.append({"g": g, "y": y, "row": r})
    if not recs:
        sys.exit("No rows with a readable group and outcome.")

    is_rate = (not a.baseline_col) and all(rec["y"] in (0.0, 1.0) for rec in recs)
    min_effect = a.min_effect if a.min_effect is not None else gemcore.suggest_min_effect([rec["y"] for rec in recs])
    metric = "rate" if is_rate else "mean"
    outcome_name = f"{a.outcome} minus {a.baseline_col}" if a.baseline_col else a.outcome

    def group_stats(subset):
        s = defaultdict(lambda: [0.0, 0, set()])
        for i, rec in enumerate(subset):
            t = s[rec["g"]]
            t[0] += rec["y"]
            t[1] += 1
            t[2].add(keyf(rec["row"]) if keyf else i)
        return {g: (t[0] / t[1], t[1], len(t[2])) for g, t in s.items()}

    agg = group_stats(recs)
    order = sorted(agg, key=lambda g: -agg[g][0])
    if len(order) < 2:
        sys.exit("Need at least two groups to compare.")

    # Which pairs to judge.
    if a.focus:
        fa, _, fb = a.focus.partition(",")
        fa, fb = fa.strip(), fb.strip()
        for g in (fa, fb):
            if g not in agg:
                sys.exit(f"--focus group not found: {g!r}. Groups: {', '.join(order[:20])}")
        pairs = [(fa, fb)]
    elif a.pairs == "all":
        pairs = [(order[i], order[j]) for i in range(len(order)) for j in range(i + 1, len(order))]
    else:
        pairs = [(order[0], order[-1])]

    unit_word = None
    if a.cluster:
        unit_word = a.cluster.replace(",", "+")
    print(f"{gemcore.n_label([r['row'] for r in recs], a.cluster)}"
          + (f", expanded from {expanded_from} weighted rows" if expanded_from else "")
          + f"; outcome '{outcome_name}' as a {metric}; {dropped} rows with an unreadable group or outcome skipped.")
    print(f"Smallest gap worth calling real: {fmt_gap(min_effect, is_rate)} "
          f"({'--min-effect' if a.min_effect is not None else 'default: 2 points for rates, 0.1 SD for means'}). "
          f"Intervals: {a.iters} bootstrap draws, seed {a.seed}, "
          + (f"resampling whole {unit_word} clusters." if a.cluster else "resampling rows (no --cluster, so rows are treated as independent)."))
    if len(order) > 2:
        shown = ", ".join(f"{A} vs {B}" for A, B in pairs[:6]) + (" ..." if len(pairs) > 6 else "")
        if a.focus:
            print(f"{len(order)} groups; judging {shown} (from --focus).")
        elif a.pairs == "all":
            print(f"{len(order)} groups; judging every pair: {shown}.")
        else:
            print(f"{len(order)} groups and no --focus, so judging the highest and lowest groups in the aggregate: "
                  f"{shown}. If that's not the comparison you care about, pass --focus A,B (or --pairs all).")

    print(f"\nAGGREGATE by {a.group}:")
    for g in order:
        mean, n, k = agg[g]
        n_txt = f"n={n:,}" + (f" ({k:,} {plural(unit_word, k)})" if a.cluster else "")
        print(f"  {g:<24} {fmt(mean, is_rate):>10}   {n_txt}")

    # Slicers.
    roles = gemcore.classify_columns(rows, cols, overrides=gemcore.parse_roles(a.roles))
    skipped = gemcore.Skipped()
    reserved = {a.group, a.outcome, a.weight, a.baseline_col}
    if a.cluster:
        reserved |= {c.strip() for c in a.cluster.split(",")}
    if a.slice:
        slicers = a.slice
    else:
        slicers = []
        for c in cols:
            if c in reserved:
                continue
            if roles.get(c) in ("id", "text", "datetime", "empty", "constant"):
                skipped.add(c, "slicer", f"role {roles.get(c)}")
                continue
            slicers.append(c)

    pair_results = []
    for A, B in pairs:
        bs = gemcore.group_diff_bootstrap(recs, "g", lambda rec: rec["y"], A, B,
                                          cluster=(lambda rec: keyf(rec["row"])) if keyf else None,
                                          iters=a.iters, seed=a.seed)
        agg_gap = bs["estimate"]
        agg_verdict = gemcore.gap_verdict(agg_gap, bs["low"], bs["high"], min_effect)
        print(f"\n== {A} vs {B}: aggregate gap {fmt_gap(agg_gap, is_rate)} "
              f"(95% interval {fmt_gap(bs['low'], is_rate)} to {fmt_gap(bs['high'], is_rate)}): {agg_verdict.upper()}")
        if agg_verdict != "real":
            print("   The aggregate gap isn't distinguishable from noise, so there's no reliable difference to reverse. "
                  "Slices are still shown; a real gap inside a slice means the aggregate may be hiding it.")
        sign = 1 if (agg_gap or 0) >= 0 else -1

        for s in slicers:
            srecs = [rec for rec in recs if rec["g"] in (A, B)]
            work = [dict(rec["row"]) for rec in srecs]
            binned = bin_numeric(work, s, a.bins)
            for rec, w in zip(srecs, work):
                lv = (w[s] or "").strip()
                rec["lvl"] = lv if lv else "(blank)"
            levels = sorted({rec["lvl"] for rec in srecs}, key=str)
            if len(levels) > a.max_levels:
                skipped.add(s, "slicer", f"{len(levels)} levels, over --max-levels {a.max_levels}")
                continue
            by_lvl = defaultdict(list)
            for rec in srecs:
                by_lvl[rec["lvl"]].append(rec)

            # A slicer that one group sits almost entirely inside, while the other
            # group mostly doesn't, often means the column is coded differently
            # for that group (league play scores everyone as one division).
            suspect = None
            for g, other in ((A, B), (B, A)):
                gl = Counter(rec["lvl"] for rec in srecs if rec["g"] == g and rec["lvl"] != "(blank)")
                ol = Counter(rec["lvl"] for rec in srecs if rec["g"] == other and rec["lvl"] != "(blank)")
                if not gl or len(ol) < 2:
                    continue
                lvl0, k0 = gl.most_common(1)[0]
                gshare = k0 / sum(gl.values())
                oshare = ol.get(lvl0, 0) / sum(ol.values())
                if gshare >= SUSPECT_SHARE and oshare < OTHER_SHARE:
                    suspect = (g, lvl0, gshare, other, oshare)
                    break

            lines, one_sided = [], []
            counts = {"FLIPPED": 0, "same direction": 0, "within noise": 0, "too thin": 0, "suspect": 0}
            opp_noise = 0
            for lvl in levels:
                sub = by_lvl[lvl]
                st = group_stats(sub)
                if A not in st or B not in st:
                    only = A if A in st else B
                    _, n_only, k_only = st[only]
                    share = n_only / agg[only][1] * 100
                    one_sided.append((lvl, only, n_only, k_only, share))
                    continue
                (_, na_, ka), (_, nb_, kb) = st[A], st[B]
                thin = na_ < a.min_n or nb_ < a.min_n or bool(a.cluster and (ka < a.min_units or kb < a.min_units))
                parts = []
                for g, (m_, n_, k_) in ((A, st[A]), (B, st[B])):
                    parts.append(f"{g}: {fmt(m_, is_rate)} (n={n_:,}" + (f", {k_:,} {plural(unit_word, k_)}" if a.cluster else "")
                                 + f", {n_ / agg[g][1] * 100:.0f}% of {g})")
                if thin:
                    counts["too thin"] += 1
                    status = "too thin"
                    gap_txt = ""
                else:
                    sb = gemcore.group_diff_bootstrap(sub, "g", lambda rec: rec["y"], A, B,
                                                      cluster=(lambda rec: keyf(rec["row"])) if keyf else None,
                                                      iters=a.iters, seed=a.seed)
                    v = gemcore.gap_verdict(sb["estimate"], sb["low"], sb["high"], min_effect)
                    opposite = sb["estimate"] * sign < 0
                    if suspect and lvl == suspect[1]:
                        status = "suspect"
                    elif v == "real":
                        status = "FLIPPED" if opposite else "same direction"
                    else:
                        status = "within noise"
                        opp_noise += opposite
                    counts[status] += 1
                    gap_txt = (f" gap {fmt_gap(sb['estimate'], is_rate)} [{fmt_gap(sb['low'], is_rate)}, "
                               f"{fmt_gap(sb['high'], is_rate)}]"
                               + (" (points the other way)" if status in ("within noise", "suspect") and opposite else "")
                               + (", not counted" if status == "suspect" else ""))
                lines.append(f"  {str(lvl):<22} {status:<15}{gap_txt}\n      " + " | ".join(parts))

            comparable = counts["FLIPPED"] + counts["same direction"] + counts["within noise"]
            flips = counts["FLIPPED"]
            real_inside = flips + counts["same direction"]

            # Standardization over levels both groups have.
            one_levels = {o[0] for o in one_sided}
            both_recs = [rec for rec in srecs if rec["lvl"] not in one_levels]
            coverage = len(both_recs) / len(srecs) if srecs else 0.0
            std = None
            if both_recs and comparable:
                est, lo, hi = std_bootstrap(both_recs, A, B, lambda rec: rec["lvl"], keyf, a.iters, a.seed)
                if est is not None:
                    std = (est, lo, hi, gemcore.gap_verdict(est, lo, hi, min_effect))
            gap_without = None
            if one_sided:
                gs = group_stats(both_recs)
                if A in gs and B in gs:
                    gap_without = gs[A][0] - gs[B][0]

            def under_half(x):
                return x is not None and agg_gap and abs(x) < 0.5 * abs(agg_gap)

            std_reverses = bool(std and std[3] == "real" and std[0] * sign < 0)
            mix = under_half(std[0] if std else None) or under_half(gap_without)

            # Verdict, strongest first.
            if agg_verdict != "real":
                key = "NO AGGREGATE GAP"
            elif comparable >= 2 and flips > comparable / 2:
                key = "REVERSAL"
            elif std_reverses or mix:
                key = "MOSTLY MIX"
            elif flips:
                key = "partial flip"
            elif comparable >= 2 and opp_noise > comparable / 2:
                key = "UNCONFIRMED"
            elif comparable == 0:
                key = "nothing comparable"
            elif std and std[3] != "real":
                key = "holds in direction"
            else:
                key = "holds"

            verdict = key
            if key == "NO AGGREGATE GAP":
                if real_inside:
                    verdict += f"; {real_inside} slice(s) show a real gap"
                if not real_inside and comparable >= 2 and opp_noise > comparable / 2:
                    verdict += "; point estimates turn the other way in most slices, all within noise"
                if std and under_half(std[0]):
                    verdict += "; mix accounts for most of the raw gap"
            elif key == "UNCONFIRMED":
                verdict += ": points the other way in most slices, all within noise"
            elif key == "MOSTLY MIX" and flips:
                verdict += f"; {flips} slice(s) flip"
            if std_reverses and agg_verdict == "real":
                verdict += "; standardized gap reverses"

            std_txt = ""
            if std:
                est, lo, hi, sv = std
                std_txt = (f"  standardized to the pooled mix: gap {fmt_gap(est, is_rate)} "
                           f"[{fmt_gap(lo, is_rate)}, {fmt_gap(hi, is_rate)}], {sv}")
                if coverage < 0.999:
                    std_txt += f" (over the levels both groups have: {coverage * 100:.0f}% of rows)"
                if under_half(est):
                    std_txt += "; under half the aggregate gap, so most of the aggregate is mix"

            # One self-contained sentence for the SUMMARY.
            agg_s = f"{fmt_gap(agg_gap, is_rate)} overall"
            std_s = (f"{fmt_gap(std[0], is_rate)} with the {s} mix held fixed "
                     f"({'real' if std[3] == 'real' else 'within noise'})") if std else None
            if key == "REVERSAL":
                sentence = (f"REVERSAL: {A} vs {B} is {agg_s} but flips in {flips} of {comparable} comparable {s} slices"
                            + (f", and {std_s}." if std_s else "."))
            elif key == "MOSTLY MIX":
                how = std_s if (std and under_half(std[0]) or std_reverses) else \
                    f"{fmt_gap(gap_without, is_rate)} without the {s} levels only one group has"
                sentence = f"MOSTLY MIX: {A} vs {B} is {agg_s} but {how}, so most of the gap comes from the {s} mix."
            elif key == "partial flip":
                sentence = (f"PARTIAL FLIP: {A} vs {B} is {agg_s}; {flips} of {comparable} comparable {s} slices flip, "
                            f"not enough for a reversal" + (f"; {std_s}." if std_s else "."))
            elif key == "UNCONFIRMED":
                sentence = (f"UNCONFIRMED: {A} vs {B} is {agg_s}; most {s} slices point the other way, "
                            f"but none clears the noise test.")
            elif key == "holds in direction":
                sentence = (f"HOLDS IN DIRECTION: {A} vs {B} is {agg_s}, no {s} slice flips, "
                            f"but {std_s}, so the size isn't confirmed.")
            elif key == "holds":
                sentence = f"HOLDS: {A} vs {B} is {agg_s}, no {s} slice flips, and {std_s}."
            elif key == "nothing comparable":
                sentence = (f"NOTHING COMPARABLE: the only {s} level with enough of both {A} and {B} is the suspect one."
                            if counts["suspect"] else
                            f"NOTHING COMPARABLE: no {s} level has enough of both {A} and {B} to compare.")
            else:
                sentence = f"NO AGGREGATE GAP: {A} vs {B} is {agg_s}, within noise"
                if not real_inside and comparable >= 2 and opp_noise > comparable / 2:
                    sentence += f"; most {s} slices point the other way, but none clears the noise test"
                if std and under_half(std[0]):
                    sentence += f"; {std_s}, so the {s} mix accounts for most of the raw difference"
                if real_inside or (std and std[3] == "real"):
                    sentence += ("; a slice or the standardized gap is real, so the aggregate interval is borderline. "
                                 "Separate bootstraps can disagree near zero; read the slices.")
                else:
                    sentence += "."
            if suspect:
                g, lvl0, gshare, other, oshare = suspect
                sentence += (f" Suspect slicer: {gshare * 100:.0f}% of {g} is '{lvl0}' against {oshare * 100:.0f}% of {other}; "
                             f"check that {s} means the same thing in both groups. That slice isn't counted.")

            pair_results.append((A, B, s, key, sentence, counts))
            print(f"\nSLICE {s}{' (binned)' if binned else ''}: {verdict}  "
                  f"[{flips} flipped, {counts['same direction']} same direction, {counts['within noise']} within noise, "
                  f"{counts['too thin']} too thin" + (f", {counts['suspect']} suspect" if counts["suspect"] else "")
                  + (f", {len(one_sided)} in one group only" if one_sided else "") + "]")
            if suspect:
                g, lvl0, gshare, other, oshare = suspect
                print(f"  WARNING: {gshare * 100:.0f}% of {g}'s rows are '{lvl0}', against {oshare * 100:.0f}% of {other}'s. "
                      f"If {s} is coded differently for {g} (everyone filed under one value), the slices aren't like for like. "
                      f"The '{lvl0}' slice is shown but not counted.")
            nblank = sum(1 for rec in srecs if rec["lvl"] == "(blank)")
            if nblank:
                print(f"  {nblank:,} rows have no {s} value; they're kept as a '(blank)' level.")
            print("\n".join(lines) if lines else "  (no level has both groups)")
            if one_sided:
                print("  In one group only (left out of the slice comparisons, but part of the aggregate):")
                for lvl, only, n_only, k_only, share in one_sided:
                    print(f"    {str(lvl):<22} only in {only}: n={n_only:,}" + (f" ({k_only:,} {plural(unit_word, k_only)})" if a.cluster else "")
                          + f", {share:.0f}% of {only}")
                if gap_without is not None:
                    print(f"    Aggregate gap without them: {fmt_gap(gap_without, is_rate)} "
                          f"(with them: {fmt_gap(agg_gap, is_rate)})")
            if std_txt:
                print(std_txt)

    print("\nSUMMARY (one sentence per slicer, safe to repeat as written)")
    for A, B, s, key, sentence, counts in sorted(pair_results, key=lambda t: (RANK.index(t[3]), t[2])):
        prefix = f"By {s}" + (f", {A} vs {B}" if len(pairs) > 1 else "")
        print(f"  {prefix}: {sentence}")
    if skipped:
        print("\n" + skipped.render("Skipped as slicers"))


if __name__ == "__main__":
    main()
