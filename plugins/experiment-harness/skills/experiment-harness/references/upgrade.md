# Migrate and Upgrade

Two procedures: **Migrate** a project-harness repo into this harness, and **Self-upgrade** a repo
set up with an older experiment-harness version. Both are additive and non-destructive: never
overwrite user content, never delete history, present the plan and wait for confirmation.

---

## Migrate (from project-harness)

For repos set up with `project-harness` (CLAUDE.md routing table + `architecture_docs/` + `roadmap/`)
that have turned into experiment-driven work — e.g. a trading-model project whose "phases" became a
series of evals, audits and retractions.

### Detect

| Found | Meaning |
|---|---|
| `roadmap/PHASE_N.md` | Old planning layer — archive, don't delete |
| `architecture_docs/arch-foundations.md` | Keep — it is this harness's `arch-foundations.md` |
| `architecture_docs/arch-reference.md` | Becomes the code anchor (`code-map.md` role) |
| Other `architecture_docs/arch-*.md` | Keep; model docs become `arch-<component>.md` specs |
| An eval log / model history doc (e.g. `experiments/MODEL_HISTORY.md`, `EVAL_*.md`) | Source for LOG, FINDINGS, REJECTED backfill |
| `security_check/`, `Design.md` | Keep as-is if they still apply; not part of this harness |
| `Harness version: 1.6.0` (or later) in `architecture_docs/arch-harness.md` | project-harness's stamp — replaced in step 11, never kept alongside ours |
| A `Stop` hook in `.claude/settings.json` naming `roadmap/README.md` or `architecture_docs/` | project-harness's doc-drift hook — its events are wrong once the roadmap is archived (step 9b) |
| `Status: PLANNED` in `arch-reference.md`; "Pending: Reality Check" in CLAUDE.md | project-harness's Reality Check never ran — the code exists now, so run it as part of step 3 |
| `scripts/harness_lint.py` (project-harness v1.7.0+) and its lint hooks | Replaced by this skill's copy in step 9c; its hooks keep working (the script picks the experiment profile itself). A Status column already in `arch-reference.md`'s File Map stays: it is the registry when that file plays the code-map role |

### Procedure

1. **Read everything first**: CLAUDE.md, the roadmap README, every arch doc header, and the full
   model-history/eval docs. Delegate to a subagent if they're long.
2. **Path choice (ask the human):** keep `architecture_docs/` in place and point the routing table
   at it, or move to `docs/`. Keeping in place is the default — fewer broken links. If
   `arch-reference.md` is kept, it plays the `code-map.md` role; don't create both.
3. **Anchors**: build `task-spec.md` from the existing data/feature/label docs (UNKNOWN where not
   verifiable). Run the doc-rot check on `arch-reference.md` and fix it before relying on it. If it
   still says `Status: PLANNED`, replace its planned tables with the real tree, delete the Status
   line, and drop the "Pending: Reality Check" line from the old CLAUDE.md.
4. **Reconstruct the eval protocol** from what the project actually does now (walk-forward folds,
   embargo, holdout period, seeds). Present it to the human for approval — this is the first time
   it becomes frozen.
5. **Backfill the experiment system** from the history doc:
   - one `LOG.md` row per historical eval/stage, numbered `H01, H02…` (historical, no EXP files)
   - rejected directions → `REJECTED.md` with the stated reason
   - current beliefs → `FINDINGS.md`; any claim the history marks as retracted/corrected goes in as
     a ⚠ RETRACTED entry, keeping both numbers
   - future work listed in the history → `INBOX.md`, source = human
   New experiments start at `EXP-001`.
6. **Attribution pass:** where the history says "decided" but the evidence is an AI suggestion, tag
   the INBOX/FINDINGS source accordingly or ask the human.
7. **Archive the roadmap**: move `roadmap/` → `archive/roadmap/`, remove its routing rows, add a
   note in `arch-harness.md`.
8. **Rewrite CLAUDE.md** with the experiment template, preserving any project-specific coding rules
   and env var notes from the old file. Status block from the latest history section.
9. **Rules:** add `eval-freeze`, `experiments`, `src-model`, `task-spec-sync`, `code-map-sync`,
   `compute`; keep the old `dependencies.md` and `reference-sync.md` if present (reference-sync
   covers code-map-sync — keep one); update `harness.md`; keep domain rules whose globs still match
   (check each with the Glob tool).
9b. **Stop hook:** if `.claude/settings.json` has project-harness's doc-drift `Stop` hook, show it to
   the human and offer to replace it with this harness's version (`templates.md` § Doc-drift Stop
   hook) or remove it. Edit only that `Stop` entry; keep every other setting in the file.
9c. **Harness lint:** copy this skill's `scripts/harness_lint.py` into the project (replacing a
   project-harness copy), wrap mirrored Invariants in `harness:invariants` markers on both sides,
   and give code-map (or the kept `arch-reference.md`) a Status column, as in the Self-upgrade
   rows for v0.2.0. Offer the lint hooks and CI (SKILL Step 7d). The backfilled `H01…` LOG rows have
   no EXP files; the lint skips them.
10. **Memory pass:** read auto memory's files (`~/.claude/projects/<project>/memory/`) and review them with the human. Entries that state facts now
    homed in the harness (scores, stage status, "current best strategy") are deleted; pointer
    entries are rewritten in the `When <situation> → read <path> (<what's there>)` format and
    repointed. Pay special attention to numbers the history later retracted.
11. Stamp `Harness version: experiment-harness v<X.Y.Z>` in `arch-harness.md`, replacing any
    project-harness stamp (a bare `1.6.0` would later be misread as this skill's version). Present the full plan (moves, backfilled rows, new
    rules) → confirm → execute → run `python3 scripts/harness_lint.py --mode ci` and list any error
    the migration didn't cause for the human → commit `[harness] migrate to experiment-harness v<X.Y.Z>`.

### Don't

- Don't rewrite history docs into new wording — link to them; they are the primary record.
- Don't silently promote numbers from a history doc that the doc itself later retracted.

---

## Self-upgrade (older experiment-harness → this version)

### Detect the installed version

Read `Harness version` in `docs/arch-harness.md` — or `architecture_docs/arch-harness.md` in a
repo migrated from project-harness that kept that folder in place. Only a stamp that says
`experiment-harness v<X.Y.Z>` counts; a bare number is project-harness's, which means the repo was
never migrated (→ § Migrate). If it's missing (repos from v0.1.0–v0.1.2 have no stamp), infer it
from the table below — the first row whose check fails is where the upgrade starts. Apply only rows
newer than the stamp.

| Added in | Check | If missing, do |
|---|---|---|
| v0.1.1 | CLAUDE.md has a `## Memory` section | Add it from the template; run the memory pass below |
| v0.1.2 | Memory section uses the `When <situation> → read <path> (<what's there>)` format | Replace the pointer rule; rewrite existing memory entries in that format; drop entries duplicating a routing row |
| v0.1.3 | `docs/code-map.md` exists | Create it from the actual tree (entry points, directory map, key symbols) — only files that exist |
| v0.1.3 | `docs/arch-foundations.md` exists | Create it from `requirements`/`pyproject`/lockfiles and the scoring env in `task-spec.md`; ask the human for reasons you can't infer |
| v0.1.3 | Rules `dependencies.md` and `code-map-sync.md` exist | Create with globs matching the real tree |
| v0.1.3 | Every doc header has *Related docs*; arch-harness has the stamp, Audit Log and 7-step audit | Add the missing lines/sections without touching existing content |
| v0.1.3 | Rule files that guard a doc mirror its Invariants block | Copy the doc's Invariants into the rule (or ask which one is right if they differ) |
| v0.1.3 | CLAUDE.md routing table has rows for code-map and foundations; Delegation has the inline threshold | Add rows/lines; check the ≤120-line budget |
| v0.1.4 | No harness doc says the auto memory index loads "in full"; CLAUDE.md Memory says "No `MEMORY.md` in the repo", not "No root `MEMORY.md`" | Correct to "first 200 lines or 25KB of auto memory's `MEMORY.md`" wherever it's stated; reword the Memory line |
| v0.1.4 | The `arch-harness.md` audit has 8 steps: Glob-tool glob check (step 3) and `/doctor prompt-audit` (step 7) | Replace steps 3 and 7 from the template and renumber the memory step to 8; keep any project-specific steps the human added |
| v0.1.4 | Every rule glob matches at least one file (Glob tool) | For each that matches nothing, run the Reality Check items from the `arch-harness.md` template once, now. Don't add the section or the Pending line; the code already exists |
| v0.1.4 | `.claude/settings.json` has the doc-drift `Stop` hook | Optional. Explain what it does and what it costs (SKILL Step 7c); add it only if the human agrees, merged into any existing settings file |
| v0.1.5 | A repo with submissions or a ladder that has the doc-drift hook lists a submission event | Optional. Add the template's submission line to the hook prompt, pointed at where this repo records submissions |
| v0.1.6 | Audit step 7 has the human run `/doctor prompt-audit`; step 8 reads auto memory's files directly | Replace steps 7 and 8 from the template; keep any project-specific wording the human added |
| v0.2.0 | `scripts/harness_lint.py` exists | Copy it from this skill's `scripts/` and commit it. Do this first: the rows below use its output |
| v0.2.0 | The project copy is as new as the skill's (`python3 scripts/harness_lint.py --version`) | Replace it whole, never patch it. If someone edited the project copy, show the diff to the human first |
| v0.2.0 | Every rule that mirrors a doc's Invariants, and that doc, wrap the list in `<!-- harness:invariants:start/end -->` | Wrap the existing lists without rewording a line. Then run `--mode ci`: an E1 error means the two lists had already drifted. Show both sides and let the human choose the wording; don't merge them yourself |
| v0.2.0 | code-map's Directory Map and Artifacts tables have a Status column; its Invariants say "every row has a Status; every `built` row exists" | Add the column; rows whose path exists get `built`. Run `--mode ci --warnings` and draft one row per E6 warning with a proposed status (`planned (EXP-NNN)`, `generated`, `external`), preferring folder or glob rows. The human confirms each status before it's written. A path mentioned on purpose as history, or a placeholder the doc means as one (`run_X.sh`), gets `<!-- harness:ignore -->` instead of a row. Replace the Invariants line from the template |
| v0.2.0 | The `experiments.md` rule says the Verdict section opens with `Verdict: <WORD>` (PRELIMINARY among the words) and the LOG cell starts with the same word | Add the rule line; new EXP files follow the skill's current template. **Never rewrite existing EXP files**: the lint reads their first word when it can and skips the rest. If LOG or EXP files use the project's own words (KEEP, NO, PASS, DONE …), propose a `## Verdict vocabulary` table in `arch-harness.md` with the human: they say what each word means, and progress words map to `-` |
| v0.2.0 | The `arch-harness.md` audit opens with "Start with the lint report"; a pending Reality Check section (if any) has the new item 3; the `harness.md` rule has the code-map row and lint lines | Add the lead paragraph, item 3 and the two rule lines from the template; keep steps the human added and the step numbers |
| v0.2.0 | `.claude/settings.json` has the lint hooks (and CI has the lint job, if the project has CI) | Optional. Explain both (SKILL Step 7d) and add them only if the human agrees. Merge into the existing settings file, beside the doc-drift hook |

### Procedure

1. Run the detection table; list every missing item with the file it touches.
2. For each new doc, gather content from the repo first (no empty shells). What can't be inferred
   is asked, or recorded as `UNKNOWN — check <where>`.
3. Patch additively: insert sections, never rewrite existing prose, never renumber EXPs or findings.
   If an existing section conflicts with the new template, show both and ask.
4. **Memory pass** (for v0.1.1/v0.1.2 items): read the files in `~/.claude/projects/<project>/memory/`; delete entries stating facts with a
   repo home; rewrite pointers into the one-line format; remove pointers that duplicate routing rows.
5. Run the full harness audit (`arch-harness.md`) once, since new anchors make the doc-rot check
   possible for the first time. From v0.2.0 on, finish with `python3 scripts/harness_lint.py --mode
   ci`: fix what the upgrade itself broke; list errors that were already there (a stale path, a LOG
   verdict that disagrees with its EXP file) for the human with a suggested fix, and ask before
   changing content or records.
6. Set `Harness version` to this skill's version; add an Audit Log row; present the diff summary →
   confirm → commit `[harness] upgrade to experiment-harness v<X.Y.Z>`.
