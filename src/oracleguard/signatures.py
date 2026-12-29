"""Compare Python argument binding using only syntax. No function objects or defaults."""

import ast
from collections import Counter
from dataclasses import dataclass

from .imports import block_imports, conditional_target
from .project import DEFINITION, FUNCTION, Bindings, dotted


@dataclass(frozen=True)
class Signature:
    positional: tuple
    only: int
    required: int
    keywords: tuple
    needs: tuple
    star: bool
    extra: bool

    def check(self, count, names=()):
        """Return the first reason the supplied argument shape cannot bind."""
        if count > len(self.positional) and not self.star:
            return "too many positional arguments"
        supplied = set()
        for key in names:
            if key in supplied:
                return f"repeated keyword {key!r}"
            supplied.add(key)
            if key in self.positional[self.only : count]:
                return f"multiple values for {key!r}"
            if (
                key not in self.positional[self.only :]
                and key not in self.keywords
                and not self.extra
            ):
                return f"unexpected keyword {key!r}"
        for i in range(count, self.required):
            k = self.positional[i]
            if i < self.only or k not in supplied:
                return f"missing positional argument {k!r}"
        for k in self.needs:
            if k not in supplied:
                return f"missing keyword-only argument {k!r}"
        return None

    def display(self):
        labels = []
        for i, k in enumerate(self.positional):
            labels.append(k if i < self.required else k + "=…")
            if i + 1 == self.only:
                labels.append("/")
        if self.star or self.keywords:
            labels.append("*args" if self.star else "*")
        for k in self.keywords:
            labels.append(k if k in self.needs else k + "=…")
        if self.extra:
            labels.append("**kwargs")
        return "(" + ", ".join(labels) + ")"


def signature(fn, method=False):
    args = fn.args
    pos = tuple(x.arg for x in (*args.posonlyargs, *args.args))
    kw = tuple(x.arg for x in args.kwonlyargs)
    rest = tuple(x.arg for x in (args.vararg, args.kwarg) if x)
    all_names = pos + kw + rest
    if len(all_names) > 96 or len(set(all_names)) != len(all_names) or fn.decorator_list:
        return None
    if method and (not pos or pos[0] != "self" or len(args.defaults) >= len(pos)):
        return None
    if any(k.startswith("__") and not k.endswith("__") for k in all_names):
        return None
    skip = int(method)
    return Signature(
        pos[skip:],
        max(0, len(args.posonlyargs) - skip),
        len(pos) - len(args.defaults) - skip,
        kw,
        tuple(k for k, d in zip(kw, args.kw_defaults, strict=True) if d is None),
        args.vararg is not None,
        args.kwarg is not None,
    )


def shape(call):
    if any(isinstance(a, ast.Starred) for a in call.args) or any(
        k.arg is None for k in call.keywords
    ):
        return None
    return len(call.args), tuple(k.arg for k in call.keywords)


def drift(before, after):
    """Find a shared legal call shape with a retained parameter at a different index."""
    if not before or not after or before == after:
        return None
    names = set(before.positional) & set(after.positional)
    if not names:
        return None
    for i, (a, b) in enumerate(zip(before.positional, after.positional, strict=False)):
        if a == b or not (a in names or b in names):
            continue
        n = max(i + 1, before.required, after.required)
        kw = tuple(sorted(set(before.needs) | set(after.needs)))
        if before.check(n, kw) is None and after.check(n, kw) is None:
            return dict(position=i + 1, previous=a, current=b, arguments=n, keywords=list(kw))
    return None


def _constructor_class(decl, src, bodies):
    """Require the entire, ordinary single-inheritance chain in this module."""
    for _ in range(6):
        if (
            decl.keywords
            or decl.decorator_list
            or len(decl.bases) > 1
            or decl not in bodies
            or any(
                bodies[decl].get(hook) is not None for hook in ("__new__", "__init_subclass__")
            )
        ):
            return False
        if not decl.bases:
            return True
        base = decl.bases[0]
        if not isinstance(base, ast.Name):
            return False
        if base.id == "object":
            return src.globals.counts["object"] == 0
        decl = src.globals.get(base.id)
        if not isinstance(decl, ast.ClassDef):
            return False
    return False


@dataclass
class Instance:
    cls: ast.ClassDef
    writes: set
    fields: dict


def _init_values(scope, project, public, instances):
    """Record only literal, uniquely assigned members created by a known class."""
    if not isinstance(scope.bindings.get("self"), ast.arg):
        return
    writes = Counter()
    for node in ast.walk(scope.cls):
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
            writes[dotted(node)] += 1
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in ("setattr", "delattr")
        ):
            return
    fields = Bindings(scope.cls.body, scope.source.package)
    stack = list(scope.body)
    while stack:
        stmt = stack.pop()
        if isinstance(stmt, ast.If):
            stack.extend(stmt.body)
            stack.extend(stmt.orelse)
            continue
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            var = stmt.targets[0]
        elif isinstance(stmt, ast.AnnAssign):
            var = stmt.target
        else:
            continue
        if not (
            isinstance(var, ast.Attribute)
            and isinstance(var.value, ast.Name)
            and var.value.id == "self"
            and writes[dotted(var)] == 1
            and fields.get(var.attr) is None
            and isinstance(stmt.value, ast.Call)
        ):
            continue
        target = _export(project, scope.target(stmt.value.func))
        args = shape(stmt.value)
        ctor = public.get(target)
        if (
            target not in instances
            or not args
            or (ctor[2].check(*args) if ctor else args != (0, ()))
        ):
            continue
        yield var.attr, (target, stmt.lineno)


def _field_target(fn, scope, instances):
    if not (
        scope.cls
        and isinstance(fn, ast.Attribute)
        and isinstance(fn.value, ast.Attribute)
        and not fn.attr.startswith("__")
        and isinstance(fn.value.value, ast.Name)
        and fn.value.value.id == "self"
        and isinstance(scope.bindings.get("self"), ast.arg)
        and signature(scope.fn, True)
    ):
        return "", None
    owner = instances.get(scope.source.module + "." + scope.cls.name)
    if not owner or owner.cls is not scope.cls or dotted(fn) in owner.writes:
        return "", None
    key = fn.value.attr
    info = owner.fields.get(key)
    if not info:
        return "", None
    prefix, line = info
    if scope.mutated(prefix) or "self." + fn.attr in instances[prefix].writes:
        return "", None
    if scope.fn.name == "__init__" and fn.lineno <= line:
        return "", None
    return prefix + "." + fn.attr, dict(path=scope.source.path, line=line, symbol="self." + key)


def declarations(project):
    """Index undecorated functions, simple constructors and instance methods."""
    out, instances = {}, {}
    for src in project.sources.values():
        if not src.module or project.modules.get(src.module) is not src:
            continue
        bodies = {
            d: Bindings(d.body, src.package)
            for d in src.tree.body
            if isinstance(d, ast.ClassDef) and src.globals.get(d.name) is d
        }
        for decl in src.tree.body:
            if (
                not isinstance(decl, (*FUNCTION, ast.ClassDef))
                or src.globals.get(decl.name) is not decl
            ):
                continue
            if isinstance(decl, ast.ClassDef):
                if decl.keywords:
                    continue
                cls = bodies[decl]
                prefix = src.module + "." + decl.name
                constructor = cls.get("__init__")
                if _constructor_class(decl, src, bodies) and isinstance(
                    constructor, ast.FunctionDef
                ):
                    s = signature(constructor, True)
                    if s:
                        out[prefix] = (src, constructor, s)
                if (
                    not decl.bases
                    and all(
                        cls.get(hook) is None
                        for hook in (
                            "__new__",
                            "__getattribute__",
                            "__getattr__",
                            "__setattr__",
                        )
                    )
                    and (prefix in out or constructor is None)
                ):
                    instances[prefix] = Instance(decl, set(), {})
                for fn in decl.body:
                    if (
                        isinstance(fn, FUNCTION)
                        and not fn.name.startswith("__")
                        and cls.get(fn.name) is fn
                    ):
                        s = signature(fn, True)
                        if s:
                            out[src.module + "." + decl.name + "." + fn.name] = (src, fn, s)
            else:
                s = signature(decl)
                if s:
                    out[src.module + "." + decl.name] = (src, decl, s)
    for src in project.sources.values():
        for scope in src.scopes:
            if scope.cls:
                name = src.module + "." + scope.cls.name
                if name in instances and instances[name].cls is scope.cls:
                    instances[name].writes.update(scope.bindings.writes)
                    if scope.fn.name == "__init__" and name in out:
                        instances[name].fields.update(
                            _init_values(scope, project, out, instances)
                        )
    return out, instances


def _export(project, target):
    """Chase only explicit, single package exports. Cycles and stars are unknown."""
    for _ in range(5):
        package, _, name = target.rpartition(".")
        source = project.modules.get(package)
        if not source:
            return ""
        binding = source.globals.get(name)
        if isinstance(binding, DEFINITION):
            return target
        if not (isinstance(binding, str) and source.path.endswith("/__init__.py")):
            return ""
        target = binding
    return ""


def _objects(scope):
    for s in scope.body:
        if isinstance(s, ast.Assign) and len(s.targets) == 1:
            var = s.targets[0]
        elif isinstance(s, ast.AnnAssign):
            var = s.target
        else:
            continue
        if (
            isinstance(var, ast.Name)
            and scope.bindings.counts[var.id] == 1
            and isinstance(s.value, ast.Call)
        ):
            yield var.id, s.value


def _resolve(call, scope, project, public, instances, objects):
    fn = call.func
    target = _export(project, scope.target(fn))
    if target and not scope.mutated(target):
        return target
    if not isinstance(fn, ast.Attribute) or fn.attr.startswith("__"):
        return ""
    receiver = fn.value
    prefix = ""
    if isinstance(receiver, ast.Name):
        if receiver.id + "." + fn.attr in scope.bindings.writes:
            return ""
        if receiver.id == "self" and scope.cls and signature(scope.fn, True):
            prefix = scope.source.module + "." + scope.cls.name
            if (
                prefix not in instances
                or instances[prefix].cls is not scope.cls
                or not isinstance(scope.bindings.get("self"), ast.arg)
            ):
                return ""
        else:
            receiver = objects.get(receiver.id)
            if not receiver or receiver.end_lineno >= call.lineno:
                return ""
    elif not isinstance(receiver, ast.Call):
        return ""
    if isinstance(receiver, ast.Call):
        prefix = _export(project, scope.target(receiver.func))
        ctor = public.get(prefix)
        args = shape(receiver)
        if not args or (ctor[2].check(*args) if ctor else args != (0, ())):
            return ""
    if (
        prefix not in instances
        or scope.mutated(prefix)
        or "self." + fn.attr in instances[prefix].writes
        or any(k.arg == "self" for k in call.keywords)
    ):
        return ""
    return prefix + "." + fn.attr


def _handler_policy(handlers, scope):
    """Skip intentional error probes. Unknown exception classes only give advice."""
    uncertain = False
    for handler in handlers:
        if (
            isinstance(handler.body[-1], ast.Raise)
            and handler.body[-1].exc is None
            and not any(
                isinstance(n, (ast.Return, ast.Yield, ast.YieldFrom, ast.Break, ast.Continue))
                for n in ast.walk(handler)
            )
        ):
            continue
        exc = handler.type
        if exc is None:
            return None
        # A direct error report using the caught exception can hide a bad call.
        # Keep deliberate TypeError probes and silent fallbacks out of scope.
        if (
            scope.builtin(exc, "Exception")
            and handler.name
            and len(handler.body) == 1
            and isinstance(handler.body[0], ast.Expr)
            and isinstance(handler.body[0].value, ast.Call)
        ):
            report = handler.body[0].value
            if (
                isinstance(report.func, ast.Attribute)
                and report.func.attr in ("error", "exception", "critical")
                and any(
                    isinstance(v, ast.Name) and v.id == handler.name for v in ast.walk(report)
                )
            ):
                uncertain = True
                continue
        for item in exc.elts if isinstance(exc, ast.Tuple) else [exc]:
            if not isinstance(item, (ast.Name, ast.Attribute)):
                return None
            target = scope.target(item)
            name = item.id if isinstance(item, ast.Name) else item.attr
            if name in ("TypeError", "Exception", "BaseException") or target.rpartition(".")[
                2
            ] in ("TypeError", "Exception", "BaseException"):
                return None
            if not (
                name
                in {
                    "ArithmeticError",
                    "ValueError",
                    "KeyError",
                    "OSError",
                    "RuntimeError",
                    "IndexError",
                    "LookupError",
                    "ImportError",
                    "FileNotFoundError",
                    "KeyboardInterrupt",
                    "AttributeError",
                    "AssertionError",
                    "StopIteration",
                    "TimeoutError",
                    "ModuleNotFoundError",
                }
                and scope.builtin(item, name)
            ):
                uncertain = True
    return uncertain


def _plain_body(node, scope, project):
    """Allow pytest metadata on the caller only. Do not unwrap decorated targets."""
    for decorator in node.decorator_list:
        fn = decorator.func if isinstance(decorator, ast.Call) else decorator
        if "pytest" in project.modules or not scope.source.scopes[0].target(fn).startswith(
            "pytest.mark."
        ):
            return False
    return True


def iter_calls(scope, project, public, instances, roots=()):
    """Leave exception tests, dynamic scopes and argument unpacking unresolved."""
    if scope.fn and (
        not _plain_body(scope.fn, scope, project)
        or (scope.cls and not _plain_body(scope.cls, scope, project))
    ):
        return
    objects = dict(_objects(scope))
    blocks = block_imports(scope)
    queue = [(n, False) for n in reversed(scope.body)]
    while queue:
        node, uncertain = queue.pop()
        if isinstance(node, (ast.Try, ast.TryStar)):
            # Only the body can be protected by its own exception handlers.
            # An unconditional cleanup is a common unguarded call site.
            queue.extend((n, uncertain) for n in reversed(node.finalbody))
            queue.extend((n, uncertain) for n in reversed(node.orelse))
            guard = _handler_policy(node.handlers, scope)
            if guard is not None:
                queue.extend((n, uncertain or guard) for n in reversed(node.body))
            continue
        if isinstance(
            node,
            (
                *FUNCTION,
                ast.ClassDef,
                ast.Lambda,
                ast.IfExp,
                ast.ListComp,
                ast.DictComp,
                ast.SetComp,
                ast.GeneratorExp,
            ),
        ):
            continue
        if isinstance(node, (ast.With, ast.AsyncWith)):
            if any(
                isinstance(i.context_expr, ast.Call)
                and (
                    getattr(i.context_expr.func, "attr", getattr(i.context_expr.func, "id", ""))
                    in {"raises", "assertRaises", "assertRaisesRegex", "suppress"}
                    or scope.target(i.context_expr.func)
                    in {"pytest.raises", "contextlib.suppress"}
                )
                for i in node.items
            ):
                continue
        if isinstance(node, ast.Call):
            target = _resolve(node, scope, project, public, instances, objects)
            member = None
            note = None
            if not target and (roots or blocks) and isinstance(node.func, ast.Name):
                candidate, note = conditional_target(node, scope, project, blocks, roots)
                if candidate and note:
                    resolved = _export(project, candidate)
                    if resolved and not scope.mutated(resolved):
                        target = resolved
            if not target and not any(k.arg == "self" for k in node.keywords):
                target, member = _field_target(node.func, scope, instances)
            yield node, target, uncertain, member, note
        queue.extend((n, uncertain) for n in reversed(list(ast.iter_child_nodes(node))))
