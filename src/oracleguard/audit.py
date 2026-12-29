"""Bounded, deterministic checks of a declarative assertion against its contract."""

import keyword
from collections.abc import Iterator
from typing import Any

from .contracts import domain, key, require, shape
from .expressions import Predicate, Unsupported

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


def audit(case: dict, *, limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    """Check one JSON-compatible case. Raise ContractError for malformed configuration.

    A review is backed by a concrete witness. A clean result requires complete
    coverage of the declared legal domain. Invalid probes are always optional.
    """
    require(type(limit) is int and 1 <= limit <= MAX_LIMIT, f"limit must be 1..{MAX_LIMIT}")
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
        shape(probe)
        require(not spec.allows(probe), "an invalid probe is actually legal")
    require(len({key(x) for x in probes}) == len(probes), "duplicate invalid probe")

    result = dict(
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
    )
    if intent == "snapshot":
        result.update(status="snapshot", reason="Intentional output pin. Audit skipped.")
        return result

    accepted, rejected = [], []
    outputs = spec.outputs()
    try:
        predicate = Predicate(text, var)
        for candidate in _take(outputs, limit):
            (accepted if predicate.matches(candidate) else rejected).append(candidate)
        if next(outputs, None) is not None:
            result["reason"] = f"Stopped at {limit} legal outputs."
        elif not spec.closed:
            result["reason"] = "The supplied choices may omit legal outputs."
        else:
            result["exhaustive"] = True
        for probe in probes:
            if predicate.matches(probe):
                result["examples"].setdefault("admitted_invalid", probe)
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
    elif result["exhaustive"] and not result["reason"]:
        result["status"] = "clean"
    return result
