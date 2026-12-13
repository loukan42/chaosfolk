# Offline report audit (#46)

Coverage at base commit 0c13f29, not a request to close the tracker:

| Axis | Existing evidence | This change / remaining work |
| --- | --- | --- |
| Speed | #54: CLI startup and classification; #58 separately covers browser-side translation lookup. | Measure the Python report writer below. Do not extrapolate to browser runs or CI. |
| Dead code | #55 removed unused helpers and duplicate checks. | No further deletion justified by this measurement. |
| Regression properties | #53: 30 properties; #56: fixes for #51. | Add a property for lost URLs with non-ASCII identifiers. Not a complete changelog audit. |
| Invariants | #53: 50 documented invariants; #57 addresses #52 separately. | Check serialized bytes, playback positions and complete chunk contents. Wait for the remaining merges and green Windows/Ubuntu suites before closing #46. |

## Direct A/B on Windows, Python 3.14

Median of 11 timed calls to `reporting.write_reports` per version after one
warm-up, alternating order, against 0c13f29. Each version had a separate
directory and prebuilt `JournalSpool`; previously written detail files could
be reused. No tracing, browser, scoring, or journal ingestion in these timings.

| Synthetic journal | Before | Batched | Time saved |
| --- | ---: | ---: | ---: |
| 10,000 actions, inline | 72.20 ms | 45.98 ms | 36% |
| 20,000 actions, progressive | 187.91 ms | 135.83 ms | 28% |

Both variants used the packaged template, fixed metadata, French default,
four rotating ASCII user IDs, timestamps 100 ms apart, click results, capture
paths and a short Unicode reaction per action. All three HTML files and all
157 progressive detail files matched byte for byte. For non-ASCII IDs the
old result was wrong: resolving `("café", 1)` returned no URL because the
query escaped Unicode but insertion did not. The corrected lookup keeps the
last matching action, as the list-based implementation does.

**Why batching preserves bytes.** Every flush occurs between JSON events.
Within a batch and across a flush, adjacent events are separated by exactly
one comma and space. Escaping a JavaScript string body maps each code point
independently, so concatenating escaped batches gives the same bytes as
escaping one concatenated body. Each batch holds at most 65,536 characters or
one oversized event. The property test varies the limit and includes Unicode
separators, quotes and empty lists.

## Recheck locally

```sh
python -m pytest -q tests/test_report_benchmark.py
python scripts/benchmark_reporting.py
python scripts/benchmark_reporting.py --events 18000 --screen-bytes 1
```

The script compares the **historical eager implementation** to full streamed
generation with allocation tracing, not the A/B above. The default inline
fixture and the 18,000-action progressive fixture both passed. The old
baseline lacked the no-browser-result field (`navigateurs: null`). Above the
inline threshold, the old comparison also ignored event content. The new
check reads each detail chunk as data, verifies its digest and range, and
compares its actions and playback indexes to the eager result in all three
reports. These synthetic sessions have no replay proofs. Verification is
outside the timed workers.
