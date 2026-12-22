# Data Gemology

A Claude Code plugin from [Coffee & Charisma](https://coffeeandcharisma.com/data-gemology) for looking at data the way a gemologist looks at a stone. Study the rough, check it for flaws, fakes, and treatments, and trace where it came from. Then turn it to see new angles, recut it to test whether a pattern holds, scratch-test the finding, and set and certify it before anyone else sees it.

It started with redoing the same sort of analysis on data, over and over, across personal and professional projects. A video by [@if.scott](https://www.tiktok.com/@if.scott) called it "turning the gem," and that became the idea for a set of gem skills for data analysis with an LLM.

`turn-the-gem` is the main skill. A project is a Gantt chart, a Trello board, and a spreadsheet all at once. When you're stuck, don't ask for a new answer. Ask to see the same thing another way, then another, until one of them clicks.

## Install

```bash
# in Claude Code
/plugin marketplace add brentgann/data-gemology
/plugin install data-gemology@data-gemology
```

The scripts use only the Python 3 standard library. There's nothing else to install.

## Skills

| Stage | Skill | What it does |
|---|---|---|
| Study the rough | `read-the-rough` | First look at a dataset: what one row is, keys, types, date range, how columns relate |
| Check the stone | `look-for-inclusions` | Data quality: missing, duplicate, impossible, and inconsistent values |
| | `spot-the-synthetic` | Fabricated or placeholder data: Benford's law, digit heaping, sentinel values, straight-lining |
| | `disclose-the-treatments` | What was done to the data before you got it: smoothing, imputation, capping, filters, sampling |
| | `trace-the-origin` | Where the data came from, how it was collected, and what changed along the way |
| Cut | `turn-the-gem` | The same facts or data from a new angle, one view at a time, until one clicks |
| | `cleave-the-stone` | Natural breaks, thresholds, change points, and clusters |
| | `recut-the-facets` | Does a pattern hold in every subgroup? Catches Simpson's Paradox |
| Test | `scratch-test` | Does a finding survive dropped outliers, moved windows, changed definitions, and resampling? |
| | `match-the-pair` | Reconcile two sources that should agree, with a bridge that closes to zero |
| Set and certify | `set-the-stone` | Present a finding with its caveats in view |
| | `grading-report` | A four Cs certificate (carat, clarity, color, cut) that travels with a shared analysis |

You don't have to run them in order. Ask to turn the gem on whatever you're looking at, and the views will tell you which stage to go back to.

## How the skills behave

- **Numbers come from code.** Any figure on screen comes from a calculation over every row, never an estimate.
- **Every count shows its n.** A rate in a slice of 12 rows says so.
- **Blanks stay blank.** Missing values are counted, not filled in.
- **Every filter is stated.** Nothing is dropped, capped, or changed without saying so.
- **Findings are things to ask about.** A failed Benford test or a pile of round numbers usually has an innocent cause, and the skills say what it might be.

## Tests

```bash
python3 tests/run_tests.py
```

Each defect found on real data has a test built from synthetic data that recreates it, so a fix can't quietly come undone. See [CHANGELOG.md](CHANGELOG.md) for what changed in each version.

## License

MIT. See [LICENSE](LICENSE).
