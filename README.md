# OracleGuard

[简体中文](README.zh-CN.md) · [Download](https://github.com/wicalgambles-jpg/OracleGuard/releases/latest) · [Contract reference](docs/contracts.md) · [Tests](https://github.com/wicalgambles-jpg/OracleGuard/actions/workflows/tests.yml)

**Find Python assertions that reject valid answers.** Give OracleGuard the rules for a result and the assertion that checks it. Get a concrete counterexample, even when your current implementation always returns the same answer.

A build and a lint job must both finish before shipping. Which one runs first is up to the scheduler. A test that pins the entire order can fail on a perfectly valid schedule.

```python
# oracleguard: {"kind":"topological","nodes":["build","lint","ship"],"edges":[["build","ship"],["lint","ship"]]}
assert result == ["build", "lint", "ship"]
```

```text
OG001  Rejects a legal output
Legal · accepted: ["build", "lint", "ship"]
Legal · rejected: ["lint", "build", "ship"]
```

Check the required jobs and both dependencies. Leave the independent jobs free to swap. See [before](examples/pipeline.py) and [after](examples/fixed.py).

## Run it in a minute

**Python 3.11+ · zero runtime dependencies · MIT**. Download [oracleguard.pyz](https://github.com/wicalgambles-jpg/OracleGuard/releases/latest/download/oracleguard.pyz). No install or account is needed.

```sh
python oracleguard.pyz demo
python oracleguard.pyz demo --format html -o report.html
```

Open `report.html` locally. To check the example above, save it in `schedule.py` and run `python oracleguard.pyz check schedule.py`. The intentional finding exits with code 1.

For an installed command, run these commands from a checkout in a virtual environment.

```sh
python -m pip install .
oracleguard demo
oracleguard check examples/fixed.py
oracleguard check examples/contracts.json --format json
```

For offline installation, download the wheel from the release and install it with `python -m pip install --no-index oracleguard_tests-0.1.0-py3-none-any.whl`.

## See why the assertion fails

Suppose a partition allows either order within each half. A test accepts two whole lists. A third list takes its left half from one and its right half from the other. Every value has already passed at that position, yet the combination fails. The report shows where each value came from.

<img src="docs/report.png" width="680" alt="A partition guard rejects [2, 1, 7, 8]. The first two values come from accepted list one and the last two from accepted list two.">

Reproduce the report with `oracleguard check examples/contracts.json --format html -o blocks.html`. This fixture intentionally has one finding.

## What you can check

| Contract | Legal results |
|---|---|
| `permutation` | Every order with the original item counts |
| `partition` | Items below the pivot first, with any order inside each block |
| `topological` | Every node once, respecting directed dependencies |
| `shortest_path` | All minimum-hop paths in a directed, unweighted graph |
| `choices` | Explicit legal alternatives, treated as incomplete unless you set `complete` |

**OG001** shows a legal output the assertion rejects. **OG002** shows an invalid probe it accepts. You supply invalid probes, and OracleGuard checks that they really violate the declared contract. A comparison of sets, for example, can overlook a lost duplicate.

## Use it from Python

```python
from oracleguard import audit

report = audit(
    {
        "name": "two copies of A",
        "contract": {"kind": "permutation", "items": ["A", "A", "B"]},
        "assertion": "set(result) == {'A', 'B'}",
        "invalid": [["A", "B", "B"]],
    }
)
assert report["findings"] == ["OG002"]
```

## Use it in CI

Run `oracleguard check tests/schedule.py` on **explicitly annotated** files. Supply multiple files in the same command, or keep assertions and contracts together in [JSON](examples/contracts.json). The checker parses markers and a [small assertion language](docs/contracts.md#assertions). It never imports the input file or calls the code under test.

| Exit | Meaning for `check` |
|---|---|
| 0 | At least one checked case, all checked cases clean |
| 1 | At least one concrete finding and no unknown cases |
| 2 | Invalid input, unknown case, or only skipped snapshots |

A case with a concrete finding stays reviewable even when the search is incomplete. The default limit is 1,000 legal outputs per case. An incomplete search without a finding returns **unknown**. Use `intent: "snapshot"` for a deliberate fixed-output test. [Details and limits](docs/contracts.md#coverage-and-limits).

**Scope.** Use small, explicit contracts for human-written or AI-generated assertions. OracleGuard cannot infer undocumented requirements, identify how a test was generated, or prove it catches all defects. Reports include input excerpts and examples. Keep sensitive reports local.

[Contributing and verification](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
