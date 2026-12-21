# Changelog

Versions of the `experiment-harness` skill.

### v0.2.2

Shared `scripts/harness_lint.py` 0.4.1, byte-identical to project-harness v1.7.2.

- **Stop mode now notices deleted and renamed files.** Its fingerprint used to hash only the
  harness docs and records, so deleting code a rule glob covers (E4) or a path a doc names (E6)
  stayed silent until CI. It now also hashes the project's file list (paths only, the same walk E4
  and E6 already use). A source file's content still doesn't count, since E4 and E6 only look at
  existence. Each change is still reported once. Measured on eleven real repos: 0.09-0.14 s with
  nothing changed; 0.11-0.25 s for a re-check, 0.91 s on the largest (4,028 files).
- **Experiment-profile messages use this skill's words.** E4 and E6 messages, and the report's
  "Next" lines and registry line, named project-harness's "File Map" and "a later phase". They now
  say code-map.md's Directory Map / Artifacts, `planned (EXP-NNN)` and "a later experiment". All
  profile wording sits in one place (`PROJECT_TERMS` / `EXPERIMENT_TERMS`, filled by `say()`).
  Project-profile output is unchanged, checked character for character on five project repos.
- Tests: 208 in both repos (17 new: stop mode with file deletions, additions and content-only
  edits; wording in both profiles).

### v0.2.1

- **One shared lint file.** `scripts/harness_lint.py` is now byte-identical to project-harness
  v1.7.1's copy, `HARNESS_LINT_VERSION` 0.4.0. Fix it in either repo, copy it to the other, and run
  both test suites.
- Routing tables keep an escaped `\|` inside its cell. This was a latent bug in the common code.
- Tests: 191, both suites, the same files in both repos apart from the script path.

### v0.2.0

**Harness lint.** `scripts/harness_lint.py` is a Python 3 standard-library script with no LLM calls
(same files, same result). Setup copies it into the project (Step 7d) and runs `--mode ci` before
it's done. It is project-harness v1.7.0's lint with an experiment profile; in its project profile
it behaves exactly like project-harness's copy, so the two can become one file.

- **Doc checks (E1–E6).** E1: rule invariants equal their doc's (marked blocks). E2/E3: routing
  rows point at real files, and every top-level doc in `docs/` has one. E4: rule globs match files.
  E5: budgets. CLAUDE.md 120, docs 500, FINDINGS 300; an EXP file over 80 lines is a warning, since
  it's a finished record. E6: paths named in CLAUDE.md, `docs/` and rules exist. `experiments/` is
  never scanned.
- **Record checks (X1–X5).** X1: a LOG verdict matches its EXP file. X2: every REJECT is in
  `REJECTED.md`. X3 (warning): a number a retraction struck out isn't still quoted in Status. X4:
  the baseline isn't a PRELIMINARY result. X5 (warning): eval changes after the freeze have a
  Changelog row. Errors only where both sides parse; old free-text verdicts are skipped and counted.
  Records are never edited.
- **Audit checks (W1–W3, report only).** W1: code-map's Key Symbols exist in the code. W2: a doc has
  kept up with the code its rule covers. W3: auto memory lines that look like repo facts
  (read-only).
- **Modes.** `ci` (errors, exit 1), `stop` (a command Stop hook, once per change, silent first run),
  `post-edit` (a PostToolUse hook; docs and rules only, never the records mid-edit), `report`
  (everything, for the audit).
- **code-map.md is the path registry.** Directory Map and Artifacts get a Status column: `built`,
  `planned (EXP-NNN)`, `generated`, `external`. Its invariant becomes "every row has a Status; every
  `built` row exists".
- **Templates.** `harness:invariants` markers on the Invariants of `eval-protocol.md`,
  `arch-foundations.md` and `arch-<component>.md` and on the rules that mirror them. The EXP Verdict
  section opens with `Verdict: <ADOPT | REJECT | INCONCLUSIVE | PRELIMINARY>`, and the LOG cell
  starts with the same word. There's an optional Verdict vocabulary table in `arch-harness.md` for
  projects with words of their own. Also: lint hooks and CI, the audit's "Start with the lint
  report" lead, and Reality Check item 3 flipping rows to `built`.
- **Operate.** `ci` after "log results"; `report` after "retract" and for "audit harness" / "lint
  the harness".
- **Upgrade and Migrate rows** copy the script, wrap existing invariant lists in markers without
  rewording them, add the Status column (existing rows `built`; the human confirms a draft row per
  warning), and change the Verdict template only. Existing EXP files are never rewritten.
- Spec and dry-run log: `design/harness-lint.md`. Tests: `tests/` (185, Python 3.9 and 3.15).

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
