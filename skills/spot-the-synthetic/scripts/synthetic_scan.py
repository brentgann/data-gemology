#!/usr/bin/env python3
"""Scan a CSV for signs of fabricated, placeholder, or machine-generated values.

Standard library plus the plugin's shared lib/gemcore.py. Every finding is
something worth asking about, not proof of anything: rounding at entry, form
defaults, announced figures, and batch imports all leave the same marks.

    python3 -I synthetic_scan.py data.csv
    python3 -I synthetic_scan.py data.csv --roles pdga=id --entity venue
    python3 -I synthetic_scan.py survey.csv --items q1,q2,q3,q4,q5
    python3 -I synthetic_scan.py data.csv --only amount,created_at

Each column gets a role first (id, boolean, count, bounded, signed, category,
datetime, measure, text). The roles are printed at the top; fix a wrong guess
with --roles col=role. Checks only run on the roles they fit:

  benford      first digits of count and measure columns whose positive values
               span 2+ orders of magnitude, n >= 100, under 30% zeros. Never on
               bounded, signed, boolean, id, or year-like columns.
  heaping      whole numbers ending in 0 or 5 far beyond the 20% expected, on
               count, measure, and signed columns with 20+ distinct values.
  round        multiples of 100 far beyond the 1% expected, same columns.
  sentinel     -1, -9, -99, -999, 99, 999, 9999 and the like, only when the value
               sits outside every other value in the column and repeats. Zero is
               a sentinel only when zeros cluster in some years and are rare in
               the rest (needs a date column); otherwise it's a note.
               Text: 'N/A', 'test', 'asdf', 'lorem'. Dates: 1970-01-01, 1900-01-01.
  on-the-hour  timestamps landing exactly on :00:00 when minutes otherwise vary.
  same-time    one timestamp repeated across many rows (a bulk import).
  low-var      a count, measure, or signed column whose spread is under 0.5% of
               its mean. Never on categories or years.
  repeated     the same exact large value recurring for one entity (a venue, a
               team) far beyond chance: an announced or default figure standing
               in for a measurement. --entity names the column; otherwise one is
               guessed from names like venue, stadium, team, store, site.
And across rows:
  duplicates   exact duplicate rows, and near duplicates once id columns are
               dropped and case and spacing are normalized.
  straight     rows giving the same answer to every item: --items, or 4+
               non-boolean whole-number columns on the same 0-10 scale.
"""

import argparse
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import gemcore  # noqa: E402

TEXT_SENTINELS = {"n/a", "na", "test", "testing", "tbd", "xxx", "asdf", "lorem ipsum", "lorem",
                  "unknown", "-", "?", "placeholder", "sample", "dummy", "foo", "bar", "abc"}
STRONG_TEXT = {"test", "asdf", "lorem", "lorem ipsum", "dummy", "foo"}
NUM_SENTINELS = {-1.0, -9.0, -99.0, -999.0, -9999.0, 99.0, 999.0, 9999.0, 99999.0, 999999.0}
DATE_SENTINELS = {"1970-01-01", "1900-01-01", "1899-12-30", "1899-12-31", "2000-01-01",
                  "9999-12-31", "1111-11-11", "1901-01-01"}
BENFORD = [math.log10(1 + 1 / d) for d in range(1, 10)]
NUMERIC_ROLES = {"count", "measure", "signed", "bounded"}
ENTITY_NAME = re.compile(r"venue|stadium|arena|site|location|facility|course|store|shop|branch|"
                         r"team|club|school|plant|station|sensor|device|clinic|hospital", re.I)
PLACE_NAME = re.compile(r"venue|stadium|arena|site|location|facility|course", re.I)


def zscore(p, p0, n):
    return (p - p0) / math.sqrt(p0 * (1 - p0) / n) if n else 0.0


def periods_for(rows, roles, time_col):
    """A coarse period (the year) for every row, and the column it came from.

    Uses --time if given, else the first datetime column, else a year or season
    column. Returns (None, None) when there's no time axis."""
    if time_col and roles.get(time_col) != "category":
        cache, out = {}, []
        for r in rows:
            s = r.get(time_col, "")
            if s not in cache:
                d = gemcore.parse_datetime(s)
                cache[s] = d.year if d else None
            out.append(cache[s])
        return out, time_col
    if time_col:
        return [r.get(time_col) or None for r in rows], time_col
    for c, role in roles.items():
        if role == "datetime":
            return periods_for(rows, roles, c)
    for c, role in roles.items():
        if role == "category" and re.search(r"year|season", c, re.I):
            return [r.get(c) or None for r in rows], c
    return None, None


def zero_clusters(pairs, min_rows=50):
    """pairs: (period, value) for non-blank numeric values.

    Returns (hot_periods, typical_share, shares) when zeros make up at least half
    of some periods (with min_rows or more rows), at most 10% of the typical
    period, and the hot periods hold at least 20% of all zeros. Otherwise None."""
    by = defaultdict(lambda: [0, 0])
    for p, v in pairs:
        if p is None:
            continue
        by[p][1] += 1
        if v == 0:
            by[p][0] += 1
    full = {p: (z, k) for p, (z, k) in by.items() if k >= min_rows}
    if len(full) < 4:
        return None
    shares = {p: z / k for p, (z, k) in full.items()}
    base = statistics.median(shares.values())
    hot = sorted(p for p, s in shares.items() if s >= 0.5)
    if not hot or base > 0.10:
        return None
    total_zero = sum(z for z, _ in by.values())
    if total_zero == 0 or sum(full[p][0] for p in hot) < 0.2 * total_zero:
        return None
    return hot, base, shares


def ranges(labels):
    """Compress year-like labels into '2004-2005, 2009-2011'."""
    try:
        nums = sorted(int(float(x)) for x in labels)
    except (TypeError, ValueError):
        return ", ".join(map(str, labels))
    out, start, prev = [], nums[0], nums[0]
    for x in nums[1:] + [None]:
        if x is not None and x == prev + 1:
            prev = x
            continue
        out.append(f"{start}" if start == prev else f"{start}-{prev}")
        if x is not None:
            start = prev = x
    return ", ".join(out)


def check_numeric(col, role, vals, flags, notes, skipped, period_pairs):
    nums = [v for v in vals if v is not None]
    n = len(nums)
    if n < 2:
        return
    c = Counter(nums)
    distinct = len(c)

    # Benford: counts and amounts only.
    if role in ("count", "measure"):
        pos = sorted(x for x in nums if x > 0)
        zero_share = c.get(0.0, 0) / n
        if len(pos) < 100:
            skipped.add(col, "benford", f"only {len(pos)} positive values (needs 100)")
        elif zero_share > 0.30:
            skipped.add(col, "benford", f"{zero_share * 100:.0f}% zeros; Benford describes amounts, not zero-heavy columns")
        else:
            lo, hi = pos[int(len(pos) * 0.05)], pos[int(len(pos) * 0.95) - 1]
            span = math.log10(hi / lo) if lo > 0 else 0
            if span >= 2:
                digits = Counter(int(f"{x:e}"[0]) for x in pos)
                obs = [digits.get(d, 0) / len(pos) for d in range(1, 10)]
                mad = sum(abs(o - e) for o, e in zip(obs, BENFORD)) / 9
                chi = sum((digits.get(d, 0) - len(pos) * e) ** 2 / (len(pos) * e) for d, e in zip(range(1, 10), BENFORD))
                verdict = ("close" if mad <= 0.006 else "acceptable" if mad <= 0.012
                           else "marginal" if mad <= 0.015 else "nonconforming")
                line = (f"benford: MAD {mad:.4f} ({verdict}; Nigrini's first-digit bands 0.006 / 0.012 / 0.015), "
                        f"chi-square {chi:.1f} on 8 df, n={gemcore.fmt_count(len(pos))}; first digits 1-9: "
                        + " ".join(f"{o * 100:.0f}%" for o in obs))
                (flags if verdict == "nonconforming" else notes).append((col, line))
            else:
                skipped.add(col, "benford", f"middle 90% spans {span:.1f} orders of magnitude (needs 2+)")
    else:
        skipped.add(col, "benford", f"role {role}: Benford only fits counts and amounts")

    # Heaping and round numbers: measured columns with real spread.
    if role in ("count", "measure", "signed"):
        if distinct < 20:
            skipped.add(col, "heaping", f"{distinct} distinct values; heaping needs a measured column with 20+")
        else:
            ints = [int(round(x)) for x in nums if x == int(x) and abs(x) >= 10]
            if len(ints) >= 50:
                last = Counter(abs(i) % 10 for i in ints)
                p05 = (last[0] + last[5]) / len(ints)
                z = zscore(p05, 0.2, len(ints))
                if p05 > 0.3 and z > 4:
                    flags.append((col, f"heaping: {p05 * 100:.0f}% of {gemcore.fmt_count(len(ints))} whole values of 10 "
                                       f"or more end in 0 or 5 (expected about 20%, z={z:.1f})"))
                big = [i for i in ints if abs(i) >= 100]
                if len(big) >= 50 and len(big) >= 0.5 * n:
                    p100 = sum(i % 100 == 0 for i in big) / len(big)
                    z = zscore(p100, 0.01, len(big))
                    if p100 > 0.1 and z > 4:
                        flags.append((col, f"round: {p100 * 100:.0f}% of {gemcore.fmt_count(len(big))} values of 100 or "
                                           "more are multiples of 100 (expected about 1%)"))

    # Sentinels: a candidate value outside every other value, repeated.
    hits = {}
    for k in NUM_SENTINELS:
        if c.get(k, 0) < 3:
            continue
        if role == "bounded" and 0 <= k <= 100:
            continue
        others = [x for x in c if x != k]
        if others and (k < min(others) or k > max(others)):
            hits[k] = c[k]
    if hits:
        desc = ", ".join(f"{gemcore.fmt_value(k)} x{v}" for k, v in sorted(hits.items(), key=lambda kv: -kv[1]))
        share = sum(hits.values()) / n
        flags.append((col, f"sentinel: {desc} ({share * 100:.1f}% of {gemcore.fmt_count(n)}), outside the range of every "
                           "other value in the column"))

    # Zero: a sentinel only when zeros cluster in time.
    zeros = c.get(0.0, 0)
    if zeros and role in ("count", "measure") and zeros / n >= 0.01:
        zc = zero_clusters(period_pairs) if period_pairs else None
        if zc:
            hot, base, shares = zc
            detail = ", ".join(f"{p} {shares[p] * 100:.0f}%" for p in hot[:8])
            flags.append((col, f"sentinel: 0 in {gemcore.fmt_count(zeros)} rows ({zeros / n * 100:.1f}%), concentrated in "
                               f"{ranges(hot)} ({detail}) against {base * 100:.0f}% in a typical period; "
                               "0 may mean 'not recorded' there"))
        elif period_pairs:
            notes.append((col, f"zero: {zeros / n * 100:.1f}% of values are 0, spread across periods rather than "
                               "clustered; reads as a real zero"))
        else:
            notes.append((col, f"zero: {zeros / n * 100:.1f}% of values are 0; with no date column the scan can't tell a "
                               "real zero from 'not recorded' (trace-the-origin can, by period)"))

    # Low variance.
    if role in ("count", "measure", "signed") and n >= 30:
        mean = sum(nums) / n
        sd = statistics.pstdev(nums)
        if mean != 0 and sd / abs(mean) < 0.005:
            flags.append((col, f"low-var: {distinct} distinct values, sd {sd:.4g} is {sd / abs(mean) * 100:.2f}% of the "
                               f"mean {mean:.4g}"))


def check_date(col, raw_vals, flags, notes):
    parsed = []
    for v in raw_vals:
        d = gemcore.parse_datetime(v)
        if d is not None:
            parsed.append((d, ":" in v))
    n = len(parsed)
    if not n:
        return
    per_day = Counter(d.strftime("%Y-%m-%d") for d, _ in parsed)
    typical = statistics.median(per_day.values())
    days = sorted(per_day)
    hits = {}
    for k in DATE_SENTINELS:
        k_n = per_day.get(k, 0)
        if not k_n:
            continue
        rest = [x for x in days if x != k]
        outside = bool(rest) and (k < rest[0] or k > rest[-1])
        if (outside and k_n >= 1) or (k_n >= 3 and k_n >= 5 * typical):
            hits[k] = k_n
    hits = Counter(hits)
    if hits:
        flags.append((col, "sentinel: " + ", ".join(f"{k} x{v}" for k, v in hits.most_common())
                      + f" of {gemcore.fmt_count(n)}"))
    timed = [d for d, has_t in parsed if has_t]
    if len(timed) >= 30:
        minutes_vary = len({d.minute for d in timed}) > 1
        on_hour = sum(d.minute == 0 and d.second == 0 for d in timed) / len(timed)
        grid = sum(d.minute in (0, 15, 30, 45) and d.second == 0 for d in timed) / len(timed)
        if minutes_vary and on_hour > 0.2 and grid >= 0.9:
            notes.append((col, f"on-the-hour: {on_hour * 100:.0f}% on the hour and {grid * 100:.0f}% on a quarter-hour grid; "
                               "looks like scheduled times, not recorded ones"))
        elif minutes_vary and on_hour > 0.2:
            flags.append((col, f"on-the-hour: {on_hour * 100:.0f}% of {gemcore.fmt_count(len(timed))} timestamps are "
                               "exactly :00:00 (expected about 2% if minutes vary)"))
        elif not minutes_vary:
            notes.append((col, "on-the-hour: every timestamp has the same minute; looks like the source stores hours only"))
        top, cnt = Counter(timed).most_common(1)[0]
        if cnt >= 5 and cnt / len(timed) > 0.01:
            flags.append((col, f"same-time: {top} appears {cnt} times ({cnt / len(timed) * 100:.1f}% of "
                               f"{gemcore.fmt_count(len(timed))})"))


def check_text(col, vals, flags, notes):
    n = len(vals)
    if not n:
        return
    c = Counter(v.strip().lower() for v in vals)
    hits = {k: c[k] for k in TEXT_SENTINELS if c.get(k)}
    if hits:
        share = sum(hits.values()) / n
        desc = ", ".join(f"'{k}' x{v}" for k, v in sorted(hits.items(), key=lambda kv: -kv[1]))
        (flags if share >= 0.01 or any(k in hits for k in STRONG_TEXT) else notes).append(
            (col, f"sentinel: {desc} ({share * 100:.1f}% of {gemcore.fmt_count(n)})"))


def pick_entity(rows, roles, given):
    """The venue, team, or site column for the repeated-value check."""
    if given:
        return given, "given"
    n = len(rows)
    best = None
    for c, role in roles.items():
        if role not in ("category", "id") or not ENTITY_NAME.search(c):
            continue
        levels = len({r.get(c) for r in rows if (r.get(c) or "").strip()})
        if 5 <= levels <= n / 3:
            # Places before teams; among equals, names before numeric IDs.
            score = (0 if PLACE_NAME.search(c) else 1, 0 if role == "category" else 1, -levels)
            if best is None or score < best[0]:
                best = (score, c)
    return (best[1], "guessed from the column name") if best else (None, None)


def check_repeated(rows, roles, numeric_cols, entity, examples, flags, skipped):
    """The same exact large value recurring for one entity far beyond chance."""
    for col in numeric_cols:
        if roles[col] not in ("count", "measure"):
            continue
        by = defaultdict(list)
        allv = []
        for r in rows:
            e = (r.get(entity) or "").strip()
            v = gemcore.to_number(r.get(col))
            if v is None or not e:
                continue
            allv.append(v)
            by[e].append(v)
        distinct = len(set(allv))
        if distinct < 50:
            skipped.add(col, "repeated", f"{distinct} distinct values; the check needs a column with 50+")
            continue
        med = statistics.median([abs(v) for v in allv])
        if med < 100:
            skipped.add(col, "repeated", f"median {gemcore.fmt_value(med)}; small values repeat by chance")
            continue
        pairs = []
        for e, vs in by.items():
            if len(vs) < 8:
                continue
            cc = Counter(v for v in vs if v != 0)
            if not cc:
                continue
            v, k = cc.most_common(1)[0]
            if k >= 4 and k / len(vs) >= 0.25 and len(cc) - 1 >= 3:
                pairs.append((k, e, v, len(vs)))
        if pairs:
            pairs.sort(key=lambda p: (-p[0], p[1]))
            in_rows = sum(k for k, *_ in pairs)
            ex = "; ".join(f"{e}: {gemcore.fmt_value(v)} x{k} of {nn}" for k, e, v, nn in pairs[:examples])
            flags.append((col, f"repeated: {len(pairs)} {entity} values report one exact {col} on 4+ rows and a quarter "
                               f"or more of their rows ({gemcore.fmt_count(in_rows)} rows in all); e.g. {ex}. A figure "
                               "that repeats exactly is usually announced, capped, or a default, not measured"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--only", help="comma-separated columns to check (default all)")
    ap.add_argument("--ignore", default="", help="comma-separated columns to skip")
    ap.add_argument("--items", help="comma-separated survey item columns for the straight-lining check")
    ap.add_argument("--entity", help="column naming the venue, team, or site for the repeated-value check")
    ap.add_argument("--time", help="date or season column for the zero check (default: the first date column)")
    ap.add_argument("--examples", type=int, default=5, help="examples to show per finding")
    gemcore.add_common_args(ap)
    a = ap.parse_args()

    rows, cols = gemcore.read_csv(a.csv)
    if not rows:
        sys.exit("No rows.")
    try:
        overrides = gemcore.parse_roles(a.roles)
    except ValueError as e:
        sys.exit(str(e))
    ignore = {c.strip() for c in a.ignore.split(",") if c.strip()}
    check_cols = [c.strip() for c in a.only.split(",")] if a.only else [c for c in cols if c not in ignore]
    for c in check_cols + sorted(ignore) + ([a.entity] if a.entity else []) + ([a.time] if a.time else []):
        if c not in cols:
            sys.exit(f"Column not found: {c}. Columns: {', '.join(cols)}")
    roles = gemcore.classify_columns(rows, cols, overrides=overrides)
    skipped = gemcore.Skipped()
    flags, notes = [], []
    n = len(rows)

    periods, period_col = periods_for(rows, roles, a.time)

    for col in check_cols:
        role = roles[col]
        raw = [r.get(col) or "" for r in rows]
        if role in NUMERIC_ROLES:
            vals = [gemcore.to_number(v) for v in raw]
            pp = [(p, v) for p, v in zip(periods, vals) if v is not None] if periods else None
            check_numeric(col, role, vals, flags, notes, skipped, pp)
        elif role == "datetime":
            check_date(col, [v for v in raw if not gemcore.is_blank(v)], flags, notes)
        elif role in ("category", "text"):
            check_text(col, [v for v in raw if not gemcore.is_blank(v)], flags, notes)
            skipped.add(col, "numeric checks", f"role {role}: labels, so no heaping, Benford, or variance checks")
        elif role == "id":
            skipped.add(col, "value checks", "id: labels for rows or entities")
        elif role == "boolean":
            skipped.add(col, "value checks", "boolean: 0 and 1 are both real values")
        elif role == "constant":
            if n >= 30:
                v = next((x for x in raw if not gemcore.is_blank(x)), "")
                flags.append((col, f"low-var: constant, every non-blank value is {v}"))
        elif role == "empty":
            notes.append((col, "empty in every row"))

    entity, how = pick_entity(rows, roles, a.entity)
    numeric_cols = [c for c in check_cols if roles[c] in ("count", "measure")]
    if entity:
        check_repeated(rows, roles, numeric_cols, entity, a.examples, flags, skipped)
    elif numeric_cols:
        skipped.add("(all)", "repeated", "no venue, team, or site column found; pass --entity")

    exact = defaultdict(list)
    for i, r in enumerate(rows, start=2):
        exact[tuple(r.get(c, "") for c in cols)].append(i)
    ex = [v for v in exact.values() if len(v) > 1]
    if ex:
        extra = sum(len(v) - 1 for v in ex)
        flags.append(("(rows)", f"duplicates: {extra} exact duplicate rows in {len(ex)} groups; e.g. lines "
                      + "; ".join(",".join(map(str, v[:4])) for v in ex[:a.examples])))
    idlike = [c for c in cols if roles[c] == "id" and c not in ignore]
    keep = [c for c in cols if c not in idlike and c not in ignore]
    if keep and (idlike or ignore):
        near = defaultdict(list)
        for i, r in enumerate(rows, start=2):
            near[tuple(" ".join((r.get(c) or "").split()).lower() for c in keep)].append(i)
        nr = [v for v in near.values() if len(v) > 1]
        exact_of = {i: k for k, v in exact.items() for i in v}
        nr_only = [v for v in nr if len({exact_of[i] for i in v}) > 1]
        extra_near = sum(len(v) - 1 for v in nr) - sum(len(v) - 1 for v in ex)
        if extra_near > 0:
            flags.append(("(rows)", f"duplicates: {extra_near} more rows match another row once "
                          f"{', '.join(idlike + sorted(ignore))} are dropped and case and spacing are normalized; "
                          "e.g. lines " + "; ".join(",".join(map(str, v[:4])) for v in nr_only[:a.examples])))

    items = [c.strip() for c in a.items.split(",")] if a.items else []
    auto = False
    if not items:
        scales = defaultdict(list)
        for c in check_cols:
            if roles[c] in ("boolean", "id", "datetime", "text", "constant", "empty"):
                continue
            vs = [gemcore.to_number(r.get(c)) for r in rows if not gemcore.is_blank(r.get(c))]
            if not vs or any(v is None or v != int(v) or not 0 <= v <= 10 for v in vs):
                continue
            d = set(vs)
            if 3 <= len(d) <= 11:
                scales[(min(d), max(d))].append(c)
        groups = [g for g in scales.values() if len(g) >= 4]
        if groups:
            items = max(groups, key=len)
            auto = True
    if len(items) >= 4:
        answered = [(i, r) for i, r in enumerate(rows, start=2) if all((r.get(c) or "").strip() for c in items)]
        same = [i for i, r in answered if len({r[c].strip() for c in items}) == 1]
        if answered:
            share = len(same) / len(answered)
            line = (f"straight: {len(same)} of {len(answered)} complete responses ({share * 100:.1f}%) give the same "
                    f"answer to all {len(items)} items ({', '.join(items)}"
                    f"{'; auto-detected, same 0-10 scale' if auto else ''})")
            if same:
                line += "; e.g. lines " + ",".join(map(str, same[:a.examples]))
            (flags if share > 0.05 else notes).append(("(rows)", line))
    elif not a.items:
        skipped.add("(rows)", "straight", "no 4+ non-boolean columns on the same 0-10 scale; pass --items for a survey")

    print(f"# Synthetic scan: {a.csv}\n")
    print(f"{gemcore.fmt_count(n)} rows, {len(cols)} columns. Checked {len(check_cols)} columns.")
    print("Roles: " + ", ".join(f"{c} ({roles[c]})" for c in check_cols) + ".")
    if overrides:
        print("Overridden with --roles: " + ", ".join(f"{c}={r}" for c, r in overrides.items()) + ".")
    if ignore:
        print(f"Ignored: {', '.join(sorted(ignore))}.")
    print(f"Time axis for the zero check: {period_col or 'none found'}."
          + (f" Entity for the repeated-value check: {entity} ({how})." if entity else ""))
    print("\n## Worth asking about\n")
    print("\n".join(f"- **{c}**: {m}" for c, m in flags) if flags else "- Nothing crossed a threshold.")
    print("\n## Checked, below threshold or not applicable\n")
    print("\n".join(f"- **{c}**: {m}" for c, m in notes) if notes else "- None.")
    if skipped:
        print()
        print(skipped.render())


if __name__ == "__main__":
    main()
