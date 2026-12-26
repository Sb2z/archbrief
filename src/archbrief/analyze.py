"""Static analysis of one Python module with ``ast`` only: the analysed code is never imported or executed.

For each file: lines of code, first paragraph of the module docstring, imports (module level, deferred, under
``TYPE_CHECKING``), web objects and routes (Flask, FastAPI, Starlette, Quart, Sanic, Django ``urls.py``), CLI
commands (argparse, click, typer), database tables (SQLAlchemy, SQLModel, Django models, ``Table(...)``, raw
``CREATE TABLE``), background tasks and schedules (Celery, Dramatiq, Huey, RQ, Prefect, APScheduler,
``schedule``), environment variable names (never values) and the ``__main__`` guard.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

__all__ = ["ModuleInfo", "analyze_module", "count_loc", "create_tables", "summarize_doc"]

HTTP_METHODS = {
    "get": "GET",
    "post": "POST",
    "put": "PUT",
    "delete": "DELETE",
    "patch": "PATCH",
    "options": "OPTIONS",
    "head": "HEAD",
    "websocket": "WS",
}
#: constructor name -> kind of web object
WEB_FACTORIES = {
    "FastAPI": "app",
    "Flask": "app",
    "Quart": "app",
    "Sanic": "app",
    "Starlette": "app",
    "APIRouter": "router",
    "Blueprint": "router",
}
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{1,80}$")
_CREATE_TABLE = re.compile(
    r"\bCREATE\s+(?:TEMP(?:ORARY)?\s+|VIRTUAL\s+|UNLOGGED\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?"
    r"(?:[`\"\[]?[A-Za-z_][A-Za-z0-9_]*[`\"\]]?\.)?"
    r"(?P<quote>[`\"\[]?)(?P<name>[A-Za-z_][A-Za-z0-9_]*)[`\"\]]?"
    r"\s*(?:\(|AS\b|USING\b|LIKE\b|PARTITION\b)",
    re.I,
)
#: never a table name unless quoted: prose such as "CREATE TABLE and (then) ..."
_SQL_WORDS = {"and", "as", "for", "if", "in", "is", "like", "not", "on", "or", "select", "statement", "with"}
#: ``except A, B:`` without parentheses (Python 3.14), a syntax error for the older ``ast`` running us
_BARE_EXCEPT = re.compile(r"^([ \t]*except\*?[ \t]+)([^:()#\n]+,[^:()#\n]+?)([ \t]*:)", re.M)
_TASK_ROOTS = {
    "celery": "celery",
    "dramatiq": "dramatiq",
    "huey": "huey",
    "rq": "rq",
    "prefect": "prefect",
    "arq": "arq",
}


def count_loc(text: str) -> int:
    """Lines of code: non-blank lines that are not only a comment."""
    return sum(1 for line in text.splitlines() if (s := line.strip()) and not s.startswith("#"))


def summarize_doc(doc: str | None, length: int = 160) -> str:
    """First paragraph of a docstring on one line, without reST double backquotes, bounded."""
    if not doc:
        return ""
    para = doc.strip().split("\n\n", 1)[0]
    text = " ".join(para.split()).replace("``", "`")
    if len(text) > length:
        text = text[: length - 3].rsplit(" ", 1)[0] + "..."
    return text


def create_tables(text: str) -> list[str]:
    """Table names created by raw SQL in ``text``."""
    return [
        m["name"] for m in _CREATE_TABLE.finditer(text) if m["quote"] or m["name"].lower() not in _SQL_WORDS
    ]


def _parse(text: str, path: str) -> ast.Module:
    try:
        return ast.parse(text, filename=path)
    except SyntaxError:
        fixed = _BARE_EXCEPT.sub(r"\1(\2)\3", text)
        if fixed == text:
            raise
        return ast.parse(fixed, filename=path)


@dataclass
class Import:
    module: str  # absolute module (``from a.b import c`` -> ``a.b``)
    names: tuple[str, ...]
    line: int
    top_level: bool
    type_checking: bool


@dataclass
class Route:
    methods: tuple[str, ...]
    path: str
    handler: str
    owner: str  # full name of the web object (``pkg.api.router``); "" for Django / Starlette lists
    line: int


@dataclass
class Command:
    framework: str  # argparse | click | typer
    root: str  # key of the program: object full name, or ``module:argparse``
    path: tuple[str, ...]
    help: str
    line: int


@dataclass
class Table:
    name: str
    kind: str  # sqlalchemy | sqlmodel | django | sqlalchemy-core | sql
    model: str  # class name, "" for raw SQL
    line: int


@dataclass
class Task:
    kind: str  # celery task, apscheduler job, ...
    name: str
    schedule: str
    line: int


@dataclass
class ModuleInfo:
    name: str
    path: str
    is_init: bool
    is_test: bool = False
    loc: int = 0
    doc: str = ""
    functions: int = 0
    classes: int = 0
    imports: list[Import] = field(default_factory=list)
    aliases: dict[str, str] = field(default_factory=dict)
    web_objects: dict[str, tuple[str, str]] = field(default_factory=dict)  # var -> (kind, prefix)
    routes: list[Route] = field(default_factory=list)
    #: (parent full name, child full name or dotted reference, prefix) for routers, blueprints and sub CLIs
    mounts: list[tuple[str, str, str]] = field(default_factory=list)
    django_includes: list[tuple[str, str]] = field(default_factory=list)  # (prefix, target module)
    #: Django REST framework routers mounted in this ``urls`` module: (prefix, router full name)
    django_routers: list[tuple[str, str]] = field(default_factory=list)
    unresolved_includes: int = 0  # ``include(...)`` of something only known at run time
    commands: list[Command] = field(default_factory=list)
    cli_objects: dict[str, str] = field(
        default_factory=dict
    )  # var/func -> framework (click group, typer app)
    tables: list[Table] = field(default_factory=list)
    tasks: list[Task] = field(default_factory=list)
    env_vars: set[str] = field(default_factory=set)
    main_guard: bool = False
    is_command: bool = False  # defines a Django management ``Command``
    command_help: str = ""
    error: str | None = None


def _dotted(n: ast.AST) -> str | None:
    """``a.b.c`` for ``Attribute(Attribute(Name a, b), c)``."""
    parts = []
    while isinstance(n, ast.Attribute):
        parts.append(n.attr)
        n = n.value
    if isinstance(n, ast.Name):
        parts.append(n.id)
        return ".".join(reversed(parts))
    return None


def _str(n: ast.AST | None) -> str | None:
    return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None


def _kw(call: ast.Call, name: str) -> ast.AST | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def _strings(n: ast.AST | None) -> list[str]:
    if isinstance(n, ast.List | ast.Tuple | ast.Set):
        return [v for e in n.elts if (v := _str(e))]
    return []


def _path_text(n: ast.AST | None, constants: dict[str, str]) -> str | None:
    """Text of a path or prefix; what is only known at run time becomes ``${expression}``.

    A wrong path is worse than an incomplete one: ``prefix=settings.API_V1_STR`` gives
    ``${settings.API_V1_STR}`` instead of silently dropping the prefix.
    """
    if (text := _str(n)) is not None:
        return text
    if isinstance(n, ast.JoinedStr):
        parts = [_path_text(v.value if isinstance(v, ast.FormattedValue) else v, constants) for v in n.values]
        return "".join(p if p is not None else "${...}" for p in parts)
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        left, right = _path_text(n.left, constants), _path_text(n.right, constants)
        return None if left is None or right is None else left + right
    if name := _dotted(n) if n is not None else None:
        return constants.get(name, "${" + name + "}")
    return None


def _regex_path(route: str) -> str:
    """Django ``re_path`` pattern without its anchors, so that it can be joined to a prefix."""
    return route.removeprefix("^").removesuffix("$")


def _package_of(name: str, is_init: bool) -> str:
    if is_init:
        return name
    return name.rsplit(".", 1)[0] if "." in name else ""


def _resolve_relative(module: str | None, level: int, package: str) -> str | None:
    if level == 0:
        return module
    parts = package.split(".") if package else []
    if level - 1 > len(parts):
        return None
    base = parts[: len(parts) - (level - 1)]
    if module:
        base.append(module)
    return ".".join(base) or None


def _short(text: str, length: int = 90) -> str:
    t = " ".join(text.split())
    return t if len(t) <= length else t[: length - 3].rsplit(" ", 1)[0] + "..."


def _schedule_text(call: ast.Call, skip_first: bool = False) -> str:
    """Readable trigger of a scheduler call: ``cron hour=3 minute=0`` (constants only)."""
    parts: list[str] = []
    args = call.args[1:] if skip_first else call.args
    for a in args:
        if (s := _str(a)) is not None and len(s) <= 40:
            parts.append(s)
    for k in call.keywords:
        if k.arg in ("id", "name", "args", "kwargs", "replace_existing", "func", "misfire_grace_time"):
            continue
        if isinstance(k.value, ast.Constant) and isinstance(k.value.value, str | int | float):
            parts.append(f"{k.arg}={k.value.value}")
        elif k.arg == "trigger" and isinstance(k.value, ast.Call):
            parts.append((_dotted(k.value.func) or "trigger").rsplit(".", 1)[-1])
    return _short(" ".join(str(p) for p in parts), 60)


class _Visitor(ast.NodeVisitor):
    def __init__(self, info: ModuleInfo, package: str) -> None:
        self.info = info
        self.package = package
        self.funcs: list[str] = []
        self.classes: list[str] = []
        self.type_checking = 0
        self.params: list[set[str]] = []
        #: argparse variables: name -> ("parser" | "sub", command path)
        self.argparse: dict[str, tuple[str, tuple[str, ...]]] = {}
        self.env_objects: set[str] = set()
        self.done: set[int] = set()  # calls already handled (Starlette Mount children, Django include)
        self.is_urls = info.name.rsplit(".", 1)[-1] == "urls"
        self.argparse_root = f"{info.name}:argparse"
        self.constants: dict[str, str] = {}  # module level ``NAME = "text"``
        self.url_calls: list[ast.Call] = []  # path() / re_path() / url() calls of a Django urls module
        self.url_lists: dict[str, list[ast.expr]] = {}  # module level lists of a Django urls module
        self.drf_routers: set[str] = set()
        self.class_prefix: list[str | None] = []  # Flask-AppBuilder ``route_base`` / ``resource_name``

    # --- helpers ---
    def resolve(self, name: str | None) -> str | None:
        """Dotted name resolved through the imports (``fapi.APIRouter`` -> ``fastapi.APIRouter``)."""
        if not name:
            return None
        head, _, rest = name.partition(".")
        if head in self.info.aliases:
            base = self.info.aliases[head]
            return f"{base}.{rest}" if rest else base
        return name

    def qual(self, name: str) -> str:
        """Full name of a reference: imported names are resolved, local names get the module prefix."""
        head = name.partition(".")[0]
        if head in self.info.aliases:
            return self.resolve(name) or name
        return f"{self.info.name}.{name}"

    def roots(self) -> set[str]:
        return {i.module.split(".", 1)[0] for i in self.info.imports}

    @property
    def top(self) -> bool:
        return not self.funcs and not self.classes

    # --- scope ---
    def visit_If(self, node: ast.If) -> None:
        test = _dotted(node.test)
        if test in ("TYPE_CHECKING", "typing.TYPE_CHECKING"):
            self.type_checking += 1
            for n in node.body:
                self.visit(n)
            self.type_checking -= 1
            for n in node.orelse:
                self.visit(n)
            return
        if (
            isinstance(node.test, ast.Compare)
            and _dotted(node.test.left) == "__name__"
            and any(_str(c) == "__main__" for c in node.test.comparators)
        ):
            self.info.main_guard = True
        self.generic_visit(node)

    def _import(self, node: ast.Import | ast.ImportFrom) -> None:
        top = not self.funcs
        tc = self.type_checking > 0
        if isinstance(node, ast.Import):
            for a in node.names:
                self.info.imports.append(Import(a.name, (), node.lineno, top, tc))
                if a.asname:
                    self.info.aliases[a.asname] = a.name
                else:
                    head = a.name.split(".", 1)[0]
                    self.info.aliases.setdefault(head, head)
            return
        module = _resolve_relative(node.module, node.level, self.package)
        if module is None:
            return
        self.info.imports.append(Import(module, tuple(a.name for a in node.names), node.lineno, top, tc))
        for a in node.names:
            if a.name != "*":
                self.info.aliases[a.asname or a.name] = f"{module}.{a.name}"

    visit_Import = _import  # type: ignore[assignment]
    visit_ImportFrom = _import  # type: ignore[assignment]

    # --- functions and their decorators ---
    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if self.top:
            self.info.functions += 1
        for d in node.decorator_list:
            self._decorator(node, d)
        self.funcs.append(node.name)
        self.params.append({a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)})
        saved = dict(self.argparse)
        for n in node.body:
            self.visit(n)
        self.argparse = saved
        self.params.pop()
        self.funcs.pop()

    visit_FunctionDef = _function  # type: ignore[assignment]
    visit_AsyncFunctionDef = _function  # type: ignore[assignment]

    def _decorator(self, node: ast.FunctionDef | ast.AsyncFunctionDef, d: ast.expr) -> None:
        call = d if isinstance(d, ast.Call) else None
        name = _dotted(call.func if call else d) or ""
        if not name:
            return
        resolved = self.resolve(name) or name
        last = name.rsplit(".", 1)[-1]
        obj = name.rsplit(".", 1)[0] if "." in name else None
        doc = summarize_doc(ast.get_docstring(node), 90)
        if call is not None and obj is not None and "." not in obj and self._route(node, call, obj, last):
            return
        if call is not None and last == "expose" and self.class_prefix and self._expose(node, call):
            return
        if self._cli(node, call, name, resolved, last, obj, doc):
            return
        self._task(node, call, resolved, last, obj)

    def _route(self, node: ast.AST, call: ast.Call, obj: str, last: str) -> bool:
        if last not in HTTP_METHODS and last not in ("route", "api_route", "websocket_route"):
            return False
        arg = call.args[0] if call.args else (_kw(call, "path") or _kw(call, "rule") or _kw(call, "uri"))
        path = _path_text(arg, self.constants)
        if path is None or not (
            path.startswith(("/", "${")) or (path == "" and obj in self.info.web_objects)
        ):
            return False
        if last in HTTP_METHODS:
            methods: tuple[str, ...] = (HTTP_METHODS[last],)
        elif last == "websocket_route":
            methods = ("WS",)
        else:
            methods = tuple(sorted({m.upper() for m in _strings(_kw(call, "methods"))})) or ("GET",)
        handler = getattr(node, "name", "?")
        self.info.routes.append(Route(methods, path, handler, self.qual(obj), call.lineno))
        return True

    def _expose(self, node: ast.AST, call: ast.Call) -> bool:
        """Flask-AppBuilder: ``@expose("/x")`` in a view class with ``route_base`` or ``resource_name``."""
        path = _path_text(call.args[0] if call.args else _kw(call, "url"), self.constants)
        base = self.class_prefix[-1]
        if path is None or base is None:
            return False
        methods = tuple(sorted({m.upper() for m in _strings(_kw(call, "methods"))})) or ("GET",)
        self.info.routes.append(Route(methods, base + path, getattr(node, "name", "?"), "", call.lineno))
        return True

    def _cli(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        call: ast.Call | None,
        name: str,
        resolved: str,
        last: str,
        obj: str | None,
        doc: str,
    ) -> bool:
        if last not in ("command", "group"):
            return False
        explicit = _str(call.args[0]) if call is not None and call.args else None
        if call is not None and explicit is None:
            explicit = _str(_kw(call, "name"))
        cmd = explicit or node.name.replace("_", "-")
        help_text = (_str(_kw(call, "help")) if call is not None else None) or doc
        full = f"{self.info.name}.{node.name}"
        if resolved in ("click.command", "click.group"):
            self.info.cli_objects[node.name] = "click"
            self.info.commands.append(Command("click", full, (), help_text, node.lineno))
            return True
        if obj is None or "." in obj:
            return False
        framework = self.info.cli_objects.get(obj)
        if framework is None:
            if obj not in self.info.aliases:
                return False
            framework = "typer" if "typer" in self.roots() else "click" if "click" in self.roots() else ""
            if not framework:
                return False
        root = self.qual(obj)
        self.info.commands.append(Command(framework, root, (cmd,), help_text, node.lineno))
        if last == "group":
            self.info.cli_objects[node.name] = framework
            self.info.mounts.append((root, full, cmd))
        return True

    def _task(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        call: ast.Call | None,
        resolved: str,
        last: str,
        obj: str | None,
    ) -> None:
        root = resolved.split(".", 1)[0]
        roots = self.roots()
        name = (_str(_kw(call, "name")) if call is not None else None) or node.name
        if last == "shared_task" or resolved == "celery.shared_task":
            self.info.tasks.append(Task("celery task", name, "", node.lineno))
        elif last in ("periodic_task", "db_periodic_task"):
            sched = ""
            if call is not None and call.args and isinstance(call.args[0], ast.Call):
                sched = _schedule_text(call.args[0])
            kind = "huey periodic task" if "huey" in roots else "periodic task"
            self.info.tasks.append(Task(kind, name, sched, node.lineno))
        elif last in ("task", "db_task") and obj is not None:
            kind = "huey task" if "huey" in roots else "celery task" if "celery" in roots else "task"
            self.info.tasks.append(Task(kind, name, "", node.lineno))
        elif resolved in ("dramatiq.actor", "dramatiq.Actor") or (last == "actor" and "dramatiq" in roots):
            self.info.tasks.append(Task("dramatiq actor", name, "", node.lineno))
        elif root == "prefect" and last in ("flow", "task"):
            self.info.tasks.append(Task(f"prefect {last}", name, "", node.lineno))
        elif root == "rq" and last == "job":
            self.info.tasks.append(Task("rq job", name, "", node.lineno))
        elif last == "scheduled_job" and call is not None:
            self.info.tasks.append(Task("apscheduler job", name, _schedule_text(call), node.lineno))
        elif root in _TASK_ROOTS and last in ("task", "actor"):
            self.info.tasks.append(Task(f"{_TASK_ROOTS[root]} task", name, "", node.lineno))

    # --- classes: tables and settings ---
    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        if self.top:
            self.info.classes += 1
        bases = [_dotted(b) or "" for b in node.bases]
        base_last = {b.rsplit(".", 1)[-1] for b in bases}
        attrs: dict[str, str] = {}
        django_fields = 0
        meta: dict[str, object] = {}
        for n in node.body:
            if (
                isinstance(n, ast.Assign)
                and len(n.targets) == 1
                and isinstance(n.targets[0], ast.Name)
                and (v := _str(n.value)) is not None
            ):
                attrs[n.targets[0].id] = v
            value = getattr(n, "value", None)
            if isinstance(n, ast.Assign | ast.AnnAssign) and isinstance(value, ast.Call):
                fn = _dotted(value.func) or ""
                if fn.startswith("models.") and (fn.endswith("Field") or fn.endswith("Key")):
                    django_fields += 1
            if isinstance(n, ast.ClassDef) and n.name == "Meta":
                for m in n.body:
                    if (
                        isinstance(m, ast.Assign)
                        and len(m.targets) == 1
                        and isinstance(m.targets[0], ast.Name)
                        and isinstance(m.value, ast.Constant)
                    ):
                        meta[m.targets[0].id] = m.value.value
        is_sqlmodel = any(k.arg == "table" and getattr(k.value, "value", None) is True for k in node.keywords)
        if "__tablename__" in attrs:
            kind = "sqlmodel" if is_sqlmodel else "sqlalchemy"
            self.info.tables.append(Table(attrs["__tablename__"], kind, node.name, node.lineno))
        elif is_sqlmodel:
            self.info.tables.append(Table(node.name.lower(), "sqlmodel", node.name, node.lineno))
        elif (
            (any(b.endswith("models.Model") for b in bases) or django_fields)
            and not meta.get("abstract")
            and not meta.get("proxy")
        ):
            table = meta.get("db_table")
            if not isinstance(table, str):
                table = f"{self._django_app()}_{node.name.lower()}"
            self.info.tables.append(Table(table, "django", node.name, node.lineno))
        if node.name == "Command":
            self.info.is_command = True
            self.info.command_help = _short(attrs.get("help", ""))
        if "BaseSettings" in base_last:
            self._settings(node)
        self.classes.append(node.name)
        self.class_prefix.append(self._appbuilder_base(attrs))
        self.generic_visit(node)
        self.class_prefix.pop()
        self.classes.pop()

    def _appbuilder_base(self, attrs: dict[str, str]) -> str | None:
        if "flask_appbuilder" not in self.roots():
            return None
        if "route_base" in attrs:
            return attrs["route_base"]
        if "resource_name" in attrs:
            return f"/api/{attrs.get('version', 'v1')}/{attrs['resource_name']}"
        return None

    def _django_app(self) -> str:
        parts = self.info.name.split(".")
        if "models" in parts and parts.index("models") > 0:
            return parts[parts.index("models") - 1]
        return parts[-2] if len(parts) > 1 else parts[0]

    def _settings(self, node: ast.ClassDef) -> None:
        """Fields of a pydantic ``BaseSettings`` class: ``<PREFIX><FIELD>`` and declared aliases (names only)."""
        prefix = ""
        for n in node.body:
            if (
                isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "model_config" for t in n.targets)
                and isinstance(n.value, ast.Call | ast.Dict)
            ):
                if isinstance(n.value, ast.Call):
                    prefix = _str(_kw(n.value, "env_prefix")) or ""
                else:
                    for k, v in zip(n.value.keys, n.value.values, strict=False):
                        if _str(k) == "env_prefix":
                            prefix = _str(v) or ""
            if isinstance(n, ast.ClassDef) and n.name == "Config":
                for m in n.body:
                    if isinstance(m, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id == "env_prefix" for t in m.targets
                    ):
                        prefix = _str(m.value) or ""
        for n in node.body:
            if not isinstance(n, ast.AnnAssign) or not isinstance(n.target, ast.Name):
                continue
            if n.target.id.startswith("_") or n.target.id == "model_config":
                continue
            aliases: list[str] = []
            if isinstance(n.value, ast.Call):
                for sub in ast.walk(n.value):
                    if isinstance(sub, ast.Call):
                        aliases += [v for a in sub.args if (v := _str(a)) and ENV_NAME.match(v)]
                        for k in ("alias", "validation_alias", "env"):
                            if (v := _str(_kw(sub, k))) and ENV_NAME.match(v.upper()):
                                aliases.append(v.upper())
            if aliases:
                self.info.env_vars.update(aliases)
            else:
                self.info.env_vars.add((prefix + n.target.id).upper())

    # --- assignments ---
    def visit_Assign(self, node: ast.Assign) -> None:
        if len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and isinstance(node.value, ast.Call):
                self._assign(target.id, node.value)
            if self.top and isinstance(target, ast.Name):
                if (text := _str(node.value)) is not None:
                    self.constants[target.id] = text
                self.url_lists[target.id] = [node.value]
            label = _dotted(target) or ""
            if isinstance(node.value, ast.Dict) and label.rsplit(".", 1)[-1].lower() in (
                "beat_schedule",
                "celery_beat_schedule",
                "celerybeat_schedule",
            ):
                self._beat(node.value)
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if self.top and isinstance(node.target, ast.Name) and isinstance(node.op, ast.Add):
            self.url_lists.setdefault(node.target.id, []).append(node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if self.top and isinstance(node.target, ast.Name) and node.value is not None:
            self.url_lists[node.target.id] = [node.value]
        if isinstance(node.target, ast.Name) and isinstance(node.value, ast.Call):
            self._assign(node.target.id, node.value)
        self.generic_visit(node)

    def _beat(self, d: ast.Dict) -> None:
        for k, v in zip(d.keys, d.values, strict=False):
            key = _str(k)
            if key is None or not isinstance(v, ast.Dict):
                continue
            task, sched = "", ""
            for kk, vv in zip(v.keys, v.values, strict=False):
                if _str(kk) == "task":
                    task = _str(vv) or ""
                elif _str(kk) == "schedule":
                    if isinstance(vv, ast.Call):
                        sched = f"{(_dotted(vv.func) or '').rsplit('.', 1)[-1]} {_schedule_text(vv)}".strip()
                    elif isinstance(vv, ast.Constant) and isinstance(vv.value, int | float):
                        sched = f"every {vv.value}s"
            label = f"{key} ({task})" if task else key
            self.info.tasks.append(Task("celery beat", label, sched, d.lineno))

    def _prefix(self, call: ast.Call) -> str:
        return _path_text(_kw(call, "prefix") or _kw(call, "url_prefix"), self.constants) or ""

    def _assign(self, var: str, call: ast.Call) -> None:
        name = _dotted(call.func) or ""
        resolved = self.resolve(name) or name
        last = name.rsplit(".", 1)[-1]
        if last in WEB_FACTORIES and not resolved.startswith("typer"):
            prefix = self._prefix(call)
            self.info.web_objects[var] = (WEB_FACTORIES[last], prefix)
            return
        if last.endswith("Router") and self.top and not call.args:
            self.drf_routers.add(var)
        if resolved in ("typer.Typer",) or (last == "Typer" and "typer" in self.roots()):
            self.info.cli_objects[var] = "typer"
            self.info.commands.append(Command("typer", self.qual(var), (), "", call.lineno))
            return
        if resolved in ("click.Group", "click.group"):
            self.info.cli_objects[var] = "click"
            return
        if last == "Env" or resolved in ("environs.Env", "environ.Env"):
            self.env_objects.add(var)
            return
        if last == "ArgumentParser":
            self.argparse[var] = ("parser", ())
            if not any(c.root == self.argparse_root and not c.path for c in self.info.commands):
                desc = _str(_kw(call, "description")) or ""
                self.info.commands.append(
                    Command("argparse", self.argparse_root, (), _short(desc), call.lineno)
                )
            return
        if isinstance(call.func, ast.Attribute):
            receiver = _dotted(call.func.value)
            if last == "add_subparsers" and receiver:
                parent = self._argparse(receiver)
                if parent:
                    self.argparse[var] = ("sub", parent[1])
            elif last == "add_parser" and receiver:
                path = self._subcommand(receiver, call)
                if path is not None:
                    self.argparse[var] = ("parser", path)
                    self.done.add(id(call))

    def _argparse(self, receiver: str) -> tuple[str, tuple[str, ...]] | None:
        if receiver in self.argparse:
            return self.argparse[receiver]
        if self.params and receiver in self.params[-1]:
            return ("sub", ())  # subparsers received as a parameter: attached to the main program
        return None

    def _subcommand(self, receiver: str, call: ast.Call) -> tuple[str, ...] | None:
        parent = self._argparse(receiver)
        cmd = _str(call.args[0] if call.args else _kw(call, "name"))
        if parent is None or parent[0] != "sub" or not cmd:
            return None
        path = (*parent[1], cmd)
        help_text = _str(_kw(call, "help")) or _str(_kw(call, "description")) or ""
        if not any(c.root == self.argparse_root and c.path == path for c in self.info.commands):
            self.info.commands.append(
                Command("argparse", self.argparse_root, path, _short(help_text), call.lineno)
            )
        return path

    # --- calls ---
    def visit_Call(self, node: ast.Call) -> None:
        if id(node) in self.done:
            self.generic_visit(node)
            return
        name = _dotted(node.func)
        resolved = self.resolve(name) or ""
        if isinstance(node.func, ast.Attribute):
            last = node.func.attr
            receiver = _dotted(node.func.value)
        else:
            last = name or ""
            receiver = None
        if receiver and last == "add_parser":
            self._subcommand(receiver, node)
        elif receiver and last in ("include_router", "register_blueprint", "add_typer") and node.args:
            child = _dotted(node.args[0])
            if child:
                prefix = self._prefix(node)
                if last == "register_blueprint" and prefix:
                    prefix = "!" + prefix  # Flask: url_prefix given at registration replaces the blueprint's
                if last == "add_typer":
                    prefix = _str(_kw(node, "name")) or ""
                    if prefix:
                        self.info.commands.append(
                            Command("typer", self.qual(receiver), (prefix,), "", node.lineno)
                        )
                self.info.mounts.append((self.qual(receiver), self.qual(child), prefix))
        elif receiver and last == "add_command" and node.args and receiver in self.info.cli_objects:
            child = _dotted(node.args[0])
            if child:
                cmd = _str(_kw(node, "name")) or child.rsplit(".", 1)[-1].replace("_", "-")
                self.info.commands.append(Command("click", self.qual(receiver), (cmd,), "", node.lineno))
                self.info.mounts.append((self.qual(receiver), self.qual(child), cmd))
        elif receiver and "." not in receiver and last in ("add_url_rule", "add_api_route", "add_route"):
            self._call_route(node, receiver, last)
        elif last in ("Route", "WebSocketRoute", "Mount", "Host") and (
            resolved.startswith("starlette") or resolved.startswith("fastapi") or name in ("Route", "Mount")
        ):
            self._starlette(node, "")
        elif self.is_urls and last in ("path", "re_path", "url") and node.args:
            self.url_calls.append(node)
        elif receiver in self.drf_routers and last == "register" and len(node.args) >= 2:
            if (route := _path_text(node.args[0], self.constants)) is not None:
                handler = (_dotted(node.args[1]) or "?").rsplit(".", 1)[-1]
                path = f"/{_regex_path(route)}/".replace("//", "/")
                self.info.routes.append(Route(("ANY",), path, handler, self.qual(receiver), node.lineno))
        elif last == "Table" and len(node.args) >= 2 and (t := _str(node.args[0])):
            self.info.tables.append(Table(t, "sqlalchemy-core", "", node.lineno))
        self._tasks_call(node, name or "", resolved, last, receiver)
        self._env_call(node, name or "", resolved, last, receiver)
        self.generic_visit(node)

    def _call_route(self, node: ast.Call, receiver: str, last: str) -> None:
        path = _str(node.args[0]) if node.args else _str(_kw(node, "path")) or _str(_kw(node, "rule"))
        if path is None or not path.startswith("/"):
            return
        handler_node = _kw(node, "view_func") or _kw(node, "endpoint")
        if handler_node is None and len(node.args) >= 2:
            handler_node = node.args[1 if last != "add_url_rule" else min(2, len(node.args) - 1)]
        handler = (_dotted(handler_node) or "?") if handler_node is not None else "?"
        methods = tuple(sorted({m.upper() for m in _strings(_kw(node, "methods"))})) or ("GET",)
        self.info.routes.append(
            Route(methods, path, handler.rsplit(".", 1)[-1], self.qual(receiver), node.lineno)
        )

    def _starlette(self, node: ast.Call, prefix: str) -> None:
        self.done.add(id(node))
        kind = (_dotted(node.func) or "").rsplit(".", 1)[-1]
        path = _str(node.args[0]) if node.args else _str(_kw(node, "path"))
        if path is None:
            return
        if kind in ("Mount", "Host"):
            routes = _kw(node, "routes")
            if routes is None and len(node.args) >= 3:
                routes = node.args[2]
            if isinstance(routes, ast.List | ast.Tuple):
                for e in routes.elts:
                    if isinstance(e, ast.Call):
                        self._starlette(e, prefix + path.rstrip("/"))
            return
        endpoint = node.args[1] if len(node.args) >= 2 else _kw(node, "endpoint")
        handler = (_dotted(endpoint) or "?").rsplit(".", 1)[-1] if endpoint is not None else "?"
        if kind == "WebSocketRoute":
            methods: tuple[str, ...] = ("WS",)
        else:
            methods = tuple(sorted({m.upper() for m in _strings(_kw(node, "methods"))})) or ("GET",)
        self.info.routes.append(Route(methods, prefix + path, handler, "", node.lineno))

    def django_urls(self) -> None:
        """Routes of a Django ``urls`` module, once every list and import of the module is known.

        ``urlpatterns`` is followed through nested ``include([...])`` lists, lists held in a local variable and
        ``router.urls``. Calls it does not reach (``urlpatterns.append(...)``, a list that another module
        includes) are then reported without a local prefix.
        """
        if not self.is_urls:
            return
        for value in self.url_lists.get("urlpatterns", []):
            self._url_list(value, "", ("urlpatterns",))
        for call in self.url_calls:
            if id(call) not in self.done:
                self._django_path(call, "", ())

    def _url_list(self, node: ast.expr, prefix: str, seen: tuple[str, ...]) -> bool:
        """Follow a list of URL patterns; ``False`` when it cannot be read statically."""
        if isinstance(node, ast.List | ast.Tuple):
            for e in node.elts:
                if isinstance(e, ast.Starred):
                    self._url_list(e.value, prefix, seen)
                elif (
                    isinstance(e, ast.Call)
                    and e.args
                    and (_dotted(e.func) or "").rsplit(".", 1)[-1] in ("path", "re_path", "url")
                ):
                    self._django_path(e, prefix, seen)
            return True
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left = self._url_list(node.left, prefix, seen)
            return self._url_list(node.right, prefix, seen) or left
        if isinstance(node, ast.Call) and (_dotted(node.func) or "").endswith("i18n_patterns"):
            return self._url_list(ast.List(elts=node.args), prefix, seen)
        name = _dotted(node)
        if name is None:
            return False
        if name.endswith(".urls") and name.count(".") == 1:
            router = name.removesuffix(".urls")
            if router in self.drf_routers or router in self.info.aliases:
                self.info.django_routers.append((prefix, self.qual(router)))
                return True
        if name in self.url_lists and name not in seen:
            found = [self._url_list(v, prefix, (*seen, name)) for v in self.url_lists[name]]
            return any(found)
        return False

    def _django_path(self, node: ast.Call, prefix: str, seen: tuple[str, ...]) -> None:
        self.done.add(id(node))
        route = _path_text(node.args[0], self.constants)
        if isinstance(node.args[0], ast.Call) and node.args[0].args:  # _("translated/path/")
            route = _str(node.args[0].args[0])
        if route is None:
            return
        route = prefix + _regex_path(route)
        target = node.args[1] if len(node.args) >= 2 else _kw(node, "view")
        if isinstance(target, ast.Call) and (_dotted(target.func) or "").endswith("include"):
            if target.args:
                self._django_include(target.args[0], route, seen)
            return
        # decorators around the view: login_required(ensure_csrf_cookie(View.as_view()))
        while (
            isinstance(target, ast.Call)
            and target.args
            and not (_dotted(target.func) or "").endswith(".as_view")
        ):
            target = target.args[0]
        view = target.func if isinstance(target, ast.Call) else target
        handler = ((_dotted(view) if view is not None else None) or "?").removesuffix(".as_view")
        handler = handler if handler.endswith("site.urls") else handler.rsplit(".", 1)[-1]
        self.info.routes.append(Route(("ANY",), route, handler, "", node.lineno))

    def _django_include(self, arg: ast.expr, prefix: str, seen: tuple[str, ...]) -> None:
        if isinstance(arg, ast.Tuple) and arg.elts:  # include((patterns, app_name))
            arg = arg.elts[0]
        if module := _str(arg):
            self.info.django_includes.append((prefix, module))
        elif self._url_list(arg, prefix, seen):
            return
        elif (name := _dotted(arg)) and name.partition(".")[0] in self.info.aliases:
            self.info.django_includes.append((prefix, self.resolve(name) or name))
        else:
            self.info.unresolved_includes += 1

    def _tasks_call(self, node: ast.Call, name: str, resolved: str, last: str, receiver: str | None) -> None:
        if last == "add_job" and receiver and (node.args or _kw(node, "func") is not None):
            func = node.args[0] if node.args else _kw(node, "func")
            label = (_dotted(func) or _str(func) or "?").rsplit(".", 1)[-1].rsplit(":", 1)[-1]
            self.info.tasks.append(
                Task("apscheduler job", label, _schedule_text(node, skip_first=True), node.lineno)
            )
        elif last == "do" and isinstance(node.func, ast.Attribute) and node.args:
            chain: list[str] = []
            n: ast.AST = node.func.value
            every = False
            while True:
                if isinstance(n, ast.Call):
                    fn = n.func
                    label = fn.attr if isinstance(fn, ast.Attribute) else _dotted(fn) or ""
                    args = " ".join(str(a.value) for a in n.args if isinstance(a, ast.Constant))
                    chain.append(f"{label} {args}".strip())
                    if label.endswith("every"):
                        every = True
                        break
                    n = fn.value if isinstance(fn, ast.Attribute) else fn
                elif isinstance(n, ast.Attribute):
                    chain.append(n.attr)
                    n = n.value
                else:
                    break
            if every:
                job = (_dotted(node.args[0]) or "?").rsplit(".", 1)[-1]
                text = " ".join(reversed(chain)).replace("schedule.", "")
                self.info.tasks.append(Task("schedule job", job, _short(text, 60), node.lineno))
        elif last == "enqueue" and receiver and "rq" in self.roots() and node.args:
            job = (_dotted(node.args[0]) or _str(node.args[0]) or "?").rsplit(".", 1)[-1]
            self.info.tasks.append(Task("rq job (enqueued)", job, "", node.lineno))

    def _env_call(self, node: ast.Call, name: str, resolved: str, last: str, receiver: str | None) -> None:
        if not node.args:
            return
        key = _str(node.args[0])
        if key is None or not ENV_NAME.match(key):
            return
        rec = receiver or ""
        is_env = (
            resolved in ("os.getenv", "os.putenv", "decouple.config")
            or name == "getenv"
            or (last in ("get", "setdefault", "pop", "getenv") and (rec.endswith("environ") or rec == "os"))
            or (name in self.env_objects)
            or (rec in self.env_objects)
            or (last in ("getenv", "get_env", "env") and "." not in name and name in self.info.aliases)
        )
        if is_env:
            self.info.env_vars.add(key)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        if (_dotted(node.value) or "").endswith("environ"):
            v = _str(node.slice)
            if v and ENV_NAME.match(v):
                self.info.env_vars.add(v)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        v = node.value
        if isinstance(v, str) and "CREATE" in v.upper() and "TABLE" in v.upper():
            for t in create_tables(v):
                self.info.tables.append(Table(t, "sql", "", node.lineno))


def analyze_module(text: str, *, name: str, path: str, is_init: bool, is_test: bool = False) -> ModuleInfo:
    """Analyse one module from its source text. ``name`` is the dotted module name (the package name for an
    ``__init__.py``)."""
    info = ModuleInfo(name=name, path=path, is_init=is_init, is_test=is_test)
    info.loc = count_loc(text)
    try:
        tree = _parse(text, path)
    except (SyntaxError, ValueError) as exc:
        info.error = type(exc).__name__
        return info
    except RecursionError:
        info.error = "RecursionError"
        return info
    info.doc = summarize_doc(ast.get_docstring(tree))
    visitor = _Visitor(info, _package_of(name, is_init))
    try:
        visitor.visit(tree)
        visitor.django_urls()
    except RecursionError:
        info.error = "RecursionError"
    return info
