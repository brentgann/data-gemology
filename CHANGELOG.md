# Changelog

## 1.1.0

Version 1.0 was tested on planted problems. Version 1.1 came from running every skill against two real datasets: 15 seasons of college football games and betting lines, and 7,325 rounds of disc golf at one course. Most of the fixes are false alarms that only showed up on real data.

### Shared

- Added `lib/gemcore.py`, used by every script. It decides what each column is before testing it (an ID, yes/no, a count, a bounded value like a probability, a value that's normally negative like a margin, a category, a date, or a measurement), so checks only run where they make sense. Override any guess with `--roles col=role`.
- Scripts now tell one row per point in time apart from many rows per point in time, and only run time-series checks on the first or within each entity.
- `--cluster` counts games, events, or players instead of rows, for sample sizes, bootstraps, and shuffle tests. Output shows both, like "388 events (7,325 rows)."
- A difference is only called real when its interval excludes zero and it's at least `--min-effect`. Smaller gaps are reported as within noise.
- Columns a script didn't check are listed as skipped, with the reason, never as having no findings.
- Timestamps with milliseconds read correctly, and IDs print in full.
- Added a test suite (`python3 tests/run_tests.py`): 174 tests on synthetic data, one for each defect found on real data and more for the behavior that already worked.

### Skills

- `recut-the-facets`: a slice only counts as flipped when the gap reverses and clears the noise test, and a reversal needs flips in most slices. With three or more groups it names the pair it's comparing, and you can pick another with `--focus` or compare every pair. A rank change in the middle is never a flip. Levels only one group has are shown instead of hidden. New `--baseline-col` compares against an expected value. New verdicts: MOSTLY MIX when the gap shrinks into noise once the mix is held fixed, which outranks "holds," and "holds in direction" for a weaker case. Each slicer gets one summary sentence, starting with the slicer's name, that's safe to repeat as printed. A slice where one group uses only one level (league play scoring everyone in one division) is flagged and left out of the verdict. The kidney stone study now reproduces with the honest result: every slice points the other way, and none of the gaps clears the noise test at 350 patients per treatment.
- `scratch-test`: new within-unit scratch (`--unit-id`) that compares each player or team against themselves, and bootstraps by cluster. A gap that comes from who's in each group now breaks instead of holding. A within-unit gap with too few units to tell is "inconclusive," not "breaks," and each result prints the bar it had to clear. The within-unit scratch only runs when you name the column with `--unit-id`.
- `cleave-the-stone`: shuffle tests by cluster, and a warning that calendar years move January bowl games into the next season.
- `spot-the-synthetic`: far fewer false alarms. Benford's law only runs where it applies, ordinary values like -1 aren't placeholders, and heaping only counts on measured values. New check for the same exact figure repeating for one venue or team.
- `disclose-the-treatments`: smoothing and fill checks only run on real series. New checks for averaged values (quarter-point spreads no book posts) and snapshot columns (a current rating that can't be the rating at the time). It guesses the per-entity column (a player, not a one-row-per-value column) and says how to override it.
- `trace-the-origin`: `--period year`, zeros used to mean "unknown," several steps per column, and nothing called steady unless it was checked. Values still in use at the end of the data don't read as ending, scheduled future rows are counted once and kept out of the checks (`--asof` sets today), and category columns report the values that joined and left, so conference realignment shows up.
- `look-for-inclusions`: about 25 times faster on large files. Catches names that differ by a space or hyphen, zeros that can't be real, far outliers, blanks that trend by year, and one name with two IDs. Scheduled future rows are reported once, as info, not as typos or blanks. Lists take commas.
- `read-the-rough`: keys of three or four columns, and "A determines B" only when it holds with margin.
- `match-the-pair`: comma lists for `--value`, and `--no-sum` for rates and coefficients, compared row by row but kept out of the totals bridge, with a warning when a column looks non-additive.
- `turn-the-gem`: new "against its own baseline" view.
- `grading-report` and `set-the-stone`: counts show clusters and rows, and two new things cap the Cut grade: a slicer that means something different for some rows, and a column holding today's value instead of the value at the time.

## 1.0.0

First release: 12 skills and 9 scripts.
