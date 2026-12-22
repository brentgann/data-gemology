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
    python3 reconcile.py model_a.csv model_b.csv --key term --value coef --no-sum coef

Bridges only make sense for additive columns: amounts, counts, units. Rates,
ratings, averages, and coefficients don't add up to a meaningful total. Pass
those with --no-sum: they're compared key by key against the tolerance and
reported, but kept out of the bridge. If a --value column looks non-additive
(a bounded role, or a name like rate, pct, rating, coef, avg, or ssa) and isn't
in --no-sum, the script warns. Declare it additive with --roles col=measure to
silence the warning.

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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import gemcore  # noqa: E402

NON_ADDITIVE_WORDS = {
    "rate", "rates", "pct", "percent", "percentage", "share", "ratio", "coef", "coefficient", "coeff",
    "rating", "ratings", "ssa", "avg", "average", "mean", "median", "prob", "probability", "r2",
    "rsquared", "index", "elo", "score_avg", "per", "margin_pct", "price", "unit_price",
}
ADDITIVE_ROLES = {"count", "measure", "signed"}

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


def load(path, keys, values, modes, nosum_idx=frozenset()):
    """Read one file. Summed columns add up across duplicate keys; --no-sum
    columns don't: duplicates with different values mark the key as conflicting."""
    try:
        rows, cols = gemcore.read_csv(path)
    except FileNotFoundError:
        sys.exit(f"File not found: {path}")
    missing = [c for c in keys + values if c not in cols]
    if missing:
        sys.exit(f"{path}: column(s) not found: {', '.join(missing)}. Columns: {', '.join(cols)}")
    data = {}  # key -> {"vals": [Decimal|None], "count": n, "raw": set, "seen": [set], "conflict": [bool]}
    blanks = [0] * len(values)
    for r in rows:
        raw = tuple(r[k] for k in keys)
        key = normalize(raw, modes) if modes else raw
        entry = data.setdefault(key, {"vals": [None] * len(values), "count": 0, "raw": set(),
                                      "seen": [set() for _ in values], "conflict": [False] * len(values)})
        entry["count"] += 1
        entry["raw"].add(raw)
        for i, c in enumerate(values):
            v = parse_value(r[c])
            if v is None:
                blanks[i] += 1
                continue
            if i in nosum_idx:
                entry["seen"][i].add(v)
                if len(entry["seen"][i]) > 1:
                    entry["conflict"][i] = True
                    entry["vals"][i] = None
                elif not entry["conflict"][i]:
                    entry["vals"][i] = v
            else:
                entry["vals"][i] = v if entry["vals"][i] is None else entry["vals"][i] + v
    return data, len(rows), blanks, rows, cols


def name_words(name):
    """Split a column name into lowercase words: snake_case, camelCase, and digits."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    words = [w for w in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if w]
    return set(words) | {"".join(words)}


MODEL_TERM_KEYS = {"intercept", "(intercept)", "const", "constant", "r2", "r²", "r^2", "rsquared", "r-squared"}


def model_table_hint(data):
    """A key value that only appears in model output (Intercept, R²) means every value is a coefficient."""
    for key in data:
        for part in key:
            p = part.strip().lower()
            if p in MODEL_TERM_KEYS or any(t in p.replace(" ", "") for t in ("r²", "/r2", "rsquared")):
                return part.strip()
    return None


def non_additive_reason(name, role):
    """Why a column looks like it shouldn't be summed, or None."""
    if role == "bounded":
        return "its values look like a rate or probability (role: bounded)"
    hit = sorted(name_words(name) & NON_ADDITIVE_WORDS)
    if hit:
        return f"its name says '{hit[0]}'"
    return None


def fmt(d):
    """Money-style for bridges. Never scientific notation; whole numbers print in full."""
    if d is None:
        return "(blank)"
    if d == d.to_integral_value():
        return f"{int(d):,}"
    return f"{d:,.2f}" if d.as_tuple().exponent >= -2 else format(d.normalize(), ",f")


def fmt_plain(d):
    """A compared value, as written: no thousands separators, never scientific notation."""
    if d is None:
        return "(blank)"
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("left")
    ap.add_argument("right")
    ap.add_argument("--key", help="column name; comma list or repeat", action="append", required=True)
    ap.add_argument("--value", help="column name; comma list or repeat", action="append", required=True)
    ap.add_argument("--right-key", help="column name; comma list or repeat", action="append")
    ap.add_argument("--right-value", help="column name; comma list or repeat", action="append")
    ap.add_argument("--tolerance", type=Decimal, default=Decimal("0"),
                    help="absolute difference treated as a match (default 0)")
    ap.add_argument("--normalize-keys", default="", help="comma list of: case, space, zeros")
    ap.add_argument("--left-name", default="left")
    ap.add_argument("--right-name", default="right")
    ap.add_argument("--out", help="directory for only_left.csv, only_right.csv, differences.csv")
    ap.add_argument("--show", type=int, default=10, help="rows to print per category (default 10)")
    ap.add_argument("--no-sum", action="append", default=[],
                    help="value column that isn't additive (rate, rating, average, coefficient): compared key by key "
                         "but kept out of the totals bridge. Repeatable or comma list.")
    ap.add_argument("--roles", action="append", default=[],
                    help="override column roles: col=role. Declaring a column count, measure, or signed marks it "
                         "additive and silences the non-additive warning.")
    a = ap.parse_args()
    try:
        overrides = gemcore.parse_roles(a.roles)
    except ValueError as e:
        sys.exit(str(e))

    modes = {m.strip() for m in a.normalize_keys.split(",") if m.strip()}
    bad = modes - set(NORMALIZERS)
    if bad:
        sys.exit(f"Unknown --normalize-keys mode(s): {', '.join(sorted(bad))}")
    def split_list(items):
        return [c.strip() for item in (items or []) for c in item.split(",") if c.strip()]
    a.key, a.value = split_list(a.key), split_list(a.value)
    a.right_key, a.right_value = split_list(a.right_key), split_list(a.right_value)
    if not a.key or not a.value:
        sys.exit("--key and --value each need at least one column name.")
    rkeys = a.right_key or a.key
    rvals = a.right_value or a.value
    if len(rkeys) != len(a.key) or len(rvals) != len(a.value):
        sys.exit("--right-key/--right-value must line up one-to-one with --key/--value.")

    nosum_names = [c.strip() for arg in a.no_sum for c in arg.split(",") if c.strip()]
    nosum_idx = set()
    for c in nosum_names:
        if c in a.value:
            nosum_idx.add(a.value.index(c))
        elif c in rvals:
            nosum_idx.add(rvals.index(c))
        else:
            sys.exit(f"--no-sum '{c}' isn't one of the --value columns: "
                     + ", ".join(repr(v) for v in a.value) + ".")
    nosum_idx = frozenset(nosum_idx)
    summed_idx = [i for i in range(len(a.value)) if i not in nosum_idx]

    L, ln, lblank, lrows, lcols = load(a.left, a.key, a.value, modes, nosum_idx)
    R, rn, rblank, _, _ = load(a.right, rkeys, rvals, modes, nosum_idx)
    A, B = a.left_name, a.right_name

    print(f"{A}: {ln} rows, {len(L)} distinct keys. {B}: {rn} rows, {len(R)} distinct keys.")
    print(f"Key: {', '.join(a.key)}" + (f" (right: {', '.join(rkeys)})" if rkeys != a.key else ""))
    print(f"Tolerance: {a.tolerance}")
    if nosum_idx:
        print("Not summed (compared key by key, no bridge): " + ", ".join(a.value[i] for i in sorted(nosum_idx)))

    roles = gemcore.classify_columns(lrows, [c for c in a.value if c in lcols], overrides=overrides)
    model_key = model_table_hint(L) or model_table_hint(R)
    warned = []
    for i in summed_idx:
        c = a.value[i]
        if overrides.get(c) in ADDITIVE_ROLES:
            continue
        why = non_additive_reason(c, roles.get(c))
        if not why and model_key:
            why = f"the keys look like model terms (one is '{model_key}'), so its values are coefficients or fit statistics"
        if why:
            warned.append(c)
            print(f"  WARNING: '{c}' may not be additive: {why}. Its bridge adds those values into a total "
                  f"that may mean nothing. Re-run with --no-sum {c} if it's a rate, rating, average, or "
                  f"coefficient, or with --roles {c}=measure if it really is a quantity.")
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
            what = "their summed columns are added up" if summed_idx else "nothing is summed"
            if nosum_idx:
                what += "; not-summed columns keep the value only when every copy agrees"
            print(f"  {name}: {len(dups)} {'key appears' if len(dups) == 1 else 'keys appear'} more than once ({what}). "
                  f"First: {' | '.join(dups[0][0])} x{dups[0][1]}")
        for i in sorted(nosum_idx):
            conf = sum(1 for e in d.values() if e["conflict"][i])
            if conf:
                print(f"  {name}: {conf} {'key has' if conf == 1 else 'keys have'} copies that disagree on '{a.value[i]}'. "
                      f"Not compared; listed below.")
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
            if L[k]["conflict"][i] or R[k]["conflict"][i]:
                over = True
            elif lv[i] is None or rv[i] is None:
                if lv[i] is not rv[i]:
                    over = True
            elif abs(rv[i] - lv[i]) > a.tolerance:
                over = True
        (diffs if over else exact).append(k)

    print(f"\nKEYS: {len(exact)} matched exactly (within tolerance), {len(diffs)} matched with a difference, "
          f"{len(only_l)} only in {A}, {len(only_r)} only in {B}.")

    remainders = []
    for i in summed_idx:
        c = a.value[i]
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
        if c in warned:
            print(f"  (Closing doesn't make '{c}' meaningful as a total; see the warning above.)")

    for i in sorted(nosum_idx):
        c = a.value[i]
        within = over = blank_l = blank_r = conflicts = 0
        largest = None
        for k in both:
            if L[k]["conflict"][i] or R[k]["conflict"][i]:
                conflicts += 1
                continue
            lv, rv = L[k]["vals"][i], R[k]["vals"][i]
            if lv is None and rv is None:
                continue
            if lv is None:
                blank_l += 1
            elif rv is None:
                blank_r += 1
            else:
                d = rv - lv
                if abs(d) > a.tolerance:
                    over += 1
                    if largest is None or abs(d) > abs(largest[1]):
                        largest = (k, d, lv, rv)
                else:
                    within += 1
        print(f"\nCOMPARED, NOT BRIDGED: '{c}'" + (f" (right: '{rvals[i]}')" if rvals[i] != c else "")
              + " (not additive, so no totals bridge)")
        print(f"  {len(both)} keys in both files: {within} within tolerance, {over} over tolerance.")
        if largest:
            k, d, lv, rv = largest
            print(f"  Largest difference: {' | '.join(k)}: {A} {fmt_plain(lv)} vs {B} {fmt_plain(rv)} "
                  f"(diff {fmt_plain(d)})")
        if blank_l or blank_r:
            print(f"  Blank in {A} only: {blank_l}. Blank in {B} only: {blank_r}. Left blank, not zero.")
        if conflicts:
            print(f"  {conflicts} keys not compared: duplicate copies disagree on '{c}'.")
        ol = sum(1 for k in only_l if L[k]["vals"][i] is not None)
        orr = sum(1 for k in only_r if R[k]["vals"][i] is not None)
        if ol or orr:
            print(f"  Keys with a value in one file only: {ol} only in {A}, {orr} only in {B} (see the key lists).")

    def show(title, keys, render):
        if not keys:
            return
        print(f"\n{title} (showing {min(len(keys), a.show)} of {len(keys)}):")
        for k in keys[: a.show]:
            print("  " + render(k))

    kstr = lambda k: " | ".join(gemcore.fmt_value(p) for p in k)

    def vstr(e):
        out = []
        for i, c in enumerate(a.value):
            if e["conflict"][i]:
                vals = sorted(e["seen"][i])
                out.append(f"{c}=(copies disagree: {', '.join(fmt_plain(v) for v in vals[:3])})")
            else:
                out.append(f"{c}={(fmt_plain if i in nosum_idx else fmt)(e['vals'][i])}")
        return ", ".join(out)

    show(f"ONLY IN {A}", only_l, lambda k: f"{kstr(k)}: {vstr(L[k])}")
    show(f"ONLY IN {B}", only_r, lambda k: f"{kstr(k)}: {vstr(R[k])}")
    show("MATCHED WITH A DIFFERENCE", diffs,
         lambda k: f"{kstr(k)}: {A} {vstr(L[k])} vs {B} {vstr(R[k])}")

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
    if not summed_idx:
        print("\nNo bridge: every value column is --no-sum.")

    sys.exit(1 if any(r != 0 for r in remainders) else 0)


if __name__ == "__main__":
    main()
