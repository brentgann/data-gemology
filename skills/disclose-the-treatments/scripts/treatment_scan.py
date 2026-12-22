#!/usr/bin/env python3
"""Look for marks that processing leaves on data: capping, imputation, fill,
interpolation, smoothing, averaging, snapshots, sampling, quotas, and unit or
currency conversion.

Standard library plus the plugin's shared lib/gemcore.py. Every finding is a
suspected treatment to confirm with whoever produced the data, not a confirmed one.

    python3 -I treatment_scan.py data.csv
    python3 -I treatment_scan.py data.csv --time date
    python3 -I treatment_scan.py data.csv --time date --entity player
    python3 -I treatment_scan.py data.csv --time date --only revenue,visits

Each column gets a role first (id, boolean, count, bounded, signed, category,
datetime, measure, text). The roles are printed at the top; fix a wrong guess
with --roles col=role. ID columns get no value checks.

Order matters for fill, interpolation, and smoothing, so they only run when the
rows form a series in time: one row per --time value, or one series per entity
on panel data (many rows per date, one per player or store). The entity is found
automatically or given with --entity. Without --time, or on a panel with no
entity, those checks are skipped and the report says why. They never run across
rows in file order or across different entities.

Checks:
  clip         values piling up at the maximum or minimum (capping, winsorizing,
               or a placeholder). Piles at a bounded column's natural limits
               (0 and 100 percent) are noted, not flagged.
  impute       one value standing in for many, equal to the mean or median
  no-missing   a large file with no blanks anywhere
  fill         runs of an identical value, far more than the column's value mix
               would produce by chance (series or per entity)
  interp       runs of equal steps: straight-line interpolation (same)
  smooth       a series with much less point-to-point noise than raw data (same)
  averaged     values on a finer grid than the rest, like quarter points among
               spreads posted in halves: a mean or median of several sources
  snapshot     a value constant for each entity across all its dates, like a
               current rating stored on every past row (needs --time)
  per-time     one value shared by every row on a date: joined from a coarser
               table (a note, so repeats aren't mistaken for fill)
  precision    a mix of 2-decimal and 4+-decimal values (conversion, merged sources)
  coverage     a unique whole-number column (not an id) covering part of its range
  quota        every level of a category having the same or round counts
  round-n      a row count that is a round number
"""

import argparse
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import gemcore  # noqa: E402

NUMERIC_ROLES = {"count", "measure", "signed", "bounded"}
CHANGES_OVER_TIME = re.compile(r"rating|rank|elo|score|level|status|tier|age|salary|price|balance|"
                               r"value|points|ppg|avg|average|now|current|latest|today|asof|as_of", re.I)
ENTITY_NAME = re.compile(r"player|name|team|user|customer|member|athlete|patient|account|person|student|"
                         r"employee|driver|club|school|store|shop|venue|site|course|layout|station|sensor|device|"
                         r"company|firm|ticker|symbol|country|state|county|city|region|^id$|_id$|id$", re.I)
GRIDS = [5.0, 1.0, 0.5, 0.25, 0.1]


def decimals(raw):
    s = raw.strip()
    return len(s.split(".")[1]) if "." in s and "e" not in s.lower() else 0


def sd(xs):
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def runs(seq, same):
    """Yield (start_index, length) of maximal runs where same(prev, cur) holds."""
    start = 0
    for i in range(1, len(seq) + 1):
        if i == len(seq) or not same(seq[i - 1], seq[i]):
            if i - start > 1:
                yield start, i - start
            start = i


def on_grid(x, g, tol=1e-6):
    q = x / g
    return abs(q - round(q)) <= tol * max(1.0, abs(q))


def chance_runs(counts, n_seq_lengths, min_run):
    """Expected number of runs of min_run+ identical values if the same values
    were shuffled within each sequence."""
    total = sum(counts.values())
    if not total:
        return 0.0
    ps = [k / total for k in counts.values()]
    per_pos = sum(p ** min_run * (1 - p) for p in ps)
    return sum(max(0, L - min_run + 1) * per_pos for L in n_seq_lengths)


def averaged(col, present_vals, flags, notes):
    """Values on a finer grid than the rest: averages of values on the coarse grid."""
    xs = [x for x in present_vals if x is not None]
    n = len(xs)
    if n < 200:
        return
    for g in GRIDS:
        on = sum(on_grid(x, g) for x in xs)
        if on / n < 0.85:
            continue
        if on == n:
            return
        off = [x for x in xs if not on_grid(x, g)]
        for sub in (g / 2, g / 3, g / 4):
            subs = [x for x in off if on_grid(x, sub)]
            if len(subs) / len(off) >= 0.8 and len(off) >= 20 and len(off) / n >= 0.01:
                kinds = Counter(f"{abs(x) % g:.4g}" for x in off)
                ex = ", ".join(f".{k.split('.')[-1]} x{v}" if "." in k else f"{k} x{v}" for k, v in kinds.most_common(3))
                gtxt = gemcore.fmt_value(g)
                flags.append((col, f"averaged: {gemcore.fmt_count(len(off))} values ({len(off) / n * 100:.1f}%) fall "
                                   f"between the {gtxt} steps the other {on / n * 100:.0f}% sit on (remainders {ex}); "
                                   f"values {gemcore.fmt_value(sub)} off the grid like these come from averaging or "
                                   "taking the median of several sources, not from one source posting a figure"))
                return
        notes.append((col, f"averaged: {on / n * 100:.0f}% of values sit on a {gemcore.fmt_value(g)} grid; the rest "
                           "don't fall on a simple finer grid"))
        return


def pick_entity(rows, cols, roles, time_col, max_rows_per_date=3.0):
    """Guess the panel's entity: the column naming who or what each row is about.

    A candidate is an id or category column (not the time column) whose values
    each turn up on a median of 2 or more distinct dates, so it can carry a
    series. A near-unique column (a score, a row id) never qualifies. A value
    may have a few rows on one date, like two rounds on a tournament day, but no
    more than 3 on average; more than that and it's a group, not an entity.
    Among candidates, a name that reads as an entity (player, team, store, an
    id) wins, then fewer rows per date, then more dates per value.
    Returns (columns, description) or (None, reason)."""
    tcache = {}
    dates = []
    for r in rows:
        s = r.get(time_col)
        if s not in tcache:
            p = gemcore.parse_datetime(s) if s else None
            tcache[s] = p.date() if p else None
        dates.append(tcache[s])
    n = sum(d is not None for d in dates)
    scored = []
    for c in cols:
        if c == time_col or roles.get(c) not in ("id", "category"):
            continue
        per = defaultdict(set)
        rows_per = Counter()
        for r, d in zip(rows, dates):
            v = r.get(c)
            if d is None or gemcore.is_blank(v):
                continue
            per[v].add(d)
            rows_per[(v, d)] += 1
        if len(per) < 5:
            continue
        spans = sorted(len(ds) for ds in per.values())
        med = spans[len(spans) // 2]
        if med < 2:
            continue
        per_date = sum(rows_per.values()) / len(rows_per)
        if per_date > max_rows_per_date:
            continue
        shared = sum(k for k in rows_per.values() if k > 1)
        named = bool(ENTITY_NAME.search(c) or re.search(r"(^|_)id$|Id$|pdga", c))
        scored.append((not named, round(per_date, 2), -med, c, med, len(per), shared / max(n, 1)))
    if not scored:
        return None, ("no id or category column has a median of 2+ dates per value with 3 or fewer rows per date; "
                      "pass --entity")
    scored.sort()
    _, _, _, c, med, k, share = scored[0]
    others = [x[3] for x in scored[1:4]]
    desc = (f"guessed {c} ({k} values, a median of {med} dates each"
            + (f"; {share * 100:.0f}% of rows share a date with another row of the same value, kept in file order"
               if share else "")
            + ")" + (f"; other candidates: {', '.join(others)}" if others else "")
            + "; pass --entity to choose")
    return [c], desc


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--time", help="date or datetime column that orders the rows")
    ap.add_argument("--entity", help="comma-separated columns naming who or what each row is about, on panel data")
    ap.add_argument("--only", help="comma-separated columns to check (default all)")
    ap.add_argument("--min-run", type=int, default=4, help="shortest fill or interpolation run to report (default 4)")
    gemcore.add_common_args(ap)
    a = ap.parse_args()

    rows, cols = gemcore.read_csv(a.csv)
    if not rows:
        sys.exit("No rows.")
    try:
        overrides = gemcore.parse_roles(a.roles)
    except ValueError as e:
        sys.exit(str(e))
    entity_cols = [c.strip() for c in a.entity.split(",") if c.strip()] if a.entity else None
    given_entity = entity_cols
    check = [c.strip() for c in a.only.split(",")] if a.only else [c for c in cols if c != a.time]
    for c in check + ([a.time] if a.time else []) + (entity_cols or []):
        if c not in cols:
            sys.exit(f"Column not found: {c}. Columns: {', '.join(cols)}")
    n = len(rows)
    roles = gemcore.classify_columns(rows, cols, overrides=overrides)
    skipped = gemcore.Skipped()
    flags, notes = [], []

    # Shape decides whether order checks can run, and over which sequences.
    shape = gemcore.detect_shape(rows, a.time, entity_cols=entity_cols, roles=roles) if a.time else \
        {"shape": "unordered", "entity_cols": [], "collisions": 0}
    entity_note = "given with --entity" if entity_cols else ""
    if shape["shape"] == "panel" and not entity_cols:
        guess, entity_note = pick_entity(rows, cols, roles, a.time)
        if guess:
            entity_cols = guess
            shape = gemcore.detect_shape(rows, a.time, entity_cols=guess, roles=roles)
        else:
            shape["entity_cols"] = []
    seqs = []           # list of row lists, each sorted by time
    order_note = ""
    order_reason = None
    if shape["shape"] == "series":
        seqs = [s for _, s in gemcore.iter_series(rows, a.time)]
        order_note = f"one series sorted by {a.time}"
    elif shape["shape"] == "panel" and shape["entity_cols"]:
        ent = ", ".join(shape["entity_cols"])
        seqs = [s for _, s in gemcore.iter_series(rows, a.time, shape["entity_cols"])]
        lens = sorted(len(s) for s in seqs)
        med = lens[len(lens) // 2] if lens else 0
        if med < 2 * a.min_run:
            order_reason = (f"panel by {ent}: each {ent} has a median of {med} rows (not dates), fewer than the "
                            f"{2 * a.min_run} needed for order checks")
            seqs = []
        else:
            order_note = f"within each {ent}, sorted by {a.time}"
    elif shape["shape"] == "panel":
        order_reason = (f"{a.time} repeats across rows (a panel) and {entity_note}")
    elif a.time:
        order_reason = f"under half of {a.time} parses as a date"
    else:
        order_reason = "no --time column, so row order means nothing"
    seqs = [s for s in seqs if len(s) >= 2]

    missing_total = 0
    per_time_cols = []
    for col in check:
        role = roles[col]
        raw = [(r.get(col) or "") for r in rows]
        present = [v for v in raw if not gemcore.is_blank(v)]
        missing = n - len(present)
        missing_total += missing

        if role == "id":
            skipped.add(col, "value checks", "id: labels, so no clip, fill, coverage, or sampling checks")
            continue
        if role in ("category", "boolean", "text"):
            c = Counter(v.strip() for v in present)
            if role == "category" and 2 <= len(c) <= 50 and len(present) >= 50:
                counts = list(c.values())
                if len(set(counts)) == 1:
                    flags.append((col, f"quota: all {len(c)} levels have exactly {counts[0]} rows; looks like a quota "
                                       "or stratified sample"))
                elif all(k % 100 == 0 for k in counts):
                    flags.append((col, "quota: every level count is a multiple of 100 ("
                                  + ", ".join(f"{k}={v}" for k, v in c.most_common(6)) + ")"))
            skipped.add(col, "numeric checks", f"role {role}: labels, not measurements")
            continue
        if role not in NUMERIC_ROLES:
            skipped.add(col, "numeric checks", f"role {role}")
            continue

        vals = [gemcore.to_number(v) for v in present]
        xs = [v for v in vals if v is not None]
        if not xs:
            continue
        cnt = Counter(xs)
        distinct = len(cnt)

        averaged(col, vals, flags, notes)

        dps = Counter(min(decimals(v), 6) for v in present if gemcore.to_number(v) is not None)
        low = sum(k for d, k in dps.items() if d <= 2) / len(xs)
        high = sum(k for d, k in dps.items() if d >= 4) / len(xs)
        if low >= 0.1 and high >= 0.1:
            flags.append((col, f"precision: {low * 100:.0f}% of values have 0-2 decimals and {high * 100:.0f}% have 4+; "
                               "looks like a conversion or two sources merged"))

        if distinct <= 20:
            skipped.add(col, "clip, impute, fill, smooth", f"{distinct} distinct values; too few for the continuous checks")
            continue
        xs_sorted = sorted(xs)
        median = xs_sorted[len(xs) // 2]
        mean = sum(xs) / len(xs)
        span = xs_sorted[-1] - xs_sorted[0] or 1.0
        typical = sorted(cnt.values())[len(cnt) // 2]

        # Clip piles at either end.
        ends, natural = [], []
        for label, v in (("maximum", xs_sorted[-1]), ("minimum", xs_sorted[0])):
            k = cnt[v]
            if k >= 5 and k / len(xs) >= 0.01 and k >= 5 * typical:
                text = f"{k} values ({k / len(xs) * 100:.1f}%) sit exactly at the {label} {gemcore.fmt_value(v)}"
                pos = [x for x in xs_sorted if x > 0]
                floor = pos[len(pos) // 100] if pos else None  # 1st percentile of the nonzero values
                if role == "bounded" and v in (0.0, 1.0, 100.0):
                    natural.append(text)
                elif v == 0 and k / len(xs) >= 0.3:
                    natural.append(text + f" ({k / len(xs) * 100:.0f}% zeros reads as real zeros: no rain, no sales)")
                elif (v == 0 and label == "minimum" and role == "count" and floor is not None
                      and floor >= max(10.0, 0.02 * median)):
                    # A count that's never between 0 and, say, 500: 0 isn't the
                    # low end of the range, it's standing in for "not recorded".
                    flags.append((col, f"zero placeholder: {k} values ({k / len(xs) * 100:.1f}%) are exactly 0, while "
                                       f"99% of the other values are at least {gemcore.fmt_value(floor)} (median "
                                       f"{gemcore.fmt_value(median)}); 0 likely means not recorded. Treat it as blank, "
                                       "list that as a treatment, and see spot-the-synthetic's sentinel check for "
                                       "which periods it covers"))
                else:
                    ends.append(text)
        if ends:
            kind = "winsorized at both ends" if len(ends) == 2 else "capped, floored, or a placeholder"
            flags.append((col, f"clip: {'; '.join(ends)}; looks {kind}"))
        if natural:
            notes.append((col, f"clip: {'; '.join(natural)}; a natural limit, so a real value unless the source "
                               "can't report it"))

        # Imputation: a heavy mode equal to the mean or median.
        mode, mk = cnt.most_common(1)[0]
        if mk / len(xs) >= 0.03 and mk >= 5 * typical and xs_sorted[0] < mode < xs_sorted[-1] and mk / len(xs) < 0.5:
            match = [label for label, target in (("mean", mean), ("median", median)) if abs(mode - target) <= 0.005 * span]
            if match:
                flags.append((col, f"impute: {mk} values ({mk / len(xs) * 100:.1f}%) are {gemcore.fmt_value(mode)}, which "
                                   f"matches the column {' and '.join(match)}; {missing} blanks remain"))

        # Coverage of a unique whole-number column that isn't an id.
        if distinct == len(xs) == n and all(x == int(x) for x in xs) and span >= n:
            cover = n / (span + 1)
            if cover < 0.9:
                steps = Counter(int(b - a2) for a2, b in zip(xs_sorted, xs_sorted[1:]))
                step, sk = steps.most_common(1)[0]
                every = (f"; {sk / (n - 1) * 100:.0f}% of gaps are exactly {step}, like a systematic every-{step}th sample"
                         if step > 1 and sk / (n - 1) > 0.5 else "")
                flags.append((col, f"coverage: {n} unique values span {gemcore.fmt_value(xs_sorted[0])} to "
                                   f"{gemcore.fmt_value(xs_sorted[-1])}, {cover * 100:.0f}% of the range{every}"))

        # One value per time value: joined from a coarser table.
        if a.time and shape["shape"] == "panel":
            by_t = defaultdict(set)
            for r in rows:
                v = gemcore.to_number(r.get(col))
                if v is not None:
                    by_t[r.get(a.time)].add(v)
            multi = [t for t, vs in by_t.items() if vs]
            rows_per_t = Counter(r.get(a.time) for r in rows if gemcore.to_number(r.get(col)) is not None)
            shared = [t for t in multi if rows_per_t[t] >= 2]
            if len(shared) >= 10 and sum(len(by_t[t]) == 1 for t in shared) / len(shared) >= 0.95:
                per_time_cols.append(col)
                notes.append((col, f"per-time: every row on the same {a.time} has the same value ({len(shared)} dates with "
                                   f"2+ rows); joined from a per-{a.time} table, so repeats here aren't fill"))

        # Order-dependent checks, only along a real series.
        if not seqs:
            skipped.add(col, "fill, interp, smooth", order_reason)
            continue
        ys_by = []
        for s in seqs:
            ys = [gemcore.to_number(r.get(col)) for r in s]
            ys = [y for y in ys if y is not None]
            if len(ys) >= 2:
                ys_by.append(ys)
        total = sum(len(y) for y in ys_by)
        if total < 30:
            skipped.add(col, "fill, interp, smooth", f"only {total} ordered values")
            continue
        d1_all = [b - a2 for ys in ys_by for a2, b in zip(ys, ys[1:])]
        dp_max = max(dps) if dps else 0
        tol = max(1e-9 * (abs(mean) + span), 1.5 * 10 ** -dp_max)
        if sd(d1_all) <= tol:
            notes.append((col, "every step is the same; looks like an index or counter, skipped fill, interpolation, "
                               "and smoothing"))
            continue

        fill = []
        for ys in ys_by:
            fill += [(ys, s, L) for s, L in runs(ys, lambda p, q: p == q) if L >= a.min_run]
        seq_lens = [len(ys) for ys in ys_by]
        expect = chance_runs(cnt, seq_lens, a.min_run)
        if fill and col not in per_time_cols:
            covered = sum(L for *_, L in fill)
            ys, s, L = max(fill, key=lambda f: f[2])
            line = (f"fill: {len(fill)} runs of a repeated value (filled forward, or a figure that really is fixed, like a "
                    f"capacity) cover {covered} rows ({covered / total * 100:.1f}%); "
                    f"longest is {L} rows of {gemcore.fmt_value(ys[s])}; about {expect:.1f} runs expected by chance "
                    f"({order_note})")
            rare = chance_runs(cnt, seq_lens, L) < 0.05
            (flags if (len(fill) > 3 * expect + 2 or rare) and covered / total >= 0.01 else notes).append((col, line))

        interp = []
        for ys in ys_by:
            d1 = [b - a2 for a2, b in zip(ys, ys[1:])]
            interp += [(d1, s, L + 1) for s, L in runs(d1, lambda p, q: abs(p - q) <= tol and abs(q) > tol)
                       if L + 1 >= a.min_run]
        if interp:
            covered = sum(L for *_, L in interp)
            d1, s, L = max(interp, key=lambda f: f[2])
            # Chance baseline: equal steps in a row, given how often each step size occurs.
            steps = Counter(round(x / tol) for x in d1_all if abs(x) > tol)
            step_lens = [max(0, len(ys) - 1) for ys in ys_by]
            expect_i = chance_runs(steps, step_lens, a.min_run - 1)
            rare = chance_runs(steps, step_lens, L - 1) < 0.05
            line = (f"interp: {len(interp)} runs of equal steps cover {covered} rows ({covered / total * 100:.1f}%); "
                    f"longest is {L} rows, step {gemcore.fmt_value(d1[s])}; about {expect_i:.1f} runs expected by "
                    f"chance ({order_note})")
            (flags if (len(interp) > 3 * expect_i + 2 or rare) and covered / total >= 0.01 else notes).append((col, line))

        # Smoothness: lag-1 autocorrelation of what's left after a 15-point centered
        # trend, pooled over sequences. Raw noisy data sits near 0; moving averages and
        # exponential smoothing push it to 0.5 or more.
        h = 7
        res = []
        pairs = []
        for ys in ys_by:
            if len(ys) < 2 * h + 1:
                continue
            trend = [sum(ys[max(0, i - h):i + h + 1]) / len(ys[max(0, i - h):i + h + 1]) for i in range(len(ys))]
            rr = [y - t for y, t in zip(ys, trend)]
            res += rr
            pairs += list(zip(rr, rr[1:]))
        if len(res) >= 30:
            rm = sum(res) / len(res)
            den = sum((r - rm) ** 2 for r in res)
            ac = (sum((p - rm) * (q - rm) for p, q in pairs) / den) if den else 0.0
            line = (f"smooth: lag-1 autocorrelation of the detrended series is {ac:.2f} "
                    f"(raw noisy data sits near 0; n={len(res)}, {order_note})")
            if ac >= 0.5:
                flags.append((col, line + "; looks smoothed, or the series is naturally smooth (a running total, a "
                                          "slow-moving level)"))
            else:
                notes.append((col, line))
        else:
            skipped.add(col, "smooth", f"no sequence has the {2 * h + 1}+ values a centered trend needs")

    # Snapshot: a value constant within each entity across its dates.
    if a.time:
        # A guessed entity is for the order checks; the snapshot check searches
        # every entity-like column itself unless --entity names one.
        snapshot(rows, cols, roles, check, a.time, given_entity, flags, notes, skipped)
    else:
        skipped.add("(all)", "snapshot", "needs --time")

    if missing_total == 0 and n >= 500:
        flags.append(("(file)", f"no-missing: {n} rows and not one blank in {len(check)} columns; ask whether gaps were "
                                "filled or incomplete rows dropped"))
    if n >= 500 and (n % 1000 == 0 or n % 500 == 0):
        flags.append(("(file)", f"round-n: exactly {n} rows; looks like a sample, an export limit, or a page size"))
    elif n >= 100 and n % 100 == 0:
        notes.append(("(file)", f"round-n: {n} rows is a multiple of 100; could be a limit or chance"))

    print(f"# Treatment scan: {a.csv}\n")
    print(f"{gemcore.fmt_count(n)} rows, {len(cols)} columns; checked {len(check)}.")
    print("Roles: " + ", ".join(f"{c} ({roles[c]})" for c in check) + ".")
    if overrides:
        print("Overridden with --roles: " + ", ".join(f"{c}={r}" for c, r in overrides.items()) + ".")
    if shape["shape"] == "panel":
        sh = (f"panel ({', '.join(shape['entity_cols'])} by {a.time}; {entity_note})" if shape["entity_cols"]
              else f"panel by {a.time}, no entity found")
    else:
        sh = shape["shape"]
    print(f"Shape: {sh}. Order checks: {order_note if seqs else 'skipped, ' + order_reason}.")
    print("\n## Suspected treatments\n")
    print("\n".join(f"- **{c}**: {m}" for c, m in flags) if flags else "- Nothing crossed a threshold.")
    print("\n## Checked, below threshold\n")
    print("\n".join(f"- **{c}**: {m}" for c, m in notes) if notes else "- None.")
    if skipped:
        print()
        print(skipped.render())


def snapshot(rows, cols, roles, check, time_col, entity_cols, flags, notes, skipped):
    """Columns whose value never changes within an entity, though the entity's
    rows span different dates. If the column is something that moves (a rating,
    a rank), it's the value when the file was made, not at each row's date."""
    n = len(rows)
    tcache = {}

    def t_of(r):
        s = r.get(time_col)
        if s not in tcache:
            tcache[s] = gemcore.parse_datetime(s) if s else None
        return tcache[s]

    if entity_cols:
        cands = [tuple(entity_cols)]
    else:
        cands = []
        for c in cols:
            if c == time_col or roles[c] not in ("category", "id"):
                continue
            levels = len({r.get(c) for r in rows})
            if 5 <= levels <= n / 2 and ENTITY_NAME.search(c):
                cands.append((c,))
    targets = [c for c in check if roles[c] in NUMERIC_ROLES and c != time_col]
    if not cands or not targets:
        skipped.add("(all)", "snapshot", "no entity column (player, team, store, site) found; pass --entity"
                    if not cands else "no numeric columns")
        return
    best = {}
    for ent in cands:
        groups = defaultdict(list)
        for r in rows:
            t = t_of(r)
            if t is None:
                continue
            groups[tuple(r.get(c, "") for c in ent)].append((t, r))
        multi = {k: g for k, g in groups.items() if len(g) >= 3 and len({t.date() for t, _ in g}) >= 2}
        if len(multi) < 10:
            continue
        for col in targets:
            if col in ent:
                continue
            const = 0
            used = 0
            ent_val = {}
            for k, g in multi.items():
                vs = [gemcore.to_number(r.get(col)) for _, r in g]
                vs = Counter(v for v in vs if v is not None)
                if not vs:
                    continue
                used += 1
                v, k_n = vs.most_common(1)[0]
                # Nearly constant counts too: shared names put a few stray rows under one label.
                if k_n / sum(vs.values()) >= 0.9:
                    const += 1
                    ent_val[k] = v
            if used < 10:
                continue
            share = const / used
            # A key in another form (each value names one entity) isn't a snapshot.
            owners = Counter(ent_val.values())
            keylike = owners and sum(1 for v in owners.values() if v == 1) / len(owners) >= 0.98 and len(owners) >= 0.9 * const
            if share >= 0.9 and len(set(ent_val.values())) >= 5 and not keylike:
                prev = best.get(col)
                if prev is None or used > prev[2]:
                    best[col] = (ent, share, used)
    for col, (ent, share, used) in best.items():
        name = ", ".join(ent)
        if CHANGES_OVER_TIME.search(col):
            flags.append((col, f"snapshot: one value per {name} across all of its dates ({share * 100:.0f}% of {used} "
                               f"{name} values with rows on 2+ dates); a {col} that changes over time stored like this "
                               f"is the value when the file was made, so don't read it against {time_col}"))
        else:
            notes.append((col, f"snapshot: one value per {name} across all of its dates ({share * 100:.0f}% of {used}); "
                               f"a fixed attribute, or a value as of export"))


if __name__ == "__main__":
    main()
