---
name: cleave-the-stone
description: "Data gemology skill. Find the natural planes in data instead of slicing by the columns someone already chose: gaps and valleys in one numeric column, a threshold where an outcome jumps along a driver, change points where a series shifts level, and clusters across a few numeric columns. Each segment comes back with its n, its range, and how it differs, plus a check against noise so smooth data isn't carved into fake groups. Use when the useful groupings aren't obvious, when someone asks where the cutoff is, when a metric seems to have changed at some point, or before picking bins by hand. Triggers on 'cleave the stone', 'natural breaks', 'where's the cutoff', 'is there a threshold', 'when did this change', 'change point', 'regime shift', 'segment these customers', 'find clusters', 'are there groups in this', 'how should I bin this'. Not for testing whether a known comparison holds across subgroups (use recut-the-facets) or for showing the same data another way (use turn-the-gem)."
---

# Cleave the Stone

A cutter doesn't saw a rough stone wherever they like. They study it for its cleavage planes, the directions the crystal already wants to split, and strike along those. This skill does that for data: it looks for the splits the data itself suggests, instead of the bins, quartiles, or categories someone picked before looking.

## Where it sits

The data gemology workflow runs read-the-rough → look-for-inclusions → spot-the-synthetic → disclose-the-treatments → trace-the-origin → turn-the-gem (the main skill) → cleave-the-stone → recut-the-facets → scratch-test → set-the-stone → grading-report, with match-the-pair any time two sources should agree.

- **Before this:** the data should already be read and checked for flaws (`read-the-rough`, `look-for-inclusions`). A gap in a distribution is often a data problem, like a unit change or a default value, not a real plane.
- **After this:** a cleave finds candidate segments, it doesn't prove them. Hand the new segments to `recut-the-facets` to see whether a comparison holds inside each one, and to `scratch-test` to see whether the finding survives changed assumptions.
- **Alongside:** `turn-the-gem` can show the segments from other angles once they exist.

## The rules

- **Found, not proven.** Every segment is a candidate. Say so in the output, and don't name a segment ("power users," "the March slump") as if it were established.
- **Compute, don't eyeball.** Use the script or code. A break read off a chart by eye isn't a result.
- **Show n.** Every segment shows its count, its range, and its share of the rows.
- **Say every filter.** Rows dropped for missing or unreadable values are counted and reported. Empty values stay empty; nothing is filled in.
- **Check against noise.** Every method below can carve smooth data into tidy pieces. The script tests each split against shuffled or featureless data and reports what it rejected. Report the rejections too.
- **Beware of many cuts.** Running every subcommand on every column will turn up something by chance. Say how many things you tried, and favor the planes with a story behind them.

## The four cuts

Run from the skill directory: `python3 -I scripts/cleave.py <subcommand> ...`. Add `--help` to any subcommand for its options.

**Breaks in one column.** Valleys in the distribution, found with a smoothed density curve (Silverman's bandwidth). A valley counts only if it drops below half of the smaller neighboring peak and leaves enough rows on each side.

```bash
python3 -I scripts/cleave.py breaks orders.csv --col order_value --outcome returned
python3 -I scripts/cleave.py breaks orders.csv --col order_value --k 4
```

`--k` adds Jenks natural-breaks classes for a fixed number of groups. Jenks always returns k classes, even from smooth data, so treat them as tidy cuts unless they line up with the valleys.

**Threshold along a driver.** Where an outcome jumps as a numeric driver rises: churn by tenure, conversion by page load time, defects by machine temperature.

```bash
python3 -I scripts/cleave.py threshold accounts.csv --driver tenure_days --outcome churned
```

If rows come in bunches that share the driver (every round in one event has the same wind, every play in one game the same weather), add `--cluster event` or `--cluster event,round`. The script averages the driver and outcome inside each cluster and shuffles whole clusters, so 7,325 player rounds from 392 event rounds count as 392, not 7,325. Without `--cluster`, rows are treated as independent and the output says so; the p-values then look smaller than they are.

```bash
python3 -I scripts/cleave.py threshold rounds.csv --driver wind --outcome to_par --cluster event,round
```

A split has to beat shuffled data (a permutation test) and fit better than a straight line. If the outcome rises steadily, the script says so instead of inventing a cutoff. Each threshold comes with the range where 90% of resamples put it, so a cutoff of 79.5 with a range of 74.5 to 89.5 reads as "somewhere in the high 70s to 80s," not "exactly 79.5."

**Change points over time.** Where a series shifts to a new level and stays there.

```bash
python3 -I scripts/cleave.py changepoints sales.csv --date order_date --value revenue --period week --agg sum
```

Same tests as thresholds, against the time index. Periods with no rows are counted and left out. The permutation test assumes periods are independent; when one period strongly predicts the next (one week to the next, or one season to the next), p comes out smaller than it should; the footer names the period. Say so when the series is sticky. With `--cluster`, each cluster (an event, a store) is collapsed to one value per period first, so one huge event doesn't outweigh ten small ones.

**Group by season, not calendar year, when the data has seasons.** `--period year` cuts at January 1. College football bowl games and playoffs are played in late December and January, so a calendar year puts a season's postseason in the next year's bucket, next to a different season's regular games. A change point "in 2014" may just be where the bowl games moved. The same goes for school years, fiscal years, and any sport whose season crosses New Year's. If there's a season column, make a date from it (for example, the first day of the season) and use that as `--date`, or ask the user which year they mean.

**Clusters across columns.** k-means on z-scored columns, trying k from 2 to 6, scored by silhouette. A good silhouette alone isn't enough: a single smooth, correlated cloud can score 0.45. So the script also clusters featureless data with the same correlations and requires the real data to beat it by 0.1.

```bash
python3 -I scripts/cleave.py clusters customers.csv --cols spend,visits,tenure_days --outcome renewed
```

Each cluster gets n, share, each column's mean and range, and the columns where it sits at least half a standard deviation from the middle. Keep to a handful of columns that mean something together; clustering on 20 columns mostly finds noise.

## Reading the output

- **None found** is a result. It means any split here is a choice you make, not a plane in the data, and the report should say that plainly.
- **A clean gap** (a valley well under half the neighboring peak, or a threshold with a tight range) is worth a name and a follow-up.
- **A gradual slope** means the relationship is real but has no cutoff. Bins along it are arbitrary; say so before anyone builds tiers on it.
- **The outcome column** shows how segments differ on something other than the column that defined them. That's usually the reason anyone cares about the split.

## Output

Terminal-friendly Markdown: the script's tables as they print, then two or three lines on what was found and what was rejected. Finish with the handoff, for example: "Three segments by order value. Next: `recut-the-facets` with `--slice value_segment` to see whether the return-rate gap between regions holds inside each one."
