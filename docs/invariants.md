# Implicit invariants

This page lists properties the code relies on without stating them. Each one is
encoded as a test in `tests/test_invariants.py`.

Status values:

- **proved**: a short argument from the code, given below.
- **exhaustive**: checked on every input of a finite domain, which is a proof for that domain.
- **property-tested**: searched with Hypothesis and no counterexample was found. This is evidence, not a proof.
- **example-tested**: checked on specific fixtures, not a generated domain or a general proof.
- **concurrency-tested**: run with real threads and separate SQLite connections.
- **counterexample**: the invariant does not hold. The test is marked
  `xfail(strict=True)` and reproduces the failure. Once the defect is fixed the
  test passes, and strict mode then fails the run until the marker is removed.

Run them with `python -m pytest tests/test_invariants.py`. Hypothesis is a dev dependency.

## Draw (`draw.py`, `checks.assign`)

| ID | Invariant | Status | Test |
|---|---|---|---|
| INV-D1 | `tirer_horde` is a pure function of its arguments: the same seed, count, goals, budget, faults and checks give byte-identical personas and schedule. | proved + property-tested | `test_draw_is_a_function_of_its_arguments` |
| INV-D2 | User ids are exactly `h01`…`hNN` and user names are pairwise distinct. | proved + property-tested | `test_draw_identifiers_names_and_profiles` |
| INV-D3 | Profiles are spread evenly: per-profile counts differ by at most one, and `skin` indexes the persona's profile. | proved + property-tested | `test_draw_identifiers_names_and_profiles` |
| INV-D4 | Each user gets at most one fault. It starts at an action in `[0, budget - 1]`, inside the catalog range clipped to `budget - 1`, and its duration stays inside the catalog range. A user's `condition` names its fault, or is `aucune` when the user has none. | proved + property-tested | `test_draw_fault_schedule_is_bounded` |
| INV-D5 | Changing the QA check selection does not change the users or their faults. Checks use their own random stream. | property-tested | `test_check_assignment_uses_its_own_random_stream` |
| INV-D6 | `1 <= per_user(b) <= 6` and `per_user` is non-decreasing for `b` in `1..10000`. | exhaustive | `test_per_user_check_quota_is_bounded_and_monotone` |
| INV-D7 | Each user gets `min(per_user(budget), len(pool))` distinct checks. The number of users holding each check differs by at most one across checks, so every check is assigned once `count * quota >= len(pool)`. | proved + property-tested | `test_check_assignment_is_balanced` |
| INV-D8 | With positive weights, `choisir_pondere` returns option `i` exactly when the uniform draw falls in `(c[i-1], c[i]]` (cumulative weights). Every weight in the shipped catalog is positive. | proved + property-tested | `test_weighted_choice_follows_cumulative_weights`, `test_shipped_fault_and_device_weights_are_positive` |

Proofs:

- **D1.** The only randomness is `random.Random(graine)` and `random.Random(f"checks:{seed}")`, both seeded. Provenance holds file hashes, not timestamps.
- **D2.** `hid = f"h{i+1:02d}"` for `i in range(nombre)`. Names come from `rng.sample` over a de-duplicated list, and `sample` never repeats an element.
- **D3.** `profil = profils[i % len(profils)]` over a permutation of the profiles. Index `j` is used `ceil((n-j)/P)` times, which is `floor(n/P)` or `floor(n/P)+1`.
- **D4.** `latest = budget - 1`. `min(·, latest)` is monotone, so the clipped range keeps `start <= end`, and `randint` stays inside it. Each loop iteration appends at most one fault for its own `hid`.
- **D7.** User `u` takes the indices `u*s .. u*s+s-1` modulo `L`. That is `s <= L` consecutive residues, so they are distinct. Across all users the indices `0 .. count*s-1` are consecutive, so each residue is hit `floor(count*s/L)` or one more time.

## Bounds on durations, waits, budgets and viewports

| ID | Invariant | Status | Test |
|---|---|---|---|
| INV-B1 | `duree_ms("<int><unit>")` equals the amount times the unit factor, exactly. | property-tested | `test_integer_durations_are_exact` |
| INV-B2 | `"X.YYYs"` and the same amount written in `ms` give the same number of milliseconds. | property-tested (BUG-1 fixed in [#52](https://github.com/loukan42/chaosfolk/issues/52)) | `test_decimal_seconds_agree_with_milliseconds` |
| INV-B3 | `duree_ms` returns an int or raises `ValueError`. | proved by the length bound (BUG-2 fixed in [#52](https://github.com/loukan42/chaosfolk/issues/52)) | `test_duration_parser_only_raises_value_error` |
| INV-B4 | `lire_attente_max` returns `ATTENTE_MAX` for `None`, otherwise a finite value in `[1, ATTENTE_MAX_PLAFOND]`. It rejects booleans, NaN and infinities. | proved + property-tested | `test_wait_budget_is_bounded` |
| INV-B5 | Budget presets increase from low to high, and `max_user_actions = users * actions_per_user`. | exhaustive | `test_budget_presets_are_ordered_and_consistent` |
| INV-B6 | Accepted viewports are at most 8 pairs within `[100, 9999]`. | property-tested | `test_viewports_are_bounded` |
| INV-B7 | Concurrent `Session.gate(consume=True)` calls admit exactly `min(attempts, max_actions)` actions. | concurrency-tested | `test_concurrent_action_gate_never_exceeds_the_limit` |

INV-B4 proof: NaN fails every comparison, so `not 1 <= nan <= MAX` is true and the
value is rejected. Infinities fall outside the interval. `bool` is rejected
explicitly before `float()`.

INV-B7 argument: `gate` reads and updates the counter inside one `BEGIN IMMEDIATE`
transaction, so increments are serialized by SQLite's write lock.

## Shared chaos admission (`chaos.Ledger`) and audit work queue

| ID | Invariant | Status | Test |
|---|---|---|---|
| INV-A1 | After any sequence of claims and releases with non-decreasing time, the live leases of a scope respect `max_active`, the per-group `max_active` and `forbid_pairs`. Two admissions in the same group are at least `min_interval` apart. | property-tested (model-based) | `test_ledger_admission_respects_policy` |
| INV-A2 | Concurrent claims from different owners admit exactly `max_active` faults. The others get `shared-max-active`. | concurrency-tested | `test_concurrent_ledger_claims_respect_max_active` |
| INV-U1 | Concurrent audit workers never get the same task. | concurrency-tested | `test_concurrent_task_claims_are_disjoint` |

Each `claim` checks the policy and inserts its lease in a single `BEGIN IMMEDIATE`
transaction. Claims therefore act as if they ran one after another, which is
what the sequential model in INV-A1 assumes.

## Verdicts and aggregations

| ID | Invariant | Status | Test |
|---|---|---|---|
| INV-V1 | `planning.aggregate_status` depends only on the set of statuses, never on their order or on set iteration order. It always returns one of `STATUSES`. | exhaustive (multisets of size ≤ 3, every order) + proved | `test_aggregate_status_is_total_and_order_independent` |
| INV-V2 | In `coverage`, the summary and each group row count every planned check exactly once. | property-tested | `test_coverage_counts_add_up` |
| INV-V3 | For a non-empty trial list, `qa.series_verdict` returns `pass` when every trial passed, `fail` when every trial failed, `invalid` when some trial had no assertion, and `intermittent` otherwise. | exhaustive (lengths 1–5) | `test_value_verdict_is_exhaustively_consistent` |
| INV-V4 | `verdict_rejeu` reports `reproduit` only when every requested trial ran and broke. It reports `non reproduit` or `témoin propre` only when every requested trial ran and none broke. | exhaustive (`fois` ≤ 6) | `test_replay_verdict_is_exhaustively_consistent` |
| INV-V5 | `passes()` and `fails()` are never both true. A complete series has `3 <= fois == demandes` and `0 <= casses <= fois`. | proved + property-tested | `test_proof_series_cannot_both_pass_and_fail` |
| INV-V6 | Trial counts satisfy `failures <= valid <= requested`, and the matrix status agrees with them. | property-tested | `test_matrix_summary_is_consistent_with_its_counts` |
| INV-V7 | The score is `None` or an integer in `[0, cap]`, and `level` is `None` exactly when the note is. | proved + property-tested | `test_score_is_bounded_and_capped` |
| INV-V8 | With the same journal and properties, adding a finding never raises the score. | proved + property-tested | `test_adding_a_finding_never_raises_the_score` |
| INV-V9 | The after-fix projection is never lower than the current score. | property-tested (BUG-3 fixed in [#52](https://github.com/loukan42/chaosfolk/issues/52)) | `test_projected_fix_never_lowers_the_score` |

Proofs:

- **V1.** After removing `skipped`, `not-tested` and `expected`, the set is a subset of the 4 remaining statuses. The `inconclusive` and `attempted` branches cover every subset except `{passed}` and `{failed}`. So `next(iter(observed))` is only reached on a singleton, and iteration order cannot matter.
- **V3.** The empty list returns `fail`. This is outside the domain: `--times` is a `positive_int`, so a value always has at least one trial.
- **V5.** `complete` requires `fois >= 3`, so `casses == 0` and `casses == fois` cannot both hold.
- **V7.** Every pillar value lies in `[0, max]`, so `raw` lies in `[0, 100]`. The note is `floor(min(raw, cap) + 0.5)`, and cap is an integer, so the note is at most cap.
- **V8.** A new finding adds a non-negative term to `penalty`, which lowers or keeps `50*exp(-penalty/30)`. It can only lower `cap`. The properties, fault and journey pillars do not depend on findings.

## Identifiers

| ID | Invariant | Status | Test |
|---|---|---|---|
| INV-U2 | Accepted persona ids, audit names and project names are 1–64 portable characters starting with an ASCII alphanumeric, never `.` or `..`. | property-tested | `test_identifier_validators_accept_only_portable_names` |
| INV-U3 | Distinct project names never silently share a project folder: a name differing from an existing project only by case, or ending with a dot, is refused. | tested (BUG-4 fixed in [#52](https://github.com/loukan42/chaosfolk/issues/52)) | `test_distinct_project_names_never_share_a_folder` |
| INV-U4 | `fingerprint_filename` is injective up to SHA-256 collisions and returns lowercase hex only. | proved + property-tested | `test_fingerprint_filenames_are_injective_and_safe` |
| INV-U5 | `audit.slug` returns 1–60 characters of `[A-Za-z0-9-]`. | proved + property-tested | `test_slug_is_a_short_safe_filename` |
| INV-U6 | Per-user keys derived from one session key are deterministic, 32 hex digits and pairwise distinct. | property-tested (distinctness assumes no HMAC-SHA-256 prefix collision) | `test_user_keys_are_distinct_per_user` |
| INV-U7 | `jeton_egal(c, e)` is true exactly when `c` is a `str` equal to `e`. | property-tested | `test_token_comparison_matches_only_equal_strings` |
| INV-U8 | A finding fingerprint without an explicit value is deterministic and 12 lowercase hex digits. | property-tested | `test_campaign_fingerprint_is_stable` |

INV-U4 proof: keys matching `[a-f0-9]{12}` map to themselves, which are 12 characters.
Every other key maps to a 64-character SHA-256 digest. The two images are
disjoint, and each branch is injective.

## Paths stay inside their folder

| ID | Invariant | Status | Test |
|---|---|---|---|
| INV-P1 | `engine.sous_dossier`, `campaigns.inside` and `privacy._evidence_path` either refuse a path or return one that resolves inside the base folder. Inputs tried include `..`, absolute paths, drive letters, backslashes and `a:b`. | proved + property-tested | `test_session_paths_never_escape_their_base` |
| INV-P2 | A relative path made of ordinary names is always accepted. This is completeness, not only safety. | property-tested | `test_plain_relative_paths_are_accepted` |
| INV-P3 | `nom_de_fichier_sur` returns 1–150 characters without `/` or `\`, never `.` or `..`, so the download is a direct child of its folder. | proved + property-tested | `test_download_names_are_single_components` |

INV-P1 proof: each function resolves `base / path` and then checks `relative_to` or
`is_relative_to` against the resolved base. Symbolic links are resolved before
the check.

## Authorized origins and the read-only guard

| ID | Invariant | Status | Test |
|---|---|---|---|
| INV-O1 | `allowed_origin` accepts a URL only when its host is loopback (or `localhost`) or its origin is in the explicit allow list. `origin()` is idempotent. | proved + property-tested | `test_allowed_origin_requires_loopback_or_explicit_permission` |
| INV-O2 | Two URLs with different explicit ports never share an origin. | tested (BUG-5 fixed in [#52](https://github.com/loukan42/chaosfolk/issues/52)) | `test_origin_keeps_the_explicit_port` |
| INV-O3 | `fulfill_read_only` fulfills a request exactly when it is a `GET`/`HEAD` to a permitted origin and the response is not a redirect. Every other request is aborted with a reason. Every fetched response is disposed. | property-tested (fake route) | `test_read_only_guard_fulfills_only_authorized_non_redirect_reads` |
| INV-O4 | `adresse_http(..., meme_origine=True)` returns only HTTP(S) URLs whose scheme and authority equal the application's. | property-tested | `test_same_origin_navigation_stays_on_the_application` |

## JSON round trips and canonical forms

| ID | Invariant | Status | Test |
|---|---|---|---|
| INV-J1 | `read_json(write_json(v)) == v` for every finite JSON value, and no temporary file is left behind. | property-tested | `test_private_json_round_trip` |
| INV-J2 | `write_json` refuses NaN and infinities and creates no file. | exhaustive (the three non-finite floats) | `test_private_json_refuses_non_finite_numbers` |
| INV-J3 | `reproducibility.fingerprint` does not depend on dictionary key order. | proved (`sort_keys=True`) + property-tested | `test_fingerprint_ignores_key_order` |
| INV-J4 | `normalize_scenario` does not mutate its input, is idempotent, and its result survives a JSON round trip. | property-tested | `test_scenario_normalization_is_idempotent_and_pure` |

## Privacy of exported evidence (`privacy.sanitize`)

| ID | Invariant | Status | Test |
|---|---|---|---|
| INV-S1 | A credential-named parameter value, a bearer token and a value under a secret-named key never survive `sanitize`. | property-tested | `test_credential_parameters_are_redacted` |
| INV-S2 | A private literal never survives in sanitized string values. | property-tested (literals that are not substrings of `[redacted]` or `[email]`) | `test_private_literals_are_removed_from_values` |
| INV-S3 | A private literal or email address never survives anywhere in a sanitized document. | property-tested (colliding name and email keys; BUG-6 fixed in [#51](https://github.com/loukan42/chaosfolk/issues/51)) | `test_private_literals_are_removed_from_keys` |
| INV-S4 | The value of a secret-named field is redacted whether the document is structured or serialized. | property-tested (structured, serialized and escaped once; BUG-7 fixed in [#51](https://github.com/loukan42/chaosfolk/issues/51)) | `test_secret_fields_in_serialized_json_are_redacted` |
| INV-S5 | `sanitize` is idempotent. | property-tested (credential URL delimiters and suffixes; BUG-8 fixed in [#51](https://github.com/loukan42/chaosfolk/issues/51)) | `test_sanitize_is_idempotent` |

## Counterexamples

These were found by the tests above. BUG-1 to BUG-5 are fixed in #52 and BUG-6 to BUG-8 in #51; their tests now pass. The entries keep the original analysis.

**BUG-1 (fixed, #52): `duree_ms` truncated a binary float.** `duree_ms("1.005s")` returns `1004`,
but `duree_ms("1005ms")` returns `1005`. The cause is `int(1.005 * 1000)`, which
truncates `1004.9999999999999`. Parsing with `Decimal`, or rounding instead of
truncating, would fix it.

**BUG-2 (fixed, #52): `duree_ms` could raise `OverflowError`.** `duree_ms("9" * 400 + "s")` raises
`OverflowError: cannot convert float infinity to integer`. Callers expect the
`ValueError` used for every other unreadable duration.

**BUG-3 (fixed, #52): the after-fix projection could lower the score.** Take one minor finding,
qualified as a defect with a basis, reproduced 3/3 with no condition, and one
untested property linked to it. With full journeys, the note is 97 and
`after_fix.note` is 95. The projection marks linked properties as `fixed`, which
weighs 0.8. That adds a properties pillar below the current average. A linked
property that already passed (1.0) also drops to 0.8 (98 → 95).

**BUG-4 (fixed, #52): distinct project names could share a folder.** `project_name` accepts
`shop` and `Shop`, and on Windows also `shop` and `shop.`. On case-insensitive
file systems (Windows, macOS by default), and on Windows where trailing dots are
trimmed, `project_dir` returns the same folder for both. Two projects then share
campaign memory and chaos policies. The test is an expected failure only on
Windows and macOS.

**BUG-5 (fixed, #52): `origin()` treated port 0 as the default port.**
`origin("http://example.com:0/")` returns `http://example.com:80`, because
`parts.port or default` treats port 0 as missing. The impact is low: browsers
refuse port 0, and the guard sees browser-normalized URLs. But port 0 and port 80
should not be the same origin.

**BUG-6 (fixed, #51): `sanitize` left dictionary keys unchanged.**
`sanitize({"per_user": {"Alice Martin": 1, "alice@example.com": 2}}, ["Alice Martin"])`
keeps both keys. Literal and email redaction apply only to string values. Keys
are checked only against `SECRET`, and only to redact the value.

**BUG-7 (fixed, #51): serialized JSON secrets were not redacted.** In
`sanitize('request body: {"password": "hunter2secret"}')` the password survives.
Dictionaries with a `password` key are redacted, but the same data as text is
not: `URL_PARAMETER` only handles `name=value`.

**BUG-8 (fixed, #51): `sanitize` was not idempotent.** `sanitize("…?token=abc")` gives
`…?token=[redacted]`. A second pass gives `…?token=[redacted]]`, because the
parameter value pattern stops before `]` and the leftover bracket is kept.

## Observations outside the stated domain

These are not counted as bugs.

- `qa.series_verdict([])` returns `fail`. The CLI never calls it with an empty
  list (`--times >= 1`).
- `audit.validate_name` and `campaigns.project_name` accept Windows device names
  such as `CON` or `nul`, but `engine.validate_id` rejects them. On Windows 11 such
  files are created normally. Older Windows versions treat them as devices.
- Two `Ledger.claim` calls with the same `(scope, owner, fault)` while the first
  lease is live raise `sqlite3.IntegrityError`. `Controller.admit` reports it as
  `shared-ledger-unavailable`, which is a refusal, so the invariants hold.
