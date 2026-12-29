# OracleGuard

[简体中文](README.zh-CN.md) · [Download](https://github.com/wicalgambles-jpg/OracleGuard/releases/latest) · [Contract reference](docs/contracts.md) · [Tests](https://github.com/wicalgambles-jpg/OracleGuard/actions/workflows/tests.yml)

**Review Python changes without installing the project.** OracleGuard checks calls against local definitions and tests against supported contracts. It can point to a caller in a file the patch never touched. All analysis runs locally, without importing the project or invoking a model.

## Review a change

Download [oracleguard.pyz](https://github.com/wicalgambles-jpg/OracleGuard/releases/latest/download/oracleguard.pyz) and use Python 3.11 or newer. Run from your repository with a trusted copy of the app outside it.

```sh
git archive --format=zip --output=../before.zip HEAD
python -I ../oracleguard.pyz review . --base ../before.zip
```

This compares the working directory, including eligible untracked Python files, to the last commit. Replace `HEAD` with another revision for committed changes. Two directories or two local ZIPs work too. Omit `--base` for a single snapshot.

Try the [example change](examples/review/README.md) from this checkout.

```sh
python -I oracleguard.pyz review examples/review/after --base examples/review/before --format html -o review.html
```

Open `review.html`. The example exits 1. It shows three issues for review and one conditional note.

| Location | What changed |
|---|---|
| `desk.py:5` | The second argument of `price(3, 4)` now binds to `extra`. The caller still passes a legal number of arguments. |
| `desk.py:6` | `label("book")` still supplies one argument. The updated definition also requires `lane`. |
| `checks.py:7` | The dispatch graph gained a sealing step. The old test rejects the new legal order. |
| `checks.py:11` | The test depends on directory enumeration order. OracleGuard does not read the directory. |

## Add a pull request check

Save [this workflow](examples/oracleguard.yml) as `.github/workflows/oracleguard.yml`. It runs the [composite action](action.yml) with read-only repository access. No test dependencies, API keys or custom rule file are required.

```yaml
name: OracleGuard
on: pull_request
permissions:
  contents: read
jobs:
  review:
    runs-on: ubuntu-latest
    timeout-minutes: 6
    steps:
      - uses: wicalgambles-jpg/OracleGuard@v1.0.0
```

The action compares the PR base and proposed merge. By default, new review findings fail the check. Existing findings and conditional advice stay out of the failure count. Incomplete input exits 2 even with `--fail-on none`. Use `--require contracts` when a call-only check would be insufficient.

**Coverage matters.** On six release pairs, the proposed snapshots contained 4,028 assertion sites. None matched the test contracts or directory-order checks. The same run compared 2,508 signatures. In two separate historical changes, the analyzer traced 17 newly incompatible calls to unchanged files. See the [measurements and misses](docs/validation.md) and [reference for CLI, Python, JSON and SARIF](docs/review.md).

## Scan existing tests

Use `scan` to inspect a directory of tests with the same app.

```sh
python -I oracleguard.pyz scan tests/
python -I oracleguard.pyz scan tests/ --explain --format json -o review.json
```

Try [a small unmarked example](examples/discovery.py) with `scan examples/discovery.py`. Even without igraph installed, you can see which alternative ordering the assertion rejects. Findings exit 1. The report distinguishes matched and skipped sites. **Zero matches exits 2.** A passing scan covers only matched contracts.

The [scanner](docs/scan.md) handles selected graphlib, SymPy, Dask, more-itertools, igraph, rustworkx and NetworkX calls. On [seven pinned files](docs/field.md) the default matches 34 of 940 assertion sites. Two rules first bundled in 0.3 account for the increase from 20 in 0.2. Inspect the skipped sites before using the results in CI.

## Follow a value through helpers

Try the examples from a checkout. Neither command imports the example file.

```sh
python -I oracleguard.pyz scan examples/helpers.py
python -I oracleguard.pyz scan examples/validator.py --format html -o order.html
```

In [helpers.py](examples/helpers.py), `keys_for` calls `shuffle` and converts its result to a set. The report follows both calls and shows how a repeated item slips through. This example exits 1. In [validator.py](examples/validator.py), two guards protect the same order. See which line rejects each invalid probe. This example exits 0.

`scan` traces helpers in one file. `review` also follows supported imports across files. Use `--no-flow` to compare direct matches. See the [NetworkX replay and limits](docs/flow.md) for a real three-assertion helper.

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

For offline installation, download the wheel from the release and install it with `python -m pip install --no-index oracleguard_tests-1.0.0-py3-none-any.whl`.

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
