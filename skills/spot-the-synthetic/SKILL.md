---
name: spot-the-synthetic
description: "Data gemology. Check whether data looks fabricated, placeholder-filled, or machine-generated rather than recorded: first digits that break Benford's law, numbers heaped on 0 and 5, too many round values, sentinel defaults (1970-01-01, 1900-01-01, 9999, -1, 'N/A', 'test'), timestamps all on the hour or all identical, the same exact large figure repeating for one venue or team, exact and near-duplicate rows, columns that barely vary, and survey respondents giving the same answer to every item. Reports what's worth asking about, never an accusation. Use when data looks too tidy, when a source can't explain how it was collected, before trusting survey or self-reported data, or after look-for-inclusions turns up odd patterns. Triggers on 'spot the synthetic', 'is this data fake', 'is this made up', 'Benford', 'does this look fabricated', 'too many round numbers', 'same attendance every game', 'placeholder data', 'test data in production', 'straight-lining', 'bot responses'. Not for ordinary quality problems like blanks and typos (use look-for-inclusions) or for processing done on purpose, like capping or smoothing (use disclose-the-treatments)."
---

# Spot the Synthetic

A lab-grown diamond is chemically a diamond, and to the eye it's identical. Gemologists tell it apart by growth patterns and trace marks that a natural stone forms and a lab stone doesn't, or the other way around. Nobody calls a lab stone a crime; it's only a problem when it's sold as natural.

The data version: look for the marks that invented, defaulted, or generated values leave and recorded values don't. Then ask about them. Most of what this skill finds has an innocent cause: someone rounded at entry, a form had a default, a test record stayed in production, a field was required so people typed anything.

## Where it sits

The data gemology workflow runs read-the-rough, look-for-inclusions, spot-the-synthetic, disclose-the-treatments, trace-the-origin, turn-the-gem (the main skill), cleave-the-stone, recut-the-facets, scratch-test, set-the-stone, and grading-report. Use match-the-pair any time two sources should agree.

Start from the stone card from `read-the-rough`, so you know which columns are IDs and which are measurements. `look-for-inclusions` covers blanks, typos, and impossible values; this skill covers values that are possible but too regular to be recorded. If a pattern turns out to be deliberate processing (capped at a maximum, smoothed, filled forward), hand off to `disclose-the-treatments`. If it starts on a particular date, hand off to `trace-the-origin`, since a form or system change is the usual cause.

## The rules

- **Compute, don't eyeball.** Every finding comes from the script or a query over every row.
- **Show n.** Every finding has a count, a share, and line numbers to look at.
- **Empty stays empty.** Blanks aren't sentinels. Don't fill them or count them as zeros.
- **Say every filter.** If you scanned some columns or some rows, say which.
- **No silent changes.** The script never writes. Don't drop suspect rows without the user's say-so and a note of how many.
- **Worth asking about, not proof.** Never write "fabricated" or "fake" in a finding. Write what the data shows and what could cause it.

## Step 1: Run the scan

```bash
python3 -I scripts/synthetic_scan.py data.csv
python3 -I scripts/synthetic_scan.py data.csv --ignore email --roles player_no=id
python3 -I scripts/synthetic_scan.py games.csv --entity venue
python3 -I scripts/synthetic_scan.py survey.csv --items q1,q2,q3,q4,q5,q6
```

The script path is relative to this skill's directory. It uses the Python standard library and the plugin's shared `lib/gemcore.py`.

Before any check, the script gives every column a role: id, boolean, count, bounded (a share or a percent), signed (runs negative and positive, like a margin), category, datetime, measure, or text. The roles are printed at the top of the report. Read them first. If one's wrong, say so with `--roles col=role` (repeatable) and run it again; a player number read as a count gets tested like a measurement. Each check only runs on the roles it fits, and anything it didn't run on is listed under Skipped with the reason. IDs are dropped automatically for the near-duplicate check.

Other options: `--entity` names the venue, team, or site column for the repeated-value check (otherwise the script guesses one from names like venue, stadium, team, store, or site, and says which). `--time` names the date or season column for the zero check (otherwise it takes the first date column, then a year or season column).

| Check | What it looks for | Innocent causes to ask about |
|---|---|---|
| benford | First-digit distribution against Benford's law, scored by mean absolute deviation (Nigrini's first-digit bands: up to 0.006 close, 0.012 acceptable, 0.015 marginal, above that nonconforming; only nonconforming is flagged). Count and measure columns only | Prices set by policy, amounts with a minimum or maximum |
| heaping | More than 30% of whole numbers ending in 0 or 5, where about 20% is expected. Only on measured columns with 20 or more distinct values, so not on a round number, a month, or par | Estimates entered by hand ("about 150"), scales that read in 5s |
| round | More than 10% of values of 100 or more that are multiples of 100, when most of the column is that large | Budgets, quotes, and targets are round on purpose |
| sentinel | -1, -9, 99, 999, 9999 and the like, only when the value sits outside the range of every other value in the column and repeats. So a margin of -1, a to-par of -1, or a wind direction of 99 isn't one. Also 1970-01-01 and 1900-01-01 when they stand apart from the other dates, and 'N/A', 'test', 'asdf', 'lorem' | System defaults, required fields, test accounts |
| zero | 0 is flagged as a likely "not recorded" only when zeros pile up in some years (half or more of a year's values) and are rare in the rest. Spread evenly, zeros are noted as real zeros | A field nobody filled in for a few seasons |
| on-the-hour | More than 20% of timestamps exactly on :00:00 when minutes otherwise vary. Times that all sit on a quarter-hour grid are noted as scheduled times instead | Times entered by hand, batch jobs on a schedule |
| same-time | One timestamp shared by many rows | A bulk import or migration |
| repeated | One venue or team reporting the same exact large figure on 4 or more rows and a quarter or more of its rows, like one stadium's attendance at 92,746 for 44 games | An announced capacity or a default standing in for a count |
| duplicates | Exact duplicate rows, and rows that match once IDs are dropped and case and spacing are normalized | Double submits, a retry, a re-run import |
| low-var | A constant column, or a count, measure, or signed column whose spread is under 0.5% of its mean. Never on a category or a year | A fixed rate or a single site |
| straight | Respondents giving the same answer to every item, flagged over 5%. Runs on `--items`, or on 4 or more non-boolean whole-number columns on the same 0-10 scale | Short scales, a respondent who genuinely agrees with everything |

### When Benford's law applies

Only on values that grow naturally and span several orders of magnitude: transaction amounts, invoice totals, populations, file sizes, account balances. The script tests only count and measure columns, with at least 100 positive values whose middle 90% spans at least two orders of magnitude, and under 30% zeros. It never tests IDs, booleans, years, bounded columns (shares, percents, probabilities), or signed ones. It doesn't apply to values with a built-in range (ages, ratings, heights) or to numbers set by policy (prices, fees) either, and the magnitude rule usually catches those. If a column is skipped, the Skipped table says why; don't run the test by hand on a column the script skipped.

A failed Benford test means the digits don't look like naturally grown amounts. It doesn't say why. Thresholds, approval limits, and a few large repeat customers all bend it.

### Survey straight-lining

With `--items`, the check uses those columns. Without it, the script looks for four or more non-boolean columns holding only whole numbers on the same 0-10 scale, and says it guessed. Check that guess; a set of unrelated 0-10 columns isn't a survey scale. Yes-or-no columns never count, since agreeing on four of them is common.

### Repeated exact figures

A venue's attendance, a store's foot traffic, or a sensor's reading should wander. When one entity reports the same exact large number again and again, it's usually an announced capacity or a default typed in for games nobody counted. The check runs on count and measure columns with 50 or more distinct values and a median of 100 or more, and it needs an entity column. It reports how many entities do it and how many rows that covers, with the biggest examples. Ask the source whether those figures were counted or announced.

## Step 2: Ask about each finding

Walk the findings with the user, most rows affected first. For each one, say what the data shows, list the innocent causes from the table, and ask which applies. Pull the rows behind it (the line numbers are in the report) so the user can look at real records.

Write down each answer. One that's explained ("the form defaulted birth dates to 1900-01-01 until March") becomes a note for `trace-the-origin` or `grading-report`. One that can't be explained stays open, and any analysis that uses those rows should say so.

## Output

Terminal-friendly Markdown:

```
## Spot the synthetic: orders.csv

1,210 rows, 16 columns. Ignored: id.

| Finding | Column | Rows | Share | Worth asking |
|---|---|---|---|---|
| Sentinel 1900-01-01 | dob | 28 | 2.3% | Was this a form default? |
| Heaping on 0 and 5 | weight | 896 | 74% | Entered by hand, or read off a scale? |
| Same answer to every item | q1-q5 | 153 | 12.6% | Any attention check in the survey? |

Roles: id (id), dob (datetime), weight (measure), amount (measure), score (count), q1-q5 (category).
Below threshold: amount (Benford MAD 0.008, acceptable), clean_int.
Skipped: id (an id), score and q1-q5 for Benford (range under two orders of magnitude).
```

Then the open questions, one per line, and the line numbers for anything the user wants to look at.
