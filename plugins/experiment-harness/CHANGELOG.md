# Changelog

Versions of the `experiment-harness` skill.

### v0.1.6

- **The human runs `/doctor prompt-audit`.** Claude can't invoke built-in slash commands, so audit
  step 7 now has Claude ask the human to run it and paste the report, then review the proposals
  together. Without the report the step is logged as "pending: prompt-audit", never as done.
- **Auto memory is read from its files.** The audit, retraction and migration steps point at
  `~/.claude/projects/<project>/memory/` instead of telling Claude to open `/memory`.

### v0.1.5

- **Doc-drift hook covers submissions.** The template's prompt gains a submission/leaderboard event
  (its note already told you to drop it for a research playground, but the event itself was missing).
- The audit's `/doctor prompt-audit` step names "this project's equivalent freeze rule", for repos
  that freeze a pre-registration or a verification protocol instead of an eval protocol.

### v0.1.4

Brings in project-harness v1.6.0, a pass against the Claude Code docs as of December 2026, adapted
to experiment projects.

- **Corrected the auto memory fact.** Only the first 200 lines or 25KB of auto memory's `MEMORY.md`
  load at session start, not the whole index. The context-placement text now also says which
  instructions come back after `/compact` (root CLAUDE.md, unscoped rules, auto memory) and which
  return only on the next matching read (path-scoped rules). That's why conversational triggers
  such as a verdict, a promotion or a retraction stay in CLAUDE.md. "No root `MEMORY.md`" is
  reworded to "No `MEMORY.md` in the repo", so it can't be confused with auto memory's own index.
- **Reality Check (Step 7b).** A rule glob written before its code exists is a guess, and a wrong
  glob fails silently. If any glob matches no files at setup, the harness schedules one Reality Check
  at the end of EXP-000, the first experiment that touches the pipeline, model, eval runner and
  submission path. It sits in a CLAUDE.md "Pending" line and in EXP-000's Eval Config. The check
  verifies every glob with the Glob tool, brings `code-map.md` up to the real tree, and records where
  the build diverged from the plan. The trigger is "a glob matched nothing", not "the folder was
  empty", so it also covers starter-code repos with no `src/models/` yet. The agent archetype re-arms
  it on launch day, when the domain globs are new predictions.
- **Optional doc-drift Stop hook (Step 7c).** A `prompt`-type Stop hook reads Claude's final message
  and blocks once when it reports an experiment event without naming the record that was updated:
  a verdict without a `LOG.md` row, a promoted baseline, a retraction, a Claude idea that skipped
  INBOX, compute spend, a dependency or task-spec change, or a new doc. It's opt-in, because it
  costs one background model call per turn, and Step 8 asks the human.
- **Harness audit uses the built-in tools.** It now has 8 steps. Rule globs are checked with the
  Glob tool, the `InstructionsLoaded` hook is named for debugging a rule that doesn't load, and a
  new step runs `/doctor prompt-audit`. Its proposals never weaken a stop point or the eval freeze
  without the human's OK.
- **Migration knows v1.6.0 project-harness repos.** It replaces project-harness's version stamp
  instead of keeping it next to ours, resolves a pending `Status: PLANNED` / Reality Check, and
  offers to replace or remove project-harness's Stop hook, whose events point at the archived roadmap.
- **Self-upgrade finds in-place migrations.** It reads the stamp from `architecture_docs/` when a
  migration kept that folder, and counts only an `experiment-harness v…` stamp. Step 0 no longer
  mistakes a migrated repo for an unmigrated project-harness one.
- **README:** an Updating section for the plugin and for existing harnesses.

### v0.1.3

- **Two anchors.** `docs/code-map.md` (entry points, directory map, key symbols; only files that
  exist) joins `task-spec.md`, with one precedence rule: when docs disagree, fix the anchor first.
- **`docs/arch-foundations.md`** records stack, runtime, export format and pinned versions, with
  reasons. New rules `dependencies.md` and `code-map-sync.md` keep both docs current.
- **Doc-rot audit.** The harness audit greps every path and symbol the docs name and fixes or
  removes what no longer exists. `arch-harness.md` gets a version stamp, an Audit Log and a 7-step
  audit.
- **Rule files mirror their doc's Invariants block** word for word, the one duplication the harness
  accepts.
- **Self-upgrade procedure** for repos set up with an older experiment-harness version, detected from
  the version stamp or, for unstamped repos, from a detection table.
- Every doc header gains *Related docs*; Delegation gains an inline threshold.

### v0.1.2

Folded into the v0.1.3 release.

- **Memory pointers have one format:** `When <situation> → read <path> (<what's there>)`, only for
  triggers the routing table doesn't already cover.

### v0.1.1

Folded into the v0.1.3 release.

- **CLAUDE.md gets a `## Memory` section.** Auto memory holds pointers and machine-specific notes
  only, never experiment status, scores, verdicts, budgets or deadlines.

### v0.1.0

- Initial release, descended from project-harness v1.5.0: role contract, task anchor, frozen eval
  protocol, experiment system (`LOG`, `EXP-NNN`, `INBOX`, `REJECTED`, `FINDINGS`, `COMPUTE`),
  path-scoped rules, prediction and agent archetypes, and migration from project-harness.
