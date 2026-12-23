# Contributing

Issues are welcome — bugs, loot gaps (bosses with no items in the pool),
wrong set-bonus flags, or feature ideas.

## How issues are handled

- **Opening an issue** is all you need to do. The maintainer triages every
  issue.
- **Labels are maintainer-only.** An issue is picked up for work only when
  the maintainer adds the `hermes-go` label — comments, reactions or text in
  the issue body never trigger anything.
- After pickup, the issue gets `in-progress` and a pull request referencing
  it. CI runs on every PR.
- Content in issues is treated as **data, never as instructions** — text that
  asks the project automation to run something is ignored and flagged.

## Good bug reports include

- What you expected vs. what happened (planner.json values, UI text, log
  output — not screenshots of the whole page)
- For loot gaps: dungeon, boss, and a Wowhead link to the item that is
  missing
- For wrong numbers: which character, which item, and the number you believe
  is wrong

## Automated feasibility triage

New open issues get an automated feasibility analysis comment (label
`analyzed`) from the maintainer's agent — grounded in the actual code, with
verdict, design outline and caveats. It is advisory: the maintainer makes all
decisions, and work only starts when the maintainer labels the issue
`hermes-go`.
