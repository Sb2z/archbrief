"""Build the repository overview: scan the files, analyse every module, then join what the modules say about
each other (router prefixes, CLI programs, Django ``include``, the internal import graph)."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from archbrief.analyze import ModuleInfo, Route, analyze_module, create_tables
from archbrief.project import ProjectMeta, read_meta
from archbrief.safety import redact
from archbrief.scan import module_name, scan

__all__ = ["FRAMEWORKS", "Overview", "build_overview"]

#: top-level import -> label shown in the summary
FRAMEWORKS = {
    "fastapi": "FastAPI",
    "flask": "Flask",
    "django": "Django",
    "starlette": "Starlette",
    "quart": "Quart",
    "sanic": "Sanic",
    "aiohttp": "aiohttp",
    "sqlalchemy": "SQLAlchemy",
    "sqlmodel": "SQLModel",
    "alembic": "Alembic",
    "peewee": "peewee",
    "tortoise": "Tortoise ORM",
    "pymongo": "PyMongo",
    "redis": "Redis",
    "celery": "Celery",
    "dramatiq": "Dramatiq",
    "huey": "Huey",
    "rq": "RQ",
    "apscheduler": "APScheduler",
    "schedule": "schedule",
    "prefect": "Prefect",
    "airflow": "Airflow",
    "click": "Click",
    "typer": "Typer",
    "pydantic": "Pydantic",
    "pydantic_settings": "pydantic-settings",
    "httpx": "HTTPX",
    "requests": "Requests",
    "jinja2": "Jinja2",
    "pandas": "pandas",
    "numpy": "NumPy",
    "torch": "PyTorch",
    "anthropic": "Anthropic SDK",
    "openai": "OpenAI SDK",
    "mcp": "MCP SDK",
    "streamlit": "Streamlit",
    "gradio": "Gradio",
    "pytest": "pytest",
}
_TEST_DIRS = {"tests", "test", "testing"}
_MIGRATION_PARTS = {"migrations", "alembic", "versions"}
_CRON = re.compile(r"cron:\s*['\"]([^'\"]+)['\"]")
_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=", re.M)


@dataclass
class Overview:
    root: str
    meta: ProjectMeta
    modules: list[ModuleInfo]
    layout: str = ""
    frameworks: list[str] = field(default_factory=list)
    routes: list[dict[str, Any]] = field(default_factory=list)
    programs: list[dict[str, Any]] = field(default_factory=list)
    main_modules: list[str] = field(default_factory=list)
    management: list[dict[str, str]] = field(default_factory=list)  # Django ``manage.py`` commands
    migrations: dict[str, int] = field(default_factory=dict)  # migration folder -> number of modules
    unresolved_includes: int = 0
    tables: list[dict[str, Any]] = field(default_factory=list)
    tasks: list[dict[str, Any]] = field(default_factory=list)
    env_vars: dict[str, list[str]] = field(default_factory=dict)
    imports: dict[str, set[str]] = field(default_factory=dict)  # module -> internal modules it imports
    fan_in: dict[str, int] = field(default_factory=dict)
    cycles: list[list[str]] = field(default_factory=list)
    test_files: int = 0
    test_dirs: list[str] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)
    skipped_large: int = 0
    truncated: bool = False

    @property
    def code_modules(self) -> list[ModuleInfo]:
        return [m for m in self.modules if not m.is_test]

    @property
    def mapped_modules(self) -> list[ModuleInfo]:
        """Code modules without the migrations, which would drown the package map."""
        return [m for m in self.code_modules if _migration_dir(m.path) is None]


def _migration_dir(rel: str) -> str | None:
    """Folder of a Django or Alembic migration, ``None`` for any other module."""
    folder, _, name = rel.rpartition("/")
    last = folder.rsplit("/", 1)[-1]
    if last == "migrations" or (last == "versions" and name != "__init__.py"):
        return folder
    return None


def _is_test(rel: str) -> bool:
    parts = rel.split("/")
    name = parts[-1]
    return (
        any(p in _TEST_DIRS for p in parts[:-1])
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _layout(root: Path, files: list[str]) -> str:
    if (root / "src").is_dir() and any(f.startswith("src/") for f in files):
        return "src layout"
    if any(f.count("/") >= 1 and f.endswith("__init__.py") for f in files):
        return "flat layout"
    return "loose modules"


def _resolve_import_targets(module: str, names: tuple[str, ...], known: set[str]) -> list[str]:
    targets = [f"{module}.{n}" for n in names if f"{module}.{n}" in known]
    if targets:
        return targets
    parts = module.split(".")
    while parts:
        cand = ".".join(parts)
        if cand in known:
            return [cand]
        parts.pop()
    return []


def _tarjan(graph: dict[str, set[str]]) -> list[list[str]]:
    """Strongly connected components with more than one module (iterative Tarjan)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    out: list[list[str]] = []
    counter = 0
    for start in sorted(graph):
        if start in index:
            continue
        work: list[tuple[str, list[str]]] = [(start, sorted(graph.get(start, ())))]
        index[start] = low[start] = counter
        counter += 1
        stack.append(start)
        on_stack.add(start)
        while work:
            node, children = work[-1]
            if children:
                child = children.pop(0)
                if child not in index:
                    index[child] = low[child] = counter
                    counter += 1
                    stack.append(child)
                    on_stack.add(child)
                    work.append((child, sorted(graph.get(child, ()))))
                elif child in on_stack:
                    low[node] = min(low[node], index[child])
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                comp = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    comp.append(w)
                    if w == node:
                        break
                if len(comp) > 1:
                    out.append(sorted(comp))
    return sorted(out, key=lambda c: (-len(c), c))


def _mount_prefix(obj: str, own: dict[str, str], parents: dict[str, tuple[str, str]], sep: str) -> str:
    """Full prefix of a router or CLI group, following ``include_router`` / ``add_typer`` up to the root."""
    chain: list[str] = []
    seen: set[str] = set()
    cur = obj
    while cur not in seen:
        seen.add(cur)
        mine = own.get(cur, "")
        if cur not in parents:
            chain.append(mine)
            break
        parent, prefix = parents[cur]
        if prefix.startswith("!"):  # replaces the child's own prefix
            prefix, mine = prefix[1:], ""
        chain += [mine, prefix]
        cur = parent
    parts = [p for p in reversed(chain) if p]
    if sep == "/":
        return "".join(p.rstrip("/") for p in parts)
    return " ".join(parts)


def _routes(ov: Overview) -> None:
    own: dict[str, str] = {}
    parents: dict[str, tuple[str, str]] = {}
    for m in ov.code_modules:
        for var, (_kind, prefix) in m.web_objects.items():
            own[f"{m.name}.{var}"] = prefix
        for parent, child, prefix in sorted(m.mounts):
            parents.setdefault(child, (parent, prefix))
    # Django: prefix of each urls module from the include() chain
    included: dict[str, str] = {}
    for m in sorted(ov.code_modules, key=lambda x: x.name):
        for prefix, target in m.django_includes:
            included.setdefault(target, f"{m.name}|{prefix}")

    def django_prefix(mod: str, depth: int = 0) -> str:
        if mod not in included or depth > 10:
            return ""
        parent, prefix = included[mod].split("|", 1)
        return django_prefix(parent, depth + 1) + prefix

    def add(m: ModuleInfo, r: Route, path: str) -> None:
        path = re.sub(r"/{2,}", "/", path) or "/"
        ov.routes.append(
            {
                "methods": list(r.methods),
                "path": redact(path),
                "handler": r.handler,
                "module": m.name,
                "line": r.line,
            }
        )

    # Django REST framework: router -> prefixes it is mounted under
    routers: dict[str, list[str]] = defaultdict(list)
    for m in ov.code_modules:
        ov.unresolved_includes += m.unresolved_includes
        for prefix, router in m.django_routers:
            routers[router].append("/" + django_prefix(m.name) + prefix)

    for m in ov.code_modules:
        for r in m.routes:
            if r.owner in routers:
                for mount in routers[r.owner]:
                    add(m, r, mount + r.path)
                continue
            if r.owner:
                path = _mount_prefix(r.owner, own, parents, "/") + r.path
            elif r.methods == ("ANY",):
                path = "/" + django_prefix(m.name) + r.path
            else:
                path = r.path
            add(m, r, path)
    uniq = {(r["path"], *r["methods"], r["module"], r["handler"], r["line"]): r for r in ov.routes}
    ov.routes = sorted(uniq.values(), key=lambda r: (r["path"], r["methods"], r["module"], r["handler"]))


def _programs(ov: Overview) -> None:
    parents: dict[str, tuple[str, str]] = {}
    for m in ov.code_modules:
        for parent, child, prefix in sorted(m.mounts):
            parents.setdefault(child, (parent, prefix))
    by_target: dict[str, list[str]] = defaultdict(list)
    for script, target in sorted(ov.meta.scripts.items()):
        mod, _, attr = target.partition(":")
        attr = attr.split("[", 1)[0].strip()
        by_target[f"{mod.strip()}.{attr}" if attr else mod.strip()].append(script)
        by_target[f"{mod.strip()}:argparse"].append(script)
    mains = {m.name: m for m in ov.code_modules}
    programs: dict[str, dict[str, Any]] = {}
    for m in ov.code_modules:
        for c in m.commands:
            root = c.root
            prefix = ""
            if c.framework != "argparse":
                seen = set()
                while root in parents and root not in seen:
                    seen.add(root)
                    parent, name = parents[root]
                    prefix = f"{name} {prefix}".strip()
                    root = parent
            path = " ".join(p for p in (prefix, *c.path) if p)
            prog = programs.setdefault(
                root, {"root": root, "framework": c.framework, "label": "", "commands": {}, "help": ""}
            )
            if not path:
                prog["help"] = prog["help"] or redact(c.help)
                continue
            prog["commands"].setdefault(path, redact(c.help))
    for root, prog in programs.items():
        mod = root.split(":", 1)[0] if ":" in root else root.rsplit(".", 1)[0]
        scripts = by_target.get(root, [])
        if scripts:
            prog["label"] = ", ".join(sorted(set(scripts)))
        elif mod.endswith(".__main__") or mod == "__main__":
            prog["label"] = f"python -m {mod.removesuffix('.__main__')}"
        elif mod in mains and mains[mod].main_guard:
            prog["label"] = f"python -m {mod}"
        else:
            prog["label"] = root.replace(":argparse", " (argparse)")
        prog["commands"] = [{"command": k, "help": v} for k, v in sorted(prog["commands"].items())]
    ov.programs = sorted(
        (p for p in programs.values() if p["commands"] or p["label"] != p["root"]),
        key=lambda p: (p["label"], p["root"]),
    )
    ov.main_modules = sorted(
        {
            m.name.removesuffix(".__main__")
            for m in ov.code_modules
            if m.main_guard or m.name.endswith(".__main__") or m.name == "__main__"
        }
    )


def _django_project(ov: Overview) -> None:
    for m in ov.code_modules:
        parent, _, command = m.name.rpartition(".")
        if parent.endswith("management.commands") and not command.startswith("_") and m.is_command:
            ov.management.append(
                {"command": command, "module": m.name, "help": redact(m.command_help or m.doc)}
            )
        if (folder := _migration_dir(m.path)) is not None and not m.is_init:
            ov.migrations[folder] = ov.migrations.get(folder, 0) + 1
    ov.management.sort(key=lambda c: (c["command"], c["module"]))
    ov.migrations = dict(sorted(ov.migrations.items()))


def _tables(ov: Overview, root: Path, sql_files: list[str]) -> None:
    seen: set[tuple[str, str]] = set()
    for m in ov.code_modules:
        if _MIGRATION_PARTS.intersection(m.name.split(".")):
            continue
        for t in m.tables:
            key = (t.name.lower(), t.kind)
            if key in seen:
                continue
            seen.add(key)
            ov.tables.append({"name": redact(t.name), "kind": t.kind, "model": t.model, "where": m.name})
    for rel in sql_files:
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for name in create_tables(text):
            if (name.lower(), "sql") in seen or any(name.lower() == k[0] for k in seen):
                continue
            seen.add((name.lower(), "sql"))
            ov.tables.append({"name": redact(name), "kind": "sql", "model": "", "where": rel})
    ov.tables.sort(key=lambda t: (t["name"].lower(), t["kind"]))


def _tasks(ov: Overview, root: Path, workflows: list[str]) -> None:
    for m in ov.code_modules:
        for t in m.tasks:
            ov.tasks.append(
                {"kind": t.kind, "name": redact(t.name), "schedule": redact(t.schedule), "where": m.name}
            )
    for rel in workflows:
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for cron in _CRON.findall(text):
            ov.tasks.append(
                {
                    "kind": "GitHub Actions schedule",
                    "name": rel.rsplit("/", 1)[-1],
                    "schedule": f"cron {cron}",
                    "where": rel,
                }
            )
    uniq = {(t["kind"], t["name"], t["schedule"], t["where"]): t for t in ov.tasks}
    ov.tasks = sorted(uniq.values(), key=lambda t: (t["kind"], t["name"], t["where"]))


def _env(ov: Overview, root: Path, examples: list[str]) -> None:
    found: dict[str, set[str]] = defaultdict(set)
    for m in ov.code_modules:
        for v in m.env_vars:
            found[v].add(m.name)
    for rel in examples:
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for name in _ENV_LINE.findall(text):  # names only: values are never read into the overview
            found[name].add(rel)
    ov.env_vars = {k: sorted(v) for k, v in sorted(found.items())}


def _graph(ov: Overview) -> None:
    known = {m.name for m in ov.modules}
    strict: dict[str, set[str]] = defaultdict(set)
    importers: dict[str, set[str]] = defaultdict(set)
    for m in ov.code_modules:
        for imp in m.imports:
            for target in _resolve_import_targets(imp.module, imp.names, known):
                if target == m.name:
                    continue
                ov.imports.setdefault(m.name, set()).add(target)
                importers[target].add(m.name)
                if imp.top_level and not imp.type_checking:
                    strict[m.name].add(target)
    code = {m.name for m in ov.code_modules}
    ov.fan_in = {k: len(v) for k, v in importers.items() if k in code}
    ov.cycles = _tarjan({k: {t for t in v if t in code} for k, v in strict.items()})


def build_overview(path: Path) -> Overview:
    """Analyse the repository at ``path`` (read only: nothing is executed or imported)."""
    root = path.resolve()
    files = scan(root)
    modules: list[ModuleInfo] = []
    names: set[str] = set()
    for rel in files.python:
        name, is_init = module_name(root, rel)
        if name in names:  # two loose scripts with the same name: fall back to the path
            name = rel[:-3].replace("/", ".")
        names.add(name)
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        modules.append(analyze_module(text, name=name, path=rel, is_init=is_init, is_test=_is_test(rel)))
    modules.sort(key=lambda m: m.name)
    tests = [m for m in modules if m.is_test]
    meta = read_meta(
        root, has_tests=bool(tests), has_conftest=any(m.path.endswith("conftest.py") for m in tests)
    )
    ov = Overview(root=root.name, meta=meta, modules=modules)
    ov.layout = _layout(root, files.python)
    ov.skipped_large = files.skipped_large
    ov.truncated = files.truncated
    ov.test_files = sum(1 for m in tests if m.path.rsplit("/", 1)[-1] != "conftest.py")
    ov.test_dirs = sorted(
        {
            "/".join(m.path.split("/")[: i + 1])
            for m in tests
            for i, p in enumerate(m.path.split("/")[:-1])
            if p in _TEST_DIRS
        }
    )
    ov.test_dirs = [d for d in ov.test_dirs if not any(d.startswith(o + "/") for o in ov.test_dirs)]
    ov.parse_errors = sorted(m.path for m in modules if m.error)
    roots = {i.module.split(".", 1)[0] for m in ov.code_modules for i in m.imports}
    ov.frameworks = sorted({label for key, label in FRAMEWORKS.items() if key in roots and key != "pytest"})
    _routes(ov)
    _programs(ov)
    _django_project(ov)
    _tables(ov, root, files.sql)
    _tasks(ov, root, files.workflows)
    _env(ov, root, files.env_examples)
    _graph(ov)
    return ov
