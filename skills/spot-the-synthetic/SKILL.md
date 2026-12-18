---
name: spot-the-synthetic
description: "Data gemology. Check whether data looks fabricated, placeholder-filled, or machine-generated rather than recorded: first digits that break Benford's law, numbers heaped on 0 and 5, too many round values, sentinel defaults (1970-01-01, 1900-01-01, 9999, -1, 'N/A', 'test'), timestamps all on the hour or all identical, exact and near-duplicate rows, columns that barely vary, and survey respondents giving the same answer to every item. Reports what's worth asking about, never an accusation. Use when data looks too tidy, when a source can't explain how it was collected, before trusting survey or self-reported data, or after look-for-inclusions turns up odd patterns. Triggers on 'spot the synthetic', 'is this data fake', 'is this made up', 'Benford', 'does this look fabricated', 'too many round numbers', 'placeholder data', 'test data in production', 'straight-lining', 'bot responses'. Not for ordinary quality problems like blanks and typos (use look-for-inclusions) or for processing done on purpose, like capping or smoothing (use disclose-the-treatments)."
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
python3 -I scripts/synthetic_scan.py data.csv --ignore id,email
python3 -I scripts/synthetic_scan.py survey.csv --items q1,q2,q3,q4,q5,q6
```

The script path is relative to this skill's directory. It uses only the Python standard library. Pass ID columns to `--ignore` so they don't get tested as measurements; IDs are dropped automatically for the near-duplicate check.

| Check | What it looks for | Innocent causes to ask about |
|---|---|---|
| benford | First-digit distribution against Benford's law, scored by mean absolute deviation (Nigrini's first-digit bands: up to 0.006 close, 0.012 acceptable, 0.015 marginal, above that nonconforming; only nonconforming is flagged) | Prices set by policy, amounts with a minimum or maximum, assigned numbers |
| heaping | More than 30% of whole numbers ending in 0 or 5, where about 20% is expected | Estimates entered by hand ("about 150"), scales that read in 5s |
| round | More than 10% of values over 100 that are multiples of 100 | Budgets, quotes, and targets are round on purpose |
| sentinel | 1970-01-01, 1900-01-01, 9999-12-31, -1, 999, 9999, 'N/A', 'test', 'asdf', 'lorem' | System defaults, required fields, test accounts |
| on-the-hour | More than 20% of timestamps exactly on :00:00 when minutes otherwise vary | Times entered by hand, batch jobs on a schedule |
| same-time | One timestamp shared by many rows | A bulk import or migration |
| duplicates | Exact duplicate rows, and rows that match once IDs are dropped and case and spacing are normalized | Double submits, a retry, a re-run import |
| low-var | A constant column, or one whose spread is under 0.5% of its mean | A fixed rate or a single site |
| straight | Survey respondents giving the same answer to every item, flagged over 5% | Short scales, a respondent who genuinely agrees with everything |

### When Benford's law applies

Only on values that grow naturally and span several orders of magnitude: transaction amounts, invoice totals, populations, file sizes, account balances. The script tests only positive values whose middle 90% spans at least two orders of magnitude, with at least 100 values. It doesn't apply to assigned numbers (IDs, ZIP codes, phone numbers), to values with a built-in range (ages, percentages, ratings, heights), or to numbers set by policy (prices, fees). If a column is skipped, the report says why; don't run the test by hand on a column the script skipped.

A failed Benford test means the digits don't look like naturally grown amounts. It doesn't say why. Thresholds, approval limits, and a few large repeat customers all bend it.

### Survey straight-lining

With `--items`, the check uses those columns. Without it, the script uses every column holding only whole numbers from 0 to 10, if there are four or more, and says it guessed. Check that guess; a set of unrelated 0-10 columns isn't a survey scale.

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

Below threshold: amount (Benford MAD 0.008, acceptable), clean_int.
Not tested for Benford: id, score, q1-q5 (range under two orders of magnitude).
```

Then the open questions, one per line, and the line numbers for anything the user wants to look at.
