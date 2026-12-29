"""Lexical namespaces for flow across files in a single snapshot."""

import ast

from .fixtures import BLOCKED, Ref, need
from .flow import Helper


class Links:
    def __init__(self, project, source):
        self.project = project
        self.path = source.path
        self._names = {}

    def lookup(self, api):
        found = self.project.find(api, ast.FunctionDef)
        if not found:
            return None
        src, fn = found
        if src.globals.wild or getattr(fn, "type_params", ()):
            return None
        return Helper(fn, "external", src.path)

    def namespace(self, path):
        if path not in self._names:
            src = self.project.sources[path]
            env = {}
            need(len(src.globals.names) <= 500, "large module namespace")
            for name in src.globals.names:
                value = src.globals.get(name)
                if isinstance(value, str):
                    env[name] = Ref(value)
                elif isinstance(value, ast.FunctionDef):
                    env[name] = Ref(src.module + "." + name)
                else:
                    env[name] = BLOCKED
            self._names[path] = env
        return self._names[path]

    def add_relative(self, env):
        src = self.project.sources[self.path]
        for stmt in src.tree.body:
            if not isinstance(stmt, ast.ImportFrom) or not stmt.level:
                continue
            for alias in stmt.names:
                key = alias.asname or alias.name
                obj = src.globals.get(key)
                if isinstance(obj, str) and (
                    self.project.find(obj) or self.project.modules.get(obj)
                ):
                    env[key] = Ref(obj)
