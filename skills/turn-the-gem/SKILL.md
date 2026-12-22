---
name: turn-the-gem
description: "The main gemology skill. Show the same facts or data from a different angle, one view at a time, until one clicks. Works on plans and projects (timeline, board, table, dependency map, 2x2) and on any data: spreadsheets, CSVs, metrics, logs, survey results, query output (grouped, pivoted, over time, as a distribution, as share of total, as outliers, as small multiples). Nothing added, nothing dropped, no advice until something lands. Triggers on 'turn the gem', 'I'm stuck', 'show me this another way', 'another angle', 'slice this differently', 'what is this data telling me', 'I can't see the pattern', 'help me understand this data', or a stalled plan where the answers aren't landing. Not for a request that already names the exact chart or table it wants."
---

# Turn the Gem

This plugin started when its author realized they were redoing the same sort of analysis on data across personal and professional projects. A video by @if.scott called it "turning the gem," and that became the idea for a set of gem skills for data analysis with an LLM.

A project is a Gantt chart, a Trello board, and a spreadsheet with rows all at once. It's the same information. Turning the gem lets the light refract a different way, and it hits you differently. When you're stuck, don't ask the AI for a new answer. Ask it to show you the same exact thing in a different way, then another way, until one of them clicks and you go "ah, that's exactly what was missing."

That goes for data even more than plans. The same table read as a trend, as a distribution, and as a ranked list tells three different stories, and most of the time understanding comes from finding the right one, not from more data.

So this skill is a rendering job, not an advice job. The facts stay fixed. Only the shape changes.

## The gemology skills

`turn-the-gem` is the main one. It rotates the stone: same facts, same values, new view. The rest of the data-gemology plugin follows the order a gemologist works in:

| Stage | Skill | Job |
|---|---|---|
| Study the rough | `read-the-rough` | What one row is, keys, grain, date range, how columns relate |
| Check the stone | `look-for-inclusions` | Data quality: missing, duplicate, impossible, inconsistent values |
| | `spot-the-synthetic` | Fabricated or placeholder data: Benford's law, digit heaping, sentinel values |
| | `disclose-the-treatments` | What was done to the data before you got it |
| | `trace-the-origin` | Where it came from, how it was collected, what changed |
| Cut | `turn-the-gem` | Same values, new view, until one clicks |
| | `cleave-the-stone` | Natural breaks, thresholds, change points, and clusters |
| | `recut-the-facets` | Does the pattern hold in every subgroup? Simpson's Paradox |
| Test | `scratch-test` | Does the finding survive outliers dropped, windows moved, definitions changed? |
| | `match-the-pair` | Reconcile two sources that should agree |
| Set and certify | `set-the-stone` | Present the finding with its caveats in view |
| | `grading-report` | The four Cs certificate that travels with a shared analysis |

You don't need to run them in order. Turning the gem is often the first thing someone asks for, and the views it shows are what send you back to the earlier stages.

Stay inside rotation here. If a view would need filtering, a new definition of what's being measured, or a check on whether a pattern is real, hand off to `recut-the-facets`.

## The rules

- **Same stone.** Every fact in a view comes from what the user gave you or what's already in the conversation, the repo, or the files they pointed at. Don't add tasks, rows, options, or numbers they didn't have.
- **Nothing dropped quietly.** If something doesn't fit the current view, list it under "doesn't fit this view." If a data view shows the top 20 of 412 rows, say so on the view.
- **Empty cells stay empty.** No owner means `?`, not a guess. Missing values in data stay missing and get counted, not filled. A blank they didn't know was there is often what was missing.
- **Compute, don't eyeball.** For any data bigger than a few rows, run code (Python with pandas, DuckDB, or SQL against the source) to build the view. Every number on screen has to come from a calculation.
- **No advice.** No "I'd suggest" and no "the next step is." A data view gets one plain caption of what's visible ("Three customers are 61% of revenue"), never why it happened or what to do about it.
- **One view per turn.** Keep it to a screen, then stop. End with the next two or three views you'd try, as a short list they can pick from or skip with "next."
- **Don't repeat a view.** Keep track of what you've shown this session.

## Step 1: Find the stone

Gather the material before drawing anything: the plan, the notes, the thread, the file, the query result. If there's nothing concrete, ask one question: "What are you trying to understand? Paste it or point me at it."

Then give a one-line inventory so the user can check you have the whole stone.

- Facts: "Working from 14 tasks, 3 people, 2 deadlines, and the open question about pricing."
- Data: "412 rows, Jan through Oct 2026. Columns: date, region, product, units, revenue. 9 rows missing region."

For data, that inventory comes from actually loading the file: row count, columns and types, date range, distinct counts for categories, and missing values. If they correct it, fix it before turning.

## Step 2: Pick the first view

Start with a shape that's different from the one the material is already in. If they handed you a list, don't open with a list. If the data is a flat table sorted by date, don't open with a table sorted by date. The first turn should feel like a different angle, not a reformat.

For data, a good first view is often the one that reveals the shape of the whole set: a distribution or a grouped total, before any trend.

## Views for facts: plans, projects, decisions

| View | Arranges the facts by | Good when |
|---|---|---|
| Timeline / Gantt | When things happen and how long they take | Dates exist, or should |
| Board | Status: not started, in progress, blocked, done | A pile of tasks with mixed progress |
| Table | Attributes as columns: owner, cost, effort, due, status | Lots of items with comparable properties |
| Dependency map | What has to happen before what | Everything seems to have to go first |
| Critical path | The longest chain of must-happen-first steps | A deadline and too many tasks |
| Who's holding what | Person by person, what's on their plate | People are waiting on people |
| 2x2 | Two axes from the facts, like effort vs. impact | Too many options of similar weight |
| Backward from done | The finished state, then each step back to today | The goal is clear but the start isn't |
| Knowns, assumptions, unknowns | How sure each fact is | Decisions stall on uncertainty |
| One sentence | The whole thing in a sentence, then a paragraph | He's lost the thread of what it's for |
| For someone new | Explained to a person who's never seen it | He's too close to it |
| Money / time / attention | Where each resource goes | The plan is fine but the budget isn't |
| Checklist | What would have to be true to call it done | "Done" is fuzzy |
| Questions | Every open question, grouped by who can answer it | It's mostly waiting on answers |

## Views for data

| View | What it shows | Good when |
|---|---|---|
| Grouped by each dimension | Totals or counts split by one category at a time (region, product, source) | You don't know which column matters |
| Pivot | Two categories against each other, one as rows and one as columns | One split looks flat but might hide another |
| Over time | The measure as a trend by day, week, or month | There are dates and nobody has plotted them |
| Against its own baseline | Each value next to its own group's normal: a round against its layout's usual score, a game against its pregame rating, a store against its own last year. Show the gap, as a residual or an index | The mix of what's measured changes over time, so the raw trend mostly tracks the mix. "Has the course gotten harder?" when new, harder layouts were added is this view |
| By cycle | Day of week, hour of day, month of year | A trend looks noisy |
| Distribution | Histogram or percentiles instead of an average | An average is doing all the talking |
| Share of total, cumulative | Each item's percent of the whole, sorted, with a running total | It feels like a few things drive everything |
| Rank and change in rank | Who's on top in each period and who moved | The totals barely changed but something did |
| Outliers | The rows furthest from the rest, shown in full | Something feels off but you can't find it |
| Small multiples | The same small chart repeated for each category | One chart with every series is a tangle |
| Two measures together | One measure against another, as a scatter or side-by-side columns | Two numbers might move together |
| Heatmap | A category against time, cells shaded by value | Patterns in when and where at once |
| Gaps | Where values are missing, zero, or duplicated, by column and period | The data's completeness is the open question |
| Three real rows | Three individual records walked through in plain language | The aggregates have stopped meaning anything |

Group, pivot, sort, count, sum, average, take percentiles, and take percent of total freely. Those are rotations: the underlying values don't change. Setting a value against its own baseline is a rotation too, as long as the baseline is the group's own average or an expected value already in the data (a scratch average, a pregame rating, a forecast column). Say which baseline you used on the view. Don't filter rows out, join in another source, or invent a new metric. If a view needs one of those, name it and offer `recut-the-facets`.

If a view shows one group beating another, or a number moving between periods, say that it hasn't been checked by slice yet. One extra line under the caption is enough: "Not yet checked by slice; `recut-the-facets` would test it."

The columns, axes, and categories come from the material. If there's no cost column, there's no cost view.

## Drawing it

In the terminal, Claude Code renders Markdown but not Mermaid. Use:

- **Tables** for tables, boards (one column per status), pivots, and who's-holding-what.
- **Text bars** for timelines and small bar charts: one row per item, `█` scaled to the value, with the scale or the numbers alongside.
- **Indented trees or `A → B → C` chains** for dependency maps and the critical path.
- **A 2x2** as a two-by-two Markdown table with the axis names in the header row and first column.

When a data view needs a real chart (a trend with hundreds of points, a scatter, a heatmap, small multiples), draw one. Follow the `dataviz` skill for form and color. Use the chart tool if one is available in the session. Otherwise render a PNG with matplotlib into a temporary folder and look at it before showing it. Offer to publish a page only if they want to keep or share a view; the point is speed, and the next turn might be the one that lands.

## When it clicks

They'll say something like "oh," "that's it," "wait," or start talking about a specific row. Stop turning. Say back in one line what the view exposed ("Nobody owns the vendor contract, and four things are waiting on it." or "Weekends are 40% of returns."), using their facts. Then ask what they want to do. Now advice is allowed, because they asked for it.

If five or six turns go by and nothing lands, say so and ask whether the stone is missing a piece: a constraint, a person, a deadline, a column. Sometimes being stuck means a fact is missing, and no rotation will show it.
