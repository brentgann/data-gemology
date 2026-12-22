---
name: trace-the-origin
description: "Data gemology. Work out where a dataset came from and how it was made: the source system, who collected it and how, what it can't see, and every change over its life (a new tracking tag, a migrated system, a redesigned form, a changed definition). Scans the data for the marks those changes leave: columns that start or stop being filled, category values that appear or vanish, zeros standing in for 'not recorded' in some years, and abrupt steps in volume, blanks, or levels. Lines them up with known change dates, then reads file metadata, data dictionaries, and the git history of the data or the query. Ends with an origin note. Use on any dataset you didn't collect yourself, when a trend has a suspicious break, before comparing periods, or when nobody can say how the numbers are produced. Triggers on 'trace the origin', 'where did this data come from', 'how was this collected', 'provenance', 'lineage', 'did tracking change', 'why does the data jump in March', 'why is attendance zero for those years', 'is this comparable over time', 'what changed in the pipeline'. Not for deliberate processing like smoothing or capping (use disclose-the-treatments) or for finding change points as an analysis result (use cleave-the-stone)."
---

# Trace the Origin

Where a stone was mined changes what it's worth and what it can be trusted for. A Kashmir sapphire and a sapphire from somewhere else can look alike, so labs trace origin from inclusions and trace elements, and the paperwork follows the stone from mine to setting.

The data version: every dataset was produced by some system, some people, and some method, and all three change over time. A jump in a chart is as likely to be a new tracking tag as a change in the world. This skill finds out which source made the data, how, and what changed along the way, so a comparison across time compares like with like.

## Where it sits

The data gemology workflow runs read-the-rough, look-for-inclusions, spot-the-synthetic, disclose-the-treatments, trace-the-origin, turn-the-gem (the main skill), cleave-the-stone, recut-the-facets, scratch-test, set-the-stone, and grading-report. Use match-the-pair any time two sources should agree.

Earlier stages feed this one. A sentinel from `spot-the-synthetic` or a treatment from `disclose-the-treatments` that only shows up after some date is an origin question: something changed then. `cleave-the-stone` finds change points as findings about the world; this skill asks whether a change point is about the data's production instead. The origin note goes to `grading-report`, and to `match-the-pair` when two sources disagree because they were made differently.

## The rules

- **Compute, don't eyeball.** Every start, stop, and step comes from the script or a query.
- **Show n.** Every finding has its date, its rows, and the size of the change.
- **Empty stays empty.** A column blank until June is a finding. Don't backfill it to make periods comparable.
- **Say every filter.** Name the date column, the period, and any rows left out for unreadable dates.
- **No silent changes.** The script never writes. Don't cut the data at a change date without saying so.
- **The data shows when, not why.** A step on March 1 is a date to ask about. The cause comes from a person or a document.

## Step 1: Scan for the marks

```bash
python3 -I scripts/origin_scan.py data.csv --time created_at
python3 -I scripts/origin_scan.py data.csv --time date --period week
python3 -I scripts/origin_scan.py games.csv --time season_start --period year
python3 -I scripts/origin_scan.py data.csv --time date --mark 2026-03-01 --mark 2026-07-15
```

The script path is relative to this skill's directory. It uses the Python standard library and the plugin's shared `lib/gemcore.py`. `--period` is day, week, month (default), quarter, or year. Use year for anything that runs by season. Partial first and last periods are labeled and left out of the volume check.

The end of a file looks like a change when it isn't one, so the script treats the edges with care:

- **Scheduled rows.** Rows dated after today are counted once at the top as scheduled and left out of every check. Pass `--asof YYYY-MM-DD` to set today, so the result doesn't change with the day it runs.
- **Thin edge periods.** A first or last period holding under a quarter of a column's typical values (six bowl games in January) is left out of that column's step checks.
- **Values that haven't ended.** A value, or a whole column, only counts as gone once it's been absent for longer than 1.5 times its own longest gap. An offseason, or an event held once a year, doesn't read as an ending.

The script gives every column a role first and prints the roles at the top; fix a wrong one with `--roles col=role`. The role decides which checks run on it.

It reports:

- **Rows per period**, as text bars, and any step in volume.
- **Columns that start or stop being filled.** A column blank until a date usually means a field or tag was added then; one blank after a date means it was dropped.
- **Category values that first appear or last appear** after the start or before the end: a new source code, a retired product, a new region. A category with more than `--max-levels` values (50 by default) still gets this check for its values with enough rows (1% of rows, capped at 200), most recent first, so a conference that folds isn't hidden under "steady". It also gets a churn summary: how many distinct values show up per 100 rows in each period, and any step in that. Year-like columns are skipped, since a new season every year is expected. A column counts as year-like by its values (2024, 2024-25), not its name, so `seasonType` with regular and postseason gets checked.
- **Zero standing in for "not recorded."** For counts and measures, periods where 0 is half or more of the values while it's rare elsewhere, with the share in each and the period it comes back. Attendance at 0 for three whole seasons is a field nobody filled in, not three seasons of empty stadiums. Those zeros are left out of the level check.
- **Steps in the blank rate or the mean** of a column, up to three per column, so a second shift years after the first still shows. Whole-number categories like holes or par get the level check too. A share (a blank rate, a true/false column) has to move at least 5 points to count. With a period finer than a year, the mean is also checked by year, because a season inside each year (bowl games in Q1, a winter lull) can make the typical jump so large that a real shift never clears it. A yearly step the finer view missed is labeled "seen by year".
- **Steps in an ID's length**, which usually means a new numbering scheme or a new source.

A step is a jump at least 5 times the typical period-to-period jump that also clears 4 standard errors and holds for the following periods. A jump that doesn't hold is reported as a spike. A series that wanders a lot, like a price, can still trip it; check the bars before calling it a change in production. A level step can also come from new kinds of rows arriving, like smaller venues joining the data, so check it against new category values in the same period.

A column is only listed as steady if its checks ran. Anything the script couldn't analyze (free text, a date column's values, a year-like category) is listed under Skipped with the reason.

With `--mark`, every known change date gets a before-and-after table across all columns. Use it for dates the user already knows about: a launch, a migration, a vendor switch, a form redesign.

## Step 2: Find the paperwork

The scan gives dates. The causes are written down somewhere, or someone remembers them. Look, in this order, and note where each fact came from:

1. **The user.** What system produced this, who exported it, and when? Any migrations, redesigns, or vendor changes they know of?
2. **The file itself.** Modified and created dates, export headers, sheet names, a notes tab, footnotes in the last rows.
   ```bash
   stat data.csv
   head -5 data.csv; tail -5 data.csv
   ```
3. **A data dictionary or schema.** Column definitions and when they changed. Ask whether one exists.
4. **Git history** of the data, the query, the dbt model, or the tracking code that produced it. Changes to a definition line up with steps in the data.
   ```bash
   git log --follow --format='%h %ad %an %s' --date=short -- path/to/query.sql
   git log -S 'utm_source' --format='%h %ad %s' --date=short
   ```
5. **Release notes, changelogs, and tickets** for the source system around each date the scan found.

Then ask what the source can't see: users who block tracking, offline sales, phone orders, people who never finish the form, records older than the system. Those gaps don't show up as blanks; they show up as rows that were never written.

## Output

An origin note, in terminal-friendly Markdown:

```
## Origin: orders.csv

**Source:** Online store order export, pulled by the user on 2026-06-24. 29,092 rows, 2025-01-01 to 2026-06-24.
**Collected by:** Checkout system; UTM fields from the site's tracking tag.
**Can't see:** Phone orders, wholesale accounts (separate system), shoppers blocking the tag.

| Date | What changed | Evidence in the data | Cause | Source |
|---|---|---|---|---|
| 2025-04 | Phone number made optional | Blanks step from 10% to 60% | Checkout redesign | User |
| 2025-06-01 | UTM tracking added | utm_source blank before, filled after | Tag deployed | Git: a1b2c3d |
| 2025-09 | Volume up 60% | 1,223 to 1,977 rows a month | Unknown | Not yet asked |
| 2026-03 | Mean amount up 37% | 61.78 to 84.65 | Prices now include tax | Data dictionary |

**Comparable periods:** for amount, 2026-03 on, or adjust earlier months. For channel, 2025-06 on.
```

Every row in the table has a source, or says Unknown. Close with which periods can be compared for which columns, since that's what the analysis needs from this.
