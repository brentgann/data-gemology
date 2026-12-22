---
name: look-for-inclusions
description: "Data gemology. Audit a dataset for quality problems before trusting it: blanks and placeholder blanks ('N/A', 'null') by column and by month, exact and key duplicates, impossible values (negative counts, zero lengths, future dates, percentages over 100), blanks that trend across years, one name carrying two IDs, mixed types and units in one column, encoding junk, the same category spelled different ways ('NY', 'ny ', 'New York'), and keys that don't match a second file. Ranks findings by severity and proposes fixes without applying any. Use after read-the-rough, before analysis, or when numbers look wrong and nobody knows why. Triggers on 'look for inclusions', 'check data quality', 'is this data clean', 'audit this file', 'find problems in this data', 'why doesn't this add up', 'duplicates', 'missing values', 'dirty data'. Not for spotting fabricated or placeholder-generated data (use spot-the-synthetic) or for cleaning data the user has already audited."
---

# Look for Inclusions

An inclusion is a flaw inside a stone: a crystal, a feather of a crack, a cloud. A gemologist finds them under a loupe, maps each one on a plot, and grades the stone by how many there are, how big, and where. They don't polish them away and call the stone flawless.

The data version: find what's wrong inside the dataset, rank it, and show the user. Fixes are proposed, never applied quietly. Each fix the user accepts becomes a treatment, recorded so `disclose-the-treatments` and `grading-report` can list it.

## Where it sits

The data gemology workflow runs read-the-rough, look-for-inclusions, spot-the-synthetic, disclose-the-treatments, trace-the-origin, turn-the-gem (the main skill), cleave-the-stone, recut-the-facets, scratch-test, set-the-stone, and grading-report. Use match-the-pair any time two sources should agree.

Start from the stone card from `read-the-rough`; the key and the date column come from it. If values look too tidy (too many round numbers, repeated rows that aren't exact duplicates, a default date everywhere), hand off to `spot-the-synthetic`. Treatments the user accepts go to `disclose-the-treatments`. When a broken reference means two files disagree on more than keys, hand off to `match-the-pair`.

## The rules

- **Compute, don't eyeball.** Run the script or a query on every row. A problem found by scrolling has an unknown count.
- **Show n.** Every finding has a row count and real examples from the file.
- **Empty stays empty.** Report blanks; don't fill them. Placeholder text like "N/A" is a finding, and treating it as blank is a treatment.
- **Say every filter.** If the audit covered part of the data, say which part.
- **No silent changes.** The script never writes. Don't clean the data in a later step without listing each change.
- **A finding isn't a verdict.** A negative quantity might be a return. A future date might be a scheduled delivery. Ask before calling it an error.

## Step 1: Run the audit

```bash
python3 -I scripts/inclusions.py data.csv --key order_id --today 2026-12-18
python3 -I scripts/inclusions.py orders.csv --key order_id --ref customers.csv --ref-key customer_id=id
python3 -I scripts/inclusions.py data.csv --key store_id,date --nonneg units,price --pct margin
python3 -I scripts/inclusions.py rounds.csv --key event,round,player --date date --positive length --roles pdga=id
```

The script path is relative to this skill's directory. It uses only the Python standard library and the plugin's shared `lib/gemcore.py`.

Options:

- `--key`, `--nonneg`, `--positive`, `--pct`: take a comma list or repeat the flag. Use a compound key like `--key event,round,player`.
- `--today`: the cutoff for future dates. Pass it explicitly so the result doesn't change with the day it runs.
- `--date`: the column for the blanks-by-month and blanks-by-year checks. It defaults to the first date column. If the column doesn't read as dates, the output says so instead of skipping quietly.
- `--positive`: columns where 0 can't be real, like a course length. The script also guesses these on its own.
- `--id-pair name=id`: check that each name has one ID and each ID one name. Name-like columns paired with ID columns are checked on their own.
- `--roles col=role`: fix a wrong role guess. Every column gets a role first (id, category, datetime, count, measure, and so on), and the output prints them near the top. Numeric checks only run on measures, so ID columns never get scale-jump or outlier findings.

What it checks:

| Check | Severity | Notes |
|---|---|---|
| Ragged rows, duplicate keys, blank keys, exact duplicate rows | high | Breaks joins and counts |
| Negatives in counts, amounts, ages; ages over 120 | high | Columns guessed from names; add more with `--nonneg` |
| Percentages outside 0 to 1 or 0 to 100 | high | Scale guessed from the data; add columns with `--pct` |
| Dates after `--today` with nothing marking them as scheduled | high | Usually a typo in the year |
| Dates on or before 1900-01-01, or more than 5 years out | high | Defaults standing in for blank. A history that really starts in 1869 isn't flagged |
| Mixed unit suffixes (`5kg`, `2lb`) | high | |
| Keys missing from the `--ref` file | high | |
| Zero where zero can't be real | medium | A measure whose other values all sit well above 0, like a course length of 0. High with `--positive` |
| Placeholder blanks; blanks clustered in some months | medium | A month with no data is often a tracking change |
| Blank rate that trends or jumps across years | medium | A column filled 50% of the time in 2020 and 93% in 2026 can't be compared across those years as-is |
| Same category spelled different ways | medium | Case, spaces, hyphens, and punctuation (`DraftKings`, `Draft Kings`), plus abbreviations that match another value's initials (`NY`). Every label column is checked, however many values it has |
| One name with two IDs, or one ID with two names | medium | Two people who share a name, one person with two records, or a rename |
| Text in a numeric column, mixed date formats, unreadable dates | medium | |
| Encoding junk (`SÃ£o Paulo`) | medium | |
| Plain blanks, stray whitespace, scale jumps, far outliers | low | A scale jump is a cluster 500x the median, like cents next to dollars. A far outlier sits more than 12 robust SDs from the median, like a round of 187 where 58 is typical |
| Future dates that look scheduled | info | Every future row has a status like `completed = 0` or a blank outcome that past rows fill in. Rows dated on or before `--today` that carry the same unfinished status after the last finished row are counted here too, since the file was pulled before they happened. All of them are left out of the blank checks by month and by year, so their empty outcomes aren't reported a second time. Leave them out of any analysis of outcomes, and say so |

A check that couldn't run on a column goes in a Skipped table with the reason, and that column is left out of "No findings in."

For data in a database, write each check as a query. Duplicate keys are `GROUP BY key HAVING COUNT(*) > 1`, broken references are a `LEFT JOIN ... WHERE ref.key IS NULL`, and blanks by month are `GROUP BY month` with `SUM(CASE WHEN col IS NULL THEN 1 END)`.

## Step 2: Walk the findings

Go top to bottom. For each high finding, show the rows and ask one question: is this an error, or something real coded strangely? Record the answer next to the finding. Medium and low findings can be grouped into one question each.

Things the script can't know, and the user might:

- Whether a negative is a refund, an adjustment, or a mistake.
- Whether "NY" means New York state, New York City, or something else entirely.
- Whether a blank means zero, not applicable, or unknown. Those are three different treatments.
- Which copy of a duplicated key is current.

## Output

The script's table, trimmed to the findings that matter, then the treatments list:

```
| Severity | Check | Column | Rows | Examples |
|---|---|---|---|---|
| high | Duplicate key | order_id | 3 | 'O0000 x2', 'O0003 x2' |
| medium | Same category spelled different ways | state | 4 | 'New York' / 'NY' / 'ny ' / 'new york' |

Treatments proposed (none applied):
1. state: map 'NY', 'ny ', 'new york' to 'New York'. Confirmed by the user.
2. order_id: keep the later copy of each duplicate. Waiting on the user.
```

Mark each treatment confirmed, rejected, or waiting. Apply only the confirmed ones, write the result to a new file, never over the original, and pass the list to `disclose-the-treatments`.
