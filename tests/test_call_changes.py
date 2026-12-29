"""Regression checks for call shapes, not runtime types or return values."""

import ast
import tempfile
import unittest
from pathlib import Path

from oracleguard.review import review
from oracleguard.signatures import drift, signature


def sig(params):
    return signature(ast.parse(f"def go({params}): pass").body[0])


class Signatures(unittest.TestCase):
    def test_positional_only(self):
        a = sig("x=1,y=2,/")
        self.assertIsNotNone(a.check(0, ("y",)))
        self.assertIsNone(a.check(1, ()))
        b = sig("x=1,/,**options")
        self.assertIsNone(b.check(0, ("x",)))
        self.assertIsNone(b.check(1, ("x",)))
        self.assertIn("missing", sig("x,/,**options").check(0, ("x",)))

    def test_extended_shape(self):
        s = sig("a,b=3,*rest,flag,mode=None")
        self.assertIsNone(s.check(5, ("flag",)))
        self.assertIn("multiple values", s.check(2, ("b", "flag")))
        self.assertIn("keyword-only", s.check(3, ()))
        self.assertIn("unexpected", s.check(1, ("option",)))
        self.assertIn("repeated", s.check(1, ("flag", "flag")))
        self.assertIsNone(s.check(0, ("flag", "a")))
        self.assertEqual(s.display(), "(a, b=…, *args, flag, mode=…)")

    def test_conditional_shape(self):
        result = drift(sig("x,y=1,*,debug"), sig("x,z=1,y=1,*,debug"))
        self.assertEqual(
            result, dict(position=2, previous="y", current="z", arguments=2, keywords=["debug"])
        )
        for a, b in [
            ("x,y", "x,y=1"),
            ("x,y", "x,y,z=1"),
            ("a,b", "c,d"),
            ("x,y", "x,*,y"),
            ("a,b", "a,z,b"),
            ("x,y,*,flag", "y,x"),
            ("a,b", "a,b,/,**kw"),
        ]:
            self.assertIsNone(drift(sig(a), sig(b)), (a, b))


class Changes(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.temp = Path(t.name)
        self.base, self.head = self.temp / "base", self.temp / "head"
        self.base.mkdir()
        self.head.mkdir()

    def change(self, old, new, caller="", updated=None, **opts):
        for root, params, call in [
            (self.base, old, caller),
            (self.head, new, caller if updated is None else updated),
        ]:
            (root / "api.py").write_text(params, encoding="utf8")
            (root / "caller.py").write_text(call, encoding="utf8")
        return review(self.head, base=self.base, **opts)

    def test_shift_affects_callers_in_other_files(self):
        caller = """from api import cost as quote
def run():
    quote(2,5)
    quote(2)
    quote(2,rate=7)
"""
        r = self.change(
            "def cost(items,rate=1): pass", "def cost(items,tax=0,rate=1): pass", caller
        )
        [f] = r["findings"]
        self.assertEqual((f["rule"], r["exit_code"]), ("OG102", 1))
        self.assertEqual(f["related"], [{"path": "caller.py", "line": 3, "symbol": "run"}])
        self.assertEqual(f["evidence"]["matched_callers"], 1)

    def test_unseen_consumers_only_produce_advice(self):
        a = "class Client:\n    def go(self, q,limit=1): pass"
        b = "class Client:\n    def go(self, q,filter=None,limit=1): pass"
        r = self.change(a, b)
        [f] = r["findings"]
        self.assertEqual((r["exit_code"], f["level"], f["scope"]), (0, "advice", "Client.go"))
        self.assertEqual(f["evidence"]["position"], 2)
        self.assertEqual(f["evidence"]["previous"], "limit")
        self.assertEqual(self.change(a, b, fail_on="any")["exit_code"], 1)
        self.assertEqual(
            self.change(a, a.replace("limit=1", "limit=1,filter=None"))["findings"], []
        )

    def test_repaired_call_does_not_count_as_exposed(self):
        a = "def cost(x, rate=1): pass"
        b = "def cost(x, extra=1, rate=1): pass"
        caller = "from api import cost\ncost(2,3)"
        r = self.change(a, b, caller, caller.replace("2,3", "2,rate=3"))
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(r["findings"][0]["evidence"]["matched_callers"], 0)

    def test_new_slot_without_a_shared_call_shape(self):
        r = self.change("def go(a,b):pass", "def go(a,c,b):pass", "import api\napi.go(1,2)")
        self.assertEqual([f["rule"] for f in r["findings"]], ["OG101"])

    def test_duplicate_sites_and_single_cause(self):
        from oracleguard.review_report import render

        src = "from api import send\nsend(1)\nsend(2)"
        r = self.change("def send(x):pass", "def send(x,tag):pass", src)
        self.assertEqual((r["summary"]["groups"], r["summary"]["previously_bound"]), (1, 2))
        self.assertEqual(len(r["findings"]), 2)
        for fmt in ("text", "markdown", "html"):
            rendered = render(r, fmt)
            self.assertEqual(rendered.count("OG101"), 1)
            self.assertIn("caller.py:2", rendered)
            self.assertIn("caller.py:3", rendered)
        self.assertIn("Before (x)", render(r, "text"))
        self.assertEqual(render(r, "sarif").count('"ruleId": "OG101"'), 2)
        changed = self.change(
            "def send(x):pass", "def send(x,tag):pass", src, src + "\nother()"
        )
        self.assertEqual(changed["summary"]["previously_bound"], 0)

    def test_promotion_from_advice_is_new(self):
        r = self.change(
            "from other import *\ndef go(key):pass", "def go(key):pass", "import api\napi.go()"
        )
        self.assertEqual(r["summary"]["blocking"], 1)
        self.assertEqual(r["findings"][0]["state"], "new")

    def test_added_lookalike_does_not_inflate_shared_calls(self):
        src = "from api import send\nsend(1,2)"
        r = self.change("def send(x,y):pass", "def send(y,x):pass", src, src + "\nsend(1,2)")
        self.assertEqual(r["findings"][0]["evidence"]["matched_callers"], 1)

    def test_repeated_calls_and_keyword_variants(self):
        r = self.change(
            "def fit(x,y=3):pass",
            "def fit(x,/,*,y):pass",
            "from api import fit\nfit(2)\nfit(x=2,y=4)\nfit(2,5)\nfit(2,y=1)",
        )
        self.assertEqual([f["line"] for f in r["findings"]], [2, 3, 4])
        self.assertEqual(r["summary"]["blocking"], 3)

    def test_body_only_changes_do_not_change_call_binding(self):
        r = self.change(
            "def fit(x):return x", "def fit(x):return x+1", "import api\ny=api.fit(1)"
        )
        self.assertEqual((r["exit_code"], r["findings"]), (0, []))

    def test_ambiguous_declaration(self):
        for source in (
            "def go(x,y):pass\ndef go(a):pass",
            "from other import go\ndef go(x,y):pass",
            "@overload\ndef go(x,y):pass",
            "def go(x,y):pass\ngo=custom",
        ):
            r = self.change("def go(x):pass", source, "from api import go\ngo(1)")
            self.assertFalse(r["findings"], source)

    def test_private_names_require_a_local_call(self):
        a = "def _pair(x,y):pass"
        b = "def _pair(y,x):pass"
        self.assertFalse(self.change(a, b)["findings"])

    def test_call_inside_method_local_import(self):
        caller = "class Client:\n    def run(self):\n        from api import load\n        return load(2)"
        r = self.change("def load(item):pass", "def load(item,key):pass", caller)
        [f] = r["findings"]
        self.assertEqual((f["line"], f["scope"]), (4, "Client.run"))

    def test_decorated_interfaces_skip(self):
        for params in [
            "@dec\ndef go(a,b):pass",
            "@decorate\nclass Foo:\n    def go(self,a,b):pass",
            "class Foo:\n    @classmethod\n    def go(cls,a,b):pass",
        ]:
            r = self.change(params, params.replace("a,b", "b,a"))
            self.assertEqual(r["summary"]["signatures_compared"], 0)

    def test_rejected_call_never_counts_as_a_shared_binding(self):
        r = self.change(
            "def query(prefix,limit=5):pass",
            "def query(prefix,offset=0,limit=5):pass",
            'from api import query\nquery("x",3,limit=4)',
        )
        self.assertEqual(r["summary"]["blocking"], 0)
        self.assertEqual(r["findings"][0]["level"], "advice")

    def test_plain_constructor_and_self_dispatch(self):
        a = "class Client:\n    def __init__(self, key): pass\n    def go(self, job): pass\n    def next(self): self.go(1)"
        b = a.replace("key)", "key, env)").replace("job)", "job, lane)")
        r = self.change(a, b, "from api import Client\nClient(1)")
        self.assertEqual(
            [(f["line"], f["evidence"]["target"]) for f in r["findings"]],
            [(4, "api.Client.go"), (2, "api.Client")],
        )

    def test_instances_and_unchanged_consumer(self):
        a = "class Client:\n    def go(self, item, n=3): pass"
        b = a.replace("n=3", "cache=None,n=3")
        src = """from api import Client as C
def run():
    client = C()
    client.go(1,3)
    C().go(1,3)
    C().go(1,n=3)
"""
        [f] = self.change(a, b, src)["findings"]
        self.assertEqual(f["rule"], "OG102")
        self.assertEqual([e["line"] for e in f["related"]], [4, 5])

    def test_dynamic_instances_and_unbound_method_excluded(self):
        a = "class Client:\n    def run(self, job, key): pass"
        for code in (
            "Client.run(client,job,key)",
            "c=Client()\nc=factory()\nc.run(1)",
            "c=Client()\nc.run=replacement\nc.run(1)",
            "Client.run=replacement\nClient().run(1)",
            "def go(c): c.run(1)",
            "from pytest import raises as expected\nwith expected(TypeError): Client().run(1)",
        ):
            self.assertFalse(
                self.change("", a, "from api import Client\n" + code)["findings"], code
            )
        for cls in (
            a.replace("Client:", "Client(Base):"),
            a + "\n    def __new__(cls): pass",
            a + "\n    def __init__(self): self.run=replacement",
            a + "\n    def __getattr__(self,key): pass",
        ):
            self.assertFalse(
                self.change("", cls, "from api import Client\nClient().run(1)")["findings"]
            )

    def test_explicit_reexports_and_cycles(self):
        folder = self.head / "pkg"
        folder.mkdir()
        init = folder / "__init__.py"
        init.write_text("from .core import work as task", encoding="utf8")
        (folder / "core.py").write_text("def work(x,y): pass", encoding="utf8")
        call = "from pkg import task\ntask(1)"
        [f] = self.change("", "", call)["findings"]
        self.assertEqual(f["evidence"]["target"], "pkg.core.work")
        for decl in (
            "from pkg import task",
            "from .core import *",
            "from .core import work as task\ntask=other",
        ):
            init.write_text(decl, encoding="utf8")
            self.assertFalse(self.change("", "", call)["findings"])

    def test_cleanup_and_caught_exception(self):
        call = "from api import store\ntry: store()\nexcept TypeError: pass\nfinally: store()"
        [f] = self.change("def store(): pass", "def store(key):pass", call)["findings"]
        self.assertEqual(f["line"], 4)

    def test_private_function_changed_with_local_caller(self):
        [f] = self.change("def _f(x,y):pass", "def _f(y,x):pass", "import api\napi._f(1,2)")[
            "findings"
        ]
        self.assertEqual(f["level"], "review")

    def test_field_constructor_is_conditional_and_traced(self):
        src = """from api import Queue
class App:
    def __init__(self, active):
        if active:
            self.q=Queue()
    def send(self):
        try:
            self.q.put()
        except Exception:
            log_failure()
            raise
"""
        old = "class Queue:\n    def put(self): pass"
        new = "class Queue:\n    def put(self,item): pass"
        [f] = self.change(old, new, src)["findings"]
        self.assertEqual(f["level"], "advice")
        self.assertEqual(f["related"][1], dict(path="caller.py", line=5, symbol="self.q"))
        self.assertTrue(f["evidence"]["bound_in_base"])
        for edit in (
            src.replace("raise", "pass"),
            src + "    def reset(self): self.q=other",
            src + "    def reset(self): self.q.put=fn",
            src + "    def bind(self,x): setattr(self,x,fn)",
            src.replace("self.q=Queue()", "self.q=adapt(Queue())"),
        ):
            self.assertFalse(self.change(old, new, edit)["findings"])

    def test_exception_logging_and_reraise(self):
        caller = """import api
try: api.run()
except Exception:
    save()
    raise
"""
        old = "def run(): pass"
        new = "def run(task): pass"
        self.assertEqual(self.change(old, new, caller)["summary"]["blocking"], 1)
        self.assertFalse(self.change(old, new, caller.replace("raise", "pass"))["findings"])
