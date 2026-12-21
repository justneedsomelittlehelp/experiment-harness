# Experiment Harness

A Claude Code skill for projects whose work is **testing hypotheses**, not building features —
ML/prediction competitions, bot/agent competitions, and research playgrounds.

Descends from [project-harness](https://github.com/justneedsomelittlehelp/project-harness): keeps its
context-engineering core (budgets, routing table, path-scoped rules, one home per fact, an
anti-hallucination anchor) and replaces the phase roadmap with an experiment system.

## The division of labor

| Human | Claude |
|---|---|
| Hypotheses, research direction | Falsifiable experiment specs, prior-art checks |
| Model / agent architecture | Exact implementation, flags ambiguities |
| Eval protocol, promotion criteria | Runs seeds and sweeps, leakage audits |
| Promote / abandon decisions | Proposes verdicts with evidence |
| Spend above threshold | Compute ledger, stops idle machines |
| — | Experiment log, findings, retractions, git |

## What gets created

```
CLAUDE.md                  # role contract, routing table, status snapshot, stop points
docs/
  task-spec.md             # task anchor: data, metric, constraints, deadlines (stamped with source + date)
  code-map.md              # repo anchor: entry points, directory map, key symbols
  arch-foundations.md      # stack and dependency choices, with reasons
  eval-protocol.md         # splits, holdout, seeds, promotion rule, leakage checklist — frozen
  arch-<component>.md      # human-authored specs
  arch-harness.md          # harness version, audit (incl. doc-rot check), deferred components
experiments/
  LOG.md  EXP-NNN.md  INBOX.md  REJECTED.md  FINDINGS.md  COMPUTE.md
eval/                      # locked metric implementation
.claude/rules/             # eval-freeze, experiments, src-model, task-spec-sync, dependencies, code-map-sync, compute, harness (+ archetype)
.claude/settings.json      # (optional) doc-drift Stop hook, and the lint hooks
scripts/harness_lint.py    # deterministic checks of the docs and the experiment records
```

If some rule globs describe code that doesn't exist yet (an empty repo, or a game not revealed yet),
the harness schedules a one-time **Reality Check** at the end of EXP-000 that verifies them against
the real tree.

## Harness lint

`scripts/harness_lint.py` checks the harness without an LLM: Python 3 standard library only, same
files, same result. It catches what reminders miss:

- a routing row to a missing doc, a rule glob that matches nothing, or invariants that drifted
  from their doc
- a path a doc names that no longer exists (code-map's Status column tells planned and generated
  paths from stale ones)
- a LOG verdict that disagrees with its EXP file, or a REJECT missing from `REJECTED.md`
- a retracted number still in the Status block, or a PRELIMINARY baseline
- an eval change after the freeze with no Changelog row

```bash
python3 scripts/harness_lint.py --mode ci
```

```bash
python3 scripts/harness_lint.py --mode report
```

`ci` lists errors and exits 1 on any. `report` lists everything, for the harness audit. Optional
hooks run it after each doc edit and at the end of a turn, and it can run in CI. It never edits
experiment records, and it errors only when it reads both sides with certainty.

## Archetypes

- **Prediction** — fixed data + metric + submission, runtime-constrained inference, large-data handling.
- **Agent** — engine + opponent pool + ladder, pre-launch / launch-day / engine-patch modes, strategist inbox.

## Installation

```
/plugin marketplace add justneedsomelittlehelp/experiment-harness
/plugin install experiment-harness@experiment-harness
```

Or copy `plugins/experiment-harness/skills/experiment-harness/` into `~/.claude/skills/`.

### Updating

The skill and the harnesses it created are updated separately. First get the new skill:

```bash
claude plugin marketplace update experiment-harness
```

```bash
claude plugin update experiment-harness@experiment-harness
```

Or, inside a session, run `/plugin marketplace update experiment-harness`, then open `/plugin` →
Installed → experiment-harness → Update now, and run `/reload-plugins` or start a new session. If you
installed manually, copy the skill directory again.

Then, in each project that already has a harness, start a session and say **"upgrade harness"**. The
skill reads the version stamp in `arch-harness.md`, lists what's missing, and patches only after you
confirm. It never overwrites your own content or renumbers experiments.

## Usage

- "Set up an experiment harness for this competition" (with links or files)
- "Migrate this project from project-harness"
- "Upgrade harness" (repo set up with an older experiment-harness version)
- Ongoing: "process inbox", "new experiment: …", "run EXP-7", "log results", "status report",
  "retract F3", "audit harness", "lint the harness", "freeze", "submit", "engine updated",
  "postmortem"

## License

MIT
