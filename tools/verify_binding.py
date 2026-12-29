"""Cross-check argument acceptance against inspect.Signature without evaluating source."""

import ast
import inspect
import json
from itertools import combinations, product

from oracleguard.signatures import drift, signature


def declarations():
    """A small grammar over three names and one extra keyword."""
    P = inspect.Parameter
    for n in range(4):
        for posonly, required, var, kw in product(
            range(n + 1), range(n + 1), range(2), range(2)
        ):
            for suffix in ("", "z", "z=0"):
                text = []
                params = []
                for i, k in enumerate("abc"[:n]):
                    text.append(k if i < required else k + "=0")
                    kind = P.POSITIONAL_ONLY if i < posonly else P.POSITIONAL_OR_KEYWORD
                    params.append(P(k, kind, default=P.empty if i < required else 0))
                    if i + 1 == posonly:
                        text.append("/")
                if var:
                    text.append("*rest")
                    params.append(P("rest", P.VAR_POSITIONAL))
                elif suffix:
                    text.append("*")
                if suffix:
                    text.append(suffix)
                    params.append(
                        P("z", P.KEYWORD_ONLY, default=0 if "=" in suffix else P.empty)
                    )
                if kw:
                    text.append("**options")
                    params.append(P("options", P.VAR_KEYWORD))
                node = ast.parse("def f(" + ",".join(text) + "): pass").body[0]
                yield signature(node), inspect.Signature(params)


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    checked = total = normalized = original_differences = 0
    for actual, reference in declarations():
        total += 1
        for n, size in product(range(6), range(6)):
            for keys in combinations("abczq", size):
                # A keyword that spells a positional-only name is still an
                # unrelated keyword. Some inspect versions bind it to an empty
                # slot. Rename only those keys for a second reference check.
                only = {
                    k for k, p in reference.parameters.items() if p.kind == p.POSITIONAL_ONLY
                }
                names = tuple("other_" + k if k in only else k for k in keys)
                normalized += names != keys
                try:
                    reference.bind(*range(n), **dict.fromkeys(keys))
                    original = True
                except TypeError:
                    original = False
                try:
                    reference.bind(*range(n), **dict.fromkeys(names))
                    accepted = True
                except TypeError:
                    accepted = False
                original_differences += original != accepted
                assert (actual.check(n, keys) is None) == accepted, (actual, n, keys, accepted)
                checked += 1

    def sample(x=1, /, **kwargs):
        return x, kwargs

    def fixed(a=1, b=2, /):
        return a, b

    def mixed(a, b=3, /, c=2, *, z):
        return a, b, c, z

    def variadic(a, b=3, /, c=2, *args, z=4, **kwargs):
        return args, kwargs

    native = 0
    for f, s in [
        (sample, "x=1,/,**kwargs"),
        (fixed, "a=1,b=2,/"),
        (mixed, "a,b=3,/,c=2,*,z"),
        (variadic, "a,b=3,/,c=2,*args,z=4,**kwargs"),
    ]:
        model = signature(ast.parse(f"def f({s}): pass").body[0])
        for n, size in product(range(6), range(6)):
            for keys in combinations("abczx", size):
                try:
                    f(*range(n), **dict.fromkeys(keys))
                    ok = True
                except TypeError:
                    ok = False
                assert ok == (model.check(n, keys) is None), (s, n, keys)
                native += 1
    assert sample(x=3) == (1, {"x": 3})
    assert signature(ast.parse("def f(x=1,/,**kwargs): pass").body[0]).check(0, ("x",)) is None
    # For each reported change independently bind distinguishable values to
    # both signatures and recover the two names receiving the same value.
    shifts = 0
    for left, right in product(
        ("a,b=2", "a,x=0,b=2", "b,a=2", "x,y", "a,*,b=0", "a,b,c", "x,a,b=2", "a,b=0,*,z"),
        repeat=2,
    ):
        a, b = [signature(ast.parse(f"def f({s}): pass").body[0]) for s in (left, right)]
        result = drift(a, b)
        if result:
            for sig, name in [(a, "previous"), (b, "current")]:
                assert sig.check(result["arguments"], result["keywords"]) is None
                mapping = dict(
                    zip(sig.positional, range(1, result["arguments"] + 1), strict=False)
                )
                assert mapping[result[name]] == result["position"]
            shifts += 1
    print(
        json.dumps(
            dict(
                signatures=total,
                checked=checked,
                normalized=normalized,
                inspect_differences=original_differences,
                native=native,
                shifts=shifts,
                disagreements=0,
            )
        )
    )


if __name__ == "__main__":
    main()
