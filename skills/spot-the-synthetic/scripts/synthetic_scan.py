#!/usr/bin/env python3
"""Scan a CSV for signs of fabricated, placeholder, or machine-generated values.

Standard library only. Every finding is something worth asking about, not proof
of anything: rounding at entry, form defaults, and batch imports all leave the
same marks.

    python3 -I synthetic_scan.py data.csv
    python3 -I synthetic_scan.py data.csv --items q1,q2,q3,q4,q5 --ignore id
    python3 -I synthetic_scan.py data.csv --only amount,created_at

Checks, per column where they apply:
  benford      first-digit distribution (only for positive values spanning
               at least two orders of magnitude, n >= 100)
  heaping      too many integers ending in 0 or 5
  round        too many multiples of 100
  sentinel     placeholder values: 1970-01-01, 1900-01-01, 9999, -1, N/A, test
  on-the-hour  timestamps landing exactly on :00:00
  same-time    one timestamp repeated across many rows
  low-var      a numeric column that barely varies
And across rows:
  duplicates   exact duplicate rows, and near duplicates (same after dropping
               ID-like columns and normalizing case and spacing)
  straight     survey rows giving the same answer to every item (--items, or
               auto-detected when 4+ columns hold only small integers 0-10)
"""

import argparse
import csv
import math
import sys
from collections import Counter, defaultdict
from datetime import datetime

EMPTY = {"", "null", "none", "nan"}
TEXT_SENTINELS = {"n/a", "na", "test", "testing", "tbd", "xxx", "asdf", "lorem ipsum", "lorem",
                  "unknown", "-", "?", "placeholder", "sample", "dummy", "foo", "bar", "abc"}
NUM_SENTINELS = {-1.0, -9.0, -99.0, -999.0, 99.0, 999.0, 9999.0, 99999.0, 999999.0}
DATE_SENTINELS = {"1970-01-01", "1900-01-01", "1899-12-30", "1899-12-31", "2000-01-01",
                  "9999-12-31", "1111-11-11", "1901-01-01"}
DATE_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M",
                "%Y-%m-%d", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%Y/%m/%d"]
BENFORD = [math.log10(1 + 1 / d) for d in range(1, 10)]


def num(raw):
    s = raw.strip().replace(",", "")
    if s.startswith("$"):
        s = s[1:]
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def parse_dt(raw):
    s = raw.strip()
    if not s or not s[0].isdigit():
        return None, False
    s = s.replace("Z", "").split("+")[0]
    if "." in s and ":" in s:
        s = s.split(".")[0]
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s, f), ("%H" in f)
        except ValueError:
            continue
    return None, False


def zscore(p, p0, n):
    return (p - p0) / math.sqrt(p0 * (1 - p0) / n) if n else 0.0


def classify(values):
    """Return 'numeric', 'date', or 'text' by what most non-empty values parse as."""
    vals = [v for v in values if v.strip().lower() not in EMPTY]
    if not vals:
        return "empty", vals
    n_num = sum(num(v) is not None for v in vals)
    n_dt = sum(parse_dt(v)[0] is not None for v in vals)
    if n_dt >= 0.8 * len(vals) and n_dt >= n_num:
        return "date", vals
    if n_num >= 0.8 * len(vals):
        return "numeric", vals
    return "text", vals


def check_numeric(col, vals, flags, notes):
    nums = [num(v) for v in vals]
    nums = [x for x in nums if x is not None]
    n = len(nums)
    if n < 2:
        return

    # Benford: positive values over at least two orders of magnitude.
    pos = sorted(x for x in nums if x > 0)
    if len(pos) >= 100:
        lo, hi = pos[int(len(pos) * 0.05)], pos[int(len(pos) * 0.95) - 1]
        span = math.log10(hi / lo) if lo > 0 else 0
        if span >= 2:
            digits = Counter(int(f"{x:e}"[0]) for x in pos)
            obs = [digits.get(d, 0) / len(pos) for d in range(1, 10)]
            mad = sum(abs(o - e) for o, e in zip(obs, BENFORD)) / 9
            chi = sum((digits.get(d, 0) - len(pos) * e) ** 2 / (len(pos) * e) for d, e in zip(range(1, 10), BENFORD))
            verdict = ("close" if mad <= 0.006 else "acceptable" if mad <= 0.012
                       else "marginal" if mad <= 0.015 else "nonconforming")
            line = (f"benford: MAD {mad:.4f} ({verdict}; Nigrini's first-digit bands 0.006 / 0.012 / 0.015), chi-square {chi:.1f} on 8 df, "
                    f"n={len(pos)}; first digits 1-9: " + " ".join(f"{o * 100:.0f}%" for o in obs))
            (flags if verdict == "nonconforming" else notes).append((col, line))
        else:
            notes.append((col, f"benford: not applied, middle 90% of values spans {span:.1f} orders of magnitude (needs 2+)"))

    # Heaping and round numbers on integer values with 2+ digits.
    ints = [int(round(x)) for x in nums if x == int(x) and abs(x) >= 10]
    if len(ints) >= 50:
        last = Counter(abs(i) % 10 for i in ints)
        p05 = (last[0] + last[5]) / len(ints)
        z = zscore(p05, 0.2, len(ints))
        if p05 > 0.3 and z > 4:
            flags.append((col, f"heaping: {p05 * 100:.0f}% of {len(ints)} integers end in 0 or 5 (expected about 20%, z={z:.1f})"))
    big = [i for i in ints if abs(i) >= 100]
    if len(big) >= 50:
        p100 = sum(i % 100 == 0 for i in big) / len(big)
        z = zscore(p100, 0.01, len(big))
        if p100 > 0.1 and z > 4:
            flags.append((col, f"round: {p100 * 100:.0f}% of {len(big)} values are multiples of 100 (expected about 1%)"))

    # Numeric sentinels: only when the value sits outside the range of everything
    # else, or shows up far more often than a typical value in this column.
    c = Counter(nums)
    rest = [x for x in nums if x not in NUM_SENTINELS]
    lo_r, hi_r = (min(rest), max(rest)) if rest else (0, 0)
    typical = sorted(c.values())[len(c) // 2]
    hits = {k: c[k] for k in NUM_SENTINELS
            if c.get(k) and ((k < 0 <= lo_r) or (k > 0 < hi_r and k >= 1.5 * hi_r) or c[k] >= max(3, 3 * typical))}
    if c.get(0.0) and c[0.0] / n > 0.05 and c.most_common(1)[0][0] == 0.0:
        hits[0.0] = c[0.0]
    if hits:
        desc = ", ".join(f"{k:g} x{v}" for k, v in sorted(hits.items(), key=lambda kv: -kv[1]))
        share = sum(hits.values()) / n
        (flags if share >= 0.01 else notes).append((col, f"sentinel: {desc} ({share * 100:.1f}% of {n})"))

    # Low variance.
    distinct = len(c)
    mean = sum(nums) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in nums) / (n - 1))
    if n >= 30:
        if distinct == 1:
            flags.append((col, f"low-var: constant, every one of {n} values is {nums[0]:g}"))
        elif mean != 0 and sd / abs(mean) < 0.005:
            flags.append((col, f"low-var: {distinct} distinct values, sd {sd:.4g} is {sd / abs(mean) * 100:.2f}% of the mean {mean:.4g}"))


def check_date(col, vals, flags, notes):
    parsed = [(v.strip()[:10], *parse_dt(v)) for v in vals]
    n = len(parsed)
    hits = Counter(d for d, dt, _ in parsed if d in DATE_SENTINELS)
    slash = Counter(dt.strftime("%Y-%m-%d") for _, dt, _ in parsed if dt and dt.strftime("%Y-%m-%d") in DATE_SENTINELS)
    hits = hits + Counter({k: v for k, v in slash.items() if k not in hits})
    if hits:
        flags.append((col, "sentinel: " + ", ".join(f"{k} x{v}" for k, v in hits.most_common()) + f" of {n}"))
    timed = [dt for _, dt, has_t in parsed if dt and has_t]
    if len(timed) >= 30:
        minutes_vary = len({dt.minute for dt in timed}) > 1
        on_hour = sum(dt.minute == 0 and dt.second == 0 for dt in timed) / len(timed)
        if minutes_vary and on_hour > 0.2:
            flags.append((col, f"on-the-hour: {on_hour * 100:.0f}% of {len(timed)} timestamps are exactly :00:00 (expected about 2% if minutes vary)"))
        elif not minutes_vary:
            notes.append((col, "on-the-hour: every timestamp has the same minute; looks like the source stores hours only"))
        top, cnt = Counter(timed).most_common(1)[0]
        if cnt >= 5 and cnt / len(timed) > 0.01:
            flags.append((col, f"same-time: {top} appears {cnt} times ({cnt / len(timed) * 100:.1f}% of {len(timed)})"))


def check_text(col, vals, flags, notes):
    n = len(vals)
    c = Counter(v.strip().lower() for v in vals)
    hits = {k: c[k] for k in TEXT_SENTINELS if c.get(k)}
    if hits:
        share = sum(hits.values()) / n
        desc = ", ".join(f"'{k}' x{v}" for k, v in sorted(hits.items(), key=lambda kv: -kv[1]))
        (flags if share >= 0.01 or any(k in hits for k in ("test", "asdf", "lorem", "lorem ipsum", "dummy", "foo")) else notes
         ).append((col, f"sentinel: {desc} ({share * 100:.1f}% of {n})"))


def norm_row(row, keep):
    return tuple(" ".join(row[c].split()).lower() for c in keep)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--only", help="comma-separated columns to check (default all)")
    ap.add_argument("--ignore", default="", help="comma-separated columns to skip, such as IDs")
    ap.add_argument("--items", help="comma-separated survey item columns for the straight-lining check")
    ap.add_argument("--examples", type=int, default=5, help="row numbers to show per row-level finding")
    a = ap.parse_args()

    with open(a.csv, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit("No rows.")
    cols = list(rows[0].keys())
    ignore = {c.strip() for c in a.ignore.split(",") if c.strip()}
    check_cols = [c.strip() for c in a.only.split(",")] if a.only else [c for c in cols if c not in ignore]
    for c in check_cols + list(ignore):
        if c not in cols:
            sys.exit(f"Column not found: {c}. Columns: {', '.join(cols)}")

    flags, notes = [], []
    kinds = {}
    for col in check_cols:
        kind, vals = classify([r[col] or "" for r in rows])
        kinds[col] = kind
        if kind == "numeric":
            check_numeric(col, vals, flags, notes)
        elif kind == "date":
            check_date(col, vals, flags, notes)
        elif kind == "text":
            check_text(col, vals, flags, notes)

    # Exact and near duplicates. ID-like columns (unique on every row) are dropped for the near check.
    n = len(rows)
    exact = defaultdict(list)
    for i, r in enumerate(rows, start=2):
        exact[tuple(r[c] for c in cols)].append(i)
    ex = [v for v in exact.values() if len(v) > 1]
    if ex:
        extra = sum(len(v) - 1 for v in ex)
        flags.append(("(rows)", f"duplicates: {extra} exact duplicate rows in {len(ex)} groups; e.g. lines "
                      + "; ".join(",".join(map(str, v[:4])) for v in ex[:a.examples])))
    def is_idlike(c):
        name = c.lower()
        if name in ("id", "uuid", "guid", "key", "pk") or name.endswith("_id") or name.endswith("id") and len(name) <= 8:
            return True
        vals = [r[c] for r in rows if (r[c] or "").strip()]
        whole = all(num(v) is not None and num(v) == int(num(v)) for v in vals)
        return bool(vals) and whole and len(set(vals)) >= 0.98 * n
    idlike = [c for c in cols if c not in ignore and is_idlike(c)]
    keep = [c for c in cols if c not in idlike and c not in ignore]
    if keep and (idlike or ignore):
        near = defaultdict(list)
        for i, r in enumerate(rows, start=2):
            near[norm_row(r, keep)].append(i)
        nr = [v for v in near.values() if len(v) > 1]
        exact_of = {i: k for k, v in exact.items() for i in v}
        nr_only = [v for v in nr if len({exact_of[i] for i in v}) > 1]
        extra_near = sum(len(v) - 1 for v in nr) - sum(len(v) - 1 for v in ex)
        if extra_near > 0:
            flags.append(("(rows)", f"duplicates: {extra_near} more rows match another row once {', '.join(idlike + sorted(ignore))} "
                          f"are dropped and case and spacing are normalized; e.g. lines "
                          + "; ".join(",".join(map(str, v[:4])) for v in nr_only[:a.examples])))

    # Straight-lining.
    items = [c.strip() for c in a.items.split(",")] if a.items else []
    auto = False
    if not items:
        def likert(c):
            vs = [num(r[c]) for r in rows if (r[c] or "").strip()]
            return vs and all(v is not None and v == int(v) and 0 <= v <= 10 for v in vs) and len(set(vs)) > 1
        items = [c for c in check_cols if kinds.get(c) == "numeric" and likert(c)]
        auto = True
    if len(items) >= 4:
        answered = [r for r in rows if all((r[c] or "").strip() for c in items)]
        same = [i for i, r in enumerate(rows, start=2) if r in answered and len({r[c].strip() for c in items}) == 1]
        if answered:
            share = len(same) / len(answered)
            line = (f"straight: {len(same)} of {len(answered)} complete responses ({share * 100:.1f}%) give the same answer "
                    f"to all {len(items)} items ({', '.join(items)}{'; auto-detected' if auto else ''})")
            if same:
                line += "; e.g. lines " + ",".join(map(str, same[:a.examples]))
            (flags if share > 0.05 else notes).append(("(rows)", line))

    print(f"# Synthetic scan: {a.csv}\n")
    print(f"{n} rows, {len(cols)} columns. Checked {len(check_cols)} columns: "
          + ", ".join(f"{c} ({kinds[c]})" for c in check_cols) + ".")
    if ignore:
        print(f"Ignored: {', '.join(sorted(ignore))}.")
    print("\n## Worth asking about\n")
    print("\n".join(f"- **{c}**: {m}" for c, m in flags) if flags else "- Nothing crossed a threshold.")
    print("\n## Checked, below threshold or not applicable\n")
    print("\n".join(f"- **{c}**: {m}" for c, m in notes) if notes else "- None.")


if __name__ == "__main__":
    main()
