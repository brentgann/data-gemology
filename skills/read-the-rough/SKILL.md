---
name: read-the-rough
description: "Data gemology, first step. Profile a new dataset before anyone slices, charts, or concludes anything: what one row is, which columns form the key, column types, blanks, distinct counts, date ranges, units, and which columns roll up into which (store to region). Ends with a stone card the other gemology skills reuse. Use when a CSV, export, table, or query result arrives and nobody has said what it is, or before any analysis of unfamiliar data. Triggers on 'read the rough', 'what's in this file', 'profile this data', 'what is one row', 'what am I looking at', 'look at this CSV', 'new dataset', 'before we analyze'. Not for checking quality problems in depth (use look-for-inclusions) or for answering a specific question about data already understood."
---

# Read the Rough

A cutter doesn't touch a rough stone until they've studied it: its weight, its grain, the planes it'll split along, where the color sits. Mistakes made before the first cut can't be polished out later.

The data version: before any chart or comparison, work out what the dataset is. Most bad analysis starts with a wrong idea of the grain, such as treating a row as an order when it's an order line, or summing a column that's already a running total.

## Where it sits

The data gemology workflow runs read-the-rough, look-for-inclusions, spot-the-synthetic, disclose-the-treatments, trace-the-origin, turn-the-gem (the main skill), cleave-the-stone, recut-the-facets, scratch-test, set-the-stone, and grading-report. Use match-the-pair any time two sources should agree.

This is the first step. Hand off to `look-for-inclusions` once the stone card is confirmed, or straight to `turn-the-gem` if the user only wants to look around and the data is known to be clean. If a second file arrives that should line up with this one, profile both, then hand off to `match-the-pair`.

## The rules

- **Compute, don't eyeball.** Run the script or code against the whole file. Don't read the first 20 rows and guess.
- **Show n.** Every count on the card comes from the full dataset, and the card says how many rows that is.
- **Empty stays empty.** Report blanks as blanks. Don't fill, drop, or default anything here.
- **Say every filter.** If you only profiled part of the data (one sheet, a sample, rows after a date), the card's first line says so.
- **No silent changes.** This skill reads. It never rewrites the file.
- **The grain is a question until the user confirms it.** The script proposes; the user decides.

## Step 1: Run the profile

```bash
python3 -I scripts/rough.py data.csv
```

The script path is relative to this skill's directory. It uses only the Python standard library. It prints:

- Row and column counts, plus any ragged rows (wrong number of fields).
- Each column's type (integer, decimal, date, boolean, text), blanks, distinct count, and range or most common values.
- Unit hints from column names (`_usd`, `_pct`, `_ms`) and from symbols in the values (`$`, `%`), and whether a percentage looks like 0 to 1 or 0 to 100.
- Candidate keys: single columns that are unique and never blank, then two-column combinations. Decimal measures are left out of the pair search, since a revenue figure that happens to be unique isn't a key.
- Hierarchies: column A determines column B (every store sits in one region). Implied links are dropped, so you see store to district to region, not every pair.
- Date ranges and formats, with a warning when every value could be read month-first or day-first.
- A proposed grain.

For data in a database, write the same checks in SQL: `COUNT(*)`, `COUNT(DISTINCT col)` per column, `COUNT(*) - COUNT(col)` for blanks, `MIN`/`MAX`, and `GROUP BY a HAVING COUNT(DISTINCT b) > 1` to test whether A determines B.

## Step 2: Read it with the user

Go through the card with the user in this order, and ask only what the data can't answer:

1. **Grain.** "Each row looks like one store on one day. Right?" If no key was found, ask what one row represents. Three-column keys and genuine duplicates both show up as "none found."
2. **Measures vs. labels.** Which numeric columns are amounts to add up, and which are IDs or codes that only look like numbers (ZIP codes, product numbers).
3. **Additivity.** Can each measure be summed across rows, or is it a balance, an average, a rate, or a running total? Summing a balance across days double counts.
4. **Units.** Currency and whether it's cents, percentage scale, time zone of timestamps.
5. **Coverage.** Does the date range match what the user expected? A file that stops in March when they asked for the year is the first finding.

## Output

End with the stone card, short enough to paste into later turns. Other gemology skills start from it.

```
Stone card: sales.csv
- 720 rows, 9 columns, no filters applied
- Grain: one row per store per day (confirmed)
- Key: date + store_id
- Dates: 2026-01-01 to 2026-03-01, ISO format
- Labels: store_id (12), region (3), product (3), is_promo
- Measures: units (count, additive), revenue_usd (USD, additive), discount_pct (0 to 1, not additive)
- Hierarchy: store_id -> region
- Blanks: note (649 of 720)
- Open questions: none
```

Mark anything the user hasn't confirmed with "(unconfirmed)." Carry the card forward unchanged unless the user corrects it.
