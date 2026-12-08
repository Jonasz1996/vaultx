"""Alle auditacties die de backend kan schrijven, statisch uit de code gehaald (backlog 152).

Elke `AuditService.record(...)` en `.deny(...)` krijgt als eerste argument de actie. Meestal is dat
een vaste tekst; anders volgt deze module de waarde terug:

- beide kanten van `x if y else z`, de stukken van een f-string of van `a + b`;
- een constante, ook een geïmporteerde, en een lokale variabele (ook `for x in (...)`);
- een parameter met een `Literal[...]`-type (ook via een alias of `Annotated`), of een veld van
  een Pydantic-model met zo'n type of met `pattern="^(a|b)$"`;
- anders een parameter van een hulpfunctie: de waarden die elke aanroep meegeeft. Een aanroep
  telt enkel als ze op de handtekening past (aantal argumenten, namen), zodat een andere functie
  met dezelfde naam niet meetelt; `self.x()` en `x()` zoeken in het eigen bestand (en wie `x`
  importeert), `iets.x()` overal.

Wat zo niet te vinden is (een kolom uit de database), staat met zijn waarden in `DYNAMIC`.
"""

from __future__ import annotations

import ast
import functools
import itertools
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import get_args

APP = Path(__file__).resolve().parents[1] / "app"
SKIP = {"services/audit.py"}  # AuditService zelf: deny() geeft zijn actie door aan record()

Fn = ast.FunctionDef | ast.AsyncFunctionDef


class Unresolved(Exception):
    """Een actie waarvan de waarde niet uit de code te halen is."""


def _npm_kinds() -> set[str]:
    from app.services.npm_manage_plan import KINDS

    return set(KINDS)


def _npm_actions() -> set[str]:
    from app.services.npm_manage_plan import ManageAction

    return set(get_args(ManageAction))


# (bestand onder app/, uitdrukking) -> mogelijke waarden, voor wat niet statisch te volgen is.
DYNAMIC: dict[tuple[str, str], Callable[[], set[str]]] = {
    # Een NPM-wijziging uit de database (npm_manage_changes): soort en actie van het plan.
    ("services/npm_manage.py", "change.object_type"): _npm_kinds,
    ("services/npm_manage.py", "change.action"): _npm_actions,
}


@dataclass
class Module:
    rel: str
    dotted: str
    tree: ast.Module
    parents: dict[ast.AST, ast.AST] = field(default_factory=dict)
    consts: dict[str, ast.expr] = field(default_factory=dict)
    classes: dict[str, ast.ClassDef] = field(default_factory=dict)
    imports: dict[str, tuple[str, str]] = field(default_factory=dict)

    def enclosing(self, node: ast.AST) -> Fn | None:
        while node in self.parents:
            node = self.parents[node]
            if isinstance(node, Fn):
                return node
        return None


def _load(path: Path) -> Module:
    tree = ast.parse(path.read_text(), str(path))
    rel = str(path.relative_to(APP))
    dotted = "app." + rel.removesuffix(".py").removesuffix("/__init__").replace("/", ".")
    mod = Module(rel, dotted, tree)
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            mod.parents[child] = parent
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            mod.consts[node.targets[0].id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            mod.consts[node.target.id] = node.value
        elif isinstance(node, ast.TypeAlias):
            mod.consts[node.name.id] = node.value
        elif isinstance(node, ast.ClassDef):
            mod.classes[node.name] = node
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app"):
            for alias in node.names:
                mod.imports[alias.asname or alias.name] = (node.module, alias.name)
    return mod


def _bind(fn: Fn, call: ast.Call, skip_self: bool) -> dict[str, ast.expr] | None:
    """Argumenten van een aanroep per parameter, of None als de aanroep niet op fn past."""
    a = fn.args
    names = [x.arg for x in (*a.posonlyargs, *a.args)]
    posonly = len(a.posonlyargs)
    if skip_self:
        names, posonly = names[1:], max(0, posonly - 1)
    by_keyword = {x.arg for x in a.kwonlyargs} | set(names[posonly:])
    star = next((i for i, x in enumerate(call.args) if isinstance(x, ast.Starred)), None)
    plain = call.args if star is None else call.args[:star]
    if star is None and len(plain) > len(names) and a.vararg is None:
        return None
    bound: dict[str, ast.expr] = dict(zip(names, plain, strict=False))
    for k in call.keywords:
        if k.arg is None:
            continue
        if k.arg in bound or (k.arg not in by_keyword and a.kwarg is None):
            return None
        bound[k.arg] = k.value
    if star is None and all(k.arg is not None for k in call.keywords):
        required = names[: len(names) - len(a.defaults)]
        required += [x.arg for x, d in zip(a.kwonlyargs, a.kw_defaults, strict=True) if d is None]
        if any(r not in bound for r in required):
            return None
    return bound


def _own_nodes(fn: Fn) -> Iterable[ast.AST]:
    """De knopen van een functie, zonder die van functies erin."""
    todo: list[ast.AST] = list(fn.body)
    while todo:
        node = todo.pop()
        yield node
        todo.extend(c for c in ast.iter_child_nodes(node) if not isinstance(c, Fn | ast.Lambda))


class Resolver:
    def __init__(self) -> None:
        self.modules = {m.rel: m for m in (_load(p) for p in sorted(APP.rglob("*.py")))}
        self.by_dotted = {m.dotted: m for m in self.modules.values()}
        # Elke aanroep per naam: (module, aanroep, via een attribuut, op self/cls).
        self.calls: dict[str, list[tuple[Module, ast.Call, bool, bool]]] = {}
        for mod in self.modules.values():
            for node in ast.walk(mod.tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if isinstance(func, ast.Name):
                    self.calls.setdefault(func.id, []).append((mod, node, False, False))
                elif isinstance(func, ast.Attribute):
                    own = isinstance(func.value, ast.Name) and func.value.id in ("self", "cls")
                    self.calls.setdefault(func.attr, []).append((mod, node, True, own))
        self._params: dict[tuple[int, str], set[str]] = {}

    def audit_calls(self) -> Iterable[tuple[Module, ast.Call, ast.expr]]:
        """Elke record/deny op een AuditService, met de uitdrukking voor de actie."""
        for mod in self.modules.values():
            if mod.rel in SKIP:
                continue
            for node in ast.walk(mod.tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                    continue
                if (
                    node.func.attr not in ("record", "deny")
                    or "audit" not in ast.unparse(node.func.value).lower()
                ):
                    continue
                arg = (
                    node.args[0]
                    if node.args
                    else next((k.value for k in node.keywords if k.arg == "action"), None)
                )
                assert arg is not None, f"app/{mod.rel}:{node.lineno}: audit zonder actie"
                yield mod, node, arg

    # -- waarden van een uitdrukking ------------------------------------------------------------

    def values(self, expr: ast.expr, mod: Module, depth: int = 0) -> set[str]:
        if depth > 12:
            raise Unresolved(f"app/{mod.rel}:{expr.lineno}: te diep: {ast.unparse(expr)}")
        dynamic = DYNAMIC.get((mod.rel, ast.unparse(expr)))
        if dynamic is not None:
            return dynamic()
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return {expr.value}
        if isinstance(expr, ast.IfExp):
            return self.values(expr.body, mod, depth + 1) | self.values(expr.orelse, mod, depth + 1)
        if isinstance(expr, ast.JoinedStr):
            parts: list[set[str]] = []
            for part in expr.values:
                if isinstance(part, ast.FormattedValue):
                    if part.conversion != -1 or part.format_spec is not None:
                        raise Unresolved(f"app/{mod.rel}:{expr.lineno}: {ast.unparse(expr)}")
                    parts.append(self.values(part.value, mod, depth + 1))
                else:
                    parts.append(self.values(part, mod, depth + 1))
            return {"".join(p) for p in itertools.product(*parts)}
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            left, right = self.values(expr.left, mod, depth + 1), self.values(expr.right, mod, depth + 1)
            return {a + b for a, b in itertools.product(left, right)}
        if isinstance(expr, ast.Name):
            return self._name(expr, mod, depth)
        if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
            found = self._model_field(expr, mod)
            if found is not None:
                return found
        raise Unresolved(f"app/{mod.rel}:{expr.lineno}: {ast.unparse(expr)}")

    def _name(self, expr: ast.Name, mod: Module, depth: int) -> set[str]:
        name = expr.id
        fn = mod.enclosing(expr)
        if fn is not None:
            arg = next(
                (a for a in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs) if a.arg == name), None
            )
            if arg is not None:
                literal = self.literal(arg.annotation, mod) if arg.annotation else None
                return literal if literal is not None else self._param(fn, name, mod, depth)
            local = self._locals(fn, name, mod, depth)
            if local is not None:
                return local
        target = self.lookup(name, mod)
        if target is not None and isinstance(target[0], ast.expr):
            return self.values(target[0], target[1], depth + 1)
        raise Unresolved(f"app/{mod.rel}:{expr.lineno}: {name}")

    def lookup(self, name: str, mod: Module) -> tuple[ast.expr | ast.ClassDef, Module] | None:
        """Een constante of klasse op moduleniveau, ook als ze geïmporteerd is."""
        for _ in range(5):
            if name in mod.consts:
                return mod.consts[name], mod
            if name in mod.classes:
                return mod.classes[name], mod
            if name not in mod.imports:
                return None
            source, name = mod.imports[name]
            other = self.by_dotted.get(source)
            if other is None:
                return None
            mod = other
        return None

    def literal(self, ann: ast.expr, mod: Module) -> set[str] | None:
        """De teksten van een Literal-type (ook via een alias, Annotated of `| None`), anders None."""
        if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
            try:  # een annotatie als tekst ("Literal['a']")
                return self.literal(ast.parse(ann.value, mode="eval").body, mod)
            except SyntaxError:
                return None
        if isinstance(ann, ast.Subscript):
            base = ann.value.attr if isinstance(ann.value, ast.Attribute) else getattr(ann.value, "id", None)
            elts = ann.slice.elts if isinstance(ann.slice, ast.Tuple) else [ann.slice]
            if base == "Literal":
                if all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in elts):
                    return {e.value for e in elts}  # type: ignore[attr-defined]
                return None
            if base == "Annotated":
                return self.literal(elts[0], mod)
            return None
        if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
            sides = [self.literal(s, mod) for s in (ann.left, ann.right)]
            none = [isinstance(s, ast.Constant) and s.value is None for s in (ann.left, ann.right)]
            if all(v is not None or n for v, n in zip(sides, none, strict=True)) and any(sides):
                return set().union(*(v for v in sides if v))
            return None
        if isinstance(ann, ast.Name):
            target = self.lookup(ann.id, mod)
            if target is not None and isinstance(target[0], ast.expr):
                return self.literal(target[0], target[1])
        return None

    def _model_field(self, expr: ast.Attribute, mod: Module) -> set[str] | None:
        """`body.action` waar body een Pydantic-model is: de Literal of het pattern van het veld."""
        assert isinstance(expr.value, ast.Name)
        fn = mod.enclosing(expr)
        if fn is None:
            return None
        arg = next((a for a in (*fn.args.args, *fn.args.kwonlyargs) if a.arg == expr.value.id), None)
        if arg is None or not isinstance(arg.annotation, ast.Name):
            return None
        found = self.lookup(arg.annotation.id, mod)
        seen = 0
        while found is not None and isinstance(found[0], ast.ClassDef) and seen < 5:
            cls, where = found
            seen += 1
            for stmt in cls.body:
                if not (isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)):
                    continue
                if stmt.target.id != expr.attr:
                    continue
                literal = self.literal(stmt.annotation, where)
                if literal is not None:
                    return literal
                return _pattern(stmt.value)
            base = cls.bases[0] if cls.bases else None
            found = self.lookup(base.id, where) if isinstance(base, ast.Name) else None
        return None

    def _locals(self, fn: Fn, name: str, mod: Module, depth: int) -> set[str] | None:
        found: set[str] = set()
        hit = False
        for node in _own_nodes(fn):
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name for t in node.targets
            ):
                hit = True
                found |= self.values(node.value, mod, depth + 1)
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id == name
            ):
                if node.value is not None:
                    hit = True
                    found |= self.values(node.value, mod, depth + 1)
            elif isinstance(node, ast.For) and isinstance(node.target, ast.Name) and node.target.id == name:
                if not isinstance(node.iter, ast.Tuple | ast.List | ast.Set):
                    raise Unresolved(f"app/{mod.rel}:{node.lineno}: for {name} in {ast.unparse(node.iter)}")
                hit = True
                for elt in node.iter.elts:
                    found |= self.values(elt, mod, depth + 1)
        return found if hit else None

    def _callers(self, fn: Fn, mod: Module) -> Iterable[tuple[Module, ast.Call, bool]]:
        """Aanroepen die fn kunnen zijn: (module, aanroep, via een attribuut)."""
        for other, node, via_attribute, own in self.calls.get(fn.name, ()):
            if via_attribute:
                if other is mod or not own:
                    yield other, node, True
            elif other is mod or other.imports.get(fn.name) == (mod.dotted, fn.name):
                yield other, node, False

    def _param(self, fn: Fn, name: str, mod: Module, depth: int) -> set[str]:
        """Een parameter: de waarden die elke aanroep van de functie meegeeft (of de standaard)."""
        key = (id(fn), name)
        if key not in self._params:
            self._params[key] = self._param_values(fn, name, mod, depth)
        return self._params[key]

    def _param_values(self, fn: Fn, name: str, mod: Module, depth: int) -> set[str]:
        a = fn.args
        positional = [x.arg for x in (*a.posonlyargs, *a.args)]
        method = bool(positional) and positional[0] in ("self", "cls")
        defaults = dict(zip(positional[len(positional) - len(a.defaults) :], a.defaults, strict=True))
        defaults |= {x.arg: d for x, d in zip(a.kwonlyargs, a.kw_defaults, strict=True) if d is not None}
        found: set[str] = set()
        calls = 0
        for other, call, via_attribute in self._callers(fn, mod):
            bound = _bind(fn, call, method and via_attribute)
            if bound is None:
                continue  # past niet op deze functie: een andere met dezelfde naam
            calls += 1
            if name in bound:
                found |= self.values(bound[name], other, depth + 1)
            elif name in defaults:
                found |= self.values(defaults[name], mod, depth + 1)
            else:
                raise Unresolved(f"app/{other.rel}:{call.lineno}: {fn.name}() met *args of **kwargs")
        if not calls:
            raise Unresolved(f"app/{mod.rel}:{fn.lineno}: {fn.name}() wordt nergens aangeroepen")
        return found


def _pattern(value: ast.expr | None) -> set[str] | None:
    """`Field(..., pattern="^(a|b)$")` -> {a, b}."""
    if not isinstance(value, ast.Call):
        return None
    for k in value.keywords:
        if k.arg == "pattern" and isinstance(k.value, ast.Constant) and isinstance(k.value.value, str):
            match = re.fullmatch(r"\^\(([a-z_|]+)\)\$", k.value.value)
            return set(match.group(1).split("|")) if match else None
    return None


@functools.cache
def backend_actions() -> tuple[dict[str, list[str]], list[str]]:
    """Actie -> plaatsen in de code, en de uitdrukkingen die niet te volgen waren."""
    resolver = Resolver()
    actions: dict[str, list[str]] = {}
    unresolved: list[str] = []
    for mod, call, expr in resolver.audit_calls():
        try:
            for action in resolver.values(expr, mod):
                actions.setdefault(action, []).append(f"app/{mod.rel}:{call.lineno}")
        except Unresolved as e:
            unresolved.append(f"{e} (audit op app/{mod.rel}:{call.lineno})")
    return actions, unresolved
