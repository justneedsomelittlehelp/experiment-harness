#!/usr/bin/env python3
"""harness-lint: deterministic checks for a project-harness or experiment-harness documentation harness.

No LLM calls and no third-party packages: same input, same result, runs anywhere Python 3.8+ does.
Copied into each project at setup (scripts/harness_lint.py) so CI and teammates without the plugin
can run it.

Two profiles share the common checks (E1-E6, W1, W2, the modes):
  project     project-harness: architecture_docs/ (or docs/ with arch-*.md), arch-reference.md.
  experiment  experiment-harness: docs/ with code-map.md, every top-level doc routed, EXP and
              FINDINGS budgets, and the experiment-record checks below.
--profile auto (the default) picks experiment when experiments/LOG.md, code-map.md or task-spec.md
exists, else project. Hooks and CI should pass --profile explicitly.

This one file ships in both skills (project-harness and experiment-harness). Keep the two copies
byte-identical: fix it in one repo, copy it to the other, run both test suites.

Experiment-record checks (experiment profile; never run in post-edit, never edit records):
  X1  A LOG.md row's verdict matches its EXP file's Verdict section (error only when both parse)
  X2  Every EXP whose verdict parses to REJECT appears in REJECTED.md's EXP column
  X3  A number a FINDINGS retraction struck out is still quoted in CLAUDE.md Status (warning)
  X4  The Status block's Baseline line doesn't name a PRELIMINARY (single-seed) EXP

Checks:
  E1  A rule file's invariant block matches its arch doc's Invariants block (marked files only)
  E2  Every routing table row in CLAUDE.md points at a file that exists
  E3  Every {docs}/arch-*.md has a routing table row
  E4  Each rule file's `paths` match at least one file
  E5  Line budgets: CLAUDE.md <= 150, rule files <= 50, arch docs <= 500
  E6  Backticked file paths in harness docs exist (conservative: only tokens that are clearly paths).
      A path registry tells E6 which missing paths are expected: the File Map in arch-reference.md
      (project: built / planned / planned (Phase N) / generated / external) or the Directory Map and
      Artifacts tables in code-map.md (experiment: built / planned (EXP-NNN) / generated / external).
      Without one, E6 errors only on paths git history shows were deleted.
  W1  Function and class names in arch-reference.md are found somewhere in the code
  W2  A rule's paths haven't seen more than N commits since its arch doc last changed (git)

Modes:
  ci         Errors (E1-E6). Exit 1 on any error. Warnings are counted; --warnings lists them.
  report     Everything including W1/W2, as a readable report for the harness audit. Always exit 0.
  stop       For a Stop hook. Exit 0 if stop_hook_active, or if neither a harness file (nor, in the
             experiment profile, a record) nor the project's file list changed since the last run;
             a source file's content alone doesn't count. Otherwise exit 2 with errors on stderr.
             Budgets are warnings here.
  post-edit  For a PostToolUse hook on Edit|Write|MultiEdit. Only errors that involve the edited
             file; exit 0 at once for files outside the harness. Exit 2 with errors on stderr
             (shown to Claude after the edit; nothing is blocked). Budgets are left to ci.

Spec: design/harness-lint.md in the project-harness repo (common checks) and in the
experiment-harness repo (the experiment profile and X checks).
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

HARNESS_LINT_VERSION = "0.4.1"

CLAUDE_MD_BUDGET = 150
RULE_BUDGET = 50
ARCH_BUDGET = 500


class Profile:
    """What differs between the two skills' harnesses. Everything else is common."""

    def __init__(self, name, claude_budget, doc_budget, routed_docs, pointer, reference_doc, records,
                 terms, record_budgets=(), registry_path_headers=("path",)):
        self.name = name
        self.claude_budget = claude_budget
        self.doc_budget = doc_budget
        self.routed_docs = routed_docs  # "arch": {docs}/arch-*.md; "all": every top-level {docs}/*.md
        self.pointer = pointer  # "arch": last backticked arch-*.md; "doc": last backticked doc in {docs}
        self.reference_doc = reference_doc  # path registry and W1 source, inside the docs folder
        self.records = records  # experiments/ records: X checks, stop fingerprint
        self.record_budgets = record_budgets  # (regex on repo-relative path, budget, severity cap or None)
        self.registry_path_headers = registry_path_headers  # registry tables: path column header
        self.terms = terms  # wording that differs by profile; see say()


# Every word that differs by profile lives here: messages and report text use {key} placeholders,
# filled in by say(). {ref} (the reference doc's file name) and {docs} (the docs folder) are added
# there. The project profile's values reproduce project-harness's wording exactly.
PROJECT_TERMS = {
    "pointer_target": "an arch-*.md doc",
    "its_doc": "its arch doc",
    "the_doc": "the arch doc",
    "routed_doc": "arch doc",
    "names_in": "Names in",
    "docs_keep_up": "Arch docs keep up",
    "later": "a later phase",
    "planned": "planned",
    "registry": "File Map",
    "registry_tables": "File Map",
    "registry_lacks_status": "File Map has no Status column",
    "statuses": "built, planned, planned (Phase N), generated or external",
    "row_statuses": "planned, generated or external",
    "row_statuses_slash": "planned / generated / external",
}
EXPERIMENT_TERMS = {
    "pointer_target": "a doc in `{docs}/`",
    "its_doc": "its doc",
    "the_doc": "the doc",
    "routed_doc": "top-level doc",
    "names_in": "Key Symbols in",
    "docs_keep_up": "Docs keep up",
    "later": "a later experiment",
    "planned": "planned (EXP-NNN)",
    "registry": "Directory Map",
    "registry_tables": "Directory Map or Artifacts",
    "registry_lacks_status": "Directory Map and Artifacts tables have no Status column",
    "statuses": "built, planned (EXP-NNN), generated or external",
    "row_statuses": "planned (EXP-NNN), generated or external",
    "row_statuses_slash": "planned (EXP-NNN) / generated / external",
}

PROFILES = {
    "project": Profile("project", CLAUDE_MD_BUDGET, ARCH_BUDGET, "arch", "arch", "arch-reference.md", False,
                       PROJECT_TERMS),
    "experiment": Profile(
        "experiment", 120, 500, "all", "doc", "code-map.md", True, EXPERIMENT_TERMS,
        # An EXP file is a finished record: over budget is a warning, since the fix would rewrite
        # history. FINDINGS.md is a living doc with an archive procedure, so its budget is an error.
        record_budgets=((re.compile(r"^experiments/EXP-[^/]+\.md$"), 80, "warning"),
                        (re.compile(r"^experiments/FINDINGS\.md$"), 300, None)),
        registry_path_headers=("path", "where"),
    ),
}

# Experiment records (experiment profile).
LOG_REL = "experiments/LOG.md"
REJECTED_REL = "experiments/REJECTED.md"
FINDINGS_REL = "experiments/FINDINGS.md"
CANONICAL_VERDICTS = ("ADOPT", "REJECT", "INCONCLUSIVE", "PRELIMINARY")
VERDICT_ALIASES = {"REJECTED": "REJECT"}
EXP_ID = re.compile(r"^\d{3}[a-z0-9-]*$")  # 000, 018b, 006a-r; D-prefixed analyses don't count
# An id in REJECTED.md's EXP column: `EXP-012`, `012`, `012b`, in lists like `012, 014` or
# `EXP-012/014`. Not inside another name (`SUB-012`, `c144k`).
EXP_ID_IN_TEXT = re.compile(r"(?:(?<=EXP-)|(?<![A-Za-z0-9\-]))(\d{3}[a-z0-9]*(?:-[a-z0-9]+)?)(?![A-Za-z0-9])")
RETRACTED_ROW = re.compile(r"\u26a0[^|]*\bretracted\b|STALE\?", re.IGNORECASE)

MARK_START = "<!-- harness:invariants:start -->"
MARK_END = "<!-- harness:invariants:end -->"
# Legacy (project-harness v0.1-0.2) marker for a rule whose code a later phase builds. Still honored;
# new harnesses mark the folder `planned` in the path registry instead (see PROJECT_TERMS /
# EXPERIMENT_TERMS for each profile's table and status words).
MARK_PLANNED = "<!-- harness:planned -->"
# Status column values in the path registry: built, planned, planned (Phase N) (project),
# planned (EXP-NNN) (experiment), generated, external.
REGISTRY_STATUS = re.compile(r"^(built|planned|generated|external)\b(?:\s*\(\s*phase\s*(\d+)\s*\))?",
                             re.IGNORECASE)
PHASE_DONE = re.compile(r"\b(done|complete|completed|finished|shipped)\b|\u2705", re.IGNORECASE)
FRESHNESS_THRESHOLD = 5  # W2: commits under a rule's paths since its arch doc last changed
# Placeholders in a routing path: a lone capital N standing for a number (roadmap/PHASE_N.md, "the
# active phase") or <name> (experiments/findings/<topic>.md).
PLACEHOLDER = re.compile(r"<[^<>/]+>|(?<![A-Za-z0-9])N(?![A-Za-z0-9])")
PENDING_REALITY_CHECK = re.compile(r"pending:\s*reality check", re.IGNORECASE)
# Runs of capital N or X standing for digits: `GPF-NN.json`, `bots/probeNNN/`, `c0NN`. Not after
# another capital, so real names like `EVAL_CNN.md` are still checked.
NUMBER_PLACEHOLDER = re.compile(r"(?<![A-Z])(?:N{2,}|X{2,})(?![a-z])")
# A line that talks about a file's past on purpose ("Supersedes `old.md` (removed)"). E6 only ever
# demotes these to warnings, never promotes anything.
HISTORICAL_MENTION = re.compile(
    r"\b(removed|deleted|renamed|formerly|previously|superseded|supersedes|replaced|retired|archived|"
    r"moved (?:to|from)|used to be|no longer|was split|merged into|deprecated)\b",
    re.IGNORECASE,
)
# A doc describing code that doesn't exist yet (arch-reference.md in an empty-folder project).
STATUS_PLANNED = re.compile(r"Status:\s*\**\s*PLANNED")
# A line E6 should leave alone.
MARK_IGNORE = "<!-- harness:ignore -->"

# E6 only checks a backticked token that is clearly a file path: it ends in one of these
# extensions, or it has a slash and its first folder exists. Anything else (`invoice.status`,
# `TCP/IP`, `v1.6.0`) is treated as code or prose, not a path.
PATH_EXTENSIONS = set(
    "md mdx txt rst ts tsx js jsx mjs cjs json jsonc json5 py pyi ipynb toml yaml yml ini cfg conf "
    "sql sh bash zsh fish ps1 css scss sass less html htm vue svelte astro rs go java kt kts swift "
    "rb php c h cc cpp hpp cs sol prisma tf graphql gql proto xml csv tsv parquet lock".split()
)
# Library names that end in .js and get written in backticks (`Next.js`), not files.
LIBRARY_DOT_JS = re.compile(r"^[A-Z][A-Za-z0-9]*\.js$")
# Conventional files a harness doc may mention without the project having them.
OPTIONAL_CONVENTIONAL = {
    "CLAUDE.local.md", "AGENTS.md", "MEMORY.md", ".claude/settings.json",
    ".claude/settings.local.json", ".mcp.json", ".env", ".env.local", ".env.example",
}

# Folders never walked when matching rule globs. Worktree folders hold copies of this repo, so
# walking them would only let a dead `**/` pattern look alive. Nested clones elsewhere (a vendored
# upstream repo Claude works in, say) ARE walked: rules apply to them.
SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".tox",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".next", ".turbo", ".worktrees",
}
SKIP_REL_DIRS = {".claude/worktrees"}


class Finding:
    def __init__(self, code, severity, path, message, related=None):
        self.code = code
        self.severity = severity  # "error" or "warning"
        self.path = path
        self.message = message
        # Repo-relative files this finding involves; post-edit mode reports a finding only when
        # the edited file is one of them.
        self.related = set(related or [path.split(":")[0]])

    def render(self):
        return "{} {} {}: {}".format(self.severity.upper(), self.code, self.path, self.message)


# ---------------------------------------------------------------------------
# Small text helpers


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def blank_fenced_code(text):
    """Blank out fenced code blocks, keeping line numbers, so examples aren't parsed as content."""
    out = []
    fence = None
    for line in text.splitlines():
        stripped = line.lstrip()
        marker = stripped[:3]
        if fence is None and marker in ("```", "~~~"):
            fence = marker
            out.append("")
        elif fence is not None:
            if stripped.startswith(fence):
                fence = None
            out.append("")
        else:
            out.append(line)
    return out


def backticked(text):
    return re.findall(r"`([^`\n]+)`", text)


def split_top_level(s, sep):
    """Split on `sep` outside quotes and braces."""
    parts, buf, depth, quote = [], [], 0, None
    for c in s:
        if quote:
            buf.append(c)
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
            buf.append(c)
        elif c == "{":
            depth += 1
            buf.append(c)
        elif c == "}":
            depth = max(0, depth - 1)
            buf.append(c)
        elif c == sep and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(c)
    parts.append("".join(buf))
    return parts


def unquote(s):
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1]
    return s


def count_lines(text):
    return len(text.splitlines())


# ---------------------------------------------------------------------------
# Rule file frontmatter


def parse_rule_paths(text):
    """Return the `paths` list from YAML frontmatter, or None if the rule has no `paths`."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return None
    fm = lines[1:end]
    for idx, line in enumerate(fm):
        m = re.match(r"^paths\s*:\s*(.*)$", line)
        if not m:
            continue
        rest = m.group(1).strip()
        if rest.startswith("["):
            inner = rest[1:-1] if rest.endswith("]") else rest[1:]
            return [unquote(x) for x in split_top_level(inner, ",") if x.strip()]
        if rest:
            return [unquote(rest)]
        paths = []
        for nxt in fm[idx + 1:]:
            item = re.match(r"^\s*-\s*(.+?)\s*$", nxt)
            if item:
                paths.append(unquote(item.group(1)))
            elif nxt.strip() == "" or nxt.lstrip().startswith("#"):
                continue
            else:
                break
        return paths
    return None


def body_after_frontmatter(text):
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return "\n".join(lines[i + 1:])
    return text


# ---------------------------------------------------------------------------
# Glob matching (Claude Code `paths` semantics, leaning toward "matches" when unsure)


def expand_braces(pattern):
    depth, start = 0, None
    for i, c in enumerate(pattern):
        if c == "{":
            if depth == 0:
                start = i
            depth += 1
        elif c == "}" and depth > 0:
            depth -= 1
            if depth == 0:
                options = split_top_level(pattern[start + 1:i], ",")
                if len(options) > 1:
                    out = []
                    for opt in options:
                        out.extend(expand_braces(pattern[:start] + opt + pattern[i + 1:]))
                    return out
    return [pattern]


def glob_to_regex(pattern):
    out, i, n = [], 0, len(pattern)
    while i < n:
        c = pattern[i]
        if c == "*":
            if pattern.startswith("**", i):
                j = i + 2
                at_segment_start = i == 0 or pattern[i - 1] == "/"
                if at_segment_start and j < n and pattern[j] == "/":
                    out.append("(?:[^/]*/)*")  # zero or more directories
                    i = j + 1
                    continue
                if at_segment_start and j == n:
                    out.append(".*")
                    i = j
                    continue
                out.append("[^/]*")
                i = j
                continue
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        elif c == "[":
            j = pattern.find("]", i + 1)
            if j == -1:
                out.append(re.escape(c))
                i += 1
            else:
                body = pattern[i + 1:j]
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append("[" + body.replace("\\", "\\\\") + "]")
                i = j + 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("^" + "".join(out) + "$")


class Glob:
    def __init__(self, pattern):
        p = pattern.strip()
        if p.startswith("./"):
            p = p[2:]
        self.pattern = pattern
        self.regexes = [glob_to_regex(x) for x in expand_braces(p)]
        self.basename_too = "/" not in p

    def matches(self, relpath):
        base = relpath.rsplit("/", 1)[-1]
        for r in self.regexes:
            if r.match(relpath) or (self.basename_too and r.match(base)):
                return True
        return False


def list_files(root):
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        keep = []
        for d in dirnames:
            rel = d if rel_dir == "." else os.path.join(rel_dir, d).replace(os.sep, "/")
            if d in SKIP_DIRS or rel in SKIP_REL_DIRS:
                continue
            keep.append(d)
        dirnames[:] = sorted(keep)
        for name in sorted(filenames):
            rel = name if rel_dir == "." else os.path.join(rel_dir, name)
            files.append(rel.replace(os.sep, "/"))
    return files


# ---------------------------------------------------------------------------
# Harness model


class Harness:
    def __init__(self, root, docs_dir=None, profile="auto", reference_doc=None):
        self.root = os.path.realpath(root)
        self.docs_dir = docs_dir or self._detect_docs_dir()
        self.claude_md = os.path.join(self.root, "CLAUDE.md")
        self.rules_dir = os.path.join(self.root, ".claude", "rules")
        self._files = None
        self.freshness_threshold = FRESHNESS_THRESHOLD
        self.profile = PROFILES[profile] if profile in PROFILES else self._detect_profile()
        # The path registry and W1 read this doc. A repo migrated from project-harness may keep
        # arch-reference.md in the code-map role.
        if reference_doc:
            self.reference_doc = reference_doc
        else:
            self.reference_doc = os.path.join(self.docs_dir, self.profile.reference_doc).replace(os.sep, "/")
            legacy = os.path.join(self.docs_dir, "arch-reference.md").replace(os.sep, "/")
            if (self.profile.name == "experiment" and not os.path.isfile(os.path.join(self.root, self.reference_doc))
                    and os.path.isfile(os.path.join(self.root, legacy))):
                self.reference_doc = legacy

    def _detect_profile(self):
        docs = os.path.join(self.root, self.docs_dir)
        if (os.path.isfile(os.path.join(self.root, LOG_REL))
                or os.path.isfile(os.path.join(docs, "code-map.md"))
                or os.path.isfile(os.path.join(docs, "task-spec.md"))):
            return PROFILES["experiment"]
        return PROFILES["project"]

    @property
    def reference_name(self):
        return self.reference_doc.rsplit("/", 1)[-1]

    def _detect_docs_dir(self):
        if os.path.isdir(os.path.join(self.root, "architecture_docs")):
            return "architecture_docs"
        docs = os.path.join(self.root, "docs")
        if os.path.isdir(docs) and any(
            n.startswith("arch-") and n.endswith(".md") for n in os.listdir(docs)
        ):
            return "docs"
        return "architecture_docs"

    def rel(self, path):
        return os.path.relpath(path, self.root).replace(os.sep, "/")

    def files(self):
        if self._files is None:
            self._files = list_files(self.root)
        return self._files

    def arch_docs(self):
        """Docs that need a routing row and fall under the doc budget: arch-*.md (project profile),
        or every top-level doc in the docs folder (experiment profile; subfolders like sources/ are
        source material, not routed docs)."""
        d = os.path.join(self.root, self.docs_dir)
        if not os.path.isdir(d):
            return []
        every = self.profile.routed_docs == "all"
        return [
            os.path.join(d, n)
            for n in sorted(os.listdir(d))
            if (every or n.startswith("arch-")) and n.endswith(".md") and os.path.isfile(os.path.join(d, n))
        ]

    def record_files(self):
        """Experiment records the X checks read: LOG, REJECTED, FINDINGS and top-level EXP files."""
        if not self.profile.records:
            return []
        out = [os.path.join(self.root, r) for r in (LOG_REL, REJECTED_REL, FINDINGS_REL)]
        exp_dir = os.path.join(self.root, "experiments")
        if os.path.isdir(exp_dir):
            out.extend(os.path.join(exp_dir, n) for n in sorted(os.listdir(exp_dir))
                       if n.startswith("EXP-") and n.endswith(".md"))
        return [p for p in out if os.path.isfile(p)]

    def rule_files(self):
        out = []
        if not os.path.isdir(self.rules_dir):
            return out
        for dirpath, dirnames, filenames in os.walk(self.rules_dir):
            dirnames.sort()
            for n in sorted(filenames):
                if n.endswith(".md"):
                    out.append(os.path.join(dirpath, n))
        return out

    def resolve_doc(self, token):
        """Resolve a path as written in a doc: relative to the root, or to the docs folder."""
        token = token.strip()
        if token.startswith("./"):
            token = token[2:]
        for base in (self.root, os.path.join(self.root, self.docs_dir)):
            candidate = os.path.normpath(os.path.join(base, token))
            if os.path.exists(candidate):
                return candidate
        return None

    def placeholder_matches(self, token):
        """True if a path like `roadmap/PHASE_N.md` names a pattern that some real file fits."""
        head, _, base = token.rpartition("/")
        if not PLACEHOLDER.search(base):
            return False
        pieces = PLACEHOLDER.split(base)
        rx = re.compile("^" + "[^/]+".join(re.escape(p) for p in pieces) + "$")
        for d in (os.path.join(self.root, head), os.path.join(self.root, self.docs_dir, head)):
            if os.path.isdir(d) and any(rx.match(n) for n in os.listdir(d)):
                return True
        return False

    def harness_docs(self):
        """Every file the harness owns: CLAUDE.md, the docs folder, rule files, and the optional
        Design.md and security doc. The roadmap is left out: phase files describe code to come."""
        paths = []
        if os.path.isfile(self.claude_md):
            paths.append(self.claude_md)
        docs = os.path.join(self.root, self.docs_dir)
        for base in (docs, self.rules_dir):
            if os.path.isdir(base):
                for dirpath, dirnames, filenames in os.walk(base):
                    dirnames.sort()
                    paths.extend(os.path.join(dirpath, n) for n in sorted(filenames) if n.endswith(".md"))
        for optional in ("Design.md", os.path.join("security_check", "SECURITY.md")):
            p = os.path.join(self.root, optional)
            if os.path.isfile(p):
                paths.append(p)
        return paths

    def git_paths(self):
        """Every path ever committed in this repo (any branch), or None without git."""
        if not hasattr(self, "_git_paths"):
            self._git_paths = None
            try:
                out = subprocess.run(
                    ["git", "-C", self.root, "log", "--all", "--pretty=format:", "--name-only"],
                    capture_output=True, text=True, timeout=20,
                )
                if out.returncode == 0:
                    self._git_paths = {l.strip() for l in out.stdout.splitlines() if l.strip()}
            except (OSError, subprocess.SubprocessError):
                pass
        return self._git_paths

    def _git(self, args, stdin=None):
        try:
            out = subprocess.run(["git", "-C", self.root] + args, input=stdin,
                                 capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return None
        return out

    def git_ignored(self, paths):
        """Which of these repo-relative paths .gitignore covers (they needn't exist)."""
        if not paths:
            return set()
        out = self._git(["check-ignore", "--stdin"], stdin="\n".join(paths) + "\n")
        if out is None or out.returncode not in (0, 1):
            return set()
        return {l.strip() for l in out.stdout.splitlines() if l.strip()}

    def git_last_commit(self, rel):
        out = self._git(["log", "-1", "--format=%H", "--", rel])
        return out.stdout.strip() if out is not None and out.returncode == 0 else ""

    def git_commits_since(self, sha):
        """File lists of the commits after `sha` on HEAD, one list per commit."""
        cache = self.__dict__.setdefault("_commits_since", {})
        if sha not in cache:
            out = self._git(["log", "--format=%x00", "--name-only", sha + "..HEAD"])
            commits = []
            if out is not None and out.returncode == 0:
                for chunk in out.stdout.split("\x00")[1:]:
                    commits.append([l.strip() for l in chunk.splitlines() if l.strip()])
            cache[sha] = commits
        return cache[sha]

    def is_harness_rel(self, rel):
        """Harness files don't count as code changes for W2 (nor experiment records, in the experiment
        profile: a rule on `experiments/**` would otherwise count every logged result)."""
        return (rel in ("CLAUDE.md", "Design.md", "security_check/SECURITY.md")
                or rel.startswith((".claude/", "roadmap/", self.docs_dir.rstrip("/") + "/"))
                or (self.profile.records and rel.startswith("experiments/")))

    def is_harness_doc(self, path):
        rel = self.rel(path)
        if rel in ("CLAUDE.md", "Design.md", "security_check/SECURITY.md"):
            return True
        if not rel.endswith(".md"):
            return False
        return rel.startswith(self.docs_dir.rstrip("/") + "/") or rel.startswith(".claude/rules/")

    def harness_fingerprint(self):
        """What stop mode compares between turns: the content of every harness doc and record, plus
        the project's file list (paths only, the same walk E4 and E6 use). A deleted or renamed
        source file can break a rule glob (E4) or a path a doc names (E6) without any doc changing;
        a source file's content can't, so content edits alone don't trigger a re-check."""
        h = hashlib.sha256()
        h.update(HARNESS_LINT_VERSION.encode())
        h.update(self.docs_dir.encode())
        for p in self.harness_docs() + self.record_files():
            h.update(self.rel(p).encode())
            with open(p, "rb") as f:
                h.update(hashlib.sha256(f.read()).digest())
        h.update(b"\x00files\x00")
        for rel in self.files():
            h.update(rel.encode() + b"\x00")
        return h.hexdigest()


# ---------------------------------------------------------------------------
# Routing table and Deferred Components


def looks_like_path(token):
    t = token.strip()
    if not t or " " in t or t.startswith(("http://", "https://", "#", "<")):
        return False
    if any(ch in t for ch in "*?{}[]"):
        return False
    return "/" in t or re.search(r"\.[A-Za-z0-9]{1,6}$", t) is not None


def clean_path_token(token):
    t = token.strip()
    t = re.sub(r"#.*$", "", t)
    t = re.sub(r":\d+(-\d+)?$", "", t)
    return t


def split_row(line):
    """Cells of a markdown table row; `\\|` stays inside its cell."""
    return split_record_row(line)


def routing_rows(lines):
    """Yield (line_number, target_cell) for every row of every routing table."""
    i, n = 0, len(lines)
    while i < n:
        line = lines[i].strip()
        if line.startswith("|"):
            header = [re.sub(r"[*_`]", "", c).strip().lower() for c in split_row(line)]
            is_routing = bool(header) and (
                header[0].startswith("when") and any(c in ("read", "doc", "docs", "see") for c in header[1:])
            )
            if is_routing:
                target_idx = next(
                    (k for k, c in enumerate(header) if k > 0 and c in ("read", "doc", "docs", "see")),
                    len(header) - 1,
                )
                j = i + 1
                while j < n and lines[j].strip().startswith("|"):
                    cells = split_row(lines[j])
                    if not all(re.fullmatch(r":?-{2,}:?", c or "") or c == "" for c in cells):
                        if target_idx < len(cells):
                            yield j + 1, cells[target_idx]
                    j += 1
                i = j
                continue
        i += 1


def cell_paths(cell):
    """Paths a routing cell points at, as (path, in_parentheses) pairs. A parenthetical note, like
    "(procedure: experiment-harness skill, `protocols.md`)", may name a file outside the repo: it
    still counts as routing when it exists, but a missing one isn't an E2 error."""
    links = re.findall(r"\]\(([^)\s]+)\)", cell)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", cell)
    outside = text
    while True:
        stripped = re.sub(r"\([^()]*\)", "", outside)
        if stripped == outside:
            break
        outside = stripped
    main = links + backticked(outside)
    pairs = [(t, False) for t in main]
    remaining = list(main)
    for t in backticked(text):
        if t in remaining:
            remaining.remove(t)
        else:
            pairs.append((t, True))
    return [(clean_path_token(t), p) for t, p in pairs if looks_like_path(clean_path_token(t))]


def deferred_names(lines):
    """Backticked names under any 'Deferred Components' heading."""
    names = set()
    i, n = 0, len(lines)
    while i < n:
        m = re.match(r"^(#+)\s*.*deferred components", lines[i], re.IGNORECASE)
        if m:
            level = len(m.group(1))
            j = i + 1
            while j < n:
                h = re.match(r"^(#+)\s", lines[j])
                if h and len(h.group(1)) <= level:
                    break
                for t in backticked(lines[j]):
                    t = clean_path_token(t)
                    names.add(t)
                    names.add(t.rsplit("/", 1)[-1])
                j += 1
            i = j
            continue
        i += 1
    return names


# ---------------------------------------------------------------------------
# Invariant blocks


def invariant_block(text):
    """Return (lines, error). (None, None) when the file has no markers."""
    lines = blank_fenced_code(text)
    starts = [i for i, l in enumerate(lines) if l.strip() == MARK_START]
    ends = [i for i, l in enumerate(lines) if l.strip() == MARK_END]
    if not starts and not ends:
        return None, None
    if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
        return None, "invariant markers are malformed (need exactly one start before one end)"
    return lines[starts[0] + 1:ends[0]], None


def normalize_invariants(lines):
    out = []
    for line in lines:
        s = " ".join(line.split())
        if not s:
            continue
        s = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", s)
        out.append(s)
    return sorted(out)


def say(h, text):
    """Fill a message template's {key} placeholders with the profile's terms, then {ref} and {docs}.
    Other braces (format's {} or a glob's {a,b}) are left alone."""
    terms = h.profile.terms
    text = re.sub(r"\{(\w+)\}", lambda m: terms.get(m.group(1), m.group(0)), text)
    extra = {"ref": h.reference_name, "docs": h.docs_dir}
    return re.sub(r"\{(\w+)\}", lambda m: extra.get(m.group(1), m.group(0)), text)


def rule_pointer(text, h=None):
    """The doc a rule guards: the last backticked arch-*.md in its body (project profile), or the
    last backticked doc in the docs folder, as `docs/<name>.md` or a bare `<name>.md` that exists
    there (experiment profile: rules guard eval-protocol.md, task-spec.md, code-map.md too)."""
    body = body_after_frontmatter(text)
    if h is None or h.profile.pointer == "arch":
        tokens = [t for t in backticked(body) if re.search(r"(^|/)arch-[\w.-]+\.md$", t.strip())]
        return tokens[-1].strip() if tokens else None
    prefix = h.docs_dir.rstrip("/") + "/"
    tokens = []
    for t in backticked(body):
        t = t.strip()
        if t.startswith("./"):
            t = t[2:]
        if not re.search(r"^[\w./-]+\.md$", t) or PLACEHOLDER.search(t):
            continue
        if t.startswith(prefix) and "/" not in t[len(prefix):]:
            tokens.append(t)
        elif "/" not in t and os.path.isfile(os.path.join(h.root, h.docs_dir, t)):
            tokens.append(t)
    return tokens[-1] if tokens else None


# ---------------------------------------------------------------------------
# Checks


def check_e1(h, findings):
    paired_docs = set()
    for rule in h.rule_files():
        text = read_text(rule)
        block, err = invariant_block(text)
        if err:
            findings.append(Finding("E1", "error", h.rel(rule), err))
            continue
        if block is None:
            continue  # unmarked rule (e.g. standard rules): not compared
        pointer = rule_pointer(text, h)
        if not pointer:
            findings.append(Finding("E1", "error", h.rel(rule),
                                    say(h, "has invariant markers but no pointer to {pointer_target}")))
            continue
        doc = h.resolve_doc(pointer)
        if not doc:
            findings.append(Finding("E1", "error", h.rel(rule),
                                    "points at `{}`, which does not exist".format(pointer)))
            continue
        paired_docs.add(os.path.normpath(doc))
        doc_block, doc_err = invariant_block(read_text(doc))
        if doc_err:
            findings.append(Finding("E1", "error", h.rel(doc), doc_err))
            continue
        if doc_block is None:
            findings.append(Finding("E1", "error", h.rel(rule),
                                    "has invariant markers but `{}` has none".format(h.rel(doc)),
                                    related=[h.rel(rule), h.rel(doc)]))
            continue
        a, b = normalize_invariants(block), normalize_invariants(doc_block)
        if a != b:
            only_rule = [x for x in a if x not in b]
            only_doc = [x for x in b if x not in a]
            parts = []
            if only_rule:
                parts.append("only in rule: " + "; ".join(only_rule[:5]))
            if only_doc:
                parts.append("only in {}: ".format(h.rel(doc)) + "; ".join(only_doc[:5]))
            if not parts:
                parts.append("same lines, different counts")
            findings.append(Finding("E1", "error", h.rel(rule),
                                    say(h, "invariants differ from {its_doc}. ") + " | ".join(parts),
                                    related=[h.rel(rule), h.rel(doc)]))
    for doc in h.arch_docs():
        block, err = invariant_block(read_text(doc))
        if err:
            findings.append(Finding("E1", "error", h.rel(doc), err))
        elif block is not None and os.path.normpath(doc) not in paired_docs:
            findings.append(Finding("E1", "warning", h.rel(doc),
                                    "has invariant markers but no marked rule file points at it"))


def check_e2_e3(h, findings, claude_lines, deferred):
    rows = list(routing_rows(claude_lines))
    if not rows:
        findings.append(Finding("E2", "error", "CLAUDE.md",
                                "no routing table found (a table whose header starts 'When working on | Read')"))
    routed = set()
    for lineno, cell in rows:
        for token, in_parens in cell_paths(cell):
            resolved = h.resolve_doc(token)
            if resolved:
                routed.add(os.path.normpath(resolved))
            elif in_parens:
                continue
            elif token in deferred or token.rsplit("/", 1)[-1] in deferred:
                continue
            elif h.placeholder_matches(token):
                continue
            else:
                findings.append(Finding("E2", "error", "CLAUDE.md:{}".format(lineno),
                                        "routing row points at `{}`, which does not exist".format(token)))
    if rows:
        for doc in h.arch_docs():
            if os.path.normpath(doc) not in routed:
                findings.append(Finding("E3", "error", h.rel(doc), "has no routing table row in CLAUDE.md",
                                        related=[h.rel(doc), "CLAUDE.md"]))


# ---------------------------------------------------------------------------
# Path registry: tables with a Path (or, experiment profile, Where) column and a Status column in the
# reference doc: the File Map in arch-reference.md, or Directory Map and Artifacts in code-map.md


class RegistryRow:
    def __init__(self, pattern, status, phase, lineno, exp=None):
        p = pattern.strip()
        if p.startswith("./"):
            p = p[2:]
        self.pattern = p
        # Placeholders stand for any name: `results/<EXP>/<seed>/` and `probeNNN/` match as globs.
        p = NUMBER_PLACEHOLDER.sub("*", PLACEHOLDER.sub("*", p))
        self.status = status  # built | planned | generated | external
        self.phase = phase  # int for "planned (Phase N)", else None
        self.exp = exp  # EXP id for "planned (EXP-NNN)" (experiment profile), else None
        self.lineno = lineno
        self.folder = p.endswith("/")
        self.core = p.rstrip("/")
        self.is_glob = any(c in self.core for c in "*?[{")
        self.glob = Glob(self.core) if self.is_glob else None
        self.last_glob = Glob(self.core.rsplit("/", 1)[-1]) if self.is_glob else None
        if self.is_glob:
            self.prefix = glob_fixed_prefix(self.core)[0]
        elif self.folder:
            self.prefix = self.core + "/"
        else:
            self.prefix = ""  # a single file covers no folder

    def matches(self, path):
        path = path.rstrip("/")
        if self.is_glob:
            # A bare name (`games.csv`) can only be compared on its last segment: a file glob
            # (`data/*.csv`) can claim it, a folder row (`results/<EXP>/`) can't.
            if self.glob.matches(path) or ("/" not in path and not self.folder and self.last_glob.matches(path)):
                return True
            if self.folder:
                # A folder glob (`results/*/*/`) covers what's inside it too.
                parts = path.split("/")
                return any(self.glob.matches("/".join(parts[:k])) for k in range(1, len(parts)))
            return False
        if self.folder:
            return path == self.core or path.startswith(self.core + "/")
        return path == self.core or self.core.endswith("/" + path)

    def specificity(self):
        return (0 if (self.is_glob or self.folder) else 1, len(self.core))


class Registry:
    def __init__(self, rows, problems, rel):
        self.rows = rows
        self.problems = problems  # (lineno, status text) for rows with an unknown status
        self.rel = rel

    def lookup(self, path):
        hits = [r for r in self.rows if r.matches(path)]
        return max(hits, key=RegistryRow.specificity) if hits else None

    def planned_rows(self):
        return [r for r in self.rows if r.status == "planned"]


def glob_fixed_prefix(pattern):
    """(folder prefix before the first wildcard, is_literal). `lib/engine/**` -> ('lib/engine/', False)."""
    p = pattern.strip()
    if p.startswith("./"):
        p = p[2:]
    cuts = [p.find(c) for c in "*?[{" if c in p]
    if not cuts:
        return p, True
    fixed = p[:min(cuts)]
    return fixed[:fixed.rfind("/") + 1], False


def load_registry(h):
    """The registry, or None when the reference doc (arch-reference.md, or code-map.md in the
    experiment profile) has no table with Path and Status columns. In the experiment profile the path
    column may also be headed Where (code-map.md's Artifacts table: What | Where | ... | Status)."""
    ref = os.path.join(h.root, h.reference_doc)
    if not os.path.isfile(ref):
        return None
    lines = blank_fenced_code(read_text(ref))
    rows, problems, found = [], [], False
    i, n = 0, len(lines)
    while i < n:
        if lines[i].strip().startswith("|"):
            header = [re.sub(r"[*_`]", "", c).strip().lower() for c in split_row(lines[i])]
            path_col = next((c for c in h.profile.registry_path_headers if c in header), None)
            if path_col and "status" in header:
                found = True
                pi, si = header.index(path_col), header.index("status")
                j = i + 1
                while j < n and lines[j].strip().startswith("|"):
                    cells = split_row(lines[j])
                    is_rule = all(re.fullmatch(r":?-{2,}:?", c or "") or c == "" for c in cells)
                    if not is_rule and max(pi, si) < len(cells):
                        status_text = re.sub(r"[*_`]", "", cells[si]).strip()
                        m = REGISTRY_STATUS.match(status_text)
                        tokens = backticked(cells[pi]) or ([cells[pi].strip()] if cells[pi].strip() else [])
                        if not m:
                            problems.append((j + 1, status_text))
                        else:
                            exp = re.search(r"\bEXP-(\d{3}[a-z0-9-]*)", status_text)
                            for t in tokens:
                                rows.append(RegistryRow(t, m.group(1).lower(),
                                                        int(m.group(2)) if m.group(2) else None, j + 1,
                                                        exp.group(1) if exp else None))
                    j += 1
                i = j
                continue
        i += 1
    return Registry(rows, problems, h.rel(ref)) if found else None


def done_phases(h, claude_text):
    """Phase numbers that CLAUDE.md or roadmap/README.md mark done. Lenient: only feeds a warning."""
    sources = [claude_text]
    readme = os.path.join(h.root, "roadmap", "README.md")
    if os.path.isfile(readme):
        sources.append(read_text(readme))
    done = set()
    for text in sources:
        for line in text.splitlines():
            m = re.search(r"\bphase\s*(\d+)\b", line, re.IGNORECASE)
            if (m and PHASE_DONE.search(line)
                    and not re.search(r"\b(not|in progress|planned|todo|pending|next)\b", line, re.IGNORECASE)):
                done.add(int(m.group(1)))
    return done


def rule_planned_by_registry(patterns, registry):
    """True when every glob of a rule falls under a `planned` row: its code is for a later phase."""
    planned = registry.planned_rows() if registry else []
    if not planned:
        return False
    for p in patterns:
        prefix, literal = glob_fixed_prefix(p)
        if literal:
            if not any(r.matches(prefix) for r in planned):
                return False
        elif not prefix or not any(r.prefix and prefix.startswith(r.prefix) for r in planned):
            return False
    return True


def check_registry(h, findings, registry):
    """Rows the registry itself gets wrong: an unknown status, or `planned` code that now exists."""
    if not registry:
        return
    for lineno, text in registry.problems:
        findings.append(Finding("E6", "warning", "{}:{}".format(registry.rel, lineno),
                                say(h, "unknown status `{}`; use {statuses}").format(text),
                                related=[registry.rel]))
    files = None
    for row in registry.planned_rows():
        if row.is_glob:
            if files is None:
                files = h.files()
            exists = any(row.glob.matches(f) for f in files)
        elif row.folder:
            d = os.path.join(h.root, row.core)
            exists = os.path.isdir(d) and any(files_under(d))
        else:
            exists = os.path.exists(os.path.join(h.root, row.core))
        if exists:
            findings.append(Finding("E6", "warning", "{}:{}".format(registry.rel, row.lineno),
                                    "`{}` is marked planned but exists now: mark it built".format(row.pattern),
                                    related=[registry.rel]))


def files_under(d):
    for _, _, filenames in os.walk(d):
        for _ in filenames:
            yield True
            return


# ---------------------------------------------------------------------------
# Checks: E4 and E6


def check_e4(h, findings, claude_text, registry):
    if PENDING_REALITY_CHECK.search(claude_text):
        return  # globs are still predictions until the Reality Check runs
    files = None
    for rule in h.rule_files():
        text = read_text(rule)
        paths = parse_rule_paths(text)
        if not paths:
            continue  # unscoped rule: loads at launch, nothing to match
        if files is None:
            files = h.files()
        globs = [Glob(p) for p in paths]
        hits = [any(g.matches(f) for f in files) for g in globs]
        legacy_marker = any(l.strip() == MARK_PLANNED for l in blank_fenced_code(text))
        if legacy_marker or rule_planned_by_registry(paths, registry):
            if any(hits):
                how = ("remove `{}`".format(MARK_PLANNED) if legacy_marker
                       else "flip its rows in {} to built".format(registry.rel))
                findings.append(Finding("E4", "warning", h.rel(rule),
                                        "marked planned but its paths now match files: {}".format(how)))
            continue
        if not any(hits):
            findings.append(Finding("E4", "error", h.rel(rule),
                                    "no `paths` pattern matches any file, so this rule never loads: "
                                    + ", ".join("`{}`".format(g.pattern) for g in globs)
                                    + say(h, ". If {later} builds this code, mark its folder `{planned}` in the "
                                             "{registry} of {ref}")))
        else:
            for g, hit in zip(globs, hits):
                if not hit:
                    findings.append(Finding("E4", "warning", h.rel(rule),
                                            "pattern `{}` matches no file".format(g.pattern)))


def check_e5(h, findings, severity, claude_text):
    budget = h.profile.claude_budget
    if count_lines(claude_text) > budget:
        findings.append(Finding("E5", severity, "CLAUDE.md", "{} lines, budget {}".format(
            count_lines(claude_text), budget)))
    for rule in h.rule_files():
        n = count_lines(read_text(rule))
        if n > RULE_BUDGET:
            findings.append(Finding("E5", severity, h.rel(rule), "{} lines, budget {}".format(n, RULE_BUDGET)))
    for doc in h.arch_docs():
        n = count_lines(read_text(doc))
        if n > h.profile.doc_budget:
            findings.append(Finding("E5", severity, h.rel(doc), "{} lines, budget {}".format(
                n, h.profile.doc_budget)))
    # Experiment records (top-level only: files moved to experiments/archive/ are exempt).
    for path in h.record_files():
        rel = h.rel(path)
        for rx, limit, cap in h.profile.record_budgets:
            if rx.match(rel):
                n = count_lines(read_text(path))
                if n > limit:
                    findings.append(Finding("E5", cap or severity, rel, "{} lines, budget {}".format(n, limit)))


def e6_candidate(token):
    """Return (path, has_extension) if a backticked token is clearly a file path, else None."""
    t = clean_path_token(token).split("::", 1)[0]  # `tests/x.py::test_name` names a file
    if t.startswith("./"):
        t = t[2:]
    if not t or t.startswith(("http:", "https:", "~", "/", "-", "#", "<", "$")):
        return None  # URLs and paths outside the repo (`~/`, `/`) are never checked
    if any(c in t for c in " \t*?{}[]()<>=,;|\"'@!`\\$\u2026"):
        return None  # also `$TAG` shell variables and `…` elisions: placeholders, not paths
    trimmed = t.rstrip("/")
    base = trimmed.rsplit("/", 1)[-1]
    if not base or PLACEHOLDER.search(base) or NUMBER_PLACEHOLDER.search(trimmed):
        return None
    ext = base.rsplit(".", 1)[-1].lower() if "." in base[1:] else ""
    has_ext = ext in PATH_EXTENSIONS
    if has_ext and "/" not in trimmed and LIBRARY_DOT_JS.match(base):
        return None  # `Next.js`, `Node.js`: libraries, not files
    if not has_ext and "/" not in trimmed:
        return None  # `invoice.status`, `CLAUDE_HASH_SECRET`: code, not a path
    return t, has_ext


def check_e6(h, findings, claude_text, deferred, registry, done):
    """Backticked paths in harness docs, in this order (first match wins):
    exists -> pass; registry planned/generated/external -> pass (planned for a finished phase ->
    warning); registry built -> error; gitignored -> pass; once committed -> error (history words ->
    warning); otherwise warning."""
    check_registry(h, findings, registry)
    if PENDING_REALITY_CHECK.search(claude_text):
        return  # everything still describes the plan until the Reality Check runs
    files = None
    unresolved = []
    for doc in h.harness_docs():
        text = read_text(doc)
        if STATUS_PLANNED.search("\n".join(text.splitlines()[:40])):
            continue  # legacy doc-level marker, still honored
        doc_dir = os.path.dirname(doc)
        bases = (h.root, os.path.join(h.root, h.docs_dir), doc_dir)
        seen = set()
        lines = blank_fenced_code(text)
        # Routing rows in CLAUDE.md belong to E2, which knows about placeholders and parentheses.
        routing_lines = {n for n, _ in routing_rows(lines)} if doc == h.claude_md else set()
        for lineno, line in enumerate(lines, 1):
            if MARK_IGNORE in line or lineno in routing_lines:
                continue
            for token in backticked(line):
                candidate = e6_candidate(token)
                if not candidate:
                    continue
                path, has_ext = candidate
                trimmed = path.rstrip("/")
                if trimmed in seen:
                    continue
                seen.add(trimmed)
                if trimmed in OPTIONAL_CONVENTIONAL or trimmed in deferred or trimmed.rsplit("/", 1)[-1] in deferred:
                    continue
                row = registry.lookup(trimmed) if registry else None
                if not has_ext and not row:
                    # A slash path with no file extension is only a path if its first folder exists
                    # (`src/api/`) or the registry lists it; otherwise it's prose like `TCP/IP`.
                    first = trimmed.split("/")[0]
                    if not any(os.path.isdir(os.path.join(b, first)) for b in bases):
                        continue
                if any(os.path.exists(os.path.normpath(os.path.join(b, trimmed))) for b in bases):
                    continue
                if files is None:
                    files = h.files()
                # Partial paths count when they end a real path (`api/route.ts` for app/api/route.ts).
                suffix = "/" + trimmed
                if any(f == trimmed or f.endswith(suffix) or f.startswith(trimmed + "/") or (suffix + "/") in f
                       for f in files):
                    continue
                where = "{}:{}".format(h.rel(doc), lineno)
                if row and row.status == "built" and not row.is_glob:
                    findings.append(Finding(
                        "E6", "error", where,
                        "`{}` is missing, but {} line {} lists it as built: update the doc or the "
                        "row".format(path, registry.rel, row.lineno),
                        related=[h.rel(doc), registry.rel]))
                    continue
                if row and row.status == "built":
                    pass  # a built pattern row (`archive/<company>/<release>/`) names a family: a
                    # missing instance isn't proof of a stale reference, so fall through to git
                elif row:
                    if row.status == "planned" and row.phase in done:
                        findings.append(Finding(
                            "E6", "warning", where,
                            "`{}` was planned for Phase {}, which is marked done, and still doesn't "
                            "exist".format(path, row.phase),
                            related=[h.rel(doc), registry.rel]))
                    elif row.status == "planned" and row.exp and row.exp in finished_exps(h):
                        findings.append(Finding(
                            "E6", "warning", where,
                            "`{}` was planned for EXP-{}, which has a verdict, and still doesn't "
                            "exist".format(path, row.exp),
                            related=[h.rel(doc), registry.rel]))
                    continue  # planned / generated / external: no existence check
                unresolved.append((doc, where, line, path, trimmed, suffix))
    ignored = h.git_ignored([u[4] for u in unresolved])
    history = h.git_paths() if unresolved else None
    for doc, where, line, path, trimmed, suffix in unresolved:
        if trimmed in ignored:
            continue  # generated: gitignored output is expected to be absent
        was_real = history is not None and (
            trimmed in history
            or any(p.endswith(suffix) or p.startswith(trimmed + "/") or (suffix + "/") in p for p in history)
        )
        if was_real and HISTORICAL_MENTION.search(line):
            findings.append(Finding(
                "E6", "warning", where,
                "`{}` is gone, but the line reads as history; mark it `{}` if that's "
                "intended".format(path, MARK_IGNORE),
                related=[h.rel(doc)]))
        elif was_real:
            findings.append(Finding(
                "E6", "error", where,
                "`{}` existed in git history but is gone now: update or remove the reference".format(path),
                related=[h.rel(doc)]))
        elif registry:
            findings.append(Finding(
                "E6", "warning", where,
                say(h, "`{}` does not exist and isn't in the {} {registry_tables}: add a row ({row_statuses}), "
                    "or mark the line `{}`").format(path, registry.rel, MARK_IGNORE),
                related=[h.rel(doc)]))
        else:
            findings.append(Finding(
                "E6", "warning", where,
                say(h, "`{}` does not exist and was never committed (planned, generated, or outside the "
                    "repo?). Add a Status column to the {ref} {registry_tables} to register it, or mark "
                    "the line `{}`").format(path, MARK_IGNORE),
                related=[h.rel(doc)]))


# ---------------------------------------------------------------------------
# Experiment records (experiment profile): verdict parsing, X1, X2
#
# Records are history: these checks never edit them, and they error only where both sides are read
# with certainty. Anything they can't parse is counted (see `report`), never an error.

TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")
VERDICT_WORD = re.compile(r"^[A-Za-z][A-Za-z-]*")
EXP_FILE = re.compile(r"^EXP-(\d{3}[a-z0-9-]*)\.md$")


def split_record_row(line):
    """Cells of a markdown table row. `\\|` is a literal pipe inside a cell."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", s)]


def md_tables(lines):
    """Yield (lowercased header cells, [(lineno, cells, raw line)]) for every table that has a
    separator row under its header."""
    i, n = 0, len(lines)
    while i < n - 1:
        if lines[i].lstrip().startswith("|") and TABLE_SEPARATOR.match(lines[i + 1]):
            header = [re.sub(r"[*_`]", "", c).strip().lower() for c in split_record_row(lines[i])]
            rows, j = [], i + 2
            while j < n and lines[j].lstrip().startswith("|"):
                rows.append((j + 1, split_record_row(lines[j]), lines[j]))
                j += 1
            yield header, rows
            i = j
            continue
        i += 1


def section_lines(lines, heading_rx):
    """Lines under the first heading matching heading_rx, up to the next heading of the same or a
    higher level."""
    for i, line in enumerate(lines):
        m = re.match(r"^(#+)\s*(.*)$", line.strip())
        if m and re.search(heading_rx, m.group(2), re.IGNORECASE):
            level, out = len(m.group(1)), []
            for nxt in lines[i + 1:]:
                h2 = re.match(r"^(#+)\s", nxt.strip())
                if h2 and len(h2.group(1)) <= level:
                    break
                out.append(nxt)
            return out
    return None


def canonical_word(word):
    word = VERDICT_ALIASES.get(word, word)
    return word if word in CANONICAL_VERDICTS else None


def verdict_vocabulary(h):
    """A project's own verdict words, from a table under a "Verdict vocabulary" heading in
    arch-harness.md: | Word | Means | with KEEP | ADOPT, NO | REJECT, STAGED | -. Case-sensitive.
    Words mapped to `-` (progress words like STAGED or DONE) stay unparsed."""
    path = os.path.join(h.root, h.docs_dir, "arch-harness.md")
    if not os.path.isfile(path):
        return {}
    section = section_lines(blank_fenced_code(read_text(path)), r"^verdict vocabulary")
    vocab = {}
    for header, rows in md_tables(section or []):
        if len(header) < 2:
            continue
        for _, cells, _ in rows:
            if len(cells) < 2:
                continue
            target = VERDICT_WORD.match(re.sub(r"[*_`~]", "", cells[1]).strip())
            value = canonical_word(target.group(0)) if target else None
            for word in re.split(r"[,/]", re.sub(r"[*_`~]", "", cells[0])):
                word = word.strip()
                if word and word not in CANONICAL_VERDICTS:
                    vocab[word] = value
        break
    return vocab


def parse_verdict(text, vocab):
    """The canonical verdict a LOG cell or an EXP Verdict line starts with, or None when it can't be
    read with certainty. Only the first word counts: "Hypothesis REJECTED in part" is unparsed on
    purpose (a partial reject isn't a REJECT)."""
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text).strip()
    t = re.sub(r"^(?:[-*+>]\s+)+", "", t)  # list item or quote
    if t.startswith("~~"):
        return None  # struck out
    t = re.sub(r"[*_`]", "", t).strip()
    t = re.sub(r"^verdict\s*:\s*", "", t, flags=re.IGNORECASE)
    if re.match(r"^[A-Z]+\s*\|", t):
        return None  # unfilled template options: "ADOPT | REJECT | ..."
    m = VERDICT_WORD.match(t)
    if not m:
        return None
    word = m.group(0)
    if word in vocab:
        return vocab[word]
    return canonical_word(word)


def exp_verdict(path, vocab):
    """(verdict or None, status) from an EXP file's Verdict section: its first non-empty line.
    status: parsed | unparsed | no section."""
    lines = blank_fenced_code(read_text(path))
    section = section_lines(lines, r"^verdict\b")
    if section is None:
        return None, "no section"
    for line in section:
        if line.strip():
            v = parse_verdict(line, vocab)
            return v, ("parsed" if v else "unparsed")
    return None, "unparsed"


def normalize_exp_id(cell):
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", cell)
    t = re.sub(r"[*_`~]", "", t).strip()
    t = re.sub(r"^EXP-", "", t)
    return t if EXP_ID.match(t) else None


class LogRow:
    def __init__(self, lineno, exp_id, verdict, retracted, malformed):
        self.lineno = lineno
        self.exp_id = exp_id
        self.verdict = verdict
        self.retracted = retracted
        self.malformed = malformed  # cell count differs from the header (an unescaped `|`)


def log_rows(h, vocab):
    """LOG.md rows with an EXP id, from every table with an EXP (or ID) and a Verdict column.
    None when there is no LOG.md."""
    path = os.path.join(h.root, LOG_REL)
    if not os.path.isfile(path):
        return None
    out = []
    for header, rows in md_tables(blank_fenced_code(read_text(path))):
        vi = next((k for k, c in enumerate(header) if c.startswith("verdict")), None)
        ii = next((k for k, c in enumerate(header) if c in ("exp", "id", "exp id", "exp-id", "#")), None)
        if vi is None or ii is None:
            continue
        for lineno, cells, raw in rows:
            exp_id = normalize_exp_id(cells[ii]) if ii < len(cells) else None
            if not exp_id:
                continue  # D-prefixed analyses, "—", sub-rows
            malformed = len(cells) != len(header)
            verdict = None if malformed else parse_verdict(cells[vi], vocab)
            out.append(LogRow(lineno, exp_id, verdict, bool(RETRACTED_ROW.search(raw)), malformed))
    return out


def find_exp_file(h, exp_id, known_ids=()):
    """experiments/EXP-<id>.md, then experiments/archive/EXP-<id>.md, then EXP-<id>-<slug>.md in
    either folder (battlecode's `EXP-069-camp-recall.md`, wunderRNN's `archive/EXP-026-full.md`).
    A slugged file whose stem is itself another LOG id (`EXP-006a-r.md` for id 006a) isn't taken."""
    folders = [os.path.join(h.root, "experiments"), os.path.join(h.root, "experiments", "archive")]
    for d in folders:
        exact = os.path.join(d, "EXP-{}.md".format(exp_id))
        if os.path.isfile(exact):
            return exact
    rx = re.compile(r"^EXP-" + re.escape(exp_id) + r"-([^/]+)\.md$")
    for d in folders:
        if not os.path.isdir(d):
            continue
        for n in sorted(os.listdir(d)):
            m = rx.match(n)
            if m and "{}-{}".format(exp_id, m.group(1)) not in known_ids:
                return os.path.join(d, n)
    return None


def rejected_ids(h):
    """Ids listed in REJECTED.md's EXP column (any table with an EXP column). With no such table,
    every `EXP-<id>` mentioned in the file. None when the file doesn't exist."""
    path = os.path.join(h.root, REJECTED_REL)
    if not os.path.isfile(path):
        return None
    lines = blank_fenced_code(read_text(path))
    ids, found = set(), False
    for header, rows in md_tables(lines):
        k = next((i for i, c in enumerate(header) if c == "exp" or c.startswith("exp ")), None)
        if k is None:
            continue
        found = True
        for _, cells, _ in rows:
            if k < len(cells):
                ids.update(EXP_ID_IN_TEXT.findall(cells[k]))
    if not found:
        ids.update(re.findall(r"EXP-(\d{3}[a-z0-9]*(?:-[a-z0-9]+)?)", "\n".join(lines)))
    return ids


class RecordIndex:
    """Experiment records, read once per run: vocabulary, LOG rows, EXP files and their verdicts."""

    def __init__(self, h):
        self.h = h
        self.vocab = verdict_vocabulary(h)
        self.rows = log_rows(h, self.vocab)  # None: no LOG.md
        rows = self.rows or []
        self.known = {r.exp_id for r in rows}
        self._exp = {}
        self.by_id = {}
        for r in rows:
            if not r.malformed:
                self.by_id.setdefault(r.exp_id, []).append(r)
        # exp id -> EXP file (or None): LOG ids first, then files no LOG row names
        self.files = {}
        for exp_id in self.by_id:
            self.files[exp_id] = find_exp_file(h, exp_id, self.known)
        claimed = {os.path.normpath(p) for p in self.files.values() if p}
        exp_dir = os.path.join(h.root, "experiments")
        if os.path.isdir(exp_dir):
            for n in sorted(os.listdir(exp_dir)):
                m = EXP_FILE.match(n)
                p = os.path.join(exp_dir, n)
                if m and os.path.normpath(p) not in claimed and m.group(1) not in self.files:
                    self.files[m.group(1)] = p

    def exp_verdict(self, path):
        if path not in self._exp:
            self._exp[path] = exp_verdict(path, self.vocab)
        return self._exp[path]

    def retracted(self, exp_id):
        return any(r.retracted for r in self.by_id.get(exp_id, []))

    def verdict(self, exp_id):
        """(verdict, where) from the EXP file, else the first LOG row that parses."""
        path = self.files.get(exp_id)
        if exp_id not in self.files:
            path = find_exp_file(self.h, exp_id, self.known)
        if path:
            v, _ = self.exp_verdict(path)
            if v:
                return v, self.h.rel(path)
        for r in self.by_id.get(exp_id, []):
            if r.verdict:
                return r.verdict, "{}:{}".format(LOG_REL, r.lineno)
        return None, (self.h.rel(path) if path else None)


def record_index(h):
    if not hasattr(h, "_record_index"):
        h._record_index = RecordIndex(h) if h.profile.records else None
    return h._record_index


def finished_exps(h):
    """EXP ids with a parsed verdict: a `planned (EXP-NNN)` registry row past this point should exist."""
    idx = record_index(h)
    if not idx or idx.rows is None:
        return set()
    return {exp_id for exp_id in idx.files if idx.verdict(exp_id)[0]}


def check_records(h, findings, claude_text):
    """X1-X4. Sets h.record_stats for the report."""
    idx = record_index(h)
    if idx is None or idx.rows is None:
        h.record_stats = None
        return  # no experiments/LOG.md (an archive or docs-only project): nothing to check
    stats = {"log_rows": 0, "malformed": 0, "retracted": 0, "compared": 0, "unparsed_log": 0,
             "unparsed_exp": 0, "no_file": 0, "rejects": 0, "vocabulary": len(idx.vocab),
             "retractions": 0, "retracted_numbers": 0, "baseline": None, "freeze": None,
             "eval_commits": 0}
    h.record_stats = stats
    check_x1(h, findings, idx, stats)
    check_x2(h, findings, idx, stats)
    check_x3(h, findings, claude_text, stats)
    check_x4(h, findings, idx, claude_text, stats)
    check_x5(h, findings, claude_text, stats)


def check_x1(h, findings, idx, stats):
    """LOG verdict = EXP verdict."""
    for r in idx.rows:
        stats["log_rows"] += 1
        if r.malformed:
            stats["malformed"] += 1
            continue
        if r.retracted:
            stats["retracted"] += 1
            continue
        path = idx.files.get(r.exp_id)
        if not path:
            stats["no_file"] += 1
            findings.append(Finding("X1", "warning", "{}:{}".format(LOG_REL, r.lineno),
                                    "EXP-{} has a LOG row but no EXP file (looked in experiments/ and "
                                    "experiments/archive/)".format(r.exp_id), related=[LOG_REL]))
            continue
        ev, _ = idx.exp_verdict(path)
        if r.verdict is None:
            stats["unparsed_log"] += 1
        if ev is None:
            stats["unparsed_exp"] += 1
        if r.verdict is None or ev is None:
            continue
        stats["compared"] += 1
        if ev != r.verdict:
            findings.append(Finding(
                "X1", "error", "{}:{}".format(LOG_REL, r.lineno),
                "LOG says {} for EXP-{}, but {} Verdict says {}: make them agree (the EXP file is the "
                "full record)".format(r.verdict, r.exp_id, h.rel(path), ev),
                related=[LOG_REL, h.rel(path)]))


def check_x2(h, findings, idx, stats):
    """Every REJECT is in REJECTED.md."""
    listed = None
    for exp_id in idx.files:
        if idx.retracted(exp_id):
            continue
        verdict, where = idx.verdict(exp_id)
        if verdict != "REJECT":
            continue
        stats["rejects"] += 1
        if listed is None:
            listed = rejected_ids(h)
        if listed is None:
            findings.append(Finding("X2", "error", REJECTED_REL,
                                    "doesn't exist, but EXP-{} is a REJECT ({})".format(exp_id, where),
                                    related=[REJECTED_REL, where.split(":")[0]]))
            continue
        # Lean toward pass: `018b` passes when REJECTED.md lists 018, and EXP-002 passes when its
        # arms are listed one per row (namethat: 002a, 002b, 002c).
        base = exp_id[:3]
        if exp_id in listed or base in listed or any(x.startswith(exp_id) for x in listed):
            continue
        findings.append(Finding(
            "X2", "error", where,
            "EXP-{} is a REJECT but isn't in {}'s EXP column: add a row (idea, EXP, why, when to "
            "retry)".format(exp_id, REJECTED_REL),
            related=[where.split(":")[0], REJECTED_REL]))


# X3: numbers a retraction struck out. Decimals, percentages, and integers of 100 or more (with
# thousands commas); not years, dates, times, versions or numbers inside names (EXP-144, v1.6.0).
NUMBER_TOKEN = re.compile(r"(?<![\w.\-/:])\d[\d,]*(?:\.\d+)?%?(?![\w/:\-]|\.\d)")
STRUCK = re.compile(r"~~(.+?)~~")
RETRACTION_MARK = re.compile(r"\u26a0[^|\n]*\bretracted\b", re.IGNORECASE)


def claim_numbers(text):
    out = set()
    for tok in NUMBER_TOKEN.findall(text):
        tok = tok.rstrip(",")
        if "." in tok or tok.endswith("%"):
            out.add(tok)
            continue
        value = int(tok.replace(",", ""))
        if value >= 100 and not (1900 <= value <= 2100 and "," not in tok):
            out.add(tok)
    return out


def retracted_claims(h):
    """(label, line number, numbers) for each retraction in FINDINGS.md: a heading or table row with
    the warning sign and "retracted". STALE?, Open and Superseded aren't retractions: they mean "not
    re-measured" or "replaced", not "wrong". Numbers come from the struck claim; with nothing struck,
    from the entry's Evidence line. Numbers the entry also states outside those (the replacement the
    retraction procedure asks for) are dropped."""
    path = os.path.join(h.root, FINDINGS_REL)
    if not os.path.isfile(path):
        return []
    lines = blank_fenced_code(read_text(path))
    out = []
    for i, line in enumerate(lines):
        s = line.strip()
        if not RETRACTION_MARK.search(s):
            continue
        if s.startswith("|"):
            entry = [s]
        elif re.match(r"^#+\s", s):
            level = len(s) - len(s.lstrip("#"))
            entry = [s]
            for nxt in lines[i + 1:]:
                m = re.match(r"^(#+)\s", nxt.strip())
                if m and len(m.group(1)) <= level:
                    break
                entry.append(nxt)
        else:
            continue  # prose that mentions the convention ("mark status ⚠ retracted")
        text = "\n".join(entry)
        struck = " ".join(STRUCK.findall(text))
        evidence = "\n".join(l for l in entry if re.match(r"^\s*[-*]?\s*\**evidence\b", l, re.IGNORECASE))
        numbers = claim_numbers(struck) if struck else (claim_numbers(evidence) if not s.startswith("|") else set())
        rest = STRUCK.sub(" ", "\n".join(l for l in entry if l not in evidence.split("\n") or not evidence))
        numbers -= claim_numbers(rest)
        label = re.sub(r"^[#|\s]+", "", s)[:60]
        out.append((label, i + 1, numbers))
    return out


def status_section(claude_text):
    """(first line number, lines) of CLAUDE.md's `## Status` section, or (None, [])."""
    lines = blank_fenced_code(claude_text)
    for i, line in enumerate(lines):
        if re.match(r"^##\s+status\b", line.strip(), re.IGNORECASE):
            out = []
            for nxt in lines[i + 1:]:
                if re.match(r"^#{1,2}\s", nxt.strip()):
                    break
                out.append(nxt)
            return i + 2, out
    return None, []


def check_x3(h, findings, claude_text, stats):
    """A retracted number still quoted in the CLAUDE.md Status block (warning: a plain string match)."""
    claims = retracted_claims(h)
    stats["retractions"] = len(claims)
    stats["retracted_numbers"] = sum(len(n) for _, _, n in claims)
    if not any(n for _, _, n in claims):
        return
    first, lines = status_section(claude_text)
    if first is None:
        return
    for k, line in enumerate(lines):
        here = claim_numbers(line)
        for label, lineno, numbers in claims:
            for num in sorted(here & numbers):
                findings.append(Finding(
                    "X3", "warning", "CLAUDE.md:{}".format(first + k),
                    "Status quotes `{}`, which {}:{} retracted ({}): replace it with the corrected "
                    "number".format(num, FINDINGS_REL, lineno, label),
                    related=["CLAUDE.md", FINDINGS_REL]))


def check_x4(h, findings, idx, claude_text, stats):
    """The Status block's baseline isn't a PRELIMINARY (single-seed) result."""
    first, lines = status_section(claude_text)
    if first is None:
        return
    for k, line in enumerate(lines):
        if not re.match(r"^\s*[-*]\s*\**\s*baseline\b", line, re.IGNORECASE):
            continue
        m = re.search(r"\bEXP-(\d{3}[a-z0-9]*(?:-[a-z0-9]+)?)", line)
        if not m:
            return  # no EXP named on the line: nothing to check
        exp_id = m.group(1)
        stats["baseline"] = exp_id
        if idx.retracted(exp_id):
            return
        verdict, where = idx.verdict(exp_id)
        if verdict == "PRELIMINARY":
            findings.append(Finding(
                "X4", "error", "CLAUDE.md:{}".format(first + k),
                "the baseline is EXP-{}, whose verdict is PRELIMINARY ({}): a single-seed result is "
                "never promoted. Re-run with the protocol's seeds, or keep the previous "
                "baseline".format(exp_id, where),
                related=["CLAUDE.md", where.split(":")[0]]))
        return


# X5: the eval freeze. After the protocol is frozen, every commit that touches eval/ or
# eval-protocol.md needs a Changelog row dated the same day (eval-freeze rule: "add a Changelog row").
EVAL_PROTOCOL = "eval-protocol.md"
FROZEN_LINE = re.compile(r"eval protocol\b[^\n]*?\bfrozen\b[^\n]*?(\d{4}-\d{2}-\d{2})", re.IGNORECASE)
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def changelog_dates(text):
    """Dates in the first cell of the eval protocol's Changelog table(s)."""
    section = section_lines(blank_fenced_code(text), r"^changelog\b") or []
    dates = set()
    for _, rows in md_tables(section):
        for _, cells, _ in rows:
            m = ISO_DATE.search(cells[0]) if cells else None
            if m:
                dates.add(m.group(0))
    return dates


def check_x5(h, findings, claude_text, stats):
    protocol_rel = "{}/{}".format(h.docs_dir.rstrip("/"), EVAL_PROTOCOL)
    protocol = os.path.join(h.root, protocol_rel)
    if not os.path.isfile(protocol) or h.git_paths() is None:
        return
    log = h._git(["log", "--format=%H%x09%as%x09%s", "--", "eval", protocol_rel])
    if log is None or log.returncode != 0:
        return
    commits = [l.split("\t", 2) for l in log.stdout.splitlines() if l.count("\t") >= 2]
    commits.reverse()  # oldest first
    if not commits:
        return
    # The freeze: the date on CLAUDE.md's "Eval protocol: APPROVED + frozen <date>" line, else the
    # first commit whose eval-protocol.md has a Changelog row.
    m = FROZEN_LINE.search(claude_text)
    if m:
        frozen_date, after = m.group(1), [c for c in commits if c[1] > m.group(1)]
        how = "CLAUDE.md says frozen {}".format(frozen_date)
    else:
        start = None
        for k, (sha, day, _) in enumerate(commits[:60]):
            shown = h._git(["show", "{}:{}".format(sha, protocol_rel)])
            if shown is not None and shown.returncode == 0 and changelog_dates(shown.stdout):
                start = k
                break
        if start is None:
            return
        frozen_date, after = commits[start][1], commits[start + 1:]
        how = "first Changelog row in {} ({})".format(commits[start][0][:7], frozen_date)
    stats["freeze"] = how
    dates = changelog_dates(read_text(protocol))
    stats["eval_commits"] = len(after)
    for sha, day, subject in after:
        if day in dates:
            continue
        findings.append(Finding(
            "X5", "warning", protocol_rel,
            "commit {} ({}, \"{}\") changed eval/ or {} after the freeze ({}), but no Changelog row is "
            "dated {}".format(sha[:7], day, subject[:60], EVAL_PROTOCOL, how, day),
            related=[protocol_rel]))


def collect_deferred(h, claude_lines):
    deferred = deferred_names(claude_lines)
    arch_harness = os.path.join(h.root, h.docs_dir, "arch-harness.md")
    if os.path.isfile(arch_harness):
        deferred |= deferred_names(blank_fenced_code(read_text(arch_harness)))
    return deferred


def run_checks(h, budget_severity="error", warnings_too=True):
    findings = []
    if not os.path.isfile(h.claude_md):
        findings.append(Finding("E2", "error", "CLAUDE.md", "does not exist; nothing to check"))
        return findings
    claude_text = read_text(h.claude_md)
    claude_lines = blank_fenced_code(claude_text)
    deferred = collect_deferred(h, claude_lines)
    registry = load_registry(h)
    check_e1(h, findings)
    check_e2_e3(h, findings, claude_lines, deferred)
    check_e4(h, findings, claude_text, registry)
    check_e5(h, findings, budget_severity, claude_text)
    check_e6(h, findings, claude_text, deferred, registry, done_phases(h, claude_text))
    if h.profile.records:
        check_records(h, findings, claude_text)
    if warnings_too:
        if h.profile.records:
            check_w1_symbols(h, findings, claude_text)
            check_w3(h, findings)
        else:
            check_w1(h, findings, claude_text)
        check_w2(h, findings)
    return findings


# ---------------------------------------------------------------------------
# Warnings: W1 (names in arch-reference.md not found in code), W2 (arch doc freshness)

# Files W1 searches for identifiers: code, not data or config.
CODE_EXTENSIONS = PATH_EXTENSIONS - {
    "md", "mdx", "txt", "rst", "csv", "tsv", "parquet", "lock", "ipynb", "json", "jsonc", "json5",
    "yaml", "yml", "toml", "ini", "cfg", "conf", "xml",
}
CODE_SCAN_FILE_LIMIT = 2000000  # bytes; bigger files are skipped (minified bundles, fixtures)
CODE_SCAN_TOTAL_LIMIT = 50000000
FUNCTION_NAME = re.compile(r"^(?:[A-Za-z_]\w*\.)*([A-Za-z_]\w*)\(\)$")  # `transitionInvoice()`, `svc.run()`
CLASS_NAME = re.compile(r"^[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+$")  # `InvoiceService`


def code_identifiers(h):
    ids, budget = set(), CODE_SCAN_TOTAL_LIMIT
    harness_prefixes = (".claude/", h.docs_dir.rstrip("/") + "/", "roadmap/") + (
        ("experiments/",) if h.profile.records else ())
    for rel in h.files():
        name = rel.rsplit("/", 1)[-1]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name[1:] else ""
        if ext not in CODE_EXTENSIONS or rel.startswith(harness_prefixes):
            continue
        path = os.path.join(h.root, rel)
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        if size > CODE_SCAN_FILE_LIMIT:
            continue
        budget -= size
        if budget < 0:
            break
        ids.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", read_text(path)))
    return ids


def check_w1(h, findings, claude_text):
    ref = os.path.join(h.root, h.reference_doc)
    if not os.path.isfile(ref) or PENDING_REALITY_CHECK.search(claude_text):
        return
    text = read_text(ref)
    if STATUS_PLANNED.search("\n".join(text.splitlines()[:40])):
        return
    names = []
    for lineno, line in enumerate(blank_fenced_code(text), 1):
        if MARK_IGNORE in line:
            continue
        for token in backticked(line):
            t = token.strip()
            m = FUNCTION_NAME.match(t)
            name = m.group(1) if m else (t if CLASS_NAME.match(t) else None)
            if name:
                names.append((lineno, t, name))
    if not names:
        return
    ids = code_identifiers(h)
    if not ids:
        return  # no code yet: nothing to compare against
    seen = set()
    for lineno, token, name in names:
        if name in ids or name in seen:
            continue
        seen.add(name)
        findings.append(Finding("W1", "warning", "{}:{}".format(h.rel(ref), lineno),
                                "`{}` isn't found in any code file: renamed or removed?".format(token)))


def w2_pointer(text, h):
    """The doc W2 measures freshness against: the doc that describes the rule's code. The project
    profile uses the rule pointer (an arch doc). The experiment profile prefers an arch-*.md the rule
    names, else its doc pointer unless that is the code map or task-spec.md: code-map.md changes
    with every code edit (code-map-sync), and task-spec.md describes the task, not the code."""
    if h.profile.pointer == "arch":
        return rule_pointer(text, h)
    arch = rule_pointer(text)
    if arch:
        return arch
    pointer = rule_pointer(text, h)
    if pointer and pointer.rsplit("/", 1)[-1] not in (h.reference_name, "task-spec.md"):
        return pointer
    return None


def check_w2(h, findings):
    """A rule's paths kept changing after its arch doc last did: the doc may be behind the code."""
    if h.git_paths() is None:
        return
    for rule in h.rule_files():
        text = read_text(rule)
        paths, pointer = parse_rule_paths(text), w2_pointer(text, h)
        if not paths or not pointer:
            continue
        doc = h.resolve_doc(pointer)
        if not doc:
            continue
        sha = h.git_last_commit(h.rel(doc))
        if not sha:
            continue
        globs = [Glob(p) for p in paths]
        count = 0
        for files in h.git_commits_since(sha):
            if any(not h.is_harness_rel(f) and any(g.matches(f) for g in globs) for f in files):
                count += 1
        if count > h.freshness_threshold:
            findings.append(Finding(
                "W2", "warning", h.rel(rule),
                "{} commits changed files under this rule's paths since {} last changed ({}): is the doc "
                "still current?".format(count, h.rel(doc), sha[:7]),
                related=[h.rel(rule), h.rel(doc)]))


def check_w1_symbols(h, findings, claude_text):
    """Experiment profile: every name in code-map.md's Key Symbols tables (a Symbol column) is found
    in its File, or anywhere in the code. `Class.method` and `ns::name` are looked up by the last part."""
    ref = os.path.join(h.root, h.reference_doc)
    if not os.path.isfile(ref) or PENDING_REALITY_CHECK.search(claude_text):
        return
    names = []  # (lineno, token, name, file)
    for header, rows in md_tables(blank_fenced_code(read_text(ref))):
        if "symbol" not in header:
            continue
        si = header.index("symbol")
        fi = next((k for k, c in enumerate(header) if c in ("file", "where", "path")), None)
        for lineno, cells, raw in rows:
            if MARK_IGNORE in raw or si >= len(cells):
                continue
            files = backticked(cells[fi]) if fi is not None and fi < len(cells) else []
            for token in backticked(cells[si]) or [cells[si]]:
                t = re.sub(r"\(.*\)$", "", token.strip())
                name = re.split(r"::|\.", t)[-1].strip()
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                    names.append((lineno, token.strip(), name, files))
    if not names:
        return
    ids = code_identifiers(h)
    if not ids:
        return  # no code yet
    file_ids = {}
    seen = set()
    for lineno, token, name, files in names:
        if name in ids or name in seen:
            continue
        found = False
        for f in files:
            path = os.path.join(h.root, clean_path_token(f))
            if f not in file_ids:
                ok = os.path.isfile(path) and os.path.getsize(path) <= CODE_SCAN_FILE_LIMIT
                file_ids[f] = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", read_text(path))) if ok else set()
            if name in file_ids[f]:
                found = True
        if found:
            continue
        seen.add(name)
        findings.append(Finding("W1", "warning", "{}:{}".format(h.rel(ref), lineno),
                                "`{}` isn't found in {} or any code file: renamed or removed?".format(
                                    token, "`{}`".format(files[0]) if files else "its file")))


# W3: auto memory holds pointers and machine notes only, never experiment status, scores, verdicts,
# budgets or deadlines (CLAUDE.md § Memory). Read-only; skipped when the folder isn't found (CI).
MEMORY_VERDICT = re.compile(r"\b(ADOPT|REJECT(?:ED)?|INCONCLUSIVE|PRELIMINARY)\b")
MEMORY_EXP = re.compile(r"\bEXP-\d{3}")
MEMORY_SPREAD = re.compile(r"\d\s*(?:\u00b1|\+/-)\s*\d")
# Not a pod's or a timer's "hard deadline": wunderRNN's memory notes those, and they aren't project dates.
MEMORY_DEADLINE = re.compile(r"(?<!hard[- ])\b(deadline|due|freeze|frozen)\b", re.IGNORECASE)
MEMORY_POINTER = re.compile(r"^\W*when\b.*(?:\u2192|->)\s*read\b", re.IGNORECASE)


def memory_dir(h):
    """Claude Code's auto memory folder for this project: autoMemoryDirectory from settings if set,
    else ~/.claude/projects/<project path with every non-alphanumeric character as '-'>/memory."""
    for settings in (os.path.join(h.root, ".claude", "settings.local.json"),
                     os.path.join(h.root, ".claude", "settings.json"),
                     os.path.join(os.path.expanduser("~"), ".claude", "settings.json")):
        try:
            with open(settings, "r", encoding="utf-8") as f:
                value = json.load(f).get("autoMemoryDirectory")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(value, str) and value.strip():
            d = os.path.expanduser(value.strip())
            return d if os.path.isabs(d) else os.path.join(h.root, d)
    base = os.path.join(os.path.expanduser("~"), ".claude", "projects")
    for root in (os.path.abspath(h.root), h.root):
        d = os.path.join(base, re.sub(r"[^A-Za-z0-9]", "-", root), "memory")
        if os.path.isdir(d):
            return d
    return None


def check_w3(h, findings):
    d = memory_dir(h)
    if not d or not os.path.isdir(d):
        return
    shown = d.replace(os.path.expanduser("~"), "~", 1)
    for name in sorted(os.listdir(d)):
        path = os.path.join(d, name)
        if not name.endswith(".md") or not os.path.isfile(path):
            continue
        for lineno, line in enumerate(read_text(path).splitlines(), 1):
            if MEMORY_POINTER.search(line):
                continue  # the allowed pointer format: When <situation> → read <path> (<what's there>)
            why = None
            if MEMORY_VERDICT.search(line) and MEMORY_EXP.search(line):
                why = "a verdict"
            elif MEMORY_SPREAD.search(line):
                why = "a score with a spread"
            elif MEMORY_DEADLINE.search(line) and ISO_DATE.search(line):
                why = "a deadline or freeze date"
            if why:
                findings.append(Finding("W3", "warning", "{}/{}:{}".format(shown, name, lineno),
                                        "looks like {}, which has a home in the repo: show it to the "
                                        "human and delete it if so (this check never edits memory)".format(why),
                                        related=[]))


# ---------------------------------------------------------------------------
# Report mode

CHECK_TITLES = {
    "E1": "Rule invariants match {the_doc}",
    "E2": "Routing rows point at real files",
    "E3": "Every {routed_doc} has a routing row",
    "E4": "Rule paths match files",
    "E5": "Line budgets",
    "E6": "Paths named in docs exist",
    "W1": "{names_in} {ref} exist in code",
    "W2": "{docs_keep_up} with their code",
    "X1": "LOG verdicts match EXP files",
    "X2": "Every REJECT is in REJECTED.md",
    "X3": "Retracted numbers are gone from Status",
    "X4": "The baseline isn't PRELIMINARY",
    "X5": "Eval changes after the freeze have a Changelog row",
    "W3": "Auto memory holds no repo facts",
}
NEXT_STEPS = {
    "E1": "Make the rule's marked invariants and {the_doc}'s marked Invariants block say the same thing.",
    "E2": "Fix the routing row, or list the file under Deferred Components if it's coming later.",
    "E3": "Add a routing row in CLAUDE.md for each listed doc.",
    "E4": "Fix the glob, or mark the folder `{planned}` in the {registry} if {later} builds it.",
    "E5": "Split the file per the budget table, leaving a routing row behind.",
    "E6": "Errors: fix the stale path. Warnings: add a {registry_tables} row ({row_statuses_slash}), "
          "flip planned rows that now exist to built, or mark a deliberate mention `<!-- harness:ignore -->`.",
    "W1": "Check each name: update {ref} if it was renamed or removed.",
    "W2": "Re-read {the_doc} against recent changes; editing it resets the count.",
    "X1": "Errors: fix whichever side is wrong (the EXP file is the full record). Warnings: a LOG row "
          "with no EXP file is fine for history; say so in the Audit Log once.",
    "X2": "Add a REJECTED.md row for each listed EXP: idea, EXP, why, when it might be worth retrying.",
    "X3": "Replace each number with the corrected one (retraction step 4). A plain string match: if the "
          "number means something else here, leave it.",
    "X4": "A single-seed result is never promoted: re-run with the protocol's seeds, or restore the "
          "previous baseline. Promotion is a stop point.",
    "X5": "For each commit, check it had the human's approval, then add the missing Changelog row (date, "
          "change, approved by, affected EXPs, marked STALE? in LOG). Changing the eval is a stop point.",
    "W3": "Show each line to the human; delete the ones that copy a repo fact (status, score, verdict, "
          "budget, deadline). Pointers and machine notes stay. Never edit memory without the human.",
}


def mode_report(h):
    findings = run_checks(h, budget_severity="error", warnings_too=True)
    errors = [f for f in findings if f.severity == "error"]
    warnings = [f for f in findings if f.severity == "warning"]
    registry = load_registry(h)
    out = ["# Harness lint report", ""]
    out.append("harness-lint {}, {} profile, docs folder `{}`: **{} error(s), {} warning(s)**".format(
        HARNESS_LINT_VERSION, h.profile.name, h.docs_dir, len(errors), len(warnings)))
    if registry:
        counts = {}
        for r in registry.rows:
            counts[r.status] = counts.get(r.status, 0) + 1
        out.append("Path registry ({}): {} row(s): {}".format(
            registry.rel, len(registry.rows),
            ", ".join("{} {}".format(counts[k], k) for k in ("built", "planned", "generated", "external") if k in counts)
            or "none with a status"))
    else:
        out.append(say(h, "Path registry: none. The {ref} {registry_lacks_status}, so E6 falls "
                          "back to git history."))
    stats = getattr(h, "record_stats", None)
    if stats:
        out.append("Experiment records: {log_rows} LOG row(s) with an EXP id, {compared} verdict(s) compared "
                   "with their EXP file; skipped: {retracted} retracted or STALE?, {malformed} malformed "
                   "row(s), {no_file} with no EXP file, {unparsed_log} LOG and {unparsed_exp} EXP verdict(s) "
                   "unparsed. {rejects} REJECT(s) checked against REJECTED.md. {retractions} retraction(s) in "
                   "FINDINGS.md ({retracted_numbers} number(s) checked against Status). Baseline: {base}. "
                   "Eval freeze: {freeze_text}. "
                   "Verdict vocabulary: {vocab}."
                   .format(base=("EXP-" + stats["baseline"]) if stats.get("baseline") else "no EXP named",
                           freeze_text=("{}, {} eval commit(s) since".format(stats["freeze"], stats["eval_commits"])
                                        if stats.get("freeze") else "not found (no eval-protocol.md Changelog row "
                                        "or no git)"),
                           vocab=("{} word(s)".format(stats["vocabulary"]) if stats.get("vocabulary")
                                  else "none (only ADOPT, REJECT, INCONCLUSIVE, PRELIMINARY are read)"),
                           **stats))
    for title, group in (("Errors: fix these", errors), ("Warnings: triage these", warnings)):
        out.extend(["", "## " + title, ""])
        if not group:
            out.append("None.")
            continue
        for code in sorted({f.code for f in group}):
            items = [f for f in group if f.code == code]
            out.append("### {} {} ({})".format(code, say(h, CHECK_TITLES.get(code, "")), len(items)))
            out.append("")
            out.append("Next: " + say(h, NEXT_STEPS.get(code, "")))
            out.append("")
            out.extend("- `{}`: {}".format(f.path, f.message) for f in items)
            out.append("")
    print("\n".join(out).rstrip() + "\n")
    return 0


# ---------------------------------------------------------------------------
# Modes


def summary(findings):
    errors = sum(1 for f in findings if f.severity == "error")
    warnings = len(findings) - errors
    return errors, warnings


def mode_ci(h, show_warnings=False):
    findings = run_checks(h, budget_severity="error", warnings_too=False)
    errors, warnings = summary(findings)
    print("harness-lint {} ({}): {} error(s), {} warning(s)".format(
        HARNESS_LINT_VERSION, h.docs_dir, errors, warnings))
    for f in findings:
        if f.severity == "error" or show_warnings:
            print(f.render())
    if warnings and not show_warnings:
        by_code = {}
        for f in findings:
            if f.severity == "warning":
                by_code[f.code] = by_code.get(f.code, 0) + 1
        print("Warnings by check: {}. Run with --warnings to list them.".format(
            ", ".join("{} {}".format(k, by_code[k]) for k in sorted(by_code))))
    return 1 if errors else 0


def state_path(root):
    base = os.environ.get("HARNESS_LINT_STATE_DIR") or os.path.join(tempfile.gettempdir(), "harness-lint")
    key = hashlib.sha256(os.path.abspath(root).encode()).hexdigest()[:16]
    return os.path.join(base, key + ".json")


def mode_stop(h, hook_input):
    if hook_input.get("stop_hook_active") is True:
        return 0
    fingerprint = h.harness_fingerprint()
    path = state_path(h.root)
    previous = None
    try:
        with open(path, "r", encoding="utf-8") as f:
            previous = json.load(f).get("fingerprint")
    except (OSError, ValueError):
        previous = None
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"fingerprint": fingerprint, "root": h.root}, f)
    except OSError:
        pass
    if previous is None or previous == fingerprint:
        return 0  # first run records a baseline; unchanged harness files mean nothing new to report
    findings = run_checks(h, budget_severity="warning", warnings_too=False)
    errors = [f for f in findings if f.severity == "error"]
    if not errors:
        return 0
    # Avoid the phrases "No such file" / "can't open": Claude Code treats exit 2 with those in
    # stderr and blank stdout as a non-blocking error.
    lines = ["harness-lint: this turn's doc edits left {} structural problem(s). Fix them, or say in one "
             "line why one is intentional:".format(len(errors))]
    lines.extend(f.render() for f in errors)
    sys.stderr.write("\n".join(lines) + "\n")
    return 2


def mode_post_edit(h, hook_input):
    tool_input = hook_input.get("tool_input") or {}
    path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    if not path:
        return 0
    if not os.path.isabs(path):
        path = os.path.join(h.root, path)
    path = os.path.realpath(path)
    if not path.startswith(h.root + os.sep) or not h.is_harness_doc(path):
        return 0  # source files and anything outside the project: nothing to check, stay fast
    rel = h.rel(path)
    errors = [
        f for f in run_checks(h, budget_severity="warning", warnings_too=False)
        if f.severity == "error" and f.code != "E5" and not f.code.startswith("X") and rel in f.related
    ]
    if not errors:
        return 0
    lines = ["harness-lint: after this edit to {}, {} problem(s). If you're about to edit the matching "
             "file (for E1, the rule or arch doc on the other side), carry on; otherwise fix:".format(rel, len(errors))]
    lines.extend(f.render() for f in errors)
    sys.stderr.write("\n".join(lines) + "\n")
    return 2


def read_hook_input():
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    try:
        data = sys.stdin.read()
        return json.loads(data) if data.strip() else {}
    except ValueError:
        return {}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Deterministic checks for a project-harness or experiment-harness harness.")
    parser.add_argument("--mode", choices=("ci", "stop", "post-edit", "report"), default="ci")
    parser.add_argument("--root", help="project root (default: $CLAUDE_PROJECT_DIR, the hook's cwd, or .)")
    parser.add_argument("--docs-dir", help="docs folder (default: architecture_docs/, else docs/ if it has arch-*.md)")
    parser.add_argument("--profile", choices=("auto", "project", "experiment"), default="auto",
                        help="auto: experiment when experiments/LOG.md, code-map.md or task-spec.md exists")
    parser.add_argument("--reference-doc", help="path registry and W1 source (default: {docs}/code-map.md in the "
                                                "experiment profile, {docs}/arch-reference.md in the project profile)")
    parser.add_argument("--freshness-threshold", type=int, default=FRESHNESS_THRESHOLD,
                        help="W2: warn when more than this many commits changed a rule's paths since its arch doc did")
    parser.add_argument("--warnings", action="store_true", help="ci mode: list warnings, not just their count")
    parser.add_argument("--version", action="version", version=HARNESS_LINT_VERSION)
    args = parser.parse_args(argv)

    hook_input = read_hook_input() if args.mode in ("stop", "post-edit") else {}
    root = args.root or os.environ.get("CLAUDE_PROJECT_DIR") or hook_input.get("cwd") or os.getcwd()
    h = Harness(root, args.docs_dir, args.profile, args.reference_doc)
    h.freshness_threshold = args.freshness_threshold
    if args.mode == "stop":
        return mode_stop(h, hook_input)
    if args.mode == "report":
        return mode_report(h)
    if args.mode == "post-edit":
        return mode_post_edit(h, hook_input)
    return mode_ci(h, args.warnings)


if __name__ == "__main__":
    sys.exit(main())
