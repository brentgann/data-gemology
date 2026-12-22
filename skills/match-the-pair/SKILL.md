---
name: match-the-pair
description: "Data gemology. Reconcile two sources that should agree and don't: two systems' revenue, a report against the warehouse, last month's export against this month's, a vendor statement against your ledger. Matches rows on key columns, compares values within a tolerance, sorts every key into only-in-left, only-in-right, matched-with-a-difference, and matched-exactly, and bridges total A to total B so every unit of the gap has a named cause. Triggers on 'match the pair', 'reconcile', 'these numbers don't match', 'why is this report different from', 'tie out', 'bridge the totals', 'what's the difference between these two files', 'the dashboard says X but finance says Y'. Not for comparing two groups inside one dataset (use recut-the-facets) or checking one file for flaws (use look-for-inclusions)."
---

# Match the Pair

A jeweler matching stones for a pair of earrings puts them side by side under the same light and checks every measure until they agree, or until the difference has a name. Two data sources that should say the same thing get the same treatment: match them row by row, and account for every unit of the gap between their totals.

The job isn't done when the totals are close. It's done when the bridge from one total to the other closes, with each piece of the gap traced to rows you can point at.

## Where it sits

The gemology workflow runs: read-the-rough → look-for-inclusions → spot-the-synthetic → disclose-the-treatments → trace-the-origin → turn-the-gem (the main skill) → cleave-the-stone → recut-the-facets → scratch-test → set-the-stone → grading-report.

`match-the-pair` can run at any point where two sources should agree. Hand off when the reconciliation turns something up:

- Rows missing from one side because of a filter or a load cutoff: `disclose-the-treatments` for what was done to each file, `trace-the-origin` for where each came from.
- Values that differ because one file has bad rows: `look-for-inclusions`.
- A clean reconciliation that needs to be shown to someone: `set-the-stone`, and record it in the `grading-report`.

## The rules

- **Compute, don't eyeball.** Run the script or the SQL below. Never compare totals by reading them off two screens.
- **Show n.** Every category in the result carries its count of keys and its sum.
- **Empty stays empty.** A blank value isn't zero. The script keeps blanks out of totals and gives them their own line in the bridge.
- **Say every filter.** If you trimmed either file to a date range or a status first, say so above the result.
- **No silent changes.** Key normalization (case, whitespace, leading zeros) only happens when the user opts in, and the output says it was on.

## Step 1: Agree on what a match is

Before running anything, pin down three things with the user, from the files where you can:

- **The key.** The column or columns that identify the same thing in both files: invoice ID, account and month, SKU and store. If there isn't a shared key, stop and say so. Matching on amounts or names alone produces false pairs.
- **The values.** The columns that should agree: amount, units, count.
- **Which values add up.** A bridge only means something for additive columns: money, units, counts. Rates, ratings, averages, shares, and model coefficients don't add to a meaningful total, so pass them with `--no-sum`. They're still compared key by key against the tolerance, in their own section, but they stay out of the bridge.
- **The tolerance.** How far apart two values can be and still count as the same. Cents of rounding on currency is common; zero for counts. Ask rather than pick.

Also check the grain. If one file has a row per invoice and the other a row per invoice line, roll up the finer one first and say so.

## Step 2: Run the reconciliation

```bash
python3 -I scripts/reconcile.py left.csv right.csv --key invoice_id --value amount
python3 -I scripts/reconcile.py billing.csv warehouse.csv --key account --key month \
    --value revenue --value units --tolerance 0.01 \
    --left-name billing --right-name warehouse --out recon/
python3 -I scripts/reconcile.py model_old.csv model_new.csv --key term \
    --value estimate --value r2 --no-sum estimate,r2 --tolerance 0.0005
```

The script path is relative to this skill's directory. Use `--right-key` and `--right-value` when the second file names its columns differently. `--key`, `--value`, `--right-key`, `--right-value`, and `--no-sum` all take a comma list or repeat (`--value revenue,units` is the same as `--value revenue --value units`). `--out` writes `only_left.csv`, `only_right.csv`, and `differences.csv` for the user to work through.

The script also:

- Sums rows that share a key within one file, and reports how many keys that affected. `--no-sum` columns are never added up: when copies of a key agree, that value is used, and when they disagree, the key is flagged and left out of that column's comparison.
- Warns when a column in the bridge looks non-additive: its values are all between 0 and 1, its name says rate, pct, share, rating, avg, coef, or ssa, or the keys look like model terms (an `Intercept` or `R²` row). A bridge on those columns closes, but the total means nothing. Rerun with `--no-sum`, or, if the column really is a quantity, with `--roles col=measure` to say so.
- Prints IDs and whole numbers in full, never in scientific notation.
- Counts blank and unreadable values per column, per file.
- With normalization off, counts how many unmatched keys would match if it were on, without applying it. If that number is large, show it to the user and ask before rerunning with `--normalize-keys case,space,zeros` (or only the modes that apply).
- Exits non-zero if any bridge fails to close.

For data in a database, the same thing in SQL is a `FULL OUTER JOIN` on the key, with a `CASE` that sorts each row into the four categories, then sums by category.

## Step 3: Read the bridge

Each value column gets a bridge:

```
left total
- rows only in left
+ rows only in right
+ differences over tolerance
+ differences within tolerance
+ blank in left, value in right
- value in left, blank in right
+ unexplained remainder
= right total
```

Columns passed with `--no-sum` get a "Compared, not bridged" section instead: how many keys in both files match within the tolerance, how many don't, the largest difference, and how many keys couldn't be compared because their copies disagree.

The remainder should be zero. If it isn't, something in the setup is wrong (a value column that isn't numeric, a key that changed type), and the bridge can't be reported until that's found.

Then look for the pattern inside each category, because the counts alone rarely explain the gap:

- **Only in one side:** do they share a date, a status, a source system, a key format? A block of missing rows from the last two days usually means a load cutoff, not lost data.
- **Differences:** are they the same size (a fee, a tax rate), the same sign, or concentrated in a few keys?
- **Key formats:** leading zeros, prefixes, and case are the most common reasons two files look more different than they are.

## Reporting

Lead with one sentence: whether the two sources reconcile, and the biggest named cause of the gap. Then the bridge, then the top rows in each category, then anything left open. Keep the user's names for the two sources throughout.

If the reconciliation is going into a shared analysis, the bridge and its causes belong in the `grading-report` under Clarity.
