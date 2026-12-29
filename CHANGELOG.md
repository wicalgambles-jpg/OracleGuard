# Changelog

## 1.0.0

- Add `review` for one or two Python snapshots. Compare directories and ZIPs, follow supported local imports and flag new issues even in unchanged files. Identical file moves and repeated occurrences are matched across revisions.
- Report incompatible calls (OG101), changes to positional binding (OG102) and conditional directory-order dependencies (OG003) alongside the contract checks. Separate advice from review findings and show how much of the project was checked.
- Add a [read-only pull request workflow](examples/oracleguard.yml), a [Python entry point](docs/review.md) and text, Markdown, HTML, JSON and SARIF reports. Version the [review JSON schema](docs/review.schema.json) independently of the CLI.
- Keep `scan`, `check`, `demo` and `audit`. Existing users can adopt `review` separately. It uses explicit failure policies and optional coverage requirements. See the [migration examples and limits](docs/review.md).
- Add [pinned historical changes, controlled comparisons and misses](docs/validation.md). Produce the same standalone application bytes across the tested Python versions.

## 0.3.0

- Follow arguments, return values and aliases through bounded, same-file Python helpers. Review the call and definition lines in all report formats. Use `scan --no-flow` for direct matches.
- Check supported multi-assertion validators as a group. Show where each invalid probe stops. Add a NetworkX adapter for materialized topological orders on explicit directed graphs.
- Recognize ordinary `all_equal` and `is_palindromic` calls without a rules file. Existing explicit mappings for these two functions still take precedence.
- Distinguish matched locations from invocation counts. JSON consumers can inspect `flow`, `probe_trace` and the `topological invariants` proof method. A single row can cover several assertions.
- Add [replay tools and measured limits](docs/flow.md) for the seven earlier files and a NetworkX helper.

## 0.2.0

- Scan Python files and directories with import-aware adapters. Inspect coverage, skipped locations and repeated calls. Reuse a JSON argument mapping across tests.
- Check unittest equality and truth assertions. Bind an inline call to a contract without invoking it.
- Support topological tie policies, optional self-loop removal and boolean sequence predicates.
- Prove simple permutation invariants, generate invalid probes and test suggested guards on the current fixture.
- Preserve other results after a bad case. CLI consumers should handle `error` rows, optional `proof` records and `clean` results without exhaustive enumeration. The `audit` API still raises `ContractError` for malformed declarations.
- Add [offline regression instructions and limitations](docs/field.md) for seven pinned files.

## 0.1.0

First public release.

- Read annotated Python files and explicit JSON contracts without importing the target.
- Check permutations, partitions, topological orders, shortest paths and supplied choices.
- Show rejected legal outputs, admitted invalid probes and same-position witnesses.
- Write terminal, JSON and standalone HTML reports.
- Provide a standard-library zipapp, a Python wheel and a bounded Python API.
