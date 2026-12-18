#!/usr/bin/env python3
"""Audit a CSV for data quality problems and rank them by severity. Changes nothing.

Standard library only.

    python3 -I inclusions.py data.csv
    python3 -I inclusions.py data.csv --key order_id --date order_date
    python3 -I inclusions.py orders.csv --ref customers.csv --ref-key customer_id=id
    python3 -I inclusions.py data.csv --nonneg qty --pct margin --today 2026-12-18

Checks: blanks and placeholder blanks ("NA", "null", "-") by column and by month,
exact duplicate rows, duplicate keys, negative values where they can't be,
percentages out of range, future and pre-1900 dates, mixed types and date
formats in one column, mixed unit suffixes and scale jumps (cents mixed with
dollars), encoding junk, stray whitespace, case and spelling variants of one
category ("NY", "ny ", "New York"), and keys that don't match a second file.
"""

import argparse
import csv
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime

BLANK = {""}
PLACEHOLDER = {"na", "n/a", "null", "none", "nan", "-", "--", "?", "unknown", "#n/a", "nil", "missing", "tbd"}
DATE_FORMATS = ["%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%m/%d/%y",
                "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M"]
NONNEG_NAME = re.compile(r"(_|^)(count|qty|quantity|units|price|amount|revenue|cost|age|weight|height|duration|n|num|total)(_|$)", re.I)
PCT_NAME = re.compile(r"(_|^)(pct|percent|percentage|share|rate)(_|$)", re.I)
AGE_NAME = re.compile(r"(_|^)age(_|$)", re.I)
MOJIBAKE = re.compile(r"Ã[\x80-\xbf]|â€|Â[\xa0-\xbf]|�|[\x00-\x08\x0b\x0c\x0e-\x1f]")
UNIT_SUFFIX = re.compile(r"^\s*[-+]?[\d.,]+\s*([a-zA-Z%$]+)\s*$|^\s*([$€£])\s*[\d.,]+\s*$")
SEV_ORDER = {"high": 0, "medium": 1, "low": 2}


def is_blank(v):
    return v.strip() == ""


def is_placeholder(v):
    return v.strip().lower() in PLACEHOLDER


def is_missing(v):
    return is_blank(v) or is_placeholder(v)


def to_num(v):
    s = v.strip().replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def date_fmt(v):
    for f in DATE_FORMATS:
        try:
            datetime.strptime(v.strip(), f)
            return f
        except ValueError:
            pass
    return None


def parse_date(v):
    f = date_fmt(v)
    return datetime.strptime(v.strip(), f).date() if f else None


def norm(v):
    s = unicodedata.normalize("NFKC", v).casefold()
    s = re.sub(r"[^\w\s]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def initials(v):
    words = [w for w in re.split(r"\s+", v.strip()) if w]
    return "".join(w[0] for w in words).upper() if len(words) >= 2 else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--key", action="append", default=[], help="column(s) that should be unique together; repeat for a compound key")
    ap.add_argument("--date", help="date column for the by-month blanks check (default: first date column found)")
    ap.add_argument("--today", help="YYYY-MM-DD; dates after this are flagged as future (default: today)")
    ap.add_argument("--nonneg", action="append", default=[], help="column that can't be negative (adds to name-based guesses)")
    ap.add_argument("--pct", action="append", default=[], help="column that's a percentage (adds to name-based guesses)")
    ap.add_argument("--ref", help="second CSV that keys here should exist in")
    ap.add_argument("--ref-key", help="local_col=ref_col for --ref")
    ap.add_argument("--max-categories", type=int, default=200, help="variant check only runs on text columns with at most this many distinct values")
    ap.add_argument("--examples", type=int, default=3)
    a = ap.parse_args()
    today = datetime.strptime(a.today, "%Y-%m-%d").date() if a.today else date.today()

    with open(a.csv, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        cols = reader.fieldnames or []
    if not rows:
        sys.exit("No rows.")
    for c in a.key + a.nonneg + a.pct + ([a.date] if a.date else []):
        if c not in cols:
            sys.exit(f"Column not found: {c}. Columns: {', '.join(cols)}")
    n = len(rows)
    issues = []  # (severity, check, column, count, examples, treatment)

    def add(sev, check, col, count, examples, treatment):
        if count:
            uniq = list(dict.fromkeys(examples))
            ex = ", ".join(repr(e)[:40] for e in uniq[: a.examples])
            issues.append((sev, check, col, count, ex, treatment))

    ragged = [i + 2 for i, r in enumerate(rows) if None in r or any(v is None for v in r.values())]
    add("high", "Ragged rows (wrong number of fields)", "(row)", len(ragged), [f"line {x}" for x in ragged],
        "Check the export for unquoted commas or line breaks inside fields.")
    for r in rows:
        r.pop(None, None)
        for c in cols:
            if r.get(c) is None:
                r[c] = ""

    # Column typing
    kind, fmts = {}, {}
    for c in cols:
        vals = [r[c] for r in rows if not is_missing(r[c])]
        if not vals:
            kind[c] = "empty"
            continue
        nums = sum(to_num(v) is not None for v in vals)
        dts = Counter(date_fmt(v) for v in vals)
        if nums >= 0.8 * len(vals):
            kind[c] = "number"
        elif len(vals) - dts.get(None, 0) >= 0.8 * len(vals):
            kind[c] = "date"
            fmts[c] = dts
        else:
            kind[c] = "text"

    # Missing
    for c in cols:
        blanks = [i for i, r in enumerate(rows) if is_blank(r[c])]
        ph = [r[c] for r in rows if is_placeholder(r[c])]
        if kind[c] == "empty":
            add("medium", "Column entirely blank", c, n, [], "Confirm the column was meant to be exported.")
            continue
        add("low", f"Blank ({len(blanks) / n:.0%} of rows)", c, len(blanks), [f"line {i + 2}" for i in blanks],
            "Leave blank. Decide per analysis whether to exclude, and say so.")
        add("medium", "Placeholder text standing in for blank", c, len(ph), sorted(set(ph)),
            "Treat as blank, and list it as a treatment.")

    # Missing by month
    dcol = a.date or next((c for c in cols if kind[c] == "date"), None)
    if dcol:
        by_month = defaultdict(list)
        for r in rows:
            d = parse_date(r[dcol]) if not is_missing(r[dcol]) else None
            by_month[d.strftime("%Y-%m") if d else "(no date)"].append(r)
        for c in cols:
            if c == dcol:
                continue
            total = sum(is_missing(r[c]) for r in rows)
            if not total:
                continue
            overall = total / n
            spikes = []
            for m, rs in sorted(by_month.items()):
                k = sum(is_missing(r[c]) for r in rs)
                if len(rs) >= 5 and k / len(rs) >= max(2 * overall, overall + 0.2) and k >= 3:
                    spikes.append(f"{m}: {k}/{len(rs)}")
            add("medium", f"Blanks cluster in some months (overall {overall:.0%})", c, len(spikes), spikes,
                "Find out what changed in those months before comparing across them.")

    # Duplicates
    seen = Counter(tuple(r[c] for c in cols) for r in rows)
    dup = sum(k - 1 for k in seen.values() if k > 1)
    add("high", "Exact duplicate rows", "(row)", dup,
        [" | ".join(t)[:40] for t, k in seen.items() if k > 1], "Confirm they're double-loads, then drop the extra copies as a treatment.")
    if a.key:
        ks = Counter(tuple(r[c].strip() for c in a.key) for r in rows)
        kd = {k: v for k, v in ks.items() if v > 1}
        add("high", "Duplicate key", "+".join(a.key), sum(v - 1 for v in kd.values()),
            ["/".join(k) + f" x{v}" for k, v in kd.items()], "Find out which copy is current before dropping either.")
        kb = sum(any(is_missing(r[c]) for c in a.key) for r in rows)
        add("high", "Blank key", "+".join(a.key), kb, [], "Rows without a key can't be joined or deduplicated.")

    # Impossible values
    for c in cols:
        if kind[c] == "number":
            raw = [r[c] for r in rows if not is_missing(r[c])]
            nums = [(v, to_num(v)) for v in raw]
            good = [x for _, x in nums if x is not None]
            pairs = [(v, x) for v, x in nums if x is not None]
            bad = [v for v, x in nums if x is None]
            add("medium", "Text in a numeric column", c, len(bad), sorted(set(bad)),
                "Decide per value: unit to strip, typo to fix, or blank.")
            if c in a.nonneg or NONNEG_NAME.search(c):
                neg = [v for v, x in pairs if x < 0]
                add("high", "Negative where it can't be", c, len(neg), neg, "Check for returns or reversals coded as negatives before calling it an error.")
            if AGE_NAME.search(c):
                old = [v for v, x in pairs if x > 120]
                add("high", "Age over 120", c, len(old), old, "Often a birth year or a 999 code.")
            if c in a.pct or PCT_NAME.search(c):
                pos = [x for x in good if x >= 0]
                scale = 1 if pos and sorted(pos)[int(len(pos) * 0.9)] <= 1 else 100
                out = [v for v, x in pairs if x < 0 or x > scale]
                add("high", f"Percentage outside 0 to {scale}", c, len(out), out,
                    "Check whether some rows use the other scale (0.45 vs. 45).")
            # Scale jump: a cluster at least 500x the median of the rest
            pos = sorted(x for x in good if x > 0)
            if len(pos) >= 20:
                med = pos[len(pos) // 2]
                big = [v for v, x in pairs if x > 0 and x >= 500 * med]
                if len(big) >= 3:
                    add("low", "Scale jump (values 500x the median; mixed units?)", c, len(big), big,
                        "Check whether these rows are in cents, grams, or milliseconds while the rest aren't.")
            units = Counter()
            for v in raw:
                m = UNIT_SUFFIX.match(v)
                if m:
                    units[(m.group(1) or m.group(2)).lower()] += 1
            if len(units) > 1:
                add("high", "Mixed unit suffixes", c, sum(units.values()), [f"{u} x{k}" for u, k in units.most_common()],
                    "Convert to one unit as a treatment, and record the conversion.")
        if kind[c] == "date":
            fm = fmts[c]
            if len([f for f in fm if f]) > 1:
                main_n = max(v for f, v in fm.items() if f)
                add("medium", "Mixed date formats", c, sum(v for f, v in fm.items() if f) - main_n,
                    [f"{f} x{v}" for f, v in fm.most_common() if f], "Ambiguous formats (03/04) can't be resolved by code. Ask.")
            vals = [(r[c], parse_date(r[c])) for r in rows if not is_missing(r[c])]
            fut = [v for v, d in vals if d and d > today]
            old = [v for v, d in vals if d and d.year < 1900]
            unparsed = [v for v, d in vals if d is None]
            add("high", f"Date after {today}", c, len(fut), fut, "Check for typos in the year or a default end date.")
            add("high", "Date before 1900", c, len(old), old, "Usually a default like 1900-01-01 standing in for blank.")
            add("medium", "Unreadable date", c, len(unparsed), unparsed, "Fix or blank, per value.")

    # Encoding and whitespace, every column
    for c in cols:
        junk = [r[c] for r in rows if MOJIBAKE.search(r[c])]
        add("medium", "Encoding junk", c, len(junk), junk, "Re-export as UTF-8 rather than patching characters.")
        ws = [r[c] for r in rows if r[c] != r[c].strip() or "  " in r[c] or "\xa0" in r[c]]
        add("low", "Stray whitespace", c, len(ws), ws, "Trim as a treatment.")

    # Category variants
    for c in cols:
        if kind[c] != "text":
            continue
        counts = Counter(r[c] for r in rows if not is_missing(r[c]))
        if not 1 < len(counts) <= a.max_categories:
            continue
        parent = {}

        def find(x):
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for v in counts:
            find(norm(v))
        # Abbreviations that match another value's initials join that value's group
        for v in counts:
            if re.fullmatch(r"[A-Za-z]{2,4}", v.strip()):
                for w in counts:
                    if initials(w) == v.strip().upper():
                        parent[find(norm(v))] = find(norm(w))
        groups = defaultdict(list)
        for v in counts:
            groups[find(norm(v))].append(v)
        variants = [sorted(g, key=lambda x: -counts[x]) for g in groups.values() if len(g) > 1]
        if variants:
            ex = [" / ".join(repr(x) for x in g) for g in variants]
            add("medium", "Same category spelled different ways", c, sum(len(g) for g in variants), ex,
                "Map variants to one label as a treatment; confirm abbreviations with the user.")

    # Broken references
    if a.ref:
        if not a.ref_key or "=" not in a.ref_key:
            sys.exit("--ref needs --ref-key local_col=ref_col")
        lc, rc = a.ref_key.split("=", 1)
        with open(a.ref, newline="", encoding="utf-8-sig") as f:
            refrows = list(csv.DictReader(f))
        if lc not in cols or (refrows and rc not in refrows[0]):
            sys.exit(f"Column not found for --ref-key {a.ref_key}")
        have = {r[rc].strip() for r in refrows}
        miss = [r[lc] for r in rows if not is_missing(r[lc]) and r[lc].strip() not in have]
        add("high", f"Key not found in {a.ref}", lc, len(miss), sorted(set(miss)), "Find out whether the reference file is stale or these rows are orphans.")

    issues.sort(key=lambda x: (SEV_ORDER[x[0]], -x[3]))
    print(f"# Inclusions: {a.csv}\n")
    print(f"{n} rows, {len(cols)} columns. Nothing was changed.\n")
    if not issues:
        print("No inclusions found by these checks.")
        return
    print("| Severity | Check | Column | Rows | Examples |")
    print("|---|---|---|---|---|")
    for sev, check, col, k, ex, _ in issues:
        print(f"| {sev} | {check} | {col} | {k} | {ex.replace('|', '/')} |")
    print("\n## Proposed treatments (none applied)\n")
    for i, (sev, check, col, k, ex, tr) in enumerate(issues, 1):
        print(f"{i}. {col}, {check.lower()}: {tr}")
    clean = [c for c in cols if not any(i[2] == c for i in issues)]
    if clean:
        print(f"\nNo findings in: {', '.join(clean)}")


if __name__ == "__main__":
    main()
