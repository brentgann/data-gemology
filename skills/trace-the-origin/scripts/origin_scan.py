#!/usr/bin/env python3
"""Find the marks a source's history leaves in its data: columns that start or
stop being filled, category values that appear or vanish, and abrupt steps in
volume, blanks, or levels that line up with a change in how the data was made.

Standard library only. Needs a date or timestamp column.

    python3 -I origin_scan.py data.csv --time created_at
    python3 -I origin_scan.py data.csv --time date --period week
    python3 -I origin_scan.py data.csv --time date --mark 2026-03-01 --mark 2026-07-15

--period groups rows by day, week, month (default), or quarter.
--mark is a known change date (a migration, a new tag, a form redesign). Each
mark gets a before/after table for every column, so you can see what moved.

A step is reported when one period-to-period jump is at least 5 times the
typical jump, clears 4 standard errors, and the new level holds for the next periods. A jump that doesn't
hold is reported as a spike.
"""

import argparse
import csv
import math
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta

EMPTY = {"", "null", "none", "nan", "n/a", "na"}
DATE_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M",
                "%Y-%m-%d", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%Y/%m/%d", "%Y-%m"]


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


def num(raw):
    s = (raw or "").strip().replace(",", "").lstrip("$")
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def period_key(dt, period):
    if period == "day":
        return dt.strftime("%Y-%m-%d")
    if period == "week":
        y, w, _ = dt.isocalendar()
        return f"{y}-W{w:02d}"
    if period == "quarter":
        return f"{dt.year}-Q{(dt.month - 1) // 3 + 1}"
    return dt.strftime("%Y-%m")


def blank(v):
    return (v or "").strip().lower() in EMPTY


def find_step(keys, series, fmt, ses=None):
    """Return a description of the largest abrupt jump in a per-period series, or None.

    ses holds each period's standard error; the jump must also clear 4 of those,
    so noisy small periods don't read as steps."""
    ses = ses or [0.0] * len(series)
    pts = [(k, v, e) for k, v, e in zip(keys, series, ses) if v is not None]
    if len(pts) < 5:
        return None
    vals = [v for _, v, _ in pts]
    jumps = [abs(b - a) for a, b in zip(vals, vals[1:])]
    i = max(range(len(jumps)), key=lambda j: jumps[j])
    others = sorted(jumps[:i] + jumps[i + 1:])
    typical = others[len(others) // 2] if others else 0.0
    big = jumps[i]
    if big == 0 or (typical > 0 and big / typical < 5):
        return None
    if big < 4 * math.sqrt(pts[i][2] ** 2 + pts[i + 1][2] ** 2):
        return None
    before = vals[max(0, i - 2):i + 1]
    after = vals[i + 1:i + 4]
    b_mean, a_mean = sum(before) / len(before), sum(after) / len(after)
    held = abs(a_mean - b_mean) >= 0.5 * big
    ratio = "no other movement" if typical == 0 else f"{big / typical:.0f}x the typical jump"
    kind = "step" if held else "spike"
    return f"{kind} between {pts[i][0]} and {pts[i + 1][0]}: {fmt(vals[i])} to {fmt(vals[i + 1])} ({ratio})"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--time", required=True, help="date or timestamp column")
    ap.add_argument("--period", choices=["day", "week", "month", "quarter"], default="month")
    ap.add_argument("--mark", action="append", default=[], help="known change date, YYYY-MM-DD; repeatable")
    ap.add_argument("--only", help="comma-separated columns to check (default all)")
    ap.add_argument("--max-levels", type=int, default=50, help="track first and last seen dates for categories up to this many levels")
    a = ap.parse_args()

    with open(a.csv, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit("No rows.")
    cols = list(rows[0].keys())
    if a.time not in cols:
        sys.exit(f"Column not found: {a.time}. Columns: {', '.join(cols)}")
    check = [c.strip() for c in a.only.split(",")] if a.only else [c for c in cols if c != a.time]
    for c in check:
        if c not in cols:
            sys.exit(f"Column not found: {c}. Columns: {', '.join(cols)}")
    marks = []
    for m in a.mark:
        d = parse_dt(m)
        if d is None:
            sys.exit(f"Can't read --mark {m}; use YYYY-MM-DD.")
        marks.append(d)

    dated = [(parse_dt(r[a.time]), r) for r in rows]
    undated = sum(d is None for d, _ in dated)
    dated = sorted([(d, r) for d, r in dated if d is not None], key=lambda x: x[0])
    if not dated:
        sys.exit(f"No readable dates in {a.time}.")
    start, end = dated[0][0], dated[-1][0]

    by_p = defaultdict(list)
    for d, r in dated:
        by_p[period_key(d, a.period)].append(r)
    keys = sorted(by_p)

    print(f"# Origin scan: {a.csv}\n")
    print(f"{len(rows)} rows; {len(dated)} dated by {a.time} from {start:%Y-%m-%d} to {end:%Y-%m-%d}"
          + (f"; {undated} rows with unreadable dates left out" if undated else "") + f". Grouped by {a.period}: {len(keys)} periods.")

    findings, quiet = [], []

    counts = [len(by_p[k]) for k in keys]
    edge = []
    if a.period != "day":
        if period_key(start - timedelta(days=1), a.period) == keys[0]:
            edge.append(keys[0])
        if period_key(end + timedelta(days=1), a.period) == keys[-1]:
            edge.append(keys[-1])
    full = [(k, c) for k, c in zip(keys, counts) if k not in edge]
    step = find_step([k for k, _ in full], [c for _, c in full], lambda v: f"{v:g} rows", [math.sqrt(c) for _, c in full])
    print("\n## Rows per period\n")
    peak = max(counts)
    for k, c in zip(keys, counts):
        print(f"`{k}` {'█' * max(1, round(c / peak * 30))} {c}")
    if step:
        findings.append(("(rows)", f"volume {step}"))
    if edge:
        print(f"\nPartial periods (the data starts or ends partway through): {', '.join(edge)}. Their counts are left out of the volume check.")

    first_p, last_p = keys[0], keys[-1]
    for col in check:
        present = [(d, r[col].strip()) for d, r in dated if not blank(r[col])]
        if not present:
            findings.append((col, "empty in every row"))
            continue
        fp, lp = period_key(present[0][0], a.period), period_key(present[-1][0], a.period)
        if fp != first_p:
            findings.append((col, f"starts being filled in {fp} (first value {present[0][0]:%Y-%m-%d}); blank in every row before that"))
        if lp != last_p:
            findings.append((col, f"stops being filled after {lp} (last value {present[-1][0]:%Y-%m-%d})"))

        miss = [sum(blank(r[col]) for r in by_p[k]) / len(by_p[k]) for k in keys]
        ses = [math.sqrt(max(p * (1 - p), 1e-9) / len(by_p[k])) for p, k in zip(miss, keys)]
        s = find_step(keys, miss, lambda v: f"{v * 100:.0f}% blank", ses)
        if s and fp == first_p and lp == last_p:
            findings.append((col, f"blanks {s}"))

        vals = [v for v in (num(x) for _, x in present) if v is not None]
        if len(vals) >= 0.9 * len(present):
            means, ses = [], []
            for k in keys:
                xs = [num(r[col]) for r in by_p[k] if num(r[col]) is not None]
                m = sum(xs) / len(xs) if xs else None
                means.append(m)
                ses.append(math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1) / len(xs)) if len(xs) > 1 else 0.0)
            s = find_step(keys, means, lambda v: f"mean {v:.4g}", ses)
            if s:
                findings.append((col, f"level {s}"))
            else:
                quiet.append(col)
        else:
            levels = Counter(x for _, x in present)
            if len(levels) <= a.max_levels:
                first_seen, last_seen = {}, {}
                for d, x in present:
                    first_seen.setdefault(x, d)
                    last_seen[x] = d
                new = sorted((d, x) for x, d in first_seen.items() if period_key(d, a.period) != fp)
                gone = sorted((d, x) for x, d in last_seen.items() if period_key(d, a.period) != lp)
                for d, x in new:
                    findings.append((col, f"new value '{x}' first appears {d:%Y-%m-%d} ({levels[x]} rows)"))
                for d, x in gone:
                    findings.append((col, f"value '{x}' last appears {d:%Y-%m-%d} ({levels[x]} rows)"))
                if not new and not gone:
                    quiet.append(col)
            else:
                quiet.append(col)

    print("\n## Changes over time\n")
    print("\n".join(f"- **{c}**: {m}" for c, m in findings) if findings else "- No column starts, stops, or steps.")
    flagged = {c for c, _ in findings}
    quiet = [c for c in quiet if c not in flagged]
    if quiet:
        print(f"\nSteady across the range: {', '.join(quiet)}.")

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
        print(f"| rows per day | {len(before) / days_b:.1f} (n={len(before)}) | {len(after) / days_a:.1f} (n={len(after)}) |")
        for col in check:
            bb = sum(blank(r[col]) for r in before) / len(before)
            ba = sum(blank(r[col]) for r in after) / len(after)
            nb = [num(r[col]) for r in before if num(r[col]) is not None]
            na = [num(r[col]) for r in after if num(r[col]) is not None]
            if nb and na and len(nb) >= 0.9 * sum(not blank(r[col]) for r in before):
                cell_b = f"mean {sum(nb) / len(nb):.4g}, {bb * 100:.0f}% blank"
                cell_a = f"mean {sum(na) / len(na):.4g}, {ba * 100:.0f}% blank"
            else:
                tb = Counter(r[col].strip() for r in before if not blank(r[col])).most_common(1)
                ta = Counter(r[col].strip() for r in after if not blank(r[col])).most_common(1)
                cell_b = (f"top '{tb[0][0]}', " if tb else "") + f"{bb * 100:.0f}% blank"
                cell_a = (f"top '{ta[0][0]}', " if ta else "") + f"{ba * 100:.0f}% blank"
            print(f"| {col} | {cell_b} | {cell_a} |")


if __name__ == "__main__":
    main()
