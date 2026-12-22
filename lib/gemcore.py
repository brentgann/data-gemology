"""Shared helpers for the data-gemology scripts. Python 3.9+ standard library only.

Import from a skill script (skills/<name>/scripts/<script>.py) with:

    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
    import gemcore

parents[0] is scripts/, [1] is the skill folder, [2] is skills/, [3] is the repo root.

What lives here:

- read_csv, to_number, parse_datetime: reading values the way real files write them.
- profile_columns, classify_columns, parse_roles: what kind of column each one is,
  so a check only runs where it means something.
- detect_shape, iter_series: one row per time point, many, or no time order.
- cluster_key, group_diff_bootstrap, cluster_bootstrap, cluster_permutation_test:
  resampling at the level of the independent unit (game, event, player), not the row.
- gap_verdict, suggest_min_effect: a difference only counts when it clears noise
  and a minimum size.
- n_label, fmt_value, fmt_count: honest counts and numbers printed in full.
- Skipped: a record of what wasn't checked, kept apart from "no findings".
- add_common_args: --cluster, --roles, --min-effect, --seed, --iters.
"""

import csv
import math
import random
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from operator import itemgetter

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))

ROLES = (
    "id", "boolean", "count", "bounded", "signed", "category",
    "datetime", "measure", "text", "constant", "empty",
)

BLANKS = frozenset({"", "na", "n/a", "null", "none", "nan", "-", "--", "?"})
TRUE_TOKENS = frozenset({"1", "true", "t", "yes", "y"})
FALSE_TOKENS = frozenset({"0", "false", "f", "no", "n"})
BOOL_TOKENS = TRUE_TOKENS | FALSE_TOKENS | {"1.0", "0.0"}


# ---------------------------------------------------------------- reading

def read_csv(path):
    """Read a CSV (utf-8-sig, so a BOM is dropped). Returns (rows, columns).

    rows is a list of dicts keyed by column name. Values stay strings.
    Short rows get "" for missing cells; extra cells in long rows are dropped
    and counted in the third element of the return only if you call
    read_csv_with_ragged.
    """
    rows, cols, _ = read_csv_with_ragged(path)
    return rows, cols


def read_csv_with_ragged(path):
    """Like read_csv, but also returns how many rows had the wrong cell count."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        try:
            header = next(reader)
        except StopIteration:
            return [], [], 0
        cols = [h.strip() for h in header]
        width = len(cols)
        rows = []
        ragged = 0
        for rec in reader:
            if not rec:
                continue
            if len(rec) != width:
                ragged += 1
                if len(rec) < width:
                    rec = rec + [""] * (width - len(rec))
                else:
                    rec = rec[:width]
            rows.append(dict(zip(cols, rec)))
    return rows, cols, ragged


def is_blank(s):
    return s is None or s.strip().lower() in BLANKS


_NUM_STRIP = re.compile(r"[,$%\s]")


def to_number(s):
    """Parse a cell as a float, or None.

    Accepts 1,000.50, $12, 45%, true/false/yes/no (as 1/0). The % sign is
    dropped, not divided: "45%" is 45.0.
    """
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    v = s.strip()
    if not v:
        return None
    low = v.lower()
    if low in BLANKS:
        return None
    if low in TRUE_TOKENS and not low[0].isdigit():
        return 1.0
    if low in FALSE_TOKENS and not low[0].isdigit():
        return 0.0
    try:
        x = float(v)
    except ValueError:
        try:
            x = float(_NUM_STRIP.sub("", v))
        except ValueError:
            return None
    if math.isnan(x) or math.isinf(x):
        return None
    return x


# ISO 8601: date, optional time, optional fraction (any digits), optional Z or offset.
_ISO = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})"
    r"(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:[.,](\d{1,9}))?)?)?"
    r"\s*(Z|[+-]\d{2}(?::?\d{2})?)?$"
)
_YMD_SLASH = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?$")
_MDY_SLASH = re.compile(
    r"^(\d{1,2})/(\d{1,2})/(\d{4})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?)?$"
)


def parse_datetime(s):
    """Parse a date or timestamp string. Returns a naive datetime, or None.

    Handles:
      2025-08-23, 2025-08-23 16:00, 2025-08-23T16:00:00,
      2025-08-23T16:00:00.000Z (milliseconds, microseconds, or nanoseconds),
      2025-08-23T16:00:00-05:00 and +0530 offsets,
      2025/08/23, 8/23/2025, 8/23/2025 4:05 PM.
    Times with an offset or Z are converted to UTC and returned without tzinfo,
    so every result can be compared with every other. Day-first dates
    (23/08/2025) are read month-first when ambiguous; read-the-rough warns.
    """
    if s is None:
        return None
    if isinstance(s, datetime):
        return s
    v = s.strip()
    if not v or len(v) < 8:
        return None
    m = _ISO.match(v)
    if m:
        y, mo, d, hh, mi, ss, frac, tz = m.groups()
        try:
            micro = int((frac or "0")[:6].ljust(6, "0"))
            dt = datetime(int(y), int(mo), int(d), int(hh or 0), int(mi or 0), int(ss or 0), micro)
        except ValueError:
            return None
        if tz and tz != "Z":
            sign = 1 if tz[0] == "+" else -1
            digits = tz[1:].replace(":", "")
            oh = int(digits[:2])
            om = int(digits[2:4]) if len(digits) >= 4 else 0
            dt = dt - sign * timedelta(hours=oh, minutes=om)
        return dt
    m = _YMD_SLASH.match(v)
    if m:
        y, mo, d, hh, mi, ss = m.groups()
        try:
            return datetime(int(y), int(mo), int(d), int(hh or 0), int(mi or 0), int(ss or 0))
        except ValueError:
            return None
    m = _MDY_SLASH.match(v)
    if m:
        mo, d, y, hh, mi, ss, ampm = m.groups()
        h = int(hh or 0)
        if ampm:
            h = h % 12 + (12 if ampm.lower() == "pm" else 0)
        try:
            return datetime(int(y), int(mo), int(d), h, int(mi or 0), int(ss or 0))
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------- column roles

_ID_NAME = re.compile(r"(^|[_\s.])(id|uuid|guid)$|[a-z0-9]Id$|ID$|^id[_\s]", re.I)
_ID_NAME_STRICT_CASE = re.compile(r"[a-z0-9]Id$|ID$")
_ENTITY_NAME = re.compile(
    r"^(event|game|match|player|team|venue|store|customer|user|account|order|invoice|ticket|"
    r"session|transaction|sku|member|patient|student|course|layout)(_?(no|num|number|code))?$"
    r"|(_no|_num|_number|_code)$",
    re.I,
)
_YEAR_NAME = re.compile(r"(^|[_\s])(year|season|yr|vintage)($|[_\s])|^(year|season)", re.I)
_ORDINAL_NAME = re.compile(
    r"(^|[_\s])(month|week|wk|round|rnd|day|weekday|dow|hole|holes|quarter|qtr|period|"
    r"inning|half|rank|ranking|seed|tier|level|grade|par)($|[_\s])|^(month|week|round|hole|quarter|period|rank)",
    re.I,
)
_BOUNDED_NAME = re.compile(
    r"pct|percent|perc|share|rate|ratio|prob|probability|humidity|cover|coverage|fraction|proportion",
    re.I,
)


class ColumnProfile:
    """Summary of one column, built from its distinct values (fast)."""

    __slots__ = (
        "name", "n", "n_blank", "n_nonblank", "distinct", "distinct_ratio",
        "numeric_share", "is_integer", "min", "max", "neg_share", "pos_share",
        "zero_share", "datetime_share", "has_percent", "mean_len", "has_space",
        "top", "values_numeric",
    )

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__slots__ if k != "values_numeric"}


def profile_columns(rows, cols, sample_distinct=2000):
    """Profile every column. Returns {col: ColumnProfile}.

    Works on each column's Counter of distinct values, so it costs one C-speed
    pass per column plus work proportional to distinct values, not rows.
    Numeric parsing runs on every distinct value up to sample_distinct, then on
    a deterministic sample of the rest (weights come from the counts, so shares
    are still shares of rows).
    """
    out = {}
    n = len(rows)
    for c in cols:
        counts = Counter(map(itemgetter(c), rows)) if n else Counter()
        p = ColumnProfile()
        p.name = c
        p.n = n
        blank = 0
        nonblank_items = []
        for v, k in counts.items():
            if v is None or v.strip().lower() in BLANKS:
                blank += k
            else:
                nonblank_items.append((v, k))
        p.n_blank = blank
        p.n_nonblank = n - blank
        p.distinct = len(nonblank_items)
        p.distinct_ratio = (p.distinct / p.n_nonblank) if p.n_nonblank else 0.0
        nonblank_items.sort(key=lambda t: -t[1])
        p.top = nonblank_items[:5]

        items = nonblank_items
        if len(items) > sample_distinct:
            step = len(items) / sample_distinct
            items = [items[int(i * step)] for i in range(sample_distinct)]
        weight = sum(k for _, k in items) or 1

        num_w = 0
        int_all = True
        mn = math.inf
        mx = -math.inf
        neg_w = pos_w = zero_w = 0
        dt_w = 0
        pct = False
        len_w = 0
        space = False
        nums = []
        for v, k in items:
            x = to_number(v)
            sv = v.strip()
            len_w += len(sv) * k
            if " " in sv:
                space = True
            if x is not None and not (sv.lower() in BOOL_TOKENS and not sv[0].isdigit()):
                num_w += k
                if sv.endswith("%"):
                    pct = True
                if abs(x) < 1e15 and x != int(x):
                    int_all = False
                if x < mn:
                    mn = x
                if x > mx:
                    mx = x
                if x < 0:
                    neg_w += k
                elif x > 0:
                    pos_w += k
                else:
                    zero_w += k
                nums.append((x, k))
            elif any(ch in sv for ch in "-/:T") and parse_datetime(sv) is not None:
                dt_w += k
        p.numeric_share = num_w / weight
        p.is_integer = bool(nums) and int_all
        p.min = None if mn is math.inf else mn
        p.max = None if mx is -math.inf else mx
        p.neg_share = neg_w / num_w if num_w else 0.0
        p.pos_share = pos_w / num_w if num_w else 0.0
        p.zero_share = zero_w / num_w if num_w else 0.0
        p.datetime_share = dt_w / weight
        p.has_percent = pct
        p.mean_len = len_w / weight
        p.has_space = space
        p.values_numeric = nums
        out[c] = p
    return out


def classify_columns(rows, cols, overrides=None, profiles=None):
    """Give every column one role. Returns {col: role}.

    Rules, in order (first match wins). Shares are of non-blank rows.

    empty     no non-blank values.
    constant  one distinct value.
    boolean   at most two distinct values, all from 0/1/true/false/t/f/yes/no/y/n.
              Zero in a boolean is a value, never a sentinel.
    datetime  at least 95% parse with parse_datetime (needs a - / : or T, so a
              bare 2025 is not a date).
    Numeric columns (at least 95% parse as numbers):
      id        the name looks like an ID (id, *_id, fooId, ID, uuid) and the
                values are whole numbers; or the name is an entity noun (event,
                game, player, team, venue, store, customer, user, order, sku,
                layout, and similar) or ends in _no/_num/_number/_code, with
                whole non-negative values; or whole numbers with 6+ digits that
                are 100% distinct across 50+ rows. IDs are labels: no heaping,
                variance, Benford, smoothing, or coverage checks. Columns that
                are IDs by meaning but not by name (a 'pdga' member number) need
                --roles pdga=id.
      signed    checked before the label rules below: negative values make up at
                least 5% and positive values at least 5% (a measure that runs
                both sides of zero, like a margin or to_par), or negatives make
                up at least 20%. Small negatives such as -1 and -9 are ordinary
                values here, not sentinels.
      category  whole numbers that are labels rather than amounts:
                - year-like: the name says year or season, or every value is a
                  whole number from 1850 to 2100 with at most 200 distinct values.
                  Years are time labels, so low variance or heaping in them means
                  nothing. Treat them as categories (use them to group or as a
                  coarse time axis), never as measures.
                - ordinal: the name says month, week, round, hole, quarter, period,
                  rank, seed, tier, par, and so on, with at most 60 distinct values.
                - any whole-number column with 12 or fewer distinct values.
      bounded   every value is in [0, 1] and at least one is fractional (a
                probability or share); or every value is in [0, 100] and the name
                says pct, percent, share, rate, prob, humidity, cover, and so on,
                or the values carry a % sign. Values at 0 or at the bound are real
                limits, not sentinels, and Benford never applies.
      count     whole numbers, none negative (points, attendance, strokes,
                ratings). Counts are measures with a floor at zero.
      measure   any other numeric column.
    Text columns:
      id        the name looks like an ID; or 98% or more distinct across 50+
                rows with no spaces and a mean length of 40 or less (keys,
                hashes, slugs).
      text      more than 50% distinct and a mean length over 20 (free text).
      category  everything else (names, labels, codes, including team names with
                hundreds of values).

    overrides is {col: role}; it wins over every rule. Use parse_roles to build
    it from a --roles argument.
    """
    overrides = overrides or {}
    profiles = profiles or profile_columns(rows, cols)
    roles = {}
    for c in cols:
        if c in overrides:
            roles[c] = overrides[c]
            continue
        roles[c] = _role_for(c, profiles[c])
    return roles


def _role_for(name, p):
    if p.n_nonblank == 0:
        return "empty"
    if p.distinct == 1:
        return "constant"
    if p.distinct <= 2 and all(v.strip().lower() in BOOL_TOKENS for v, _ in p.top):
        return "boolean"
    if p.datetime_share >= 0.95:
        return "datetime"
    if p.numeric_share >= 0.95:
        id_name = bool(_ID_NAME.search(name))
        if id_name and p.is_integer:
            return "id"
        if (p.is_integer and p.n_nonblank >= 50 and p.distinct_ratio >= 0.999
                and p.min is not None and p.min >= 100000):
            return "id"
        if p.is_integer and _ENTITY_NAME.search(name) and p.min is not None and p.min >= 0:
            return "id"
        if (p.neg_share >= 0.05 and p.pos_share >= 0.05) or p.neg_share >= 0.20:
            return "signed"
        if p.is_integer:
            if _YEAR_NAME.search(name):
                return "category"
            if (p.min is not None and p.min >= 1850 and p.max <= 2100 and p.distinct <= 200):
                return "category"
            if _ORDINAL_NAME.search(name) and p.distinct <= 60:
                return "category"
            if p.distinct <= 12:
                return "category"
        if p.min is not None and p.min >= 0 and p.max <= 1 and not p.is_integer:
            return "bounded"
        if (p.min is not None and p.min >= 0 and p.max <= 100
                and (p.has_percent or _BOUNDED_NAME.search(name))):
            return "bounded"
        if p.is_integer and p.min is not None and p.min >= 0:
            return "count"
        return "measure"
    if _ID_NAME.search(name):
        return "id"
    if p.n_nonblank >= 50 and p.distinct_ratio >= 0.98 and not p.has_space and p.mean_len <= 40:
        return "id"
    if p.distinct_ratio > 0.5 and p.mean_len > 20:
        return "text"
    return "category"


def parse_roles(arg):
    """Parse "col=role,col2=role" (or a list of such strings) into a dict.

    Raises ValueError on an unknown role or a malformed pair.
    """
    if not arg:
        return {}
    parts = arg if isinstance(arg, (list, tuple)) else [arg]
    out = {}
    for part in parts:
        for pair in part.split(","):
            pair = pair.strip()
            if not pair:
                continue
            if "=" not in pair:
                raise ValueError(f"--roles expects col=role, got '{pair}'")
            col, role = (s.strip() for s in pair.rsplit("=", 1))
            if role not in ROLES:
                raise ValueError(f"Unknown role '{role}' for '{col}'. Roles: {', '.join(ROLES)}")
            out[col] = role
    return out


MEASURE_ROLES = frozenset({"count", "measure", "signed", "bounded"})


# ---------------------------------------------------------------- shape

def detect_shape(rows, time_col, entity_cols=None, roles=None, max_collision_share=0.005):
    """Work out whether rows form one time series, a panel, or neither.

    Returns a dict:
      shape        'series'    one row per parsed time value
                   'panel'     many rows share a time value
                   'unordered' no time column, or under 50% of it parses
      entity_cols  for a panel, the columns that make (entity, time) unique or
                   nearly so (given, or searched among id and category columns:
                   singles first, then pairs). Empty if none found.
      collisions   rows sharing (entity, time) with another row, for that choice
      times        distinct time values
      rows         rows with a parsed time
      median_rows_per_time
    Order-based checks (smoothing, fill, interpolation) are only meaningful on a
    series, or within each entity's series of a panel.
    """
    res = {"shape": "unordered", "entity_cols": [], "collisions": 0,
           "times": 0, "rows": 0, "median_rows_per_time": 0}
    if not time_col or not rows:
        return res
    cache = {}
    tvals = []
    for r in rows:
        s = r.get(time_col)
        if s not in cache:
            cache[s] = parse_datetime(s) if s else None
        tvals.append(cache[s])
    parsed = [t for t in tvals if t is not None]
    if len(parsed) < 0.5 * len(rows):
        return res
    per_time = Counter(parsed)
    res["times"] = len(per_time)
    res["rows"] = len(parsed)
    res["median_rows_per_time"] = statistics.median(per_time.values())
    if len(per_time) == len(parsed):
        res["shape"] = "series"
        return res
    res["shape"] = "panel"
    idx = [i for i, t in enumerate(tvals) if t is not None]

    def collisions(cols_):
        seen = Counter((tvals[i],) + tuple(rows[i].get(c, "") for c in cols_) for i in idx)
        return sum(k for k in seen.values() if k > 1)

    if entity_cols:
        res["entity_cols"] = list(entity_cols)
        res["collisions"] = collisions(entity_cols)
        return res
    if roles is None:
        roles = classify_columns(rows, [c for c in rows[0].keys() if c != time_col])
    cands = [c for c, r in roles.items() if c != time_col and r in ("id", "category", "boolean")]
    limit = max(1, int(max_collision_share * len(idx)))
    best = None
    for c in cands:
        k = collisions([c])
        if best is None or k < best[1]:
            best = ([c], k)
        if k == 0:
            break
    if best and best[1] > limit:
        cands2 = [c for c in cands if roles.get(c) in ("id", "category")][:25]
        for i, a in enumerate(cands2):
            for b in cands2[i + 1:]:
                k = collisions([a, b])
                if k < best[1]:
                    best = ([a, b], k)
                if k == 0:
                    break
            if best[1] == 0:
                break
    if best and best[1] <= limit:
        res["entity_cols"], res["collisions"] = best
    elif best:
        res["collisions"] = best[1]
    return res


def iter_series(rows, time_col, entity_cols=None):
    """Yield (entity_key, rows_sorted_by_time) for each entity.

    With no entity_cols the whole table is one series with key (). Rows whose
    time doesn't parse are left out.
    """
    groups = defaultdict(list)
    cache = {}
    ecols = list(entity_cols or [])
    for r in rows:
        s = r.get(time_col)
        if s not in cache:
            cache[s] = parse_datetime(s) if s else None
        t = cache[s]
        if t is None:
            continue
        groups[tuple(r.get(c, "") for c in ecols)].append((t, r))
    for key in sorted(groups, key=str):
        seq = groups[key]
        seq.sort(key=itemgetter(0))
        yield key, [r for _, r in seq]


# ---------------------------------------------------------------- clusters and noise

def cluster_key(spec):
    """Turn a --cluster value into a row -> key function, or None.

    spec may be None, a column name, "col1,col2", a list of columns, or a callable.
    """
    if spec is None or spec == "" or spec == []:
        return None
    if callable(spec):
        return spec
    cols = [c.strip() for c in spec.split(",")] if isinstance(spec, str) else list(spec)
    if len(cols) == 1:
        c = cols[0]
        return lambda r: r.get(c, "")
    return lambda r: tuple(r.get(c, "") for c in cols)


def _cluster_name(spec):
    if spec is None:
        return "rows"
    if callable(spec):
        return "clusters"
    name = spec if isinstance(spec, str) else "+".join(spec)
    return name


def _plural(word, k):
    if k == 1:
        return word
    if word.endswith("s"):
        return word
    if word.endswith("y") and len(word) > 1 and word[-2] not in "aeiou":
        return word[:-1] + "ies"
    return word + "s"


def fmt_count(k):
    return f"{int(k):,}"


def n_label(rows, cluster=None, unit_name=None):
    """'388 events (7,325 rows)' or '7,325 rows' when there's no cluster."""
    n = len(rows)
    if cluster is None:
        return f"{fmt_count(n)} {_plural('row', n)}"
    keyf = cluster_key(cluster)
    k = len({keyf(r) for r in rows})
    word = unit_name or _cluster_name(cluster)
    return f"{fmt_count(k)} {_plural(word, k)} ({fmt_count(n)} {_plural('row', n)})"


def _percentile(sorted_vals, q):
    if not sorted_vals:
        return None
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def cluster_bootstrap(rows, stat_fn, cluster=None, iters=2000, seed=7, alpha=0.05):
    """Bootstrap any statistic, resampling whole clusters (or rows if cluster is None).

    stat_fn takes a list of rows and returns a number (or None to skip a draw).
    Returns a dict: estimate, low, high, iters (draws that returned a number),
    unit ('rows' or the cluster name), n_units, note.

    This generic version rebuilds the row list every draw, so it costs about
    iters x rows. For a two-group difference in means or rates use
    group_diff_bootstrap, which is far faster.
    """
    keyf = cluster_key(cluster)
    rng = random.Random(seed)
    est = stat_fn(rows)
    if keyf is None:
        units = [[r] for r in rows]
        unit = "rows"
        note = "Resampled rows: no --cluster given, so rows are treated as independent."
    else:
        g = defaultdict(list)
        for r in rows:
            g[keyf(r)].append(r)
        units = list(g.values())
        unit = _cluster_name(cluster)
        note = f"Resampled whole {_plural(unit, 2)}."
    m = len(units)
    draws = []
    for _ in range(iters):
        sample = []
        for _ in range(m):
            sample.extend(units[rng.randrange(m)])
        v = stat_fn(sample)
        if v is not None:
            draws.append(v)
    draws.sort()
    return {
        "estimate": est,
        "low": _percentile(draws, alpha / 2),
        "high": _percentile(draws, 1 - alpha / 2),
        "iters": len(draws), "unit": unit, "n_units": m, "note": note,
    }


def _group_sums(rows, group_col, outcome, a, b, keyf):
    """Per-unit [sum_a, n_a, sum_b, n_b]. Rows with an unreadable outcome are skipped."""
    units = defaultdict(lambda: [0.0, 0, 0.0, 0])
    skipped = 0
    for i, r in enumerate(rows):
        g = r.get(group_col)
        if g != a and g != b:
            continue
        y = to_number(r.get(outcome)) if not callable(outcome) else outcome(r)
        if y is None:
            skipped += 1
            continue
        k = keyf(r) if keyf else i
        u = units[k]
        if g == a:
            u[0] += y
            u[1] += 1
        else:
            u[2] += y
            u[3] += 1
    return list(units.values()), skipped


def _diff_from(units_iter):
    sa = na = sb = nb = 0
    for u in units_iter:
        sa += u[0]
        na += u[1]
        sb += u[2]
        nb += u[3]
    if na == 0 or nb == 0:
        return None
    return sa / na - sb / nb


def group_diff_bootstrap(rows, group_col, outcome, a, b, cluster=None, iters=2000, seed=7, alpha=0.05):
    """Mean (or rate) of group a minus group b, with a bootstrap interval.

    outcome is a column name (parsed with to_number, so 0/1/true/false give a
    rate) or a callable row -> number. Resamples whole clusters when cluster is
    given, rows otherwise. Uses per-unit sums, so each draw costs O(units).
    Returns a dict like cluster_bootstrap plus n_a, n_b (rows) and skipped.
    """
    keyf = cluster_key(cluster)
    units, skipped = _group_sums(rows, group_col, outcome, a, b, keyf)
    est = _diff_from(units)
    rng = random.Random(seed)
    m = len(units)
    draws = []
    for _ in range(iters):
        d = _diff_from(units[rng.randrange(m)] for _ in range(m))
        if d is not None:
            draws.append(d)
    draws.sort()
    na = sum(u[1] for u in units)
    nb = sum(u[3] for u in units)
    unit = "rows" if keyf is None else _cluster_name(cluster)
    return {
        "estimate": est,
        "low": _percentile(draws, alpha / 2),
        "high": _percentile(draws, 1 - alpha / 2),
        "iters": len(draws), "unit": unit, "n_units": m,
        "n_a": na, "n_b": nb, "skipped": skipped,
        "note": ("Resampled rows: no --cluster given, so rows are treated as independent."
                 if keyf is None else f"Resampled whole {_plural(unit, 2)}."),
    }


def cluster_permutation_test(rows, group_col, outcome, a, b, cluster=None, iters=2000, seed=7):
    """Two-sided permutation test for (mean of a) - (mean of b).

    How labels are shuffled:
      - no cluster: shuffle the group labels across rows.
      - every cluster holds one group only (the group was assigned per game,
        event, or player): shuffle labels between whole clusters.
      - clusters hold both groups (a within-cluster comparison): shuffle labels
        within each cluster, which keeps cluster effects out of the test.
    Returns a dict: diff, p, iters, scheme (one of 'rows', 'between clusters',
    'within clusters'), n_units, note.
    """
    keyf = cluster_key(cluster)
    rng = random.Random(seed)
    recs = []
    for i, r in enumerate(rows):
        g = r.get(group_col)
        if g != a and g != b:
            continue
        y = to_number(r.get(outcome)) if not callable(outcome) else outcome(r)
        if y is None:
            continue
        recs.append((keyf(r) if keyf else i, g == a, y))
    if not recs:
        return {"diff": None, "p": None, "iters": 0, "scheme": "rows", "n_units": 0,
                "note": "No rows in either group."}

    def diff(labels, ys):
        sa = na = sb = nb = 0
        for is_a, y in zip(labels, ys):
            if is_a:
                sa += y
                na += 1
            else:
                sb += y
                nb += 1
        if na == 0 or nb == 0:
            return None
        return sa / na - sb / nb

    ys = [y for _, _, y in recs]
    labels = [l for _, l, _ in recs]
    observed = diff(labels, ys)
    if observed is None:
        return {"diff": None, "p": None, "iters": 0, "scheme": "rows", "n_units": len(recs),
                "note": "One group is empty."}

    if keyf is None:
        scheme = "rows"
        n_units = len(recs)

        def shuffled():
            lab = labels[:]
            rng.shuffle(lab)
            return lab
    else:
        by_unit = defaultdict(list)
        for pos, (k, l, _) in enumerate(recs):
            by_unit[k].append(pos)
        n_units = len(by_unit)
        unit_label = {}
        mixed = False
        for k, poss in by_unit.items():
            ls = {labels[p] for p in poss}
            if len(ls) > 1:
                mixed = True
                break
            unit_label[k] = labels[poss[0]]
        if not mixed:
            scheme = "between clusters"
            keys = list(by_unit)
            ulabels = [unit_label[k] for k in keys]

            def shuffled():
                ul = ulabels[:]
                rng.shuffle(ul)
                lab = [False] * len(recs)
                for k, l in zip(keys, ul):
                    for p in by_unit[k]:
                        lab[p] = l
                return lab
        else:
            scheme = "within clusters"

            def shuffled():
                lab = labels[:]
                for poss in by_unit.values():
                    sub = [labels[p] for p in poss]
                    rng.shuffle(sub)
                    for p, l in zip(poss, sub):
                        lab[p] = l
                return lab

    extreme = 0
    done = 0
    for _ in range(iters):
        d = diff(shuffled(), ys)
        if d is None:
            continue
        done += 1
        if abs(d) >= abs(observed) - 1e-12:
            extreme += 1
    p = (extreme + 1) / (done + 1) if done else None
    unit = "rows" if keyf is None else _cluster_name(cluster)
    return {"diff": observed, "p": p, "iters": done, "scheme": scheme, "n_units": n_units,
            "unit": unit,
            "note": {"rows": "Shuffled labels across rows: rows treated as independent.",
                     "between clusters": f"Shuffled labels between whole {_plural(unit, 2)}.",
                     "within clusters": f"Shuffled labels within each {unit}."}[scheme]}


DEFAULT_MIN_EFFECT = 0.0


def gap_verdict(diff, ci_low, ci_high, min_effect=None):
    """'real' or 'within noise'.

    A gap is real only when the interval excludes zero AND |diff| is at least
    min_effect. min_effect defaults to 0 (interval alone decides); scripts
    should pass suggest_min_effect(...) or the user's --min-effect. Missing
    numbers give 'within noise', never 'real'.
    """
    if diff is None or ci_low is None or ci_high is None:
        return "within noise"
    me = DEFAULT_MIN_EFFECT if min_effect is None else abs(min_effect)
    excludes_zero = ci_low > 0 or ci_high < 0
    return "real" if excludes_zero and abs(diff) >= me else "within noise"


def suggest_min_effect(values):
    """A default smallest gap worth calling, from the outcome's values.

    0/1 outcomes (rates): 0.02, two percentage points.
    Anything else: a tenth of the standard deviation (0 if fewer than 2 values).
    Print it in the output so the user can override with --min-effect.
    """
    xs = [v for v in (to_number(x) if not isinstance(x, (int, float)) else float(x) for x in values)
          if v is not None]
    if not xs:
        return 0.0
    if all(x in (0.0, 1.0) for x in xs):
        return 0.02
    if len(xs) < 2:
        return 0.0
    return 0.1 * statistics.pstdev(xs)


# ---------------------------------------------------------------- formatting

def fmt_value(v, role=None):
    """Print a value without scientific notation.

    IDs and whole numbers print in full ('401756846', never '4.0e+08').
    Other floats get up to 4 significant decimals, trailing zeros dropped.
    Strings pass through unchanged. None prints as '' (blank).
    """
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, str):
        return v
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return str(v)
        if role == "id" or (v == int(v) and abs(v) < 1e18):
            return str(int(v))
        a = abs(v)
        if a >= 1000:
            s = f"{v:.1f}"
        elif a >= 1:
            s = f"{v:.3f}"
        elif a >= 0.001:
            s = f"{v:.4f}"
        else:
            s = f"{v:.8f}"
        s = s.rstrip("0").rstrip(".") if "." in s else s
        return s if s not in ("-0", "") else "0"
    return str(v)


class Skipped:
    """What wasn't checked, and why. Render it as its own section.

    A column that was skipped by a check must never also be listed under
    'no findings'. Use was_skipped(col) when building that list.
    """

    def __init__(self):
        self.items = []

    def add(self, column, check, reason):
        self.items.append((column, check, reason))

    def __len__(self):
        return len(self.items)

    def __bool__(self):
        return bool(self.items)

    def was_skipped(self, column, check=None):
        return any(c == column and (check is None or k == check) for c, k, _ in self.items)

    def columns(self):
        seen = []
        for c, _, _ in self.items:
            if c not in seen:
                seen.append(c)
        return seen

    def render(self, title="Skipped"):
        if not self.items:
            return ""
        lines = [f"## {title}", "", "| Column | Check | Why |", "|---|---|---|"]
        for c, k, why in self.items:
            lines.append(f"| {c} | {k} | {why} |")
        return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- CLI

def add_common_args(parser):
    """Add the shared options every gemology script understands."""
    parser.add_argument("--cluster", help="column (or col1,col2) holding the independent unit: game, event, player. "
                        "Resampling and counts work at this level.")
    parser.add_argument("--roles", action="append", default=[],
                        help="override column roles: col=role,col2=role. Roles: " + ", ".join(ROLES))
    parser.add_argument("--min-effect", type=float, default=None,
                        help="smallest gap worth calling real (default: 2 points for rates, 0.1 SD for means)")
    parser.add_argument("--seed", type=int, default=7, help="random seed for resampling (default 7)")
    parser.add_argument("--iters", type=int, default=2000, help="resampling iterations (default 2000)")
    return parser
