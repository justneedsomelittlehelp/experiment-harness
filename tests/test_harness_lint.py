"""Copied from project-harness tests/ (only SCRIPT and this note changed); keep the two copies in sync.

Tests for harness_lint.py in the `project` profile: the common checks (E1-E6, W1, W2, modes) and
TestSharedFixes. Experiment-profile tests live in test_harness_lint_experiment.py.

Run from the repo root:  python3 -m unittest discover -s tests -v

Fixtures are built in temp folders from GOOD_HARNESS below rather than checked in: a committed
tests/fixtures/*/CLAUDE.md or .claude/rules/ would be picked up by Claude Code as nested instructions
for this repo. Each broken case starts from the good harness and breaks exactly one thing.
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

PAYMENTS_INVARIANTS = """<!-- harness:invariants:start -->
- All amounts are integer cents, never floats
- Webhook handlers must be idempotent
<!-- harness:invariants:end -->"""

GOOD_HARNESS = {
    "CLAUDE.md": """# Shop

## Tech Stack

| Layer | Choice | Why |
|-------|--------|-----|
| Language | TypeScript | team knows it |

## Architecture Docs (in `architecture_docs/`)

| When working on | Read |
|----------------|------|
| Choosing a library | `arch-foundations.md` |
| Payments, webhooks | `arch-payments.md` |
| Looking up a table or file | `arch-reference.md` |
| Maintaining the harness | `arch-harness.md` |
| UI work | `Design.md` |

## Domain Rules (in `.claude/rules/`)

| Rule file | Applies to | Full reasoning |
|-----------|-----------|----------------|
| `payments.md` | `src/payments/**` | `arch-payments.md` |

```markdown
| When working on | Read |
|----------------|------|
| example inside a code block | `arch-not-real.md` |
```
""",
    "architecture_docs/arch-foundations.md": "# Foundations\n\nTypeScript.\n",
    "architecture_docs/arch-payments.md": "# Payments\n\n## Invariants\n\n" + PAYMENTS_INVARIANTS + "\n\n## Flow\n\nCharge, then confirm.\n",
    "architecture_docs/arch-reference.md": "# Reference\n\n| Path | Holds |\n|---|---|\n| `src/payments/` | charges |\n",
    "architecture_docs/arch-harness.md": """# Harness Maintenance

## Invariants

- Every architecture doc has a routing table row in CLAUDE.md

## Deferred Components

| Component | Add when |
|-----------|----------|
| `Design.md` | UI work starts in Phase 3 |
""",
    ".claude/rules/payments.md": """---
paths:
  - "src/payments/**/*.ts"
---

# Payments Invariants

""" + PAYMENTS_INVARIANTS.replace("- All amounts", "-   All  amounts") + """

Full reasoning → `architecture_docs/arch-payments.md`
""",
    ".claude/rules/harness.md": """---
paths:
  - "CLAUDE.md"
  - "architecture_docs/**"
---

# Harness Invariants

- Added an arch doc? Add its routing table row in CLAUDE.md

Full procedure → `architecture_docs/arch-harness.md`
""",
    ".claude/rules/web.md": """---
paths: ["src/app/**/*.{ts,tsx}", "middleware.*"]
---

# Web

- Server components by default
""",
    ".claude/rules/global.md": "# Always\n\n- Use pnpm\n",
    "src/payments/charge.ts": "export const charge = 1;\n",
    "src/app/page.tsx": "export default function Page() {}\n",
    "src/middleware.ts": "export {};\n",
    "package.json": "{}\n",
}


def build(files, root):
    for rel, content in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)


class HarnessCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="harness-lint-test-")
        self.root = os.path.join(self.tmp, "project")
        self.state = os.path.join(self.tmp, "state")
        build(GOOD_HARNESS, self.root)

    def tearDown(self):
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

    def run_cli(self, *args, stdin=None):
        env = dict(os.environ, HARNESS_LINT_STATE_DIR=self.state)
        env.pop("CLAUDE_PROJECT_DIR", None)
        return subprocess.run(
            [sys.executable, "-I", SCRIPT, "--root", self.root] + list(args),
            input=stdin if stdin is not None else "",
            capture_output=True, text=True, env=env,
        )

    def findings(self, docs_dir=None):
        return hl.run_checks(hl.Harness(self.root, docs_dir))

    def codes(self, severity="error", docs_dir=None):
        return sorted(f.code for f in self.findings(docs_dir) if f.severity == severity)

    def stop(self, payload=None):
        return self.run_cli("--mode", "stop", stdin=json.dumps(payload or {"stop_hook_active": False}))


class TestGoodHarness(HarnessCase):
    def test_no_findings(self):
        self.assertEqual([f.render() for f in self.findings()], [])

    def test_ci_exit_zero(self):
        r = self.run_cli("--mode", "ci")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 error(s), 0 warning(s)", r.stdout)


class TestE1(HarnessCase):
    def test_mismatch_is_error(self):
        self.edit(".claude/rules/payments.md", "- Webhook handlers must be idempotent", "- Webhooks may retry")
        r = self.run_cli("--mode", "ci")
        self.assertEqual(r.returncode, 1)
        self.assertIn("E1", r.stdout)
        self.assertIn("only in rule: Webhooks may retry", r.stdout)

    def test_order_and_spacing_ignored(self):
        self.edit(".claude/rules/payments.md",
                  "-   All  amounts are integer cents, never floats\n- Webhook handlers must be idempotent",
                  "* Webhook handlers must be idempotent\n\n- All amounts are integer cents,   never floats")
        self.assertEqual(self.codes(), [])

    def test_doc_without_markers(self):
        self.edit("architecture_docs/arch-payments.md", "<!-- harness:invariants:start -->\n", "")
        self.edit("architecture_docs/arch-payments.md", "<!-- harness:invariants:end -->\n", "")
        self.assertEqual(self.codes(), ["E1"])

    def test_malformed_markers(self):
        self.edit(".claude/rules/payments.md", "<!-- harness:invariants:end -->", "")
        self.assertEqual(self.codes(), ["E1"])

    def test_standard_rule_without_markers_never_compared(self):
        # harness.md points at arch-harness.md, whose Invariants differ entirely. No markers, no check.
        self.assertNotIn("E1", self.codes())

    def test_marked_doc_with_no_marked_rule_is_warning(self):
        self.write("architecture_docs/arch-orphan.md", "# Orphan\n\n" + PAYMENTS_INVARIANTS + "\n")
        self.edit("CLAUDE.md", "| Maintaining the harness |", "| Orphan stuff | `arch-orphan.md` |\n| Maintaining the harness |")
        self.assertEqual(self.codes(), [])
        self.assertEqual(self.codes("warning"), ["E1"])


class TestE2E3(HarnessCase):
    def test_row_to_missing_file(self):
        self.edit("CLAUDE.md", "`arch-reference.md`", "`arch-referenc.md`")
        self.assertEqual(self.codes(), ["E2", "E3"])  # broken row, and arch-reference.md now unrouted

    def test_deferred_component_may_be_missing(self):
        self.assertFalse(os.path.exists(os.path.join(self.root, "Design.md")))
        self.assertNotIn("E2", self.codes())

    def test_missing_file_not_deferred(self):
        self.edit("architecture_docs/arch-harness.md", "| `Design.md` | UI work starts in Phase 3 |\n", "")
        self.assertEqual(self.codes(), ["E2"])

    def test_code_block_rows_ignored(self):
        self.assertNotIn("arch-not-real", " ".join(f.render() for f in self.findings()))

    def test_phase_placeholder_row(self):
        self.edit("CLAUDE.md", "| UI work |", "| Phase scope | `roadmap/README.md` → `roadmap/PHASE_N.md` |\n| UI work |")
        self.write("roadmap/README.md", "# Roadmap\n")
        self.assertEqual(self.codes(), ["E2"])  # PHASE_N with no phase files is still broken
        self.write("roadmap/PHASE_1.md", "# Phase 1\n")
        self.assertEqual(self.codes(), [])

    def test_angle_placeholder_row(self):
        self.edit("CLAUDE.md", "| UI work |", "| Findings | `findings/<topic>.md` |\n| UI work |")
        self.assertEqual(self.codes(), ["E2"])
        self.write("findings/data.md", "x\n")
        self.assertEqual(self.codes(), [])

    def test_parenthetical_outside_file_not_an_error(self):
        self.edit("CLAUDE.md", "| UI work |",
                  "| Running an experiment | `package.json` (procedure: some skill, `protocols.md`) |\n| UI work |")
        self.assertEqual(self.codes(), [])

    def test_parenthetical_path_still_counts_as_routing(self):
        self.edit("CLAUDE.md", "| Payments, webhooks | `arch-payments.md` |", "| Payments (`arch-payments.md`) | see doc |")
        self.edit("CLAUDE.md", "| Choosing a library |", "| Payments | the payments doc (`arch-payments.md`) |\n| Choosing a library |")
        self.assertEqual(self.codes(), [])

    def test_arch_doc_without_row(self):
        self.write("architecture_docs/arch-billing.md", "# Billing\n")
        self.assertEqual(self.codes(), ["E3"])

    def test_no_routing_table(self):
        self.edit("CLAUDE.md", "| When working on | Read |", "| Topic | Notes |")
        self.assertEqual(self.codes(), ["E2"])


class TestE4(HarnessCase):
    def test_rule_matching_nothing_is_error(self):
        self.edit(".claude/rules/payments.md", "src/payments/**/*.ts", "lib/payments/**/*.ts")
        self.assertEqual(self.codes(), ["E4"])

    def test_one_dead_pattern_is_warning(self):
        self.edit(".claude/rules/harness.md", '  - "CLAUDE.md"', '  - "CLAUDE.md"\n  - "roadmap/**"')
        self.assertEqual(self.codes(), [])
        self.assertEqual(self.codes("warning"), ["E4"])

    def test_pending_reality_check_skips_e4(self):
        self.edit(".claude/rules/payments.md", "src/payments/**/*.ts", "lib/payments/**/*.ts")
        self.edit("CLAUDE.md", "## Domain Rules", "**Pending: Reality Check.** Globs are predictions.\n\n## Domain Rules")
        self.assertEqual(self.codes(), [])

    def test_planned_rule_skipped_until_code_exists(self):
        self.write(".claude/rules/stats.md", '---\npaths:\n  - "app/stats/**"\n---\n\n<!-- harness:planned -->\n\n# Stats\n\n- x\n')
        self.assertEqual(self.codes(), [])
        self.assertEqual(self.codes("warning"), [])
        self.write("app/stats/page.tsx", "x\n")
        self.assertEqual(self.codes(), [])
        self.assertEqual(self.codes("warning"), ["E4"])  # built now: time to drop the marker

    def test_unscoped_rule_not_checked(self):
        self.assertNotIn("global.md", " ".join(f.render() for f in self.findings()))

    def test_worktree_folders_not_walked(self):
        self.edit(".claude/rules/payments.md", "src/payments/**/*.ts", "**/only/in/worktree/**")
        for wt in (".worktrees/7", ".claude/worktrees/feature-x"):
            self.write(wt + "/.git", "gitdir: elsewhere\n")
            self.write(wt + "/only/in/worktree/x.ts", "x\n")
        self.assertEqual(self.codes(), ["E4"])

    def test_nested_clone_is_walked(self):
        # A vendored upstream repo Claude works in: its own .git, and rules do apply to it.
        self.edit(".claude/rules/payments.md", "src/payments/**/*.ts", "upstream/**")
        self.write("upstream/eth-value/.git/HEAD", "ref: refs/heads/main\n")
        self.write("upstream/eth-value/README.md", "x\n")
        self.assertEqual(self.codes(), [])


class TestE5(HarnessCase):
    def test_claude_md_over_budget_is_error_in_ci(self):
        self.write("CLAUDE.md", GOOD_HARNESS["CLAUDE.md"] + "\n" * 150)
        self.assertEqual(self.codes(), ["E5"])
        self.assertEqual(self.run_cli("--mode", "ci").returncode, 1)

    def test_rule_and_arch_doc_budgets(self):
        self.write(".claude/rules/global.md", "# Always\n" + "- x\n" * 50)
        self.write("architecture_docs/arch-foundations.md", "# F\n" + "x\n" * 500)
        self.assertEqual(self.codes(), ["E5", "E5"])

    def test_budget_is_warning_in_stop_mode(self):
        self.assertEqual(self.stop().returncode, 0)  # baseline
        self.write("CLAUDE.md", GOOD_HARNESS["CLAUDE.md"] + "\n" * 150)
        r = self.stop()
        self.assertEqual(r.returncode, 0, r.stderr)


class TestStopMode(HarnessCase):
    def test_first_run_records_baseline_silently(self):
        self.edit("CLAUDE.md", "`arch-reference.md`", "`arch-referenc.md`")
        r = self.stop()
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_reports_once_per_change(self):
        self.assertEqual(self.stop().returncode, 0)
        self.edit("CLAUDE.md", "`arch-reference.md`", "`arch-referenc.md`")
        r = self.stop()
        self.assertEqual(r.returncode, 2)
        self.assertIn("E2", r.stderr)
        self.assertNotIn("No such file", r.stderr)
        self.assertEqual(self.stop().returncode, 0)  # unchanged since: not repeated

    def test_stop_hook_active_exits_immediately(self):
        self.assertEqual(self.stop().returncode, 0)
        self.edit("CLAUDE.md", "`arch-reference.md`", "`arch-referenc.md`")
        r = self.stop({"stop_hook_active": True})
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_code_change_alone_does_not_trigger(self):
        self.assertEqual(self.stop().returncode, 0)
        self.edit(".claude/rules/payments.md", "src/payments/**/*.ts", "lib/payments/**/*.ts")
        self.assertEqual(self.stop().returncode, 2)  # rule edit is a harness change
        self.edit("src/app/page.tsx", "export default", "// edited\nexport default")
        self.assertEqual(self.stop().returncode, 0)  # a source edit (content only): left to ci


def git(root, *args):
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false"] + list(args), check=True, capture_output=True)


class TestE6(HarnessCase):
    DOC = "architecture_docs/arch-payments.md"

    def mention(self, line):
        self.edit(self.DOC, "## Flow", line + "\n\n## Flow")

    def make_stale(self, rel="src/payments/legacy.ts"):
        """Commit a file, then delete it, so git history knows it existed."""
        self.write(rel, "x\n")
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")
        os.remove(os.path.join(self.root, rel))

    def test_deleted_file_is_error(self):
        self.make_stale()
        self.mention("Charges go through `src/payments/legacy.ts`.")
        self.assertEqual(self.codes(), ["E6"])

    def test_partial_path_of_deleted_file_is_error(self):
        self.make_stale()
        self.mention("See `payments/legacy.ts`.")
        self.assertEqual(self.codes(), ["E6"])

    def test_never_committed_is_warning(self):
        self.mention("Planned: `src/payments/refunds.ts` and `data/export.csv`.")
        self.assertEqual(self.codes(), [])
        self.assertEqual(self.codes("warning"), ["E6", "E6"])

    def test_historical_line_is_warning(self):
        self.make_stale()
        self.mention("Supersedes `src/payments/legacy.ts` (removed).")
        self.assertEqual(self.codes(), [])
        self.assertEqual(self.codes("warning"), ["E6"])

    def test_ignore_marker(self):
        self.make_stale()
        self.mention("Old: `src/payments/legacy.ts` <!-- harness:ignore -->")
        self.assertEqual(self.findings(), [])

    def test_planned_doc_skipped(self):
        self.make_stale()
        self.edit(self.DOC, "# Payments\n", "# Payments\n\n> **Status: PLANNED.** Not built yet.\n")
        self.mention("Uses `src/payments/legacy.ts`.")
        self.assertEqual(self.findings(), [])

    def test_pending_reality_check_skips_e6(self):
        self.make_stale()
        self.mention("Uses `src/payments/legacy.ts`.")
        self.edit("CLAUDE.md", "## Domain Rules", "**Pending: Reality Check.**\n\n## Domain Rules")
        self.assertEqual(self.findings(), [])

    def test_code_block_skipped(self):
        self.make_stale()
        self.mention("```\n`src/payments/legacy.ts`\n```")
        self.assertEqual(self.findings(), [])

    def test_existing_paths_pass(self):
        self.mention("Lives in `src/payments/charge.ts`, `charge.ts`, `payments/charge.ts`, `src/payments/` "
                     "and `tests/x.py::test_y` is not checked as `x.py`.")
        self.write("tests/x.py", "x\n")
        self.assertEqual(self.findings(), [])

    def test_not_paths(self):
        self.mention("Fields `invoice.status`, `TCP/IP`, `and/or`, `Next.js`, `v1.6.0`, `npm run build`, "
                     "`~/.claude/projects/x/memory/`, `GPF-NN.json`, `bots/probeNNN/`, `src/**/*.ts`, "
                     "`CLAUDE.local.md`, `https://example.com/a.md`")
        self.assertEqual(self.findings(), [])

    def test_real_name_with_capital_ns_still_checked(self):
        self.mention("See `EVAL_CNN.md`.")
        self.assertEqual(self.codes("warning"), ["E6"])

    def test_routing_rows_left_to_e2(self):
        self.edit("CLAUDE.md", "`arch-reference.md`", "`arch-referenc.md`")
        self.assertNotIn("E6", self.codes() + self.codes("warning"))

    def test_roadmap_not_checked(self):
        self.write("roadmap/PHASE_2.md", "# Phase 2\n\nBuild `src/refunds/handler.ts`.\n")
        self.assertEqual(self.findings(), [])


class TestPostEdit(HarnessCase):
    def post_edit(self, rel_or_abs):
        path = rel_or_abs if os.path.isabs(rel_or_abs) else os.path.join(self.root, rel_or_abs)
        return self.run_cli("--mode", "post-edit",
                            stdin=json.dumps({"tool_name": "Edit", "tool_input": {"file_path": path}}))

    def test_source_file_is_silent(self):
        self.edit("CLAUDE.md", "`arch-reference.md`", "`arch-referenc.md`")  # an error exists elsewhere
        r = self.post_edit("src/payments/charge.ts")
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_outside_project_is_silent(self):
        r = self.post_edit(os.path.join(self.tmp, "elsewhere.md"))
        self.assertEqual(r.returncode, 0)

    def test_rule_edit_reports_e1(self):
        self.edit(".claude/rules/payments.md", "- Webhook handlers must be idempotent", "- Webhooks may retry")
        r = self.post_edit(".claude/rules/payments.md")
        self.assertEqual(r.returncode, 2)
        self.assertIn("E1", r.stderr)
        self.assertIn("carry on", r.stderr)

    def test_arch_doc_side_of_e1_also_reports(self):
        self.edit(".claude/rules/payments.md", "- Webhook handlers must be idempotent", "- Webhooks may retry")
        self.assertEqual(self.post_edit("architecture_docs/arch-payments.md").returncode, 2)

    def test_unrelated_doc_is_silent(self):
        self.edit(".claude/rules/payments.md", "- Webhook handlers must be idempotent", "- Webhooks may retry")
        self.assertEqual(self.post_edit("architecture_docs/arch-foundations.md").returncode, 0)

    def test_claude_md_reports_e2(self):
        self.edit("CLAUDE.md", "`arch-reference.md`", "`arch-referenc.md`")
        r = self.post_edit("CLAUDE.md")
        self.assertEqual(r.returncode, 2)
        self.assertIn("E2", r.stderr)

    def test_new_arch_doc_reminds_routing_row(self):
        self.write("architecture_docs/arch-billing.md", "# Billing\n")
        r = self.post_edit("architecture_docs/arch-billing.md")
        self.assertEqual(r.returncode, 2)
        self.assertIn("E3", r.stderr)

    def test_budget_not_reported(self):
        self.write("architecture_docs/arch-foundations.md", "# F\n" + "x\n" * 500)
        self.assertEqual(self.post_edit("architecture_docs/arch-foundations.md").returncode, 0)

    def test_warnings_not_reported(self):
        self.edit("architecture_docs/arch-payments.md", "## Flow", "Planned `src/refunds/x.ts`.\n\n## Flow")
        self.assertEqual(self.post_edit("architecture_docs/arch-payments.md").returncode, 0)

    def test_relative_path_and_symlinked_root(self):
        link = os.path.join(self.tmp, "link")
        os.symlink(self.root, link)
        self.edit("CLAUDE.md", "`arch-reference.md`", "`arch-referenc.md`")
        env = dict(os.environ, HARNESS_LINT_STATE_DIR=self.state)
        r = subprocess.run([sys.executable, "-I", SCRIPT, "--mode", "post-edit", "--root", link],
                           input=json.dumps({"tool_input": {"file_path": "CLAUDE.md"}}),
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 2, r.stderr)


class TestCiOutput(HarnessCase):
    def test_warnings_counted_not_listed_by_default(self):
        self.edit("architecture_docs/arch-payments.md", "## Flow", "Planned `src/refunds/x.ts`.\n\n## Flow")
        r = self.run_cli("--mode", "ci")
        self.assertEqual(r.returncode, 0)
        self.assertIn("Warnings by check: E6 1", r.stdout)
        self.assertNotIn("WARNING", r.stdout)
        self.assertIn("WARNING E6", self.run_cli("--mode", "ci", "--warnings").stdout)


REF = "architecture_docs/arch-reference.md"


class RegistryCase(HarnessCase):
    """A harness whose arch-reference.md File Map has a Status column (the path registry)."""

    def registry(self, *rows):
        table = "| Path | Holds | Status |\n|---|---|---|\n" + "".join(
            "| `{}` | x | {} |\n".format(p, s) for p, s in rows)
        self.write(REF, "# Reference\n\n## File Map\n\n" + table)

    def mention(self, text):
        self.edit("architecture_docs/arch-payments.md", "## Flow", text + "\n\n## Flow")

    def commit_all(self):
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "c")


class TestRegistryE6(RegistryCase):
    def test_built_but_missing_is_error(self):
        self.registry(("src/payments/", "built"), ("src/payments/gone.ts", "built"))
        self.assertEqual(self.codes(), ["E6"])  # the row itself names a missing built file
        self.mention("Uses `src/payments/gone.ts`.")
        self.assertEqual(self.codes(), ["E6", "E6"])

    def test_file_under_built_folder_missing_is_error(self):
        self.registry(("src/payments/", "built"))
        self.mention("Uses `src/payments/refunds.ts`.")
        self.assertEqual(self.codes(), ["E6"])

    def test_planned_generated_external_not_checked(self):
        self.registry(("src/billing/", "planned (Phase 4)"), ("data/*.csv", "generated"),
                      ("vendor/sdk/", "external"))
        self.mention("See `src/billing/invoice.ts`, `data/export.csv`, `export.csv` and `vendor/sdk/a.py`.")
        self.assertEqual([f.render() for f in self.findings()], [])

    def test_planned_but_exists_warns_once(self):
        self.registry(("src/payments/charge.ts", "planned"))
        self.mention("See `src/payments/charge.ts`.")
        self.assertEqual(self.codes(), [])
        self.assertEqual(self.codes("warning"), ["E6"])
        self.assertIn("mark it built", self.findings()[0].message)

    def test_planned_for_finished_phase_warns(self):
        self.registry(("src/billing/", "planned (Phase 2)"))
        self.mention("See `src/billing/invoice.ts`.")
        self.assertEqual(self.codes("warning"), [])
        self.edit("CLAUDE.md", "## Domain Rules", "## Build Status\n\n- Phase 2: done\n- Phase 3: in progress\n\n## Domain Rules")
        self.assertEqual(self.codes("warning"), ["E6", "E6"])  # the row and the mention

    def test_unknown_status_warns(self):
        self.registry(("src/payments/", "maybe"))
        self.assertEqual(self.codes("warning"), ["E6"])

    def test_unregistered_missing_path_suggests_a_row(self):
        self.registry(("src/payments/", "built"))
        self.mention("See `docs-site/intro.md`.")
        w = [f for f in self.findings() if f.severity == "warning"]
        self.assertEqual(len(w), 1)
        self.assertIn("add a row", w[0].message)

    def test_most_specific_row_wins(self):
        self.registry(("src/", "built"), ("src/billing/", "planned"))
        self.mention("See `src/billing/invoice.ts`.")
        self.assertEqual(self.codes(), [])

    def test_registry_beats_git_history(self):
        self.write("src/billing/old.ts", "x\n")
        self.commit_all()
        os.remove(os.path.join(self.root, "src/billing/old.ts"))
        self.mention("Bringing back `src/billing/old.ts`.")
        self.assertEqual(self.codes(), ["E6"])  # history alone: stale
        self.registry(("src/billing/", "planned (Phase 5)"))
        self.assertEqual(self.codes(), [])

    def test_gitignored_counts_as_generated(self):
        self.write(".gitignore", "out/\n")
        self.commit_all()
        self.mention("Writes `out/report.json`.")
        self.assertEqual(self.findings(), [])

    def test_outside_repo_paths_skipped(self):
        self.registry(("src/payments/", "built"))
        self.mention("See `~/.claude/projects/x/memory/MEMORY.md` and `/etc/hosts.json`.")
        self.assertEqual(self.findings(), [])


class TestSharedFixes(RegistryCase):
    """Common-code fixes that came from experiment-harness's dry runs (shared file 0.4.0)."""

    def test_placeholder_rows_cover_their_instances(self):
        self.registry(("data/<name>/", "generated"), ("probes/probeNNN/", "planned (Phase 4)"))
        self.mention("Writes `data/games/out.csv` and `probes/probe042/run.json`.")
        self.assertEqual(self.findings(), [])

    def test_folder_row_does_not_claim_bare_names(self):
        self.registry(("src/payments/", "built"), ("data/*/", "generated"))
        self.mention("Reads `games.csv`.")
        self.assertEqual(self.codes(), [])
        self.assertEqual(self.codes("warning"), ["E6"])  # unregistered, not hidden by `data/*/`

    def test_bare_name_still_matches_file_glob_row(self):
        self.registry(("data/*.csv", "generated"))
        self.mention("Reads `games.csv`.")
        self.assertEqual(self.findings(), [])

    def test_built_pattern_row_is_not_proof(self):
        self.registry(("data/*.csv", "built"))
        self.mention("Reads `data/export.csv`.")
        self.assertEqual(self.codes(), [])  # a missing instance of a pattern goes to the git rule

    def test_shell_variables_and_elisions_skipped(self):
        self.mention("Writes `out/packages_$TAG.json` and `archive/\u2026/RELEASE.md`.")
        self.assertEqual(self.findings(), [])

    def test_escaped_pipe_stays_in_routing_cell(self):
        self.edit("CLAUDE.md", "| Payments, webhooks |", "| Payments \\| webhooks |")
        self.assertEqual(self.codes(), [])


class TestRegistryE4(RegistryCase):
    RULE = '---\npaths:\n  - "lib/engine/**"\n  - "app/drill/**"\n---\n\n# Engine\n\n- x\n'

    def test_rule_under_planned_rows_skipped(self):
        self.write(".claude/rules/engine.md", self.RULE)
        self.assertEqual(self.codes(), ["E4"])
        self.registry(("lib/engine/", "planned (Phase 3)"), ("app/drill/", "planned (Phase 3)"))
        self.assertEqual(self.codes(), [])

    def test_partly_planned_rule_still_checked(self):
        self.write(".claude/rules/engine.md", self.RULE)
        self.registry(("lib/engine/", "planned (Phase 3)"))
        self.assertEqual(self.codes(), ["E4"])

    def test_planned_rule_now_matching_warns(self):
        self.write(".claude/rules/engine.md", self.RULE)
        self.registry(("lib/", "planned"), ("app/", "planned"))
        self.write("lib/engine/mastery.ts", "x\n")
        self.assertEqual(self.codes(), [])
        self.assertIn("E4", self.codes("warning"))
        self.assertTrue(any("flip its rows" in f.message for f in self.findings() if f.code == "E4"))


class TestW1(RegistryCase):
    def test_missing_names_warn(self):
        self.write(REF, "# Reference\n\n| Name | Where |\n|---|---|\n| `charge()` | payments |\n"
                        "| `refundAll()` | payments |\n| `InvoiceService` | billing |\n| `svc.charge()` | x |\n")
        self.write("src/payments/charge.ts", "export function charge() {}\n")
        report = self.run_cli("--mode", "report").stdout
        self.assertIn("`refundAll()` isn't found", report)
        self.assertIn("`InvoiceService` isn't found", report)
        self.assertNotIn("`charge()` isn't", report)
        self.assertNotIn("svc.charge", report)

    def test_ci_skips_w_checks(self):
        self.write(REF, "# Reference\n\n| Name | Where |\n|---|---|\n| `refundAll()` | payments |\n")
        self.assertNotIn("W1", self.run_cli("--mode", "ci", "--warnings").stdout)


class TestW2(RegistryCase):
    def churn(self, n, rel="src/payments/charge.ts"):
        for i in range(n):
            with open(os.path.join(self.root, rel), "a") as f:
                f.write("// {}\n".format(i))
            git(self.root, "commit", "-q", "-am", "c{}".format(i))

    def w2(self):
        return [f for f in hl.run_checks(hl.Harness(self.root), warnings_too=True) if f.code == "W2"]

    def test_threshold(self):
        self.commit_all()
        self.churn(5)
        self.assertEqual(self.w2(), [])
        self.churn(1)
        found = self.w2()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].path, ".claude/rules/payments.md")

    def test_editing_the_doc_resets(self):
        self.commit_all()
        self.churn(6)
        self.mention("Refreshed.")
        git(self.root, "commit", "-q", "-am", "doc")
        self.assertEqual(self.w2(), [])

    def test_harness_file_commits_dont_count(self):
        self.commit_all()
        self.churn(6, rel="CLAUDE.md")
        self.assertEqual(self.w2(), [])


class TestReport(RegistryCase):
    def test_report_lists_everything_and_exits_zero(self):
        self.registry(("src/payments/", "built"), ("src/billing/", "planned (Phase 4)"))
        self.edit("CLAUDE.md", "`arch-reference.md`", "`arch-referenc.md`")
        r = self.run_cli("--mode", "report")
        self.assertEqual(r.returncode, 0)
        self.assertIn("# Harness lint report", r.stdout)
        self.assertIn("Path registry (architecture_docs/arch-reference.md): 2 row(s): 1 built, 1 planned", r.stdout)
        self.assertIn("### E2 Routing rows point at real files (1)", r.stdout)
        self.assertIn("Next: ", r.stdout)

    def test_report_without_registry(self):
        self.assertIn("Path registry: none", self.run_cli("--mode", "report").stdout)


class TestDocsDir(HarnessCase):
    def test_experiment_harness_layout(self):
        os.rename(os.path.join(self.root, "architecture_docs"), os.path.join(self.root, "docs"))
        for rel in (".claude/rules/payments.md", ".claude/rules/harness.md"):
            path = os.path.join(self.root, rel)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace("architecture_docs/", "docs/"))
        self.assertEqual(hl.Harness(self.root).docs_dir, "docs")
        self.assertEqual([f.render() for f in self.findings()], [])


class TestGlob(unittest.TestCase):
    def check(self, pattern, yes, no):
        g = hl.Glob(pattern)
        for p in yes:
            self.assertTrue(g.matches(p), "{} should match {}".format(pattern, p))
        for p in no:
            self.assertFalse(g.matches(p), "{} should not match {}".format(pattern, p))

    def test_double_star_zero_or_more_dirs(self):
        self.check("src/**/*.ts", ["src/a.ts", "src/x/y/a.ts"], ["src/a.tsx", "lib/a.ts", "srca.ts"])

    def test_single_star_stays_in_segment(self):
        self.check("src/*.ts", ["src/a.ts"], ["src/x/a.ts"])

    def test_braces(self):
        self.check("src/**/*.{ts,tsx}", ["src/a.ts", "src/b/c.tsx"], ["src/a.js"])
        self.check("{app,lib}/{a,b{1,2}}.py", ["app/a.py", "lib/b2.py"], ["app/b.py", "x/a.py"])

    def test_trailing_double_star(self):
        self.check("migrations/**", ["migrations/001.sql", "migrations/a/b.sql"], ["migration.sql"])

    def test_no_slash_also_matches_basename(self):
        self.check("middleware.*", ["middleware.ts", "src/middleware.ts"], ["src/mid.ts"])
        self.check("**/*.css", ["a.css", "x/y/a.css"], ["a.scss"])

    def test_question_mark_and_class(self):
        self.check("v?/[ab].md", ["v1/a.md", "v2/b.md"], ["v10/a.md", "v1/c.md"])

    def test_dot_slash_prefix(self):
        self.check("./src/**", ["src/a"], ["lib/a"])


class TestFrontmatter(unittest.TestCase):
    def test_block_list(self):
        self.assertEqual(hl.parse_rule_paths('---\npaths:\n  - "a/**"\n  - b.md\n---\n'), ["a/**", "b.md"])

    def test_flow_list_with_braces(self):
        self.assertEqual(hl.parse_rule_paths('---\npaths: ["src/**/*.{ts,tsx}", "x"]\n---\n'),
                         ["src/**/*.{ts,tsx}", "x"])

    def test_scalar(self):
        self.assertEqual(hl.parse_rule_paths("---\npaths: src/**\n---\n"), ["src/**"])

    def test_no_paths(self):
        self.assertIsNone(hl.parse_rule_paths("# Title\n"))
        self.assertIsNone(hl.parse_rule_paths("---\ndescription: x\n---\n"))


class TestStopFileList(RegistryCase):
    """0.4.1: stop mode's fingerprint includes the project's file list (paths only), so a deleted or
    renamed source file re-runs the checks even when no doc changed."""

    def stop(self, payload=None):
        return self.run_cli("--mode", "stop", stdin=json.dumps(payload or {"stop_hook_active": False}))

    def fingerprint(self):
        with open(hl.state_path(os.path.realpath(self.root)).replace(
                os.path.dirname(hl.state_path(os.path.realpath(self.root))), self.state), encoding="utf-8") as f:
            return json.load(f)["fingerprint"]

    def test_deleting_a_globbed_file_reports_e4(self):
        self.assertEqual(self.stop().returncode, 0)
        os.remove(os.path.join(self.root, "src", "payments", "charge.ts"))
        r = self.stop()
        self.assertEqual(r.returncode, 2)
        self.assertIn("E4", r.stderr)

    def test_deleting_a_built_path_reports_e6(self):
        self.registry(("src/payments/", "built"))
        self.mention("Charges live in `src/payments/charge.ts`.")
        self.write("src/payments/refund.ts", "export const refund = 1;\n")  # keeps the E4 glob alive
        self.assertEqual(self.stop().returncode, 0)
        os.remove(os.path.join(self.root, "src", "payments", "charge.ts"))
        r = self.stop()
        self.assertEqual(r.returncode, 2)
        self.assertIn("E6", r.stderr)
        self.assertNotIn("E4", r.stderr)

    def test_content_only_edit_does_not_recheck(self):
        self.assertEqual(self.stop().returncode, 0)
        before = self.fingerprint()
        self.edit("src/payments/charge.ts", "= 1", "= 2")
        self.assertEqual(self.stop().returncode, 0)
        self.assertEqual(self.fingerprint(), before)

    def test_new_unrelated_file_rechecks_quietly(self):
        self.assertEqual(self.stop().returncode, 0)
        before = self.fingerprint()
        self.write("notes/todo.txt", "later\n")
        r = self.stop()
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertNotEqual(self.fingerprint(), before)

    def test_reported_once(self):
        self.assertEqual(self.stop().returncode, 0)
        os.remove(os.path.join(self.root, "src", "payments", "charge.ts"))
        self.assertEqual(self.stop().returncode, 2)
        self.assertEqual(self.stop().returncode, 0)

    def test_stop_hook_active(self):
        self.assertEqual(self.stop().returncode, 0)
        os.remove(os.path.join(self.root, "src", "payments", "charge.ts"))
        r = self.stop({"stop_hook_active": True})
        self.assertEqual((r.returncode, r.stderr), (0, ""))


class TestProjectWordingUnchanged(RegistryCase):
    """0.4.1 moved profile wording into PROJECT_TERMS / EXPERIMENT_TERMS. The project profile's text
    must stay exactly what 0.4.0 printed."""

    def test_e4_error(self):
        self.edit(".claude/rules/payments.md", "src/payments/**/*.ts", "lib/payments/**/*.ts")
        e4 = [f.message for f in self.findings() if f.code == "E4" and f.severity == "error"]
        self.assertEqual(e4, ["no `paths` pattern matches any file, so this rule never loads: "
                              "`lib/payments/**/*.ts`. If a later phase builds this code, mark its folder "
                              "`planned` in the File Map of arch-reference.md"])

    def test_e6_warnings(self):
        self.mention("See `src/payments/ghost.ts`.")
        self.assertEqual([f.message for f in self.findings() if f.code == "E6"], [
            "`src/payments/ghost.ts` does not exist and was never committed (planned, generated, or "
            "outside the repo?). Add a Status column to the arch-reference.md File Map to register it, "
            "or mark the line `<!-- harness:ignore -->`"])
        self.registry(("src/payments/", "built"), ("lib/old/", "nonsense"))
        self.mention("See `lib/ghost.ts`.")
        self.assertEqual(sorted(f.message for f in self.findings() if f.code == "E6"
                                and ("lib/ghost.ts" in f.message or "unknown status" in f.message)), [
            "`lib/ghost.ts` does not exist and isn't in the architecture_docs/arch-reference.md File Map: "
            "add a row (planned, generated or external), or mark the line `<!-- harness:ignore -->`",
            "unknown status `nonsense`; use built, planned, planned (Phase N), generated or external"])

    def test_report_text(self):
        self.edit(".claude/rules/payments.md", "src/payments/**/*.ts", "lib/payments/**/*.ts")
        self.mention("See `src/payments/ghost.ts`.")
        out = self.run_cli("--mode", "report").stdout
        for line in (
                "Path registry: none. The arch-reference.md File Map has no Status column, so E6 falls back "
                "to git history.",
                "### E1 Rule invariants match the arch doc",
                "Next: Fix the glob, or mark the folder `planned` in the File Map if a later phase builds it.",
                "Next: Errors: fix the stale path. Warnings: add a File Map row (planned / generated / "
                "external), flip planned rows that now exist to built, or mark a deliberate mention "
                "`<!-- harness:ignore -->`."):
            if line.startswith("### E1"):
                continue  # E1 only appears with an E1 finding; its title is checked below
            self.assertIn(line, out)
        self.assertEqual(hl.say(hl.Harness(self.root), hl.CHECK_TITLES["E1"]), "Rule invariants match the arch doc")
        self.assertEqual(hl.say(hl.Harness(self.root), hl.CHECK_TITLES["W1"]), "Names in arch-reference.md exist in code")
        self.assertEqual(hl.say(hl.Harness(self.root), hl.CHECK_TITLES["W2"]), "Arch docs keep up with their code")
        self.assertEqual(hl.say(hl.Harness(self.root), hl.CHECK_TITLES["E3"]), "Every arch doc has a routing row")


if __name__ == "__main__":
    unittest.main()
