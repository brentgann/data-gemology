#!/usr/bin/env python3
"""Scratch a finding: does a difference between two groups survive changed assumptions?

Standard library only. Takes a CSV, a group column with the two groups being
compared, and an outcome (0/1 for a rate, numeric for a mean). Computes the
baseline difference, then reruns it under a battery of scratches and rates how
hard the finding is.

    python3 scratch.py data.csv --group variant --outcome converted
    python3 scratch.py orders.csv --group region --outcome order_value --a West --b East \
        --date order_date --unit store_id --alt net_order_value

Scratches, each skipped when it doesn't apply:
  bootstrap CI         resample rows (and whole units, with --unit); breaks if the interval spans 0
  median               numeric outcomes only
  trimmed mean         drop the top and bottom --trim share in each group
  drop outliers        drop rows beyond 1.5 IQR of the pooled outcome
  drop top 1%          drop the largest 1% of rows by outcome
  window start / end   drop the first / last --window share of the date range (--date)
  first / second half  each half of the date range on its own (--date)
  leave one unit out   recompute without each unit; report the one that moves it most (--unit)
  alternate outcome    each --alt column in place of the outcome (sign only; units may differ)

Results: holds (same sign, at least half the baseline size), weakens (same sign,
under half), breaks (sign flips, goes to zero, or the interval spans 0).
Hardness: every scratch holds / holds under most (no more than a quarter break,
and the row bootstrap holds) / breaks.
"""

import argparse
import csv
import math
import random
import sys
from collections import defaultdict
from datetime import datetime

MISSING = {"", "na", "n/a", "nan", "null", "none", "-"}
TRUE = {"true", "yes", "y", "t"}
FALSE = {"false", "no", "n", "f"}
DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y/%m/%d", "%d-%b-%Y", "%b %d, %Y")


def num(v):
    if v is None:
        return None
    s = v.strip().replace(",", "")
    if s.lower() in MISSING:
        return None
    if s.lower() in TRUE:
        return 1.0
    if s.lower() in FALSE:
        return 0.0
    try:
        x = float(s)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def to_date(v):
    if v is None:
        return None
    s = v.strip()
    if s.lower() in MISSING:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def quantile(xs, q):
    s = sorted(xs)
    if not s:
        return None
    pos = (len(s) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def trimmed(xs, share):
    s = sorted(xs)
    k = int(len(s) * share)
    s = s[k:len(s) - k] if len(s) - 2 * k > 0 else s
    return mean(s)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--group", required=True)
    ap.add_argument("--outcome", required=True)
    ap.add_argument("--a", help="first group (default: the one with the higher baseline)")
    ap.add_argument("--b", help="second group")
    ap.add_argument("--date")
    ap.add_argument("--unit", help="column for leave-one-out and the unit bootstrap (store, customer, rep)")
    ap.add_argument("--alt", action="append", default=[], help="alternate outcome column; repeatable")
    ap.add_argument("--iterations", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--trim", type=float, default=0.1)
    ap.add_argument("--window", type=float, default=0.1)
    a = ap.parse_args()

    with open(a.csv, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit("No rows.")
    cols = list(rows[0].keys())
    for c in [a.group, a.outcome, a.date, a.unit] + a.alt:
        if c and c not in cols:
            sys.exit(f"Column not found: {c}. Columns: {', '.join(cols)}")

    recs, dropped = [], defaultdict(int)
    for r in rows:
        g = (r[a.group] or "").strip()
        y = num(r[a.outcome])
        if not g or g.lower() in MISSING:
            dropped["group"] += 1
            continue
        if y is None:
            dropped["outcome"] += 1
            continue
        d = to_date(r[a.date]) if a.date else None
        if a.date and d is None:
            dropped["date"] += 1
            continue
        u = (r[a.unit] or "").strip() if a.unit else None
        if a.unit and (not u or u.lower() in MISSING):
            dropped["unit"] += 1
            continue
        recs.append({"g": g, "y": y, "d": d, "u": u, "alt": {c: num(r[c]) for c in a.alt}})

    groups = sorted({r["g"] for r in recs})
    if a.a and a.b:
        A, B = a.a, a.b
    elif len(groups) == 2:
        A, B = groups
    else:
        sys.exit(f"{len(groups)} groups in {a.group}: {', '.join(groups[:12])}. Pick two with --a and --b.")
    for g in (A, B):
        if g not in groups:
            sys.exit(f"Group not found: {g}")
    other = sum(1 for r in recs if r["g"] not in (A, B))
    recs = [r for r in recs if r["g"] in (A, B)]
    ya = [r["y"] for r in recs if r["g"] == A]
    yb = [r["y"] for r in recs if r["g"] == B]
    if mean(ya) < mean(yb) and not (a.a and a.b):
        A, B, ya, yb = B, A, yb, ya
    rate = all(y in (0.0, 1.0) for y in ya + yb)
    base = mean(ya) - mean(yb)

    def m(x):
        if x is None:
            return "?"
        return f"{x * 100:.1f}%" if rate else (f"{x:,.0f}" if abs(x) >= 1e5 else f"{x:.4g}")

    def dfmt(x):
        if x is None:
            return "?"
        return f"{x * 100:+.1f} pts" if rate else (f"{x:+,.0f}" if abs(x) >= 1e5 else f"{x:+.4g}")

    def verdict(dv):
        if dv is None:
            return "n/a"
        if base == 0 or dv * base <= 0:
            return "breaks"
        return "holds" if abs(dv) >= 0.5 * abs(base) else "weakens"

    drop_note = ", ".join(f"{v} for a missing {k}" for k, v in dropped.items()) or "none"
    print(f"**{a.outcome}** ({'rate' if rate else 'mean'}), **{A}** vs. **{B}** on {a.group}.")
    print(f"Rows used: {len(ya)} in {A}, {len(yb)} in {B}. Dropped: {drop_note}."
          + (f" {other} rows in other groups left out." if other else ""))
    print(f"\nBaseline: {A} {m(mean(ya))}, {B} {m(mean(yb))}, difference {dfmt(base)}.\n")

    results = []  # (scratch, nA, nB, diff text, verdict, note)
    rng = random.Random(a.seed)

    # Row bootstrap.
    diffs = []
    for _ in range(a.iterations):
        sa = [ya[rng.randrange(len(ya))] for _ in ya]
        sb = [yb[rng.randrange(len(yb))] for _ in yb]
        diffs.append(mean(sa) - mean(sb))
    lo, hi = quantile(diffs, 0.025), quantile(diffs, 0.975)
    boot_ok = lo * base > 0 and hi * base > 0
    results.append(("Bootstrap 95% interval, rows", len(ya), len(yb), f"{dfmt(lo)} to {dfmt(hi)}",
                    "holds" if boot_ok else "breaks", f"{a.iterations} resamples, seed {a.seed}"))

    # Unit bootstrap.
    if a.unit:
        by_unit = defaultdict(list)
        for r in recs:
            by_unit[r["u"]].append(r)
        units = list(by_unit)
        ud = []
        for _ in range(a.iterations):
            pick = [units[rng.randrange(len(units))] for _ in units]
            s = [r for u in pick for r in by_unit[u]]
            pa = [r["y"] for r in s if r["g"] == A]
            pb = [r["y"] for r in s if r["g"] == B]
            if pa and pb:
                ud.append(mean(pa) - mean(pb))
        if len(ud) >= a.iterations * 0.9:
            ulo, uhi = quantile(ud, 0.025), quantile(ud, 0.975)
            results.append((f"Bootstrap 95% interval, whole {a.unit}s", len(ya), len(yb), f"{dfmt(ulo)} to {dfmt(uhi)}",
                            "holds" if ulo * base > 0 and uhi * base > 0 else "breaks",
                            f"{len(units)} {a.unit}s resampled; rows inside a {a.unit} move together"))
        else:
            results.append((f"Bootstrap 95% interval, whole {a.unit}s", len(ya), len(yb), "?", "n/a",
                            f"too few {a.unit}s carry both groups"))

    if not rate:
        results.append(("Median instead of mean", len(ya), len(yb), dfmt(quantile(ya, .5) - quantile(yb, .5)),
                        verdict(quantile(ya, .5) - quantile(yb, .5)), f"{A} {m(quantile(ya, .5))}, {B} {m(quantile(yb, .5))}"))
        t = trimmed(ya, a.trim) - trimmed(yb, a.trim)
        results.append((f"Trimmed mean ({a.trim:.0%} off each end)", len(ya), len(yb), dfmt(t), verdict(t), ""))
        pooled = ya + yb
        q1, q3 = quantile(pooled, .25), quantile(pooled, .75)
        lo_f, hi_f = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
        fa = [y for y in ya if lo_f <= y <= hi_f]
        fb = [y for y in yb if lo_f <= y <= hi_f]
        if fa and fb:
            dv = mean(fa) - mean(fb)
            results.append(("Drop outliers (1.5 IQR, pooled)", len(fa), len(fb), dfmt(dv), verdict(dv),
                            f"kept {m(lo_f)} to {m(hi_f)}; removed {len(ya) - len(fa)} from {A}, {len(yb) - len(fb)} from {B}"))
        cut = quantile(pooled, 0.99)
        ta = [y for y in ya if y <= cut]
        tb = [y for y in yb if y <= cut]
        if ta and tb:
            dv = mean(ta) - mean(tb)
            results.append(("Drop the top 1% of rows", len(ta), len(tb), dfmt(dv), verdict(dv),
                            f"removed {len(ya) - len(ta)} from {A}, {len(yb) - len(tb)} from {B} above {m(cut)}"))

    if a.date:
        ds = sorted(r["d"] for r in recs)
        d0, d1 = ds[0], ds[-1]
        span = (d1 - d0).days
        if span >= 2:
            def window(lo_d, hi_d, name):
                pa = [r["y"] for r in recs if r["g"] == A and lo_d <= r["d"] <= hi_d]
                pb = [r["y"] for r in recs if r["g"] == B and lo_d <= r["d"] <= hi_d]
                if pa and pb:
                    dv = mean(pa) - mean(pb)
                    results.append((name, len(pa), len(pb), dfmt(dv), verdict(dv), f"{lo_d} to {hi_d}"))
                else:
                    results.append((name, len(pa), len(pb), "?", "n/a", f"a group has no rows {lo_d} to {hi_d}"))
            from datetime import timedelta
            cut_days = max(1, int(span * a.window))
            mid = d0 + timedelta(days=span // 2)
            window(d0 + timedelta(days=cut_days), d1, f"Drop the first {a.window:.0%} of dates")
            window(d0, d1 - timedelta(days=cut_days), f"Drop the last {a.window:.0%} of dates")
            window(d0, mid, "First half of dates only")
            window(mid + timedelta(days=1), d1, "Second half of dates only")

    if a.unit:
        agg = defaultdict(lambda: [0.0, 0, 0.0, 0])
        for r in recs:
            c = agg[r["u"]]
            if r["g"] == A:
                c[0] += r["y"]
                c[1] += 1
            else:
                c[2] += r["y"]
                c[3] += 1
        SA, NA, SB, NB = sum(ya), len(ya), sum(yb), len(yb)
        loo = []
        for u, (sa, na, sb, nb) in agg.items():
            if NA - na and NB - nb:
                loo.append((((SA - sa) / (NA - na)) - ((SB - sb) / (NB - nb)), u, na, nb))
        if loo:
            worst = min(loo, key=lambda t: t[0] * (1 if base > 0 else -1))
            flips = sum(1 for t in loo if verdict(t[0]) == "breaks")
            share = (base - worst[0]) / base if base else 0
            results.append((f"Leave one {a.unit} out", NA - worst[2], NB - worst[3], dfmt(worst[0]), verdict(worst[0]),
                            f"worst case drops {a.unit} {worst[1]} ({worst[2]} {A} rows, {worst[3]} {B} rows), "
                            f"which carries {share:.0%} of the gap; {flips} of {len(loo)} {a.unit}s flip it alone"))

    for c in a.alt:
        pa = [r["alt"][c] for r in recs if r["g"] == A and r["alt"][c] is not None]
        pb = [r["alt"][c] for r in recs if r["g"] == B and r["alt"][c] is not None]
        if pa and pb:
            dv = mean(pa) - mean(pb)
            v = "breaks" if dv * base <= 0 else "holds"
            results.append((f"Outcome defined as {c}", len(pa), len(pb), f"{dv:+.4g}", v,
                            f"{A} {mean(pa):.4g}, {B} {mean(pb):.4g}; sign only, units may differ"))
        else:
            results.append((f"Outcome defined as {c}", len(pa), len(pb), "?", "n/a", "no readable values in a group"))

    print(f"| Scratch | n {A} | n {B} | Difference ({A} minus {B}) | Result | Note |")
    print("|---|---|---|---|---|---|")
    for s, na, nb, dv, v, note in results:
        print(f"| {s} | {na} | {nb} | {dv} | {v} | {note} |")

    rated = [r for r in results if r[4] != "n/a"]
    breaks = sum(1 for r in rated if r[4] == "breaks")
    weak = sum(1 for r in rated if r[4] == "weakens")
    if breaks == 0 and weak == 0:
        hard = "Holds under every scratch"
    elif boot_ok and breaks <= len(rated) / 4:
        hard = "Holds under most scratches"
    else:
        hard = "Breaks"
    print(f"\n**Hardness: {hard}.** {len(rated)} scratches: {len(rated) - breaks - weak} hold, {weak} weaken, {breaks} break."
          + ("" if boot_ok else " The row bootstrap interval includes zero, so the baseline gap isn't distinguishable from noise to begin with."))


if __name__ == "__main__":
    main()
