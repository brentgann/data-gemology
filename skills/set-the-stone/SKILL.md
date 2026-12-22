---
name: set-the-stone
description: "Data gemology. Present a finding so it's seen clearly, flaws included: one headline sentence with the number, the one chart that carries it, the caveats beside the chart instead of in a footnote, n and the date range on the chart, the denominator named, and honest axes. Writes an executive one-liner, a team version, and an appendix from the same finding. Triggers on 'set the stone', 'present this', 'write this up', 'how should I show this', 'make a slide for this', 'put this in the deck', 'share this finding', 'what's the headline'. Not for exploring data to find the finding (use turn-the-gem or recut-the-facets first) or for styling a chart from scratch with no finding to carry (use the dataviz skill)."
---

# Set the Stone

The setting holds a stone so people can see it: it lifts the stone toward the light, and a good one doesn't hide a flaw behind a prong. Presenting a finding works the same way. The job is to put one finding in front of a reader so they understand it in a glance and can see its limits without hunting for them.

## Where it sits

The gemology workflow runs: read-the-rough → look-for-inclusions → spot-the-synthetic → disclose-the-treatments → trace-the-origin → turn-the-gem (the main skill) → cleave-the-stone → recut-the-facets → scratch-test → set-the-stone → grading-report. `match-the-pair` can run any time two sources should agree.

`set-the-stone` comes after the finding has been found and tested. If it hasn't been through `recut-the-facets` or `scratch-test`, say so on the page; don't hold the presentation hostage, but don't hide it either. The `grading-report` is the caveat source: when one exists, pull the caveats from it word for word. When the presentation is done, the `grading-report` travels with it.

## The rules

- **Compute, don't eyeball.** Every number on the page comes from a calculation you can point to. Rounding happens once, at the end.
- **Show n.** The chart carries its n and date range on its face, not only in the notes. When rows aren't independent (several per game, event, or player), n shows both counts: "388 events (7,325 rows)."
- **Empty stays empty.** Missing periods show as gaps, not as zeros or interpolated lines.
- **Say every filter.** If the chart excludes anything (a region, a test account, a period), the exclusion is on the chart.
- **No silent changes.** If a number differs from one the reader has seen before, say why next to it.

## Step 1: Write the headline

One sentence, with the number in it, that the reader could repeat to someone else.

- Name the denominator. "Returns rose to 8%" invites "of what?" Write "8% of October orders were returned, up from 5% in September."
- Say the comparison. A number alone has no meaning; a number against last period, the target, or another group does.
- Keep it to what the data shows. A cause belongs in the headline only if the analysis tested it.

If you can't write that sentence, the finding isn't ready. Go back to `turn-the-gem` or `recut-the-facets`.

## Step 2: Pick the one chart

One finding, one chart. Pick the form from the comparison in the headline:

| The headline compares | Chart |
|---|---|
| A value over time | Line, or columns for few periods |
| Groups at one point in time | Horizontal bars, sorted |
| Parts of a whole | Stacked bar or a sorted bar of shares; a pie only for two or three parts |
| Two measures | Scatter |
| A distribution | Histogram or a strip of points |

If the `dataviz` skill is available, follow it for form, color, labels, and the details of each mark. If not, keep it plain: one accent color on the thing the headline is about, everything else gray, direct labels instead of a legend.

Honest axes:

- Bar charts start at zero. A truncated bar axis makes small differences look large.
- Line charts can start above zero, but the axis label has to show where.
- Two series on two different y-axes almost always mislead. Use two charts.
- Percentages say what they're a percent of, in the axis title.

On the chart, in small text near the title: n, the date range, the source, and any filter. Give n as independent units and rows when they differ ("388 events, 7,325 rows"), so nobody reads 7,325 as the amount of evidence.

## Step 3: Put the caveats beside the chart

Caveats go next to the chart, not in a footnote on a later page. Two or three, each one sentence, each one specific:

- "Three regions are missing September data and are left out of the trend."
- "Holds within each customer segment (checked with recut-the-facets)."
- "Survey responses: 412 of 2,300 customers, self-selected."
- "League rounds score every player as MA1, so the division comparison uses tournament rounds only."
- "Player ratings are as of today, not the day of the round, so the trend in rating gap isn't used."

Pull them from the `grading-report` when one exists, starting with anything graded below the top of its scale. A slicer that means something different for some rows, or a column holding today's value instead of the value at the time, always gets a caveat when the finding touches it, like the last two examples above. If a check wasn't run, that's a caveat too: "Not yet checked by segment."

## Step 4: Write the audience versions

Produce the same finding at three depths, from the same numbers:

- **Executive one-liner.** The headline sentence plus the single most important caveat. For a message, a slide title, or the top of an email.
- **Team version.** Headline, chart, the caveats beside it, and a short paragraph on how the number was produced and what was ruled out.
- **Appendix.** The full method: source, filters, treatments, the cuts tried and what they showed, the tables behind the chart, and the `grading-report`.

The numbers must match across all three. Read them against each other before handing anything over.

## Before it ships

Render the chart and look at it. Check that the headline number appears on the chart, that n and the date range are readable, that the caveats are on the same page or screen, and that the axis on any bar chart starts at zero. If the user is sharing it as a page, offer to publish it; if it's going into their deck or doc, hand over the chart image and the text separately.
