# harness-lint for experiment-harness

Working spec and stage log. The plan is the handoff written from project-harness
(`project-harness/design/harness-lint-handoff-experiment-harness.md`, 2026-12-21). That handoff
revises the external brief (`harness-lint-brief-experiment-harness.md`). The common checks' own spec
and false-error log are in `project-harness/design/harness-lint.md` (read it before changing E1–E6).

Decisions taken before stage 1 (the human, 2026-12-21, "as recommended"):

- **D1:** code-map.md gets a Status column (registry), and its invariant becomes "every row has a
  Status, and `built` rows exist". Templates change in stage 2.
- **D2:** an optional, per-project Verdict vocabulary table in `arch-harness.md`.
- **D3:** X5 starts as a warning.
- **D4:** X3 starts as a warning.

## Shape: one file, two profiles

`scripts/harness_lint.py` is project-harness's 0.3.0 script plus a `Profile`:

| | `project` | `experiment` |
|---|---|---|
| Routed docs (E3), doc budget (E5), orphan-marker warning (E1) | `{docs}/arch-*.md` | every top-level `{docs}/*.md` (not `docs/sources/`) |
| Rule pointer (E1, W2) | last backticked `arch-*.md` | last backticked `docs/<name>.md`, or a bare `<name>.md` that exists in `docs/` |
| Registry and W1 source | `arch-reference.md` | `code-map.md` (falls back to `arch-reference.md` in a migrated repo that kept it) |
| CLAUDE.md budget | 150 | 120 |
| Record budgets | none | `experiments/EXP-*.md` 80 (**warning**), `FINDINGS.md` 300 (error); `experiments/archive/` exempt |
| X checks, records in the stop fingerprint | no | yes |

`--profile auto` (default) picks `experiment` when `experiments/LOG.md`, `{docs}/code-map.md` or
`{docs}/task-spec.md` exists. In the `project` profile every check behaves as in project-harness's
copy: its 89 tests are ported unchanged (`tests/test_harness_lint.py`) and pass.

**Shared since 2026-12-21 (v0.2.1 here, project-harness v1.7.1):** both skills ship one
byte-identical `harness_lint.py`, `HARNESS_LINT_VERSION = "0.4.0"`. Hooks and CI pass `--profile`
explicitly. Sync rule: fix it in either repo, copy the file to the other, and run both test suites
there. Both repos carry the same two test files, differing only in `SCRIPT`: 95 project-profile
tests (the 89 plus TestSharedFixes) and 96 experiment-profile tests.

## Experiment-record checks

General rules: skip everything when `experiments/LOG.md` doesn't exist (OpenWeights). Never edit
records. Error only when both sides parse. Unparsed and skipped rows are counted in `report`.
**X checks never run in `post-edit`:** a verdict touches the EXP file, then LOG, then REJECTED, and
a check between those edits would block halfway. They run in `stop`, `ci` and `report`.

**Tables.** A table is a header row followed by a separator row. `\|` is a literal pipe inside a
cell. A row whose cell count differs from its header (an unescaped `|`) is counted as malformed and
skipped.

**Verdict parsing** (`parse_verdict`). Strip links, list/quote markers, `*_\``, and a leading
`Verdict:`. Take the first word, case-sensitive. It counts if it is canonical (`ADOPT`, `REJECT`,
`INCONCLUSIVE`, `PRELIMINARY`; `REJECTED` → `REJECT`) or listed in the vocabulary table. Words
mapped to `-` stay unparsed. Unparsed on purpose:

- "Hypothesis REJECTED in part": a partial reject isn't a REJECT
- "step 2: ADOPT"
- struck-out text (`~~ADOPT~~`)
- unfilled template options (`ADOPT | REJECT | ...`)

EXP side: the first non-empty line of the first `## Verdict…` section.

**Vocabulary** (D2). A table under a `## Verdict vocabulary` heading in `arch-harness.md`:
`| Word | Means |`, words comma- or slash-separated, `-` for progress words.

**X1: LOG verdict = EXP verdict (error).**
- Considers LOG rows from any table with an EXP/ID column and a Verdict column whose id matches
  `^\d{3}[a-z0-9-]*$`. `D3b` and `—` are skipped.
- Rows with `⚠ … retracted` or `STALE?` anywhere are skipped.
- EXP file lookup order: `experiments/EXP-<id>.md`, then `experiments/archive/EXP-<id>.md`, then
  `EXP-<id>-<slug>.md` in either folder. A slugged file whose stem is itself another LOG id
  (`EXP-006a-r.md` for id `006a`) isn't taken.
- No file: warning. Both sides parsed and different: error.

**X2: every REJECT is in REJECTED.md (error).**
- Covers ids from LOG plus EXP files that no LOG row names. The verdict comes from the EXP file,
  else the first parsed LOG row. Retracted rows are skipped.
- Ids are read from REJECTED.md's `EXP` column: `EXP-012`, `012`, lists. Ids inside other names
  (`SUB-012`, `c144k`) don't count. With no EXP column anywhere, every `EXP-<id>` in the file counts.
- Leans toward pass: `018b` passes when `018` is listed, and `002` passes when its arms `002a`,
  `002b` are listed.
- REJECTED.md missing while a REJECT exists: error.

## Templates (stage 1)

- Markers around the Invariants of `eval-protocol.md`, `arch-foundations.md` and
  `arch-<component>.md`, and of the rules that mirror them (`eval-freeze`, `src-model`,
  `dependencies`). The Step 7 note says rules copy the block markers included and end with the doc
  pointer.
- **Not marked: `task-spec.md` and `code-map.md`.** No template rule mirrors their Invariants, so
  marking them would give every new harness an E1 "marked doc no rule points at" warning. (The
  handoff listed them; this is a deliberate deviation.)
- EXP template: `Verdict: <ADOPT | REJECT | INCONCLUSIVE | PRELIMINARY>`, then the reason, then
  `Human decision: <pending | confirmed YYYY-MM-DD>`. Old EXP files are never rewritten.
- LOG template note: the Verdict cell starts with the same word. Retracted and `STALE?` rows are
  skipped by the checker.
- arch-harness template: an optional `## Verdict vocabulary` section.

## Stage 1 dry run (2026-12-21)

Read-only, on six repos at v0.1.6 (the handoff's five plus ag_std). `stop` used a scratch
`HARNESS_LINT_STATE_DIR`; `git status` was unchanged in every repo afterwards.

| Repo | ci errors | ci warnings | X1 compared / LOG rows with an EXP id | REJECTs checked (X2) | ci time |
|---|---|---|---|---|---|
| ag_std | 0 | E4 2, E5 1, E6 5 | 0 / 3 (1 STALE?, 2 unparsed: DEPTH-DEPENDENT, CONFIRMED) | 0 | 0.27 s |
| battlecode | 0 | E5 3, E6 34 | 7 / 147 (95 STALE?, ~45 unparsed: KEEP, NO, PASS, …) | 6 | 0.28 s |
| hashed | 0 | E6 6 | 4 / 6 (2 STALE?) | 1 | 0.18 s |
| namethat | 0 | E4 1, E5 7, E6 9, X1 2 | 9 / 16 | 3 | 0.23 s |
| OpenWeights | 0 | E6 12 | no LOG: X skipped | — | 0.15 s |
| wunderRNN | 0 | E5 6, E6 10 | 47 / 128 (4 malformed, ~73 unparsed: DONE, PASS, BUILT, …) | 50 | 1.05 s |

- `stop`: the first run recorded the baseline silently and the second (unchanged) run was silent.
  Each run took 0.11–0.22 s. A changed run costs about the `ci` time.
- wunderRNN's 1 s is the common E6 check's `git log --all --name-only` (0.56 s). The X checks take
  0.02 s.
- Every warning was checked:
  - E4: ag_std's `queries/**` (deferred folder) and namethat's `pyproject.toml` (never existed),
    both known.
  - X1: namethat's EXP-004 and EXP-006a-r have no files, which is correct.
  - E5: all historical EXP files over 80 lines.
- **Mutation check on real data** (scratch copy of wunderRNN records): flipping EXP-006's LOG verdict
  REJECT→ADOPT gave X1, and deleting EXP-052's REJECTED row gave X2. Both checks fire on real formats.

### False errors found and fixed

1. **E5 on historical EXP files.** 17 errors (ag_std 1, namethat 7, wunderRNN 6 including two
   D-analyses, battlecode 3). These are finished records; fixing them means rewriting history, the same
   reason E6 stays out of `experiments/`. EXP budgets are now warnings. FINDINGS.md stays an error.
   **Needs the human's OK (D5).**
2. **namethat X2, EXP-002.** "REJECT (all arms)" with arms listed as `EXP-002a/b/c`. A listed id that
   starts with the EXP id now passes.
3. **battlecode X1, 49 "no EXP file" warnings.** Its files are slugged (`EXP-069-camp-recall.md`).
   Slugged lookup now covers the top level, guarded against another id's file.

## For project-harness

No common check changed behavior. Its 89 tests pass unchanged in the `project` profile. Structural
changes to fold into the shared file if the two are merged:

- `Profile` and `PROFILES`; `Harness(root, docs_dir, profile, reference_doc)`; `--profile`,
  `--reference-doc`.
- `rule_pointer(text, h)`. In the project profile it ignores `h`, same result.
- `load_registry`, W1 and messages use `h.reference_doc` instead of a hard-coded
  `arch-reference.md`. Same text in the project profile.
- `check_e5` budgets come from the profile.
- Report header names the profile.
- **Possible latent bug in project-harness:** `split_row` (routing tables) splits on `\|`. The new
  `split_record_row` honors it. A routing cell containing an escaped pipe would be mis-split.
  Not seen in any real repo.

## Stage 2 (2026-12-21)

### Built

- **Path registry in `code-map.md` (D1).**
  - The registry is any table in the reference doc with a Status column and a `Path` column. In
    the experiment profile the path column may also be `Where` (code-map's Artifacts table).
  - Statuses: `built`, `planned`, `planned (EXP-NNN)`, `generated`, `external`.
  - Placeholders in a row (`<EXP>`, `NNN`) match any name, so `results/<EXP>/<seed>/` is a folder
    glob that also covers what's inside.
  - A `planned (EXP-NNN)` row whose EXP already has a verdict, with the path still missing, gives
    a warning. It's the experiment version of "planned for a finished Phase".
- **X3 (warning).**
  - A retraction is a FINDINGS heading or table row with the warning sign and "retracted".
    `STALE?`, `Open`, `Superseded` and prose mentioning the convention don't count.
  - Numbers come from the struck claim (`~~…~~`), or from the Evidence line when nothing is struck
    (headings only).
  - Numbers the entry also states elsewhere (the replacement the retraction procedure asks for)
    are dropped.
  - Number tokens: decimals, percentages, and integers ≥ 100 with optional thousands commas. Not
    years 1900–2100, dates, times, versions, or numbers inside names (`EXP-144`, `v1.6.0`).
  - Hits are searched only in CLAUDE.md's `## Status` section, as a plain string match.
- **X4 (error).** The first `EXP-<id>` on the Status block's Baseline line. If its verdict (EXP
  file, else LOG) parses to PRELIMINARY, that's an error. No EXP named, an unparsed verdict, or a
  retracted row: skip.
- **One record index per run** (`RecordIndex`): vocabulary, LOG rows, EXP files and their
  verdicts, shared by X1–X4 and the registry's EXP check.
- **E6 scope pinned by tests:** CLAUDE.md, `docs/`, rules. `experiments/` is never scanned.
- **post-edit:** edits to records exit at once (they aren't harness docs, and X never runs there).
  An edit to `code-map.md` reports its own E6 errors.
- **Templates:**
  - code-map.md gets Status columns in Directory Map and Artifacts, an intro on the registry, and
    the D1 invariant ("every row has a Status; every `built` row exists"; "a path any doc names
    either exists or has a row").
  - The `code-map-sync` rule wording.
  - Reality Check item 3: flip rows to `built`, and run `--mode report` after deleting the
    Pending line.
- **Tests:** 166 (89 ported + 77 experiment), on Python 3.9.6 and 3.15.2.

### Dry run

- `ci`, `report` and `stop` on the six repos: 0 errors, `stop` silent, `git status` unchanged.
- OpenWeights E6 warnings went 12 → 10: `$TAG`/`$EXP` and `…` are now placeholders.
- Every Baseline line resolves to its EXP:
  - namethat EXP-014
  - wunderRNN EXP-008
  - hashed EXP-000
  - battlecode EXP-144
  - ag_std and OpenWeights name none
- None of the four is PRELIMINARY. The two real retractions (wunderRNN F37 "clause retracted",
  battlecode F8) carry no checkable numbers.
- **Mutation checks on scratch copies:**
  - hashed: EXP-002 made PRELIMINARY and named as baseline gave X4.
  - wunderRNN: a retraction striking the `0.5935` its Status quotes gave X3.
- **Registry simulation.** No repo has a Status column yet. A scratch copy of each code-map got a
  Status on every Directory Map/Artifacts row (`built` if the path exists), passed with
  `--reference-doc`. This is what upgrade step 3 would produce before the human reviews rows.

### False errors found and fixed

The simulation first gave 18 E6 errors (namethat 5, OpenWeights 10, wunderRNN 3):

1. **Folder rows claimed bare names.** `results/<EXP>/<seed>/` → `results/*/*/` ends in `*`, so
   the bare-name rule matched `pyproject.toml`, `NOTES.md`, `submission.parquet`. Bare names now
   match only file globs (`data/*.csv`), never folder rows.
2. **Built pattern rows treated as proof.** A `built` row that is a pattern
   (`archive/<company>/<release>/`) names a family; a missing instance falls through to the git
   rule instead of erroring. Only literal built rows give "built but missing" errors.
3. **`$TAG`, `$EXP` and `…` read as paths.** Now placeholders.

Left as a real finding: wunderRNN `docs/arch-harness.md:65` names `scripts/run_X.sh`, a placeholder
its own Audit Log calls intended. With `scripts/` marked built that's an error. A lone `X` can't be
a placeholder without skipping real names like `X_train.npy`, so the upgrade should mark that line
`<!-- harness:ignore -->`.

### For project-harness (stage 2)

Common-code changes, all covered by its 89 tests still passing:

- Registry rows treat `<x>` and `NN…` placeholders as `*`; folder glob rows cover their subpaths.
- Bare names match only file glob rows, not folder rows. This is a latent false pass there: a
  `planned`/`generated` folder glob like `data/*/` would hide every missing bare filename.
- A `built` glob row no longer gives "built but missing" errors; missing instances go through the
  git rule.
- E6 ignores tokens containing `$` or `…`.
- `RegistryRow` takes an `exp` (only set in the experiment profile).
- `Profile.registry_path_headers`: `("path",)` in the project profile, so no change there.

## Stage 3 (2026-12-21)

### Built

- **X5 (warning, D3): eval changes after the freeze have a Changelog row.**
  - The freeze is the date on CLAUDE.md's "Eval protocol: … frozen <date>" line. Without it, it's
    the first commit whose `eval-protocol.md` has a Changelog row; that's read from history, and
    removing the row later doesn't unfreeze.
  - Every later commit on HEAD touching `eval/` or `eval-protocol.md` needs a Changelog row with
    the same author date (`%as`). A commit that adds its own row satisfies itself.
  - No protocol, no row ever, or no git: skipped.
- **W1 from Key Symbols.**
  - Every table in code-map.md with a Symbol column. Each backticked name is taken; a trailing
    `(...)` is stripped, and `Class.method` / `ns::name` use the last part.
  - A name passes if it's in the row's File (any file type, so YAML config keys count) or among
    code identifiers anywhere. `docs/`, `.claude/` and `experiments/` don't count as code.
  - `harness:ignore` rows are skipped.
- **W2 pointer.** Measures freshness against the doc that describes the rule's code:
  - an `arch-*.md` the rule names; else its doc pointer, unless that's code-map.md (it changes with
    every code edit) or task-spec.md (the task, not the code)
  - commits under `experiments/` don't count as code changes
- **W3 (report only, read-only).**
  - Folder: `autoMemoryDirectory` from `.claude/settings.local.json`, `.claude/settings.json` or
    `~/.claude/settings.json`; else `~/.claude/projects/<root with every non-alphanumeric
    character as ->/memory`. Verified on this machine: `/Users/taeho/research/ag_std` →
    `-Users-taeho-research-ag-std`.
  - Flags a line with a verdict word next to an EXP id, a number with `±`, or a date next to
    deadline/due/freeze.
  - Skips the allowed `When … → read …` pointer lines and a pod's "hard deadline".
- **Report.** X5/W3 titles and Next lines, a profile-aware W1/W2 wording, and the freeze point
  and eval commit count in the records summary.
- **Audit procedure** (arch-harness template, Harness Audit): a lead paragraph, "Start with the
  lint report". Fix every error, triage each warning (fix, add a code-map row, or
  `harness:ignore`). Steps 1, 3, 4, 5 are done by hand only without the script. Step 8 points at
  W3. Steps keep their numbers, which the v0.1.6 upgrade row refers to.
- **Tests:** 185 (89 ported + 96 experiment), Python 3.9.6 and 3.15.2. W3 tests run with a temp
  HOME, so they never read the real auto memory.

### Dry run

`ci`, `report` and `stop` on the six repos, read-only: 0 errors, `stop` silent, `git status`
unchanged. ci 0.14–1.07 s, report 0.20–1.34 s.

- **X5:** freeze points found in five repos. Four use the first Changelog row; wunderRNN uses its
  "frozen 2026-09-30" line. 24 eval commits came after a freeze (battlecode 13, wunderRNN 5, ag_std
  4, hashed 1, namethat 1). **One warning, and it's real:** namethat `fc22850` (2026-12-01, "LB
  probe (human-approved): gate accepts probe-NNN") added two lines to `eval-protocol.md` with no
  Changelog row. Zero false hits.
- **W1:** 347 Key Symbols names across five repos (battlecode 102, hashed 86, wunderRNN 76,
  namethat 46, ag_std 21), all found. Mutation: a renamed-away `check_schema_v0` row in a copy of
  wunderRNN's code-map gave W1.
- **W2:** three warnings:
  - battlecode `bot-code.md`: 31 commits since `arch-engine.md`
  - ag_std `measurement.md`: 35 since `arch-measurement.md`
  - namethat `src-model.md`: 8 since `arch-linear.md`

  These match project-harness's two, plus ag_std, which it didn't survey.
- **W3:** one warning, a wunderRNN feedback memory's Why line quoting the 2026-11-15 deadline. That
  is a repo fact (task-spec), so the flag is fair.

### False hits found and fixed

1. **W2 counted experiment records as code.** wunderRNN's `experiments.md` rule (paths
   `experiments/**`) showed 184 commits. Records are now excluded like harness files.
2. **W2 measured against code-map.md.** battlecode's `bot-code.md` ends with "Engine design →
   arch-engine · spec → task-spec · paths/symbols → code-map". The last pointer, code-map, changes
   with every code edit, so the real 31-commit drift was hidden. `w2_pointer` (above) fixes it, and
   namethat's and wunderRNN's `submission.md` (→ task-spec) are no longer measured.
3. **W3 flagged pod timers and pointer lines.** Two wunderRNN lines about a pod's "hard deadline",
   and a battlecode `When resuming … → read …` pointer. Both are now skipped.

### Open decisions

- **D3 (X5 severity):** the dry run gave zero false hits over 24 commits and one true hit.
  Promoting X5 to an error would make namethat's `ci` fail until the missing Changelog row is
  added, which needs the human's word on whether that change was approved.
- **D4 (X3 severity):** there's no real numeric retraction to judge it on. Keep it a warning.
- **D5 (EXP budget as warning):** from stage 1, approved with stage 1.

### For project-harness (stage 3)

- `w2_pointer` is profile-scoped. Project profile: unchanged.
- `Harness.is_harness_rel` skips `experiments/` only in the experiment profile.
- `profile_text` only rewrites report wording for the experiment profile.
- `check_w1` (the project heuristic) is untouched; the experiment profile uses `check_w1_symbols`.

## Rollout (v0.2.0, 2026-12-21)

Done in the skill:

- SKILL Step 7d (copy the script, `ci` before setup ends, ask about hooks and CI), the Step 8
  question, the Operate rows (`ci` after "log results", `report` after "retract" and for "audit
  harness" / "lint the harness"), the components table, and the lineage line.
- Templates: lint hooks and CI (`--profile experiment`), code-map row and lint lines in the
  `harness.md` rule, the Verdict line in the `experiments.md` rule.
- Upgrade: seven v0.2.0 Self-upgrade rows and a closing `ci` step; a Migrate detect row and step 9c.
- Version 0.2.0, CHANGELOG, README.

Next: the six repos upgrade one at a time ("upgrade harness"), each with the human confirming the
drafted code-map rows, any E1 mismatch, and a Verdict vocabulary where the project uses its own
words.

### Shared file 0.4.1 (2026-12-21)

Two fixes from the shared-file work order, made in experiment-harness and copied here
byte-identical (sha256 `63ef7412…`). Both repos' suites pass: 208 tests, Python 3.9.6 and 3.15.2.

**1. Stop mode missed staleness caused by code changes.** `harness_fingerprint()` hashed only the
content of harness docs and records. Deleting `eval/metric.py`, `requirements.txt` and
`src/models/gru.py` from the experiment fixture left `stop` at exit 0 while `ci` failed with three
E4 errors. Fix: the fingerprint also hashes the project's file list, as sorted relative paths with
no content, from `Harness.files()`. That's the same walk and skip list E4/E6 use, cached, so a
re-check doesn't walk twice. A content-only source edit leaves the fingerprint unchanged; a new
unrelated file changes it, triggering a quiet re-check. New tests (both profiles):

- delete a globbed file → exit 2 with E4
- delete a path under a `built` registry row → E6
- content-only edit → exit 0 with the fingerprint unchanged
- new unrelated file → exit 0 with the fingerprint changed
- deletion reported once
- `stop_hook_active` still exits 0

`test_code_change_alone_does_not_trigger` now edits `page.tsx` instead of deleting it.

Timing (`stop`, subprocess, cold Python):

| Repo | Profile | Files | Unchanged | Re-check |
|---|---|---|---|---|
| ag_std | experiment | 1,862 | 0.11 s | 0.20 s |
| battlecode | experiment | 899 | 0.10 s | 0.25 s |
| hashed | experiment | 519 | 0.10 s | 0.17 s |
| namethat | experiment | 504 | 0.10 s | 0.21 s |
| OpenWeights | experiment | 146 | 0.10 s | 0.12 s |
| wunderRNN | experiment | 4,028 | 0.14 s | 0.91 s |
| crypto | project | 1,762 | 0.11 s | 0.22 s |
| Company | project | 118 | 0.10 s | 0.15 s |
| lsat | project | 142 | 0.09 s | 0.13 s |
| trading-agent | project | 122 | 0.10 s | 0.14 s |
| chainseal | project | 172 | 0.10 s | 0.11 s |

The re-check exits 2 on crypto and lsat because of their known E6 errors.

**2. Experiment-profile messages used project-harness terms.** E4 told Claude to "mark its folder
`planned` in the File Map of code-map.md" if "a later phase" builds it. code-map.md has no File Map
and the experiment harness has no phases. All profile-dependent wording now lives in
`PROJECT_TERMS` / `EXPERIMENT_TERMS`. Messages, the report's titles and Next lines, and the
registry line use `{key}` placeholders filled by `say(h, text)`, which also fills `{ref}` and
`{docs}`. That replaces `profile_text()` and the inline E1 branches.

| | project | experiment |
|---|---|---|
| Registry | File Map (arch-reference.md) | Directory Map / Artifacts (code-map.md) |
| Future work | a later phase | a later experiment |
| Planned status | `planned` / `planned (Phase N)` | `planned (EXP-NNN)` |

Project-profile output was compared with 0.4.0 on crypto, Company, lsat, trading-agent and
chainseal (`ci --warnings`, `report`): identical apart from the version string. Experiment reports
on the six experiment repos no longer contain "File Map" or "phase". New tests:
`TestProjectWordingUnchanged` (the exact 0.4.0 strings) and `TestExperimentWording`.

Out of scope, for later: a CI step comparing the shared file's hash across the two repos, and a
git pre-commit hook template.
