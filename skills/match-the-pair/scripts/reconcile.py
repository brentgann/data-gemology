#!/usr/bin/env python3
"""Reconcile two CSVs that should agree, and bridge the gap between their totals.

Standard library only. Matches rows on one or more key columns, compares one or
more value columns, and sorts every key into: only in left, only in right,
matched with a difference, or matched exactly. For each value column it builds a
bridge from the left total to the right total that accounts for the whole gap.

    python3 reconcile.py billing.csv warehouse.csv --key invoice_id --value amount
    python3 reconcile.py a.csv b.csv --key account --key month --value revenue --value units \
        --tolerance 0.01 --left-name billing --right-name warehouse --out recon/
    python3 reconcile.py a.csv b.csv --key id --value amount --normalize-keys case,space,zeros

Use --right-key/--right-value when the right file names the columns differently
(same order as --key/--value). Key normalization only happens with
--normalize-keys; without it the script reports how many unmatched keys would
match if you opted in. Duplicate keys within a file are summed and reported.
Blank or unreadable values stay blank: they're counted, not treated as zero.
"""

import argparse
import csv
import os
import re
import sys
from decimal import Decimal, InvalidOperation

NORMALIZERS = {
    "case": lambda s: s.lower(),
    "space": lambda s: re.sub(r"\s+", " ", s.strip()),
    "zeros": lambda s: (s.lstrip("0") or "0") if s.isdigit() else s,
}


def parse_value(raw):
    if raw is None:
        return None
    v = raw.strip().replace(",", "").replace("$", "")
    if v.startswith("(") and v.endswith(")"):
        v = "-" + v[1:-1]
    if v == "":
        return None
    try:
        return Decimal(v)
    except InvalidOperation:
        return None


def normalize(key, modes):
    return tuple(_norm_part(p, modes) for p in key)


def _norm_part(p, modes):
    for m in ("space", "case", "zeros"):
        if m in modes:
            p = NORMALIZERS[m](p)
    return p


def load(path, keys, values, modes):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames or []
        missing = [c for c in keys + values if c not in cols]
        if missing:
            sys.exit(f"{path}: column(s) not found: {', '.join(missing)}. Columns: {', '.join(cols)}")
        rows = list(reader)
    data = {}  # key -> {"vals": [Decimal|None], "count": n, "raw": set}
    blanks = [0] * len(values)
    for r in rows:
        raw = tuple(r[k] for k in keys)
        key = normalize(raw, modes) if modes else raw
        entry = data.setdefault(key, {"vals": [None] * len(values), "count": 0, "raw": set()})
        entry["count"] += 1
        entry["raw"].add(raw)
        for i, c in enumerate(values):
            v = parse_value(r[c])
            if v is None:
                blanks[i] += 1
                continue
            entry["vals"][i] = v if entry["vals"][i] is None else entry["vals"][i] + v
    return data, len(rows), blanks


def fmt(d):
    if d is None:
        return "(blank)"
    return f"{d:,.2f}" if d.as_tuple().exponent >= -2 else f"{d:,}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("left")
    ap.add_argument("right")
    ap.add_argument("--key", action="append", required=True)
    ap.add_argument("--value", action="append", required=True)
    ap.add_argument("--right-key", action="append")
    ap.add_argument("--right-value", action="append")
    ap.add_argument("--tolerance", type=Decimal, default=Decimal("0"),
                    help="absolute difference treated as a match (default 0)")
    ap.add_argument("--normalize-keys", default="", help="comma list of: case, space, zeros")
    ap.add_argument("--left-name", default="left")
    ap.add_argument("--right-name", default="right")
    ap.add_argument("--out", help="directory for only_left.csv, only_right.csv, differences.csv")
    ap.add_argument("--show", type=int, default=10, help="rows to print per category (default 10)")
    a = ap.parse_args()

    modes = {m.strip() for m in a.normalize_keys.split(",") if m.strip()}
    bad = modes - set(NORMALIZERS)
    if bad:
        sys.exit(f"Unknown --normalize-keys mode(s): {', '.join(sorted(bad))}")
    rkeys = a.right_key or a.key
    rvals = a.right_value or a.value
    if len(rkeys) != len(a.key) or len(rvals) != len(a.value):
        sys.exit("--right-key/--right-value must line up one-to-one with --key/--value.")

    L, ln, lblank = load(a.left, a.key, a.value, modes)
    R, rn, rblank = load(a.right, rkeys, rvals, modes)
    A, B = a.left_name, a.right_name

    print(f"{A}: {ln} rows, {len(L)} distinct keys. {B}: {rn} rows, {len(R)} distinct keys.")
    print(f"Key: {', '.join(a.key)}" + (f" (right: {', '.join(rkeys)})" if rkeys != a.key else ""))
    print(f"Tolerance: {a.tolerance}")
    if modes:
        print(f"Key normalization ON: {', '.join(sorted(modes))}")
        for name, d in ((A, L), (B, R)):
            merged = sum(1 for e in d.values() if len(e["raw"]) > 1)
            if merged:
                print(f"  {name}: {merged} normalized keys combine more than one raw key (values summed).")
    else:
        print("Key normalization OFF (exact match).")
    for name, d in ((A, L), (B, R)):
        dups = [(k, e["count"]) for k, e in d.items() if e["count"] > 1]
        if dups:
            print(f"  {name}: {len(dups)} keys appear more than once; their values are summed. "
                  f"First: {dups[0][0]} x{dups[0][1]}")
    for i, c in enumerate(a.value):
        if lblank[i] or rblank[i]:
            print(f"  Blank or unreadable '{c}': {lblank[i]} in {A}, {rblank[i]} in {B}. Left blank, not zero.")

    only_l = sorted(k for k in L if k not in R)
    only_r = sorted(k for k in R if k not in L)
    both = sorted(k for k in L if k in R)

    if not modes and (only_l or only_r):
        all_modes = set(NORMALIZERS)
        nl = {normalize(k, all_modes) for k in only_l}
        would = sum(1 for k in only_r if normalize(k, all_modes) in nl)
        if would:
            print(f"  Hint: {would} unmatched {B} keys would match an unmatched {A} key with "
                  f"--normalize-keys case,space,zeros. Not applied.")

    exact, diffs = [], []
    for k in both:
        lv, rv = L[k]["vals"], R[k]["vals"]
        over = False
        for i in range(len(a.value)):
            if lv[i] is None or rv[i] is None:
                if lv[i] is not rv[i]:
                    over = True
            elif abs(rv[i] - lv[i]) > a.tolerance:
                over = True
        (diffs if over else exact).append(k)

    print(f"\nKEYS: {len(exact)} matched exactly (within tolerance), {len(diffs)} matched with a difference, "
          f"{len(only_l)} only in {A}, {len(only_r)} only in {B}.")

    remainders = []
    for i, c in enumerate(a.value):
        tl = sum((e["vals"][i] for e in L.values() if e["vals"][i] is not None), Decimal(0))
        tr = sum((e["vals"][i] for e in R.values() if e["vals"][i] is not None), Decimal(0))
        missing = sum((L[k]["vals"][i] for k in only_l if L[k]["vals"][i] is not None), Decimal(0))
        extra = sum((R[k]["vals"][i] for k in only_r if R[k]["vals"][i] is not None), Decimal(0))
        within = over_tol = blank_l = blank_r = Decimal(0)
        for k in both:
            lv, rv = L[k]["vals"][i], R[k]["vals"][i]
            if lv is None and rv is None:
                continue
            if lv is None:
                blank_l += rv
            elif rv is None:
                blank_r -= lv
            elif abs(rv - lv) > a.tolerance:
                over_tol += rv - lv
            else:
                within += rv - lv
        expected = tl - missing + extra + over_tol + within + blank_l + blank_r
        rem = tr - expected
        remainders.append(rem)
        w = max(len(A), len(B)) + 30
        print(f"\nBRIDGE for '{c}'" + (f" (right: '{rvals[i]}')" if rvals[i] != c else "") + ":")
        lines = [
            (f"{A} total", tl),
            (f"- rows only in {A} ({len(only_l)} {'key' if len(only_l) == 1 else 'keys'})", -missing),
            (f"+ rows only in {B} ({len(only_r)} {'key' if len(only_r) == 1 else 'keys'})", extra),
            ("+ differences over tolerance", over_tol),
            ("+ differences within tolerance", within),
            (f"+ blank in {A}, value in {B}", blank_l),
            (f"- value in {A}, blank in {B}", blank_r),
            ("+ unexplained remainder", rem),
            (f"= {B} total", tr),
        ]
        for label, v in lines:
            print(f"  {label:<{w}} {fmt(v):>18}")
        print("  Bridge closes." if rem == 0 else "  WARNING: bridge does not close. Check the remainder before reporting.")

    def show(title, keys, render):
        if not keys:
            return
        print(f"\n{title} (showing {min(len(keys), a.show)} of {len(keys)}):")
        for k in keys[: a.show]:
            print("  " + render(k))

    kstr = lambda k: " | ".join(k)
    vstr = lambda vals: ", ".join(f"{c}={fmt(v)}" for c, v in zip(a.value, vals))
    show(f"ONLY IN {A}", only_l, lambda k: f"{kstr(k)}: {vstr(L[k]['vals'])}")
    show(f"ONLY IN {B}", only_r, lambda k: f"{kstr(k)}: {vstr(R[k]['vals'])}")
    show("MATCHED WITH A DIFFERENCE", diffs,
         lambda k: f"{kstr(k)}: {A} {vstr(L[k]['vals'])} vs {B} {vstr(R[k]['vals'])}")

    if a.out:
        os.makedirs(a.out, exist_ok=True)
        hdr = list(a.key)
        with open(os.path.join(a.out, "only_left.csv"), "w", newline="") as f:
            w = csv.writer(f); w.writerow(hdr + a.value)
            for k in only_l: w.writerow(list(k) + [L[k]["vals"][i] if L[k]["vals"][i] is not None else "" for i in range(len(a.value))])
        with open(os.path.join(a.out, "only_right.csv"), "w", newline="") as f:
            w = csv.writer(f); w.writerow(hdr + a.value)
            for k in only_r: w.writerow(list(k) + [R[k]["vals"][i] if R[k]["vals"][i] is not None else "" for i in range(len(a.value))])
        with open(os.path.join(a.out, "differences.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(hdr + [f"{c}_{s}" for c in a.value for s in (A, B, "diff")])
            for k in diffs:
                row = list(k)
                for i in range(len(a.value)):
                    lv, rv = L[k]["vals"][i], R[k]["vals"][i]
                    row += ["" if lv is None else lv, "" if rv is None else rv,
                            "" if lv is None or rv is None else rv - lv]
                w.writerow(row)
        print(f"\nWrote only_left.csv, only_right.csv, differences.csv to {a.out}")

    sys.exit(1 if any(r != 0 for r in remainders) else 0)


if __name__ == "__main__":
    main()
