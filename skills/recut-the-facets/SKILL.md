---
name: recut-the-facets
description: "Gemology skill. Reslice data to test whether a pattern is real: check that a comparison or trend holds inside every subgroup, catch Simpson's Paradox (the aggregate says one thing and every slice says the opposite), find the lurking variable doing the work, and look for the other patterns a single cut hides. Use before trusting an 'A beats B', 'X went up', or 'this group does better' claim from aggregated data, or when a number moved and nobody can say why. Triggers on 'recut the facets', 'recut this', 'Simpson's paradox', 'does this hold up', 'is this real', 'slice it by', 'what's driving this', 'why did the average change', 'mix shift', 'confounder', 'lurking variable'."
---

# Recut the Facets

`turn-the-gem` rotates the stone: same data, same values, new view. This skill recuts it. It changes the grain of the data (filtering, binning, standardizing, slicing by a variable nobody looked at) to check whether a pattern survives the cut.

The main thing it guards against is Simpson's Paradox: a comparison that holds in the aggregate reverses, or disappears, inside every subgroup. It happens whenever two things are true at once: the groups being compared have different mixes of some other variable, and that variable affects the outcome. Both conditions are common in real data, so the paradox is too.

## Three cases to keep in mind

These are well documented, and each one shows a different shape. Use them when explaining a finding to the user or to whoever they're presenting to.

**Kidney stones (Charig et al., BMJ, 1986).** PCNL succeeded 83% of the time (289/350) vs. 78% for open surgery (273/350). But open surgery did better for small stones (93% vs. 87%) and for large stones (73% vs. 69%). Doctors gave open surgery to the hard cases: 263 of its 350 were large stones, compared with 80 of 350 for PCNL. Stone size drove both the choice of treatment and the outcome. One caution: at 350 patients a side, none of these gaps is bigger than its own noise, so the scan reports the published counts as "within noise" pointing the other way. The same rates at 10 times the counts come out as a real REVERSAL. The shape is the lesson; the size of the sample decides whether you can claim it.

**UC Berkeley admissions, fall 1973 (Bickel, Hammel, and O'Connell, Science, 1975).** About 44% of men and 35% of women who applied to graduate school were admitted. Department by department, the gap mostly disappeared, and several departments admitted women at higher rates. Women applied in greater numbers to departments that rejected most applicants. The bias question moved from admissions to which departments were hard to get into.

**Batting averages, Derek Jeter and David Justice.** Justice hit higher in 1995 (.253 vs. .250) and in 1996 (.321 vs. .314). Over the two years combined, Jeter hit .310 (195/630) and Justice .270 (149/551). Jeter's at-bats were concentrated in his strong year, and most of Justice's came in his weak one.

The business version is a mix shift: average order value drops while every customer segment's average rises, because the mix moved toward the cheaper segment. The `--group period` example below is that case.

## The rules

- **Say every recut.** Filters, bins, exclusions, and the definition of each slice go on screen next to the result. A recut nobody can see is how results get tortured.
- **Show n everywhere, in independent units.** Every rate or mean in a slice shows its count. When rows come in bunches (rounds in an event, plays in a game, visits by one customer), pass `--cluster` so n shows clusters and rows ("82 rows, 3 events") and the intervals resample whole clusters. Eighty-two windy rows from 3 events is 3 observations of the weather, not 82. The script marks cells under 20 rows (`--min-n`), or under 5 clusters (`--min-units`), as too thin.
- **A flip has to be bigger than noise.** A slice is FLIPPED only when its gap points the other way from the aggregate and its bootstrap interval excludes zero and the gap is at least `--min-effect` (default: 2 points for rates, a tenth of a standard deviation for means). A 0.04-stroke gap pointing the other way is "within noise", not a flip.
- **One slice never makes a reversal.** A slicer shows REVERSAL only when the aggregate gap is real and most of its comparable slices flip, with at least two comparable slices. Try 15 slicers and one will flip somewhere by chance.
- **The slicer has to mean the same thing for every row.** If one group fills a column differently from the other, slicing by it compares different things. In the Majette disc golf data, league rounds score every player as MA1, so "division = MA1" means "the division" in tournaments and "everyone" in league play. A within-MA1 comparison of tournament vs. league isn't like for like. Before trusting a slice, ask how each group's rows got that value.
- **The sliced answer isn't automatically the right one.** See "Which level answers the question" below. Don't declare a winner without that step.
- **Compute everything.** Use the script or code. Never estimate a rate in a slice.

## Step 1: Pin down the claim

Write the claim being tested as one sentence with a comparison in it: "Treatment B has a higher success rate than treatment A," "Average order value fell from 2025 to 2026," "The West region converts better." Get from the data, or from the user, three things:

- **Group:** the column holding the things compared (treatment, region, period, variant).
- **Outcome:** the measure. A 0/1 column becomes a rate; a numeric column becomes a mean.
- **Grain:** what one row is. If rows are already totals with a count column, that's `--weight`.

A trend over time is a comparison too: use the period as the group.

## Step 2: Scan every slicer

Run the scan. With no `--slice`, it tries every other column, bins numeric ones into quartiles, and skips columns with more than 30 levels.

```bash
python3 scripts/simpson_scan.py data.csv --group treatment --outcome success
python3 scripts/simpson_scan.py totals.csv --group treatment --outcome success --weight count --slice stone_size
python3 scripts/simpson_scan.py orders.csv --group period --outcome order_value --slice segment --min-n 50
```

More examples:

```bash
python3 scripts/simpson_scan.py rounds.csv --group season --outcome to_par --focus 2025,2023 --slice layout --cluster event
python3 scripts/simpson_scan.py games.csv --group site --outcome margin --baseline-col elo_expected_margin --slice conference --cluster game_id
```

The script path is relative to this skill's directory. It first prints the aggregate gap with a 95% interval and says whether it's real or within noise. Then, for each slicer, it marks each level:

- `FLIPPED`: the gap points the other way from the aggregate, and it's real.
- `same direction`: the gap points the same way, and it's real.
- `within noise`: the interval includes zero or the gap is under `--min-effect`. "(points the other way)" tells you which way the point estimate leans, but it isn't evidence.
- `too thin`: too few rows or clusters to compare.
- `suspect`: one group has nearly all its rows (95%+) in this level while the other group mostly doesn't. That usually means the column is coded differently for one group, like league rounds that file everyone under MA1. The slice is shown but never counted toward a flip; check what the column means in each group before using it.

Each cell also shows each group's share of its own total in that level. Those shares are the mix. A flip with lopsided shares is Simpson's Paradox; a flip with even shares is more likely an interaction.

The slicer gets one verdict, ranked strongest first:

- `REVERSAL`: the aggregate gap is real, and most of at least two comparable slices flip.
- `MOSTLY MIX`: the aggregate gap is real, but with the slicer's mix held fixed it's under half as big (or reverses), or dropping the levels only one group has cuts it by more than half. The groups differ mostly in what they're made of, not in how they do. This outranks `holds`: no slice has to flip for the aggregate to be mostly mix.
- `partial flip`: at least one slice flips, but not most.
- `UNCONFIRMED`: most slices lean the other way, but none is bigger than noise. Don't report this as a reversal.
- `holds in direction`: no slice flips, but the standardized gap is within noise, so the size isn't confirmed.
- `holds`: no slice flips, and the standardized gap is real and at least half the aggregate.
- `NO AGGREGATE GAP`: the aggregate itself is within noise, so there's nothing to reverse. The scan still says when standardizing would cut the raw gap by more than half, and when a slice or the standardized gap is real even though the aggregate isn't. Intervals come from separate bootstraps, so near zero they can disagree; treat that as a borderline aggregate and read the slices.

**Three or more groups.** The scan judges one pair. Without `--focus`, it takes the highest and lowest groups in the aggregate and says so. That's rarely the comparison you care about (2020 against the other eras, not the top era against 2020), so set `--focus A,B` whenever there are three or more groups. `--pairs all` judges every pair. A rank swap between two groups in the middle is never counted as a flip.

**Comma lists.** `--slice a,b,c` is the same as `--slice a --slice b --slice c`.

**Blank slicer values.** Rows with no value for a slicer stay in as a `(blank)` level, and the scan says how many there are, so every slicer's aggregate matches the overall one. Levels in only one group are the usual reason the slice comparisons cover fewer rows than the aggregate.

**Levels in only one group.** A level that only one group has (a layout first played in 2025, a product sold in one region) can't be compared inside the slice, but it's still part of the aggregate. The scan lists these with their share of the group and prints the aggregate gap without them. If the gap shrinks a lot without them, those levels are the story.

**Standardized comparison.** Each group's slice-level results reweighted to the same pooled mix, over the levels both groups have, with its own interval. If it's under half the aggregate gap, most of the aggregate is mix. If it's real and points the other way, the leader changes.

**Comparing against an expected value.** `--baseline-col` compares the outcome minus another column: an Elo-implied margin, a layout's scoring average, last year's value for the same store. This is often the most useful single number, because it adjusts for the mix row by row instead of slice by slice. In the college football test, home edge minus the Elo-expected margin was the figure that held up.

For data in a database or too big for a CSV, write the same thing in SQL: `GROUP BY group, slicer` for the cells, then the same totals by `group` alone, and compare the order within each slicer level.

## Step 3: Look for the slicer that isn't in the data

The lurking variable often isn't a column. Ask what decided which group a row landed in: who chose the treatment, why a customer ended up in a region, what changed about the people coming in during the second period. Name the candidates for the user, say which ones the data can and can't test, and ask whether they can get the missing column. "Severity isn't in this file, and it's the usual reason treatment assignment is lopsided" is a finding.

## Which level answers the question

Slicing is right when the slicer is a **confounder**: it came first and drove both which group a row was in and the outcome. Stone size came before the treatment choice, so the within-size comparison is the fair one.

Slicing is wrong when the slicer is a **mediator**: something the group itself caused. If a new onboarding flow gets more users to a "completed setup" state, and completed setup drives retention, then slicing by setup status hides the effect you're trying to measure. Use the aggregate.

Slicing can also create a false pattern when the slicer is a **collider**, something caused by both the group and the outcome (see Berkson's below).

The data can't tell these apart; only the story of how the data was generated can. Lay out which way each candidate slicer points, ask the user which story matches what they know about how the data was produced, and give the answer at the level that story supports.

## Other patterns a single cut hides

Check for these when the scan comes back clean but something still feels off:

- **Berkson's paradox.** Filtering to a selected group creates a correlation that isn't in the population. Among people admitted to a hospital, two unrelated diseases can look negatively related, because either one can get you admitted. Ask what filter produced this dataset.
- **Survivorship.** The rows are only the ones that made it: active customers, funded startups, products still on sale. Ask what happened to the rows that aren't here.
- **Denominator drift.** A rate moved because its base changed: a new kind of customer, a changed definition, a tracking fix. Check the count behind each rate, period by period.
- **Regression to the mean.** The groups picked for being extreme last period move toward average this period on their own. Ask how the groups were chosen.
- **Ecological fallacy.** A pattern across groups (regions with higher income vote one way) doesn't have to hold for the people inside them. Don't carry a group-level finding down to individuals.
- **Interaction.** The effect has the same sign in each slice but very different sizes, so the aggregate describes nobody. Report the slices.

## Reporting

Lead with the SUMMARY sentence for the slicer that matters, as the scan printed it. Each one is written to be repeated as is: it names the verdict, the pair, the aggregate gap, and the standardized gap with its noise call. For example: "MOSTLY MIX: 2025 vs 2023 is +2.288 overall but +0.1784 with the family mix held fixed (within noise), so most of the gap comes from the family mix." Don't upgrade it. If the scan says within noise, UNCONFIRMED, or holds in direction, the first sentence says that too. Then the table for the slicer that changes the story, the mix shares, the standardized numbers, and the causal question still open. List the slicers that held in one line.

Unlike `turn-the-gem`, conclusions are the job here. Keep them to what the cuts show, and leave recommendations until the user asks. To look at a recut from several angles, hand the sliced table to `turn-the-gem`.
