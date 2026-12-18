---
name: recut-the-facets
description: "Gemology skill. Reslice data to test whether a pattern is real: check that a comparison or trend holds inside every subgroup, catch Simpson's Paradox (the aggregate says one thing and every slice says the opposite), find the lurking variable doing the work, and look for the other patterns a single cut hides. Use before trusting an 'A beats B', 'X went up', or 'this group does better' claim from aggregated data, or when a number moved and nobody can say why. Triggers on 'recut the facets', 'recut this', 'Simpson's paradox', 'does this hold up', 'is this real', 'slice it by', 'what's driving this', 'why did the average change', 'mix shift', 'confounder', 'lurking variable'."
---

# Recut the Facets

`turn-the-gem` rotates the stone: same data, same values, new view. This skill recuts it. It changes the grain of the data (filtering, binning, standardizing, slicing by a variable nobody looked at) to check whether a pattern survives the cut.

The main thing it guards against is Simpson's Paradox: a comparison that holds in the aggregate reverses, or disappears, inside every subgroup. It happens whenever two things are true at once: the groups being compared have different mixes of some other variable, and that variable affects the outcome. Both conditions are common in real data, so the paradox is too.

## Three cases to keep in mind

These are well documented, and each one shows a different shape. Use them when explaining a finding to the user or to whoever they're presenting to.

**Kidney stones (Charig et al., BMJ, 1986).** PCNL succeeded 83% of the time (289/350) vs. 78% for open surgery (273/350). But open surgery did better for small stones (93% vs. 87%) and for large stones (73% vs. 69%). Doctors gave open surgery to the hard cases: 263 of its 350 were large stones, compared with 80 of 350 for PCNL. Stone size drove both the choice of treatment and the outcome.

**UC Berkeley admissions, fall 1973 (Bickel, Hammel, and O'Connell, Science, 1975).** About 44% of men and 35% of women who applied to graduate school were admitted. Department by department, the gap mostly disappeared, and several departments admitted women at higher rates. Women applied in greater numbers to departments that rejected most applicants. The bias question moved from admissions to which departments were hard to get into.

**Batting averages, Derek Jeter and David Justice.** Justice hit higher in 1995 (.253 vs. .250) and in 1996 (.321 vs. .314). Over the two years combined, Jeter hit .310 (195/630) and Justice .270 (149/551). Jeter's at-bats were concentrated in his strong year, and most of Justice's came in his weak one.

The business version is a mix shift: average order value drops while every customer segment's average rises, because the mix moved toward the cheaper segment. The `--group period` example below is that case.

## The rules

- **Say every recut.** Filters, bins, exclusions, and the definition of each slice go on screen next to the result. A recut nobody can see is how results get tortured.
- **Show n everywhere.** Every rate or mean in a slice shows its count. A reversal inside a slice of 12 is noise until proven otherwise. The script skips group-in-slice cells under 20 by default (`--min-n`).
- **Expect some flips by chance.** Try 15 slicers and one will flip somewhere. A finding worth reporting is one that flips across most of a slicer's levels, or on a slicer with a clear story behind it.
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

The script path is relative to this skill's directory. For each slicer it prints the comparison inside every level, marks `same order`, `FLIPPED`, or `too few to compare`, and shows each group's share of its own total that falls in that level. Those shares are the mix. A flip with lopsided shares is Simpson's Paradox; a flip with even shares is more likely noise or an interaction.

It also prints a **standardized** comparison: each group's slice-level results reweighted to the same pooled mix. If the leader changes after standardizing, the aggregate was being driven by mix.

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

Lead with whether the claim holds, in one sentence, with numbers: "It reverses. PCNL looks better overall (83% vs. 78%), but open surgery wins for both small and large stones, because 75% of its cases were large stones vs. 23% for PCNL." Then the table for the slicer that changes the story, the mix shares, the standardized numbers, and the causal question still open. List the slicers that held in one line.

Unlike `turn-the-gem`, conclusions are the job here. Keep them to what the cuts show, and leave recommendations until the user asks. To look at a recut from several angles, hand the sliced table to `turn-the-gem`.
