# Seven upstream files in v0.2.0

**Version note.** The table preserves the v0.2.0 baseline. In v0.3.0 the last column is the default, with 34 matched sites and 38 checks. [Helper tracing and controls](flow.md) describes the separate NetworkX file and the controlled variants.

[Scanner](scan.md) · [Source manifest](field-sources.json) · [Offline replay](../tools/field_check.py)

**Question.** How often can a developer check an existing assertion without editing the test or copying its expected value into a contract?

We used seven Python files from six projects. Eighteen assertion sites were selected during development for multi-answer contracts. These are regression examples, with related tests and repeated fixtures. They are not a blind evaluation. Whole-file coverage counts all native assertions and the three supported `self.assert*` forms, including sites outside a supported context.

| Pinned file | Selected sites | Matched by default | With two rules |
|---|---:|---:|---:|
| [Dask](https://github.com/dask/dask/blob/c36c6df3ff768872d9d5c737ecee702f3d09cb8e/dask/tests/test_core.py#L117-L166) | 6 | 6 | 6 |
| [SymPy](https://github.com/sympy/sympy/blob/c20700694e9c2ecaddfb89b93f6a3e66e2608263/sympy/utilities/tests/test_iterables.py#L259-L267) | 2 | 2 | 8 |
| [CPython](https://github.com/python/cpython/blob/804bc649354ba0f329cfe0eaf5ce9fe8ac24fcd7/Lib/test/test_graphlib.py#L90-L100) | 2 | 2 | 2 |
| [more-itertools](https://github.com/more-itertools/more-itertools/blob/a49d0c5db3087f8788b0c0c9cf11769e1240850d/tests/test_recipes.py#L610-L624) | 1 | 1 | 9 |
| [python-igraph](https://github.com/igraph/python-igraph/blob/64668fc0abfe507037c44a93103ef432396dfefe/tests/test_structural.py#L798-L806) | 4 | 5 | 5 |
| [rustworkx nodes](https://github.com/Qiskit/rustworkx/blob/bdc95dd2bfaa97889fc2acc43421f71c23793848/tests/digraph/test_nodes.py#L361-L372) | 1 | 2 | 2 |
| [rustworkx routes](https://github.com/Qiskit/rustworkx/blob/bdc95dd2bfaa97889fc2acc43421f71c23793848/tests/digraph/test_dijkstra.py#L57-L104) | 2 | 2 | 2 |
| **Total** | **18** | **20 / 940** | **34 / 940** |

## Cost and limits

In v0.1.0 all seven files required markers. Adding just a marker at each selected location resolved two assertions. Six inline calls remained unknown and ten unittest assertions were incompatible. Manually mapping results and specifying domains produced four review sites, thirteen clean sites and one unknown. Three additional warnings from a permissive topological model disappeared after applying SymPy priority and graphlib insertion order. The igraph self-loop also required a policy decision.

In v0.2.0 built-in rules match all eighteen selected sites plus an empty graph and an explicit vertex path. A five-destination table produces five checks at one site, making 24 checks for 20 sites. No source edits are needed. The cost moves to writing, validating and maintaining API adapters. We did not measure developer time.

Two [shared declarations](../examples/sequence-rules.json) cover another fourteen sites with booleans. These functions were chosen from repeated calls in the same files. Negating each of those assertions in controlled copies changed all fourteen to review. Replacing imports with unrelated identities suppressed all 34 matches. The original files are unchanged. These controls check behavior on constructed changes, without estimating precision or recall.

## What to review

- Two igraph assertions pin positions on the same graph in different directions. Each accepts one of five orders. A rustworkx assertion accepts one of 480 orders. Confirm whether tie ordering is part of the intended behavior.
- The rustworkx path to vertex 2 can be either `[0, 3, 2]` or `[0, 1, 2]` under the default unit-cost rule. Swapping the insertion order of two edges changed that path in local calls to 0.14.2, 0.16.0 and 0.18.1. The original construction matched expectations across these versions. This is a changed-input comparison.
- The more-itertools set comparison accepts an extra duplicate in a **generated** invalid output. The legal side uses permutation invariance. This observation only concerns one comparison. It does not show a library returning the wrong length.

The first four sites produce OG001. Generated probes add one OG002. There are 906 skipped sites even with the extra rules. These results cannot establish that the upstream tests are defective or that arbitrary repositories are covered. The scanner did not run the upstream suites.

## Reproduce from a checkout

Use the raw bytes of the files in the [manifest](field-sources.json). Place each under `SNAPSHOTS/<key>/<path>`. For example, the Dask file belongs at `SNAPSHOTS/dask/dask/tests/test_core.py`. Each entry gives a repository, commit, path and SHA-256. Use original line endings. The replay tool checks hashes before running the local application. It needs no network or project dependencies.

```sh
python tools/build_zipapp.py dist/oracleguard.pyz
python tools/field_check.py SNAPSHOTS
```

The current replay checks all 34 sites by default, with probes disabled, with the two explicit declarations and with tracing disabled. Use the v0.2.0 tag and its replay for the earlier defaults. The controlled mutations and version comparisons above are separate local checks.
