# Reviewing a Python change

[Quick start](../README.md) · [Example change](../examples/review/README.md) · [Measured limits](validation.md) · [JSON Schema](review.schema.json)

## Start with a decision

A new implementation changes a function that other modules already call. Should the callers be updated in the same change? OracleGuard compares the two snapshots independently, resolves the definitions it can identify and points back to the affected lines. Keep a normal test suite and a type checker. Review does not establish runtime reachability or the intended meaning of a function.

```sh
python -I oracleguard.pyz review after/ --base before/
python -I oracleguard.pyz review after/ --base before/ --format markdown
python -I oracleguard.pyz review after/ --base before/ --format json -o review.json
python -I oracleguard.pyz review after/ --base before/ --format sarif -o review.sarif
python -I oracleguard.pyz review after/ --base before/ --format html -o review.html
```

Use a trusted program outside the trees under review. Output files must be new. Compare two directories, two ZIPs or one of each. A [Git archive](https://git-scm.com/docs/git-archive) lets you inspect committed files without making a second checkout.

```sh
git archive --format=zip --output=../old.zip HEAD~1
git archive --format=zip --output=../new.zip HEAD
python -I ../oracleguard.pyz review ../new.zip --base ../old.zip
```

With no `--base`, the report lists current findings. In a comparison, the default report lists new findings. `--include-existing` also displays matched findings without counting them against the failure policy. `no_longer_reported` includes old findings that disappeared, even if a file vanished or a check became unsupported. The boolean `same_scope_checked` indicates only that a check of that rule was available in the same scope.

## What to do with a finding

| Rule | Evidence | Default |
|---|---|---|
| OG001 | A supported contract admits a value rejected by the assertion. Check the API's actual tie policy. | Review |
| OG002 | A specific invalid probe satisfies the assertion. Check whether other guards enforce the missing property. | Review |
| OG003 | Equality depends on an enumeration order. A conditional swap illustrates the risk. No listing is performed. | Advice |
| OG101 | An argument shape fails against a local signature. The report points at the definition and caller. | Review, or advice for the conditional cases below |
| OG102 | A retained parameter moved. One shared legal argument shape binds a position to a different parameter. | Review with matching local calls, otherwise advice for public names |

**Boundaries.** A call can fail for other reasons or occur only on an unreachable branch. A deliberately invalid call may be useful in a test. A parameter move can be intentional. No finding establishes that a defect ran. The tool cannot identify who wrote a test or infer undocumented requirements.

### Calls and definitions

- Review recognizes explicit imports, aliases, relative imports, short chains of package exports, ordinary functions, selected constructors and simple instance methods. It checks required, optional, positional-only and keyword-only parameters, excess arguments, repeated binding and unexpected keywords. For constructors, the class must own an ordinary initializer and have a supported base chain.
- Calls via a uniquely assigned `self` field, uncertain exception handlers and definitions after wildcard imports give advice for OG101. Selected explicit exception probes are skipped. An `except Exception` block that reports the exception in a single error log can give advice. A bare re-raise at the end of a logging handler preserves the check.
- An unambiguous `from … import …` within a function branch can support advice for a later call in that block. A literal `sys.path.insert(0, str(ROOT / "lib"))` where `ROOT` is built from `Path(__file__).parent` can suggest a definition in that directory for calls from the same file. The analyzer never updates the Python path. Verify the actual import order or specify the root explicitly.
- A comparison can mark OG101 with `bound_in_base` when the same target accepted the call at the same offset in an unchanged source file. Comparison normalizes UTF-8 BOM and newlines. No runtime values are inspected. Display groups combine identical messages and signatures of the same state and level. JSON and SARIF keep individual sites.
- OG102 compares a common legal argument shape and requires the same resolved target, source path, enclosing name and structurally equal call in both snapshots to report a local caller. A count-preserving match avoids inflating evidence with newly duplicated calls. Private names need a local match. Only the first supported positional shift per declaration is shown. Removing or renaming a parameter alone can fall outside this check.
- Decorators, unpacked arguments, complex inheritance, reflective calls, dynamic receivers, callbacks and imports outside the supplied files can all limit coverage. Local overrides, metaclasses, monkey-patching, changing import paths, conditional definitions and stubs can change the actual target. Do not rely on inferred calls as a proof of behavior.

### Assertions

The [contract reference](contracts.md), [scanner](scan.md) and [helper examples](flow.md) describe the supported forms. Review adds bounded local imports, using a helper's own namespace. A project module named like a supported library disables automatic contract inference for that library. Supply `--rules path.json` to reuse explicit mappings across both snapshots. An inline marker is an explicit claim by the author. `--no-flow` disables helper expansion for assertions. `--no-probes` disables generated invalid probes. `--limit` accepts 1 to 10,000 legal outputs per contract and defaults to 1,000.

OG003 considers selected uses of [os.listdir](https://docs.python.org/3/library/os.html#os.listdir), [pathlib directory iteration](https://docs.python.org/3/library/pathlib.html#pathlib.Path.iterdir) and [glob](https://docs.python.org/3/library/glob.html). It can trace simple sorted comparisons, names from a path iterator, small straight-line wrappers and selected equality helpers. It checks for concrete distinct names or presents a symbolic condition. A particular file system may always return the same order. Verify the fixture and any stronger guarantee supplied by the program.

A comparison against the first selected name can depend on the order as well. A small file-reading helper in a test is considered only when the tool sees two matching fixture writes with different literal contents and exactly one of the two agrees with the equality. It reports the source lines without reading the directory or files. Check that both entries can actually be present. The optional JSON field `evidence.selection` distinguishes `first` from `first_read`.

### Coverage and exit codes

| Exit | Meaning |
|---|---|
| 0 | At least one supported check or paired signature, no incomplete result and nothing selected by the failure policy. |
| 1 | At least one new or current finding selected by the policy, with no incomplete result. |
| 2 | A reading, parsing, configuration or resource error, an incomplete contract, no supported checks or a missing required check. |

`--fail-on review` is the default. `--fail-on any` includes advice. `--fail-on none` keeps findings visible without exiting 1. Errors take precedence. A fatal input error can end the CLI with stderr and no JSON. Use `--require calls`, `--require contracts` or `--require order` to demand coverage of a particular check in the proposed source. Repeat it to require several. Paired signatures alone do not satisfy `--require calls`. A snapshot assertion with an explicit opt-out does not satisfy `--require contracts`.

Coverage counts recognized assertion forms, contract sites and checks, order sites, helper comparisons, skipped assertions, calls and paired signatures. The assertion total includes recognized custom equality collectors even if they do not use an assert statement. One check may involve several assertions. The call denominator counts syntax nodes, including nested expressions. Some calls are skipped because of their context. Unresolved calls were visited but could not be checked. A green comparison covers only the checked sites.

### Import paths and input limits

Review recognizes a conventional `src/` layout unless `src/__init__.py` is present. A nested package can require an extra import root.

```sh
python -I oracleguard.pyz review after/ --base before/ --source-root packages/shop/src
```

Use relative POSIX paths inside both snapshots, up to 16 roots. Longer roots take priority. Duplicate module names can block resolution. The text and HTML reports suggest up to three candidate directories for unresolved local imports. Check the actual Python path before adding one. Routine hints are hidden in a complete CI summary.

Use UTF-8 source for the Python version running the analyzer. Parsing follows that interpreter. Each tree is limited to 25,000 entries, 1,000 Python files, 1 MiB per file, 16 MiB of Python source, 600,000 syntax nodes, 500 contract checks and 1,000 findings. Hidden directories, common environments and build outputs are skipped. Review avoids linked directories and rejects linked Python inputs. It does not consult Git ignore rules. Large trees may need to be split at a package boundary. Keep related callers in the same snapshot.

ZIP inputs must fit in 32 MiB. Python members may be stored or deflated. No files are extracted. A single enclosing directory ending in the archive's 40-character Git revision is stripped for GitHub commit archives. Use unprefixed paths with local Git archives. Invalid paths, duplicate Python paths, encryption or unsupported compression can prevent a check. Use an isolated runner with resource limits for untrusted input. Parsing data still consumes memory and CPU.

## Pull requests

Copy the [workflow](../examples/oracleguard.yml) into `.github/workflows/`. The [action](../action.yml) uses two shallow checkouts with persisted credentials disabled and a pinned Python setup step. The default `pull_request` event compares the base with [GitHub's test merge](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request). Use `contents: read`. The action writes a [job summary](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#adding-a-job-summary) and step outputs. It does not post a comment, install the project or upload a report. Checkout and runner setup require GitHub access. Local analysis works offline.

Pin the action to a reviewed full commit for a fixed dependency. Supported inputs are `fail-on`, `require` for a single check, `source-root` for one additional directory, and `base-sha` for an explicit full base commit in the same repository. A push workflow must provide a base SHA. The proposed revision is `github.sha`. The action refuses `pull_request_target`. Set a job timeout. Use an isolated GitHub-hosted runner. The two temporary checkouts stay on the runner for the life of the job.

Outputs are `introduced`, `blocking` and `previously-bound`. Markdown omits assertion inputs and examples but contains paths and symbol names. It limits display to 50 groups and 10 errors, with capped related locations. Keep detailed reports private when they contain sensitive values.

## Stable interfaces in 1.x

```python
from oracleguard.review import review

report = review("examples/review/after", base="examples/review/before")
assert report["summary"]["previously_bound"] == 1
assert report["exit_code"] == 1
```

`review(head, *, base=None, rules=None, limit=1000, probe=True, flow=True, fail_on="review", include_existing=False, source_roots=(), required=())` accepts paths and returns JSON-compatible data. Supply the decoded rule mapping in Python. Invalid options and fatal inputs can raise `oracleguard.ContractError`. Existing `audit`, `scan`, `check` and `demo` entry points remain available.

The [version 1 JSON schema](review.schema.json) defines the structured report. Consumers should tolerate new fields and new rule identifiers. Locations are relative to the snapshot and lines start at one. OG101's `byte_offset` is a zero-based UTF-8 offset. The `fingerprint` represents rule, priority, location by path and scope, and rule-specific semantics. Line numbers are excluded. Duplicate occurrences are matched as a multiset. Unique moves of otherwise identical files are recognized for matching, while a published path-based fingerprint may change. An escalation from advice to review is a new finding. Use `group` for display grouping within a state. Text, Markdown and HTML are presentation formats. Use the JSON schema for automation or SARIF 2.1.0 for compatible integrations.
