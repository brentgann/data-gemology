#!/usr/bin/env python3
"""Profile a CSV before any analysis: grain, keys, roles, ranges, and how columns relate.

Standard library only (plus the plugin's lib/gemcore.py).

    python3 -I rough.py data.csv
    python3 -I rough.py data.csv --roles pdga=id --max-key-cols 4

Prints a stone card: row count, each column's role (id, category, datetime,
count, measure, and so on), blanks, distinct count, range or top values, unit
hints, candidate keys (single columns, then combinations of two, three, or four
columns that are unique and never blank, or the closest near-key and how many
rows collide), hierarchies (column A determines column B, like store -> region),
and date ranges.

The key search doesn't try every combination on wide files. It builds
combinations from label columns (categories, IDs, dates) with at most one
high-cardinality column, screens them on a sample, and checks the survivors on
every row. When it hits its cap, it says so.
"""

import argparse
import random
import re
import sys
from collections import Counter
from itertools import combinations
from operator import itemgetter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import gemcore  # noqa: E402

UNIT_NAME = [
    (r"(_|^)(usd|dollars?|price|revenue|amount|cost|spend)(_|$)", "currency"),
    (r"(_|^)cents?(_|$)", "currency, in cents"),
    (r"(_|^)(pct|percent|percentage)(_|$)", "percent"),
    (r"(_|^)(rate|ratio|share)(_|$)", "rate or ratio"),
    (r"(_|^)(kg|lbs?|grams?|g)(_|$)", "weight"),
    (r"(_|^)(ms|millis|seconds?|secs?|minutes?|mins?|hours?|hrs?|days?)(_|$)", "duration"),
    (r"(_|^)(km|miles?|mi|meters?|m|ft|feet)(_|$)", "distance"),
    (r"(_|^)(count|qty|quantity|units|num|n)(_|$)", "count"),
]
KEY_ROLES = {"id", "category", "datetime", "boolean"}
MEASURES = {"count", "measure", "signed", "bounded"}
_MDY = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{2,4})")
_HAS_TIME = re.compile(r"\d[T ]\d{1,2}:\d{2}")


def date_pattern(s):
    s = s.strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return "YYYY-MM-DD"
    if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", s):
        p = "ISO timestamp"
        if re.search(r"[.,]\d+", s[16:]):
            p += " with fractional seconds"
        if s.endswith("Z") or re.search(r"[+-]\d{2}:?\d{2}$", s):
            p += ", UTC/offset"
        return p
    if re.match(r"^\d{4}/\d{1,2}/\d{1,2}", s):
        return "YYYY/MM/DD"
    if _MDY.match(s):
        return "M/D/YYYY"
    return "other"


def unit_hint(name, role, vals_sample, hi):
    hints = []
    lname = name.lower()
    for pat, label in UNIT_NAME:
        if re.search(pat, lname):
            hints.append(label)
            break
    if any("$" in v for v in vals_sample):
        hints.append("values carry $")
    if any(v.strip().endswith("%") for v in vals_sample):
        hints.append("values carry %")
    if hi is not None and (role == "bounded" or "percent" in hints or "rate or ratio" in hints):
        hints.append("scale looks like 0 to 1" if hi <= 1 else "scale looks like 0 to 100")
    return ", ".join(hints)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--max-key-cols", type=int, default=4, help="largest key combination to search (default 4)")
    ap.add_argument("--max-combos", type=int, default=3000, help="cap on key combinations screened (default 3000)")
    ap.add_argument("--max-pair-cols", type=int, help=argparse.SUPPRESS)  # v1.0 flag, now a no-op
    ap.add_argument("--sample", type=int, default=3, help="top values shown for label columns")
    gemcore.add_common_args(ap)
    a = ap.parse_args()
    try:
        overrides = gemcore.parse_roles(a.roles)
    except ValueError as e:
        sys.exit(str(e))

    rows, cols, ragged = gemcore.read_csv_with_ragged(a.csv)
    if not rows:
        sys.exit("No rows.")
    for c in overrides:
        if c not in cols:
            sys.exit(f"Column not found: {c}. Columns: {', '.join(cols)}")
    n = len(rows)
    prof = gemcore.profile_columns(rows, cols)
    roles = gemcore.classify_columns(rows, cols, overrides=overrides, profiles=prof)
    vals = {c: [v.strip() for v in map(itemgetter(c), rows)] for c in cols}
    counts = {c: Counter(vals[c]) for c in cols}
    skipped = gemcore.Skipped()

    # Exact ranges and parsed dates (from distinct values, so it's cheap)
    rng = {}
    dt_info = {}
    for c in cols:
        nonblank = [(v, k) for v, k in counts[c].items() if not gemcore.is_blank(v)]
        if roles[c] == "datetime":
            parsed = [(gemcore.parse_datetime(v), v, k) for v, k in nonblank]
            ok = [(d, v, k) for d, v, k in parsed if d is not None]
            if ok:
                pats = Counter()
                for _, v, k in ok:
                    pats[date_pattern(v)] += k
                dt_info[c] = dict(min=min(d for d, _, _ in ok), max=max(d for d, _, _ in ok), pats=pats,
                                  unparsed=sum(k for d, _, k in parsed if d is None),
                                  has_time=any(_HAS_TIME.search(v) for _, v, _ in ok[:200]),
                                  raw=[v for _, v, _ in ok])
        elif roles[c] in MEASURES or roles[c] == "id" or (roles[c] == "category" and prof[c].numeric_share >= 0.95):
            nums = [gemcore.to_number(v) for v, _ in nonblank]
            nums = [x for x in nums if x is not None]
            if nums and len(nums) >= 0.95 * len(nonblank):
                rng[c] = (min(nums), max(nums), len(nonblank) - len(nums))

    print(f"# Stone card: {a.csv}\n")
    print(f"- Rows: {gemcore.fmt_count(n)}")
    print(f"- Columns: {len(cols)}")
    if ragged:
        print(f"- Ragged rows (wrong number of fields): {gemcore.fmt_count(ragged)}")
    print("- Roles are guesses from names and values. Fix one with --roles col=role"
          + (f" (set here: {', '.join(f'{k}={v}' for k, v in overrides.items())})" if overrides else "") + ".")

    print("\n## Columns\n")
    print("| Column | Role | Blank | Distinct | Range or top values | Units |")
    print("|---|---|---|---|---|---|")
    for c in cols:
        p = prof[c]
        role = roles[c]
        hi = None
        if c in dt_info:
            d = dt_info[c]
            fmt = "%Y-%m-%d %H:%M" if d["has_time"] else "%Y-%m-%d"
            r = f"{d['min']:{fmt}} to {d['max']:{fmt}}"
            if len(d["pats"]) > 1:
                r += f" ({len(d['pats'])} formats)"
        elif c in rng and role != "category":
            lo, hi, bad = rng[c]
            r = f"{gemcore.fmt_value(lo, role)} to {gemcore.fmt_value(hi, role)}"
            if bad:
                r += f" ({gemcore.fmt_count(bad)} non-numeric)"
        else:
            top = Counter({v: k for v, k in counts[c].items() if not gemcore.is_blank(v)}).most_common(a.sample)
            r = ", ".join(f"{v[:24]} ({gemcore.fmt_count(k)})" for v, k in top)
        sample_vals = [v for v, _ in p.top]
        print(f"| {c} | {role} | {gemcore.fmt_count(p.n_blank)} | {gemcore.fmt_count(p.distinct)} | "
              f"{r.replace('|', '/')} | {unit_hint(c, role, sample_vals, hi)} |")

    # ------------------------------------------------------------------ keys
    full_cols = {c: vals[c] for c in cols}

    def collisions(combo, idx=None):
        if idx is None:
            keys = zip(*(full_cols[c] for c in combo))
            total = n
        else:
            keys = (tuple(full_cols[c][i] for c in combo) for i in idx)
            total = len(idx)
        return total - len(set(keys))

    singles = [c for c in cols if prof[c].n_blank == 0 and prof[c].distinct == n]
    eligible = [c for c in cols if c not in singles and roles[c] in KEY_ROLES
                and prof[c].distinct > 1 and prof[c].n_blank <= 0.01 * n]
    low = [c for c in eligible if prof[c].distinct_ratio <= 0.5]
    # A column that's over 90% distinct makes any combination look unique, so it says nothing about the grain.
    high = [c for c in eligible if 0.5 < prof[c].distinct_ratio <= 0.9]
    near_unique = [c for c in eligible if prof[c].distinct_ratio > 0.9]

    def pref(c):
        if roles[c] == "boolean":
            return 2
        if roles[c] == "datetime" and dt_info.get(c, {}).get("has_time"):
            return 1
        return 0

    # Prefer label-like columns (IDs, categories, plain dates) over timestamps and booleans, then more distinct values.
    low.sort(key=lambda c: (pref(c), -prof[c].distinct))
    high.sort(key=lambda c: -prof[c].distinct)
    low_cap, high_cap = 16, 6
    if len(low) > low_cap:
        skipped.add(", ".join(low[low_cap:]), "key search", f"more than {low_cap} label columns; searched the first {low_cap}")
        low = low[:low_cap]
    if len(high) > high_cap:
        skipped.add(", ".join(high[high_cap:]), "key search", f"more than {high_cap} high-cardinality columns; searched the first {high_cap}")
        high = high[:high_cap]

    rnd = random.Random(a.seed)
    sample_idx = sorted(rnd.sample(range(n), min(n, 4000)))
    keys_found = []
    screened = []  # (sample_collisions, size, combo)
    tried = 0
    capped = False

    def gen(size):
        # every combination of `size` label columns, plus combinations with exactly one high-cardinality column
        for combo in combinations(low, size):
            yield combo
        for h in high:
            for rest in combinations(low, size - 1):
                yield rest + (h,)

    for size in range(2, max(2, a.max_key_cols) + 1):
        found_this_size = []
        for combo in gen(size):
            if any(set(k) <= set(combo) for k in keys_found):
                continue
            prod = 1
            for c in combo:
                prod *= prof[c].distinct
            if prod < n:
                continue
            if tried >= a.max_combos:
                capped = True
                break
            tried += 1
            sc = collisions(combo, sample_idx)
            screened.append((sc, size, combo))
            if sc == 0 and prof_blank_free(combo, prof) and collisions(combo) == 0:
                found_this_size.append(combo)
        keys_found += found_this_size
        if keys_found or capped:
            break

    print("\n## Candidate keys\n")
    if singles:
        print("- Single columns: " + ", ".join(singles))
    if keys_found:
        size = len(keys_found[0])
        shown = keys_found[:15]
        print(f"- {size}-column (measures left out): " + ", ".join(" + ".join(k) for k in shown)
              + (f" (+{len(keys_found) - 15} more)" if len(keys_found) > 15 else ""))
    near = []
    if not singles and not keys_found and screened:
        screened.sort(key=lambda t: (t[0], t[1]))
        for sc, size, combo in screened[:60]:
            near.append((collisions(combo), size, combo))
        best_k = min(t[0] for t in near)
        # Within a small margin of the fewest collisions, prefer fewer columns, then plainer (lower-cardinality) ones.
        near = [t for t in near if t[0] <= max(best_k * 1.5, best_k + 2)]
        near.sort(key=lambda t: (t[1], t[0], sum(prof[c].distinct for c in t[2])))
        near = [t for t in near if t[0] <= 0.05 * n][:3]
        print(f"- No exact key in {gemcore.fmt_count(tried)} combinations of up to {a.max_key_cols} columns.")
        if not near:
            print(f"- Nothing close either: the best combination still repeats on {gemcore.fmt_count(best_k)} rows "
                  f"({best_k / n:.0%}). Ask the user what one row represents.")
        for k, size, combo in near:
            print(f"- Near-key: {' + '.join(combo)}. {gemcore.fmt_count(k)} of {gemcore.fmt_count(n)} rows "
                  f"({k / n:.2%}) repeat a value already seen. Either the grain needs another column, or those rows are duplicates.")
    for c in near_unique:
        if roles[c] == "id" and re.search(r"(^|_)(id|key|code|number|no|num)$|Id$|ID$", c):
            k = n - prof[c].distinct - prof[c].n_blank
            print(f"- Almost unique: {c} ({gemcore.fmt_count(k)} repeats, {gemcore.fmt_count(prof[c].n_blank)} blank). "
                  f"It may be the key with duplicates in it.")
    if not singles and not keys_found and not near:
        if eligible:
            print(f"- None found. No combination of up to {a.max_key_cols} label columns has enough distinct values "
                  f"to be unique on {gemcore.fmt_count(n)} rows. The grain needs more columns, or the file has duplicates.")
        else:
            print("- None found. No single column is unique, and there are no label columns to combine.")
    if capped:
        print(f"- The search stopped at --max-combos {a.max_combos}, so larger or later combinations weren't tried.")

    # ------------------------------------------------------------------ hierarchies
    print("\n## Hierarchies (A determines B)\n")
    def parent_ok(c):
        p = prof[c]
        if c in singles or p.distinct < 2 or roles[c] in MEASURES or roles[c] in ("text", "empty", "constant"):
            return False
        if p.distinct > 0.3 * p.n_nonblank:  # near-unique columns determine everything by accident
            return False
        if roles[c] == "datetime" and dt_info.get(c, {}).get("has_time"):
            return False  # a timestamp determining a label is almost always coincidence
        return True

    parents = [c for c in cols if parent_ok(c)]
    children = [c for c in cols if c not in singles and prof[c].distinct >= 2 and roles[c] not in ("text", "empty", "constant")]
    child_p = {}
    for y in children:
        nb = prof[y].n_nonblank
        child_p[y] = [k / nb for v, k in counts[y].items() if not gemcore.is_blank(v)] if nb else []
    found = []
    for x in parents:
        xv = full_cols[x]
        xc = counts[x]
        repeated = sum(k for v, k in xc.items() if k >= 2 and not gemcore.is_blank(v))
        if repeated < 0.5 * prof[x].n_nonblank:
            continue  # most parent values appear once, so the mapping can't be tested
        for y in children:
            if x == y or prof[x].distinct <= prof[y].distinct:
                continue
            m = {}
            ok = True
            for kx, ky in zip(xv, full_cols[y]):
                if not kx or not ky or gemcore.is_blank(kx) or gemcore.is_blank(ky):
                    continue
                if m.setdefault(kx, ky) != ky:
                    ok = False
                    break
            if ok and m:
                # Margin: a lopsided child (97% one value) makes groups look pure by luck.
                # Expected pure groups under chance must be well under the number of groups.
                sizes = Counter(k for v, k in xc.items() if not gemcore.is_blank(v))
                ps = child_p[y]
                expected = sum(g * sum(p ** s for p in ps) for s, g in sizes.items())
                if expected <= 0.5 * sum(sizes.values()):
                    found.append((x, y))
    fs = set(found)
    direct = [(x, y) for x, y in found if not any((x, z) in fs and (z, y) in fs for z in cols)]
    if direct:
        for x, y in direct:
            print(f"- {x} -> {y} ({gemcore.fmt_count(prof[x].distinct)} {x} values roll up to "
                  f"{gemcore.fmt_count(prof[y].distinct)} {y} values)")
    else:
        print("- None found.")
    print("- Tried as A: label columns with at most 30% as many distinct values as rows. Kept only when the link "
          "holds on every row and would be unlikely by chance, so near-unique columns and lopsided labels "
          "don't show up as false links.")

    # ------------------------------------------------------------------ dates
    print("\n## Dates\n")
    if dt_info:
        for c, d in dt_info.items():
            span = (d["max"] - d["min"]).days
            fmt = "%Y-%m-%d %H:%M" if d["has_time"] else "%Y-%m-%d"
            pats = ", ".join(f"{p} ({gemcore.fmt_count(k)})" for p, k in d["pats"].most_common())
            print(f"- {c}: {d['min']:{fmt}} to {d['max']:{fmt}} ({gemcore.fmt_count(span)} days, "
                  f"{gemcore.fmt_count(prof[c].distinct)} distinct, formats: {pats})")
            if any(":" in v and ("Z" in v or "+" in v[10:]) for v in d["raw"][:50]):
                print("  - Timestamps carry a UTC marker or offset. They were read as UTC; local dates may differ by a day.")
            if d["unparsed"]:
                print(f"  - {gemcore.fmt_count(d['unparsed'])} values didn't read as dates.")
            mdy = [m for m in (_MDY.match(v) for v in d["raw"]) if m]
            if mdy and all(int(m.group(1)) <= 12 and int(m.group(2)) <= 12 for m in mdy):
                print("  - Ambiguous: every value also reads as day/month swapped. Confirm the order with the user.")
    else:
        print("- No date columns detected.")

    print("\n## Grain\n")
    dates = set(dt_info)
    if singles:
        idlike = re.compile(r"(^|_)(id|key|code|number|no|num)$|Id$|ID$", re.I)
        best = sorted(singles, key=lambda c: (not idlike.search(c), roles[c] != "id", prof[c].mean_len))[0]
        print(f"- One row per {best}.")
    elif keys_found:
        k = next((k for k in keys_found if any(c in dates for c in k)), keys_found[0])
        print(f"- Looks like one row per {' per '.join(k)}. Confirm with the user.")
    elif near:
        k = near[0][2]
        print(f"- Probably one row per {' per '.join(k)}, with {gemcore.fmt_count(near[0][0])} rows that break it. "
              f"Ask the user what one row represents, and hand the repeats to look-for-inclusions.")
    else:
        print("- Unknown. Ask the user what one row represents.")

    if skipped:
        print()
        print(skipped.render())


def prof_blank_free(combo, prof):
    return all(prof[c].n_blank == 0 for c in combo)


if __name__ == "__main__":
    main()
