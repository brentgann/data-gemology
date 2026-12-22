---
name: scratch-test
description: "Data gemology skill. Test how hard a finding is: rerun a difference between two groups under a battery of changed assumptions (a bootstrap interval, median instead of mean, trimmed means, outliers and top rows removed, the time window moved, each half of the period alone, a different outcome definition, and each store, customer, or unit left out in turn) and rate it as holding under every scratch, under most, or breaking. Use before acting on or presenting 'A beats B', 'this region does better', 'the test won', or any gap between two groups, especially when it rests on a mean, a short window, or a few big accounts. Triggers on 'scratch test', 'is this robust', 'would this hold up', 'sensitivity check', 'is one customer driving this', 'what if we drop outliers', 'does it hold without', 'how confident are we'. Not for checking a comparison inside subgroups (use recut-the-facets) or for finding segments in the first place (use cleave-the-stone)."
---

# Scratch Test

Gemologists test hardness by scratching: a stone that holds up against a harder material is what it claims to be, and glass that scratches easily isn't. This skill scratches a finding. It changes the assumptions behind a difference between two groups one at a time and checks whether the difference survives each change.

`recut-the-facets` asks whether a finding holds inside every subgroup. This skill asks whether it holds when the arithmetic, the time window, or the definition changes. A finding can pass one and fail the other, so serious claims get both.

The scratches here don't test confounding on their own. A gap that comes from who lands in each group (stronger players in one tier, bigger stores in one region) survives a median, a trimmed mean, and a moved window just fine, because none of those change the mix. The within-unit scratch is the one that catches it, so pass `--unit-id` whenever the same unit shows up in both groups, and run `recut-the-facets` first.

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
python3 -I scripts/scratch.py rounds.csv --group tier --outcome to_par --a C --b L \
    --date date --cluster event --unit-id player
```

Run from the skill directory. `--group` holds the two groups compared; with more than two levels, name them with `--a` and `--b`. The outcome is a rate when it's 0/1 (or true/false, yes/no) and a mean otherwise.

Ask for these when the data has them, because they're where findings usually break:

- `--cluster`: the game, event, or session rows share. Rows from one event share its weather, its course, and its field, so they aren't independent. This adds a bootstrap that resamples whole clusters, and that interval is the one the rating leans on. The script prints how many clusters there are next to the row count.
- `--unit-id`: the player, store, or customer to compare against itself. For every unit with at least `--unit-min` rows (default 3) in each group, it takes that unit's own gap, then averages those gaps. If tier C rounds score worse than league rounds overall, but the same player scores about the same in both, the overall gap is about who plays where. It only runs when you pass `--unit-id`; `--unit` alone never turns it on, because the unit you resample by (an event) is often a poor unit to pair on. Without `--unit-id`, the script names the id or category column with the most units in both groups, so you can choose it on purpose. The n columns for this row count units, not rows.
- `--unit`: the store, customer, rep, or account each row belongs to. It turns on leave-one-out and a bootstrap that resamples whole units, which is the honest interval when rows from one unit move together.
- `--date`: turns on the time-window scratches.
- `--alt`: another reasonable definition of the outcome (net instead of gross, 30-day instead of 7-day). Repeat it for several.

## The scratches

| Scratch | Breaks when |
|---|---|
| Bootstrap interval, rows | The gap is within noise: the 95% interval includes zero, or the gap is under `--min-effect` |
| Bootstrap interval, whole clusters | Same, resampling whole events or games instead of rows |
| Within the same unit | The gap mostly disappears when each player or store is compared with itself |
| Bootstrap interval, whole units | Same as rows, resampling units instead |
| Median instead of mean | The gap lives in the tails, not the typical row |
| Trimmed mean | A few extreme rows on either end carry it |
| Drop outliers (1.5 IQR) | Unusual rows carry it |
| Drop the top 1% | The biggest rows carry it |
| Drop the first or last 10% of dates | It depends on where the window starts or stops |
| Each half of the dates alone | It only exists in one part of the period |
| Leave one unit out | One store or customer carries it |
| Alternate outcome | It depends on how the outcome was defined |

Each one returns **holds** (same direction, at least half the baseline size, and at least the smallest gap worth calling real), **weakens** (same direction, but under half the baseline or under that bar), or **breaks** (direction flips, goes to zero, or the gap is within noise). The script prints both thresholds under the baseline, so a gap just under the bar reads as weakens, never holds. Median, trimmed mean, and the outlier scratches only run on numeric outcomes. An alternate outcome is judged on direction only, since its units may differ.

The smallest gap worth calling real is `--min-effect`. The default is 2 points for a rate and a tenth of a standard deviation for a mean, and the script prints the value it used.

The within-unit scratch holds when the paired gap keeps at least half the baseline and is bigger than noise. It weakens when it's real but smaller. It breaks only when it points the other way, or its interval spans zero and under a third of the gap is left. When the interval spans zero but a third or more of the gap is still there, it's **inconclusive**: too few units to tell, which isn't evidence of composition. Inconclusive isn't rated and doesn't cap the hardness. Report it with its unit count ("inconclusive, 25 events") and, if there's a better-paired unit like player, run that.

## The hardness rating

- **Holds under every scratch:** no scratch broke or weakened it, the within-unit scratch included.
- **Holds under most scratches:** the main bootstrap holds (the cluster one when you pass `--cluster`, otherwise rows) and no more than a quarter of the scratches break it. Name the ones that broke or weakened, since they say where the finding is soft.
- **Breaks:** more than a quarter break, the main bootstrap is within noise, or the within-unit scratch breaks. In the second case there was no clear gap to scratch. In the third, the gap is about who is in each group, and the script says so. The composition note only prints on a within-unit break.

In the Majette disc golf test, tier C rounds scored 1.5 strokes worse than league rounds and held under all 11 of the old scratches. Compared player by player, the gap was about zero. The new rating calls that a break.

Read the pattern, not just the rating. Leave-one-out breaking with the outlier scratches means one unit is the whole story. One half of the dates holding and the other weakening means the gap appeared partway through. That's a question for `cleave-the-stone`'s change points.

## Output

Terminal-friendly Markdown: the baseline line, the script's table, and the hardness line as printed. Then, in a sentence or two, the scratches that broke or weakened and what each one points at, for example: "Leave-one-out breaks: store W07 carries 112% of the gap. Without it, West and East are even." No recommendation unless the user asks for one.
