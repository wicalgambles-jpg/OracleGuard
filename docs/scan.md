# Scanning existing tests

[Overview](../README.md) · [Contracts](contracts.md) · [Helper tracing](flow.md) · [Field checks](field.md)

Use `scan` for discovery on unmarked Python files. Use `check` to enforce explicit contracts. A file may contain both. Run both commands separately. The scanner skips assertions directly below a standalone `# oracleguard:` line. It does not validate markers.

```sh
oracleguard scan tests/
oracleguard scan examples/discovery.py --format html -o example.html
oracleguard scan examples/team.py --rules examples/team-rules.json --explain --format json
```

## From call to verdict

1. Identify an import or a supported receiver. Resolve a small, local fixture and the call that produced the value. The scanner never imports the module.
2. Derive the output domain from the inputs and an API rule. Inspect the inferred contract and confirm whether a particular order or tie matters.
3. Translate one result occurrence in an `assert`, `self.assertEqual`, `self.assertTrue` or `self.assertFalse` into the [assertion language](contracts.md#assertions). Look for concrete witnesses. A comparison over a table may yield one row per key.
4. For unmatched sites, trace a limited set of local helper calls. Evaluate a recognized validator on the same result in source order. See [examples and limits](flow.md). Use `--no-flow` to restrict scanning to direct matches.
5. Review the assertion in context. Other assertions may already exclude an invalid probe. A pinned order may be intentional. A suggested guard uses `result` for the underlying API value, before any projection. It applies to this fixture only. The scanner never edits the source.

### Built-in assumptions

| Imported API | Inferred behavior and limits |
|---|---|
| `graphlib.TopologicalSorter` | Literal predecessors or `add`, then materialized `static_order()`. FIFO release order. Avoid unordered inputs, deferred use and interleaved duplicate dependencies. |
| `sympy.utilities.iterables.topological_sort` | A literal pair of vertices and edges. Minimum ready node first by default. Identity and negated integer lambda keys only. |
| `dask.core.get_dependencies` | `as_list=True` with string keys and a small nested task fixture. Preserve counts and allow reordering. Only selected task heads are recognized, including built-in reductions, operator addition/multiplication and simple Dask test helpers. |
| `more_itertools.random_permutation` | Full sample only. Compare via `set`, `sorted`, `len` or explicit list conversion. No claims about the random distribution. |
| `more_itertools.all_equal` and `sympy.utilities.iterables.is_palindromic` | Whole, homogeneous string or integer sequences with one positional argument. No key, slice or custom comparator. |
| `networkx.topological_sort` | An explicit `DiGraph` with known nodes and edges, then a materialized list. Ties are unrestricted. A cycle is a contract error. See [recognized validators](flow.md). |
| `igraph.Graph` | Directed, integer-indexed graphs. Ordinary or reversed topological order, ignoring self-loops. Default unweighted vertex paths. No edge paths or weight options. |
| `rustworkx` | Straight-line directed graph builders. Topological index lists and default unit-cost directed Dijkstra tables. No custom weights or undirected mode. For table equality, require exact reachable target keys first, then check path values independently. |

The front end handles simple literal assignments, selected small ranges, restricted integer expressions, some comprehensions and graph-building loops, and a simple unittest `setUp`. It assumes standard imports, built-ins, unittest semantics, ordinary data and no hidden side effects. Decorators, aliasing, dynamic attributes, monkey patches, control flow and iterator state can invalidate inference. Imports are recognized syntactically. Package versions and identity on disk are not verified. Use explicit contracts for guarantees outside these assumptions.

## Reuse one project rule

Save a JSON object with fully qualified function names. In the following rule the first argument supplies all nodes, and the second supplies directed edges. See [two calls](../examples/team.py).

```json
{
  "scheduler.plan": {"kind":"topological","nodes":0,"edges":1}
}
```

A rule maps **every** positional argument once, starting at zero. Keyword arguments, unused options and replacement of built-in adapters are rejected or skipped. Rules are local declarations. There is no plugin code. The user is responsible for the return shape and tie policy. Use list results for the first four kinds below.

| Kind | Arguments to map |
|---|---|
| `permutation` | `items` |
| `partition` | `items` and `pivot` |
| `topological` | `nodes` and `edges`, unrestricted ties |
| `shortest_path` | `nodes`, `edges`, `start`, `end`, unit cost |
| `sequence_property` | `items` and a fixed `test` name from the [contract reference](contracts.md#legal-domains). Expects a boolean. Strings are read as sequences of characters. |

The [two sequence declarations](../examples/sequence-rules.json) are now defaults. Explicit rules for these two names still take precedence for compatibility. Other built-in adapters remain reserved. Partial slices and custom keys require their own review.

## Read the coverage before enabling CI

The JSON `coverage` object counts supported assertion forms in the parsed files. `matched` counts syntactic sites, including matched inputs that led to errors or unknowns. `results` contains individual checks. `skipped` and `unprocessed` have no verdict. `skip_reasons` groups missing evidence. `--explain` adds at most 1,000 skipped locations. Columns are zero-based UTF-8 byte offsets. Lines start at one. `repeated_calls` ranks up to 20 unmodeled direct imported call signatures with at least two sites. It measures repetition only. Many functions need entirely different contracts.

`flow_sites` counts distinct matched assertions found by tracing. `flow_contexts` counts recovered invocations or calling assertions before table expansion. `blocked_calls` counts failed expansion attempts recorded by the scanner, up to 1,000 per file. This is diagnostic data. It cannot count every dynamic call. `--explain` adds up to 1,000 `blocked_contexts` to the report. A matched site can have other unresolved invocations.

Exit 2 covers input errors, unknowns, no matches and a missed `--min-sites N` floor. Otherwise exit 1 indicates review and 0 indicates success for matched checks. A floor protects the total count only. Adding matches can offset losing others. Keep explicit checks for required assertions.

Reports can contain paths, values and expressions. Keep them local unless reviewed. `scan` tries invalid probes automatically. Use `--no-probes` to focus on rejected legal answers. Use a trusted working directory and isolated environment for unfamiliar files.

## Bounds

Directory scans recurse over `.py` files and skip hidden subdirectories, common build and environment directories, and symbolic links. Keep scans below 1,000 files, 1 MiB per file, 10,000 assertion sites per file and 500 result rows. Split larger trees. Parsing, fixture recovery and bounded enumeration all consume resources. No arbitrary code is evaluated. The tool is not a sandbox.
