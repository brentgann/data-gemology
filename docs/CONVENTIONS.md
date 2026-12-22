# Conventions for Skill Scripts

Every script in `skills/*/scripts/` uses the shared module `lib/gemcore.py`. It holds the rules v1.0 got wrong on real data: what kind of column this is, what one row is, what the independent unit is, and when a gap is bigger than noise. Use it instead of writing your own version, so every skill makes the same call.

## Importing

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import gemcore
```

`parents[3]` is the repo root: `scripts/`, then the skill folder, then `skills/`, then the root. Standard library only, Python 3.9 or later. Run scripts with `python3 -I`.

## Reading

- `rows, cols = gemcore.read_csv(path)`: UTF-8 with or without a BOM. Values stay strings. `read_csv_with_ragged` also returns how many rows had the wrong cell count.
- `gemcore.to_number(s)`: reads `1,000.50`, `$12`, `45%` (as 45), and `true`/`false`/`yes`/`no` (as 1 and 0). Blanks and `N/A` give `None`.
- `gemcore.parse_datetime(s)`: ISO 8601 with milliseconds or microseconds and `Z` or an offset (`2025-08-23T16:00:00.000Z`), date-only, `2025/08/23`, `8/23/2025`, `8/23/2025 4:05 PM`. Offsets convert to UTC and come back without tzinfo. A bare `2025` is not a date.

## Column Roles

`roles = gemcore.classify_columns(rows, cols, overrides=gemcore.parse_roles(args.roles))`

| Role | What it is | What checks it gets |
|---|---|---|
| `id` | Labels for rows or entities: `id`, `*_id`, `fooId`, entity nouns like `event` or `player` with whole numbers, or 6+ digit numbers that never repeat | Duplicates and key checks only. Never heaping, variance, Benford, smoothing, coverage, or scale checks |
| `boolean` | Two values from 0/1, true/false, yes/no | Share and blanks. A 0 here is a value, never a sentinel |
| `count` | Whole numbers, none negative | Measure checks, with a floor at zero |
| `bounded` | Probabilities in [0, 1], or 0 to 100 percentages by name or `%` sign | Range checks. The bounds are real limits, not sentinels. No Benford |
| `signed` | Numbers that run both sides of zero: margins, to_par, changes | Measure checks. Small negatives like -1 and -9 are ordinary values |
| `category` | Names, codes, years, seasons, months, weeks, rounds, and whole numbers with 12 or fewer values | Grouping, variants, blanks. Years are labels, so no variance or heaping checks |
| `datetime` | 95% or more parse as dates | Time axis, ranges, gaps |
| `measure` | Any other number | Every numeric check |
| `text` | Free text: mostly distinct and long | Blanks and encoding only |
| `constant`, `empty` | One value, or none | Report once, skip the rest |

The full rules are in the `classify_columns` docstring. When the rules guess wrong, the user fixes it with `--roles pdga=id,wind=signed`, and every script must honor that. Print the roles you used near the top of the output, so the user can see a wrong guess.

`gemcore.profile_columns(rows, cols)` gives the numbers behind each role (distinct count, numeric share, min, max, negative share, top values) if a check needs them.

## What One Row Is

`shape = gemcore.detect_shape(rows, time_col, entity_cols=None, roles=roles)` returns `series` (one row per time), `panel` (many rows share a time, with `entity_cols` that make each row unique), or `unordered`.

Order-based checks (smoothing, forward fill, interpolation, runs) only run on a `series`, or within each entity's own series from `gemcore.iter_series(rows, time_col, entity_cols)`. On a panel with no entity found, skip them and say so. Rows sorted by finishing place within a date are not a time series.

## Independent Units

Rows from the same game, event, or player aren't independent. Every script that counts evidence or resamples takes `--cluster` (from `add_common_args`).

- `gemcore.group_diff_bootstrap(rows, group_col, outcome, a, b, cluster=args.cluster, iters=args.iters, seed=args.seed)`: the difference in means or rates between two groups, with an interval from resampling whole clusters. Fast: each draw costs one pass over the clusters.
- `gemcore.cluster_bootstrap(rows, stat_fn, cluster=...)`: any statistic. Slower, so use fewer `--iters` on big files.
- `gemcore.cluster_permutation_test(rows, group_col, outcome, a, b, cluster=...)`: shuffles labels between whole clusters when each cluster is in one group, and within each cluster when clusters hold both. The result says which.
- `gemcore.n_label(rows, args.cluster)`: prints `388 events (7,325 rows)`. Always show both counts when there's a cluster.

With no `--cluster`, these fall back to rows and their `note` says rows were treated as independent. Print that note.

## When a Gap Is Real

`gemcore.gap_verdict(diff, low, high, min_effect)` returns `real` only when the interval excludes zero and the gap is at least `min_effect`. Everything else is `within noise`. Never print FLIPPED, REVERSAL, BREAKS, or any other verdict word for a gap that's within noise.

The default `min_effect` comes from `gemcore.suggest_min_effect(values)`: 2 percentage points for 0/1 outcomes, a tenth of a standard deviation otherwise. The user overrides it with `--min-effect`. Print the value used.

## Skipped Is Not Clean

```python
skipped = gemcore.Skipped()
skipped.add("homeTeam", "variants", "1,302 distinct values; fuzzy matching capped at 200")
...
print(skipped.render())
```

A column a check didn't run on goes in the Skipped section with the reason. It never appears under "No findings" for that check. Build the no-findings list with `skipped.was_skipped(col, check)`.

## Printing Numbers

`gemcore.fmt_value(v, role)` never prints scientific notation: IDs and whole numbers in full (`401756846`), other floats with a few decimals and trailing zeros dropped. `gemcore.fmt_count(n)` adds thousands separators for counts.

## Common Options

`gemcore.add_common_args(parser)` adds:

| Option | Default | Meaning |
|---|---|---|
| `--cluster` | none | Column or `col1,col2` holding the independent unit |
| `--roles` | none | `col=role,...` overrides; repeatable |
| `--min-effect` | 2 points for rates, 0.1 SD for means | Smallest gap worth calling real |
| `--seed` | 7 | Seed for every resampling step |
| `--iters` | 2000 | Resampling draws |

## Regression Tests

Every defect gets a test that fails on the old behavior and passes on the fix.

1. If the pattern needs new data, add a generator function to `tests/fixtures/make_fixtures.py` and run it. Fixtures are synthetic only: never copy rows from a real dataset into this repo. Recreate the pattern (a margin column with -1, rows sorted by place within a date, a 0.04 gap in noise). Keep each file under about 200 KB, and keep generation deterministic.
2. Add `tests/test_<skill>.py`. Run the script with `subprocess.run([sys.executable, "-I", script, ...], capture_output=True, text=True)` and assert on its output, or import its functions directly.
3. Also add a test that a real effect still comes through, so tightening a rule can't hide everything.
4. Run `python3 -I tests/run_tests.py` (or `python3 -I tests/run_tests.py <skill>`). It exits nonzero on any failure.

`python3 -I tests/bench_gemcore.py` times the shared module on 120,000 rows by 40 columns.
