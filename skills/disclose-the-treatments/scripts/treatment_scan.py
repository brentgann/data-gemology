#!/usr/bin/env python3
"""Look for marks that processing leaves on data: capping, imputation, fill,
interpolation, smoothing, sampling, quotas, and unit or currency conversion.

Standard library only. Every finding is a suspected treatment to confirm with
whoever produced the data, not a confirmed one.

    python3 -I treatment_scan.py data.csv
    python3 -I treatment_scan.py data.csv --time date
    python3 -I treatment_scan.py data.csv --time date --only revenue,visits

--time sorts rows by that column before the order-dependent checks (fill,
interpolation, smoothing). Without it, file order is used and the report says so.

Checks:
  clip         values piling up at the maximum or minimum (capping, winsorizing)
  impute       one value standing in for many, equal to the mean or median
  no-missing   a large file with no blanks anywhere
  fill         runs of an identical value in a column that otherwise varies
  interp       runs of equal steps (straight-line interpolation)
  smooth       a series with much less point-to-point noise than raw measurements
  precision    a mix of 2-decimal and 4+-decimal values (conversion, merged sources)
  coverage     a unique integer ID covering only part of its range (sampling, filtering)
  quota        every level of a category having the same or round counts
  round-n      a row count that is a round number
"""

import argparse
import csv
import math
import sys
from collections import Counter
from datetime import datetime

EMPTY = {"", "null", "none", "nan", "n/a", "na"}
DATE_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M",
                "%Y-%m-%d", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%Y/%m/%d", "%Y-%m"]


def num(raw):
    s = (raw or "").strip().replace(",", "").lstrip("$")
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def parse_dt(raw):
    s = (raw or "").strip().replace("Z", "").split("+")[0]
    if "." in s and ":" in s:
        s = s.split(".")[0]
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s, f)
        except ValueError:
            continue
    return None


def decimals(raw):
    s = raw.strip()
    return len(s.split(".")[1]) if "." in s and "e" not in s.lower() else 0


def sd(xs):
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def runs(seq, same):
    """Yield (start_index, length) of maximal runs where same(prev, cur) holds."""
    start = 0
    for i in range(1, len(seq) + 1):
        if i == len(seq) or not same(seq[i - 1], seq[i]):
            if i - start > 1:
                yield start, i - start
            start = i


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--time", help="column to sort by before order-dependent checks")
    ap.add_argument("--only", help="comma-separated columns to check (default all)")
    ap.add_argument("--min-run", type=int, default=4, help="shortest fill or interpolation run to report (default 4)")
    a = ap.parse_args()

    with open(a.csv, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit("No rows.")
    cols = list(rows[0].keys())
    check = [c.strip() for c in a.only.split(",")] if a.only else [c for c in cols if c != a.time]
    for c in check + ([a.time] if a.time else []):
        if c not in cols:
            sys.exit(f"Column not found: {c}. Columns: {', '.join(cols)}")
    n = len(rows)
    lines = list(range(2, n + 2))

    order_note = "file order"
    if a.time:
        keyed = [(parse_dt(r[a.time]), ln, r) for ln, r in zip(lines, rows)]
        bad = sum(k is None for k, _, _ in keyed)
        keyed = [k for k in keyed if k[0] is not None]
        keyed.sort(key=lambda k: k[0])
        ordered = [(ln, r) for _, ln, r in keyed]
        order_note = f"sorted by {a.time}" + (f" ({bad} rows with unreadable {a.time} left out of order checks)" if bad else "")
    else:
        ordered = list(zip(lines, rows))

    flags, notes = [], []
    missing_total = 0

    for col in check:
        raw = [(r[col] or "") for r in rows]
        present = [v for v in raw if v.strip().lower() not in EMPTY]
        missing = n - len(present)
        missing_total += missing
        vals = [num(v) for v in present]
        numeric = present and sum(v is not None for v in vals) >= 0.9 * len(present)

        if not numeric:
            # Quota: every level the same count, or every count round.
            c = Counter(v.strip() for v in present)
            if 2 <= len(c) <= 50 and len(present) >= 50:
                counts = list(c.values())
                if len(set(counts)) == 1:
                    flags.append((col, f"quota: all {len(c)} levels have exactly {counts[0]} rows; looks like a quota or stratified sample"))
                elif all(k % 100 == 0 for k in counts):
                    flags.append((col, f"quota: every level count is a multiple of 100 ({', '.join(f'{k}={v}' for k, v in c.most_common(6))})"))
            continue

        xs = [v for v in vals if v is not None]
        cnt = Counter(xs)
        distinct = len(cnt)
        if distinct <= 20:
            notes.append((col, f"{distinct} distinct values; skipped the continuous checks"))
            continue
        xs_sorted = sorted(xs)
        median = xs_sorted[len(xs) // 2]
        mean = sum(xs) / len(xs)
        span = xs_sorted[-1] - xs_sorted[0] or 1.0
        typical = sorted(cnt.values())[len(cnt) // 2]

        # Clip piles at either end.
        ends = []
        for label, v in (("maximum", xs_sorted[-1]), ("minimum", xs_sorted[0])):
            k = cnt[v]
            if k >= 5 and k / len(xs) >= 0.01 and k >= 5 * typical:
                ends.append(f"{k} values ({k / len(xs) * 100:.1f}%) sit exactly at the {label} {v:g}")
        if ends:
            kind = "winsorized at both ends" if len(ends) == 2 else "capped or floored"
            flags.append((col, f"clip: {'; '.join(ends)}; looks {kind}"))

        # Imputation: a heavy mode equal to the mean or median.
        mode, mk = cnt.most_common(1)[0]
        if mk / len(xs) >= 0.03 and mk >= 5 * typical:
            match = [label for label, target in (("mean", mean), ("median", median)) if abs(mode - target) <= 0.005 * span]
            if match:
                flags.append((col, f"impute: {mk} values ({mk / len(xs) * 100:.1f}%) are {mode:g}, which matches the column "
                                   f"{' and '.join(match)}; {missing} blanks remain"))

        # Precision mix.
        dps = Counter(min(decimals(v), 6) for v in present if num(v) is not None)
        low = sum(k for d, k in dps.items() if d <= 2) / len(xs)
        high = sum(k for d, k in dps.items() if d >= 4) / len(xs)
        if low >= 0.1 and high >= 0.1:
            flags.append((col, f"precision: {low * 100:.0f}% of values have 0-2 decimals and {high * 100:.0f}% have 4+; "
                               "looks like a conversion or two sources merged"))

        # Coverage of a unique integer ID.
        if distinct == len(xs) == n and all(x == int(x) for x in xs) and span >= n:
            cover = n / (span + 1)
            if cover < 0.9:
                steps = Counter(int(b - a2) for a2, b in zip(xs_sorted, xs_sorted[1:]))
                step, sk = steps.most_common(1)[0]
                every = f"; {sk / (n - 1) * 100:.0f}% of gaps are exactly {step}, like a systematic every-{step}th sample" if step > 1 and sk / (n - 1) > 0.5 else ""
                flags.append((col, f"coverage: {n} unique IDs span {xs_sorted[0]:g} to {xs_sorted[-1]:g}, {cover * 100:.0f}% of the range{every}"))

        # Order-dependent checks.
        seq = [(ln, num(r[col])) for ln, r in ordered if num(r[col]) is not None]
        ys = [y for _, y in seq]
        if len(ys) < 30:
            continue
        d1 = [b - a2 for a2, b in zip(ys, ys[1:])]
        dp_max = max(dps) if dps else 0
        tol = max(1e-9 * (abs(mean) + span), 1.5 * 10 ** -dp_max)
        whole_linear = sd(d1) <= tol
        if whole_linear:
            notes.append((col, "every step is the same; looks like an index or counter, skipped fill, interpolation, and smoothing"))
            continue

        fill = [(s, l) for s, l in runs(ys, lambda p, q: p == q) if l >= a.min_run]
        if fill:
            covered = sum(l for _, l in fill)
            longest = max(fill, key=lambda r: r[1])
            flags.append((col, f"fill: {len(fill)} runs of a repeated value cover {covered} rows ({covered / len(ys) * 100:.1f}%); "
                               f"longest is {longest[1]} rows of {ys[longest[0]]:g} from line {seq[longest[0]][0]} ({order_note})"))

        interp = [(s, l + 1) for s, l in runs(d1, lambda p, q: abs(p - q) <= tol and abs(q) > tol) if l + 1 >= a.min_run]
        if interp:
            covered = sum(l for _, l in interp)
            longest = max(interp, key=lambda r: r[1])
            flags.append((col, f"interp: {len(interp)} runs of equal steps cover {covered} rows ({covered / len(ys) * 100:.1f}%); "
                               f"longest is {longest[1]} rows from line {seq[longest[0]][0]}, step {d1[longest[0]]:g} ({order_note})"))

        # Smoothness: lag-1 autocorrelation of what's left after a 15-point centered trend.
        # Raw measurements with noise sit near 0; moving averages and exponential
        # smoothing push it to 0.5 or more. A naturally smooth series (a cumulative
        # total, a price with little noise) also scores high, so this stays a question.
        h = 7
        trend = [sum(ys[max(0, i - h):i + h + 1]) / len(ys[max(0, i - h):i + h + 1]) for i in range(len(ys))]
        res = [y - t for y, t in zip(ys, trend)]
        rm = sum(res) / len(res)
        den = sum((r - rm) ** 2 for r in res)
        ac = sum((p - rm) * (q - rm) for p, q in zip(res, res[1:])) / den if den else 0.0
        line = (f"smooth: lag-1 autocorrelation of the detrended series is {ac:.2f} "
                f"(raw noisy data sits near 0; n={len(ys)}, {order_note})")
        if ac >= 0.5:
            flags.append((col, line + "; looks smoothed, or the series is naturally smooth (a running total, a slow-moving level)"))
        else:
            notes.append((col, line))

    # File-level checks.
    if missing_total == 0 and n >= 500:
        flags.append(("(file)", f"no-missing: {n} rows and not one blank in {len(check)} columns; ask whether gaps were filled or incomplete rows dropped"))
    if n >= 500 and (n % 1000 == 0 or n % 500 == 0):
        flags.append(("(file)", f"round-n: exactly {n} rows; looks like a sample, an export limit, or a page size"))
    elif n >= 100 and n % 100 == 0:
        notes.append(("(file)", f"round-n: {n} rows is a multiple of 100; could be a limit or chance"))

    print(f"# Treatment scan: {a.csv}\n")
    print(f"{n} rows, {len(cols)} columns; checked {len(check)}; order checks use {order_note}.")
    print("\n## Suspected treatments\n")
    print("\n".join(f"- **{c}**: {m}" for c, m in flags) if flags else "- Nothing crossed a threshold.")
    print("\n## Checked, below threshold or skipped\n")
    print("\n".join(f"- **{c}**: {m}" for c, m in notes) if notes else "- None.")


if __name__ == "__main__":
    main()
