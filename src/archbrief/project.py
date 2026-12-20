"""Project metadata read from packaging files (``pyproject.toml``, ``setup.cfg``, ``setup.py``) and the
commands a contributor would run (tests, lint). Files are parsed, never executed."""

from __future__ import annotations

import ast
import configparser
import contextlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = ["ProjectMeta", "read_meta", "read_toml_text"]

_SECTION = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*$")
_KEY = re.compile(r"^\s*(\"[^\"]+\"|'[^']+'|[A-Za-z0-9_.-]+)\s*=\s*(.*)$")


def _fallback_toml(text: str) -> dict[str, Any]:
    """A very small TOML reader for Python 3.10 without ``tomli``: tables, strings, booleans, numbers and
    arrays of strings (multi-line allowed), inline tables kept as raw text. Enough for packaging metadata."""
    data: dict[str, Any] = {}
    current = data
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].split(" #", 1)[0].rstrip()
        i += 1
        if not line.strip() or line.strip().startswith("#"):
            continue
        if m := _SECTION.match(line):
            current = data
            for part in [p.strip().strip("\"'") for p in m.group(1).split(".")]:
                current = current.setdefault(part, {})
                if not isinstance(current, dict):
                    current = {}
            continue
        if not (m := _KEY.match(line)):
            continue
        key, raw = m.group(1).strip("\"'"), m.group(2).strip()
        if raw.startswith("[") and raw.count("[") > raw.count("]"):
            while i < len(lines) and raw.count("[") > raw.count("]"):
                raw += " " + lines[i].split(" #", 1)[0].strip()
                i += 1
        value: Any
        if raw.startswith("["):
            value = re.findall(r"\"((?:[^\"\\]|\\.)*)\"|'([^']*)'", raw)
            value = [a or b for a, b in value]
        elif raw.startswith(("'''", '"""')):
            value = raw.strip("'\"")
        elif raw[:1] in "\"'":
            value = raw[1:].split(raw[0], 1)[0]
        elif raw in ("true", "false"):
            value = raw == "true"
        else:
            value = raw
        current[key] = value
    return data


def read_toml_text(text: str) -> dict[str, Any]:
    try:
        import tomllib  # type: ignore[import-not-found]
    except ImportError:  # Python 3.10
        try:
            import tomli as tomllib  # type: ignore[import-not-found,no-redef]
        except ImportError:
            return _fallback_toml(text)
    try:
        return tomllib.loads(text)
    except Exception:
        return _fallback_toml(text)


@dataclass
class ProjectMeta:
    name: str = ""
    description: str = ""
    requires_python: str = ""
    #: console script name -> "module:attr"
    scripts: dict[str, str] = field(default_factory=dict)
    dependencies: list[str] = field(default_factory=list)
    build_files: list[str] = field(default_factory=list)
    test_command: str = ""
    lint_commands: list[str] = field(default_factory=list)


def _dep_names(deps: Any) -> list[str]:
    out = []
    for d in deps if isinstance(deps, list) else []:
        if isinstance(d, str) and (m := re.match(r"\s*([A-Za-z0-9_.-]+)", d)):
            out.append(m.group(1).lower())
    return out


def _from_pyproject(root: Path, meta: ProjectMeta) -> dict[str, Any]:
    path = root / "pyproject.toml"
    if not path.is_file():
        return {}
    meta.build_files.append("pyproject.toml")
    data = read_toml_text(path.read_text(encoding="utf-8", errors="replace"))
    project = data.get("project") or {}
    poetry = (data.get("tool") or {}).get("poetry") or {}
    meta.name = str(project.get("name") or poetry.get("name") or "")
    meta.description = str(project.get("description") or poetry.get("description") or "")
    meta.requires_python = str(project.get("requires-python") or "")
    for source in (project.get("scripts"), poetry.get("scripts"), (project.get("gui-scripts"))):
        if isinstance(source, dict):
            meta.scripts.update({str(k): str(v) for k, v in source.items() if isinstance(v, str)})
    meta.dependencies += _dep_names(project.get("dependencies"))
    for extra in (project.get("optional-dependencies") or {}).values():
        meta.dependencies += _dep_names(extra)
    for group in ((data.get("dependency-groups") or {}) or {}).values():
        meta.dependencies += _dep_names(group)
    for section in ("dependencies", "dev-dependencies"):
        if isinstance(poetry.get(section), dict):
            meta.dependencies += [k.lower() for k in poetry[section]]
    return data


def _from_setup_cfg(root: Path, meta: ProjectMeta) -> configparser.ConfigParser | None:
    path = root / "setup.cfg"
    if not path.is_file():
        return None
    meta.build_files.append("setup.cfg")
    cfg = configparser.ConfigParser(interpolation=None)
    try:
        cfg.read_string(path.read_text(encoding="utf-8", errors="replace"))
    except configparser.Error:
        return None
    if cfg.has_section("metadata"):
        meta.name = meta.name or cfg.get("metadata", "name", fallback="")
        meta.description = meta.description or cfg.get("metadata", "description", fallback="")
    if cfg.has_section("options"):
        meta.requires_python = meta.requires_python or cfg.get("options", "python_requires", fallback="")
        meta.dependencies += _dep_names(cfg.get("options", "install_requires", fallback="").split("\n"))
    if cfg.has_section("options.entry_points"):
        for line in cfg.get("options.entry_points", "console_scripts", fallback="").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                meta.scripts.setdefault(k.strip(), v.strip())
    return cfg


def _from_setup_py(root: Path, meta: ProjectMeta) -> None:
    path = root / "setup.py"
    if not path.is_file():
        return
    meta.build_files.append("setup.py")
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, ValueError):
        return
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "setup"
        ):
            continue
        for kw in node.keywords:
            if kw.arg == "name" and isinstance(kw.value, ast.Constant) and not meta.name:
                meta.name = str(kw.value.value)
            elif kw.arg == "description" and isinstance(kw.value, ast.Constant) and not meta.description:
                meta.description = str(kw.value.value)
            elif kw.arg == "entry_points" and isinstance(kw.value, ast.Dict):
                for k, v in zip(kw.value.keys, kw.value.values, strict=False):
                    if (
                        isinstance(k, ast.Constant)
                        and k.value == "console_scripts"
                        and isinstance(v, ast.List)
                    ):
                        for e in v.elts:
                            if isinstance(e, ast.Constant) and isinstance(e.value, str) and "=" in e.value:
                                a, b = e.value.split("=", 1)
                                meta.scripts.setdefault(a.strip(), b.strip())


def _commands(
    root: Path, meta: ProjectMeta, toml: dict[str, Any], has_tests: bool, has_conftest: bool
) -> None:
    tool = toml.get("tool") or {}
    deps = set(meta.dependencies)
    ini = any((root / f).is_file() for f in ("pytest.ini", "tox.ini")) and "pytest" in _read(
        root, "pytest.ini", "tox.ini"
    )
    makefile = _read(root, "Makefile")
    if (
        "pytest" in tool
        or ini
        or has_conftest
        or "pytest" in deps
        or "[tool:pytest]" in _read(root, "setup.cfg")
    ):
        meta.test_command = "python -m pytest -q"
    elif re.search(r"^test:", makefile, re.M):
        meta.test_command = "make test"
    elif (root / "tox.ini").is_file():
        meta.test_command = "tox"
    elif (root / "noxfile.py").is_file():
        meta.test_command = "nox"
    elif has_tests:
        meta.test_command = "python -m unittest discover"
    if (root / "manage.py").is_file() and meta.test_command.startswith("python -m unittest"):
        meta.test_command = "python manage.py test"
    if "ruff" in tool or "ruff" in deps or (root / "ruff.toml").is_file() or (root / ".ruff.toml").is_file():
        meta.lint_commands += ["ruff check .", "ruff format --check ."]
    elif "flake8" in deps or (root / ".flake8").is_file():
        meta.lint_commands.append("flake8")
    if "black" in tool and "ruff" not in tool:
        meta.lint_commands.append("black --check .")
    if "mypy" in tool or "mypy" in deps or (root / "mypy.ini").is_file():
        meta.lint_commands.append("mypy .")
    if (root / ".pre-commit-config.yaml").is_file():
        meta.lint_commands.append("pre-commit run --all-files")


def _read(root: Path, *names: str) -> str:
    out = []
    for n in names:
        p = root / n
        if p.is_file():
            with contextlib.suppress(OSError):
                out.append(p.read_text(encoding="utf-8", errors="replace")[:200_000])
    return "\n".join(out)


def read_meta(root: Path, *, has_tests: bool, has_conftest: bool) -> ProjectMeta:
    meta = ProjectMeta()
    toml = _from_pyproject(root, meta)
    _from_setup_cfg(root, meta)
    _from_setup_py(root, meta)
    if not meta.build_files and root.name == "src" and root.parent != root:
        # pointed at the src/ folder: the packaging files live one level up
        toml = _from_pyproject(root.parent, meta)
        _from_setup_cfg(root.parent, meta)
        _from_setup_py(root.parent, meta)
        meta.build_files = [f"../{f}" for f in meta.build_files]
    if not meta.name:
        meta.name = root.name
    meta.dependencies = sorted(set(meta.dependencies))
    _commands(root, meta, toml, has_tests, has_conftest)
    return meta
