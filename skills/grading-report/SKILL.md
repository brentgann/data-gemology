---
name: grading-report
description: "Data gemology. The certificate that travels with any analysis that gets shared. Grades the dataset and the analysis on four Cs: Carat (enough data for the question), Clarity (flaws in the data), Color (bias and who's represented), and Cut (the right grain, and which cuts were tested). Records the source, the treatments disclosed, and what wasn't checked. Every grade cites its evidence, and a C stays ungraded if its check didn't run. Triggers on 'grading report', 'grade this data', 'can I trust this', 'write up the caveats', 'what are the limitations', 'data quality summary', 'methodology note', 'certificate', or any analysis about to be shared, published, or handed to a decision-maker. Not for running the checks themselves; it collects what the other gemology skills found and says which ones didn't run."
---

# Grading Report

A gem's grading certificate travels with the stone. It records the four Cs, any treatments, and where the stone came from, so a buyer can trust it without re-examining it. An analysis that's going to be shared needs the same thing: a short, standard record of how good the data is, what was done to it, what was tested, and what wasn't.

This skill doesn't run checks. It gathers what the other gemology skills found in this session, grades each C from that evidence, and names every check that didn't run.

## Where it sits

The gemology workflow runs: read-the-rough → look-for-inclusions → spot-the-synthetic → disclose-the-treatments → trace-the-origin → turn-the-gem (the main skill) → cleave-the-stone → recut-the-facets → scratch-test → set-the-stone → grading-report. `match-the-pair` can run any time two sources should agree.

`grading-report` is last. It feeds `set-the-stone`, which pulls its on-page caveats from here, and it goes in the appendix of whatever gets shared. If a C can't be graded because its check didn't run, offer to run that skill now, or leave the C ungraded.

## The rules

- **Never assume a grade.** A C is graded only from evidence produced in this session (or a prior report the user hands you). No evidence, no grade: write `Ungraded` and name the check that would grade it.
- **Cite the evidence.** Every grade has one to three lines saying what it rests on, with numbers.
- **Compute, don't eyeball.** If a figure in the report isn't already in the session, compute it before writing it down.
- **Show n.** The total, and the smallest n among the slices the finding depends on.
- **Empty stays empty.** A field with nothing to report says `None found` only if the check ran; otherwise `Not checked`.
- **Say every filter.** Every row or period excluded goes in Treatments, with its count.

## The scale

Each C gets one of five grades. Keep the words fixed so reports can be compared.

| Grade | Means |
|---|---|
| Fine | Checked, and nothing found that would change the finding |
| Good | Checked; small issues, stated, that don't change the finding |
| Fair | Checked; issues that could change the finding's size or reach, stated beside it |
| Poor | Checked; issues serious enough that the finding shouldn't be shared without them up front |
| Ungraded | The check didn't run |

## The four Cs

**Carat: is there enough data for the question?**
Evidence: total n, counted in independent units and in rows ("388 events, 7,325 rows"), the smallest number of units in any slice the finding relies on, and coverage (the share of the population or period the data covers). Rows from the same game, event, or player aren't independent, so grade on the unit count, not the row count. Comes from `read-the-rough` and the slice counts from `recut-the-facets` and `scratch-test` run with `--cluster`. A finding that rests on fewer than about 30 units in a slice, or on a few weeks of a seasonal business, is Fair at best, however many rows it has. If no one said what the independent unit is, write rows only and say so in the evidence.

**Clarity: what flaws are in the data?**
Evidence: missing values, duplicates, impossible values, broken joins, and any reconciliation gap, with counts. Comes from `look-for-inclusions` and `match-the-pair`. Grade on whether the flaws touch the columns and rows the finding uses, not on how many flaws exist overall.

**Color: is the data biased, and who's missing?**
Evidence: who's in the data and who isn't, how rows got selected, whether any of it looks fabricated or placeholder. Comes from `trace-the-origin` and `spot-the-synthetic`. A self-selected survey or a dataset of only the customers who stayed is at most Fair, even when everything else is clean.

**Cut: is it at the right grain, and was it tested?**
Evidence: the grain of the data against the grain of the claim, the slicers tried and whether the finding held in each (from `recut-the-facets`), and what changed it or didn't (from `scratch-test`). A comparison never checked by slice is Ungraded, not Fine.

Two problems cap Cut at Fair until they're handled, because a clean-looking result can come straight out of them:

- **A slicer that means something different for some rows.** League play that scores everyone as one division, a "region" field that's the billing address for some customers and the shipping address for others. A comparison inside that slicer mixes two meanings. Name the rows it applies to, and either drop them from that slice or don't use the slicer.
- **A column holding today's value instead of the value at the time.** A player's current rating next to a round from five years ago, a customer's current plan next to last year's orders. Any trend against that column is partly an artifact of when the data was pulled. Say which column, and use a value from the time if one exists.

## Beyond the Cs

- **Source.** Where the data came from, who produced it, when it was pulled. From `trace-the-origin` and `read-the-rough`.
- **Treatments.** Everything done to the data before and during the analysis: filters, exclusions with counts, imputation, smoothing, adjustments, unit conversions, joins. From `disclose-the-treatments` plus anything done in this session.
- **Not checked.** Every gemology skill that didn't run, by name, and any known check outside them that wasn't done. This list is part of the report, not an apology for it.

## Writing it

Use the template in `references/report-template.md`. Fill it from the session:

1. List which gemology skills ran this session and which didn't.
2. For each C, gather the evidence those skills produced. Grade it, or mark it `Ungraded`.
3. Fill Source, Treatments, and Not checked.
4. Write the summary line last: the finding, and the lowest grade among the four Cs with its reason.

Keep it to one page. If the user asks whether the data can be trusted, the report is the answer, and its lowest grade is the honest one-word version.

Save it next to the analysis (for example `grading-report.md`) so it travels with the work, and hand it to `set-the-stone` for the caveats.
