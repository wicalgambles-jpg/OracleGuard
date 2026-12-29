# Following an assertion through a helper

[Scanner reference](scan.md) · [Helper input](../examples/helpers.py) · [Combined guards](../examples/validator.py)

## What the report tells you

A test can call `keys_for`, which calls `shuffle`, which calls `random_permutation`. When `keys_for` turns the tuple into a set, both `["cat", "dog"]` and `["cat", "dog", "cat"]` pass the same equality check. Only the first list has the right counts. A useful review can point to the conversion and suggest comparing counts before that information is lost.

```sh
oracleguard scan examples/helpers.py
oracleguard scan examples/validator.py --format json --explain
oracleguard scan examples/validator.py --no-flow
```

The first command finds OG002 (exit 1). The second checks two guards together (exit 0). The third has no direct matches (exit 2). You can also use `python -I dist/oracleguard.pyz` in place of `oracleguard`.

The JSON field `flow.steps` lists function names, definitions and call lines used to recover a value. `flow.call_line` locates the outer check, and `flow.assertions` lists the guards that share its result. A validator called twice can produce two different verdicts at one assertion site. For a combined check, `probe_trace` records the first line that rejects each invalid value. A null `rejected_at` means the probe passed the modeled guards. The report describes a static derivation. No test or helper was run.

## A check from NetworkX

The [pinned DAG test](https://github.com/networkx/networkx/blob/48267e703e31b320b032213ee0a3ccc893a6e2d0/networkx/algorithms/tests/test_dag.py#L192-L219) passes an order to `validate` at line 205. The helper checks the type, the set of nodes and the absence of a path from any later node to an earlier one. A set comparison alone would miss repeated nodes.

For this materialized order, every legal result is a list containing exactly the graph's nodes. A path imposes the same precedence as its chain of edges. All legal orders therefore satisfy the recognized guards. For the converse in this example, a repeated node would have a length-zero path to itself. A missing node fails the set check. A reversed edge violates the pair check. Together the guards exclude all three faults.

OracleGuard uses the first direction to cover legal orders when every member is a recognized invariant. It checks one representative and leaves `exhaustive` false. It tries concrete invalid probes separately. A subset of these guards can still accept invalid values. An extra equality that pins the order disables the shortcut. The proof does not certify other assertions, other values or the code that produced the order.

| Input | Matched sites | Interpretation |
|---|---:|---|
| v0.2.0 on the original | 0 / 113 | No adapter |
| v0.3.0 with `--no-flow` | 1 / 113 | Direct assertion at line 219 |
| v0.3.0 default | 4 / 113 | That assertion and one call covering lines 200, 201 and 203 |

The original validator rejects all five generated invalid probes. Removing the node coverage check in a temporary copy admits an order missing node 14. Removing the pair loop admits an order with a second 1 at the end. Each change produces OG002. Reversing the path arguments or adding an unknown operation makes the helper unsupported. These are controlled edits. The original test produced no finding.

## Separating two sources of coverage

| Seven earlier [regression files](field.md) | Matched sites | Checks |
|---|---:|---:|
| v0.2.0 default | 20 / 940 | 24 |
| v0.2.0 with two declarations | 34 / 940 | 38 |
| v0.3.0 default, or with `--no-flow` | 34 / 940 | 38 |
| v0.3.0 with the same explicit declarations | 34 / 940 | 38 |

The two declarations became built-in defaults. The earlier findings remain four OG001 sites and one OG002 site. A single path table expands into five checks. These seven files gained no native helper matches. We measured the number of mappings a developer would need, without timing onboarding or measuring precision and recall.

**Controlled forwarding test.** In copies of the seven files we wrapped the value at each of the 34 matched sites in two identity calls. Direct scanning recovered zero of those sites. With tracing enabled, the contracts, expectations, verdicts and examples agreed at all 34 sites across 38 checks. This tests preservation through a known transformation. The copies do not count as additional upstream cases. All eight originals were selected for development and regression testing.

## Reproduce offline

Build from a trusted checkout, with OracleGuard installed locally or `PYTHONPATH` pointing to `src` for the last command. Use Python 3.11 or newer with assertions enabled. Place unchanged upstream files under `SNAPSHOTS/<key>/<path>` as specified in [the seven-file manifest](field-sources.json) and [the DAG manifest](flow-source.json). For the latter this is `SNAPSHOTS/dag/networkx/algorithms/tests/test_dag.py`. Replay tools verify the listed SHA-256 digests. The repository contains no copies of the upstream tests.

```sh
python tools/build_zipapp.py dist/oracleguard.pyz
python -I tools/field_check.py SNAPSHOTS
python -I tools/flow_check.py SNAPSHOTS
python -I tools/wrapper_check.py SNAPSHOTS
python tools/verify_groups.py
```

The final command requires no snapshots. It generates all 543 labeled DAGs on four nodes and compares the combined validator with the independent definition using permutations and direct edges. It checks every sequence over the four nodes of length zero through five, including duplicates. Of 741,195 graph and sequence pairs, 1,536 were accepted with zero disagreements. This finite check exercises the supported pattern.

## Scope and limits

- Discovery first preserves direct checks. Tracing only adds unmatched, unmarked locations in one source file. It uses the same API rules, literal inputs and ordinary import assumptions as the [direct scanner](scan.md).
- Supported forms include straight-line assignments, simple return values, positional and keyword binding, literal defaults, projections, nested helpers and some direct unittest methods. A validator must use one known result. Guards run in source order in the model. An unrecognized member prevents a combined verdict. Other statements elsewhere in the test may also constrain the value.
- The special graph loop requires pairs from `itertools.combinations(order, 2)` and the reversed `networkx.has_path` guard on a matching directed graph. The scanner requires materialization. Deferred iterators, dynamic dispatch, custom decorators, recursion, side effects on borrowed graphs and arbitrary control flow fall outside this model. Hidden mutations, patching or nonstandard import resolution can invalidate the assumptions.
- Tracing allows up to five nested calls, 24 expansions per statement, 16 arguments per call, 24 statements per helper, 12 validator statements and 500 recovered contexts per file. Read skipped sites and unresolved calls with `--explain`. Use an explicit contract for required cases. A successful scan covers only matched checks.
