#!/usr/bin/env python3
"""Find the marks a source's history leaves in its data: columns that start or
stop being filled, category values that appear or vanish, zeros standing in for
"not recorded", and abrupt steps in volume, blanks, or levels that line up with
a change in how the data was made.

Standard library plus the plugin's shared lib/gemcore.py. Needs a date or
timestamp column.

    python3 -I origin_scan.py data.csv --time created_at
    python3 -I origin_scan.py data.csv --time date --period week
    python3 -I origin_scan.py data.csv --time season_start --period year
    python3 -I origin_scan.py data.csv --time date --mark 2026-03-01 --mark 2026-07-15

--period groups rows by day, week, month (default), quarter, or year.
--mark is a known change date (a migration, a new tag, a form redesign). Each
mark gets a before/after table for every column, so you can see what moved.

Each column gets a role first (printed at the top; fix with --roles col=role),
and the role decides what's checked:
  every column      when it starts and stops being filled; steps in its blank rate
  count, measure,   steps in the period mean (up to 3 per column). A step is a
  signed, bounded,  jump at least 5 times the typical one, clearing 4 standard
  boolean           errors, whose new level holds; a jump that doesn't hold is a spike.
  count, measure    zero-as-unknown: periods where 0 makes up half or more of the
                    values while it's rare elsewhere. Those zeros are left out of
                    the level check so they don't hide other steps.
  category          values that first appear or last appear, up to --max-levels
                    levels; beyond that, the same for values with 1% of rows
                    (capped at 200), plus a churn summary (distinct values per
                    period and steps in it). Whole-number categories like holes
                    or par also get the level check. Year-like ones (values
                    such as 2024 or 2024-25) get no new-and-gone check.
  id                steps in the id's length (a new numbering scheme)
A column is only called steady if its checks ran. Anything not analyzed is
listed under Skipped with the reason.

The edges of the data get extra care, because the end of a file looks like a
change when it isn't one:
  - rows dated after today (--asof) are scheduled, not history: they're counted
    once and left out of every check
  - a first or last period holding under a quarter of a column's typical values
    is thin, and it's left out of that column's step checks
  - a value (or a column) only counts as gone when it's been absent for longer
    than its own longest normal gap, times 1.5, so a sport's offseason or a
    seasonal product doesn't read as an ending
"""

import argparse
import datetime as _dt
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import gemcore  # noqa: E402

LEVEL_ROLES = {"count", "measure", "signed", "bounded"}


def period_key(dt, period):
    if period == "day":
        return dt.strftime("%Y-%m-%d")
    if period == "week":
        y, w, _ = dt.isocalendar()
        return f"{y}-W{w:02d}"
    if period == "quarter":
        return f"{dt.year}-Q{(dt.month - 1) // 3 + 1}"
    if period == "year":
        return f"{dt.year}"
    return dt.strftime("%Y-%m")


def bool_value(s):
    v = gemcore.to_number(s)
    return v if v in (0.0, 1.0) else None


YEAR_RE = re.compile(r"^(1[89]|20|21)\d\d([-/](\d\d|\d{4}))?$")


def yearlike(name, values):
    """A category whose values are years or seasons (2024, 2024-25): a new value
    every year is expected, so it gets no new-and-gone check. Decided by the
    values, not the name: a 'seasonType' of regular and postseason isn't one."""
    vals = [v.strip() for v in values[:2000] if v and v.strip()]
    return bool(vals) and sum(bool(YEAR_RE.match(v)) for v in vals) >= 0.9 * len(vals)


def find_steps(keys, series, fmt, ses=None, max_steps=3, min_abs=0.0):
    """Return descriptions of abrupt jumps in a per-period series.

    A jump counts when it's at least 5 times the median jump and clears 4
    standard errors (ses holds each period's), so noisy small periods don't read
    as steps. A jump under min_abs never counts (for shares, so a one-point
    wobble in a series that's otherwise flat isn't news). It's a step if the new
    level holds over the next periods; up to
    max_steps steps are returned, in time order. With no step, the largest spike
    that clears the same bar is returned instead."""
    ses = ses or [0.0] * len(series)
    pts = [(k, v, e) for k, v, e in zip(keys, series, ses) if v is not None]
    if len(pts) < 5:
        return []
    vals = [v for _, v, _ in pts]
    jumps = [abs(b - a) for a, b in zip(vals, vals[1:])]
    typical = statistics.median(jumps)
    steps, spikes = [], []
    for i, big in enumerate(jumps):
        if big == 0 or big < min_abs or (typical > 0 and big / typical < 5):
            continue
        if big < 4 * math.sqrt(pts[i][2] ** 2 + pts[i + 1][2] ** 2):
            continue
        before = vals[max(0, i - 2):i + 1]
        after = vals[i + 1:i + 4]
        held = abs(sum(after) / len(after) - sum(before) / len(before)) >= 0.5 * big
        (steps if held else spikes).append((big, i))
    chosen = []
    for big, i in sorted(steps, reverse=True):
        if any(abs(i - j) <= 1 for j in chosen):
            continue
        chosen.append(i)
        if len(chosen) == max_steps:
            break
    pick = [("step", i) for i in sorted(chosen)]
    if not pick and spikes:
        pick = [("spike", max(spikes)[1])]
    out = []
    for kind, i in pick:
        ratio = "no other movement" if typical == 0 else f"{jumps[i] / typical:.0f}x the typical jump"
        out.append(f"{kind} between {pts[i][0]} and {pts[i + 1][0]}: {fmt(vals[i])} to {fmt(vals[i + 1])} ({ratio})")
    return out


def trim_thin(series, counts, share=0.25):
    """Blank out leading and trailing periods holding under `share` of the
    median count, so a stub of a period at either edge can't pose as a step."""
    live = [c for c in counts if c]
    if not live:
        return list(series), []
    cut = share * statistics.median(live)
    out, thin = list(series), []
    for order in (range(len(out)), range(len(out) - 1, -1, -1)):
        for i in order:
            if not counts[i]:
                continue
            if counts[i] < cut:
                out[i] = None
                thin.append(i)
                continue
            break
    return out, thin


def max_gap_days(dates):
    """Longest gap in days between consecutive distinct dates, or None."""
    ds = sorted(set(d.date() for d in dates))
    if len(ds) < 3:
        return None
    return max((b - a).days for a, b in zip(ds, ds[1:]))


PERIOD_DAYS = {"day": 1, "week": 7, "month": 31, "quarter": 92, "year": 366}


def enter_leave(present, end, period, fp, min_rows=1, cap=None):
    """Values that enter after the column's first period, and values that
    leave: absent at the end for longer than 1.5 times their own longest gap
    (and longer than one period). Only values with min_rows or more rows.
    Returns (entered, left) as lists of (date, value, rows)."""
    dates = defaultdict(list)
    for d, x in present:
        dates[x].append(d)
    gaps = {x: max_gap_days(ds) for x, ds in dates.items()}
    known = [g for g in gaps.values() if g is not None]
    fallback = statistics.median(known) if known else None
    entered, left = [], []
    for x, ds in dates.items():
        if len(ds) < min_rows:
            continue
        first, last = ds[0], ds[-1]
        if period_key(first, period) != fp:
            entered.append((first, x, len(ds)))
        gap = gaps[x] if gaps[x] is not None else fallback
        idle = (end - last).days
        if gap is not None and idle > 1.5 * gap and idle > PERIOD_DAYS[period]:
            left.append((last, x, len(ds)))
    return sorted(entered), sorted(left)


def zero_periods(keys, by_p, col, min_rows=50):
    """Periods where 0 looks like 'not recorded': 0 is half or more of the
    period's values while it's at most 10% in the typical period."""
    shares = {}
    for k in keys:
        xs = [gemcore.to_number(r.get(col)) for r in by_p[k]]
        xs = [x for x in xs if x is not None]
        if len(xs) >= min_rows:
            shares[k] = sum(x == 0 for x in xs) / len(xs)
    if len(shares) < 4:
        return [], shares, 0.0
    base = statistics.median(shares.values())
    if base > 0.10:
        return [], shares, base
    return [k for k in keys if shares.get(k, 0) >= 0.5], shares, base


def runs_of(keys, hot):
    """Group hot period keys into consecutive runs: (first, last, next_key)."""
    idx = {k: i for i, k in enumerate(keys)}
    out, cur = [], []
    for k in hot:
        if cur and idx[k] == idx[cur[-1]] + 1:
            cur.append(k)
        else:
            if cur:
                out.append(cur)
            cur = [k]
    if cur:
        out.append(cur)
    return [(r[0], r[-1], keys[idx[r[-1]] + 1] if idx[r[-1]] + 1 < len(keys) else None) for r in out]


def mean_se(xs):
    if not xs:
        return None, 0.0
    m = sum(xs) / len(xs)
    se = math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1) / len(xs)) if len(xs) > 1 else 0.0
    return m, se


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--time", required=True, help="date or timestamp column")
    ap.add_argument("--period", choices=["day", "week", "month", "quarter", "year"], default="month")
    ap.add_argument("--mark", action="append", default=[], help="known change date, YYYY-MM-DD; repeatable")
    ap.add_argument("--only", help="comma-separated columns to check (default all)")
    ap.add_argument("--max-levels", type=int, default=50,
                    help="track first and last seen dates for categories up to this many levels (default 50); "
                         "above it, values with enough rows are still tracked as they enter and leave")
    ap.add_argument("--asof", help="today's date, YYYY-MM-DD (default: the real today); rows dated after it "
                                   "are treated as scheduled and left out")
    gemcore.add_common_args(ap)
    a = ap.parse_args()

    rows, cols = gemcore.read_csv(a.csv)
    if not rows:
        sys.exit("No rows.")
    if a.time not in cols:
        sys.exit(f"Column not found: {a.time}. Columns: {', '.join(cols)}")
    check = [c.strip() for c in a.only.split(",")] if a.only else [c for c in cols if c != a.time]
    for c in check:
        if c not in cols:
            sys.exit(f"Column not found: {c}. Columns: {', '.join(cols)}")
    try:
        overrides = gemcore.parse_roles(a.roles)
    except ValueError as e:
        sys.exit(str(e))
    marks = []
    for m in a.mark:
        d = gemcore.parse_datetime(m)
        if d is None:
            sys.exit(f"Can't read --mark {m}; use YYYY-MM-DD.")
        marks.append(d)
    roles = gemcore.classify_columns(rows, cols, overrides=overrides)
    skipped = gemcore.Skipped()

    if a.asof:
        asof = gemcore.parse_datetime(a.asof)
        if asof is None:
            sys.exit(f"Can't read --asof {a.asof}; use YYYY-MM-DD.")
    else:
        asof = _dt.datetime.now()
    asof_end = _dt.datetime(asof.year, asof.month, asof.day) + timedelta(days=1)

    cache = {}
    dated, future = [], []
    for r in rows:
        s = r.get(a.time)
        if s not in cache:
            cache[s] = gemcore.parse_datetime(s) if s else None
        d = cache[s]
        if d is None:
            continue
        (future if d >= asof_end else dated).append((d, r))
    undated = len(rows) - len(dated) - len(future)
    dated.sort(key=lambda x: x[0])
    if not dated:
        sys.exit(f"No readable dates in {a.time} on or before {asof:%Y-%m-%d}.")
    start, end = dated[0][0], dated[-1][0]

    by_p = defaultdict(list)
    for d, r in dated:
        by_p[period_key(d, a.period)].append(r)
    keys = sorted(by_p)

    print(f"# Origin scan: {a.csv}\n")
    print(f"{gemcore.fmt_count(len(rows))} rows; {gemcore.fmt_count(len(dated))} dated by {a.time} from {start:%Y-%m-%d} "
          f"to {end:%Y-%m-%d}" + (f"; {undated} rows with unreadable dates left out" if undated else "")
          + f". Grouped by {a.period}: {len(keys)} periods.")
    if future:
        fd = sorted(d for d, _ in future)
        print(f"Scheduled: {gemcore.fmt_count(len(future))} rows are dated after {asof:%Y-%m-%d} "
              f"({fd[0]:%Y-%m-%d} to {fd[-1]:%Y-%m-%d}). They're future rows, not history, so every check below "
              "leaves them out. Use --asof to move today.")
    print("Roles: " + ", ".join(f"{c} ({roles[c]})" for c in check) + ".")
    if overrides:
        print("Overridden with --roles: " + ", ".join(f"{c}={r}" for c, r in overrides.items()) + ".")

    findings, steady = [], []

    counts = [len(by_p[k]) for k in keys]
    edge = []
    if a.period != "day":
        if period_key(start - timedelta(days=1), a.period) == keys[0]:
            edge.append(keys[0])
        if period_key(end + timedelta(days=1), a.period) == keys[-1] and keys[-1] not in edge:
            edge.append(keys[-1])
    full = [(k, c) for k, c in zip(keys, counts) if k not in edge]
    print("\n## Rows per period\n")
    peak = max(counts)
    for k, c in zip(keys, counts):
        print(f"`{k}` {'█' * max(1, round(c / peak * 30))} {c}")
    for s in find_steps([k for k, _ in full], [c for _, c in full], lambda v: f"{v:g} rows",
                        [math.sqrt(c) for _, c in full]):
        findings.append(("(rows)", f"volume {s}"))
    if edge:
        print(f"\nPartial periods (the data starts or ends partway through): {', '.join(edge)}. Their counts are left "
              "out of the volume check.")

    first_p, last_p = keys[0], keys[-1]
    for col in check:
        role = roles[col]
        present = [(d, r[col].strip()) for d, r in dated if not gemcore.is_blank(r.get(col))]
        if not present:
            findings.append((col, "empty in every row"))
            continue
        fp, lp = period_key(present[0][0], a.period), period_key(present[-1][0], a.period)
        col_findings = []
        if fp != first_p:
            col_findings.append(f"starts being filled in {fp} (first value {present[0][0]:%Y-%m-%d}); blank in every "
                                "row before that")
        if lp != last_p:
            gap = max_gap_days([d for d, _ in present])
            idle = (end - present[-1][0]).days
            if gap is None or idle > 1.5 * gap:
                col_findings.append(f"stops being filled after {lp} (last value {present[-1][0]:%Y-%m-%d}, "
                                    f"{idle} days before the data ends)")

        # Blank rate over the column's own range, from its first filled period to
        # the end, with thin edge periods left out.
        span = [k for k in keys if k >= fp]
        rcount = [len(by_p[k]) for k in span]
        miss = [sum(gemcore.is_blank(r.get(col)) for r in by_p[k]) / len(by_p[k]) for k in span]
        miss, _ = trim_thin(miss, rcount)
        ses = [math.sqrt(max(p * (1 - p), 1e-9) / n) if p is not None else 0.0 for p, n in zip(miss, rcount)]
        for s in find_steps(span, miss, lambda v: f"{v * 100:.0f}% blank", ses, min_abs=0.05):
            col_findings.append(f"blanks {s}")

        analyzed = True
        # Numeric level, with zero-as-unknown periods set aside.
        numeric_cat = (role == "category" and not yearlike(col, [x for _, x in present])
                       and sum(gemcore.to_number(x) is not None for _, x in present) >= 0.98 * len(present))
        if role in LEVEL_ROLES or role == "boolean" or numeric_cat:
            conv = bool_value if role == "boolean" else gemcore.to_number
            hot = []
            if role in ("count", "measure"):
                hot, shares, base = zero_periods(keys, by_p, col)
                if hot:
                    parts = []
                    for f, l, nx in runs_of(keys, hot):
                        span = keys[keys.index(f):keys.index(l) + 1]
                        parts.append((f if f == l else f"{f} to {l}")
                                     + f" ({', '.join(f'{shares[k] * 100:.0f}%' for k in span)})"
                                     + (f", nonzero again from {nx}" if nx else ""))
                    col_findings.append(f"zero-as-unknown: 0 is half or more of the values in {'; '.join(parts)}, "
                                        f"against {base * 100:.0f}% in a typical period; there 0 likely means not "
                                        "recorded, so those zeros are left out of the level check")
            hot = set(hot)
            means, mses, ns = [], [], []
            for k in keys:
                xs = [conv(r.get(col)) for r in by_p[k]]
                xs = [x for x in xs if x is not None and not (k in hot and x == 0)]
                m, se = mean_se(xs)
                means.append(m)
                mses.append(se)
                ns.append(len(xs))
            # A zero-as-unknown period with few real values left, or a stub of a
            # period at either edge, can't carry a level: leave it out.
            live = [n for n in ns if n]
            if live:
                floor = 0.25 * statistics.median(live)
                for i, k in enumerate(keys):
                    if k in hot and ns[i] < floor:
                        means[i] = None
            means, thin = trim_thin(means, ns)
            label = "share true" if role == "boolean" else "mean"
            fine = find_steps(keys, means, lambda v: f"{label} {gemcore.fmt_value(v)}", mses,
                              min_abs=0.05 if role == "boolean" else 0.0)
            col_findings += [f"level {s}" for s in fine]
            # A season inside each year (bowl games in Q1, a winter lull) makes
            # the typical jump in a finer view so large that a real shift can't
            # clear it. Check the same column by year too, and report a yearly
            # step the finer view missed.
            if a.period != "year":
                rows_y = defaultdict(list)
                for k in keys:
                    rows_y[k[:4]].extend(by_p[k])
                hot_y = set()
                if role in ("count", "measure"):
                    hot_y = set(zero_periods(sorted(rows_y), rows_y, col)[0])
                by_y = defaultdict(list)
                for k in keys:
                    for r in by_p[k]:
                        x = conv(r.get(col))
                        if x is not None and not ((k in hot or k[:4] in hot_y) and x == 0):
                            by_y[k[:4]].append(x)
                ykeys = sorted(by_y)
                ystats = [mean_se(by_y[y]) for y in ykeys]
                ymeans, _ = trim_thin([m for m, _ in ystats], [len(by_y[y]) for y in ykeys])
                fine_years = {y for s in fine for y in re.findall(r"\b(\d{4})", s)}
                for s in find_steps(ykeys, ymeans, lambda v: f"{label} {gemcore.fmt_value(v)}",
                                    [e for _, e in ystats], min_abs=0.05 if role == "boolean" else 0.0):
                    yrs = re.findall(r"between (\d{4}) and (\d{4})", s)
                    if yrs and not (set(yrs[0]) & fine_years):
                        col_findings.append(f"level by year (seen by year, not in the {a.period} view) {s}")

        if role == "category" and yearlike(col, [x for _, x in present]):
            skipped.add(col, "new and gone values", "year-like: a new value every year is expected")
            analyzed = False
        elif role in ("category", "text") and not numeric_cat:
            levels = Counter(x for _, x in present)
            if len(levels) <= a.max_levels:
                entered, left = enter_leave(present, end, a.period, fp)
                for d, x, n in entered:
                    col_findings.append(f"new value '{x}' first appears {d:%Y-%m-%d} ({n} rows)")
                for d, x, n in left:
                    col_findings.append(f"value '{x}' last appears {d:%Y-%m-%d} ({n} rows), "
                                        f"{(end - d).days} days before the data ends")
            elif role == "category":
                # Too many values to list them all: track the ones with enough
                # rows to matter as they enter and leave, so a column isn't called
                # steady while big values come and go.
                min_rows = max(2, min(200, math.ceil(0.01 * len(present))))
                entered, left = enter_leave(present, end, a.period, fp, min_rows=min_rows)
                for verb, items in (("enter", entered), ("leave", left)):
                    if not items:
                        continue
                    shown = sorted(items, reverse=True)[:8]  # most recent first
                    more = f"; and {len(items) - len(shown)} more" if len(items) > len(shown) else ""
                    if verb == "enter":
                        listed = "; ".join(f"'{x}' from {d:%Y-%m-%d} ({n} rows)" for d, x, n in shown)
                        col_findings.append(f"{len(items)} values with {min_rows}+ rows enter after the start, "
                                            "most recent first: "
                                            f"{listed}{more}")
                    else:
                        listed = "; ".join(f"'{x}' last {d:%Y-%m-%d} ({n} rows)" for d, x, n in shown)
                        col_findings.append(f"{len(items)} values with {min_rows}+ rows leave before the end, "
                                            "most recent first: "
                                            f"{listed}{more}")
                # Churn: distinct values per filled row in each period (so it doesn't
                # just echo the volume), and steps in it, while the column is filled.
                inner = [k for k in keys if k not in edge and fp <= k <= lp]
                per, filled = {}, {}
                for k in keys:
                    vs = [r.get(col).strip() for r in by_p[k] if not gemcore.is_blank(r.get(col))]
                    per[k], filled[k] = len(set(vs)), len(vs)
                live = [p for p in per.values() if p]
                if live and max(live) == 1:
                    skipped.add(col, "new and gone values", "one value per period: it tracks the period itself")
                    analyzed = False
                else:
                    dens = [per[k] / filled[k] if filled[k] else None for k in inner]
                    dses = [math.sqrt(max(d * (1 - d), 1e-9) / filled[k]) if d is not None else 0.0
                            for d, k in zip(dens, inner)]
                    churn = find_steps(inner, dens, lambda v: f"{v * 100:.0f} distinct values per 100 rows", dses,
                                       max_steps=1)
                    col_findings += [f"churn {s}" for s in churn]
                    if not churn and not entered and not left:
                        steady.append(f"{col} ({len(levels)} values; {min(live)} to {max(live)} distinct per period, "
                                      f"no step, and no value with {min_rows}+ rows entering or leaving)")
                        if not col_findings:
                            continue
            else:
                skipped.add(col, "new and gone values", f"free text with {len(levels)} distinct values")
                analyzed = False
        elif role == "id":
            lens = []
            for k in keys:
                ls = [len(r.get(col).strip()) for r in by_p[k] if not gemcore.is_blank(r.get(col))]
                lens.append(statistics.median(ls) if ls else None)
            for s in find_steps(keys, lens, lambda v: f"median length {v:g}", [0.25] * len(keys)):
                col_findings.append(f"id format {s}")
        elif role == "datetime":
            skipped.add(col, "level", "datetime: only checked for when it starts and stops being filled")
            analyzed = False

        if col_findings:
            findings += [(col, f) for f in col_findings]
        elif analyzed:
            steady.append(col)

    print("\n## Changes over time\n")
    print("\n".join(f"- **{c}**: {m}" for c, m in findings) if findings else "- No column starts, stops, or steps.")
    if steady:
        print(f"\nSteady across the range (checked, nothing moved): {', '.join(steady)}.")
    if skipped:
        print()
        print(skipped.render())

    for m in marks:
        before = [r for d, r in dated if d < m]
        after = [r for d, r in dated if d >= m]
        print(f"\n## Before and after {m:%Y-%m-%d}\n")
        if not before or not after:
            print("- The mark is outside the data's date range.")
            continue
        days_b = max(1, (m - dated[0][0]).days)
        days_a = max(1, (dated[-1][0] - m).days + 1)
        print("| Column | Before | After |")
        print("|---|---|---|")
        print(f"| rows per day | {len(before) / days_b:.1f} (n={len(before)}) | {len(after) / days_a:.1f} "
              f"(n={len(after)}) |")
        for col in check:
            bb = sum(gemcore.is_blank(r.get(col)) for r in before) / len(before)
            ba = sum(gemcore.is_blank(r.get(col)) for r in after) / len(after)
            nb = [gemcore.to_number(r.get(col)) for r in before]
            na = [gemcore.to_number(r.get(col)) for r in after]
            nb, na = [x for x in nb if x is not None], [x for x in na if x is not None]
            if roles[col] in LEVEL_ROLES | {"boolean"} and nb and na:
                cell_b = f"mean {gemcore.fmt_value(sum(nb) / len(nb))}, {bb * 100:.0f}% blank"
                cell_a = f"mean {gemcore.fmt_value(sum(na) / len(na))}, {ba * 100:.0f}% blank"
            else:
                tb = Counter(r[col].strip() for r in before if not gemcore.is_blank(r.get(col))).most_common(1)
                ta = Counter(r[col].strip() for r in after if not gemcore.is_blank(r.get(col))).most_common(1)
                cell_b = (f"top '{tb[0][0]}', " if tb else "") + f"{bb * 100:.0f}% blank"
                cell_a = (f"top '{ta[0][0]}', " if ta else "") + f"{ba * 100:.0f}% blank"
            print(f"| {col} | {cell_b} | {cell_a} |")


if __name__ == "__main__":
    main()
