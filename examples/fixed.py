"""Equivalent task contracts with guards that preserve the required invariants."""


def test_release_order(steps):
    # oracleguard: {"kind":"topological","nodes":["compile","docs","publish"],"edges":[["compile","publish"],["docs","publish"]],"variable":"steps","invalid":[["docs","publish","compile"],["compile","compile","publish"]]}
    assert (
        sorted(steps) == ["compile", "docs", "publish"]
        and steps.index("compile") < steps.index("publish")
        and steps.index("docs") < steps.index("publish")
    )


def test_packages(result):
    # oracleguard: {"kind":"permutation","items":["core","ui","ui"],"invalid":[["core","core","ui"]]}
    assert sorted(result) == ["core", "ui", "ui"]
