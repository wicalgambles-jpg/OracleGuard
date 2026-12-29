# Changelog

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
