"""Bounded, deterministic checks of a declarative assertion against its contract."""

import keyword
from collections.abc import Iterator
from typing import Any

from .contracts import domain, key, require, shape
from .expressions import Predicate, Unsupported
from .guidance import mutations, permutation_proof, suggestion

DEFAULT_LIMIT = 1_000
MAX_LIMIT = 10_000


def _joint(accepted: list, rejected: list):
    """Produce a certificate when every slot of a rejected vector has an accepted donor."""
    seen = {}
    for row in accepted:
        if type(row) is list:
            for i, v in enumerate(row):
                seen.setdefault((len(row), i, v), row)
    for row in rejected:
        if type(row) is not list or not row:
            continue
        donors = [seen.get((len(row), i, v)) for i, v in enumerate(row)]
        if any(d is None for d in donors):
            continue
        support = []
        slots = []
        for donor in donors:
            if donor not in support:
                support.append(donor)
            slots.append(support.index(donor))
        return {"rejected": row, "accepted": support, "source_by_position": slots}
    return None


def _take(it: Iterator, limit: int):
    for _ in range(limit):
        try:
            yield next(it)
        except StopIteration:
            return


def audit(case: dict, *, limit: int = DEFAULT_LIMIT, probe: bool = False) -> dict[str, Any]:
    """Check one JSON-compatible case. Raise ContractError for malformed configuration.

    A review is backed by a concrete witness. A clean result requires complete
    coverage of the declared legal domain. Invalid probes are always optional.
    """
    return _audit(case, limit=limit, probe=probe)


def _audit(case, *, limit, probe, group=None) -> dict[str, Any]:
    """Only a scanner-validated helper can supply a grouped predicate."""
    require(type(limit) is int and 1 <= limit <= MAX_LIMIT, f"limit must be 1..{MAX_LIMIT}")
    require(type(probe) is bool, "probe must be a boolean")
    require(type(case) is dict, "case must be an object")
    require(
        not (case.keys() - {"name", "assertion", "contract", "variable", "invalid", "intent"}),
        "unknown case field",
    )
    name, text = case.get("name"), case.get("assertion")
    require(
        type(name) is str and 0 < len(name.strip()) <= 160,
        "expected a name of 1–160 characters",
    )
    require(
        type(text) is str and 0 < len(text.strip()) <= 4096,
        "expected an assertion of 1–4096 characters",
    )
    var = case.get("variable", "result")
    require(
        type(var) is str
        and var.isascii()
        and var.isidentifier()
        and not keyword.iskeyword(var),
        "invalid variable name",
    )
    intent = case.get("intent", "contract")
    require(intent in ("contract", "snapshot"), "intent must be contract or snapshot")
    spec = domain(case.get("contract"))
    probes = case.get("invalid", [])
    require(type(probes) is list and len(probes) <= 32, "expected at most 32 invalid probes")
    require(not probes or spec.closed, "invalid probes require a complete contract")
    for probe in probes:
        if spec.kind == "sequence_property":
            require(type(probe) is bool, "sequence property probes must be booleans")
        else:
            shape(probe)
        require(not spec.allows(probe), "an invalid probe is actually legal")
    require(len({key(x) for x in probes}) == len(probes), "duplicate invalid probe")

    result: dict[str, Any] = dict(
        name=name,
        kind=spec.kind,
        assertion=text,
        status="unknown",
        reason=None,
        checked=0,
        accepted=0,
        rejected=0,
        exhaustive=False,
        invalid_checked=0,
        findings=[],
        examples={},
        joint=None,
        proof=None,
        generated_invalid=[],
        suggestion=None,
    )
    if spec.kind == "topological":
        result["tie_break"] = case["contract"].get("tie_break", "any")
    if intent == "snapshot":
        result.update(status="snapshot", reason="Intentional output pin. Audit skipped.")
        return result

    accepted, rejected = [], []
    outputs = spec.outputs()
    try:
        if group is not None:
            predicate = group
            proof = group.proof
        else:
            predicate = Predicate(text, var)
            proof = permutation_proof(case["contract"], predicate.tree, limit)
        for candidate in _take(outputs, 1 if proof else limit):
            (accepted if predicate.matches(candidate) else rejected).append(candidate)
        if proof:
            result["proof"] = proof
        elif next(outputs, None) is not None:
            result["reason"] = f"Stopped at {limit} legal outputs."
        elif not spec.closed:
            result["reason"] = "The supplied choices may omit legal outputs."
        else:
            result["exhaustive"] = True
        if probe and spec.closed:
            used = {key(p) for p in probes}
            generated = mutations(spec, case["contract"], (accepted or rejected)[0])
            result["generated_invalid"] = [p for p in generated if key(p) not in used][
                : 32 - len(probes)
            ]
            probes = probes + result["generated_invalid"]
        if group is not None:
            result["probe_trace"] = []
        for sample in probes:
            if predicate.matches(sample):
                result["examples"].setdefault("admitted_invalid", sample)
            if group is not None:
                result["probe_trace"].append(
                    {"value": sample, "rejected_at": group.rejected_at}
                )
            result["invalid_checked"] += 1
    except Unsupported as exc:
        result["reason"] = str(exc)
    result.update(
        checked=len(accepted) + len(rejected), accepted=len(accepted), rejected=len(rejected)
    )
    if accepted:
        result["examples"]["accepted"] = accepted[0]
    if rejected:
        result["examples"]["rejected"] = rejected[0]
        result["findings"].append("OG001")
        result["joint"] = _joint(accepted, rejected)
    if "admitted_invalid" in result["examples"]:
        result["findings"].append("OG002")
    if result["findings"]:
        result["status"] = "review"
        result["suggestion"] = suggestion(
            spec,
            case["contract"],
            var,
            accepted,
            rejected,
            probes,
            result["exhaustive"],
            result["proof"],
        )
    elif (result["exhaustive"] or result["proof"]) and not result["reason"]:
        result["status"] = "clean"
    return result
