---
name: look-for-inclusions
description: "Data gemology. Audit a dataset for quality problems before trusting it: blanks and placeholder blanks ('N/A', 'null') by column and by month, exact and key duplicates, impossible values (negative counts, future dates, percentages over 100), mixed types and units in one column, encoding junk, the same category spelled different ways ('NY', 'ny ', 'New York'), and keys that don't match a second file. Ranks findings by severity and proposes fixes without applying any. Use after read-the-rough, before analysis, or when numbers look wrong and nobody knows why. Triggers on 'look for inclusions', 'check data quality', 'is this data clean', 'audit this file', 'find problems in this data', 'why doesn't this add up', 'duplicates', 'missing values', 'dirty data'. Not for spotting fabricated or placeholder-generated data (use spot-the-synthetic) or for cleaning data the user has already audited."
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
python3 -I scripts/inclusions.py data.csv --key store_id --key date --nonneg units --pct margin
```

The script path is relative to this skill's directory. It uses only the Python standard library. Repeat `--key` for a compound key. `--today` sets the cutoff for future dates; pass it explicitly so the result doesn't change with the day it runs.

What it checks:

| Check | Severity | Notes |
|---|---|---|
| Ragged rows, duplicate keys, blank keys, exact duplicate rows | high | Breaks joins and counts |
| Negatives in counts, amounts, ages; ages over 120 | high | Columns guessed from names; add more with `--nonneg` |
| Percentages outside 0 to 1 or 0 to 100 | high | Scale guessed from the data; add columns with `--pct` |
| Dates in the future or before 1900 | high | 1900-01-01 and similar are often defaults for blank |
| Mixed unit suffixes (`5kg`, `2lb`) | high | |
| Keys missing from the `--ref` file | high | |
| Placeholder blanks, blanks clustered in some months | medium | A month with no data is often a tracking change |
| Text in a numeric column, mixed date formats, unreadable dates | medium | |
| Encoding junk (`SÃ£o Paulo`), category spelling variants | medium | Variants include abbreviations that match another value's initials |
| Plain blanks, stray whitespace, scale jumps | low | A scale jump is a cluster 500x the median: cents next to dollars |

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
