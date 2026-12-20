"""Find the files of a repository worth analysing.

Skips virtual environments, caches, build output, VCS folders and ``node_modules``, plus whatever the
``.gitignore`` files of the repository exclude (a rough, practical subset of the gitignore syntax: plain names,
globs, anchored paths and directory patterns; negations are ignored). Nothing is executed or imported.
"""

from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass, field
from pathlib import Path

__all__ = ["SKIP_DIRS", "RepoFiles", "module_name", "scan"]

SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        ".env",
        "virtualenv",
        "node_modules",
        "__pycache__",
        "build",
        "dist",
        ".tox",
        ".nox",
        ".eggs",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".hypothesis",
        "htmlcov",
        "site-packages",
        ".idea",
        ".vscode",
        ".cache",
    }
)
#: files larger than this are skipped (generated code, vendored bundles)
MAX_FILE_BYTES = 1_500_000
#: hard cap on the number of Python files analysed
MAX_FILES = 20_000


@dataclass
class _Rule:
    base: str  # directory of the .gitignore, relative to the root ("" for the root)
    pattern: str
    dir_only: bool
    anchored: bool


@dataclass
class RepoFiles:
    root: Path
    python: list[str] = field(default_factory=list)
    sql: list[str] = field(default_factory=list)
    workflows: list[str] = field(default_factory=list)
    env_examples: list[str] = field(default_factory=list)
    skipped_large: int = 0
    truncated: bool = False


def _read_gitignore(path: Path, base: str) -> list[_Rule]:
    rules: list[_Rule] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return rules
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("!"):
            continue
        dir_only = line.endswith("/")
        line = line.rstrip("/")
        anchored = "/" in line
        line = line.lstrip("/")
        if line:
            rules.append(_Rule(base, line, dir_only, anchored))
    return rules


def _ignored(rel: str, is_dir: bool, rules: list[_Rule]) -> bool:
    for r in rules:
        if r.dir_only and not is_dir:
            continue
        if r.base:
            if not rel.startswith(r.base + "/"):
                continue
            sub = rel[len(r.base) + 1 :]
        else:
            sub = rel
        if r.anchored:
            if fnmatch.fnmatchcase(sub, r.pattern) or fnmatch.fnmatchcase(sub, r.pattern + "/*"):
                return True
        elif fnmatch.fnmatchcase(sub.rsplit("/", 1)[-1], r.pattern):
            return True
    return False


def _skip_dir(name: str) -> bool:
    return name in SKIP_DIRS or name.endswith(".egg-info") or (name.startswith(".") and name != ".github")


def scan(root: Path) -> RepoFiles:
    """List analysable files under ``root`` (paths relative to it, POSIX style, sorted)."""
    root = root.resolve()
    out = RepoFiles(root=root)
    rules: list[_Rule] = []
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        rel_dir = here.relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        if ".gitignore" in filenames:
            rules.extend(_read_gitignore(here / ".gitignore", rel_dir))
        kept = []
        for d in sorted(dirnames):
            rel = f"{rel_dir}/{d}" if rel_dir else d
            if _skip_dir(d) or _ignored(rel, True, rules) or (here / d / "pyvenv.cfg").exists():
                continue
            kept.append(d)
        dirnames[:] = kept
        for f in sorted(filenames):
            rel = f"{rel_dir}/{f}" if rel_dir else f
            if _ignored(rel, False, rules):
                continue
            if f.endswith(".py"):
                try:
                    if (here / f).stat().st_size > MAX_FILE_BYTES:
                        out.skipped_large += 1
                        continue
                except OSError:
                    continue
                if len(out.python) >= MAX_FILES:
                    out.truncated = True
                    continue
                out.python.append(rel)
            elif f.endswith(".sql"):
                out.sql.append(rel)
            elif rel_dir == ".github/workflows" and f.endswith((".yml", ".yaml")):
                out.workflows.append(rel)
            elif f in (".env.example", ".env.sample", ".env.template", "env.example", "example.env"):
                out.env_examples.append(rel)
    for lst in (out.python, out.sql, out.workflows, out.env_examples):
        lst.sort()
    # ".github" is walked only for workflows: drop anything else found there
    out.python = [p for p in out.python if not p.startswith(".github/")]
    return out


def module_name(root: Path, rel: str) -> tuple[str, bool]:
    """Dotted module name of a file and whether it is a package ``__init__``.

    The import root is the first parent directory that is not itself a package (no ``__init__.py``), which
    handles both the ``src/`` layout and the flat layout without configuration.
    """
    parts = rel.split("/")
    stem = parts[-1][:-3]
    is_init = stem == "__init__"
    dirs = parts[:-1]
    pkg: list[str] = []
    i = len(dirs)
    while i > 0 and (root.joinpath(*dirs[:i]) / "__init__.py").is_file():
        pkg.insert(0, dirs[i - 1])
        i -= 1
    names = pkg if is_init else [*pkg, stem]
    if not names:  # a top-level __init__.py: name it after its folder
        names = [root.name or "root"]
    return ".".join(names), is_init
