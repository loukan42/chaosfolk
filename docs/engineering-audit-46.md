# Engineering audit #46: evidence and open work

## Offline report follow-up

[Report integrity tests](../tests/test_report_integrity.py) extend line 302
below: adjacent integer stamps can differ in Python but tie after conversion
to a SQLite REAL. The generated cases compare stable chronology, final action
and fault boundaries, including timestamps outside int64. Separate tests
damage local detail files, retry publication and check the restored bytes.
These are additional cases for an already covered bullet. They
do not establish JavaScript number precision or atomicity across all files.

## Regression follow-up

The tables below retain the original [59d84a5] baseline so that the changelog
lines and pinned test references remain reproducible. **30 of the original
42 bullets** now have at least one related Hypothesis property (previously
29). The other 12 still have only example or integration evidence. These
are bullet-level counts, not a claim that every behavior is covered. The new
release-retry note describes the same defect as line 294, not a 43rd
independent regression.

| Original line | Added coverage | Boundary |
| ---: | --- | --- |
| 64 | [Generated user sheets](../tests/test_regression_properties.py#L660) vary user counts, seeds and shell dialects. | Checks rendered guidance, not shell execution. |
| 131 | [INV-S3 through S5](../tests/test_invariants.py#L837) cover colliding keys, serialized fields, single escaping and repeated redaction. | Extends an already counted bullet. Not a proof for arbitrary text. |
| 142 | [CLI dependency check](../tests/test_regression_properties.py#L640) compares the exit status and install hint across psutil versions. | Stable numeric versions; synthetic package metadata and browser availability. |
| 152 | [Recording adapter](../tests/test_audit_regressions.py#L260) translates catalog categories while preserving selection and order. | Mocked API response, not a visual check of the GIF. |
| 270 | [Stop and resume](../tests/test_audit_regressions.py#L174) vary interruption flags and claim sizes on real SQLite sessions. | Checks reclaim and stale claims, not all process schedules. |
| 275, 307 | [Public export](../tests/test_audit_regressions.py#L226) checks depth, exclusions, counts, proof deduplication and nested private evidence through `chaosfolk privacy`. | Generated summaries and proof trees; failure injection and reviewed screenshots still use fixtures. |
| 279 | [Queue pagination](../tests/test_audit_regressions.py#L209) compares bounded pages with the detailed snapshot and checks the default six-browser limit. | Browser-wave timing still uses a real integration test. |
| 294 | [Command failure histories](../tests/test_browser_resources.py#L211) cover close retries, busy saves, journal-before-flush and peer visibility. | Real locks and journal, synthetic contexts, accelerated timeout and injected commit failures. |

The line 294 property exposed a regression on `da27077`: one failed close
followed by a successful retry changed the saved path; two failed closes
produced two journal records. The engine now resumes the interrupted stage
under the same user lock. The guarantee is scoped to one running engine
and completed writes, not a process crash or an ambiguous partial write.

Run the follow-up with `python -m pytest -q tests/test_browser_resources.py
tests/test_audit_regressions.py tests/test_invariants.py
tests/test_regression_properties.py`. The browser cases need Chromium.
[Issue #46][#46] still requires the outstanding coverage review and green
Ubuntu and Windows checks. No new performance comparison is implied.

## What was measured at [59d84a5]

| Scope | Reported before and after | Evidence and limits |
| --- | --- | --- |
| CLI and classification | `analyze` 243 to 112 ms; `report` 269 to 140 ms; `status` 133 to 105 ms; `launch` to ready 1,281 to 849 ms; classification 724 to 79 microseconds per field | [#54]: Windows, Python 3.14, medians of 21 runs (8 for launch). The PR reports output comparisons; [core]:257 checks parser equivalence. CLI timings are not report-writer timings. |
| Offline HTML writer | 10,000 actions: 72.20 to 45.98 ms; 20,000: 187.91 to 135.83 ms | [Report audit]: Windows, Python 3.14, median of 11 calls per version. Three HTML files and 157 detail files matched byte for byte for the stated inputs. Prebuilt spool, no journal ingestion, scoring or browser time. The non-ASCII lookup fix intentionally changes incorrect results. |
| Journal resume | 20,000 events: 338.7 to 263.1 ms; peak Python allocations 68.365 to 0.159 MiB | [October audit, lines 47-48]: historical measurement, not a rerun against this snapshot. |
| Scoring | 150 faults and 50,000 actions: 0.5006 s to 0.0700 s on disk or 0.0158 s in memory | [October audit, line 141]; [comparison fixtures] matched the legacy algorithm on 2,400 randomized fixtures and 400 spool-backed journals. The later [0.066 to 0.068 s disk result] was not a speedup. None of these measures the effect of #57. |

### Suite and CI

Each cell is **pytest step / Playwright install step / complete test job** in
seconds, from the GitHub Actions job timestamps. Jobs run in parallel. These
are single main-branch observations, not paired runs on equivalent hosts or
proof of a speedup. The complete job includes work beyond the two listed steps.

| Run | Ubuntu 3.12 | Ubuntu 3.14 | Windows 3.12 | Windows 3.14 |
| --- | ---: | ---: | ---: | ---: |
| [bff6d39] before #54 | 220 / 49 / 313 | 189 / 18 / 247 | 249 / 173 / 496 | 270 / 268 / 610 |
| [0c13f29] through #56 | 251 / 24 / 343 | 230 / 19 / 286 | 266 / 153 / 489 | 344 / 210 / 623 |

For a CI change, compare repeated runs of the same suite on the same runner
image, Python and browser versions, separating installation from pytest and
checking collected cases and outcomes. Check [post-merge CI] independently.

## Cleanup and invariants at [59d84a5]

- [#55] removed unused selection and quota state, an obsolete inspection
  script and duplicate page checks, and consolidated dispatch. It retained
  documented aliases. The PR reports about 100 lines removed, not half the
  project. No additional deletion follows from this inventory.
- [Invariant catalog] lists 50 IDs. The eight recorded counterexamples led to
  [#51] and [#52], resolved by [#56] and [#57]. No active expected-failure
  marker was found in the invariant or regression-property modules. That
  does not prove every invariant: INV-S3, INV-S4 and INV-S5 in particular
  each check a fixed example. Generate varying keys, nested strings and
  repeated sanitization before describing those domains as property-tested.

## Changelog coverage at [59d84a5]

[Changelog] contains 42 top-level bullets under `Security` or `Fixed` at this
revision. **21** have at least one related generated test, **20** have only
example or integration evidence mapped here, and **1** has a recording
script instead of a matching pytest. These are counts of bullets, not of
tested behaviors. One bullet may describe several independent failures.

- **Line** is the start of the changelog bullet. The other numbers are test
  definition lines in the linked source at the same revision. R means
  `test_regression_properties.py`, I means `test_invariants.py`.
- **H** means a Hypothesis `@given` test; **E** means concrete examples,
  including parameterized, concurrency and browser tests. A dash means no
  match identified, not that no such test can exist.
- **Gap** marks missing or partial evidence. An OS or browser dependency
  explains why a pure property alone cannot verify that boundary. It does
  not rule out generating inputs for its portable parts.

### Unreleased / Security

| Line | Change | H | E | What the tests cover or leave open |
| ---: | --- | --- | --- | --- |
| 50 | User commands and per-user keys | [R][regression_properties]:557; [I][invariants]:558 | [user_isolation][user_isolation]:40,74,118,138 | Command sets and key separation are generated. CLI dispatch and rendered sheets use concrete fixtures. |
| 54 | Origin, download cap, state path, fault plan and registry | [R][regression_properties]:533; [I][invariants]:730 | [user_isolation][user_isolation]:170,181,206,94 | Generated origins; fixed cap, path and role checks. **Gap:** no direct assertion mapped for absence of user tokens from the shared registry. |
| 57 | Public command omission, proof and asset paths, start scheme | [R][regression_properties]:291 | [user_isolation][user_isolation]:222,232,251,269 | Proof paths are generated. Link creation needs a filesystem. **Gap:** omission and allowed schemes use examples only. |
| 60 | Git isolation, hook credentials, disabled schedules, installer invocation | [R][regression_properties]:435 | [user_isolation][user_isolation]:336,348,363; [core][core]:401 | Schedules are generated. Git and hook behavior depend on process configuration. **Gap:** no generated installer-hint check. |
| 64 | Single-quote guidance in user sheets | - | [user_isolation][user_isolation]:138 | **Gap:** one rendered instruction. Vary sheet types and verify their guidance without executing it. |
| 66 | Organization hardening (#24) | [I][invariants]:218,509,567; [R][regression_properties]:512,112,121,626 | [hardening][hardening]:35,57,114,121,148,170,191 | Generated checks include dimensions, names and redaction. Process and browser controls need integration tests. **Gap:** no independent mapping for screenshot masks; equality tests do not establish constant-time execution. |
| 78 | Release pin, archive checksum, preinstalled uv | - | [hardening][hardening]:268 | Static pin check and [installer CI] exercise script contracts. **Gap:** no explicit preinstalled-only assertion mapped. |
| 82 | Verify the uv bootstrap before execution | - | [hardening][hardening]:308,329 | Static checks and a shell fixture exercise the installer boundary. **Gap:** no separate override-pair or native PowerShell execution evidence mapped here. |

### Unreleased / Fixed

| Line | Change | H | E | What the tests cover or leave open |
| ---: | --- | --- | --- | --- |
| 125 | Duration, score, name, origin and fault-window edges (#52) | [I][invariants]:178,496; [R][regression_properties]:198 | [I][invariants]:184,521,668 | Generated decimal, projection and window checks. **Gap:** extreme duration, name collisions and explicit port zero have only examples here. |
| 131 | Private keys, nested JSON, separators and repeated redaction (#51) | [R][regression_properties]:99 | [I][invariants]:834,840,845; [privacy_publication][privacy_publication]:178,188 | Generated separators. **Gap:** INV-S3/S4/S5 are fixed regressions, not generated key, nested-JSON or idempotence domains. |
| 137 | Hidden file input and picker | - | [upload][upload]:46,51 | The native picker event and DOM association need a real browser. Keep the end-to-end fixture. |
| 142 | Dependency check and install hint for psutil | - | [upload][upload]:56 | **Gap:** absence and hint are exercised. Generate versions just inside and outside the supported range. |
| 145 | Read-only verdict after late writes | - | [browser][browser]:418 | Load and network quiescence require a browser. **Gap:** no corresponding late-write case mapped for the axe adapter. |
| 152 | English labels in the README recording | - | - | [Recording script] checks selection and limits. Visual language and framing still require reviewing the rendered assets; no matching pytest identified. |
| 158 | Shared-ledger writer wait, admission and cooldown | [R][regression_properties]:483 | [I][invariants]:319; [chaos][chaos]:191,217 | Generated admission sequences and concrete contention. SQLite scheduling requires independent connections; not a proof of an exact five-second cutoff. |

### 0.8.0 / Fixed

| Line | Change | H | E | What the tests cover or leave open |
| ---: | --- | --- | --- | --- |
| 258 | Concurrent inventory, claims and stop ordering | - | [inventory_concurrency][inventory_concurrency]:16,79; [runtime_claims][runtime_claims]:15,33,71; [gauntlet_ui][gauntlet_ui]:63 | Staged races and browser controls check the reported orderings, not all schedules. |
| 261 | Unsaved budget edits, reloads and recovery | - | [gauntlet_ui][gauntlet_ui]:166,185,203,212 | Browser requests, persistent form state and crossing tabs need integration coverage. A generated edit model would be additional evidence. |
| 263 | Read-only redirect handling | [I][invariants]:708 | [readonly_redirects][readonly_redirects]:16 | Generated route behavior plus actual probe and adapter requests. No claim about every network timing. |
| 265 | Portable export eligibility and public proofs | [R][regression_properties]:366,380 | [gauntlet_exports][gauntlet_exports]:24,71 | Generated URL and control descriptors. **Gap:** OTP metadata and nested proof omissions rely on concrete fixtures here. |
| 268 | Provisional score and private-session links | [R][regression_properties]:401 | [runtime_claims][runtime_claims]:102 | Generated result sets; link behavior depends on native filesystem semantics. |
| 270 | Post-admission stop, exclusions and resumed claims | - | [audit_regressions][audit_regressions]:35,94,114 | Controlled async interleavings reproduce the affected states. **Gap:** no generated resume/claim transition model. |
| 273 | Concurrent checkboxes and rejected responses | - | [audit_tabs][audit_tabs]:11; [audit_lifecycle][audit_lifecycle]:120 | Browser event order and Windows socket behavior need real integration tests. |
| 275 | Sanitized report scope and excluded state | - | [audit_regressions][audit_regressions]:67 | **Gap:** fixed scope and private-file fixture. Generate combinations of scope, exclusions and coverage. |
| 277 | Descendant cleanup and dashboard lifetime | - | [audit_lifecycle][audit_lifecycle]:51,82,106 | Process exit and server lifetime depend on OS and clock behavior. Independent fixtures exercise the exit modes and shutdown. |
| 279 | Browser waves, coordinated users and queue bounds | - | [audit_waves][audit_waves]:12; [audit_session][audit_session]:68 | Browser release order requires integration. **Gap:** no generated queue bound or independent default-six check mapped. |
| 282 | Private files, roots and hard links | - | [audit_lifecycle][audit_lifecycle]:142,156,166 | Windows access rules, POSIX modes and hard links require the target filesystem. |
| 285 | Invalid numeric report data | [R][regression_properties]:606 | - | Generated nested non-finite values check rejection and publication. **Gap:** not the wording of the diagnostic. |
| 288 | Credential schemes, parameters and closing punctuation | [R][regression_properties]:57,70,87 | - | Generated schemes, key forms and delimiters cover the textual redaction rule. |
| 291 | Preserve process result with inherited output | - | [process_output][process_output]:59; [security_audit][security_audit]:215 | Pipe inheritance and process lifetime require an OS-level fixture. |
| 294 | Busy save, network evidence, journal ordering and close retry | - | [browser_resources][browser_resources]:33,84; [live_evidence][live_evidence]:225 | **Gap:** related release/storage fixtures only. No direct mapping for the ten-second busy path, peer visibility, journal-before-flush order or single save after failed close. |
| 299 | Lock errors, read-only folders, file modes and partial maps | [R][regression_properties]:260 | [resource_audit][resource_audit]:206 | Generated map aggregates and a lock error fixture. **Gap:** read-only directory and preservation of POSIX modes not separately mapped. |
| 302 | Out-of-range timestamps in disk scoring | [R][regression_properties]:186 | [scoring_index][scoring_index]:87 | Generated disk vs memory comparison and a concrete large-integer regression. |
| 304 | Report metadata remains data | [R][regression_properties]:594 | [lazy_reports][lazy_reports]:94,108 | Generated serialization plus browser checks of inline and progressive rendering. |
| 307 | Publish sanitized exports only on success and relocate evidence | - | [privacy_publication][privacy_publication]:20,42,74,130,151 | Filesystem failure injection checks publication and relocation. **Gap:** generated nested proof and live-path variations are not mapped. |
| 310 | Campaign synchronization, recovery and process cleanup | - | [campaign_durability][campaign_durability]:32,46,125; [process_recovery][process_recovery]:20,31,45 | Injected I/O, identity and cancellation failures exercise the relevant process and persistence boundaries. |
| 313 | Registry recovery snapshots and link checks | - | [followup_security][followup_security]:59,72,88,126 | Coordinated registry reads, hard links and symlinks depend on filesystem behavior. |
| 316 | Browser cleanup and Unicode journal text | [R][regression_properties]:141 | [engine_efficiency][engine_efficiency]:91,101,152 | Generated event separators. Context disposal and task cancellation need async failure fixtures. |
| 319 | Campaign publication, map, replay and filenames | [R][regression_properties]:236,247,279 | [resource_audit][resource_audit]:244,253,307,346,368 | Generated merge and naming checks. Crash recovery and locking use staged filesystem/process failures. **Gap:** no generated replay-history oracle mapped. |
| 324 | Lease renewal and stale releases | [R][regression_properties]:444 | [resource_audit][resource_audit]:122,139 | Generated attempt identities plus concrete renewal timing. |
| 326 | Invalid MCP names and OAuth redaction | [R][regression_properties]:320,87 | [security_audit][security_audit]:16,131 | Generated names and credential positions; the stdio fixture checks process continuity. |
| 328 | Skill identity, staging and rollback | [R][regression_properties]:338 | [security_audit][security_audit]:62,79,96 | Generated frontmatter names. Interrupted publication and rollback require filesystem failure injection. |
| 330 | Timeout with inherited output and event selection | [Generated event selection](../tests/test_report_selection_properties.py) | [security_audit][security_audit]:215,246; [report_ui][report_ui]:299 | **Gap:** complementary process fixtures do not establish every combined timeout/pipe case. The new Node fixture covers selection with out-of-order/tied times and synthetic controls, not browser rendering or the timeout. |

[59d84a5]: https://github.com/loukan42/chaosfolk/commit/59d84a513ee0e37b44aae0c994ad366554d0aecf
[#46]: https://github.com/loukan42/chaosfolk/issues/46
[#51]: https://github.com/loukan42/chaosfolk/issues/51
[#52]: https://github.com/loukan42/chaosfolk/issues/52
[#54]: https://github.com/loukan42/chaosfolk/pull/54
[#55]: https://github.com/loukan42/chaosfolk/pull/55
[#56]: https://github.com/loukan42/chaosfolk/pull/56
[#57]: https://github.com/loukan42/chaosfolk/pull/57
[bff6d39]: https://github.com/loukan42/chaosfolk/actions/runs/48558554523
[0c13f29]: https://github.com/loukan42/chaosfolk/actions/runs/48629700229
[post-merge CI]: https://github.com/loukan42/chaosfolk/actions/runs/49045748601
[Invariant catalog]: invariants.md
[Report audit]: report-audit-46.md
[October audit, lines 47-48]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/docs/engineering-audit-2026-10-28.md#L47-L48
[October audit, line 141]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/docs/engineering-audit-2026-10-28.md#L141
[comparison fixtures]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/docs/engineering-audit-2026-10-28.md#L269
[0.066 to 0.068 s disk result]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/docs/engineering-audit-2026-10-28.md#L295
[Changelog]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/CHANGELOG.md
[Recording script]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/scripts/record_audit_scan.py#L70-L107
[installer CI]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/.github/workflows/tests.yml#L67
[audit_lifecycle]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_audit_lifecycle.py
[audit_regressions]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_audit_regressions.py
[audit_session]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_audit_session.py
[audit_tabs]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_audit_tabs.py
[audit_waves]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_audit_waves.py
[browser]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_browser.py
[browser_resources]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_browser_resources.py
[campaign_durability]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_campaign_durability.py
[chaos]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_chaos.py
[core]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_core.py
[engine_efficiency]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_engine_efficiency.py
[followup_security]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_followup_security.py
[gauntlet_exports]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_gauntlet_exports.py
[gauntlet_ui]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_gauntlet_ui.py
[hardening]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_hardening.py
[invariants]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_invariants.py
[inventory_concurrency]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_inventory_concurrency.py
[lazy_reports]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_lazy_reports.py
[live_evidence]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_live_evidence.py
[privacy_publication]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_privacy_publication.py
[process_output]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_process_output.py
[process_recovery]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_process_recovery.py
[readonly_redirects]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_readonly_redirects.py
[regression_properties]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_regression_properties.py
[report_ui]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_report_ui.py
[resource_audit]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_resource_audit.py
[runtime_claims]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_runtime_claims.py
[scoring_index]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_scoring_index.py
[security_audit]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_security_audit.py
[upload]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_upload.py
[user_isolation]: https://github.com/loukan42/chaosfolk/blob/59d84a513ee0e37b44aae0c994ad366554d0aecf/tests/test_user_isolation.py
