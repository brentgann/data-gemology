#!/usr/bin/env python3
"""Scratch a finding: does a difference between two groups survive changed assumptions?

Standard library only. Takes a CSV, a group column with the two groups being
compared, and an outcome (0/1 for a rate, numeric for a mean). Computes the
baseline difference, then reruns it under a battery of scratches and rates how
hard the finding is.

    python3 scratch.py data.csv --group variant --outcome converted
    python3 scratch.py orders.csv --group region --outcome order_value --a West --b East \
        --date order_date --unit store_id --alt net_order_value
    python3 scratch.py rounds.csv --group tier --outcome to_par --a C --b L \
        --cluster event --unit-id player

Scratches, each skipped when it doesn't apply:
  bootstrap CI         resample rows; breaks if the gap is within noise (interval spans 0,
                       or the gap is under --min-effect)
  cluster bootstrap    resample whole --cluster units (game, event), since rows inside one
                       aren't independent
  within unit          compare each --unit-id (player, store) against itself across the two
                       groups; units need --unit-min rows in each group. Catches a gap that
                       comes from who is in each group rather than the groups themselves.
                       Runs only when --unit-id is given; --unit alone doesn't imply it, and
                       the script names the column with the most units in both groups
  median               numeric outcomes only
  trimmed mean         drop the top and bottom --trim share in each group
  drop outliers        drop rows beyond 1.5 IQR of the pooled outcome
  drop top 1%          drop the largest 1% of rows by outcome
  window start / end   drop the first / last --window share of the date range (--date)
  first / second half  each half of the date range on its own (--date)
  leave one unit out   recompute without each unit; report the one that moves it most (--unit)
  alternate outcome    each --alt column in place of the outcome (sign only; units may differ)

Results: holds (same sign, at least half the baseline size, and at least the
smallest gap worth calling real), weakens (same sign, but under half the
baseline or under that bar), breaks (sign flips, goes to zero, or the interval
spans 0). The within-unit scratch can also be inconclusive: its interval spans
0 but the point estimate keeps a third or more of the gap, which means too few
units to tell, not that the gap is composition. Inconclusive isn't rated.
Hardness: every scratch holds / holds under most (no more than a quarter break,
and the main bootstrap holds) / breaks. Only a within-unit scratch that breaks
(interval spans 0 and under a third of the gap is left, or it points the other
way) caps the rating at Breaks, since that means the gap is mostly composition.

--alt takes a comma list or repeats.
"""

import argparse
import csv
import math
import random
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import gemcore  # noqa: E402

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
    ap.add_argument("--unit-id", help="column for the within-unit scratch (player, store): each unit against itself. "
                    "Not run without it")
    ap.add_argument("--unit-min", type=int, default=3, help="rows a unit needs in each group for the within-unit scratch (default 3)")
    ap.add_argument("--alt", action="append", default=[], help="alternate outcome column; repeatable")
    gemcore.add_common_args(ap)
    ap.add_argument("--iterations", type=int, dest="iters", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    ap.add_argument("--trim", type=float, default=0.1)
    ap.add_argument("--window", type=float, default=0.1)
    a = ap.parse_args()
    a.alt = [c.strip() for item in a.alt for c in item.split(",") if c.strip()]

    with open(a.csv, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit("No rows.")
    cols = list(rows[0].keys())
    cluster_cols = [c.strip() for c in a.cluster.split(",")] if a.cluster else []
    for c in [a.group, a.outcome, a.date, a.unit, a.unit_id] + a.alt + cluster_cols:
        if c and c not in cols:
            sys.exit(f"Column not found: {c!r}. Columns: {', '.join(cols)}")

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
        uid = (r[a.unit_id] or "").strip() if a.unit_id else None
        cl = tuple((r[c] or "").strip() for c in cluster_cols) if cluster_cols else None
        recs.append({"g": g, "y": y, "d": d, "u": u, "uid": uid, "c": cl, "alt": {c: num(r[c]) for c in a.alt}})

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
    min_effect = a.min_effect if a.min_effect is not None else gemcore.suggest_min_effect(ya + yb)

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
        return "holds" if (abs(dv) >= 0.5 * abs(base) and abs(dv) >= min_effect) else "weakens"

    drop_note = ", ".join(f"{v} for a missing {k}" for k, v in dropped.items()) or "none"
    print(f"**{a.outcome}** ({'rate' if rate else 'mean'}), **{A}** vs. **{B}** on {a.group}.")
    print(f"Rows used: {len(ya)} in {A}, {len(yb)} in {B}. Dropped: {drop_note}."
          + (f" {other} rows in other groups left out." if other else ""))
    if cluster_cols:
        n_units = len({r["c"] for r in recs})
        print(f"Independent units: {n_units:,} {'+'.join(cluster_cols)} clusters ({len(recs):,} rows).")
    print(f"Smallest gap worth calling real: {dfmt(min_effect)} "
          f"({'--min-effect' if a.min_effect is not None else 'default: 2 points for rates, 0.1 SD for means'}).")
    print(f"\nBaseline: {A} {m(mean(ya))}, {B} {m(mean(yb))}, difference {dfmt(base)}.")
    print(f"A scratch holds when its gap points the same way, keeps at least half the baseline "
          f"({dfmt(0.5 * base)}), and is at least {dfmt(min_effect if base >= 0 else -min_effect)}.\n")

    results = []  # (scratch, nA, nB, diff text, verdict, note)
    rng = random.Random(a.seed)

    def boot_verdict(bs):
        v = gemcore.gap_verdict(bs["estimate"], bs["low"], bs["high"], min_effect)
        same = bs["low"] is not None and (bs["low"] * base > 0 and bs["high"] * base > 0)
        return "holds" if (v == "real" and same) else "breaks"

    # Row bootstrap.
    rb = gemcore.group_diff_bootstrap(recs, "g", lambda r: r["y"], A, B, iters=a.iters, seed=a.seed)
    row_ok = boot_verdict(rb) == "holds"
    results.append(("Bootstrap 95% interval, rows", len(ya), len(yb), f"{dfmt(rb['low'])} to {dfmt(rb['high'])}",
                    "holds" if row_ok else "breaks",
                    f"{a.iters} resamples, seed {a.seed}" + ("" if row_ok else "; within noise")))
    boot_ok = row_ok

    # Cluster bootstrap.
    if cluster_cols:
        cb = gemcore.group_diff_bootstrap(recs, "g", lambda r: r["y"], A, B, cluster=lambda r: r["c"],
                                          iters=a.iters, seed=a.seed)
        cl_ok = boot_verdict(cb) == "holds"
        results.append((f"Bootstrap 95% interval, whole {'+'.join(cluster_cols)} clusters", len(ya), len(yb),
                        f"{dfmt(cb['low'])} to {dfmt(cb['high'])}", "holds" if cl_ok else "breaks",
                        f"{cb['n_units']:,} clusters resampled; rows inside one move together"
                        + ("" if cl_ok else "; within noise")))
        boot_ok = cl_ok

    # Within-unit: each unit against itself. Only when --unit-id names the unit.
    within = None
    within_units = 0
    if a.unit_id:
        uname = a.unit_id
        per = defaultdict(lambda: ([], []))
        for r in recs:
            if r["uid"] and r["uid"].lower() not in MISSING:
                per[r["uid"]][0 if r["g"] == A else 1].append(r["y"])
        qual = {u: (pa, pb) for u, (pa, pb) in per.items() if len(pa) >= a.unit_min and len(pb) >= a.unit_min}
        within_units = len(qual)
        units_txt = f"{len(qual)} {uname}s"
        if len(qual) >= 5:
            ds = [mean(pa) - mean(pb) for pa, pb in qual.values()]
            est = mean(ds)
            draws = sorted(mean([ds[rng.randrange(len(ds))] for _ in ds]) for _ in range(a.iters))
            wlo, whi = quantile(draws, 0.025), quantile(draws, 0.975)
            wv = gemcore.gap_verdict(est, wlo, whi, min_effect)
            spans = wlo * whi <= 0
            share = est / base if base else 0.0
            if est * base <= 0 or (spans and share < 1 / 3):
                within = "breaks"
            elif spans or wv != "real":
                within = "inconclusive"
            elif share >= 0.5 and abs(est) >= min_effect:
                within = "holds"
            else:
                within = "weakens"
            med = quantile(ds, 0.5)
            rows_a = sum(len(pa) for pa, _ in qual.values())
            rows_b = sum(len(pb) for _, pb in qual.values())
            note = (f"mean of {len(qual)} {uname}s' own gaps (each with {a.unit_min}+ rows per group; "
                    f"{rows_a} rows in '{A}', {rows_b} in '{B}'), interval {dfmt(wlo)} to {dfmt(whi)}, "
                    f"median {dfmt(med)}, keeps {share:.0%} of the gap")
            if within == "inconclusive":
                note += (f"; the interval spans zero but {share:.0%} of the gap is still there, so {len(qual)} {uname}s "
                         "are too few to tell. Not rated")
            elif wv != "real":
                note += "; within noise"
            results.append((f"Within the same {uname} (n = {uname}s)", units_txt, units_txt, dfmt(est), within, note))
        else:
            results.append((f"Within the same {uname} (n = {uname}s)", units_txt, units_txt, "?", "n/a",
                            f"only {len(qual)} {uname}s have {a.unit_min}+ rows in both groups (need 5)"))

    # No --unit-id: name the column with the most units in both groups, so the user can ask for it.
    suggestion = None
    if not a.unit_id:
        skip = {a.group, a.outcome, a.date} | set(a.alt)
        roles = gemcore.classify_columns(rows, cols, overrides=gemcore.parse_roles(a.roles))
        best = None
        for c in cols:
            if c in skip or roles.get(c) not in ("id", "category"):
                continue
            per = defaultdict(lambda: [0, 0])
            ok = True
            for r in rows:
                g = (r[a.group] or "").strip()
                if g not in (A, B):
                    continue
                v = (r[c] or "").strip()
                if not v or v.lower() in MISSING:
                    continue
                per[v][0 if g == A else 1] += 1
                if len(per) > len(rows) // 2:
                    ok = False
                    break
            if not ok:
                continue
            k = sum(1 for na_, nb_ in per.values() if na_ >= a.unit_min and nb_ >= a.unit_min)
            if k >= 5 and (best is None or k > best[1]):
                best = (c, k)
        suggestion = best

    # Unit bootstrap.
    if a.unit:
        by_unit = defaultdict(list)
        for r in recs:
            by_unit[r["u"]].append(r)
        units = list(by_unit)
        ud = []
        for _ in range(a.iters):
            pick = [units[rng.randrange(len(units))] for _ in units]
            s = [r for u in pick for r in by_unit[u]]
            pa = [r["y"] for r in s if r["g"] == A]
            pb = [r["y"] for r in s if r["g"] == B]
            if pa and pb:
                ud.append(mean(pa) - mean(pb))
        if len(ud) >= a.iters * 0.9:
            ulo, uhi = quantile(ud, 0.025), quantile(ud, 0.975)
            results.append((f"Bootstrap 95% interval, whole {a.unit}s", len(ya), len(yb), f"{dfmt(ulo)} to {dfmt(uhi)}",
                            "holds" if ulo * base > 0 and uhi * base > 0 else "breaks",
                            f"{len(units)} {a.unit}s resampled; rows inside one {a.unit} move together"))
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
                            f"worst case drops {a.unit} {worst[1]} ({worst[2]} rows in '{A}', {worst[3]} in '{B}'), "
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

    rated = [r for r in results if r[4] not in ("n/a", "inconclusive")]
    breaks = sum(1 for r in rated if r[4] == "breaks")
    weak = sum(1 for r in rated if r[4] == "weakens")
    if within == "breaks":
        hard = "Breaks"
    elif breaks == 0 and weak == 0:
        hard = "Holds under every scratch"
    elif boot_ok and breaks <= len(rated) / 4:
        hard = "Holds under most scratches"
    else:
        hard = "Breaks"
    print(f"\n**Hardness: {hard}.** {len(rated)} rated scratches: {len(rated) - breaks - weak} hold, {weak} weaken, {breaks} break."
          + (" The within-unit scratch is inconclusive and isn't rated." if within == "inconclusive" else "")
          + ("" if boot_ok else " The bootstrap gap is within noise, so the baseline isn't distinguishable from noise to begin with."))
    if within == "breaks":
        print(f"\nWithin the same {a.unit_id} ({within_units} {a.unit_id}s), the gap disappears. "
              f"Most of the baseline comes from which {a.unit_id}s are in each group, not from {A} versus {B} itself. "
              "Run recut-the-facets to see the mix.")
    elif within == "weakens":
        print(f"\nWithin the same {a.unit_id} ({within_units} {a.unit_id}s), the gap is real but smaller. "
              f"Part of the baseline comes from which {a.unit_id}s are in each group.")
    elif within == "inconclusive":
        print(f"\nWithin the same {a.unit_id}, only {within_units} {a.unit_id}s have enough rows in both groups to tell. "
              "That's a small sample, not evidence that the gap is composition.")
    if suggestion:
        c, k = suggestion
        print(f"\nNo within-unit scratch ran (no --unit-id). The column with the most units in both groups is "
              f"'{c}' ({k} with {a.unit_min}+ rows in each); pass --unit-id {c} to compare each against itself.")


if __name__ == "__main__":
    main()
