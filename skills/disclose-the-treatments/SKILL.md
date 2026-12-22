---
name: disclose-the-treatments
description: "Data gemology. Find out what was done to data before you got it, and list it: capping and winsorizing, imputation, forward fill, straight-line interpolation, smoothing and seasonal adjustment, values averaged across sources, current values stored on past rows, sampling, quota or stratified pulls, filters, definition changes, and unit or currency conversion. Scans for the marks each one leaves, then writes the questions to ask whoever produced the data, and ends with a treatment list where each item is confirmed, suspected, or unknown. Use when data arrives from another team, a vendor, an export, or a dashboard; when a series looks too clean; or before comparing two sources. Triggers on 'disclose the treatments', 'what was done to this data', 'has this been cleaned', 'is this smoothed', 'is this seasonally adjusted', 'was this capped', 'were blanks filled', 'is this a sample', 'is this the rating at the time', 'how was this processed'. Not for finding errors (use look-for-inclusions), invented values (use spot-the-synthetic), or where the data came from and when collection changed (use trace-the-origin)."
---

# Disclose the Treatments

Most colored gems on the market have been treated: rubies and sapphires heated, emeralds filled with oil, diamonds with fractures filled with glass. Treatment is normal. Hiding it isn't, which is why the trade requires sellers to disclose it and labs to note it on the report.

The data version: data you didn't collect has almost always been processed. Someone capped outliers, filled blanks, smoothed a series, pulled a sample, or converted currencies. None of that is wrong. Not knowing about it is how an analysis ends up measuring the treatment instead of the thing.

## Where it sits

The data gemology workflow runs read-the-rough, look-for-inclusions, spot-the-synthetic, disclose-the-treatments, trace-the-origin, turn-the-gem (the main skill), cleave-the-stone, recut-the-facets, scratch-test, set-the-stone, and grading-report. Use match-the-pair any time two sources should agree.

Fixes the user accepted in `look-for-inclusions` are treatments too; add them to the list as confirmed. If a treatment only applies from some date on, hand off to `trace-the-origin`, since that's a change in how the data was made. The finished treatment list feeds `grading-report`. If two sources disagree and one of them has been treated, `match-the-pair` needs this list.

## The rules

- **Compute, don't eyeball.** Every sign comes from the script or a query over every row.
- **Show n.** Every sign has a count, a share, and where it sits.
- **Empty stays empty.** A file with no blanks is a finding, not a relief. Don't fill blanks to make a check run.
- **Say every filter.** Order-dependent checks need a time column, and on panel data an entity; say which ones the report used, or that the checks were skipped.
- **No silent changes.** The script never writes. Don't undo a treatment (uncapping, removing filled values) without listing it.
- **Suspected until someone confirms it.** A pile at the maximum looks like capping, but a real limit (a 5-star scale, a credit limit) leaves the same mark.

## Step 1: Scan for the signs

```bash
python3 -I scripts/treatment_scan.py data.csv
python3 -I scripts/treatment_scan.py data.csv --time date
python3 -I scripts/treatment_scan.py rounds.csv --time date --entity player
python3 -I scripts/treatment_scan.py data.csv --time date --only revenue,visits --min-run 3
```

The script path is relative to this skill's directory. It uses the Python standard library and the plugin's shared `lib/gemcore.py`.

The script gives every column a role first (id, boolean, count, bounded, signed, category, datetime, measure, or text) and prints the roles at the top. Read them. Fix a wrong one with `--roles col=role`. ID columns get no value checks, so an ID never reads as a sample.

Give `--time` for anything with dates. Fill, interpolation, and smoothing only mean something along a series, so the script works out the shape first and prints it:

- **Series:** one row per date. The checks run along it.
- **Panel:** many rows per date, one per player, store, or sensor. The checks run within each entity's own series, never across entities. The script guesses the entity itself and prints its guess, with other candidates, on the Shape line. A candidate's values have to turn up on a median of 2 or more dates with no more than 3 rows per date on average, so a near-unique column like a score string never qualifies. A name that reads as an entity (player, team, store, an ID) wins ties. Name it with `--entity` if it picks the wrong one. If each entity has too few rows over time, or no entity is found, the checks are skipped and the report says why.
- **No time column:** row order means nothing, so the checks are skipped.

Skipped checks are listed in a table at the end with the reason, so a column that wasn't checked never looks clean.

| Sign | What it looks for | Suggests |
|---|---|---|
| clip | 1% or more of values sitting exactly at the maximum or minimum, at least 5 times a typical value's count. A pile at a bounded column's natural limit (0% or 100% cloud cover), or a column that's 30% or more zeros, is noted instead | Capping or a floor |
| zero placeholder | A pile at exactly 0 in a count whose other values almost all sit far above it (99% at 1,200 or more for attendance) | 0 standing in for "not counted". Treat it as blank, list that as a treatment, and use spot-the-synthetic's sentinel check to see which periods it covers |
| impute | A value holding 3% to 50% of rows, between the minimum and maximum, that equals the column mean or median | Blanks filled with the mean or median |
| no-missing | 500 or more rows with no blanks in any column | Blanks filled, or incomplete rows dropped |
| fill | Runs of 4 or more identical values along a series: more than 3 times as many as the column's own mix of values would produce by chance, or one run too long to be chance. Runs covering under 1% of rows are a note, not a flag | Forward fill, a sensor that stopped updating, or a figure that really is fixed, like a stadium's announced capacity |
| interp | Runs of 4 or more points with exactly equal steps along a series, judged against chance and the 1% floor the same way | Straight-line interpolation across a gap |
| smooth | Lag-1 autocorrelation of 0.5 or more after removing a 15-point trend, along a series (raw noisy data sits near 0) | Moving averages, exponential smoothing, seasonal adjustment, or modeled values |
| averaged | 85% or more of values on one grid (whole points, half points) and the rest on a finer one, like quarter points among betting lines posted in halves | A mean or median across several sources, not a figure anyone posted |
| snapshot | A value that's the same for each entity on every one of its dates, though it differs between entities. Flagged when the name suggests something that moves (a rating, a rank, a current value); otherwise noted | The value when the file was made, joined onto every past row |
| per-time | Every row on the same date sharing one value (noted, not flagged) | Joined from a per-date table, like the day's weather; repeats there aren't fill |
| precision | At least 10% of values with 0 to 2 decimals and 10% with 4 or more | Converted units or currency, or two sources merged |
| coverage | A unique whole-number column that isn't an ID, covering under 90% of its range | Sampling or filtering; equal gaps mean an every-nth sample |
| quota | Every level of a category with the same count, or all multiples of 100 | A quota or stratified sample |
| round-n | A row count that's a multiple of 500 | A sample size, an export limit, or a page size |

The smooth check can't tell smoothing from a series that's naturally smooth, like a running total or a slow-moving level. That's a question, not a finding.

A snapshot matters most when the column gets used against time. A player's current rating stored on rounds from five years ago isn't what the player was rated then, so any trend or before-and-after on it measures today's ratings, not the past. Ask whether a historical value exists; if not, say so wherever the column is used.

## Step 2: Ask the producer

Signs only go so far. Most treatments leave no mark: a filter on a date range, a definition change, a currency converted at one rate. Write the questions for whoever produced the data, and keep them specific to what the scan found and what the data is:

- Were any rows excluded? By what rule: test accounts, refunds, internal users, a date range, a region?
- Were blanks filled? With what: zero, the mean, the last value, a model?
- Were outliers capped, trimmed, or removed? At what value?
- Is any series smoothed, seasonally adjusted, or annualized? Which ones, and with what method?
- Is this every row, or a sample? How was it drawn?
- Were units or currencies converted? At what rate, and on what date?
- Has the definition of any measure changed over the period? ("Active user," "revenue," "conversion")
- Is any column calculated rather than recorded? What's the formula?

If there's no one to ask, look for the answer in the export settings, the query that produced the file, a data dictionary, or the dashboard's notes. Say where each answer came from.

## Output

The treatment list, in terminal-friendly Markdown:

```
## Treatments: sales_2025.csv

| Treatment | Column | Evidence | Status | Source |
|---|---|---|---|---|
| Capped at 150 | order_value | 30 rows (4.1%) exactly at 150 | Confirmed | Export settings, "cap outliers" on |
| Blanks filled with the mean | basket_total | 45 rows (6.2%) at 197.9, the mean | Suspected | Scan only |
| Every-5th sample | order_no | 1000-4645, every gap is 5 | Suspected | Scan only |
| Current rating on past rows | rating_now | One value per player across all dates | Confirmed | Scraper pulls today's rating |
| Currency converted | price | 25% of values carry 6 decimals | Confirmed | Vendor: EUR to USD at 0.9213 |
| Refunds excluded | (rows) | Not visible in the data | Unknown | Asked, no answer yet |
```

Confirmed means the producer or a document said so. Suspected means the scan shows the sign and nobody has confirmed it. Unknown means it was asked about and nobody knows. Then list what each confirmed or suspected treatment changes for the analysis in one line apiece ("Capping at 150 makes the mean and the top-customer list unreliable.").
