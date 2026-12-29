# OracleGuard

[简体中文](README.zh-CN.md) · [Download](https://github.com/wicalgambles-jpg/OracleGuard/releases/latest) · [Contract reference](docs/contracts.md) · [Tests](https://github.com/wicalgambles-jpg/OracleGuard/actions/workflows/tests.yml)

**Find Python assertions that reject valid answers or accept invalid ones.** OracleGuard reads test code as data. It can recover a contract from a supported API call, apply a shared rule for your own function, or check a contract you provide.

## Scan existing tests

Download [oracleguard.pyz](https://github.com/wicalgambles-jpg/OracleGuard/releases/latest/download/oracleguard.pyz) and run it with Python 3.11 or newer. No test dependencies, service or account required.

```sh
python -I oracleguard.pyz scan tests/
python -I oracleguard.pyz scan tests/ --explain --format json -o review.json
```

Try [a small unmarked example](examples/discovery.py) with `scan examples/discovery.py`. Even without igraph installed, you can see which alternative ordering the assertion rejects. Findings exit 1. The report distinguishes matched and skipped sites. **Zero matches exits 2.** A passing scan covers only matched contracts.

The [scanner](docs/scan.md) handles selected graphlib, SymPy, Dask, more-itertools, igraph, rustworkx and NetworkX calls. On [seven pinned files](docs/field.md) the default now matches 34 of 940 assertion sites. Two built-in rules account for the increase from 20. Inspect the skipped sites before using the results in CI.

## Follow a value through helpers

Try the examples from a checkout. Neither command imports the example file.

```sh
python -I oracleguard.pyz scan examples/helpers.py
python -I oracleguard.pyz scan examples/validator.py --format html -o order.html
```

In [helpers.py](examples/helpers.py), `keys_for` calls `shuffle` and converts its result to a set. The report follows both calls and shows how a repeated item slips through. This example exits 1. In [validator.py](examples/validator.py), two guards protect the same order. See which line rejects each invalid probe. This example exits 0.

Tracing is local to one file. Use `--no-flow` to compare direct matches. See the [NetworkX replay and limits](docs/flow.md) for a real three-assertion helper. OracleGuard focuses on test assertions. General code review is outside its scope.

## Describe a rule once

Map your imported function's positional arguments in [team-rules.json](examples/team-rules.json). The same rule checks both calls in [team.py](examples/team.py).

```sh
python -I oracleguard.pyz scan examples/team.py --rules examples/team-rules.json
```

## Specify a contract explicitly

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

To see four cases without a checkout, run the bundled demo.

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

For offline installation, download the wheel from the release and install it with `python -m pip install --no-index oracleguard_tests-0.3.0-py3-none-any.whl`.

## See why the assertion fails

Suppose a partition allows either order within each half. A test accepts two whole lists. A third list takes its left half from one and its right half from the other. Every value has already passed at that position, yet the combination fails. The report shows where each value came from.

<img src="docs/report.png" width="680" alt="A partition guard rejects [2, 1, 7, 8]. The first two values come from accepted list one and the last two from accepted list two.">

Reproduce the report with `oracleguard check examples/contracts.json --format html -o blocks.html`. This fixture intentionally has one finding.

## What you can check

| Contract | Legal results |
|---|---|
| `permutation` | Every order with the original item counts |
| `partition` | Items below the pivot first, with any order inside each block |
| `topological` | Every node once, with explicit tie and self-loop policies |
| `sequence_property` | Boolean checks for equality, distinctness, palindrome or nondecreasing order |
| `shortest_path` | All minimum-hop paths in a directed, unweighted graph |
| `choices` | Explicit legal alternatives, treated as incomplete unless you set `complete` |

**OG001** shows a legal output the assertion rejects. **OG002** shows an invalid probe it accepts. A comparison of sets, for example, can overlook a lost duplicate. `scan` tries generated probes by default. In `check`, supply probes or use `--probe`. OracleGuard tests each probe against the contract first.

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

A case with a concrete finding stays reviewable even when the search is incomplete. The default limit is 1,000 legal outputs per case. An incomplete search without a finding or a proof returns **unknown**. Use `intent: "snapshot"` for a deliberate fixed-output test. For discovery jobs, `scan tests/ --min-sites 10` exits 2 if fewer than ten sites match. Set the threshold to suit your repository. [Details and limits](docs/contracts.md#coverage-and-limits).

**Scope.** Use small, explicit contracts for human-written or AI-generated assertions. OracleGuard cannot infer undocumented requirements, identify how a test was generated, or prove it catches all defects. Reports include input excerpts and examples. Keep sensitive reports local.

[Contributing and verification](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
