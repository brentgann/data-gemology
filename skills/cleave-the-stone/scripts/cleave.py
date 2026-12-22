#!/usr/bin/env python3
"""Find the natural planes in a dataset: breaks, thresholds, change points, clusters.

Standard library only. Every subcommand reads a CSV, drops rows with a missing
or unreadable value in the columns it needs (and says how many), and prints
Markdown. Nothing here proves a segment is real; it finds candidates.

  breaks        Valleys in the distribution of one numeric column.
                python3 cleave.py breaks data.csv --col order_value [--k 3] [--outcome churned]

  threshold     A point on a numeric driver where the outcome jumps.
                python3 cleave.py threshold data.csv --driver tenure_days --outcome churned

  changepoints  Shifts in the level of a measure over time.
                python3 cleave.py changepoints data.csv --date date --value revenue --period week --agg sum

  clusters      Groups across a few numeric columns (k-means on z-scores).
                python3 cleave.py clusters data.csv --cols spend,visits,tenure [--k-min 2 --k-max 6]

Outcomes can be 0/1 (true/false, yes/no) for a rate, or numeric for a mean.
Random steps (permutation tests, k-means starts, reference draws) use --seed.

threshold and changepoints take --cluster (game, event, player): rows inside
one cluster aren't independent, so the shuffle test moves whole clusters.
threshold averages the driver and outcome inside each cluster and tests those
averages; changepoints averages each cluster first, so a big event counts once
in its period. Without --cluster, rows are treated as independent and the
output says so.
"""

import argparse
import bisect
import csv
import math
import random
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import gemcore  # noqa: E402

MISSING = {"", "na", "n/a", "nan", "null", "none", "-"}
TRUE = {"true", "yes", "y", "t"}
FALSE = {"false", "no", "n", "f"}


# ---------- parsing ----------

def num(v):
    if v is None:
        return None
    s = v.strip().replace(",", "")
    if s.lower() in MISSING:
        return None
    if s.lower() in TRUE:
        return 1.0
    if s.lower() in FALSE:
        return 0.0
    try:
        x = float(s)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y/%m/%d", "%d-%b-%Y", "%b %d, %Y")


def to_date(v):
    if v is None:
        return None
    s = v.strip()
    if s.lower() in MISSING:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def load(path, needed):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit("No rows.")
    cols = list(rows[0].keys())
    for c in needed:
        if c and c not in cols:
            sys.exit(f"Column not found: {c}. Columns: {', '.join(cols)}")
    return rows


def fmt(x, rate=False):
    if x is None:
        return "?"
    if rate:
        return f"{x * 100:.1f}%"
    if abs(x) >= 1e5:
        return f"{x:,.0f}"
    return f"{x:.4g}"


def is_rate(ys):
    return all(y in (0.0, 1.0) for y in ys)


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)


def quantile(sorted_xs, q):
    if not sorted_xs:
        return None
    pos = (len(sorted_xs) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_xs) - 1)
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (pos - lo)


# ---------- breaks ----------

def kde_valleys(xs, min_side, depth):
    """Valleys in a Gaussian KDE (Silverman bandwidth) deep enough to count as planes."""
    n = len(xs)
    lo, hi = xs[0], xs[-1]
    if hi == lo:
        return []
    m = mean(xs)
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    iqr = quantile(xs, 0.75) - quantile(xs, 0.25)
    spread = min(sd, iqr / 1.34) if iqr > 0 else sd
    h = 0.9 * spread * n ** -0.2
    if h <= 0:
        return []
    B = 1024
    g_lo, g_hi = lo - 3 * h, hi + 3 * h
    w = (g_hi - g_lo) / B
    hist = [0] * B
    for x in xs:
        hist[min(B - 1, int((x - g_lo) / w))] += 1
    r = max(1, int(math.ceil(4 * h / w)))
    kern = [math.exp(-0.5 * (k * w / h) ** 2) for k in range(-r, r + 1)]
    dens = [0.0] * B
    for i, c in enumerate(hist):
        if c:
            for k, kv in enumerate(kern):
                j = i + k - r
                if 0 <= j < B:
                    dens[j] += c * kv
    peaks = [i for i in range(1, B - 1) if dens[i] > dens[i - 1] and dens[i] >= dens[i + 1]]
    if len(peaks) < 2:
        return []

    def valleys_for(pk):
        out = []
        for a, b in zip(pk, pk[1:]):
            v = min(range(a, b + 1), key=lambda i: dens[i])
            out.append((v, dens[v] / min(dens[a], dens[b])))
        return out

    # Merge the shallowest valley until every remaining one is deep enough.
    while len(peaks) >= 2:
        vs = valleys_for(peaks)
        worst = max(range(len(vs)), key=lambda i: vs[i][1])
        if vs[worst][1] < depth:
            break
        a, b = peaks[worst], peaks[worst + 1]
        peaks.pop(worst + 1 if dens[a] >= dens[b] else worst)
    if len(peaks) < 2:
        return []
    vs = [(g_lo + (v + 0.5) * w, ratio) for v, ratio in valleys_for(peaks)]
    # Drop valleys that would leave a sliver segment.
    while vs:
        cuts = [c for c, _ in vs]
        counts = [bisect.bisect_right(xs, c) for c in cuts]
        sizes = [counts[0]] + [counts[i] - counts[i - 1] for i in range(1, len(counts))] + [n - counts[-1]]
        small = [i for i, s in enumerate(sizes) if s < min_side]
        if not small:
            break
        s = small[0]
        cand = [i for i in (s - 1, s) if 0 <= i < len(vs)]
        vs.pop(max(cand, key=lambda i: vs[i][1]))
    return vs


def jenks(xs, k, sample=400):
    """Fisher's exact optimal classes on up to `sample` evenly spaced order statistics."""
    n = len(xs)
    pts = xs if n <= sample else [xs[int(i * (n - 1) / (sample - 1))] for i in range(sample)]
    m = len(pts)
    k = min(k, m)
    p1 = [0.0]
    p2 = [0.0]
    for x in pts:
        p1.append(p1[-1] + x)
        p2.append(p2[-1] + x * x)

    def sse(i, j):  # pts[i:j]
        c = j - i
        s = p1[j] - p1[i]
        return (p2[j] - p2[i]) - s * s / c

    INF = float("inf")
    dp = [[INF] * (m + 1) for _ in range(k + 1)]
    back = [[0] * (m + 1) for _ in range(k + 1)]
    dp[0][0] = 0.0
    for c in range(1, k + 1):
        for j in range(c, m + 1):
            best, arg = INF, 0
            for i in range(c - 1, j):
                v = dp[c - 1][i] + sse(i, j)
                if v < best:
                    best, arg = v, i
            dp[c][j], back[c][j] = best, arg
    cuts = []
    j = m
    for c in range(k, 0, -1):
        i = back[c][j]
        if i > 0:
            cuts.append((pts[i - 1] + pts[i]) / 2)
        j = i
    return sorted(cuts)


def segments_report(xs_rows, cuts, outcome_name):
    """xs_rows: list of (x, y or None) sorted by x."""
    edges = [-math.inf] + list(cuts) + [math.inf]
    n = len(xs_rows)
    ys_all = [y for _, y in xs_rows if y is not None]
    rate = outcome_name and is_rate(ys_all)
    out = []
    for i in range(len(edges) - 1):
        seg = [(x, y) for x, y in xs_rows if edges[i] < x <= edges[i + 1]]
        if not seg:
            continue
        xs = [x for x, _ in seg]
        row = [i + 1, len(seg), f"{len(seg) / n * 100:.0f}%", fmt(min(xs)), fmt(max(xs)), fmt(mean(xs))]
        if outcome_name:
            ys = [y for _, y in seg if y is not None]
            row += [fmt(mean(ys), rate) if ys else "?", len(ys)]
        out.append(row)
    headers = ["Segment", "n", "Share", "Min", "Max", "Mean"]
    if outcome_name:
        headers += [f"{outcome_name} ({'rate' if rate else 'mean'})", f"n with {outcome_name}"]
    return table(headers, out)


def cmd_breaks(a):
    rows = load(a.csv, [a.col, a.outcome])
    data, dropped = [], 0
    for r in rows:
        x = num(r[a.col])
        if x is None:
            dropped += 1
            continue
        y = num(r[a.outcome]) if a.outcome else None
        data.append((x, y))
    data.sort(key=lambda t: t[0])
    xs = [x for x, _ in data]
    n = len(xs)
    print(f"**{a.col}**: {n} values used, {dropped} rows dropped for a missing or unreadable value.\n")
    if n < 20:
        sys.exit("Fewer than 20 values; too few to look for breaks.")
    min_side = max(a.min_n, int(n * a.min_share))
    vs = kde_valleys(xs, min_side, a.depth)
    print("## Natural planes (valleys in the distribution)\n")
    if not vs:
        print(f"None. The distribution has one peak, or no dip falls below {a.depth:.0%} of the smaller "
              f"neighboring peak with at least {min_side} values on each side. Any split here is a cut you choose, not a plane in the data.\n")
    else:
        print(table(["Break at", "Valley depth (lower is a cleaner gap)"],
                    [[fmt(c), f"{ratio:.0%} of the smaller neighboring peak"] for c, ratio in vs]))
        print()
        print(segments_report(data, [c for c, _ in vs], a.outcome))
        print()
    if a.k:
        cuts = jenks(xs, a.k)
        m = mean(xs)
        sst = sum((x - m) ** 2 for x in xs)
        edges = [-math.inf] + cuts + [math.inf]
        sse = 0.0
        for i in range(len(edges) - 1):
            seg = [x for x in xs if edges[i] < x <= edges[i + 1]]
            if seg:
                sm = mean(seg)
                sse += sum((x - sm) ** 2 for x in seg)
        gvf = 1 - sse / sst if sst else 1.0
        print(f"## Jenks classes, k = {a.k} (requested)\n")
        print(f"Breaks at {', '.join(fmt(c) for c in cuts)}. Goodness of variance fit {gvf:.2f}. "
              "Jenks always returns k classes, even in data with no gaps, so read these as tidy cuts unless they line up with the valleys above.\n")
        print(segments_report(data, cuts, a.outcome))


# ---------- step finding (threshold and changepoints) ----------

def prefix(ys):
    p1, p2 = [0.0], [0.0]
    for y in ys:
        p1.append(p1[-1] + y)
        p2.append(p2[-1] + y * y)
    return p1, p2


def seg_sse(p1, p2, i, j):
    c = j - i
    s = p1[j] - p1[i]
    return (p2[j] - p2[i]) - s * s / c


def best_split(ys, xs, min_n):
    """Best single cut (index c: left = ys[:c]) by squared-error reduction; cuts only between distinct xs."""
    n = len(ys)
    p1, p2 = prefix(ys)
    total = seg_sse(p1, p2, 0, n)
    best, arg = -1.0, None
    for c in range(min_n, n - min_n + 1):
        if xs[c - 1] == xs[c]:
            continue
        red = total - seg_sse(p1, p2, 0, c) - seg_sse(p1, p2, c, n)
        if red > best:
            best, arg = red, c
    return arg, best, total


def linear_sse(xs, ys):
    n = len(xs)
    mx, my = mean(xs), mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return sum((y - my) ** 2 for y in ys), 0.0
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a0 = my - b * mx
    return sum((y - a0 - b * x) ** 2 for x, y in zip(xs, ys)), b


def locate(sx, sy, min_n, rng, reps=200):
    """Bootstrap the cut location: 5th and 95th percentile of where the best cut lands."""
    pairs = list(zip(sx, sy))
    spots = []
    for _ in range(reps):
        res = sorted(rng.choice(pairs) for _ in pairs)
        bx = [x for x, _ in res]
        by = [y for _, y in res]
        c, _, _ = best_split(by, bx, min_n)
        if c is not None:
            spots.append((bx[c - 1] + bx[c]) / 2)
    spots.sort()
    if not spots:
        return None, None
    return quantile(spots, 0.05), quantile(spots, 0.95)


def segment(xs, ys, min_n, iters, alpha, max_splits, rng, label=None, unit="unit"):
    """Binary segmentation. Returns (cuts as (index, p, r2 step, r2 line, lo, hi)), notes)."""
    label = label or fmt
    cuts, notes = [], []
    queue = [(0, len(ys))]
    while queue and len(cuts) < max_splits:
        # Work the largest open segment first.
        queue.sort(key=lambda s: s[1] - s[0], reverse=True)
        lo, hi = queue.pop(0)
        sx, sy = xs[lo:hi], ys[lo:hi]
        if len(sy) < 2 * min_n:
            continue
        c, red, total = best_split(sy, sx, min_n)
        if c is None or total == 0:
            continue
        shuffled = list(sy)
        hits = 0
        for _ in range(iters):
            rng.shuffle(shuffled)
            _, r2, _ = best_split(shuffled, sx, min_n)
            if r2 >= red:
                hits += 1
        p = (hits + 1) / (iters + 1)
        step_sse = total - red
        lin_sse, slope = linear_sse(sx, sy)
        span = f"{label(sx[0])} to {label(sx[-1])}"
        if p >= alpha:
            notes.append(f"Range {span}: best cut at {label((sx[c - 1] + sx[c]) / 2)} not distinguishable from shuffled data (p = {p:.3f}).")
            continue
        if step_sse >= lin_sse:
            notes.append(f"Range {span}: the outcome moves gradually (slope {fmt(slope)} per {unit}; "
                         f"a straight line fits as well as a step: R² {1 - lin_sse / total:.2f} vs. {1 - step_sse / total:.2f}). No sharp break.")
            continue
        cuts.append((lo + c, p, 1 - step_sse / total, 1 - lin_sse / total) + locate(sx, sy, min_n, rng))
        queue += [(lo, lo + c), (lo + c, hi)]
    cuts.sort()
    return cuts, notes


def cmd_threshold(a):
    cluster_cols = [c.strip() for c in a.cluster.split(",")] if a.cluster else []
    rows = load(a.csv, [a.driver, a.outcome] + cluster_cols)
    data, dropped = [], 0
    for r in rows:
        x, y = num(r[a.driver]), num(r[a.outcome])
        if x is None or y is None:
            dropped += 1
            continue
        data.append((x, y, tuple(r[c] for c in cluster_cols)))
    n_rows = len(data)
    rate = is_rate([y for _, y, _ in data])
    seg_rows = None
    if cluster_cols:
        g = defaultdict(list)
        for x, y, k in data:
            g[k].append((x, y))
        varies = sum(1 for v in g.values() if len({x for x, _ in v}) > 1)
        pts = sorted((mean([x for x, _ in v]), mean([y for _, y in v]), len(v)) for v in g.values())
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        seg_rows = [p[2] for p in pts]
        n = len(xs)
        unit_name = "+".join(cluster_cols)
        print(f"**{a.outcome}** against **{a.driver}**: {n:,} {unit_name} clusters from {n_rows:,} rows, "
              f"{dropped} rows dropped for a missing or unreadable value. Outcome read as a {'rate' if rate else 'mean'}. "
              f"The driver and outcome are averaged inside each cluster, and the shuffle test moves whole clusters."
              + (f" The driver varies inside {varies} of {n} clusters, so their averages blur it there." if varies else "")
              + "\n")
        min_n = max(a.min_units, int(n * a.min_share))
        count_word = "clusters"
    else:
        data.sort(key=lambda t: t[0])
        xs = [x for x, _, _ in data]
        ys = [y for _, y, _ in data]
        n = len(xs)
        print(f"**{a.outcome}** against **{a.driver}**: {n} rows used, {dropped} dropped for a missing or unreadable value. "
              f"Outcome read as a {'rate' if rate else 'mean'}. No --cluster, so rows are treated as independent; "
              "if rows share a game, event, or player, pass --cluster or the p-values will look smaller than they are.\n")
        min_n = max(a.min_n, int(n * a.min_share))
        count_word = "rows"
    if n < 2 * min_n:
        sys.exit(f"Too few {count_word} for segments of at least {min_n}.")
    rng = random.Random(a.seed)
    cuts, notes = segment(xs, ys, min_n, a.iters, a.alpha, a.max_splits, rng, unit=f"unit of {a.driver}")
    print("## Thresholds\n")
    if not cuts:
        print("None found.\n")
    else:
        print(table(["Threshold", "90% of resamples put it between", "Permutation p", "R² as steps", "R² as a straight line"],
                    [[fmt((xs[c - 1] + xs[c]) / 2), f"{fmt(l)} and {fmt(h)}", f"{p:.3f}", f"{rs:.2f}", f"{rl:.2f}"]
                     for c, p, rs, rl, l, h in cuts]))
        print()
        edges = [0] + [cut[0] for cut in cuts] + [n]
        segrows = []
        for i in range(len(edges) - 1):
            sx, sy = xs[edges[i]:edges[i + 1]], ys[edges[i]:edges[i + 1]]
            if seg_rows is not None:
                nr = sum(seg_rows[edges[i]:edges[i + 1]])
                ntxt = f"{len(sy)} clusters ({nr} rows)"
            else:
                ntxt = str(len(sy))
            segrows.append([i + 1, ntxt, f"{fmt(sx[0])} to {fmt(sx[-1])}", fmt(mean(sy), rate)])
        print(table(["Segment", "n", f"{a.driver} range", f"{a.outcome} ({'rate' if rate else 'mean'})"], segrows))
        print()
    if notes:
        print("Checked and rejected:\n")
        for t in notes:
            print(f"- {t}")
        print()
    print(f"Settings: segments of at least {min_n} {count_word}, {a.iters} shuffles per test"
          + (f" (whole {'+'.join(cluster_cols)} clusters)" if cluster_cols else " (rows)")
          + f", alpha {a.alpha}, seed {a.seed}.")


def period_key(d, period):
    if period == "day":
        return d
    if period == "week":
        return d - timedelta(days=d.weekday())
    if period == "month":
        return d.replace(day=1)
    if period == "quarter":
        return date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)
    return date(d.year, 1, 1)


def next_period(d, period):
    if period == "day":
        return d + timedelta(days=1)
    if period == "week":
        return d + timedelta(days=7)
    if period == "month":
        return date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    if period == "quarter":
        m = d.month + 3
        return date(d.year + (m > 12), (m - 1) % 12 + 1, 1)
    return date(d.year + 1, 1, 1)


def cmd_changepoints(a):
    cluster_cols = [c.strip() for c in a.cluster.split(",")] if a.cluster else []
    rows = load(a.csv, [a.date, a.value] + cluster_cols)
    buckets = defaultdict(list)
    dropped = 0
    per_cluster = defaultdict(list)
    for r in rows:
        d = to_date(r[a.date])
        v = num(r[a.value]) if a.agg != "count" else 1.0
        if d is None or v is None:
            dropped += 1
            continue
        if cluster_cols:
            per_cluster[(period_key(d, a.period), tuple(r[c] for c in cluster_cols))].append(v)
        else:
            buckets[period_key(d, a.period)].append(v)
    n_clusters = None
    if cluster_cols:
        # One value per cluster in each period: its mean (for mean), its sum (for sum), or 1 (for count).
        for (pk, _), vs in per_cluster.items():
            buckets[pk].append({"mean": mean, "sum": sum, "count": lambda _v: 1.0}[a.agg](vs))
        n_clusters = len({k for _, k in per_cluster})
    keys = sorted(buckets)
    if not keys:
        sys.exit("No usable rows.")
    agg = {"mean": mean, "sum": sum, "count": len}[a.agg]
    series = [agg(buckets[k]) for k in keys]
    missing, k = 0, keys[0]
    while k < keys[-1]:
        k = next_period(k, a.period)
        if k not in buckets and k <= keys[-1]:
            missing += 1
    used = sum(len(buckets[k]) for k in keys) if not cluster_cols else sum(len(v) for v in per_cluster.values())
    if cluster_cols:
        print(f"Each {'+'.join(cluster_cols)} cluster is collapsed to one value per {a.period} first "
              f"({n_clusters:,} clusters), so a big cluster counts once. "
              + ("For --agg count, that counts clusters, not rows. " if a.agg == "count" else ""))
    print(f"**{a.value}** by {a.period} ({a.agg}): {len(keys)} periods from {keys[0]} to {keys[-1]}, {used} rows used, "
          f"{dropped} dropped for a missing or unreadable date or value. "
          f"{missing} periods in that span have no rows and are left out, not filled.\n")
    idx = list(range(len(series)))
    rng = random.Random(a.seed)
    def lab(i):
        i = min(len(keys) - 1, max(0, int(math.ceil(i))))
        return str(keys[i])
    cuts, notes = segment(idx, series, a.min_len, a.iters, a.alpha, a.max_changes, rng, label=lab, unit=a.period)
    print("## Change points\n")
    if not cuts:
        print("None found.\n")
    else:
        edges = [0] + [cut[0] for cut in cuts] + [len(series)]
        regs = []
        for i in range(len(edges) - 1):
            s = series[edges[i]:edges[i + 1]]
            ks = keys[edges[i]:edges[i + 1]]
            regs.append([i + 1, f"{ks[0]} to {ks[-1]}", len(s), sum(len(buckets[k]) for k in ks), fmt(mean(s))])
        print(table(["Regime", "Periods", "n periods", "n clusters" if cluster_cols else "n rows", f"Average weekly {a.agg}".replace("weekly", {"day": "daily", "week": "weekly", "month": "monthly", "quarter": "quarterly", "year": "yearly"}[a.period])], regs))
        print()
        print(table(["Shift starts", "90% of resamples put it between", "Permutation p", "R² as steps", "R² as a straight trend"],
                    [[keys[c], f"{lab(l)} and {lab(h)}", f"{p:.3f}", f"{rs:.2f}", f"{rl:.2f}"] for c, p, rs, rl, l, h in cuts]))
        print()
    if notes:
        print("Checked and rejected:\n")
        for t in notes:
            print(f"- {t}")
        print()
    print(f"Settings: regimes of at least {a.min_len} periods, {a.iters} shuffles per test, alpha {a.alpha}, seed {a.seed}. "
          f"Shuffling assumes periods are independent; strong {a.period}-to-{a.period} carryover makes p look smaller than it is.")


# ---------- clusters ----------

def dist2(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b))


def kmeans(pts, k, rng, restarts, iters=100):
    best = None
    for _ in range(restarts):
        cents = [list(rng.choice(pts))]
        while len(cents) < k:
            d = [min(dist2(p, c) for c in cents) for p in pts]
            tot = sum(d)
            if tot == 0:
                cents.append(list(rng.choice(pts)))
                continue
            r = rng.random() * tot
            acc = 0.0
            for p, dv in zip(pts, d):
                acc += dv
                if acc >= r:
                    cents.append(list(p))
                    break
        labels = None
        for _ in range(iters):
            new = [min(range(k), key=lambda j: dist2(p, cents[j])) for p in pts]
            if new == labels:
                break
            labels = new
            for j in range(k):
                mem = [p for p, l in zip(pts, labels) if l == j]
                if mem:
                    cents[j] = [mean(col) for col in zip(*mem)]
        inertia = sum(dist2(p, cents[l]) for p, l in zip(pts, labels))
        if best is None or inertia < best[0]:
            best = (inertia, cents, labels)
    return best[1], best[2]


def silhouette(pts, labels):
    n = len(pts)
    ks = set(labels)
    if len(ks) < 2:
        return -1.0
    total = 0.0
    for i in range(n):
        sums = defaultdict(float)
        cnts = defaultdict(int)
        for j in range(n):
            if i != j:
                d = math.sqrt(dist2(pts[i], pts[j]))
                sums[labels[j]] += d
                cnts[labels[j]] += 1
        own = labels[i]
        if cnts[own] == 0:
            continue
        a_ = sums[own] / cnts[own]
        b_ = min(sums[l] / cnts[l] for l in cnts if l != own)
        total += (b_ - a_) / max(a_, b_) if max(a_, b_) > 0 else 0.0
    return total / n


def best_k(pts, kmin, kmax, rng, restarts):
    scores = {}
    for k in range(kmin, kmax + 1):
        if k >= len(pts):
            break
        _, labels = kmeans(pts, k, rng, restarts)
        scores[k] = silhouette(pts, labels)
    return scores


def cholesky(m):
    d = len(m)
    L = [[0.0] * d for _ in range(d)]
    for i in range(d):
        for j in range(i + 1):
            s = sum(L[i][k] * L[j][k] for k in range(j))
            if i == j:
                L[i][j] = math.sqrt(max(m[i][i] - s, 1e-9))
            else:
                L[i][j] = (m[i][j] - s) / L[j][j]
    return L


def cmd_clusters(a):
    cols = [c.strip() for c in a.cols.split(",") if c.strip()]
    rows = load(a.csv, cols + [a.outcome])
    data, ys, dropped = [], [], 0
    for r in rows:
        v = [num(r[c]) for c in cols]
        if any(x is None for x in v):
            dropped += 1
            continue
        data.append(v)
        ys.append(num(r[a.outcome]) if a.outcome else None)
    n = len(data)
    print(f"**Clusters on {', '.join(cols)}**: {n} rows used, {dropped} dropped for a missing or unreadable value in any of those columns.\n")
    if n < 30:
        sys.exit("Fewer than 30 rows; too few to cluster.")
    mu = [mean(col) for col in zip(*data)]
    sd = [math.sqrt(sum((x - m) ** 2 for x in col) / (n - 1)) or 1.0 for col, m in zip(zip(*data), mu)]
    z = [[(x - m) / s for x, m, s in zip(v, mu, sd)] for v in data]
    rng = random.Random(a.seed)
    fit = z if n <= a.fit_sample else rng.sample(z, a.fit_sample)
    sil_pts = fit if len(fit) <= a.sil_sample else rng.sample(fit, a.sil_sample)
    scores = best_k(sil_pts, a.k_min, a.k_max, rng, a.restarts)
    k = max(scores, key=scores.get)
    # Reference: one Gaussian blob with the same correlations. Structure has to beat it.
    d = len(cols)
    corr = [[mean([p[i] * p[j] for p in z]) * n / (n - 1) for j in range(d)] for i in range(d)]
    L = cholesky(corr)
    refs = []
    for _ in range(a.refs):
        g = []
        for _ in range(len(sil_pts)):
            e = [rng.gauss(0, 1) for _ in range(d)]
            g.append([sum(L[i][t] * e[t] for t in range(i + 1)) for i in range(d)])
        refs.append(max(best_k(g, a.k_min, a.k_max, rng, max(1, a.restarts // 3)).values()))
    bar = max(refs) + a.margin
    print(table(["k", "Silhouette"], [[kk, f"{s:.2f}"] for kk, s in scores.items()]))
    print(f"\nBest k = {k}, silhouette {scores[k]:.2f}. One featureless blob with the same correlations scores up to "
          f"{max(refs):.2f} over {a.refs} draws; real structure needs at least {bar:.2f}.\n")
    if scores[k] < bar:
        print("No clusters worth naming: these columns look like one continuous cloud. "
              "Any grouping here is a cut you choose, not a plane in the data.")
        return
    cents, _ = kmeans(fit, k, rng, a.restarts)
    labels = [min(range(k), key=lambda j: dist2(p, cents[j])) for p in z]
    rate = a.outcome and is_rate([y for y in ys if y is not None])
    out = []
    for j in sorted(range(k), key=lambda j: -labels.count(j)):
        idx = [i for i, l in enumerate(labels) if l == j]
        if not idx:
            continue
        cells = []
        traits = []
        for c, col in enumerate(cols):
            vals = [data[i][c] for i in idx]
            cells.append(f"{fmt(mean(vals))} ({fmt(min(vals))} to {fmt(max(vals))})")
            zm = mean([z[i][c] for i in idx])
            if abs(zm) >= 0.5:
                traits.append(f"{'high' if zm > 0 else 'low'} {col} ({zm:+.1f} sd)")
        row = [len(out) + 1, len(idx), f"{len(idx) / n * 100:.0f}%"] + cells + ["; ".join(traits) or "near the middle"]
        if a.outcome:
            yv = [ys[i] for i in idx if ys[i] is not None]
            row.append(f"{fmt(mean(yv), rate)} (n={len(yv)})" if yv else "?")
        out.append(row)
    headers = ["Cluster", "n", "Share"] + [f"{c} mean (range)" for c in cols] + ["Stands out for"]
    if a.outcome:
        headers.append(a.outcome)
    print(table(headers, out))
    print(f"\nSettings: z-scored columns, k-means++ with {a.restarts} starts, fit on {len(fit)} rows, "
          f"silhouette on {len(sil_pts)}, seed {a.seed}.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("breaks", help="valleys in one numeric column")
    b.add_argument("csv")
    b.add_argument("--col", required=True)
    b.add_argument("--outcome", help="optional column to summarize per segment")
    b.add_argument("--k", type=int, help="also show Jenks classes for this k")
    b.add_argument("--depth", type=float, default=0.5, help="valley must fall below this share of the smaller peak (default 0.5)")
    b.add_argument("--min-n", type=int, default=20)
    b.add_argument("--min-share", type=float, default=0.03)
    b.set_defaults(fn=cmd_breaks)

    t = sub.add_parser("threshold", help="where the outcome jumps along a numeric driver")
    t.add_argument("csv")
    t.add_argument("--driver", required=True)
    t.add_argument("--outcome", required=True)
    t.add_argument("--min-n", type=int, default=30)
    t.add_argument("--min-share", type=float, default=0.05)
    t.add_argument("--max-splits", type=int, default=2)
    t.add_argument("--min-units", type=int, default=10, help="with --cluster, fewest clusters in a segment (default 10)")
    t.add_argument("--alpha", type=float, default=0.01)
    gemcore.add_common_args(t)
    t.add_argument("--iterations", type=int, dest="iters", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    t.set_defaults(fn=cmd_threshold, iters=199)

    c = sub.add_parser("changepoints", help="shifts in level over time")
    c.add_argument("csv")
    c.add_argument("--date", required=True)
    c.add_argument("--value", required=True)
    c.add_argument("--period", choices=["day", "week", "month", "quarter", "year"], default="week")
    c.add_argument("--agg", choices=["mean", "sum", "count"], default="mean")
    c.add_argument("--min-len", type=int, default=5, help="fewest periods in a regime")
    c.add_argument("--max-changes", type=int, default=3)
    c.add_argument("--alpha", type=float, default=0.01)
    gemcore.add_common_args(c)
    c.add_argument("--iterations", type=int, dest="iters", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    c.set_defaults(fn=cmd_changepoints, iters=199)

    k = sub.add_parser("clusters", help="k-means groups across a few numeric columns")
    k.add_argument("csv")
    k.add_argument("--cols", required=True, help="comma-separated numeric columns")
    k.add_argument("--outcome", help="optional column to summarize per cluster")
    k.add_argument("--k-min", type=int, default=2)
    k.add_argument("--k-max", type=int, default=6)
    k.add_argument("--restarts", type=int, default=6)
    k.add_argument("--fit-sample", type=int, default=3000)
    k.add_argument("--sil-sample", type=int, default=400)
    k.add_argument("--refs", type=int, default=3, help="Gaussian reference draws")
    k.add_argument("--margin", type=float, default=0.1)
    k.add_argument("--seed", type=int, default=7)
    k.set_defaults(fn=cmd_clusters)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
