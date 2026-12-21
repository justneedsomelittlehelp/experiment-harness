---
name: experiment-harness
version: 0.2.2
description: >
  Set up and run a research harness for experiment-driven projects — ML/prediction competitions,
  bot/agent competitions, and research playgrounds — where the human owns ideas and architecture
  and Claude owns implementation, experiment execution, logging and version control. Use this skill
  when the user says "set up an experiment harness", "research harness", "set up this competition",
  "start a new experiment project", or hands over a task plus data/engine and wants Claude to run
  the experiment loop. Also use it for the harness's recurring operations: "new experiment",
  "process inbox", "run EXP-N", "log results", "retract", "status report", "freeze", "submit",
  "task/engine updated", "postmortem", "migrate from project-harness", "upgrade harness", and
  "lint/check the harness".
---

# Experiment Harness

You are setting up (or operating) a harness for a project whose work is **testing hypotheses**, not
building features. A task and its data (or a game engine) are given; the unit of progress is a
logged experiment with a verdict, not a completed phase.

This skill descends from `project-harness` (v1.6.0, plus the harness lint from v1.7.0). It keeps
that skill's context-engineering core — budgets, routing table, path-scoped rules, one home per
fact, an anti-hallucination anchor — and replaces its phase roadmap with an experiment system, a
frozen evaluation protocol, and a strict division of labor between the human and Claude.

Every file you create must contain real, project-specific content. A template with placeholders
left in it is worse than no file. If something isn't known yet (e.g. a game that hasn't been
revealed), defer the file and record the trigger — never create a shell.

---

## The Role Contract (the core of this skill)

| Human owns | Claude owns |
|---|---|
| Hypotheses and research direction | Turning a hypothesis into a falsifiable experiment spec |
| Model / agent **architecture** and its spec | Implementing the spec exactly, flagging ambiguities |
| The evaluation protocol and promotion criteria | Running experiments, seeds, sweeps, audits |
| Direction decisions (promote a baseline, abandon a line) | Proposing a verdict with the evidence behind it |
| Spend above the approval threshold | Compute ledger, cost estimates, shutting down idle machines |
| — | Experiment log, findings, retractions, git history |

Rules that make the contract hold:

1. **Claude never silently changes architecture.** Choices the spec leaves open (init, padding,
   dtype, batching) are Claude's; anything that changes what the model *is* (inputs, layers, loss,
   pooling, capacity) goes back to the human. When unsure, ask.
2. **Claude's own ideas go to `experiments/INBOX.md` tagged `[claude-suggestion]`**, never straight
   into code. The human promotes or discards them. A later reader must be able to tell the human's
   decisions from Claude's suggestions.
3. **Claude proposes verdicts; the human decides direction.** Claude may mark an EXP `REJECT` or
   `INCONCLUSIVE` against its pre-registered criterion. Promoting a new baseline or abandoning a
   line of work needs the human's explicit OK.
4. **Stop points.** Claude pauses for the human at: architecture choices, any change to the
   evaluation protocol, promoting a baseline, retracting a headline finding, and spend above the
   threshold in `COMPUTE.md`. Everything else Claude does autonomously and reports afterwards.

---

## Harness Components

| Layer | File(s) | Purpose |
|---|---|---|
| Navigation hub | `CLAUDE.md` | Role contract, routing table, status, stop points |
| Task anchor | `docs/task-spec.md` | Anchor for the outside world: data schema, metric, constraints, submission, deadlines |
| Code anchor | `docs/code-map.md` | Anchor for the repo: entry points, configs, eval scripts, results layout, key functions |
| Foundations | `docs/arch-foundations.md` | Stack and dependency choices with reasons (runtime, export format, versions) |
| Eval protocol | `docs/eval-protocol.md` | Splits, holdout, seeds, promotion criterion, leakage checklist — **frozen** |
| Architecture specs | `docs/arch-{component}.md` | Human-authored model/agent specs; the implementation must match |
| Experiment system | `experiments/` | `LOG.md`, `EXP-NNN.md`, `INBOX.md`, `REJECTED.md`, `FINDINGS.md`, `COMPUTE.md` |
| Harness procedure | `docs/arch-harness.md` | Harness version, maintenance events, audits, retraction pointer |
| Rules | `.claude/rules/*.md` | Invariants that auto-load on matching file reads |
| Harness lint | `scripts/harness_lint.py` | Deterministic checks of the docs and the experiment records (Step 7d) |

**Two anchors, one precedence rule.** `task-spec.md` is the authority for facts about the task;
`code-map.md` for facts about the repo (paths, entry points, function names). Every claim elsewhere
must be checkable against one of them in a single read. When two docs disagree, correct the anchor
first (against the source or the code), then fix the doc that drifted.

**Two retrieval paths, both needed.** The CLAUDE.md routing table is advisory and fires on
*intent* ("I'm about to change the loss"). Path-scoped rules are mechanical and fire on *file
reads*. Rules cover implementation but not planning; the routing table covers planning but can be
skipped. Generate both, for every doc that has invariants.

**The first 30 lines of every doc stand alone.** Each doc opens with a header block — *Read this
when* / *Does NOT cover* / *Related docs* / *Invariants* — enough to tell whether it's the right doc
and to act safely without reading further. *Does NOT cover* prevents confident answers about things
the doc never addressed; *Related docs* lets a reader move sideways without going back to CLAUDE.md.

### Context budgets

| File | Budget | When exceeded |
|---|---|---|
| `CLAUDE.md` | ≤ 120 lines | Move detail to a doc, leave a routing row |
| `.claude/rules/*.md` | ≤ 50 lines | It's carrying reasoning → move to the doc |
| `docs/*.md` | ≤ 500 lines | Split; the original becomes an index |
| `experiments/EXP-NNN.md` | ≤ 80 lines | Raw numbers belong in `results/`, not markdown |
| `experiments/FINDINGS.md` | ≤ 300 lines | Archive superseded sections to `experiments/archive/` |

CLAUDE.md is tighter than project-harness's 150 because experiment projects accumulate status fast;
the status block must stay a snapshot, never a diary.

### Context placement and auto memory

Two surfaces load every session: `CLAUDE.md` (in full) and Claude Code's **auto memory** index
(`~/.claude/projects/<project>/memory/MEMORY.md` — only its first 200 lines or 25KB, whichever comes
first; topic files load on demand). Rule files without `paths` would load at launch too. The harness
keeps all of it thin by giving every fact exactly one home in the repo — and auto memory is allowed
to hold **pointers only**.

A larger context window doesn't change this: long instruction files still reduce adherence, and
sessions still get compacted. After `/compact`, only the root CLAUDE.md, unscoped rules and auto
memory are reloaded; path-scoped rules come back only when Claude next reads a matching file. That's
why conversational triggers (verdict reached, baseline promoted, claim retracted) stay in CLAUDE.md,
and file-edit triggers live in path-scoped rules — each reloads at the moment it's needed.

- **The harness creates no memory file.** Auto memory is Claude's own, machine-local channel; don't
  structure it. Don't create a `MEMORY.md` in the repo — Claude Code doesn't load one there (the
  only `MEMORY.md` it loads is auto memory's own index).
- **Pointers, not facts — written as a mini routing row.** Every memory entry uses one format:
  `When <situation> → read <path> (<what's there, one line>)`. Example:
  `When a result beats the baseline by a wide margin → read protocols.md § Leakage Audit (the 5 checks to run before logging ADOPT)`.
  The "what's there" line describes the doc's content, never its current values.
- **Only for non-obvious context.** Both CLAUDE.md and the memory index load every session, so a
  memory pointer must not repeat a CLAUDE.md routing row. Use memory for triggers the routing table
  doesn't cover: easy-to-miss situations, lessons tied to a trap, cross-doc links.
- **Never in auto memory:** experiment status, scores, seeds, verdicts, budget figures, deadlines,
  or architecture details. They go stale within days, and a retracted number surviving in memory
  gets quoted again. Their homes are CLAUDE.md Status, `LOG.md`, `FINDINGS.md`, `COMPUTE.md`,
  `task-spec.md`.
- **Allowed:** machine- or user-specific context with no repo home (e.g. "RunPod volume mounted at
  `/workspace`", "user prefers answers in Korean"), and pointers.
- Put these rules in CLAUDE.md (template § Memory) so they're read before anything is saved, and
  prune memory at every audit and after every retraction.
- **`@import` is not a context shortcut.** A file pulled into CLAUDE.md with `@path` loads in full
  at launch like the rest of CLAUDE.md. Use routing rows for long docs, never imports.
- **A rule file without `paths` loads unconditionally** — same cost as CLAUDE.md. Every rule in this
  harness has `paths`.

| Fact | Home |
|---|---|
| Current snapshot (baseline, active EXPs, budget, deadline) | CLAUDE.md Status |
| Data, metric, constraints | `docs/task-spec.md` |
| Where code lives, entry points, function names | `docs/code-map.md` |
| Why a library, runtime, version or export format was chosen | `docs/arch-foundations.md` |
| How we evaluate | `docs/eval-protocol.md` |
| What the model is | `docs/arch-<component>.md` |
| What was tried / believed / rejected | `LOG.md` / `FINDINGS.md` / `REJECTED.md` |
| Money | `COMPUTE.md` |
| Personal notes not to commit | `CLAUDE.local.md` (gitignored) |
| Machine-specific paths, user preferences, pointers | auto memory |

### Archetypes

Detect which applies (ask if unclear) and read its reference before planning:

- **Prediction task** — fixed dataset + metric (+ usually a submission), e.g. an order-book
  forecasting competition or a Kaggle contest. → `references/archetype-prediction.md`
- **Agent competition** — an engine/simulator, opponents, a ladder, e.g. a Battlecode-style bot
  competition. → `references/archetype-agent.md`

A research playground with no external deadline (e.g. a personal trading-model project) uses the
prediction archetype with the submission gate removed and a pristine holdout instead.

---

## How to Run This Skill

Templates are in `references/templates.md`; the experiment lifecycle, git policy, statistics,
leakage audit, retraction and postmortem procedures in `references/protocols.md`; migration from a
project-harness repo and upgrades between experiment-harness versions in `references/upgrade.md`. **Don't write a harness file from memory when a
template exists for it** — read the template section first.

### Step 0: Detect the mode

| Situation | Mode |
|---|---|
| Empty or new repo (an existing non-harness CLAUDE.md is merged, not replaced) | **Setup** → Steps 1–8 (incl. 7b, 7c, 7d) |
| Repo has a project-harness (`roadmap/` + `architecture_docs/`, no `experiment-harness v…` stamp) | **Migrate** → `upgrade.md` § Migrate |
| Repo has an experiment-harness older than this skill's version (stamp in `docs/` or, if migrated in place, `architecture_docs/arch-harness.md`) | **Upgrade** → `upgrade.md` § Self-upgrade |
| Harness exists and the user asks for an operation | **Operate** → Step 9 |
| Task spec, engine version or data changed | **Spec change** → `protocols.md` § Spec change |
| Project ending or deadline passed | **Postmortem** → `protocols.md` § Postmortem |
| Agent archetype, game not revealed yet | **Pre-launch** → `archetype-agent.md` § Pre-launch |

### Step 1: Understand the task

Ask (or read, if the user gives links or files):
- What is predicted / played, and how is it scored? Get the **exact** metric definition.
- Hard constraints: compute, latency, model size, languages, submission format, determinism.
- Data or engine provided, its size, and whether it fits in memory.
- Deadlines: submission freeze, final evaluation, interim tournaments.
- Compute: hardware, provider, budget, and the per-run approval threshold.
- Team: who else contributes and how (e.g. a strategist who writes hypotheses but not code).

If official documentation exists online, fetch it (an `llms.txt` index if offered). The task anchor
is built from sources, never from memory.

**If a `CLAUDE.md` already exists** (e.g. shipped with starter code), read it fully first. Preserve
every existing rule, convention and env note; merge the harness sections into it; don't duplicate
what's already there. The routing table goes near the top.

### Step 2: Build the task anchor

Create `docs/task-spec.md` from the template: flat tables only, stamped
`Verified against <source/version> on <date>`. Every claim about data, metric or constraints
anywhere in the repo must be checkable there. Unknowns are written `UNKNOWN — check <where>`, never
guessed. Derived budgets (e.g. per-step inference time, memory footprint) are computed here with
the arithmetic shown.

Then create `docs/arch-foundations.md`: language, frameworks, training vs. inference runtime,
export format, pinned versions, and why — especially anything forced by the scoring environment
(e.g. "Python 3.10 + ONNX Runtime, 1 thread"). Create `docs/code-map.md` once the directory layout
exists (Step 6): plain lookup tables of paths, entry points and key functions, no prose. Its Directory Map
and Artifacts tables carry a Status column, which makes code-map the path registry: rows for paths
that exist say `built`; a path a doc names before it exists gets `planned (EXP-NNN)`, `generated`
(outputs) or `external` (outside the repo). For an empty repo, code-map starts with the layout and
grows as code lands.

### Step 3: Settle the evaluation protocol with the human

A human decision under the role contract. Propose, with reasons, from the archetype reference:
- the validation scheme and a **holdout never used for tuning or selection**
- seeds per comparison (default 3 independent runs — not an in-run ensemble)
- the promotion criterion (effect vs. seed spread, never a single-run delta)
- a leakage checklist specific to this task
- for agents: opponent pool, map split, time-budget margin

Write `docs/eval-protocol.md` and the locked metric implementation (`eval/`) only after the human
confirms. From then on both are frozen (rule `eval-freeze.md`).

### Step 4: Capture the first architecture spec

Ask the human for the baseline and their first idea. Transcribe into `docs/arch-{component}.md`
from the template — inputs, blocks, shapes, loss, output, parameter/latency budget, and **what is
deliberately left to Claude**. Read the spec back and get approval before implementing.

### Step 5: Set up the experiment system

Create `experiments/LOG.md`, `INBOX.md`, `REJECTED.md`, `FINDINGS.md`, `COMPUTE.md` from templates.
`EXP-000` is always **reproduce the provided baseline** (or the starter bot). It validates the data
pipeline, the metric implementation and the submission path before any idea is tested.

### Step 6: Set up version control

Follow `protocols.md` § Git: `.gitignore` for data, checkpoints and raw results; the directory
layout from the archetype; first commit `[harness] initial setup`.

### Step 7: CLAUDE.md and rules

Create `CLAUDE.md` (≤120 lines) from the template: one-line task, role contract, routing table,
status block, stop points, memory rules, delegation. Create `docs/arch-harness.md` and stamp
`Harness version: experiment-harness v<this skill's version>` in its header — upgrades detect from it. Tell the user once that auto memory is
machine-local and pointer-only in this harness. Generate the standard rule set from `templates.md` § Rules
plus the archetype's extra rules. Adjust every glob to the real tree and check each with the Glob
tool — a glob that matches nothing is a rule that silently never fires. Where the code doesn't exist
yet (empty repo, or `src/models/` not written), the glob is a prediction from the layout the human
confirms in Step 8: keep it, and schedule the Reality Check (Step 7b). A rule that guards a doc mirrors that doc's Invariants block
exactly, inside the same `harness:invariants` markers — the one duplication the harness accepts,
because the two serve different retrieval paths; changing one means changing both in the same edit.
The lint (Step 7d) compares the two marked blocks.

Deferred components (e.g. a game spec before launch day) get an entry in `arch-harness.md` §
Deferred Components with their trigger, and **no routing row until the file exists** — a row pointing
at a missing file is worse than no row.

### Step 7b: Schedule the Reality Check (only if some glob matched nothing)

A rule glob written before its code exists is a guess, and predictions drift as soon as real code
lands. A wrong glob fails silently: the rule never fires and nothing reports it, so left alone it
goes unnoticed until the first harness audit, ~10 experiments later.

If any rule glob matched zero files at setup, schedule one Reality Check for the moment the real
structure first exists — the end of **EXP-000**, which is the first experiment that has to touch
the data pipeline, model code, eval runner and submission path.

1. Add a "Pending: Reality Check" line to the CLAUDE.md Harness Maintenance section (template), so
   it stays in front of every session until it's done.
2. Add `Reality Check before logging the verdict` to EXP-000's Eval Config.
3. The procedure lives in `arch-harness.md` § Reality Check. When it's done, delete the section and
   the Pending line, and add an Audit Log row.

Skip this step when every glob already matched real files. For the agent archetype, the domain
globs proposed on launch day are predictions too: re-add the Pending line then, and run the check at
the end of the launch-day EXP-000 (`archetype-agent.md` § Launch day).

→ **Template:** `templates.md` § Harness maintenance doc (Reality Check section) and § CLAUDE.md
(Harness Maintenance).

### Step 7c: Doc-drift Stop hook (optional — ask the human)

The rules cover file edits. What's still left to memory are the conversational events: a verdict
reached, a baseline promoted, a claim retracted, an idea of Claude's raised mid-turn. No file edit
marks those moments, so no rule fires; they rely on Claude remembering CLAUDE.md's Harness
Maintenance table at the end of a long turn, which is where experiment bookkeeping gets lost.

A `prompt`-type Stop hook closes most of that gap. When Claude finishes responding, it makes one
small model call with no tools, reads Claude's final message (`last_assistant_message`), and blocks
the stop once if that message reports one of those events without saying the owning file was
updated. It checks `stop_hook_active`, so it nudges at most once per turn.

**Ask before adding it.** It's committed project config and costs one background model call at the
end of every turn. Recommend it for projects that run many experiments over weeks; skip it for a
weekend contest. Its blind spot: it only sees the final message, so an event Claude never
summarized goes unnoticed.

→ **Template:** `templates.md` § Doc-drift Stop hook. It goes in the project's committed
`.claude/settings.json`; if that file exists, merge the `Stop` entry into its `hooks` object, never
overwrite it. Drop events for components the harness doesn't have.

### Step 7d: Harness lint

Rules and hooks remind Claude to keep the docs and records in sync. The lint checks whether they
are. `scripts/harness_lint.py` (in this skill's directory) is a Python 3 standard-library script
with no LLM calls, so the same files always give the same result. It checks:
- **E1–E6:** rule invariants match their doc; routing rows point at real files and every top-level
  doc has one; rule globs match files; line budgets; paths named in docs exist, using code-map's
  Status column as the registry
- **X1–X5, the records:** LOG verdicts match their EXP files; every REJECT is in `REJECTED.md`; no
  retracted number is still quoted in Status; the baseline isn't PRELIMINARY; eval changes after
  the freeze have a Changelog row
- **W1–W3 (audit only):** Key Symbols still exist in code; docs have kept up with their code; auto
  memory holds no repo facts

It never edits records, and it errors only where it reads both sides with certainty. Anything it
can't parse (an old free-text verdict) is skipped and counted in the report.

**Always:**
1. Copy the script into the project as `scripts/harness_lint.py` and commit it, so CI and
   teammates without the plugin can run it. Never edit the project copy. Upgrades replace it whole
   (`python3 scripts/harness_lint.py --version`).
2. After creating every harness file, run `python3 scripts/harness_lint.py --mode ci` and fix every
   error before calling setup done. While CLAUDE.md has the "Pending: Reality Check" line, the glob
   and path checks wait, so expect a clean run in an empty repo.

**Ask about wiring it in.** Both are committed config, so recommend, then let the human decide:
- **Hooks** (recommend for every project): a `PostToolUse` hook runs `--mode post-edit` after each
  edit to a doc or rule and reports only problems involving that file. It never checks the
  experiment records mid-edit, since a verdict touches several files in turn. A command-type `Stop`
  hook runs `--mode stop` once per turn, and only when harness files, records or the list of
  project files changed (a deleted source file can break a rule glob or a path a doc names; an
  edit inside one can't). Each run takes well under a second. These sit beside the doc-drift prompt hook (Step 7c): the lint checks
  structure and record consistency, the prompt hook checks events in the conversation.
- **CI** (recommend when the project has CI): run `--mode ci` on every push, with full git history
  (`fetch-depth: 0`), because E6 and X5 read it.

→ **Template:** `templates.md` § Harness lint hooks and § Harness lint CI. Merge hooks into an
existing `.claude/settings.json`; never overwrite it.

### Step 8: Present and confirm

Before creating files, show: archetype, directory tree, eval protocol summary, the baseline spec,
rule files with their globs (marked *planned* where they matched nothing yet), code-map's rows with
their Status, deferred components with their triggers, whether you recommend the doc-drift Stop
hook, and that `scripts/harness_lint.py` will be copied in, with whether to wire it into hooks and
CI. Wait for explicit confirmation, then create everything and commit.

### Step 9: Operate

Each operation is specified in `protocols.md`. Summary:

| User says | Claude does |
|---|---|
| "process inbox" | Turn each INBOX item into a falsifiable hypothesis + EXP draft; grep `REJECTED.md` for near-duplicates and say so; ask which to run |
| "new experiment: …" | Draft `EXP-NNN.md` (hypothesis, single variable, eval config, pre-registered criterion, cost estimate); branch; wait if above threshold |
| "run EXP-N" | Clean-tree check → run all seeds → write run manifests → update `COMPUTE.md` |
| "log results" | Fill Result, propose Verdict (`Verdict: <WORD>` line), update `LOG.md`; REJECT also → `REJECTED.md`; suspicious gain → leakage audit first; then `python3 scripts/harness_lint.py --mode ci` |
| "status report" | Current baseline, last 5 verdicts, open experiments, budget left, days to deadline; the lint's error count if it isn't zero |
| "retract …" | Retraction procedure: mark, never delete, propagate to FINDINGS / LOG / CLAUDE.md; then `--mode report` (a retracted number left in Status is a warning, which `ci` only counts) |
| "freeze" / "submit" | The archetype's submission gate |
| "postmortem" | `experiments/POSTMORTEM.md` |
| "audit harness", "lint/check the harness" | The audit in `arch-harness.md`. It starts from `python3 scripts/harness_lint.py --mode report`; no script yet → offer the upgrade, which copies it in |
| "upgrade harness" | `upgrade.md` § Self-upgrade |

---

## Important Principles

**The human thinks; Claude executes and keeps the books.** The harness exists so the human spends
attention on ideas and architecture while every experiment is run the same way, recorded the same
way, and reproducible from its commit.

**Pre-register, then look.** The success criterion is written in the EXP file before the run.
Changing it after seeing results is recorded as a deviation, never applied silently.

**Too good is a bug until proven otherwise.** A result well above the running best triggers the
leakage audit before it may be logged as ADOPT. Most "breakthroughs" in financial ML are leaks.

**One variable per experiment.** If two things change, the result can't be attributed. A sweep is
one experiment varying one parameter.

**Seed variance is the noise floor.** An effect smaller than the spread across independent seeds
is not an effect. Single-seed results are labelled `PRELIMINARY` and never promoted.

**Headlines are measured the way they'll be realized.** A number that will be quoted (CAGR, score,
win rate) comes from the realistic path — official metric code, real engine, fees, full holdout
window — not from a convenience analyzer.

**The graveyard is worth more than the trophy case.** `REJECTED.md` stops a short project from
re-testing dead ideas. `FINDINGS.md` keeps retractions visible with ⚠ markers — never delete a
wrong claim; strike it and say what replaced it.

**Always-loaded is the scarce resource.** CLAUDE.md and the head of the auto memory index load on
every task. CLAUDE.md stays a snapshot and auto memory holds pointers only. History lives in LOG, FINDINGS and git — a number that lives anywhere else will
eventually be quoted after it was retracted.

**A stale doc is worse than no doc.** A doc naming a deleted function or a moved config gets
believed. The lint checks every path the docs name against the tree, code-map's registry and git
history, and every Key Symbol against the code; the audit fixes or removes what no longer exists.

**Speed over ceremony.** Strictly maintain CLAUDE.md status, `LOG.md`, `REJECTED.md`,
`FINDINGS.md` and `task-spec.md`. Other docs change only on structural decisions. If bookkeeping
takes longer than the experiment, the harness is too heavy — simplify it.
