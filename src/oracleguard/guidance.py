"""Small checkable shortcuts and replacement guards, all over built-in values."""

import ast
from collections import Counter
from math import factorial

from .contracts import MAX_WIDTH, key
from .expressions import Predicate, Unsupported


def permutation_proof(contract, tree, limit):
    """All reads pass through functions constant on a multiset's permutations."""
    if contract["kind"] != "permutation":
        return None
    items = contract["items"]
    total = factorial(len(items))
    for count in Counter(items).values():
        total //= factorial(count)
    if total <= limit:
        return None

    def invariant(n):
        if isinstance(n, ast.Name):
            return False
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            # Predicate already rejected unknown functions, keywords and extra args.
            arg = n.args[0]
            return (
                n.func.id in {"len", "set", "sorted"} and isinstance(arg, ast.Name)
            ) or invariant(arg)
        return all(invariant(child) for child in ast.iter_child_nodes(n))

    if invariant(tree):
        return {"method": "permutation invariance", "legal_count": total}
    return None


def mutations(spec, contract, first):
    """Generate concrete non-members. Never use a limited search as a membership test."""
    if spec.kind == "sequence_property":
        return [not first]
    if spec.kind not in ("permutation", "topological", "shortest_path", "partition"):
        return []
    trials = []
    if first:
        trials.append(first[:-1])
        if len(first) < MAX_WIDTH:
            trials.append(first + first[:1])
        if len(first) > 1:
            trials.append([first[-1], *first[1:]])
            trials.append(first[::-1])
        if spec.kind == "topological":
            for a, b in contract["edges"]:
                if a != b:
                    pair = first.copy()
                    i, j = pair.index(a), pair.index(b)
                    pair[i], pair[j] = pair[j], pair[i]
                    trials.append(pair)
                    break
        if spec.kind == "shortest_path" and len(first) > 2:
            trials.append([first[0], first[-1]])
    else:
        trials.append([0])
    return list({key(p): p for p in trials if not spec.allows(p)}.values())


def suggestion(spec, contract, var, accepted, rejected, probes, complete, proof):
    """Only display a candidate after testing it on the whole known legal domain."""
    if not spec.closed or not (complete or proof):
        return None
    rows = accepted + rejected
    if not rows:
        return None
    if spec.kind == "permutation":
        text = f"sorted({var}) == {sorted(contract['items'])!r}"
    elif spec.kind == "topological" and contract.get("tie_break", "any") == "any":
        edges = [(a, b) for a, b in contract["edges"] if a != b]
        if len(edges) > 12:
            return None
        parts = [f"sorted({var}) == {sorted(contract['nodes'])!r}"]
        parts.extend(f"{var}.index({a!r}) < {var}.index({b!r})" for a, b in edges)
        text = " and ".join(parts)
    elif spec.kind == "shortest_path" and len(rows) <= 8:
        text = f"{var} in {rows!r}"
    else:
        return None
    if len(text) > 1024:
        return None
    invalid = list({key(p): p for p in probes + mutations(spec, contract, rows[0])}.values())
    try:
        guard = Predicate(text, var)
        if not all(guard.matches(y) for y in rows) or any(guard.matches(p) for p in invalid):
            return None
    except Unsupported:
        return None
    return {"assertion": text, "legal_checked": len(rows), "invalid_checked": len(invalid)}
