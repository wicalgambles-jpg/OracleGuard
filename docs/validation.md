# What the release checks cover

[Review guide](review.md) · [File pairs](review-cases.json) · [Release pairs](review-archives.json) · [Repair pairs](review-repairs.json) · [Additional projects](review-additional.json)

**Best use.** Start with an advisory comparison on a Python change. Inspect the caller and the definition together. Check coverage before using a green result as a merge condition. Analyzing the full snapshot can find an affected caller outside the patch. A type checker and the project's own tests still matter.

These targeted engineering checks reference 41 distinct public repositories across the file, archive and supplemental sets. This count includes partial and incomplete inputs. Selection used public commit descriptions, paths and, for some cases, patch context. The inputs include small projects, unusual code and deliberate challenges. They do not support a population accuracy estimate, a claim of time saved by developers or a claim about who generated a test. External code was treated as data. No target package, build, plugin or test was executed.

## Two changes with unchanged callers

| Public change | What the comparison saw | Review burden |
|---|---|---|
| [mlehaptics](https://github.com/lemonforest/mlehaptics/commit/bae07f530f6bc064df26da7362b086eb456abfcd) | The `seed` keyword stopped binding at five calls in `srmech/cli/bus.py`, lines 353, 420, 421, 503 and 605. | One review finding and four conditional ones in two groups. |
| [Proteus](https://github.com/proteustoolkit/proteus/commit/31e6b7159eb4f8122f694be895dba2b86fb0f0fa) | Twelve calls in `test/mesh_tests/test_interpolatedbathy.py`, lines 92 to 288, lacked `gmshOption`. | One group of twelve advisories due to a wildcard import. A separate position-change advisory is excluded from the twelve. |

All 17 argument shapes bound in the base at the same offsets in unchanged files. A filter limited to changed lines would miss every one of these caller locations. The examples use selected, pinned files. They are evidence about local binding. Runtime execution and the behavior of handlers remain open. See the corresponding [bus repair](https://github.com/lemonforest/mlehaptics/commit/8c1cfc5efdb47b94ec999c5be37d6b0eaf15622a) and [mesh repair](https://github.com/proteustoolkit/proteus/commit/15ee2b5495918aee40651f7052c15ce06d546169).

## Historical fixes and misses

The [file manifest](review-cases.json) contains 29 pairs from 23 repositories, with 102 Python file entries across both sides, including repeats. One project can appear at several points in a history. A target counts only at the relevant site, or at the corresponding declaration for a positional change. Other findings are tracked separately.

| Targeted set | First inspection | Replay after development |
|---|---|---|
| `kit`, `scenes`, `nemo`, `markers`, `kag0` | 1 of 5 | All five targets located. For `kag`, the original signature is the reference across the sequence. |
| `lesson`, `context`, `mesh`, `bus`, `stella` | 1 of 5 | All five, with an extra import root for `stella`. The compatible `norm` change introduced no finding. |
| `chakra`, `quality`, `emitter`, `sym-limit`, `placeholder`, `gluster` | 1 of 6 | 2 of 6. `quality` lacked the positional argument `content_type`. `emitter` produced nine conditional calls in one group. |

Keep these as regressions after making changes. The misses include an external class, a dynamically resolved receiver, an ORM migration with no supported check on the old side and source that the interpreter could not parse. The last two yielded an incomplete review. A change reversing a positional shift may itself get OG102. Compare against the last known compatible revision to see whether that interface was restored.

We repeated six known repairs on [complete archives](review-repairs.json), covering 221 analyzed Python files on each side. Five order advisories and one call mismatch were present before the respective fixes. None remained in the repaired snapshots. Four worked at the default root. `quality` required `--source-root pipeline/src` and `harness` required `--source-root pipeline`. In both, the right directory was the first hint. These six overlap the historical set.

## A separate group of release upgrades

| Project | Versions | Python files in head | Paired signatures | New result |
|---|---|---:|---:|---|
| Click | 8.1.7 → 8.2.0 | 61 | 570 | One position-change advisory |
| Flask | 3.0.3 → 3.1.0 | 83 | 594 | None |
| attrs | 24.3.0 → 25.1.0 | 52 | 560 | None |
| packaging | 24.2 → 25.0 | 35 | 328 | None |
| Requests | v2.31.0 → v2.32.0 | 36 | 421 | None |
| MarkupSafe | 2.1.5 → 3.0.0 | 11 | 35 | None |
| **Total** | | **278** | **2,508** | **No new default blockers** |

In Click, the fourth positional slot of `Result.__init__` changed. The caller was adapted. An existing result in an attrs typing example was suppressed in the default comparison. Neither observation demonstrates a deployed defect.

Across the six newer snapshots the analyzer checked **2,473 of 18,341** call nodes, including 1,900 cross-file checks. It left 9,016 calls unresolved and skipped another 6,852. **None of 4,028 assertion sites matched** a contract or directory-order rule. Use `--require contracts` before relying on contract coverage. The [earlier seven-file regression](field.md) still matched 34 of 940 sites. It is a different selection.

Two serial passes over the six local ZIP pairs took 8.36 and 8.48 seconds in total per pass on one Windows machine with Python 3.13. The timer included interpreter startup and report production. Download time, preparation of the inputs, CI setup and human review were excluded.

## Controlled changes and comparisons

[The replay tool](../tools/review_archives.py) selects ordinary functions called by another module via an explicit import. It uses syntax independently of the analyzer, prefers two arguments where possible, keeps source and caller files disjoint, and takes at most five functions per project. Click supplied one target, Flask two, attrs five, packaging five and Requests two. MarkupSafe supplied none.

The following counts concern only the selected targets. For each required parameter, the control made the same parameter optional. The swaps used the first two positional slots. These modifications were made to temporary copies and say nothing about defects in any upstream release.

| Change | OracleGuard at caller or linked caller | Pyright at caller | Griffe on changed module | Griffe with members made public |
|---|---:|---:|---:|---:|
| Add a required keyword-only parameter | 15/15 | 15/15 | 7/15 | 15/15 |
| Add the same optional parameter | 0/15 | 0/15 | 0/15 | 0/15 |
| Exchange two positional slots | 4/4 | 0/4 | 1/4 | 4/4 |

[Pyright](https://github.com/microsoft/pyright/blob/main/docs/configuration.md) 1.1.414 used basic mode, Python 3.13, the Python sources only, project and `src` search roots, and no installation of the target. We compared new diagnostics at the selected file and line. [Griffe](https://mkdocstrings.github.io/griffe/guide/users/checking/) 1.15.0 used static visits and `find_breaking_changes` per edited module. Visibility affects its coverage. Its result is a declaration change. It does not identify affected callers in this setup. The tools answer different questions. The comparison measures neither speed superiority nor new detection theory.

## Additional projects

The first six [full-project checks](review-additional.json) started with a fixed development build. It located the targeted change only in `field`. We then improved block-local import handling and first-match checks. After development the same cases gave the following results.

| Case | Before and after the repair |
|---|---|
| `field` | OG101 at `core.py:273` for a renamed keyword, absent after the fix. |
| `market` | OG101 advice at `app.py:3257` for an obsolete keyword. It used a literal path insertion and a branch-local import. |
| `proof` | OG003 at `test_default_proofread_one.py:56`. Two fixture writes had different contents. Sorting removed the warning. The single-file control at line 84 stayed quiet. Two unrelated call findings persisted across the repair. |
| `launcher` | The target at `main_supervisor.py:195` appeared only before the repair. An unrelated syntax error made both scans incomplete. Fourteen other findings persisted. This is a partial result. |
| `boot` | Missed. Lazy module exports and service objects obscured the receiver. |
| `omni` | Missed. The order passed through nested loops and updates to object state. |

### Six further changes with the program held fixed

The following projects did not inform the rules. The targets came from repair descriptions. They are selected case studies. A correct observation at another site is kept separate from a target hit. The three keyword cases require the named argument at a real call, while the three positional cases ask whether a change of binding is visible at the repair boundary.

| Repair | Result |
|---|---|
| [hermes-compliance-framework](https://github.com/g1n0mag1k/hermes-compliance-framework/commit/203b570ff5c5f158f62b8ef4ee88eb3fbf1bbd69) | Missed the `source_label` change. The call was present. Both the introduction and the repair went unreported. |
| [Xentauri-os](https://github.com/diazvaldiviav/Xentauri-os/commit/f56800acdcf14e0ba4316cec9d8a80eef548321f) | Missed the selected `context` argument. Separately, OG101 identified `user_id` at `app/services/intent_service.py:818`, also fixed in this patch. The full comparison flagged it when introduced and cleared it on repair. |
| [DumbCrawler](https://github.com/delormeca/DumbCrawler/commit/6d9535b55d0c42635b872863ef5185f28b62cb50) | Both downloads exceeded the 20 MB acquisition cap. With only `crawler/run_crawl_job.py`, OG101 flagged `sitemap_url` at line 482 on introduction and cleared on repair. This is a file-only result. |
| [RAG](https://github.com/zhangpang692-ship-it/RAG/commit/20544786f0d11b444c2defb28909505b60559fe9) | Both snapshots exceeded 600,000 syntax nodes. The separate one-file check could not assess the decorated embedding function. |
| [hegemony-step-plugins](https://github.com/hegemony-sh/hegemony-step-plugins/commit/8dd2540ed46fc3985644b003325b2a5806d65cca) | Missed the dataclass field move. The generated initializer is unavailable. |
| [multi-agent-pipeline](https://github.com/guqingchong/multi-agent-pipeline/commit/0677244ed39efec57f12da23f6fcb8b70991c441) | OG102 reported a move from `project_id` to `task_id` in slot one of `write_dispatch_history` on repair. This was advice, with no matching local positional caller. The immediately preceding change retained the same first slot. |

Of the six targets, one had a matching full-project result and one had a matching file-only result. Two checks on earlier revisions traced a real keyword mismatch into and out of the code. They use the same histories. These results are a reason to keep the scope narrow, especially for decorators, dynamic receivers and framework-specific behavior.

## Reproduce the checks offline

Use a trusted build and a separate data directory. The tools never fetch the sources themselves.

```sh
python -I tools/build_zipapp.py oracleguard.pyz
python -I tools/review_cases.py --urls
python -I tools/review_cases.py pairs --app oracleguard.pyz --only bus-entry
python -I tools/review_cases.py pairs --app oracleguard.pyz
python -I tools/review_cases.py --slices --urls
python -I tools/review_cases.py pairs --slices --app oracleguard.pyz
python -I tools/review_archives.py releases --app oracleguard.pyz --controlled
python -I tools/review_archives.py repairs --app oracleguard.pyz --repairs
python -I tools/review_archives.py additional --app oracleguard.pyz --additional
```

- For file pairs, `--urls` prints a path, SHA-256 and public URL per input. Put the exact files under `pairs/KEY/base/` and `pairs/KEY/head/`, retaining the repository paths. The tool checks the complete file list and each digest. The [supplemental files](review-slices.json) are separate. The `-entry` pairs revisit the change immediately preceding a selected repair or a known change of interface.
- For archives, use `https://codeload.github.com/OWNER/REPO/zip/SHA` with the full commit from the relevant manifest. Save `KEY-base.zip` and `KEY-head.zip` in the named directory. Verification checks the archive commit and a digest of all Python paths and contents, independently of compression.
- Each output line is a JSON object. A replay script finishing successfully means it collected the reports. Inspect each report, exit status, coverage and errors. The additional set intentionally includes incomplete scans.
- Run `python tools/verify_binding.py` with the package installed for 360 small signatures and 69,120 argument shapes. The reference handles positional-only names separately. In a separate local check, calling equivalent inert functions directly on Python 3.11 through 3.14 gave 13,320 accepted and 55,800 rejected calls per interpreter, with no disagreement with the analyzer in this bounded set.
