# Contributing

Use a small, synthetic case with an explicit rule and an expected outcome. Include a legal counterexample when proposing a new finding. Never attach credentials, private test suites or reports with sensitive values.

## Local development

Use Python 3.11 or newer from a clean virtual environment.

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
python tools/exhaustive.py
python tools/verify_groups.py
python tools/verify_binding.py
python tools/build_zipapp.py dist/oracleguard.pyz
python dist/oracleguard.pyz demo
python dist/oracleguard.pyz check examples/fixed.py
python -I dist/oracleguard.pyz review examples/review/after --base examples/review/before --fail-on none
```

To run directly from source, set `PYTHONPATH` to `src` in your shell instead of installing. Building the zipapp requires only the standard library and a new destination path. To build a wheel, use `python -m build --wheel` with the `build` frontend installed.

## Verification

For changes to `review`, include before and after fixtures, an unchanged caller, a compatible control and an unresolved case. Check the exit status and the [machine-readable report](docs/review.schema.json). Keep documented 1.x interfaces compatible. Use the [optional offline replays](docs/validation.md) to measure a specific change against pinned inputs.

`tools/verify_binding.py` checks positional, keyword and variadic arguments. It normalizes positional-only names for an independent check with `inspect.Signature` and includes direct calls to small reference functions. Run it without Python optimization flags.

[Helper checks](docs/flow.md) include a small-graph search and optional replays with pinned source files. Cover both the accepted shape and an unsupported variant before extending a helper rule.

See [the field replay](docs/field.md) for optional checks on pinned inputs. A new scanner adapter needs a supported fixture, an incompatible mode, a shadowed import and a counterexample where changing only the expectation leaves the inferred contract unchanged.

`tools/exhaustive.py` compares graph outputs with an independent permutation search over every loop-free directed graph on four vertices. It also checks every subset of the binary lists of lengths 1, 2 and 3 as an acceptance relation. Its final check exercises the output limit on a 32-element permutation. Run with assertions enabled.

When adding a contract, test both its enumerator and its membership check against an independent definition. Cover duplicates and empty inputs. Keep limits explicit. Unsupported behavior must remain visible. No changes should import the analyzed module or run supplied expressions as Python code.

Run `ruff check .` and `ruff format --check .` if you have Ruff installed. Tests run on Linux and Windows in the GitHub Actions workflow.
