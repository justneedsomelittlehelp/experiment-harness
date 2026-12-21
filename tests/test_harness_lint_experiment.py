"""Also copied into project-harness tests/ (only SCRIPT changed there); keep the two copies in sync.

Experiment-profile tests for harness_lint.py: profile detection, the experiment-harness layout
(docs/ with code-map.md, every top-level doc routed, EXP/FINDINGS budgets), the verdict parser, and
the experiment-record checks X1/X2.

Run from the repo root:  python3 -m unittest discover -s tests -v

Fixtures are built in temp folders (never committed: a committed CLAUDE.md or .claude/rules/ would
load as nested instructions). The verdict and LOG variants are taken from the six real experiment
repos surveyed on 2026-12-21 (ag_std, battlecode, hashed, namethat, OpenWeights, wunderRNN).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "plugins", "experiment-harness", "skills", "experiment-harness", "scripts", "harness_lint.py")

sys.dont_write_bytecode = True  # keep __pycache__ out of the shipped scripts/ folder
sys.path.insert(0, os.path.dirname(SCRIPT))
import harness_lint as hl  # noqa: E402

EVAL_INVARIANTS = """<!-- harness:invariants:start -->
- Holdout `late-2025` is never used for training, tuning or early stopping.
- A comparison uses >= 3 independent seeds per arm; single-seed results are PRELIMINARY.
<!-- harness:invariants:end -->"""

GRU_INVARIANTS = """<!-- harness:invariants:start -->
- Stateful GRU; hidden state reset between sequences
<!-- harness:invariants:end -->"""

FOUNDATION_INVARIANTS = """<!-- harness:invariants:start -->
- Inference runs on Python 3.10 with onnxruntime 1.18, one thread
<!-- harness:invariants:end -->"""


def exp(title, verdict_line):
    return """# EXP-{}

- **Status:** DONE

## Hypothesis
Something falsifiable.

## Verdict (proposed by Claude)
{}

## Lesson
One line.
""".format(title, verdict_line)


GOOD = {
    "CLAUDE.md": """# Forecast

## Status (snapshot 2026-12-21)
- **Baseline:** `base-000` (EXP-000)

## Where to Read

| When working on | Read |
|---|---|
| Data, metric, constraints | `docs/task-spec.md` |
| Finding a file | `docs/code-map.md` |
| Library choices | `docs/arch-foundations.md` |
| Splits, seeds, promotion | `docs/eval-protocol.md` |
| The GRU | `docs/arch-gru.md` |
| Starting / logging an experiment | `experiments/LOG.md` (procedure: experiment-harness skill, `protocols.md`) |
| Beliefs | `experiments/FINDINGS.md` |
| Rejected ideas | `experiments/REJECTED.md` |
| Maintaining the harness | `docs/arch-harness.md` |
""",
    "docs/task-spec.md": "# Task Spec\n\n## Invariants\n- Metric is weighted Pearson\n",
    "docs/code-map.md": """# Code Map

## Invariants
- Every path named in any doc appears here.

## Directory Map
| Path | Holds |
|---|---|
| `src/models/` | models |
| `eval/` | the locked metric |
""",
    "docs/arch-foundations.md": "# Foundations\n\n## Invariants\n" + FOUNDATION_INVARIANTS + "\n",
    "docs/eval-protocol.md": "# Eval Protocol\n\n## Invariants\n" + EVAL_INVARIANTS + "\n\n## Changelog\n| Date | Change |\n|---|---|\n",
    "docs/arch-gru.md": "# GRU\n\n## Invariants\n" + GRU_INVARIANTS + "\n",
    "docs/arch-harness.md": "# Harness Maintenance\n\n## Deferred Components\n| Component | Add when |\n|---|---|\n",
    "docs/sources/rules-page.md": "# Copied competition rules (source material, not routed)\n",
    ".claude/rules/eval-freeze.md": """---
paths:
  - "eval/**"
---
# Eval Freeze
Invariants (mirrored from `docs/eval-protocol.md` — keep identical):
""" + EVAL_INVARIANTS + """

Full protocol → `docs/eval-protocol.md`
""",
    ".claude/rules/src-model.md": """---
paths:
  - "src/models/**"
---
# Model Code
""" + GRU_INVARIANTS + """

- Measure latency against `docs/task-spec.md` after structural edits.
Spec → `docs/arch-gru.md`
""",
    ".claude/rules/dependencies.md": """---
paths:
  - "requirements*.txt"
---
# Dependencies
""" + FOUNDATION_INVARIANTS + """

- Imports on the inference path must satisfy `task-spec.md`.
Rationale → `arch-foundations.md`
""",
    ".claude/rules/experiments.md": """---
paths:
  - "experiments/**"
---
# Experiment Records
- Every EXP has a LOG.md row. A REJECT appends to REJECTED.md in the same edit.
""",
    "experiments/LOG.md": """# Experiment Log

| EXP | Date | Hypothesis (short) | Source | Result (mean ± spread) | Verdict | Commit / tag |
|---|---|---|---|---|---|---|
| 000 | 2026-12-01 | Reproduce baseline | human | 0.61 ± 0.00 | ADOPT (baseline, human 2026-12-01) | base-000 |
| 001 | 2026-12-02 | Bigger hidden | human | 0.60 ± 0.01 | REJECT (proposed by Claude) | exp/001 |
| 002 | 2026-12-03 | Aux loss | human | 0.611 ± 0.004 | INCONCLUSIVE | exp/002 |
| D1 | 2026-12-03 | Target autocorrelation | human | lag-1 0.2 | DONE | — |
""",
    "experiments/EXP-000.md": exp("000", "ADOPT `v000` as baseline — reproduction exact · **Human decision:** confirmed 2026-12-01"),
    "experiments/EXP-001.md": exp("001", "Verdict: REJECT\nEvery seed below base-000.\nHuman decision: pending"),
    "experiments/EXP-002.md": exp("002", "**INCONCLUSIVE** — within seed spread"),
    "experiments/REJECTED.md": """# Rejected Ideas

| Idea | EXP | Why rejected | Conditions under which it might be worth retrying |
|---|---|---|---|
| Bigger hidden size | EXP-001 | below base on every seed | if data doubles |
""",
    "experiments/FINDINGS.md": "# Findings\n\n## F1. The baseline reproduces\nEvidence: EXP-000.\n",
    "src/models/gru.py": "class GRU:\n    pass\n",
    "eval/metric.py": "def score():\n    return 0\n",
    "requirements.txt": "onnxruntime==1.18\n",
}


def build(files, root):
    for rel, content in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)


class ExperimentCase(unittest.TestCase):
    files = GOOD

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-lint-exp-")
        self.root = os.path.join(self.tmp, "project")
        self.state = os.path.join(self.tmp, "state")
        self.home = os.path.join(self.tmp, "home")  # W3 reads ~/.claude: never the real one in tests
        os.makedirs(self.home)
        self._home = os.environ.get("HOME")
        os.environ["HOME"] = self.home
        build(self.files, self.root)

    def tearDown(self):
        if self._home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._home
        shutil.rmtree(self.tmp)

    def write(self, rel, content):
        build({rel: content}, self.root)

    def edit(self, rel, old, new):
        path = os.path.join(self.root, rel)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(old, text, "fixture edit target not found in " + rel)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))

    def append(self, rel, text):
        with open(os.path.join(self.root, rel), "a", encoding="utf-8") as f:
            f.write(text)

    def remove(self, rel):
        os.remove(os.path.join(self.root, rel))

    def harness(self, **kw):
        return hl.Harness(self.root, **kw)

    def findings(self, **kw):
        return hl.run_checks(self.harness(**kw))

    def of(self, code, severity="error"):
        return [f for f in self.findings() if f.code == code and f.severity == severity]

    def errors(self):
        return sorted(f.render() for f in self.findings() if f.severity == "error")

    def run_cli(self, *args, stdin=None):
        env = dict(os.environ, HARNESS_LINT_STATE_DIR=self.state, HOME=self.home)
        env.pop("CLAUDE_PROJECT_DIR", None)
        return subprocess.run(
            [sys.executable, "-I", SCRIPT, "--root", self.root] + list(args),
            input=stdin if stdin is not None else "",
            capture_output=True, text=True, env=env,
        )


class TestGoodExperimentHarness(ExperimentCase):
    def test_no_findings(self):
        self.assertEqual([f.render() for f in self.findings()], [])

    def test_ci_exit_zero(self):
        r = self.run_cli("--mode", "ci")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class TestProfile(ExperimentCase):
    def test_auto_detects_experiment(self):
        h = self.harness()
        self.assertEqual((h.profile.name, h.docs_dir, h.reference_doc), ("experiment", "docs", "docs/code-map.md"))

    def test_detects_from_task_spec_without_experiments(self):
        # OpenWeights: an archive project with docs but no experiments/ folder
        shutil.rmtree(os.path.join(self.root, "experiments"))
        self.remove(".claude/rules/experiments.md")
        self.edit("CLAUDE.md", "| Starting / logging an experiment | `experiments/LOG.md` (procedure: experiment-harness skill, `protocols.md`) |\n| Beliefs | `experiments/FINDINGS.md` |\n| Rejected ideas | `experiments/REJECTED.md` |\n", "")
        h = self.harness()
        self.assertEqual(h.profile.name, "experiment")
        self.assertEqual([f.render() for f in hl.run_checks(h)], [])

    def test_migrated_repo_uses_arch_reference_as_code_map(self):
        os.rename(os.path.join(self.root, "docs", "code-map.md"), os.path.join(self.root, "docs", "arch-reference.md"))
        self.assertEqual(self.harness().reference_doc, "docs/arch-reference.md")

    def test_project_profile_forced_skips_x_checks(self):
        self.edit("experiments/LOG.md", "| REJECT (proposed by Claude) |", "| ADOPT |")
        self.assertTrue(self.of("X1"))
        self.assertFalse([f for f in self.findings(profile="project") if f.code.startswith("X")])


class TestExperimentE1(ExperimentCase):
    def test_pointer_to_non_arch_doc_is_compared(self):
        self.edit(".claude/rules/eval-freeze.md", ">= 3 independent seeds", ">= 5 independent seeds")
        found = self.of("E1")
        self.assertEqual(len(found), 1)
        self.assertIn("docs/eval-protocol.md", found[0].message)
        self.assertIn("differ from its doc", found[0].message)

    def test_last_docs_pointer_wins(self):
        # src-model.md names `docs/task-spec.md` first, then its spec `docs/arch-gru.md`
        with open(os.path.join(self.root, ".claude/rules/src-model.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(hl.rule_pointer(text, self.harness()), "docs/arch-gru.md")

    def test_bare_pointer_that_exists_in_docs(self):
        self.edit(".claude/rules/dependencies.md", "one thread", "two threads")
        self.assertEqual(len(self.of("E1")), 1)

    def test_paths_outside_docs_are_not_pointers(self):
        self.edit(".claude/rules/eval-freeze.md", "Full protocol → `docs/eval-protocol.md`",
                  "Full protocol → `docs/eval-protocol.md`, log in `experiments/LOG.md`")
        self.assertEqual(self.of("E1"), [])

    def test_marked_doc_nobody_mirrors_is_warning(self):
        self.edit("docs/task-spec.md", "- Metric is weighted Pearson",
                  "<!-- harness:invariants:start -->\n- Metric is weighted Pearson\n<!-- harness:invariants:end -->")
        self.assertEqual([f.path for f in self.of("E1", "warning")], ["docs/task-spec.md"])


class TestExperimentE3E5(ExperimentCase):
    def test_every_top_level_doc_needs_a_row(self):
        self.edit("CLAUDE.md", "| Finding a file | `docs/code-map.md` |\n", "")
        self.assertEqual([f.path for f in self.of("E3")], ["docs/code-map.md"])

    def test_doc_subfolders_are_not_routed(self):
        self.assertEqual(self.of("E3"), [])  # docs/sources/rules-page.md has no row and needs none

    def test_claude_md_budget_is_120(self):
        self.append("CLAUDE.md", "\n" * (121 - hl.count_lines(GOOD["CLAUDE.md"])))
        self.assertEqual([f.path for f in self.of("E5")], ["CLAUDE.md"])

    def test_exp_over_budget_is_a_warning(self):
        self.append("experiments/EXP-002.md", "line\n" * 80)
        self.assertEqual(self.of("E5"), [])
        self.assertEqual([f.path for f in self.of("E5", "warning")], ["experiments/EXP-002.md"])

    def test_findings_over_budget_is_an_error(self):
        self.append("experiments/FINDINGS.md", "line\n" * 300)
        self.assertEqual([f.path for f in self.of("E5")], ["experiments/FINDINGS.md"])

    def test_archived_exp_exempt(self):
        self.write("experiments/archive/EXP-026-full.md", "line\n" * 200)
        self.assertEqual([f for f in self.findings() if f.code == "E5"], [])


class TestVerdictParser(unittest.TestCase):
    """Variants seen in the real repos' EXP Verdict sections and LOG Verdict cells."""

    def check(self, text, expected, vocab=None):
        self.assertEqual(hl.parse_verdict(text, vocab or {}), expected, text)

    def test_canonical_first_word(self):
        self.check("ADOPT `v000` as baseline — determinism holds", "ADOPT")
        self.check("ADOPT (as baseline) — CV and holdout exactly 1/18", "ADOPT")
        self.check("**REJECT** (no proceed signal): no context has a CI lower bound > 0", "REJECT")
        self.check("REJECT (all arms) — every arm is below base-001", "REJECT")
        self.check("INCONCLUSIVE (PRELIMINARY: one S&P source)", "INCONCLUSIVE")
        self.check("**INCONCLUSIVE** under PR-000 + a1", "INCONCLUSIVE")
        self.check("- REJECT", "REJECT")

    def test_rejected_normalizes(self):
        self.check("REJECTED — no gain", "REJECT")

    def test_new_format(self):
        self.check("Verdict: PRELIMINARY", "PRELIMINARY")
        self.check("**Verdict:** ADOPT", "ADOPT")

    def test_unparsed_on_purpose(self):
        self.check("Hypothesis REJECTED in part: overhead is ~41%", None)
        self.check("step 2: ADOPT → base-008 (human 2026-12-11)", None)
        self.check("**DEPTH-DEPENDENT** — the pre-registered instability rule applies", None)
        self.check("Criterion MET: identical predictions", None)
        self.check("CONFIRMED — human OK", None)
        self.check("", None)

    def test_unfilled_template_options(self):
        self.check("ADOPT | REJECT | INCONCLUSIVE — <reason>", None)
        self.check("Verdict: <ADOPT | REJECT | INCONCLUSIVE | PRELIMINARY>", None)

    def test_struck_out(self):
        self.check("~~ADOPT~~ ⚠ RETRACTED (see FINDINGS §3)", None)

    def test_vocabulary_is_case_sensitive(self):
        vocab = {"KEEP": "ADOPT", "NO": "REJECT", "STAGED": None}
        self.check("KEEP: +6 pp vs v011", "ADOPT", vocab)
        self.check("NO — slower on every map", "REJECT", vocab)
        self.check("keep (proposed)", None, vocab)
        self.check("STAGED → EXP-080", None, vocab)


class TestLogParsing(ExperimentCase):
    def rows(self):
        return hl.log_rows(self.harness(), {})

    def test_ids_and_skips(self):
        self.assertEqual([(r.exp_id, r.verdict) for r in self.rows()],
                         [("000", "ADOPT"), ("001", "REJECT"), ("002", "INCONCLUSIVE")])  # D1 skipped

    def test_escaped_pipe_in_cell(self):
        self.append("experiments/LOG.md",
                    "| 003 | 2026-12-04 | weights P·\\|y\\| | human | +0.003 | REJECT | x |\n")
        self.write("experiments/EXP-003.md", exp("003", "REJECT — no gain"))
        self.append("experiments/REJECTED.md", "| P-weights | 003 | no gain | never |\n")
        r = self.rows()[-1]
        self.assertEqual((r.exp_id, r.verdict, r.malformed), ("003", "REJECT", False))
        self.assertEqual(self.errors(), [])

    def test_unescaped_pipe_is_malformed_not_an_error(self):
        self.append("experiments/LOG.md", "| 003 | 2026-12-04 | a | b | P·|y| | ADOPT | x |\n")
        self.write("experiments/EXP-003.md", exp("003", "REJECT — no gain"))
        self.append("experiments/REJECTED.md", "| x | 003 | y | z |\n")
        self.assertTrue(self.rows()[-1].malformed)
        self.assertEqual(self.errors(), [])

    def test_table_without_verdict_column_ignored(self):
        self.edit("experiments/LOG.md", "# Experiment Log\n",
                  "# Experiment Log\n\n| Prefix | Use |\n|---|---|\n| `EXP-<NNN>` | models |\n| 004 | not a row |\n\n")
        self.assertEqual(len(self.rows()), 3)

    def test_suffixed_and_dashed_ids(self):
        self.append("experiments/LOG.md", "| 018b | d | h | s | r | ADOPT | t |\n| 006a-r | d | h | s | r | ADOPT | t |\n"
                    "| — | d | h | s | r | ADOPT | t |\n")
        self.assertEqual([r.exp_id for r in self.rows()][-2:], ["018b", "006a-r"])

    def test_no_log_skips_record_checks(self):
        self.remove("experiments/LOG.md")
        h = self.harness()
        hl.run_checks(h)
        self.assertIsNone(h.record_stats)


class TestX1(ExperimentCase):
    def test_mismatch_is_error(self):
        self.edit("experiments/LOG.md", "| INCONCLUSIVE |", "| ADOPT |")
        found = self.of("X1")
        self.assertEqual(len(found), 1)
        self.assertIn("LOG says ADOPT for EXP-002", found[0].message)
        self.assertEqual(found[0].related, {"experiments/LOG.md", "experiments/EXP-002.md"})

    def test_pending_decision_still_compared(self):
        # EXP-001 says "Human decision: pending"; LOG shows the proposed verdict
        self.edit("experiments/LOG.md", "| REJECT (proposed by Claude) |", "| INCONCLUSIVE |")
        self.assertEqual(len(self.of("X1")), 1)

    def test_unparsed_side_is_skipped(self):
        self.edit("experiments/LOG.md", "| INCONCLUSIVE |", "| step 2: ADOPT |")
        self.edit("experiments/EXP-000.md", "ADOPT `v000`", "Hypothesis REJECTED in part:")
        self.assertEqual(self.of("X1"), [])

    def test_retracted_and_stale_rows_skipped(self):
        self.edit("experiments/LOG.md", "| INCONCLUSIVE |", "| ~~ADOPT~~ ⚠ RETRACTED (see FINDINGS §2) |")
        self.edit("experiments/LOG.md", "| ADOPT (baseline, human 2026-12-01) |", "| REJECT. STALE? after protocol v2 |")
        self.assertEqual(self.of("X1"), [])

    def test_row_without_exp_file_is_warning(self):
        self.remove("experiments/EXP-002.md")
        self.assertEqual(self.of("X1"), [])
        self.assertEqual(len(self.of("X1", "warning")), 1)

    def test_archive_and_slugged_files(self):
        os.makedirs(os.path.join(self.root, "experiments", "archive"))
        os.rename(os.path.join(self.root, "experiments", "EXP-002.md"),
                  os.path.join(self.root, "experiments", "archive", "EXP-002-full.md"))
        os.rename(os.path.join(self.root, "experiments", "EXP-000.md"),
                  os.path.join(self.root, "experiments", "EXP-000-baseline.md"))
        self.edit("experiments/LOG.md", "| INCONCLUSIVE |", "| ADOPT |")
        self.assertEqual([f.related for f in self.of("X1")],
                         [{"experiments/LOG.md", "experiments/archive/EXP-002-full.md"}])
        self.assertEqual(self.of("X1", "warning"), [])

    def test_slugged_file_of_another_id_not_taken(self):
        self.append("experiments/LOG.md", "| 006a | d | h | s | r | ADOPT | t |\n| 006a-r | d | h | s | r | REJECT | t |\n")
        self.write("experiments/EXP-006a-r.md", exp("006a-r", "REJECT — rerun"))
        self.append("experiments/REJECTED.md", "| rerun | EXP-006a-r | x | y |\n")
        self.assertEqual(self.of("X1"), [])  # 006a has no file of its own: a warning, not a mismatch
        self.assertEqual(len(self.of("X1", "warning")), 1)

    def test_vocabulary_table(self):
        self.edit("docs/arch-harness.md", "## Deferred Components",
                  "## Verdict vocabulary\n| Word | Means |\n|---|---|\n| `KEEP` | ADOPT |\n| NO | REJECT |\n"
                  "| STAGED, DONE | - |\n\n## Deferred Components")
        self.edit("experiments/LOG.md", "| ADOPT (baseline, human 2026-12-01) |", "| KEEP |")
        self.assertEqual(self.of("X1"), [])
        self.edit("experiments/EXP-002.md", "**INCONCLUSIVE**", "NO")
        self.assertEqual(len(self.of("X1")), 1)  # LOG INCONCLUSIVE vs EXP NO = REJECT
        self.assertEqual(len(self.of("X2")), 1)  # and that REJECT isn't in REJECTED.md


class TestX2(ExperimentCase):
    def test_reject_missing_from_rejected_md(self):
        self.edit("experiments/REJECTED.md", "| Bigger hidden size | EXP-001 |", "| Bigger hidden size | EXP-009 |")
        found = self.of("X2")
        self.assertEqual([f.path for f in found], ["experiments/EXP-001.md"])
        self.assertIn("experiments/REJECTED.md", found[0].related)

    def test_list_and_bare_ids(self):
        self.edit("experiments/REJECTED.md", "| EXP-001 |", "| 014, 001 |")
        self.assertEqual(self.of("X2"), [])
        self.edit("experiments/REJECTED.md", "| 014, 001 |", "| EXP-014/001 |")
        self.assertEqual(self.of("X2"), [])

    def test_other_names_dont_count(self):
        self.edit("experiments/REJECTED.md", "| EXP-001 |", "| SUB-001, c001k |")
        self.assertEqual(len(self.of("X2")), 1)

    def test_arms_listed_separately(self):
        self.edit("experiments/REJECTED.md", "| EXP-001 |", "| EXP-001a |")
        self.append("experiments/REJECTED.md", "| arm b | EXP-001b | below | never |\n")
        self.assertEqual(self.of("X2"), [])

    def test_suffixed_reject_passes_with_base_listed(self):
        self.append("experiments/LOG.md", "| 001b | d | h | s | r | REJECT | t |\n")
        self.write("experiments/EXP-001b.md", exp("001b", "REJECT — same"))
        self.assertEqual(self.of("X2"), [])

    def test_rejected_md_missing(self):
        self.remove("experiments/REJECTED.md")
        self.edit("CLAUDE.md", "| Rejected ideas | `experiments/REJECTED.md` |\n", "")
        self.assertEqual([f.path for f in self.of("X2")], ["experiments/REJECTED.md"])

    def test_reject_from_log_when_exp_unparsed(self):
        self.edit("experiments/EXP-001.md", "Verdict: REJECT", "Hypothesis REJECTED in part")
        self.edit("experiments/REJECTED.md", "| EXP-001 |", "| EXP-009 |")
        self.assertEqual([f.path for f in self.of("X2")], ["experiments/LOG.md:6"])

    def test_retracted_reject_skipped(self):
        self.edit("experiments/LOG.md", "| REJECT (proposed by Claude) |", "| REJECT ⚠ RETRACTED (see F2) |")
        self.edit("experiments/REJECTED.md", "| EXP-001 |", "| EXP-009 |")
        self.assertEqual(self.of("X2"), [])

    def test_exp_file_without_log_row_still_checked(self):
        self.write("experiments/EXP-007.md", exp("007", "REJECT — no gain"))
        self.assertEqual([f.path for f in self.of("X2")], ["experiments/EXP-007.md"])


class TestExperimentModes(ExperimentCase):
    def stop(self, payload=None):
        return self.run_cli("--mode", "stop", stdin=json.dumps(payload or {"stop_hook_active": False}))

    def test_ci_fails_on_x1(self):
        self.edit("experiments/LOG.md", "| INCONCLUSIVE |", "| ADOPT |")
        r = self.run_cli("--mode", "ci")
        self.assertEqual(r.returncode, 1)
        self.assertIn("ERROR X1", r.stdout)

    def test_stop_runs_after_a_record_change(self):
        self.assertEqual(self.stop().returncode, 0)  # baseline
        self.edit("experiments/LOG.md", "| INCONCLUSIVE |", "| ADOPT |")
        r = self.stop()
        self.assertEqual(r.returncode, 2)
        self.assertIn("X1", r.stderr)
        self.assertEqual(self.stop().returncode, 0)

    def test_stop_hook_active(self):
        self.assertEqual(self.stop().returncode, 0)
        self.edit("experiments/LOG.md", "| INCONCLUSIVE |", "| ADOPT |")
        self.assertEqual(self.stop({"stop_hook_active": True}).returncode, 0)

    def test_post_edit_never_reports_x(self):
        # Claude writes the EXP verdict, then the LOG row: the gap between edits isn't an error
        self.edit("experiments/EXP-002.md", "**INCONCLUSIVE**", "ADOPT")
        for rel in ("experiments/EXP-002.md", "experiments/LOG.md"):
            payload = {"tool_input": {"file_path": os.path.join(self.root, rel)}}
            r = self.run_cli("--mode", "post-edit", stdin=json.dumps(payload))
            self.assertEqual((r.returncode, r.stderr), (0, ""), rel)

    def test_report_has_record_summary(self):
        self.edit("experiments/LOG.md", "| INCONCLUSIVE |", "| ADOPT |")
        r = self.run_cli("--mode", "report")
        self.assertEqual(r.returncode, 0)
        self.assertIn("experiment profile", r.stdout)
        self.assertIn("Experiment records: 3 LOG row(s)", r.stdout)
        self.assertIn("### X1 LOG verdicts match EXP files (1)", r.stdout)


CODE_MAP_WITH_REGISTRY = """# Code Map

## Invariants
- Every row has a Status; every `built` row exists in the repo.

## Directory Map
| Path | Contents | Status |
|---|---|---|
| `src/models/` | models | built |
| `eval/` | the locked metric | built |
| `src/features/` | feature code (EXP-010 builds it) | planned (EXP-010) |
| `src/ensembles/` | stacking (EXP-009) | planned (EXP-009) |

## Artifacts
| What | Where | Tracked in git? | Status |
|---|---|---|---|
| Run manifests | `results/<EXP>/<seed>/` | no | generated |
| Kaggle notebook | `kaggle/NNN-notebook/` | no | external |
"""


class TestCodeMapRegistry(ExperimentCase):
    def setUp(self):
        super().setUp()
        self.write("docs/code-map.md", CODE_MAP_WITH_REGISTRY)

    def mention(self, *paths):
        self.append("docs/arch-gru.md", "\n## Files\n" + "".join("- `{}`\n".format(p) for p in paths))

    def e6(self, severity):
        return [f for f in self.findings() if f.code == "E6" and f.severity == severity]

    def test_registry_read_from_code_map(self):
        reg = hl.load_registry(self.harness())
        self.assertEqual(reg.rel, "docs/code-map.md")
        self.assertEqual(sorted(r.status for r in reg.rows),
                         ["built", "built", "external", "generated", "planned", "planned"])

    def test_where_column_and_placeholder_rows(self):
        self.mention("results/EXP-012/0/manifest.json", "kaggle/014-notebook/run.ipynb")
        self.assertEqual(self.e6("error") + self.e6("warning"), [])

    def test_built_row_with_missing_path_is_error(self):
        self.mention("src/models/tcn.py")
        found = self.e6("error")
        self.assertEqual(len(found), 1)
        self.assertIn("docs/code-map.md", found[0].message)

    def test_planned_rows_pass_until_their_exp_has_a_verdict(self):
        self.mention("src/features/lags.py", "src/ensembles/stack.py")
        self.assertEqual(self.e6("warning"), [])  # EXP-010 and EXP-009 have no verdict yet
        self.edit("docs/code-map.md", "planned (EXP-010)", "planned (EXP-002)")  # EXP-002 has one
        found = self.e6("warning")
        self.assertEqual(sorted(f.path for f in found), ["docs/arch-gru.md:9", "docs/code-map.md:11"])
        self.assertIn("planned for EXP-002", found[0].message)

    def test_project_profile_reads_only_path_columns(self):
        self.mention("results/EXP-012/0/manifest.json")
        h = hl.Harness(self.root, profile="project", reference_doc="docs/code-map.md")
        self.assertEqual(len(hl.load_registry(h).rows), 4)  # the Where table isn't a registry there

    def test_experiments_folder_not_scanned(self):
        self.append("experiments/EXP-002.md", "Ran `src/old_aux.py` (deleted since).\n")
        self.append("experiments/LOG.md", "\n`src/old_aux.py`\n")
        self.assertEqual([f for f in self.findings() if f.code == "E6"], [])

    def test_folder_row_does_not_claim_bare_names(self):
        # `results/<EXP>/<seed>/` becomes `results/*/*/`; its last segment must not match every name
        self.edit("docs/code-map.md", "| no | generated |", "| no | built |")
        self.mention("pyproject.toml")
        self.assertEqual(self.e6("error"), [])
        self.assertEqual(len(self.e6("warning")), 1)  # never committed: the plain warning

    def test_built_pattern_row_is_not_proof(self):
        self.edit("docs/code-map.md", "| no | generated |", "| no | built |")
        self.mention("results/EXP-012/0/manifest.json")
        self.assertEqual(self.e6("error"), [])

    def test_shell_variables_and_elisions_are_placeholders(self):
        self.mention("src/models/packages_$TAG.json", "results/$EXP/packages.json", "src/models/\u2026/RELEASE.md")
        self.assertEqual(self.e6("error") + self.e6("warning"), [])

    def test_post_edit_on_code_map_reports_its_e6_error(self):
        self.mention("src/models/tcn.py")
        payload = {"tool_input": {"file_path": os.path.join(self.root, "docs/code-map.md")}}
        r = self.run_cli("--mode", "post-edit", stdin=json.dumps(payload))
        self.assertEqual(r.returncode, 2)
        self.assertIn("E6", r.stderr)


class TestX3(ExperimentCase):
    def retract(self, entry):
        self.append("experiments/FINDINGS.md", "\n" + entry)

    def status(self, line):
        self.edit("CLAUDE.md", "- **Baseline:** `base-000` (EXP-000)\n",
                  "- **Baseline:** `base-000` (EXP-000)\n" + line + "\n")

    def x3(self):
        return self.of("X3", "warning")

    def test_struck_number_still_in_status(self):
        self.retract("## \u26a0 F2. ~~Aux loss adds 0.0123 on valid~~ \u2014 RETRACTED 2026-12-10 "
                     "(leak in the fold split; corrected 0.0011, F3)\n- **Evidence:** EXP-002.\n")
        self.status("- **Best candidate:** aux loss, +0.0123 on valid")
        found = self.x3()
        self.assertEqual(len(found), 1)
        self.assertIn("`0.0123`", found[0].message)
        self.assertEqual(found[0].path, "CLAUDE.md:5")

    def test_corrected_number_is_fine(self):
        self.retract("## \u26a0 F2. ~~Aux loss adds 0.0123~~ \u2014 RETRACTED 2026-12-10 (corrected 0.0011)\n")
        self.status("- **Best candidate:** aux loss, +0.0011 on valid")
        self.assertEqual(self.x3(), [])

    def test_evidence_line_when_nothing_struck(self):
        self.retract("## F2. \u26a0 RETRACTED 2026-12-10 (\u2192 F3) \u2014 Aux loss helps\n"
                     "- **Evidence:** EXP-002, +0.0123 \u00b1 0.0004 over 3 seeds\n")
        self.status("- **Best candidate:** aux loss (+0.0123)")
        self.assertEqual(len(self.x3()), 1)

    def test_replacement_in_entry_not_flagged(self):
        self.retract("## \u26a0 F2. ~~Sharpe 1.80 vs 1.15~~ \u2014 RETRACTED (annualization; 1.15 stands)\n")
        self.status("- **Best candidate:** Sharpe 1.15")
        self.assertEqual(self.x3(), [])

    def test_table_row_retraction(self):
        self.retract("| F5 | ~~P recovers 34.5% of the mask~~ | medium | \u26a0 retracted 2026-10-04 |\n")
        self.status("- **Note:** P recovers 34.5% of the mask")
        self.assertEqual(len(self.x3()), 1)

    def test_not_retractions(self):
        self.retract("## F2. \u26a0 STALE? (engine 0.0.3) \u2014 ~~0.0123~~\n"
                     "## \u26a0 Superseded: ~~0.0456~~ by F4\n"
                     "Never delete \u2014 mark status \u26a0 retracted, ~~0.0789~~.\n")
        self.status("- **Numbers:** 0.0123, 0.0456, 0.0789")
        self.assertEqual(self.x3(), [])

    def test_ids_years_and_small_integers_ignored(self):
        self.retract("## \u26a0 F2. ~~EXP-144 won 12 of 18 maps in 2026, v1.6.0~~ \u2014 RETRACTED\n")
        self.status("- **Live:** EXP-144, 12 of 18 maps, 2026, v1.6.0")
        self.assertEqual(self.x3(), [])

    def test_large_integers_with_commas(self):
        self.retract("## \u26a0 F2. ~~Polygon count 2,098,926~~ \u2014 RETRACTED\n")
        self.status("- **Count:** 2,098,926 payments")
        self.assertEqual(len(self.x3()), 1)

    def test_warning_only(self):
        self.retract("## \u26a0 F2. ~~0.0123~~ \u2014 RETRACTED\n")
        self.status("- **Best:** 0.0123")
        r = self.run_cli("--mode", "ci")
        self.assertEqual(r.returncode, 0)
        self.assertIn("X3 1", r.stdout)


class TestX4(ExperimentCase):
    def preliminary(self, exp_id="002"):
        self.edit("experiments/LOG.md", "| INCONCLUSIVE |", "| PRELIMINARY (one seed) |")
        self.edit("experiments/EXP-002.md", "**INCONCLUSIVE** \u2014 within seed spread", "Verdict: PRELIMINARY")

    def test_preliminary_baseline_is_error(self):
        self.preliminary()
        self.edit("CLAUDE.md", "`base-000` (EXP-000)", "`base-002` (EXP-002, one seed)")
        found = self.of("X4")
        self.assertEqual([f.path for f in found], ["CLAUDE.md:4"])
        self.assertEqual(found[0].related, {"CLAUDE.md", "experiments/EXP-002.md"})

    def test_verdict_from_log_when_exp_unparsed(self):
        self.preliminary()
        self.edit("experiments/EXP-002.md", "Verdict: PRELIMINARY", "Arm b looks better on one seed.")
        self.edit("CLAUDE.md", "(EXP-000)", "= EXP-002 seed 0")
        self.assertEqual(len(self.of("X4")), 1)

    def test_adopted_baseline_passes(self):
        self.assertEqual(self.of("X4"), [])
        self.assertEqual(self.harness().profile.name, "experiment")

    def test_no_exp_on_baseline_line(self):
        self.preliminary()
        self.edit("CLAUDE.md", "`base-000` (EXP-000)", "`base-002`, see LOG")
        self.assertEqual(self.of("X4"), [])

    def test_retracted_baseline_left_to_x3(self):
        self.preliminary()
        self.edit("experiments/LOG.md", "| PRELIMINARY (one seed) |", "| PRELIMINARY \u26a0 RETRACTED (see F2) |")
        self.edit("CLAUDE.md", "(EXP-000)", "(EXP-002)")
        self.assertEqual(self.of("X4"), [])

    def test_post_edit_silent(self):
        self.preliminary()
        self.edit("CLAUDE.md", "(EXP-000)", "(EXP-002)")
        payload = {"tool_input": {"file_path": os.path.join(self.root, "CLAUDE.md")}}
        r = self.run_cli("--mode", "post-edit", stdin=json.dumps(payload))
        self.assertEqual((r.returncode, r.stderr), (0, ""))


def git(root, *args, date=None):
    env = dict(os.environ)
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date + "T12:00:00"
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false"] + list(args), check=True, capture_output=True, env=env)


class GitCase(ExperimentCase):
    def setUp(self):
        super().setUp()
        git(self.root, "init", "-q")

    def commit(self, date, message="change"):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", message, date=date)


class TestX5(GitCase):
    def setUp(self):
        super().setUp()
        self.edit("docs/eval-protocol.md", "| Date | Change |\n|---|---|\n",
                  "| Date | Change |\n|---|---|\n| 2026-12-01 | Initial protocol, approved |\n")
        self.commit("2026-12-01", "freeze")

    def x5(self):
        return self.of("X5", "warning")

    def test_eval_change_without_row_warns(self):
        self.append("eval/metric.py", "# tweak\n")
        self.commit("2026-12-05", "[eval] tweak")
        found = self.x5()
        self.assertEqual(len(found), 1)
        self.assertIn("2026-12-05", found[0].message)
        self.assertIn("[eval] tweak", found[0].message)

    def test_same_day_row_satisfies(self):
        self.append("eval/metric.py", "# tweak\n")
        self.append("docs/eval-protocol.md", "| 2026-12-06 | Metric tweak (human approved) |\n")
        self.commit("2026-12-06", "[eval] tweak")
        self.assertEqual(self.x5(), [])

    def test_protocol_edit_counts_too(self):
        self.append("docs/eval-protocol.md", "\nSeeds are 0, 1, 2.\n")
        self.commit("2026-12-07")
        self.assertEqual(len(self.x5()), 1)

    def test_frozen_line_in_claude_md_sets_the_date(self):
        self.append("eval/metric.py", "# before the freeze\n")
        self.commit("2026-12-04")
        self.edit("CLAUDE.md", "- **Baseline:**", "- **Eval protocol:** APPROVED + frozen 2026-12-04\n- **Baseline:**")
        self.commit("2026-12-04")
        self.assertEqual(self.x5(), [])  # nothing after 2026-12-04
        self.append("eval/metric.py", "# after\n")
        self.commit("2026-12-09")
        self.assertEqual(len(self.x5()), 1)

    def test_removing_the_row_later_does_not_unfreeze(self):
        self.edit("docs/eval-protocol.md", "| 2026-12-01 | Initial protocol, approved |\n", "")
        self.commit("2026-12-02")
        self.assertEqual(len(self.x5()), 1)  # that edit itself has no row dated 2026-12-02

    def test_other_code_ignored_and_ci_exit_zero(self):
        self.append("src/models/gru.py", "# not eval\n")
        self.commit("2026-12-05")
        self.assertEqual(self.x5(), [])
        self.append("eval/metric.py", "# tweak\n")
        self.commit("2026-12-06")
        r = self.run_cli("--mode", "ci")
        self.assertEqual(r.returncode, 0)
        self.assertIn("X5 1", r.stdout)


class TestX5WithoutGit(ExperimentCase):
    def test_skipped(self):
        self.assertEqual(self.of("X5", "warning"), [])


class TestX5NotFrozen(GitCase):
    def test_no_changelog_row_ever_means_not_frozen(self):
        self.commit("2026-12-01")
        self.append("eval/metric.py", "# tweak\n")
        self.commit("2026-12-03")
        self.assertEqual(self.of("X5", "warning"), [])


KEY_SYMBOLS = """
## Key Symbols
| Symbol | File | Purpose (one line) |
|---|---|---|
| `GRU` | `src/models/gru.py` | the model |
| `score()` | `eval/metric.py` | the metric |
| `GRU.forward`, `params::hidden` | `src/models/gru.py` | step, size |
| `lr_schedule` | `configs/base.yaml` | a config key, found in its file |
| `old_fn` | `src/models/gru.py` | renamed long ago |
| `legacy_hook` | `src/models/gru.py` | kept on purpose <!-- harness:ignore --> |
"""


class TestW1KeySymbols(ExperimentCase):
    def setUp(self):
        super().setUp()
        self.append("docs/code-map.md", KEY_SYMBOLS)
        self.write("src/models/gru.py", "class GRU:\n    def forward(self):\n        hidden = 1\n")
        self.write("configs/base.yaml", "lr_schedule: cosine\n")
        self.edit("docs/code-map.md", "| `eval/` | the locked metric |", "| `eval/` | the locked metric |\n| `configs/` | configs |")

    def test_missing_name_warns(self):
        found = self.of("W1", "warning")
        self.assertEqual([f.message.split("`")[1] for f in found], ["old_fn"])
        self.assertIn("Key Symbols", hl.say(self.harness(), hl.CHECK_TITLES["W1"]))

    def test_not_in_ci(self):
        r = self.run_cli("--mode", "ci", "--warnings")
        self.assertNotIn("W1", r.stdout)

    def test_names_in_records_dont_count(self):
        self.append("experiments/EXP-002.md", "old_fn was renamed\n")
        self.assertEqual(len(self.of("W1", "warning")), 1)


class TestW2Pointer(GitCase):
    def test_arch_doc_preferred_over_code_map(self):
        self.edit(".claude/rules/src-model.md", "Spec → `docs/arch-gru.md`",
                  "Spec → `docs/arch-gru.md` · paths → `docs/code-map.md`")
        self.commit("2026-12-01")
        for day in range(2, 9):
            self.append("src/models/gru.py", "# {}\n".format(day))
            self.append("docs/code-map.md", "\n")  # the code map keeps up; the spec doesn't
            self.commit("2026-12-0{}".format(day))
        found = self.of("W2", "warning")
        self.assertEqual(len(found), 1)
        self.assertIn("docs/arch-gru.md", found[0].message)

    def test_code_map_and_task_spec_alone_are_not_measured(self):
        h = self.harness()
        self.assertIsNone(hl.w2_pointer("Paths → `docs/code-map.md`", h))
        self.assertIsNone(hl.w2_pointer("Spec → `docs/task-spec.md`", h))
        self.assertEqual(hl.w2_pointer("Protocol → `docs/eval-protocol.md`", h), "docs/eval-protocol.md")

    def test_record_commits_dont_count(self):
        self.write(".claude/rules/records.md", "---\npaths:\n  - \"experiments/**\"\n---\n# R\n"
                   "Protocol → `docs/eval-protocol.md`\n")
        self.commit("2026-12-01")
        for day in range(2, 9):
            self.append("experiments/LOG.md", "\n")
            self.commit("2026-12-0{}".format(day))
        self.assertEqual(self.of("W2", "warning"), [])


class TestW3Memory(ExperimentCase):
    LINES = ("- EXP-002 REJECT confirmed by the human\n"
             "- best CV 0.6123 \u00b1 0.0040\n"
             "- deadline 2027-01-13, freeze from 2027-01-06\n"
             "- pod hard deadline (2026-10-29): stop pods by then\n"
             "- When resuming EXP-002 \u2192 read `experiments/EXP-002.md` (REJECT, arms a-c)\n"
             "- prefers uv over pip\n")

    def memory(self, folder):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "notes.md"), "w", encoding="utf-8") as f:
            f.write(self.LINES)

    def w3(self):
        return [f.path.rsplit(":", 1)[-1] for f in self.of("W3", "warning")]

    def test_default_folder_encoding(self):
        enc = "".join(c if c.isalnum() and c.isascii() else "-" for c in os.path.realpath(self.root))
        self.memory(os.path.join(self.home, ".claude", "projects", enc, "memory"))
        self.assertEqual(self.w3(), ["1", "2", "3"])

    def test_underscore_encodes_as_dash(self):
        # /Users/taeho/research/ag_std -> -Users-taeho-research-ag-std (checked on a real machine)
        root = os.path.join(self.tmp, "ag_std")
        shutil.copytree(self.root, root)
        enc = "".join(c if c.isalnum() and c.isascii() else "-" for c in os.path.realpath(root))
        self.assertIn("-ag-std", enc)
        self.memory(os.path.join(self.home, ".claude", "projects", enc, "memory"))
        self.assertEqual(hl.memory_dir(hl.Harness(root)), os.path.join(self.home, ".claude", "projects", enc, "memory"))

    def test_auto_memory_directory_setting(self):
        self.write(".claude/settings.json", json.dumps({"autoMemoryDirectory": "notes/memory"}))
        self.memory(os.path.join(self.root, "notes", "memory"))
        self.assertEqual(len(self.w3()), 3)

    def test_missing_folder_is_silent(self):
        self.assertEqual(self.w3(), [])

    def test_report_only_and_read_only(self):
        folder = os.path.join(self.root, "notes", "memory")
        self.write(".claude/settings.json", json.dumps({"autoMemoryDirectory": folder}))
        self.memory(folder)
        r = self.run_cli("--mode", "ci", "--warnings")
        self.assertNotIn("W3", r.stdout)
        r = self.run_cli("--mode", "report")
        self.assertIn("### W3 Auto memory holds no repo facts (3)", r.stdout)
        with open(os.path.join(folder, "notes.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), self.LINES)


class TestExperimentStopFileList(ExperimentCase):
    """0.4.1: the work order's reproduction. Deleting code the rules glob, with no doc change, used
    to leave stop silent until CI."""

    def stop(self, payload=None):
        return self.run_cli("--mode", "stop", stdin=json.dumps(payload or {"stop_hook_active": False}))

    def test_deleted_code_reports_e4(self):
        self.assertEqual(self.stop().returncode, 0)
        for rel in ("eval/metric.py", "requirements.txt", "src/models/gru.py"):
            self.remove(rel)
        r = self.stop()
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stderr.count("ERROR E4"), 3)
        self.assertEqual(self.stop().returncode, 0)  # reported once
        self.assertEqual(self.run_cli("--mode", "ci").returncode, 1)

    def test_deleted_built_path_reports_e6(self):
        self.write("docs/code-map.md", CODE_MAP_WITH_REGISTRY)
        self.write("src/models/tcn.py", "class TCN:\n    pass\n")  # keeps the src-model glob alive
        self.append("docs/arch-gru.md", "\nCode: `src/models/gru.py`.\n")
        self.assertEqual(self.stop().returncode, 0)
        self.remove("src/models/gru.py")
        r = self.stop()
        self.assertEqual(r.returncode, 2)
        self.assertIn("E6", r.stderr)

    def test_content_edit_and_new_file(self):
        self.assertEqual(self.stop().returncode, 0)
        self.append("src/models/gru.py", "# tweak\n")
        self.assertEqual(self.stop().returncode, 0)
        self.write("notes/idea.txt", "x\n")
        r = self.stop()
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_stop_hook_active(self):
        self.assertEqual(self.stop().returncode, 0)
        self.remove("eval/metric.py")
        self.assertEqual(self.stop({"stop_hook_active": True}).returncode, 0)


class TestExperimentWording(ExperimentCase):
    """0.4.1: experiment-profile messages name code-map.md's Directory Map / Artifacts and
    `planned (EXP-NNN)`, never project-harness's File Map or phases."""

    def assert_experiment_words(self, text):
        self.assertNotIn("File Map", text)
        self.assertNotIn("phase", text.lower())

    def test_e4_error(self):
        self.edit(".claude/rules/src-model.md", '"src/models/**"', '"src/nets/**"')
        msg = [f.message for f in self.of("E4")][0]
        self.assertIn("If a later experiment builds this code, mark its folder `planned (EXP-NNN)` in the "
                      "Directory Map of code-map.md", msg)
        self.assert_experiment_words(msg)

    def test_e6_without_registry(self):
        self.append("docs/arch-gru.md", "\nSee `src/models/ghost.py`.\n")
        msg = [f.message for f in self.of("E6", "warning")][0]
        self.assertIn("Add a Status column to the code-map.md Directory Map or Artifacts", msg)
        self.assert_experiment_words(msg)

    def test_e6_with_registry_and_unknown_status(self):
        self.write("docs/code-map.md", CODE_MAP_WITH_REGISTRY.replace("| planned (EXP-009) |", "| someday |"))
        self.append("docs/arch-gru.md", "\nSee `lib/ghost.py`.\n")
        msgs = [f.message for f in self.of("E6", "warning")]
        self.assertTrue(any("`lib/ghost.py` does not exist and isn't in the docs/code-map.md Directory Map or "
                            "Artifacts: add a row (planned (EXP-NNN), generated or external)" in m for m in msgs))
        self.assertIn("unknown status `someday`; use built, planned (EXP-NNN), generated or external", msgs)
        for m in msgs:
            self.assert_experiment_words(m)

    def test_report_text(self):
        self.edit(".claude/rules/src-model.md", '"src/models/**"', '"src/nets/**"')
        self.append("docs/arch-gru.md", "\nSee `src/models/ghost.py`.\n")
        out = self.run_cli("--mode", "report").stdout
        self.assertIn("Path registry: none. The code-map.md Directory Map and Artifacts tables have no "
                      "Status column", out)
        self.assertIn("Next: Fix the glob, or mark the folder `planned (EXP-NNN)` in the Directory Map if a "
                      "later experiment builds it.", out)
        self.assertIn("Next: Errors: fix the stale path. Warnings: add a Directory Map or Artifacts row "
                      "(planned (EXP-NNN) / generated / external)", out)
        self.assert_experiment_words(out)
        h = self.harness()
        self.assertEqual(hl.say(h, hl.CHECK_TITLES["E1"]), "Rule invariants match the doc")
        self.assertEqual(hl.say(h, hl.CHECK_TITLES["E3"]), "Every top-level doc has a routing row")
        self.assertEqual(hl.say(h, hl.CHECK_TITLES["W2"]), "Docs keep up with their code")


if __name__ == "__main__":
    unittest.main()
