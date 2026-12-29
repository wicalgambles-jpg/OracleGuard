"""Import and lexical indexes over inert Python files. Never use the import system."""

import ast
import os
import re
import stat
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path, PurePosixPath

from .archives import MAX_ENTRIES, MAX_TOTAL, archive_files
from .batch import IGNORE, MAX_FILES
from .contracts import ContractError, require
from .inputs import MAX_BYTES, read_text
from .syntax import standard_assertions

MAX_NODES = 600_000
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
DEFINITION = (*FUNCTION, ast.ClassDef)
UNKNOWN = object()


def files(root):
    """Bound traversal, including directories with no Python files."""
    info = root.lstat()
    if stat.S_ISREG(info.st_mode) and not _linked(info):
        yield from archive_files(root, info.st_size)
        return
    total = count = entries = 0
    pending = [root]
    while pending:
        folder = pending.pop()
        info = folder.lstat()
        require(stat.S_ISDIR(info.st_mode) and not _linked(info), "expected a real directory")
        with os.scandir(folder) as stream:
            children = []
            for child in stream:
                entries += 1
                require(entries <= MAX_ENTRIES, "project has over 25,000 entries")
                children.append(child)
        for child in sorted(children, key=lambda x: x.name):
            path = Path(child.path)
            info = child.stat(follow_symlinks=False)
            if _linked(info):
                if child.name.endswith(".py"):
                    raise ContractError("linked Python file in project")
                continue
            if stat.S_ISDIR(info.st_mode):
                if child.name not in IGNORE and not child.name.startswith("."):
                    pending.append(path)
            elif child.name.endswith(".py"):
                require(stat.S_ISREG(info.st_mode), "expected a regular Python source file")
                require(info.st_size <= MAX_BYTES, "Python file exceeds 1 MiB")
                total += info.st_size
                count += 1
                require(total <= MAX_TOTAL, "project exceeds 16 MiB of Python source")
                require(count <= MAX_FILES, "over 1,000 Python files in a project")
                relative = path.relative_to(root).as_posix()
                require(
                    len(relative) <= 1024 and all(c.isprintable() for c in relative),
                    "invalid source path",
                )
                yield relative, path


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def dotted(node):
    """Return only a literal name or attribute chain."""
    parts = []
    while isinstance(node, ast.Attribute) and len(parts) < 12:
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    return ".".join([node.id, *reversed(parts)])


class Bindings(ast.NodeVisitor):
    """Conservative: a second binding, including one in a branch, blocks resolution."""

    def __init__(self, body, package, args=None):
        self.names = {}
        self.counts = Counter()
        self.package = package
        self.wild = False
        self.after_star = set()
        self.top = set(body)
        if args:
            # A guarded import is unambiguous after the guard if every fallback exits.
            for stmt in body:
                if (
                    isinstance(stmt, ast.Try)
                    and stmt.handlers
                    and not stmt.finalbody
                    and all(isinstance(s, (ast.Import, ast.ImportFrom)) for s in stmt.body)
                    and all(
                        isinstance(h.body[-1], (ast.Return, ast.Raise)) for h in stmt.handlers
                    )
                ):
                    self.top.update(stmt.body)
        self.writes = set()
        if args:
            for arg in (
                *args.posonlyargs,
                *args.args,
                *args.kwonlyargs,
                args.vararg,
                args.kwarg,
            ):
                if arg:
                    self.add(arg.arg, arg)
        for stmt in body:
            self.visit(stmt)

    def add(self, name, obj=UNKNOWN):
        self.counts[name] += 1
        self.names[name] = obj if self.counts[name] == 1 else UNKNOWN
        if self.wild and obj is not UNKNOWN:
            self.after_star.add(name)

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        self.add(node.name, node if node in self.top and not node.decorator_list else UNKNOWN)
        for expr in node.decorator_list:
            self.visit(expr)
        if isinstance(node, ast.ClassDef):
            for base in node.bases:
                self.visit(base)
        else:
            for expr in (*node.args.defaults, *node.args.kw_defaults):
                if expr:
                    self.visit(expr)

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit_Lambda(self, node):
        pass

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.add(node.id)

    def visit_Attribute(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.writes.add(dotted(node))
        self.generic_visit(node)

    def visit_ExceptHandler(self, node):
        if node.name:
            self.add(node.name)
        self.generic_visit(node)

    def visit_MatchAs(self, node: ast.MatchAs | ast.MatchStar):
        if node.name:
            self.add(node.name)
        self.generic_visit(node)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, node):
        if node.rest:
            self.add(node.rest)
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global | ast.Nonlocal):
        for k in node.names:
            self.add(k)

    visit_Nonlocal = visit_Global

    def visit_Import(self, node):
        for a in node.names:
            root = a.name.split(".")[0]
            target = a.name if a.asname else root
            self.add(a.asname or root, target if node in self.top else UNKNOWN)

    def visit_ImportFrom(self, node):
        prefix = node.module or ""
        valid = node in self.top
        if node.level:
            parts = self.package.split(".") if self.package else []
            valid = valid and len(parts) >= node.level
            prefix = ".".join(
                parts[: len(parts) - node.level + 1] + ([prefix] if prefix else [])
            )
        for a in node.names:
            if a.name == "*":
                self.wild = True
                self.after_star.clear()
            else:
                self.add(a.asname or a.name, prefix + "." + a.name if valid else UNKNOWN)

    def get(self, name):
        if self.wild and name not in self.after_star:
            return UNKNOWN
        return self.names.get(name)


@dataclass
class Scope:
    source: "Source"
    owner: str
    fn: ast.FunctionDef | ast.AsyncFunctionDef | None
    cls: ast.ClassDef | None
    bindings: Bindings

    @property
    def body(self):
        return self.fn.body if self.fn else self.source.tree.body

    def name(self, key):
        local = self.bindings.get(key)
        if local is not None:
            return local
        return self.source.globals.get(key)

    @cached_property
    def changed(self):
        """Index explicit attribute writes once, including writes through aliases."""
        direct, parents = set(), set()
        for write in self.bindings.writes:
            key, _, rest = write.partition(".")
            root = self.name(key)
            if isinstance(root, str):
                path = root + "." + rest
            elif isinstance(root, DEFINITION):
                path = self.source.module + "." + write
            else:
                continue
            direct.add(path)
            while "." in path:
                path = path.rpartition(".")[0]
                parents.add(path)
        return direct, parents

    def mutated(self, target):
        for scope in (self.source.scopes[0], self):
            direct, parents = scope.changed
            if target in parents:
                return True
            path = target
            while path:
                if path in direct:
                    return True
                path = path.rpartition(".")[0]
        return False

    def target(self, expr):
        """Resolve only explicit imports or an unambiguous module definition."""
        key, sep, rest = dotted(expr).partition(".")
        if not key:
            return ""
        obj = self.name(key)
        if isinstance(obj, str):
            target = obj + sep + rest
            return "" if self.mutated(target) else target
        if isinstance(obj, DEFINITION) and not sep and obj is self.source.globals.get(key):
            target = self.source.module + "." + key
            return "" if self.mutated(target) else target
        return ""

    def builtin(self, expr, name):
        return isinstance(expr, ast.Name) and expr.id == name and self.name(name) is None


class Source:
    def __init__(self, path, text, tree, roots):
        self.path, self.text, self.tree = path, text, tree
        parts = list(PurePosixPath(path).with_suffix("").parts)
        for root in roots:
            if len(parts) > len(root) and tuple(parts[: len(root)]) == root:
                parts = parts[len(root) :]
                break
        package = parts[-1] == "__init__"
        if package:
            parts.pop()
        self.module = ".".join(parts) if all(p.isidentifier() for p in parts) else ""
        self.package = self.module if package else self.module.rpartition(".")[0]
        self.globals = Bindings(tree.body, self.package)
        self.scopes = [Scope(self, "<module>", None, None, self.globals)]
        for n in tree.body:
            if isinstance(n, FUNCTION):
                self._add(n, None)
            elif isinstance(n, ast.ClassDef):
                for m in n.body:
                    if isinstance(m, FUNCTION):
                        self._add(m, n)

    def _add(self, fn, cls):
        owner = (cls.name + "." if cls else "") + fn.name
        self.scopes.append(
            Scope(self, owner, fn, cls, Bindings(fn.body, self.package, fn.args))
        )

    def owner(self, line):
        for scope in self.scopes[1:]:
            if scope.fn and scope.fn.lineno <= line <= (scope.fn.end_lineno or scope.fn.lineno):
                return scope.owner
        return "<module>"

    @cached_property
    def function_scopes(self):
        return {s.fn: s for s in self.scopes if s.fn}

    @cached_property
    def plain_methods(self):
        """Only uniquely bound local helpers without visible instance replacement."""
        candidates = {}
        bindings = {}
        writes = defaultdict(set)
        for scope in self.scopes:
            if scope.cls:
                writes[scope.cls].update(scope.bindings.writes)
        for scope in self.scopes:
            cls, fn = scope.cls, scope.fn
            if (
                not cls
                or not isinstance(fn, ast.FunctionDef)
                or self.globals.get(cls.name) is not cls
            ):
                continue
            if cls not in bindings:
                bindings[cls] = Bindings(cls.body, self.package)
            body = bindings[cls]
            if body.wild or body.counts[fn.name] != 1 or "self." + fn.name in writes[cls]:
                continue
            if fn.decorator_list and (
                len(fn.decorator_list) != 1
                or body.counts["staticmethod"]
                or not self.scopes[0].builtin(fn.decorator_list[0], "staticmethod")
            ):
                continue
            candidates[cls, fn.name] = scope
        return candidates


class Project:
    """Snapshots use relative POSIX identities and support a conventional src/ layout."""

    def __init__(self, root, source_roots=()):
        self.sources = {}
        self.modules = {}
        self.standard = {}
        self.errors = []
        self.nodes = 0
        names = sorted(files(root))
        require(
            isinstance(source_roots, (tuple, list)) and len(source_roots) <= 16,
            "expected a list of at most 16 import roots",
        )
        layout = set()
        for prefix in source_roots:
            require(
                isinstance(prefix, str)
                and 1 <= len(prefix) <= 512
                and all(
                    part
                    and part not in (".", "..")
                    and "\\" not in part
                    and ":" not in part
                    and part.isprintable()
                    for part in prefix.split("/")
                ),
                "invalid import root, use a relative POSIX subdirectory",
            )
            require(
                any(n.startswith(prefix + "/") for n, _ in names),
                "import root has no Python files",
            )
            layout.add(tuple(prefix.split("/")))
        if not any(n == "src/__init__.py" for n, _ in names):
            layout.add(("src",))
        roots = sorted(layout, key=lambda x: (-len(x), x))
        for name, path in names:
            try:
                if isinstance(path, bytes):
                    text = path.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
                else:
                    text = read_text(path)
                tree = ast.parse(text)
                self.nodes += sum(1 for _ in ast.walk(tree))
                require(self.nodes <= MAX_NODES, "project exceeds 600,000 syntax nodes")
                source = Source(name, text, tree, roots)
            except ContractError:
                raise
            except (SyntaxError, ValueError, UnicodeError, RecursionError, OverflowError):
                self.errors.append({"path": name, "reason": "cannot parse Python source"})
                continue
            self.sources[name] = source
            if source.module:
                key = source.module
                self.modules[key] = source if key not in self.modules else None

    def hints(self):
        """Suggest, never assume, one local root for an unresolved absolute import."""
        possible = defaultdict(set)
        for src in self.sources.values():
            parts = list(PurePosixPath(src.path).with_suffix("").parts)
            if parts[-1] == "__init__":
                parts.pop()
            for i in range(max(1, len(parts) - 10), len(parts)):
                mod = ".".join(parts[i:])
                if mod not in self.modules:
                    possible[mod].add("/".join(parts[:i]))
        support = defaultdict(set)
        for src in self.sources.values():
            for node in ast.walk(src.tree):
                if isinstance(node, ast.Import):
                    imports = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                    imports = [node.module]
                else:
                    continue
                for name in imports:
                    package = name.partition(".")[0]
                    roots = possible.get(name)
                    if (
                        not roots
                        or len(roots) != 1
                        or package in self.modules
                        or package in sys.stdlib_module_names
                    ):
                        continue
                    root = next(iter(roots))
                    # A shared parent gives local evidence in a nested layout.
                    if (
                        root.split("/")[0] == src.path.split("/")[0]
                        and len(root) <= 512
                        and re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./-]*", root)
                    ):
                        support[root].add((name, src.path))
        return [
            dict(root=root, imports=len(refs))
            for root, refs in sorted(support.items(), key=lambda p: (-len(p[1]), p[0]))[:3]
        ]

    def find(self, target, kind=FUNCTION):
        """A shadowed, ambiguous or imported re-export does not supply a definition."""
        mod, _, key = target.rpartition(".")
        source = self.modules.get(mod)
        if source:
            obj = source.globals.get(key)
            if isinstance(obj, kind):
                return source, obj
        return None

    def unittest_bases(self, scope):
        """Return origins of an unambiguous standard TestCase chain, or None."""
        fn, cls, src = scope.fn, scope.cls, scope.source
        if not fn or not cls or not isinstance(scope.bindings.names.get("self"), ast.arg):
            return None
        args = [*fn.args.posonlyargs, *fn.args.args]
        if not args or args[0].arg != "self" or fn.decorator_list:
            return None
        origins = []
        for _ in range(4):
            if cls not in self.standard:
                self.standard[cls] = standard_assertions(cls)
            if len(cls.bases) != 1 or not self.standard[cls]:
                return None
            target = src.scopes[0].target(cls.bases[0])
            if target == "unittest.TestCase" and "unittest" not in self.modules:
                return origins
            base = self.find(target, ast.ClassDef)
            if not base:
                return None
            src, cls = base
            origins.append(dict(path=src.path, line=cls.lineno, symbol=cls.name))
        return None
