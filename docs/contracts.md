# Contracts and report semantics

[Overview](../README.md) · [中文](../README.zh-CN.md) · [Example cases](../examples/contracts.json)

Each case describes **one call with a fixed input**. Decide whether the test should enforce a public guarantee or preserve one exact observation. Only use a contract when you know which outcomes it permits.

## Input formats

A UTF-8 JSON file contains an array of cases.

```json
[
  {
    "name": "select any tied index",
    "contract": {"kind": "choices", "outputs": [1, 3], "complete": true},
    "assertion": "index == 1",
    "variable": "index",
    "invalid": [-1, 2],
    "intent": "contract"
  }
]
```

The required fields are `name`, `contract` and `assertion`. The expression excludes the `assert` keyword. The optional `variable` defaults to `result` and must be an ASCII Python identifier. The optional `invalid` list holds distinct, deliberately wrong results. The default `intent` is `contract`. Use `snapshot` to skip a deliberate exact-output check while retaining its record.

In a UTF-8 Python file put the contract fields directly in a standalone marker. The optional `name`, `variable`, `invalid` and `intent` fields go in the same object. A missing name defaults to the filename and line number.

```python
def test_selection(index):
    # oracleguard: {"kind":"choices","outputs":[1,3],"complete":true,"variable":"index","invalid":[-1,2]}
    assert index == 1
```

Use one physical line. The next line must start exactly one `assert`, `self.assertEqual`, `self.assertTrue` or `self.assertFalse` at the same indentation. Assume standard unittest semantics. Multiline assertions are supported. Messages are ignored. In `check`, unmarked assertions are skipped and a file without markers is an input error. For unmarked code, use [scan](scan.md).

For an inline call, set `bind` to the call whose return value the contract describes. The syntax tree must match exactly once. A collision with the result variable is an error. There is no call evaluation or check that the call implements the contract.

```python
def test_jobs(self):
    # oracleguard: {"kind":"permutation","items":[1,2],"bind":"load_jobs(batch)"}
    self.assertEqual(sorted(load_jobs(batch)), [1, 2])
```

## Legal domains

Items are integers or strings. Lists are flat and homogeneous. Integers have at most 64 magnitude bits and strings at most 128 characters. Only `sequence_property` uses boolean outputs and probes. Lists and node sets are limited to 32 elements. Graphs have up to 1,024 directed edges, written `[from, to]`. Declare distinct nodes explicitly. Duplicate edges have no additional effect.

| Kind | Fields in addition to `kind` | Enumeration |
|---|---|---|
| `permutation` | `items` | Unique permutations in first-seen value order. Repeated values keep their multiplicity. |
| `partition` | `items`, `pivot` | Cartesian product of distinct permutations of the `< pivot` and `>= pivot` blocks. The pivot need not occur. |
| `topological` | `nodes`, `edges`, optional `tie_break`, `self_loops` | All linear extensions by default. Use `min` or `max` to choose the smallest or largest ready node, `fifo` for a queue, or `any` for unrestricted ties. FIFO starts in node order and appends newly released nodes in edge order. `self_loops` defaults to `reject`. Use `ignore` only when the API permits it. Other cycles are errors. |
| `sequence_property` | `items`, `test` | One boolean. Choose `all_equal`, `all_distinct`, `palindrome` or `nondecreasing`. Empty sequences satisfy all four. |
| `shortest_path` | `nodes`, `edges`, `start`, `end` | Reverse breadth-first distances, then paths following decreasing distance. Includes both endpoints. Unreachable endpoints are input errors. |
| `choices` | `outputs`, optional `complete` | 1–4,096 distinct values of a common type in supplied order. Values may be scalars or flat lists. Empty lists form their own type. |

For `choices` the supplied outputs are **known legal**. Set `complete` to true only if every legal answer is listed. Otherwise, seeing a rejection suffices for review, but seeing only accepted values leaves the case unknown. Negative probes require a complete contract. A probe that is actually legal causes an input error. These checks are relative to the contract you supplied.

## Assertions

The checker walks a restricted syntax tree over plain data. It validates all branches before applying normal short-circuit semantics. Supported forms include

- the result variable, integer, string, boolean and `None` literals, lists, tuples and set literals
- `==`, `!=`, `<`, `<=`, `>`, `>=`, `in`, `not in` and chained comparisons
- `and`, `or`, `not` and parentheses
- literal integer indices and slices, including negative bounds and steps
- one-argument `len(x)`, `sorted(x)`, `set(x)`, `x.index(value)` and `x.count(value)`.

In `check`, there is no name lookup into the file. Built-ins have their usual meanings. Supply constants or the bound result. Arithmetic, comprehensions, arbitrary calls, custom objects and attribute access outside the listed methods are unsupported in the predicate. A predicate must mention its result variable.

## Coverage and limits

- Up to 1 MiB per input file, 100 explicit cases across files, 32 invalid probes per case, 160 characters per case name and 4,096 characters or 256 syntax nodes per assertion.
- For a permutation larger than the budget, a syntactic proof can replace enumeration if every read of the result is through `set`, `sorted` or `len`. Each is invariant under reordering these homogeneous items. The checker evaluates one representative. Direct indexing into the result disables the shortcut.
- Use `check --probe` or `audit(case, probe=True)` to generate non-members in addition to explicit invalid probes. A generated probe is filtered against the closed contract. An assertion can be incomplete on its own while other checks catch the invalid value.
- `--limit N` controls distinct legal outputs checked per case, from 1 to 10,000, default 1,000. A one-item lookahead determines whether enumeration ended. Probe checks are additional. The limit counts outputs, not time.
- A concrete witness wins over incomplete coverage in that case. The report retains the stopping reason. If an operation such as indexing is undefined, evaluation stops for that case. Previously found witnesses remain valid. Unevaluated probes are omitted from `invalid_checked`.
- The checker is designed for small inputs. Enumeration may grow factorially. A known set of alternatives in `choices` is often useful on larger tasks.
- Use an isolated environment for untrusted inputs. Parsing source can itself consume resources. OracleGuard implements a restricted language, provides no system sandbox and does not verify the implementation. Run the tool from a trusted directory.

## Reports

`--format json` returns `version` and `results`. `--format html` creates a self-contained, script-free report. `-o PATH` only creates a new file. Without it the report goes to standard output.

| Field | Meaning |
|---|---|
| `status` | `review` if there is a concrete finding, `clean` after complete successful checking, `unknown` for insufficient evidence, `snapshot` when intentionally skipped |
| `findings` | `OG001` for a rejected legal value, `OG002` for an admitted invalid probe. Both may occur. |
| `checked`, `accepted`, `rejected` | Counts of legal outputs with a defined verdict. A rejected value can exist even if no accepted value was found. |
| `exhaustive` | All declared legal outputs were checked and the domain is closed. It says nothing about coverage outside that domain. |
| `invalid_checked` | Number of explicit or generated probes with a defined verdict |
| `generated_invalid` | Additional non-members selected for checking |
| `proof` | Permutation invariance with the number of legal orders, or [topological invariants](flow.md) with validator lines in `scan`. `exhaustive` stays false when only a representative is checked. |
| `flow`, `probe_trace` | Optional `scan` fields for helper calls and the first guard that rejects each invalid probe. |
| `suggestion` | Optional guard for this input. Rechecked on the covered legal domain and concrete probes. No automatic rewriting. |
| `examples` | First available `accepted`, `rejected` and `admitted_invalid` witnesses |
| `joint` | Same-position evidence for a rejected list, or null if no such witness was observed |
| `reason` | Coverage limit, unsupported operation or skip reason when applicable |
| `source`, `line` | CLI-only file basename or scan path and assertion line. JSON cases have no line number. |

### Why a combination can fail

For a rejected legal list `y`, look for accepted lists of the same length that supply each value at its original position. When this succeeds, no conjunction of independent per-position conditions can agree with all these observations. Any such condition allowing the donors would allow `y` as well.

The `joint` record contains `rejected`, `accepted` donor lists, and a zero-based donor index in `source_by_position` for each slot. HTML and terminal displays number donors starting at 1. A null record under partial coverage is inconclusive. This diagnostic concerns the stated coordinates and the declared legal domain.

### Exit policy

The CLI retains `error` records in mixed batches. Invalid files and malformed markers are isolated when the remainder can be parsed. Bad JSON syntax affects its whole file. A clean row can use exhaustive checking or an invariant proof. The [scan reference](scan.md) describes skipped sites separately.

The `check` command returns 2 for invalid input, any unknown case or an all-snapshot run. Otherwise it returns 1 when a review is present, 0 when all checked cases are clean. `demo` intentionally contains findings and returns 0 on successful rendering. The Python API raises `ContractError` on an invalid configuration and returns a record on supported inputs.
