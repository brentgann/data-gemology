#!/usr/bin/env python3
"""Profile a CSV before any analysis: grain, keys, types, ranges, and how columns relate.

Standard library only.

    python3 -I rough.py data.csv
    python3 -I rough.py data.csv --max-pair-cols 30 --sample 3

Prints a stone card: row count, each column's type, blanks, distinct count,
range or top values, unit hints, candidate keys (single columns and two-column
combinations that are unique and never blank), hierarchies (column A
determines column B, like store -> region), and date ranges.
"""

import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from itertools import combinations

MISSING = {"", "na", "n/a", "null", "none", "nan", "-", "--", "?"}
DATE_FORMATS = [
    "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%m/%d/%y",
    "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M",
]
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


def is_missing(v):
    return v.strip().lower() in MISSING


def to_num(v):
    s = v.strip().replace(",", "")
    if s.startswith("$"):
        s = s[1:]
    if s.endswith("%"):
        s = s[:-1]
    try:
        return float(s)
    except ValueError:
        return None


def date_format(v):
    s = v.strip()
    for f in DATE_FORMATS:
        try:
            datetime.strptime(s, f)
            return f
        except ValueError:
            pass
    return None


def infer(values):
    """Return (type, details) for the non-missing values of one column."""
    vals = [v for v in values if not is_missing(v)]
    if not vals:
        return "empty", {}
    n = len(vals)
    low = Counter(v.strip().lower() for v in vals)
    if set(low) <= {"true", "false", "yes", "no", "t", "f", "y", "n"} and len(low) <= 2:
        return "boolean", {}
    nums = [to_num(v) for v in vals]
    ok = [x for x in nums if x is not None]
    if len(ok) >= 0.95 * n:
        allint = all(float(x).is_integer() for x in ok) and not any("." in v for v in vals)
        d = {"min": min(ok), "max": max(ok), "non_numeric": n - len(ok)}
        d["symbols"] = sorted({s for v in vals for s in ("$", "%") if s in v})
        return ("integer" if allint else "decimal"), d
    fmts = Counter(date_format(v) for v in vals)
    parsed = n - fmts.get(None, 0)
    if parsed >= 0.95 * n:
        dates = []
        for v in vals:
            f = date_format(v)
            if f:
                dates.append(datetime.strptime(v.strip(), f))
        return "date", {"min": min(dates), "max": max(dates), "formats": [f for f in fmts if f], "unparsed": n - parsed}
    return "text", {}


def unit_hint(name, typ, det):
    hints = []
    lname = name.lower()
    for pat, label in UNIT_NAME:
        if re.search(pat, lname):
            hints.append(label)
            break
    for s in det.get("symbols", []):
        hints.append({"$": "values carry $", "%": "values carry %"}[s])
    if typ in ("integer", "decimal") and ("percent" in hints or "rate or ratio" in hints):
        hints.append("scale looks like 0 to 1" if det["max"] <= 1 else "scale looks like 0 to 100")
    return ", ".join(hints)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--max-pair-cols", type=int, default=40, help="skip two-column key search past this many columns")
    ap.add_argument("--sample", type=int, default=3, help="top values shown for text columns")
    a = ap.parse_args()

    with open(a.csv, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        cols = reader.fieldnames or []
    if not rows:
        sys.exit("No rows.")
    n = len(rows)
    ragged = sum(1 for r in rows if None in r or any(v is None for v in r.values()))

    prof = {}
    for c in cols:
        vals = [(r.get(c) or "") for r in rows]
        typ, det = infer(vals)
        blanks = sum(is_missing(v) for v in vals)
        distinct = len({v.strip() for v in vals if not is_missing(v)})
        prof[c] = dict(type=typ, det=det, blanks=blanks, distinct=distinct, vals=vals)

    print(f"# Stone card: {a.csv}\n")
    print(f"- Rows: {n}")
    print(f"- Columns: {len(cols)}")
    if ragged:
        print(f"- Ragged rows (wrong number of fields): {ragged}")

    print("\n## Columns\n")
    print("| Column | Type | Blank | Distinct | Range or top values | Units |")
    print("|---|---|---|---|---|---|")
    for c in cols:
        p = prof[c]
        det = p["det"]
        if p["type"] in ("integer", "decimal"):
            rng = f"{det['min']:g} to {det['max']:g}"
            if det["non_numeric"]:
                rng += f" ({det['non_numeric']} non-numeric)"
        elif p["type"] == "date":
            rng = f"{det['min']:%Y-%m-%d} to {det['max']:%Y-%m-%d}"
            if len(det["formats"]) > 1:
                rng += f" ({len(det['formats'])} formats)"
        else:
            top = Counter(v.strip() for v in p["vals"] if not is_missing(v)).most_common(a.sample)
            rng = ", ".join(f"{v[:24]} ({k})" for v, k in top)
        print(f"| {c} | {p['type']} | {p['blanks']} | {p['distinct']} | {rng} | {unit_hint(c, p['type'], det)} |")

    # Candidate keys
    def unique(combo):
        seen = set()
        for r in rows:
            k = tuple((r.get(c) or "").strip() for c in combo)
            if any(is_missing(x) for x in k) or k in seen:
                return False
            seen.add(k)
        return True

    singles = [c for c in cols if prof[c]["blanks"] == 0 and prof[c]["distinct"] == n]
    pairs = []
    if len(cols) <= a.max_pair_cols:
        cands = [c for c in cols if c not in singles and prof[c]["blanks"] == 0 and prof[c]["distinct"] > 1 and prof[c]["type"] != "decimal"]
        for x, y in combinations(cands, 2):
            if prof[x]["distinct"] * prof[y]["distinct"] >= n and unique((x, y)):
                pairs.append((x, y))
    print("\n## Candidate keys\n")
    if singles:
        print("- Single columns: " + ", ".join(singles))
    if pairs:
        print("- Two-column (decimal columns left out): " + ", ".join(f"{x} + {y}" for x, y in pairs[:15]) + (f" (+{len(pairs) - 15} more)" if len(pairs) > 15 else ""))
    elif len(cols) > a.max_pair_cols:
        print(f"- Two-column search skipped: {len(cols)} columns is over --max-pair-cols.")
    if not singles and not pairs:
        print("- None found. No column or pair of columns is unique, so the grain needs three or more columns, or the file has duplicates.")

    # Hierarchies: A determines B
    print("\n## Hierarchies (A determines B)\n")
    cat = [c for c in cols if 1 < prof[c]["distinct"] < n and c not in singles and prof[c]["type"] != "decimal"]
    found = []
    for x in cat:
        for y in cat:
            if x == y or prof[x]["distinct"] <= prof[y]["distinct"]:
                continue
            m = {}
            ok = True
            for r in rows:
                kx, ky = (r.get(x) or "").strip(), (r.get(y) or "").strip()
                if is_missing(kx) or is_missing(ky):
                    continue
                if m.setdefault(kx, ky) != ky:
                    ok = False
                    break
            if ok:
                found.append((x, y))
    # Drop implied links: if x->z and z->y, x->y is redundant.
    direct = [(x, y) for x, y in found if not any((x, z) in found and (z, y) in found for z in cat)]
    if direct:
        for x, y in direct:
            print(f"- {x} -> {y} ({prof[x]['distinct']} {x} values roll up to {prof[y]['distinct']} {y} values)")
    else:
        print("- None found.")

    dates = [c for c in cols if prof[c]["type"] == "date"]
    print("\n## Dates\n")
    if dates:
        for c in dates:
            d = prof[c]["det"]
            span = (d["max"] - d["min"]).days
            print(f"- {c}: {d['min']:%Y-%m-%d} to {d['max']:%Y-%m-%d} ({span} days, {prof[c]['distinct']} distinct, formats: {', '.join(d['formats'])})")
            if any(f in ("%m/%d/%Y", "%d/%m/%Y", "%m/%d/%y") for f in d["formats"]):
                swap = {"%m/%d/%Y": "%d/%m/%Y", "%d/%m/%Y": "%m/%d/%Y", "%m/%d/%y": "%d/%m/%y"}
                vals = [v.strip() for v in prof[c]["vals"] if not is_missing(v)]
                def parses(v, f):
                    try:
                        datetime.strptime(v, f)
                        return True
                    except ValueError:
                        return False
                if all(parses(v, swap[d["formats"][0]]) for v in vals):
                    print(f"  - Ambiguous: every value also reads as day/month swapped. Confirm the order with the user.")
    else:
        print("- No date columns detected.")

    print("\n## Grain\n")
    if singles:
        print(f"- One row per {singles[0]}.")
    elif pairs:
        x, y = next(((x, y) for x, y in pairs if x in dates or y in dates), pairs[0])
        print(f"- Looks like one row per {x} per {y}. Confirm with the user.")
    else:
        print("- Unknown. Ask the user what one row represents.")


if __name__ == "__main__":
    main()
