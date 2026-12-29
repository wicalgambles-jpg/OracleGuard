"""Static inputs. OracleGuard reads the markers and does not call the functions."""


def test_release_order(steps):
    # oracleguard: {"kind":"topological","nodes":["compile","docs","publish"],"edges":[["compile","publish"],["docs","publish"]],"variable":"steps"}
    assert steps == ["compile", "docs", "publish"]


def test_packages(result):
    # oracleguard: {"kind":"permutation","items":["core","ui","ui"],"invalid":[["core","core","ui"]]}
    assert set(result) == {"core", "ui"}
