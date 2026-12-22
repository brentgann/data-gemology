#!/usr/bin/env python3
"""Audit a CSV for data quality problems and rank them by severity. Changes nothing.

Standard library only (plus the plugin's lib/gemcore.py).

    python3 -I inclusions.py data.csv
    python3 -I inclusions.py data.csv --key order_id --date order_date --today 2026-12-18
    python3 -I inclusions.py orders.csv --ref customers.csv --ref-key customer_id=id
    python3 -I inclusions.py data.csv --nonneg qty,price --positive length --pct margin
    python3 -I inclusions.py rounds.csv --roles pdga=id --id-pair player=pdga

Checks: blanks and placeholder blanks ("NA", "null", "-") by column, by month,
and by year (trends as well as clusters); exact duplicate rows; duplicate and
blank keys; negatives where they can't be; zeros where they can't be; far
outliers; percentages out of range; future dates (reported as scheduled rows
when they look like a schedule) and pre-1900 dates; mixed types, date formats,
and unit suffixes; scale jumps (cents mixed with dollars); encoding junk; stray
whitespace; one category spelled different ways ("DraftKings", "Draft Kings",
"draftkings"); abbreviations that match another value's initials; one name
carrying two IDs (and one ID carrying two names); keys missing from a second
file.

Every column gets a role first (id, boolean, count, bounded, signed, category,
datetime, measure, text). Numeric checks only run on measures, so IDs and years
never get scale or outlier findings. Fix a wrong guess with --roles col=role.
A check that couldn't run on a column is listed under Skipped, and that column
never appears under "No findings".
"""

import argparse
import csv
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime
from operator import itemgetter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import gemcore  # noqa: E402

PLACEHOLDER = {"na", "n/a", "null", "none", "nan", "-", "--", "?", "unknown", "#n/a", "nil", "missing", "tbd"}
NONNEG_NAME = re.compile(r"(_|^)(count|qty|quantity|units|price|amount|revenue|cost|age|weight|height|duration|n|num|total)(_|$)", re.I)
PCT_NAME = re.compile(r"(_|^)(pct|percent|percentage|share|rate)(_|$)", re.I)
AGE_NAME = re.compile(r"(_|^)age(_|$)", re.I)
YEAR_NAME = re.compile(r"^(year|season|yr)$|(_|^)(year|season)(_|$)", re.I)
STATUS_NAME = re.compile(r"complete|completed|status|played|final|finished|result|state|done", re.I)
NAME_LIKE = re.compile(r"name|player|team|customer|person|user|member|client|vendor|venue|school|club|company", re.I)
MOJIBAKE = re.compile(r"Ã[\x80-\xbf]|â€|Â[\xa0-\xbf]|�|[\x00-\x08\x0b\x0c\x0e-\x1f]")
UNIT_SUFFIX = re.compile(r"^\s*[-+]?[\d.,]+\s*([a-zA-Z%$]+)\s*$|^\s*([$€£])\s*[\d.,]+\s*$")
SEV_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}
MEASURES = {"count", "measure", "signed", "bounded"}

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_TS = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?([.,]\d+)?\s*(Z|[+-]\d{2}:?\d{2})?$")
_YMD = re.compile(r"^\d{4}/\d{1,2}/\d{1,2}")
_MDY = re.compile(r"^\d{1,2}/\d{1,2}/\d{4}")


def split_list(values):
    """Flatten repeatable, comma-separated options: ['a,b', 'c'] -> ['a', 'b', 'c']."""
    out = []
    for v in values or []:
        out.extend(x.strip() for x in v.split(",") if x.strip())
    return out


def is_placeholder(v):
    return v.strip().lower() in PLACEHOLDER


def is_missing(v):
    return v is None or v.strip() == "" or is_placeholder(v)


def date_pattern(s):
    s = s.strip()
    if _ISO_DATE.match(s):
        return "YYYY-MM-DD"
    m = _ISO_TS.match(s)
    if m:
        p = "ISO timestamp"
        if m.group(2):
            p += " with fractional seconds"
        if m.group(3):
            p += " and Z/offset" if m.group(2) else " with Z/offset"
        return p
    if _YMD.match(s):
        return "YYYY/MM/DD"
    if _MDY.match(s):
        return "M/D/YYYY"
    return "other"


def norm_key(v):
    """Case, spacing, hyphens, and punctuation don't make a different category.

    Only for values with letters. In values made of digits and separators
    ('3/10/0/0', '31/0/0/0', '7/3/-3/7') the separators carry meaning, so only
    whitespace is collapsed.
    """
    s = unicodedata.normalize("NFKC", v).casefold()
    if not any(ch.isalpha() for ch in s):
        return re.sub(r"\s+", " ", s).strip()
    return re.sub(r"[\W_]+", "", s)


def initials(v):
    words = [w for w in re.split(r"[\s\-]+", v.strip()) if w]
    return "".join(w[0] for w in words).upper() if len(words) >= 2 else None


def weighted_quantile(items, q):
    """items: sorted list of (x, k). Returns the q-quantile by weight."""
    total = sum(k for _, k in items)
    if not total:
        return None
    target = q * total
    acc = 0
    for x, k in items:
        acc += k
        if acc >= target:
            return x
    return items[-1][0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--key", action="append", default=[], help="column(s) that should be unique together: --key a,b or repeat --key")
    ap.add_argument("--date", help="date column for the by-month and by-year blank checks (default: first date column found)")
    ap.add_argument("--year", help="year or season column for the by-year blank check when there's no date column")
    ap.add_argument("--today", help="YYYY-MM-DD; dates after this are future rows (default: today)")
    ap.add_argument("--nonneg", action="append", default=[], help="columns that can't be negative (comma list or repeat); adds to name guesses")
    ap.add_argument("--positive", action="append", default=[], help="columns that can't be zero or negative, like a course length (comma list or repeat)")
    ap.add_argument("--pct", action="append", default=[], help="columns that are percentages (comma list or repeat); adds to name guesses")
    ap.add_argument("--id-pair", action="append", default=[], help="name=id pairs to check for one name with two IDs: --id-pair player=pdga")
    ap.add_argument("--ref", help="second CSV that keys here should exist in")
    ap.add_argument("--ref-key", help="local_col=ref_col for --ref")
    ap.add_argument("--min-year-rows", type=int, default=20, help="years with fewer rows are left out of the blank-trend check")
    ap.add_argument("--examples", type=int, default=3)
    gemcore.add_common_args(ap)
    a = ap.parse_args()

    try:
        today = datetime.strptime(a.today, "%Y-%m-%d").date() if a.today else date.today()
    except ValueError:
        sys.exit(f"--today must be YYYY-MM-DD, got {a.today}")
    try:
        overrides = gemcore.parse_roles(a.roles)
    except ValueError as e:
        sys.exit(str(e))

    rows, cols, ragged = gemcore.read_csv_with_ragged(a.csv)
    if not rows:
        sys.exit("No rows.")
    keys = split_list(a.key)
    nonneg = split_list(a.nonneg)
    positive = split_list(a.positive)
    pcts = split_list(a.pct)
    id_pairs = []
    for p in split_list(a.id_pair):
        if "=" not in p:
            sys.exit(f"--id-pair expects name=id, got '{p}'")
        id_pairs.append(tuple(x.strip() for x in p.split("=", 1)))
    named = keys + nonneg + positive + pcts + [c for pr in id_pairs for c in pr] + list(overrides)
    named += [c for c in (a.date, a.year) if c]
    for c in named:
        if c not in cols:
            sys.exit(f"Column not found: {c}. Columns: {', '.join(cols)}")

    n = len(rows)
    profiles = gemcore.profile_columns(rows, cols)
    roles = gemcore.classify_columns(rows, cols, overrides=overrides, profiles=profiles)
    col_vals = {c: list(map(itemgetter(c), rows)) for c in cols}
    counts = {c: Counter(col_vals[c]) for c in cols}
    missing_vals = {c: {v for v in counts[c] if is_missing(v)} for c in cols}
    skipped = gemcore.Skipped()
    notes = []
    issues = []  # (severity, check, column, count, examples, treatment)

    def add(sev, check, col, count, examples, treatment):
        if count:
            uniq = list(dict.fromkeys(str(e) for e in examples))
            ex = ", ".join(repr(e)[:48] for e in uniq[: a.examples])
            issues.append((sev, check, col, count, ex, treatment))

    if ragged:
        lines = []
        with open(a.csv, newline="", encoding="utf-8-sig") as f:
            rd = csv.reader(f)
            width = len(next(rd, []))
            for i, rec in enumerate(rd, start=2):
                if rec and len(rec) != width:
                    lines.append(f"line {i}")
                    if len(lines) >= a.examples:
                        break
        add("high", "Ragged rows (wrong number of fields)", "(row)", ragged, lines,
            "Check the export for unquoted commas or line breaks inside fields.")

    # ---------------------------------------------------------- blanks
    for c in cols:
        if roles[c] == "empty":
            add("medium", "Column entirely blank", c, n, [], "Confirm the column was meant to be exported.")
            continue
        nblank = sum(k for v, k in counts[c].items() if v.strip() == "")
        ph = {v: k for v, k in counts[c].items() if v.strip() and is_placeholder(v)}
        if nblank:
            first = [f"line {i + 2}" for i, v in enumerate(col_vals[c]) if v.strip() == ""][: a.examples]
            add("low", f"Blank ({nblank / n:.0%} of rows)", c, nblank, first,
                "Leave blank. Decide per analysis whether to exclude, and say so.")
        add("medium", "Placeholder text standing in for blank", c, sum(ph.values()), sorted(ph),
            "Treat as blank, and list it as a treatment.")

    # ---------------------------------------------------------- time axis
    date_cols = [c for c in cols if roles[c] == "datetime"]
    dcol = a.date or (date_cols[0] if date_cols else None)
    parse_cache = {}

    def pdt(v):
        if v not in parse_cache:
            parse_cache[v] = gemcore.parse_datetime(v) if v and not is_missing(v) else None
        return parse_cache[v]

    sched_cache = {}

    def scheduled(c):
        """Rows in date column c that look scheduled rather than done.

        Returns (future_idx, past_idx, signals, pending_idx). future_idx: dated
        after --today (and within 5 years). signals: what marks them, such as a
        status that's 0 on future rows and 1 on past ones, or an outcome that's
        blank on future rows and filled on past ones. pending_idx: rows dated on
        or before --today that carry a status signal's unfinished value and come
        after the last finished row, as when a file was pulled a few days before
        it's read."""
        if c in sched_cache:
            return sched_cache[c]
        vals = col_vals[c]
        fut = [i for i, v in enumerate(vals) if not is_missing(v) and pdt(v) is not None
               and pdt(v).date() > today and pdt(v).year <= today.year + 5]
        signals, pending, past = [], set(), []
        if fut:
            fset = set(fut)
            past = [i for i, v in enumerate(vals) if i not in fset and pdt(v) is not None and pdt(v).date() <= today]
        if fut and past:
            for o in cols:
                if o == c or roles[o] in ("id", "datetime", "empty", "constant"):
                    continue
                ov = col_vals[o]
                if roles[o] == "boolean" or (STATUS_NAME.search(o) and roles[o] == "category"):
                    fv = Counter(ov[i].strip().lower() for i in fut).most_common(1)[0]
                    pv = Counter(ov[i].strip().lower() for i in past).most_common(1)[0]
                    if fv[0] != pv[0] and fv[1] >= 0.9 * len(fut) and pv[1] >= 0.8 * len(past):
                        signals.append(f"{o} is {fv[0] or 'blank'} on {fv[1]} of {len(fut)} future rows "
                                       f"and {pv[0] or 'blank'} on {pv[1] / len(past):.0%} of past rows")
                        done = [pdt(vals[i]) for i in past if ov[i].strip().lower() == pv[0]]
                        if done:
                            last_done = max(done)
                            pending |= {i for i in past if pdt(vals[i]) > last_done
                                        and ov[i].strip().lower() == fv[0]}
                elif roles[o] in MEASURES:
                    mv = missing_vals[o]
                    fb = sum(ov[i] in mv for i in fut)
                    pb = sum(ov[i] in mv for i in past)
                    if fb >= 0.9 * len(fut) and pb <= 0.2 * len(past):
                        signals.append(f"{o} is blank on {fb} of {len(fut)} future rows "
                                       f"and {pb / len(past):.0%} of past rows")
        sched_cache[c] = (fut, past, signals, sorted(pending))
        return sched_cache[c]

    row_dt = None
    if dcol:
        row_dt = [pdt(v) for v in col_vals[dcol]]
        ok = sum(d is not None for d in row_dt)
        if ok < 0.5 * (n - sum(counts[dcol][v] for v in missing_vals[dcol])):
            notes.append(f"--date {dcol}: only {ok:,} of {n:,} values read as dates, so the by-month and by-year "
                         f"blank checks didn't run. Check the column's format.")
            for c in cols:
                if c != dcol and missing_vals[c]:
                    skipped.add(c, "blanks by period", f"{dcol} doesn't read as dates")
            row_dt = None
    years = None
    ycol = None
    if row_dt is not None:
        # Rows that look scheduled or not yet played aren't history: their
        # outcomes are blank because they haven't happened. The dates check
        # reports them once, so they're left out of the blanks-by-period checks
        # rather than counted again as clustered blanks.
        _, _, sig, pend = scheduled(dcol)
        drop = {i for i, d in enumerate(row_dt) if d is not None and d.date() > today} | set(pend if sig else [])
        if drop:
            row_dt = [None if i in drop else d for i, d in enumerate(row_dt)]
            notes.append(f"{len(drop):,} rows that look scheduled or not yet played ({dcol} after {today}, or after the "
                         "last finished row) are left out of the blank checks by month and by year; the dates section "
                         "reports them.")
        years = [d.year if d else None for d in row_dt]
        ycol = dcol
    else:
        ycol = a.year or next((c for c in cols if YEAR_NAME.search(c) and roles[c] in ("category", "count")), None)
        if ycol:
            years = []
            for v in col_vals[ycol]:
                x = gemcore.to_number(v)
                years.append(int(x) if x is not None and 1800 <= x <= 2200 and x == int(x) else None)

    blank_cols = [c for c in cols if missing_vals[c] and roles[c] != "empty"]
    if row_dt is not None:
        months = [d.strftime("%Y-%m") if d else None for d in row_dt]
        month_n = Counter(m for m in months if m)
        year_rows = Counter(m[:4] for m in months if m)
        for c in blank_cols:
            if c == dcol:
                continue
            mv = missing_vals[c]
            mb = Counter(m for m, v in zip(months, col_vals[c]) if m and v in mv)
            total = sum(counts[c][v] for v in mv)
            overall = total / n
            bar = max(2 * overall, overall + 0.2)
            yb = Counter()
            for m, k in mb.items():
                yb[m[:4]] += k
            # A month whose whole year is just as blank is a by-year story; the year check reports it.
            spikes = [f"{m}: {mb[m]}/{month_n[m]}" for m in sorted(mb)
                      if month_n[m] >= 5 and mb[m] >= 3 and mb[m] / month_n[m] >= bar
                      and yb[m[:4]] / year_rows[m[:4]] < bar]
            add("medium", f"Blanks cluster in some months, not whole years (overall {overall:.0%})", c, len(spikes), spikes,
                "Find out what changed in those months before comparing across them.")
    if years is not None:
        year_n = Counter(y for y in years if y is not None)
        good_years = sorted(y for y, k in year_n.items() if k >= a.min_year_rows)
        if len(good_years) >= 3:
            for c in blank_cols:
                if c == ycol:
                    continue
                mv = missing_vals[c]
                yb = Counter(y for y, v in zip(years, col_vals[c]) if y is not None and v in mv)
                shares = [(y, yb[y] / year_n[y]) for y in good_years]
                vals = [s for _, s in shares]
                lo, hi = min(vals), max(vals)
                if hi - lo < 0.2:
                    continue
                xs = [y for y, _ in shares]
                mx, my = sum(xs) / len(xs), sum(vals) / len(vals)
                sxx = sum((x - mx) ** 2 for x in xs)
                syy = sum((v - my) ** 2 for v in vals)
                r = (sum((x - mx) * (v - my) for x, v in zip(xs, vals)) / math.sqrt(sxx * syy)) if sxx and syy else 0
                first, last = shares[0], shares[-1]
                if abs(r) >= 0.8 and abs(last[1] - first[1]) >= 0.2:
                    add("medium", "Blank rate trends over the years", c, len(shares),
                        [f"{first[1]:.0%} in {first[0]} to {last[1]:.0%} in {last[0]} (r={r:.2f}, {len(shares)} years)"],
                        "Compare within years, or only across years where the column is filled; ask what changed.")
                else:
                    jumps = [f"{y0}: {s0:.0%} to {y1}: {s1:.0%}" for (y0, s0), (y1, s1) in zip(shares, shares[1:])
                             if abs(s1 - s0) >= 0.5]
                    add("medium", "Blank rate jumps between years", c, len(jumps), jumps,
                        "Find out what changed that year before comparing across it.")
        elif blank_cols:
            notes.append(f"Fewer than 3 years have {a.min_year_rows}+ rows, so blanks weren't checked for a trend by year.")

    # ---------------------------------------------------------- duplicates and keys
    seen = Counter(zip(*(col_vals[c] for c in cols)))
    dupes = [(t, k) for t, k in seen.items() if k > 1]
    add("high", "Exact duplicate rows", "(row)", sum(k - 1 for _, k in dupes),
        [" | ".join(t)[:48] for t, _ in dupes], "Confirm they're double-loads, then drop the extra copies as a treatment.")
    if keys:
        ks = Counter(zip(*([v.strip() for v in col_vals[c]] for c in keys)))
        kd = {k: v for k, v in ks.items() if v > 1}
        add("high", "Duplicate key", "+".join(keys), sum(v - 1 for v in kd.values()),
            ["/".join(k) + f" x{v}" for k, v in kd.items()], "Find out which copy is current before dropping either.")
        kb = sum(1 for t in zip(*(col_vals[c] for c in keys)) if any(is_missing(x) for x in t))
        add("high", "Blank key", "+".join(keys), kb, [], "Rows without a key can't be joined or deduplicated.")

    # ---------------------------------------------------------- numbers
    def nums_of(c):
        out = []
        bad = {}
        for v, k in counts[c].items():
            if is_missing(v):
                continue
            x = gemcore.to_number(v)
            if x is None:
                bad[v] = k
            else:
                out.append((x, k, v))
        return out, bad

    for c in cols:
        role = roles[c]
        # Small whole-number columns (qty 1 to 9) are classed as categories; sign, age, and percent checks still apply.
        numeric_cat = role == "category" and profiles[c].numeric_share >= 0.95 and not YEAR_NAME.search(c)
        if role not in MEASURES and role != "id" and not numeric_cat and c not in nonneg + positive + pcts:
            continue
        nums, bad = nums_of(c)
        if role in MEASURES or (role == "id" and profiles[c].numeric_share >= 0.5):
            add("medium", "Text in a numeric column", c, sum(bad.values()), sorted(bad),
                "Decide per value: unit to strip, typo to fix, or blank.")
        if role == "id":
            continue  # IDs are labels: no sign, scale, outlier, or unit checks
        total_num = sum(k for _, k, _ in nums)
        if not total_num:
            continue
        neg = [(v, k) for x, k, v in nums if x < 0]
        neg_n = sum(k for _, k in neg)
        guessed = bool(NONNEG_NAME.search(c)) and neg_n / total_num < 0.05
        if c in nonneg or c in positive or guessed:
            add("high", "Negative where it can't be", c, neg_n, [v for v, _ in neg],
                "Check for returns or reversals coded as negatives before calling it an error.")
        # Zero where zero can't be real
        zeros = sum(k for x, k, _ in nums if x == 0)
        if zeros:
            nz = sorted((x, k) for x, k, _ in nums if x > 0)
            explicit = c in positive
            auto = False
            if not explicit and role in ("count", "measure") and nz and zeros / total_num <= 0.10:
                med = weighted_quantile(nz, 0.5)
                auto = nz[0][0] >= 0.3 * med
            if explicit or auto:
                why = "" if explicit else f" (every other value is at least {gemcore.fmt_value(nz[0][0])}; median {gemcore.fmt_value(weighted_quantile(nz, 0.5))})"
                add("high" if explicit else "medium", f"Zero where it can't be{why}", c, zeros, ["0"],
                    "Ask whether 0 means unknown or not recorded. If so, treat it as blank and list it as a treatment.")
        if AGE_NAME.search(c):
            old = [(v, k) for x, k, v in nums if x > 120]
            add("high", "Age over 120", c, sum(k for _, k in old), [v for v, _ in old], "Often a birth year or a 999 code.")
        if c in pcts or PCT_NAME.search(c) or role == "bounded":
            pos = sorted((x, k) for x, k, _ in nums if x >= 0)
            p90 = weighted_quantile(pos, 0.9) if pos else 0
            scale = 1 if p90 is not None and p90 <= 1 else 100
            out = [(v, k) for x, k, v in nums if x < 0 or x > scale]
            add("high", f"Percentage outside 0 to {scale}", c, sum(k for _, k in out), [v for v, _ in out],
                "Check whether some rows use the other scale (0.45 vs. 45).")
        if role in ("count", "measure", "signed"):  # spread checks need a real measure
            srt = sorted((x, k) for x, k, _ in nums)
            med = weighted_quantile(srt, 0.5)
            dev = sorted((abs(x - med), k) for x, k in srt)
            mad = weighted_quantile(dev, 0.5)
            if mad and mad > 0:
                spread = 1.4826 * mad
                far = [(v, k, x) for x, k, v in nums if abs(x - med) > 12 * spread]
                far_n = sum(k for _, k, _ in far)
                if far_n and far_n <= max(3, 0.005 * total_num):
                    far.sort(key=lambda t: -abs(t[2] - med))
                    add("low", f"Far outlier (over 12 robust SDs from the median of {gemcore.fmt_value(med)})", c, far_n,
                        [v for v, _, _ in far], "Look at these rows before trusting them. Most are typos or a different unit; some are real.")
            elif total_num >= 20:
                skipped.add(c, "far outliers", "over half the values are identical, so there's no spread to measure against")
            pos = [(x, k, v) for x, k, v in nums if x > 0]
            if sum(k for _, k, _ in pos) >= 20:
                pmed = weighted_quantile(sorted((x, k) for x, k, _ in pos), 0.5)
                big = [(v, k) for x, k, v in pos if x >= 500 * pmed]
                if sum(k for _, k in big) >= 3:
                    add("low", "Scale jump (values 500x the median; mixed units?)", c, sum(k for _, k in big),
                        [v for v, _ in big], "Check whether these rows are in cents, grams, or milliseconds while the rest aren't.")

    # Mixed unit suffixes: any non-ID column that's mostly numbers, with or without a suffix
    for c in cols:
        if roles[c] in ("id", "datetime", "empty", "constant", "boolean", "text"):
            continue
        units = Counter()
        numericish = 0
        total = 0
        for v, k in counts[c].items():
            if is_missing(v):
                continue
            total += k
            m = UNIT_SUFFIX.match(v)
            if m:
                units[(m.group(1) or m.group(2)).lower()] += k
                numericish += k
            elif gemcore.to_number(v) is not None:
                numericish += k
        if total and numericish >= 0.8 * total and len(units) > 1:
            add("high", "Mixed unit suffixes", c, sum(units.values()), [f"{u} x{k}" for u, k in units.most_common()],
                "Convert to one unit as a treatment, and record the conversion.")

    # ---------------------------------------------------------- dates
    for c in (date_cols + ([a.date] if a.date and a.date not in date_cols else [])):
        pats = Counter()
        unparsed = {}
        future_idx = []
        old = Counter()
        far_future = Counter()
        first_modern = None
        for v, k in counts[c].items():
            if is_missing(v):
                continue
            d = pdt(v)
            if d is None:
                unparsed[v] = k
                continue
            pats[date_pattern(v)] += k
            if d.date() <= date(1900, 1, 1):
                old[(v, d)] += k
            elif first_modern is None or d < first_modern:
                first_modern = d
            if d.date() > today and d.year > today.year + 5:
                far_future[v] += k
        # Pre-1900 dates are only suspect when they look like a default: a handful of
        # distinct values (1899-12-31, 1900-01-01, 0001-01-01), or a long gap before
        # the rest of the data. A column that really starts in 1869 isn't an error.
        if old:
            last_old = max(d for _, d in old)
            gap_years = (first_modern.year - last_old.year) if first_modern else 999
            if len(old) <= 3 or gap_years > 10:
                old = Counter({v: k for (v, _), k in old.items()})
            else:
                notes.append(f"{c} starts in {min(d for _, d in old).year} and runs continuously into the 1900s, "
                             f"so pre-1900 dates weren't flagged as defaults.")
                old = Counter()
        if len(pats) > 1:
            main_n = pats.most_common(1)[0][1]
            add("medium", "Mixed date formats", c, sum(pats.values()) - main_n, [f"{p} x{k}" for p, k in pats.most_common()],
                "Ambiguous formats (03/04) can't be resolved by code. Ask.")
        add("medium", "Unreadable date", c, sum(unparsed.values()), sorted(unparsed), "Fix or blank, per value.")
        add("high", "Date on or before 1900-01-01", c, sum(old.values()), sorted(old), "Usually a default like 1900-01-01 standing in for blank.")
        add("high", f"Date more than 5 years after {today}", c, sum(far_future.values()), sorted(far_future),
            "Check for a typo in the year or a default end date like 9999-12-31.")
        vals = col_vals[c]
        future_idx, past_idx, signals, pending = scheduled(c)
        if future_idx:
            ex = [vals[i] for i in future_idx]
            if signals:
                also = (f". Another {len(pending)} rows dated on or before {today} carry the same unfinished mark and "
                        "come after the last finished row, so the file was likely pulled before they were played"
                        if pending else "")
                add("info", f"Future dates that look scheduled ({'; '.join(signals[:2])}){also}", c,
                    len(future_idx) + len(pending), ex + [vals[i] for i in pending],
                    "Leave them in the file, and leave them out of any analysis of outcomes. Say so.")
            else:
                add("high", f"Date after {today}", c, len(future_idx), ex,
                    "Check for typos in the year or a default end date. If these are scheduled, say how to tell.")

    # ---------------------------------------------------------- encoding and whitespace (distinct values)
    for c in cols:
        junk = {v: k for v, k in counts[c].items() if MOJIBAKE.search(v)}
        add("medium", "Encoding junk", c, sum(junk.values()), sorted(junk), "Re-export as UTF-8 rather than patching characters.")
        ws = {v: k for v, k in counts[c].items() if v != v.strip() or "  " in v or "\xa0" in v}
        add("low", "Stray whitespace", c, sum(ws.values()), sorted(ws), "Trim as a treatment.")

    # ---------------------------------------------------------- category variants
    for c in cols:
        if roles[c] not in ("category", "id") or profiles[c].numeric_share >= 0.95:
            continue
        cnt = {v: k for v, k in counts[c].items() if not is_missing(v)}
        if len(cnt) < 2:
            continue
        parent = {}

        def find(x):
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for v in cnt:
            find(norm_key(v))
        by_init = defaultdict(set)
        for w in cnt:
            ini = initials(w)
            if ini:
                by_init[ini].add(norm_key(w))
        for v in cnt:
            sv = v.strip()
            if re.fullmatch(r"[A-Za-z]{2,4}", sv):
                full = by_init.get(sv.upper(), set())
                if len(full) == 1:  # only an unambiguous match: 'NY' with one 'New York', not two expansions
                    parent[find(norm_key(v))] = find(next(iter(full)))
        groups = defaultdict(list)
        for v in cnt:
            groups[find(norm_key(v))].append(v)
        variants = [sorted(g, key=lambda x: -cnt[x]) for g in groups.values() if len(g) > 1]
        if variants:
            variants.sort(key=lambda g: -sum(cnt[x] for x in g))
            ex = [" / ".join(repr(x) for x in g) for g in variants]
            add("medium", f"Same category spelled different ways ({len(variants)} groups)", c,
                sum(cnt[x] for g in variants for x in g[1:]), ex,
                "Map variants to one label as a treatment; confirm abbreviations with the user.")

    # ---------------------------------------------------------- one name, two IDs
    pairs = list(id_pairs)
    for nc in cols:
        if roles[nc] != "category" or profiles[nc].distinct < 20 or profiles[nc].numeric_share >= 0.95:
            continue
        if not NAME_LIKE.search(nc) and profiles[nc].distinct < 50:
            continue
        for ic in cols:
            if ic == nc or roles[ic] != "id" or (nc, ic) in pairs:
                continue
            ratio = profiles[ic].distinct / max(1, profiles[nc].distinct)
            if 0.5 <= ratio <= 2.0:
                pairs.append((nc, ic))
    for nc, ic in pairs:
        n2i = defaultdict(set)
        i2n = defaultdict(set)
        for nv, iv in zip(col_vals[nc], col_vals[ic]):
            if is_missing(nv) or is_missing(iv):
                continue
            n2i[nv.strip()].add(iv.strip())
            i2n[iv.strip()].add(nv.strip())
        if not n2i:
            continue
        one_to_one = sum(len(s) == 1 for s in n2i.values()) / len(n2i)
        if (nc, ic) not in id_pairs and one_to_one < 0.9:
            continue  # not an identifier pairing; don't guess
        multi_id = {k: s for k, s in n2i.items() if len(s) > 1}
        multi_name = {k: s for k, s in i2n.items() if len(s) > 1}
        add("medium", f"One {nc} with two or more {ic} values", f"{nc}+{ic}", len(multi_id),
            [f"{k}: {', '.join(sorted(s)[:3])}" for k, s in sorted(multi_id.items())],
            "Two different things that share a name, or one thing recorded under two IDs. Ask before merging.")
        add("medium", f"One {ic} with two or more {nc} values", f"{nc}+{ic}", len(multi_name),
            [f"{k}: {' / '.join(sorted(s)[:3])}" for k, s in sorted(multi_name.items())],
            "Usually a spelling variant or a rename. Map to one name as a treatment.")

    # ---------------------------------------------------------- broken references
    if a.ref:
        if not a.ref_key or "=" not in a.ref_key:
            sys.exit("--ref needs --ref-key local_col=ref_col")
        lc, rc = (x.strip() for x in a.ref_key.split("=", 1))
        refrows, refcols = gemcore.read_csv(a.ref)
        if lc not in cols or rc not in refcols:
            sys.exit(f"Column not found for --ref-key {a.ref_key}")
        have = {r[rc].strip() for r in refrows}
        miss = Counter(v.strip() for v in col_vals[lc] if not is_missing(v) and v.strip() not in have)
        add("high", f"Key not found in {a.ref}", lc, sum(miss.values()), sorted(miss),
            "Find out whether the reference file is stale or these rows are orphans.")

    # ---------------------------------------------------------- report
    issues.sort(key=lambda x: (SEV_ORDER[x[0]], -x[3]))
    print(f"# Inclusions: {a.csv}\n")
    print(f"{gemcore.fmt_count(n)} rows, {len(cols)} columns. Nothing was changed.\n")
    by_role = defaultdict(list)
    for c in cols:
        by_role[roles[c]].append(c + ("*" if c in overrides else ""))
    print("Roles used (* = set with --roles; fix a wrong guess with --roles col=role): "
          + "; ".join(f"{r}: {', '.join(cs)}" for r, cs in sorted(by_role.items())) + "\n")
    if dcol or ycol:
        print(f"Time axis for blank checks: {dcol or ycol}" + (" (by month and by year)" if row_dt is not None else " (by year)") + "\n")
    for note in notes:
        print(f"**Note:** {note}\n")
    if issues:
        print("| Severity | Check | Column | Rows | Examples |")
        print("|---|---|---|---|---|")
        for sev, check, col, k, ex, _ in issues:
            print(f"| {sev} | {check} | {col} | {gemcore.fmt_count(k)} | {ex.replace('|', '/')} |")
        print("\n## Proposed treatments (none applied)\n")
        for i, (sev, check, col, k, ex, tr) in enumerate(issues, 1):
            print(f"{i}. {col}, {check[0].lower() + check[1:]}: {tr}")
    else:
        print("No inclusions found by these checks.")
    if skipped:
        print()
        print(skipped.render())
    flagged = set()
    for i in issues:
        flagged.update(i[2].split("+"))
    clean = [c for c in cols if c not in flagged and not skipped.was_skipped(c)]
    if clean:
        print(f"\nNo findings in: {', '.join(clean)}")


if __name__ == "__main__":
    main()
