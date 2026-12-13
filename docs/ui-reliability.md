# Dashboard and report: local regression checks

Baseline: `0c13f29`. Scope: dashboard state and standalone bilingual reports.
These tests use local fixtures; they do not audit any application.

| Invariant | Counterexample to the old behavior | Check |
| --- | --- | --- |
| The selection reflects the last accepted revision after a failed save. | Toggle a checked row, get HTTP 400, then an unchanged revision. The row cache skipped rendering even though its actual checkbox was disabled and unchecked. | Reject the edit, verify the original checkbox is enabled and checked, then retry. |
| A start or resume must not silently use the previous budget. | Edit the maximum actions, then resume without saving. The request only carried the revision, not the draft. | Stop remains usable; a restored draft still blocks resume until saved or discarded. Only two of 80 guard combinations permit start. |
| A CLI limit in whole seconds must remain editable in minutes. | 90 seconds became 1.5 in an integer-only field. Browser validation blocked changes even to unrelated limits. | Round-trip every second from 1 through 86,400, reject six invalid inputs, and edit another limit beside a 90-second duration. |
| A confirmed historical defect is not necessarily an outstanding fix. | A repaired finding with three failures before and three successes afterwards was preselected for another fix. | Compare the browser's repair status and action queue to `scoring.finding_info` across 720 combinations, then verify both languages and the copied text. |

The 720 combinations cover 5 declared statuses × 2 expected-basis values × 2 before outcomes × 4 after outcomes × 3 after-control outcomes × 3 removal outcomes. The positive control and defect qualification are fixed in this matrix; separate tests exercise missing controls and non-defect qualifications. The finite checks are not a proof over all interleavings, languages, numeric ranges or arbitrary report input.

With the project's development dependencies and Chromium available:

```sh
python -m pytest -q tests/test_gauntlet_ui.py tests/test_report_ui.py -k "not untrusted_content"
```

This command excludes the unrelated untrusted-content fixture. It is not a full-suite result.

## Translation lookup

Previously, each finding searched a translation array from the beginning. An immutable collection is now indexed once in a map, retaining the first entry for duplicate IDs. Separate languages have separate indexes. Object dictionaries still use direct lookup. This trades O(n) additional memory for O(n) expected total lookup work across n findings and n translations.

For n unique IDs with one lookup per ID, the linear search reads exactly n(n + 1)/2 IDs; indexing reads n. At 1,000 that is 500,500 vs 1,000. The test counts reads with a getter rather than asserting unstable wall-clock timings.

Local microbenchmark, Node 24.12.0 on Windows: time only `records.map(overlayFor)` using the previous and current template helpers, not browser startup, file generation or DOM rendering. Each sample starts with a new array (index creation included). Two warm-ups each, nine measured samples each, alternating which version goes first. Median elapsed times in milliseconds:

| Records | Before | Indexed |
| ---: | ---: | ---: |
| 100 | 0.069 | 0.036 |
| 1,000 | 1.900 | 0.170 |
| 5,000 | 27.448 | 0.724 |
| 10,000 | 121.178 | 1.406 |

Fixture: IDs `C0` through `C(n-1)`, matching order, English source titles, a summary and a nested expected result; French titles and nested expected results in the translation array. Verify every output ID and translated field outside the timed interval. The ratio at 10,000 is about 86× for this operation only; no application-wide multiplier is implied.
