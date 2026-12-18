#!/usr/bin/env python3
"""Check whether an aggregate comparison holds up inside each slice of the data.

Standard library only. Reads a CSV, compares the groups in one column on one
outcome, then repeats the comparison inside every level of each slicer column
and flags slices where the order of the groups flips or the gap vanishes.

    python3 simpson_scan.py data.csv --group treatment --outcome success \
        --slice stone_size --slice hospital

--outcome is either a 0/1 (or true/false, yes/no) column, which gives a rate,
or a numeric column, which gives a mean. Add --weight to use a count column
for pre-aggregated rows (one row per group and slice, with a count).
Numeric slicers with many values are cut into quantile bins (--bins, default 4).
"""

import argparse
import csv
import sys
from collections import defaultdict

TRUE = {"1", "true", "t", "yes", "y"}
FALSE = {"0", "false", "f", "no", "n"}


def parse_outcome(raw):
    v = raw.strip().lower()
    if v in TRUE:
        return 1.0
    if v in FALSE:
        return 0.0
    try:
        return float(v)
    except ValueError:
        return None


def as_number(raw):
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def bin_numeric(rows, col, bins):
    """Replace a numeric column's values with quantile-bin labels when it has many levels."""
    vals = sorted(n for n in (as_number(r[col]) for r in rows) if n is not None)
    distinct = len(set(vals))
    if distinct <= max(bins * 2, 8) or len(vals) < len(rows) * 0.9:
        return False
    edges = [vals[int(len(vals) * i / bins)] for i in range(1, bins)]
    for r in rows:
        n = as_number(r[col])
        if n is None:
            r[col] = "(missing)"
            continue
        i = sum(n > e for e in edges)
        lo = vals[0] if i == 0 else edges[i - 1]
        hi = edges[i] if i < len(edges) else vals[-1]
        r[col] = f"q{i + 1} [{lo:g}..{hi:g}]"
    return True


def summarize(rows, group, outcome, weight, key=None):
    """Return {slice: {group: [weighted_sum, weight_total, row_count]}}."""
    out = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0, 0]))
    for r in rows:
        y = parse_outcome(r[outcome])
        if y is None:
            continue
        w = as_number(r[weight]) if weight else 1.0
        if w is None:
            continue
        s = r[key] if key else "ALL"
        cell = out[s][r[group]]
        cell[0] += y * w
        cell[1] += w
        cell[2] += 1
    return out


def order(cells, min_n):
    """Groups sorted by metric, highest first, skipping groups under min_n."""
    ok = {g: c[0] / c[1] for g, c in cells.items() if c[1] >= min_n and c[1] > 0}
    return sorted(ok, key=lambda g: -ok[g]), ok


def fmt(x, is_rate):
    return f"{x * 100:.1f}%" if is_rate else f"{x:.4g}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--group", required=True, help="column holding the things being compared")
    ap.add_argument("--outcome", required=True, help="0/1 column (rate) or numeric column (mean)")
    ap.add_argument("--slice", action="append", default=[], help="slicer column; repeat, or omit to try every other column")
    ap.add_argument("--weight", help="count column for pre-aggregated rows")
    ap.add_argument("--min-n", type=float, default=20, help="smallest group-in-slice to compare (default 20)")
    ap.add_argument("--bins", type=int, default=4)
    ap.add_argument("--max-levels", type=int, default=30, help="skip slicers with more levels than this")
    a = ap.parse_args()

    with open(a.csv, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit("No rows.")
    cols = list(rows[0].keys())
    for c in [a.group, a.outcome] + a.slice + ([a.weight] if a.weight else []):
        if c not in cols:
            sys.exit(f"Column not found: {c}. Columns: {', '.join(cols)}")

    ys = [parse_outcome(r[a.outcome]) for r in rows]
    dropped = sum(y is None for y in ys)
    is_rate = all(y in (0.0, 1.0) for y in ys if y is not None)
    metric = "rate" if is_rate else "mean"

    slicers = a.slice or [c for c in cols if c not in (a.group, a.outcome, a.weight)]

    print(f"{len(rows)} rows; outcome '{a.outcome}' as a {metric}; {dropped} rows with unreadable outcome skipped.")
    agg = summarize(rows, a.group, a.outcome, a.weight)["ALL"]
    agg_order, agg_val = order(agg, 0)
    print(f"\nAGGREGATE by {a.group}:")
    for g in agg_order:
        print(f"  {g:<24} {fmt(agg_val[g], is_rate):>10}   n={agg[g][1]:g}")
    if len(agg_order) < 2:
        sys.exit("Need at least two groups to compare.")

    findings = []
    for s in slicers:
        binned = bin_numeric(rows, s, a.bins)
        levels = {r[s] for r in rows}
        if len(levels) > a.max_levels:
            print(f"\nSKIP {s}: {len(levels)} levels (over --max-levels).")
            continue
        by = summarize(rows, a.group, a.outcome, a.weight, key=s)
        flips, same, thin = 0, 0, 0
        lines = []
        # Mix: each group's share of its own total that falls in this slice.
        for lvl in sorted(by, key=str):
            cells = by[lvl]
            o, v = order(cells, a.min_n)
            if len(o) < 2:
                thin += 1
                status = "too few to compare"
            elif o == [g for g in agg_order if g in o]:
                same += 1
                status = "same order"
            else:
                flips += 1
                status = "FLIPPED"
            parts = []
            for g in agg_order:
                c = cells.get(g)
                if not c or c[1] == 0:
                    parts.append(f"{g}: -")
                    continue
                share = c[1] / agg[g][1] * 100
                parts.append(f"{g}: {fmt(c[0] / c[1], is_rate)} (n={c[1]:g}, {share:.0f}% of {g})")
            lines.append(f"  {str(lvl):<22} {status:<18} " + " | ".join(parts))

        # Direct standardization: reweight every group to the pooled slice mix.
        total_w = sum(sum(c[1] for c in by[l].values()) for l in by)
        std = {}
        for g in agg_order:
            num = den = 0.0
            for l in by:
                c = by[l].get(g)
                pool = sum(x[1] for x in by[l].values())
                if c and c[1] > 0:
                    num += (c[0] / c[1]) * pool
                    den += pool
            if den:
                std[g] = (num / den, den / total_w)
        std_order = sorted(std, key=lambda g: -std[g][0])

        verdict = "REVERSAL" if flips and flips >= same else ("partial flip" if flips else "holds")
        if std_order and std_order[0] != agg_order[0]:
            verdict += "; standardized leader changes"
        findings.append((s, verdict, flips, same, thin))
        print(f"\nSLICE {s}{' (binned)' if binned else ''}: {verdict}  [{flips} flipped, {same} same, {thin} too thin]")
        print("\n".join(lines))
        print("  standardized to pooled mix: " + " | ".join(
            f"{g}: {fmt(std[g][0], is_rate)}" + (f" (covers {std[g][1] * 100:.0f}% of weight)" if std[g][1] < 0.999 else "")
            for g in std_order))

    print("\nSUMMARY")
    for s, verdict, flips, same, thin in sorted(findings, key=lambda f: (-f[2], f[0])):
        print(f"  {s:<24} {verdict}")


if __name__ == "__main__":
    main()
