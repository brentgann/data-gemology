---
name: scratch-test
description: "Data gemology skill. Test how hard a finding is: rerun a difference between two groups under a battery of changed assumptions (a bootstrap interval, median instead of mean, trimmed means, outliers and top rows removed, the time window moved, each half of the period alone, a different outcome definition, and each store, customer, or unit left out in turn) and rate it as holding under every scratch, under most, or breaking. Use before acting on or presenting 'A beats B', 'this region does better', 'the test won', or any gap between two groups, especially when it rests on a mean, a short window, or a few big accounts. Triggers on 'scratch test', 'is this robust', 'would this hold up', 'sensitivity check', 'is one customer driving this', 'what if we drop outliers', 'does it hold without', 'how confident are we'. Not for checking a comparison inside subgroups (use recut-the-facets) or for finding segments in the first place (use cleave-the-stone)."
---

# Scratch Test

Gemologists test hardness by scratching: a stone that holds up against a harder material is what it claims to be, and glass that scratches easily isn't. This skill scratches a finding. It changes the assumptions behind a difference between two groups one at a time and checks whether the difference survives each change.

`recut-the-facets` asks whether a finding holds inside every subgroup. This skill asks whether it holds when the arithmetic, the time window, or the definition changes. A finding can pass one and fail the other, so serious claims get both.

## Where it sits

The data gemology workflow runs read-the-rough → look-for-inclusions → spot-the-synthetic → disclose-the-treatments → trace-the-origin → turn-the-gem (the main skill) → cleave-the-stone → recut-the-facets → scratch-test → set-the-stone → grading-report, with match-the-pair any time two sources should agree.

- **Before this:** `recut-the-facets` for subgroups, and `cleave-the-stone` if the groups came from a found segment.
- **After this:** `set-the-stone` to present the finding with its hardness on show, and `grading-report` to record which scratches it passed.
- **If it breaks:** go back to `turn-the-gem` to see the data that broke it, usually the one unit or the one period carrying the gap.

## The rules

- **Compute, don't eyeball.** Run the script or equivalent code. Every result is a calculation.
- **Show n.** Every scratch reports how many rows each group kept.
- **Say every filter.** Rows dropped for a missing group, outcome, date, or unit are counted. Outliers and top rows removed are counted by group. Nothing is dropped quietly, and missing values aren't filled.
- **Report every scratch.** Don't drop the ones that broke, and don't add scratches after seeing the results until something passes. If you run extra scratches, list them all.
- **Expect a borderline finding to wobble.** With a dozen scratches, a real but modest effect can weaken in one or two. That's what "holds under most" is for.
- **Seeded and stated.** Bootstraps use a fixed seed and say how many resamples. Rerunning gives the same numbers.

## Running it

```bash
python3 -I scripts/scratch.py data.csv --group variant --outcome converted
python3 -I scripts/scratch.py orders.csv --group region --outcome order_value \
    --a West --b East --date order_date --unit store_id --alt net_order_value
```

Run from the skill directory. `--group` holds the two groups compared; with more than two levels, name them with `--a` and `--b`. The outcome is a rate when it's 0/1 (or true/false, yes/no) and a mean otherwise.

Ask for these when the data has them, because they're where findings usually break:

- `--unit`: the store, customer, rep, or account each row belongs to. It turns on leave-one-out and a bootstrap that resamples whole units, which is the honest interval when rows from one unit move together.
- `--date`: turns on the time-window scratches.
- `--alt`: another reasonable definition of the outcome (net instead of gross, 30-day instead of 7-day). Repeat it for several.

## The scratches

| Scratch | Breaks when |
|---|---|
| Bootstrap interval, rows | The 95% interval for the gap includes zero |
| Bootstrap interval, whole units | Same, resampling units instead of rows |
| Median instead of mean | The gap lives in the tails, not the typical row |
| Trimmed mean | A few extreme rows on either end carry it |
| Drop outliers (1.5 IQR) | Unusual rows carry it |
| Drop the top 1% | The biggest rows carry it |
| Drop the first or last 10% of dates | It depends on where the window starts or stops |
| Each half of the dates alone | It only exists in one part of the period |
| Leave one unit out | One store or customer carries it |
| Alternate outcome | It depends on how the outcome was defined |

Each one returns **holds** (same direction, at least half the baseline size), **weakens** (same direction, under half), or **breaks** (direction flips, goes to zero, or the interval spans zero). Median, trimmed mean, and the outlier scratches only run on numeric outcomes. An alternate outcome is judged on direction only, since its units may differ.

## The hardness rating

- **Holds under every scratch:** no scratch broke or weakened it.
- **Holds under most scratches:** the row bootstrap holds and no more than a quarter of the scratches break it. Name the ones that broke or weakened, since they say where the finding is soft.
- **Breaks:** more than a quarter break, or the row bootstrap interval includes zero. In the second case there was no clear gap to scratch.

Read the pattern, not just the rating. Leave-one-out breaking with the outlier scratches means one unit is the whole story. One half of the dates holding and the other weakening means the gap appeared partway through. That's a question for `cleave-the-stone`'s change points.

## Output

Terminal-friendly Markdown: the baseline line, the script's table, and the hardness line as printed. Then, in a sentence or two, the scratches that broke or weakened and what each one points at, for example: "Leave-one-out breaks: store W07 carries 112% of the gap. Without it, West and East are even." No recommendation unless the user asks for one.
