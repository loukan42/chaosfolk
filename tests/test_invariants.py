"""Implicit invariants of chaosfolk, each proved, checked exhaustively or searched with Hypothesis.

See docs/invariants.md for the statement, status and proof sketch of every invariant. A test
marked xfail(strict=True) reproduces a counterexample: it fails today and must start passing
once the underlying defect is fixed (strict mode then forces the marker to be removed).
"""
import asyncio
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import itertools
import json
import math
from pathlib import Path
import threading

from hypothesis import HealthCheck, assume, example, given, settings, strategies as st
import pytest

from chaosfolk import budgets, campaigns, checks, engine, integrations, planning, privacy, qa, reproducibility, schema
from chaosfolk.audit import parse_viewports, slug, validate_name, validate_viewports
from chaosfolk.audit_session import CAPABILITIES, Session
from chaosfolk.chaos import Ledger, validate as validate_policy
from chaosfolk.draw import choisir_pondere, lire_catalogue, tirer_horde
from chaosfolk.private_state import read_json, write_json
from chaosfolk.scoring import complete, fails, passes, score_report

QUICK = settings(max_examples=150, deadline=None, database=None,
                 suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])
SLOW = settings(QUICK, max_examples=40)


# --------------------------------------------------------------------------------------------
# Draw: determinism, uniqueness, balance and fault bounds (draw.py, checks.assign)
# --------------------------------------------------------------------------------------------

GOALS = st.lists(st.text(alphabet="abcdefghij ", min_size=1, max_size=12).filter(str.strip), min_size=1, max_size=4)
DRAW = st.fixed_dictionaries({
    "nombre": st.integers(1, 30), "graine": st.integers(0, 10**9), "budget": st.integers(1, 60),
    "objectifs": GOALS, "fault_types": st.sampled_from([None, ["all"], ["slow", "none"], ["http-error", "clock"]]),
    "checks": st.sampled_from(["auto", "all", "none"]),
})


def draw(params, **extra):
    return tirer_horde("ux", params["nombre"], params["objectifs"], params["graine"], "http://localhost:3000",
                       budget=params["budget"], fault_types=params["fault_types"], checks=params["checks"], **extra)


@SLOW
@given(DRAW)
def test_draw_is_a_function_of_its_arguments(params):
    """INV-D1: the same seed and arguments give byte-identical personas and fault schedule."""
    first, second = draw(params), draw(params)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


@SLOW
@given(DRAW)
def test_draw_identifiers_names_and_profiles(params):
    """INV-D2 (ids h01..hNN unique, names unique) and INV-D3 (profiles spread evenly)."""
    personas, _ = draw(params)
    humans = personas["humains"]
    n = params["nombre"]
    assert [h["id"] for h in humans] == [f"h{i:02d}" for i in range(1, n + 1)]
    assert len({h["nom"] for h in humans}) == n
    profiles = lire_catalogue()["profils"]
    counts = Counter(h["profil_id"] for h in humans)
    totals = [counts.get(profile["id"], 0) for profile in profiles]
    assert max(totals) - min(totals) <= 1
    assert all(profiles[h["skin"]]["id"] == h["profil_id"] for h in humans)


@SLOW
@given(DRAW)
def test_draw_fault_schedule_is_bounded(params):
    """INV-D4: at most one fault per user, scheduled at an action in [0, budget - 1] inside the catalog range."""
    personas, tirage = draw(params)
    catalog = {f["type"]: f for f in lire_catalogue()["pannes"]}
    from chaosfolk.draw import EXTRA_FAULTS
    catalog.update({f["type"]: f for f in EXTRA_FAULTS})
    by_id = {h["id"]: h for h in personas["humains"]}
    targets = [f["humains"] for f in tirage["pannes"]]
    assert len(targets) == len(set(targets)) and set(targets) <= by_id.keys()
    for fault in tirage["pannes"]:
        source, latest = catalog[fault["type"]], params["budget"] - 1
        low, high = (min(v, latest) for v in source["apres_actions"])
        assert 0 <= low <= fault["apres_actions"] <= high <= latest
        if "duree" in source:
            assert source["duree"][0] <= fault["duree"] <= source["duree"][1]
        assert by_id[fault["humains"]]["condition"] == fault["type"]
    untouched = by_id.keys() - set(targets)
    assert all(by_id[hid]["condition"] == "aucune" for hid in untouched)


@SLOW
@given(DRAW)
def test_check_assignment_uses_its_own_random_stream(params):
    """INV-D5: changing the QA check selection never changes who the users are or which faults they get."""
    keep = ("nom", "age", "metier", "profil", "appareil", "aisance", "patience", "manies", "objectifs", "condition")
    without, plan_without = draw(dict(params, checks="none"))
    with_all, plan_all = draw(dict(params, checks="all"))
    assert [{k: h[k] for k in keep} for h in without["humains"]] == [{k: h[k] for k in keep} for h in with_all["humains"]]
    assert plan_without["pannes"] == plan_all["pannes"]


def test_per_user_check_quota_is_bounded_and_monotone():
    """INV-D6 (exhaustive over every accepted budget): 1 <= per_user(b) <= 6 and per_user is non-decreasing."""
    values = [checks.per_user(b) for b in range(1, 10001)]
    assert all(1 <= v <= 6 for v in values)
    assert all(a <= b for a, b in zip(values, values[1:]))


@QUICK
@given(st.integers(1, 40), st.integers(1, 100), st.integers(1, 10000), st.integers(0, 10**6))
def test_check_assignment_is_balanced(pool_size, count, budget, seed):
    """INV-D7: each user gets min(quota, |pool|) distinct checks; checks are spread evenly (counts differ by <= 1),
    so every check is handed out as soon as count * quota >= |pool|; the share depends only on the seed."""
    pool = [{"id": f"c{i}", "scope": "safe"} for i in range(pool_size)]
    shares = checks.assign(seed, pool, count, budget)
    assert shares == checks.assign(seed, pool, count, budget)
    size = min(checks.per_user(budget), pool_size)
    assert len(shares) == count
    for share in shares:
        ids = [entry["id"] for entry in share]
        assert len(ids) == size == len(set(ids))
    handed = Counter(entry["id"] for share in shares for entry in share)
    totals = [handed.get(check["id"], 0) for check in pool]
    assert max(totals) - min(totals) <= 1
    if count * size >= pool_size:
        assert min(totals) >= 1


def test_shipped_fault_and_device_weights_are_positive():
    """Precondition of INV-D8: every weight in the shipped catalog is positive."""
    catalog = lire_catalogue()
    assert all(f["poids"] > 0 for f in catalog["pannes"])
    assert all(w > 0 for w in catalog["appareils"].values())


class FixedUniform:
    def __init__(self, fraction):
        self.fraction = fraction

    def uniform(self, low, high):
        return low + (high - low) * self.fraction


@QUICK
@given(st.lists(st.integers(1, 20), min_size=1, max_size=8), st.floats(0, 1, exclude_max=True))
def test_weighted_choice_follows_cumulative_weights(weights, fraction):
    """INV-D8: with positive weights, choisir_pondere returns the first option whose cumulative weight
    reaches the uniform draw, i.e. option i is chosen on an interval of length w_i."""
    options = list(range(len(weights)))
    chosen = choisir_pondere(FixedUniform(fraction), options, weights)
    threshold = sum(weights) * fraction
    cumulative = list(itertools.accumulate(weights))
    assert chosen == next(i for i, c in enumerate(cumulative) if threshold <= c)


# --------------------------------------------------------------------------------------------
# Bounds on durations, waits, budgets and viewports
# --------------------------------------------------------------------------------------------

UNITS = {"ms": 1, "s": 1000, "min": 60000, "h": 3600000, "j": 86400000, "d": 86400000}


@QUICK
@given(st.integers(0, 10**6), st.sampled_from(sorted(UNITS)))
def test_integer_durations_are_exact(amount, unit):
    """INV-B1: an integer amount converts exactly to milliseconds."""
    assert engine.duree_ms(f"{amount}{unit}") == amount * UNITS[unit]


@QUICK
@given(st.integers(0, 10**4), st.integers(0, 999))
@example(1, 5)
def test_decimal_seconds_agree_with_milliseconds(whole, thousandths):
    """INV-B2: 'X.YYYs' and the same amount written in ms convert to the same number of milliseconds."""
    text = f"{whole}.{thousandths:03d}"
    assert engine.duree_ms(text + "s") == engine.duree_ms(f"{int(Decimal(text) * 1000)}ms")


def test_duration_parser_only_raises_value_error():
    """INV-B3: duree_ms either returns an int or raises ValueError (the error callers report to the user)."""
    with pytest.raises(ValueError):
        engine.duree_ms("9" * 400 + "s")


@QUICK
@given(st.one_of(st.none(), st.booleans(), st.integers(-10, 4000), st.floats(allow_nan=True, allow_infinity=True),
                 st.text(max_size=6)))
def test_wait_budget_is_bounded(value):
    """INV-B4: lire_attente_max returns ATTENTE_MAX for None, a number in [1, ATTENTE_MAX_PLAFOND] otherwise,
    or raises ValueError (never accepts booleans, NaN or infinities)."""
    try:
        result = engine.lire_attente_max(value)
    except ValueError:
        return
    if value is None:
        assert result == engine.ATTENTE_MAX
    else:
        assert not isinstance(value, bool) and math.isfinite(result) and 1 <= result <= engine.ATTENTE_MAX_PLAFOND


def test_budget_presets_are_ordered_and_consistent():
    """INV-B5 (exhaustive): presets grow from low to high and max_user_actions = users * actions_per_user."""
    plans = [budgets.plan(level) for level in ("low", "medium", "high")]
    for plan in plans:
        assert plan["max_user_actions"] == plan["users"] * plan["actions_per_user"]
        assert 1 <= plan["max_parallel_users"] <= plan["users"]
    for key in ("users", "actions_per_user", "max_parallel_users", "max_user_actions"):
        assert [p[key] for p in plans] == sorted(p[key] for p in plans)


@QUICK
@given(st.lists(st.tuples(st.integers(0, 99999), st.integers(0, 99999)), max_size=10))
def test_viewports_are_bounded(sizes):
    """INV-B6: validated and parsed viewports are 1..8 (resp. 0..8) pairs within [100, 9999]."""
    text = ",".join(f"{w}x{h}" for w, h in sizes)
    for parser in (lambda: validate_viewports([list(s) for s in sizes]), lambda: parse_viewports(text)):
        try:
            result = parser()
        except ValueError:
            continue
        assert len(result) <= 8
        assert all(100 <= w <= 9999 and 100 <= h <= 9999 for w, h in validate_viewports([list(r) for r in result]))


def audit_session(folder, max_actions):
    inventory = checks.load()
    pages = {"pages": [{"url": f"http://localhost:3000/page-{i}", "kinds": [k["id"] for k in inventory["kinds"]] + ["text"],
                        "features": list(inventory["features"])} for i in range(2)]}
    session = Session(folder)
    session.create("deep")
    (folder / "fields.json").write_text(json.dumps(pages), encoding="utf-8")
    session.configure(capabilities=sorted(CAPABILITIES))
    session.refresh(True)
    session.start()
    session.configure(limits={"max_actions": max_actions})
    return session


@pytest.mark.parametrize("limit,attempts", [(1, 8), (5, 24), (12, 12)])
def test_concurrent_action_gate_never_exceeds_the_limit(tmp_path, limit, attempts):
    """INV-B7: concurrent gate(consume=True) calls admit exactly min(attempts, max_actions) actions."""
    session = audit_session(tmp_path, limit)
    barrier = threading.Barrier(8)

    def attempt(_):
        try:
            barrier.wait(timeout=5)
        except threading.BrokenBarrierError:
            pass
        return Session(tmp_path).gate(consume=True)

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(attempt, range(attempts)))
    assert sum(r is None for r in results) == min(limit, attempts)
    assert session.snapshot()["config"]["actions"] == min(limit, attempts)


def test_concurrent_task_claims_are_disjoint(tmp_path):
    """INV-U1: concurrent workers never receive the same audit task."""
    audit_session(tmp_path, 10000)

    def worker(index):
        got = []
        while True:
            tasks = Session(tmp_path).claim(f"w{index}", limit=3)["tasks"]
            if not tasks:
                return got
            got += [task["task_id"] for task in tasks]

    with ThreadPoolExecutor(6) as pool:
        claimed = [task for share in pool.map(worker, range(6)) for task in share]
    assert claimed and len(claimed) == len(set(claimed))


# --------------------------------------------------------------------------------------------
# Shared chaos admission (chaos.Ledger)
# --------------------------------------------------------------------------------------------

KINDS = ["slow", "offline", "server-down"]
OPERATIONS = st.lists(st.tuples(st.sampled_from(["claim", "release"]), st.integers(0, 3), st.sampled_from(KINDS),
                                st.sampled_from(["g1", "g2"]), st.floats(0, 5)), max_size=30)


@SLOW
@given(OPERATIONS, st.one_of(st.none(), st.integers(0, 3)), st.integers(0, 2), st.sampled_from([0, 2]))
def test_ledger_admission_respects_policy(tmp_path_factory, operations, max_active, group_max, min_interval):
    """INV-A1: after any sequence of claims and releases (with non-decreasing time), the live leases of a scope
    respect max_active, the per-group max_active and forbid_pairs, and two admissions of one group are at least
    min_interval apart."""
    policy = validate_policy({"max_active": max_active, "min_interval": min_interval, "forbid_pairs": [["slow", "offline"]],
                              "groups": [{"name": "g1", "max_active": group_max}]})
    ledger = Ledger(tmp_path_factory.mktemp("ledger") / "shared.sqlite3")
    now, live, admitted = 100.0, {}, {}
    for index, (op, owner, kind, group, step) in enumerate(operations):
        now += step
        if op == "claim":
            fault = f"f{index}"
            if ledger.claim("scope", f"o{owner}", fault, group, kind, policy, now=now) is None:
                live[(f"o{owner}", fault)] = (group, kind, now + 30)
                assert now - admitted.get(group, -math.inf) >= min_interval
                admitted[group] = now
        else:
            ledger.release("scope", f"o{owner}")
            live = {key: value for key, value in live.items() if key[0] != f"o{owner}"}
        live = {key: value for key, value in live.items() if value[2] > now}
        if max_active is not None:
            assert len(live) <= max_active
        assert sum(g == "g1" for g, _, _ in live.values()) <= group_max
        kinds = {k for _, k, _ in live.values()}
        assert not {"slow", "offline"} <= kinds


@pytest.mark.parametrize("max_active", [1, 3])
def test_concurrent_ledger_claims_respect_max_active(tmp_path, max_active):
    """INV-A2: concurrent claims from different owners on one SQLite ledger admit exactly max_active faults."""
    policy = validate_policy({"max_active": max_active})
    path = tmp_path / "shared.sqlite3"
    Ledger(path)
    barrier = threading.Barrier(12)

    def attempt(index):
        barrier.wait(timeout=10)
        return Ledger(path).claim("scope", f"owner{index}", f"fault{index}", "project", "slow", policy, now=1000.0)

    with ThreadPoolExecutor(12) as pool:
        results = list(pool.map(attempt, range(12)))
    assert sum(r is None for r in results) == max_active
    assert set(results) - {None} == {"shared-max-active"}


# --------------------------------------------------------------------------------------------
# Verdicts and aggregations
# --------------------------------------------------------------------------------------------

def expected_aggregate(statuses):
    observed = set(statuses) - {"skipped", "not-tested", "expected"}
    if not observed:
        return "not-tested"
    if "inconclusive" in observed or {"passed", "failed"} <= observed:
        return "inconclusive"
    if "attempted" in observed:
        return "attempted"
    (only,) = observed  # the remaining cases are exactly the singletons {passed} and {failed}
    return only


def test_aggregate_status_is_total_and_order_independent():
    """INV-V1 (exhaustive over every multiset of up to 3 results from the 7 accepted statuses, in every order):
    aggregate_status is a function of the set of statuses and never depends on set iteration order."""
    accepted = (*planning.STATUSES, "skipped", "expected")
    for size in range(4):
        for combo in itertools.combinations_with_replacement(accepted, size):
            expected = expected_aggregate(combo)
            assert expected in planning.STATUSES
            for order in set(itertools.permutations(combo)):
                assert planning.aggregate_status([{"status": s} for s in order]) == expected


@QUICK
@given(st.lists(st.tuples(st.sampled_from(["a", "b", "c", "d"]),
                          st.sampled_from([*planning.STATUSES, "skipped", "expected"])), max_size=12),
       st.lists(st.sampled_from(["ui", "api", None]), min_size=4, max_size=4))
def test_coverage_counts_add_up(results, themes):
    """INV-V2: coverage summary and every group row count each planned check exactly once."""
    plan = {"checks": [{"id": key, "expectation": "works", "theme": theme} for key, theme in zip("abcd", themes)]}
    data = {"results": [{"id": key, "status": status, "evidence": ["log.txt"]} for key, status in results]}
    report = planning.coverage(plan, data)
    summary = report["summary"]
    assert sum(summary[s] for s in planning.STATUSES) == summary["expected"] == 4
    for bucket in report["groups"].values():
        assert sum(row["expected"] for row in bucket.values()) == 4
        assert all(sum(row[s] for s in planning.STATUSES) == row["expected"] for row in bucket.values())


def test_value_verdict_is_exhaustively_consistent():
    """INV-V3 (exhaustive over every non-empty result list up to length 5; the CLI requires --times >= 1):
    'pass' iff all trials passed, 'fail' iff all failed, 'invalid' iff some trial had no assertion."""
    for size in range(1, 6):
        for combo in itertools.product([True, False, None], repeat=size):
            verdict = qa.series_verdict([{"ok": ok} for ok in combo])
            if None in combo:
                assert verdict == "invalid"
            elif all(combo):
                assert verdict == "pass"
            elif not any(combo):
                assert verdict == "fail"
            else:
                assert verdict == "intermittent"


def test_replay_verdict_is_exhaustively_consistent():
    """INV-V4 (exhaustive for fois <= 6): verdict_rejeu reports a reproduction only when every requested trial
    ran and broke, and a clean control only when every requested trial ran and none broke."""
    for fois in range(1, 7):
        for n in range(0, fois + 1):
            for casses in range(0, n + 1):
                treated = engine.verdict_rejeu(casses, n, fois, False)
                control = engine.verdict_rejeu(casses, n, fois, True)
                assert (treated == "reproduit") == (n == fois and casses == n)
                assert (treated == "non reproduit") == (n == fois and casses == 0)
                assert (control == "témoin propre") == (n == fois and casses == 0)


SERIES = st.fixed_dictionaries({"mode": st.sampled_from(["traitement", "temoin"]), "fois": st.integers(0, 6),
                                "demandes": st.integers(0, 6), "casses": st.integers(-1, 7)})


@QUICK
@given(SERIES)
def test_proof_series_cannot_both_pass_and_fail(series):
    """INV-V5: a complete series has at least 3 trials, so passes() and fails() are mutually exclusive."""
    for mode in ("traitement", "temoin"):
        assert not (passes(series, mode) and fails(series, mode))
        if complete(series, mode):
            assert 3 <= series["fois"] == series["demandes"] and 0 <= series["casses"] <= series["fois"]


@QUICK
@given(st.dictionaries(st.sampled_from(["observed/with_faults", "observed/without_faults", "reference/with_faults",
                                        "reference/without_faults", "extra/cell"]),
                       st.fixed_dictionaries({"demandes": st.integers(0, 4), "fois": st.integers(0, 4),
                                              "casses": st.integers(0, 4)})))
def test_matrix_summary_is_consistent_with_its_counts(cells):
    """INV-V6: trial counts satisfy failures <= valid <= requested, and the matrix status agrees with them."""
    summary = reproducibility.matrix_summary(cells)
    counts = [c for c in summary["counts"].values() if c is not None]
    for c in counts:
        assert 0 <= c["failures"] <= c["valid"] <= c["requested"] and c["invalid"] == c["requested"] - c["valid"]
    if summary["status"] == "all-pass":
        assert len(counts) == 4 and all(c["failures"] == 0 and c["valid"] == c["requested"] > 0 for c in counts)
    if summary["status"] in ("intermittent", "failures-observed"):
        assert len(counts) == 4 and any(c["failures"] for c in counts)


def series(mode, failed):
    return {"mode": mode, "fois": 3, "demandes": 3, "casses": failed}


FINDING = st.fixed_dictionaries({
    "gravite": st.sampled_from(["bloquant", "gênant", "mineur"]),
    "statut": st.sampled_from(["observé", "réparé", "non reproduit", "intermittent", "à trancher"]),
    "qualification": st.sampled_from(["defect", "suggestion", "product-decision", None]),
    "expected_basis": st.sampled_from(["spec", "", None]),
    "condition": st.sampled_from(["aucune", "slow"]),
    "preuves": st.fixed_dictionaries({}, optional={
        "avant": st.builds(series, st.just("traitement"), st.integers(0, 3)),
        "temoin": st.builds(series, st.just("temoin"), st.integers(0, 3)),
        "apres": st.builds(series, st.just("traitement"), st.integers(0, 3)),
        "demontee": st.builds(series, st.just("traitement"), st.integers(0, 3))}),
})
PROPERTY = st.fixed_dictionaries({"statut": st.sampled_from(["tenu", "cassé", "réparé", "non testé"]),
                                  "constat": st.sampled_from(["C1", "C2", "C3", "C4"])})
METRICS = st.fixed_dictionaries({"fault": st.one_of(st.none(), st.builds(lambda v: {"id": "faults", "value": v, "max": 15},
                                                                        st.floats(0, 15))),
                                 "missions": st.floats(0, 10), "console_errors": st.integers(0, 20),
                                 "has_actions": st.booleans()})


def score(findings, properties, metrics):
    data = {"constats": {"constats": [dict(f, id=f"C{i}") for i, f in enumerate(findings, 1)], "proprietes": properties}}
    return score_report(data, journal_metrics=metrics)


@QUICK
@given(st.lists(FINDING, max_size=4), st.lists(PROPERTY, max_size=4), METRICS)
def test_score_is_bounded_and_capped(findings, properties, metrics):
    """INV-V7: the note is None or an integer in [0, cap]; the level is None exactly when the note is."""
    result = score(findings, properties, metrics)
    note = result["note"]
    assert (note is None) == (result["level"] is None)
    if note is not None:
        assert 0 <= note <= result["cap"]["value"] <= 100


@QUICK
@given(st.lists(FINDING, max_size=4), FINDING, st.lists(PROPERTY, max_size=4), METRICS)
def test_adding_a_finding_never_raises_the_score(findings, extra, properties, metrics):
    """INV-V8: with the same journal and properties, one more finding never increases the note."""
    before = score(findings, properties, metrics)["note"]
    after = score([*findings, extra], properties, metrics)["note"]
    if before is not None and after is not None:
        assert after <= before


@QUICK
@given(st.lists(FINDING, max_size=4), st.lists(PROPERTY, max_size=4), METRICS)
@example([{"gravite": "mineur", "statut": "observé", "qualification": "defect", "expected_basis": "spec",
           "condition": "aucune", "preuves": {"avant": series("traitement", 3)}}],
         [{"statut": "non testé", "constat": "C1"}],
         {"fault": None, "missions": 10, "console_errors": 0, "has_actions": True})
def test_projected_fix_never_lowers_the_score(findings, properties, metrics):
    """INV-V9: fixing every proven finding (the after_fix projection) never lowers the note."""
    result = score(findings, properties, metrics)
    if "after_fix" in result and result["note"] is not None:
        assert result["after_fix"]["note"] >= result["note"]


# --------------------------------------------------------------------------------------------
# Identifiers
# --------------------------------------------------------------------------------------------

@QUICK
@given(st.text(max_size=80))
def test_identifier_validators_accept_only_portable_names(value):
    """INV-U2: accepted persona ids, audit names and project names use [A-Za-z0-9._-], at most 64 characters,
    start with an alphanumeric, and are never '.' or '..'."""
    for validator in (engine.validate_id, validate_name, campaigns.project_name):
        try:
            accepted = validator(value)
        except ValueError:
            continue
        assert accepted and len(accepted) <= 64 and accepted[0].isascii() and accepted[0].isalnum()
        assert all(c.isascii() and (c.isalnum() or c in "._-") for c in accepted)


def test_distinct_project_names_never_share_a_folder(tmp_path, monkeypatch):
    """INV-U3: two different project names never silently resolve to the same project folder: a name that only
    differs by case from an existing project is refused, and a trailing dot (dropped by Windows) is refused."""
    monkeypatch.setattr(engine, "FICHIER_ACTIF", tmp_path / "state" / "active.json")
    first = campaigns.project_dir("shop")
    with pytest.raises(ValueError, match="only by case"):
        campaigns.project_dir("Shop")
    with pytest.raises(ValueError):
        campaigns.project_name("shop.")
    assert campaigns.project_dir("shop") == first
    other = campaigns.project_dir("shop.v2")
    assert not other.samefile(first)


@QUICK
@given(st.text(max_size=40), st.text(max_size=40))
def test_fingerprint_filenames_are_injective_and_safe(a, b):
    """INV-U4: fingerprint_filename maps keys to [0-9a-f]{12} (only for keys already in that form) or 64 hex
    digits, so it is injective up to SHA-256 collisions and never contains a path separator."""
    fa, fb = campaigns.fingerprint_filename(a), campaigns.fingerprint_filename(b)
    for key, name in ((a, fa), (b, fb)):
        assert all(c in "0123456789abcdef" for c in name) and len(name) in (12, 64)
        assert (len(name) == 12) == (name == key)
    assert (fa == fb) == (a == b)


@QUICK
@given(st.text(max_size=120))
def test_slug_is_a_short_safe_filename(url):
    """INV-U5: slug() is non-empty, at most 60 characters of [A-Za-z0-9-]."""
    result = slug(url)
    assert 1 <= len(result) <= 60 and all(c.isascii() and (c.isalnum() or c == "-") for c in result)


@QUICK
@given(st.text(min_size=1, max_size=20), st.lists(st.from_regex(r"[a-z][a-z0-9]{0,6}", fullmatch=True), min_size=2,
                                                  max_size=6, unique=True))
def test_user_keys_are_distinct_per_user(session_key, ids):
    """INV-U6: per-user keys derived from one session key are 32 hex digits, deterministic and pairwise distinct."""
    keys = [engine.cle_humain(session_key, hid) for hid in ids]
    assert keys == [engine.cle_humain(session_key, hid) for hid in ids]
    assert len(set(keys)) == len(keys) and all(len(k) == 32 for k in keys)


@QUICK
@given(st.one_of(st.text(max_size=10), st.binary(max_size=4), st.integers(), st.none()), st.text(min_size=1, max_size=10))
def test_token_comparison_matches_only_equal_strings(candidate, expected):
    """INV-U7: jeton_egal(c, e) is true exactly when c is a str equal to e."""
    assert engine.jeton_egal(candidate, expected) == (isinstance(candidate, str) and candidate == expected)


@QUICK
@given(st.dictionaries(st.text(max_size=5), st.integers(), max_size=5))
def test_campaign_fingerprint_is_stable(finding):
    """INV-U8: a finding fingerprint is deterministic and, unless explicit, 12 lowercase hex digits."""
    finding = {"titre": " ".join(finding), "condition": "slow"}
    value = campaigns.fingerprint(finding)
    assert value == campaigns.fingerprint(dict(finding)) and len(value) == 12 and all(c in "0123456789abcdef" for c in value)


# --------------------------------------------------------------------------------------------
# Paths stay inside their folder
# --------------------------------------------------------------------------------------------

SEGMENTS = st.sampled_from(["..", ".", "a", "b", "uploads", "", "C:", "C:\\", "/", "\\", "/etc", "..\\..", "a/../..",
                            "~", "%2e%2e", "a:b", "nul", "x" * 5])
RELATIVE = st.lists(SEGMENTS, min_size=1, max_size=6).map("/".join) | st.lists(SEGMENTS, min_size=1, max_size=6).map("\\".join)


@QUICK
@given(RELATIVE)
def test_session_paths_never_escape_their_base(tmp_path_factory, relative):
    """INV-P1: sous_dossier, campaigns.inside and privacy._evidence_path either refuse a path or return one that
    resolves inside the base folder."""
    base = tmp_path_factory.mktemp("session").resolve()
    for resolve in (lambda: engine.sous_dossier(relative, base, "file"), lambda: campaigns.inside(base, relative),
                    lambda: privacy._evidence_path(base, relative)):
        try:
            result = resolve()
        except ValueError:
            continue
        if result is not None:
            assert Path(result).resolve().is_relative_to(base)


@QUICK
@given(st.lists(st.from_regex(r"[a-z0-9_-]{1,8}", fullmatch=True), min_size=1, max_size=4))
def test_plain_relative_paths_are_accepted(parts):
    """INV-P2 (completeness): a relative path made of ordinary names is always accepted."""
    base = Path.cwd().resolve()
    relative = "/".join(parts)
    assert engine.sous_dossier(relative, base, "file") == (base / relative).resolve()


@QUICK
@given(st.text(alphabet=st.characters(blacklist_characters="\x00"), max_size=200))
@example("../../etc/passwd")
@example("..\\..\\Windows\\win.ini")
@example("C:\\Windows\\x.dll")
@example(" .. ")
def test_download_names_are_single_components(name):
    """INV-P3: nom_de_fichier_sur returns 1..150 characters, without '/' or '\\', never '.' or '..', so joining it
    to a folder names a direct child of that folder."""
    result = engine.nom_de_fichier_sur(name)
    assert 1 <= len(result) <= 150 and "/" not in result and "\\" not in result and result not in (".", "..")
    folder = Path("downloads").resolve()
    assert (folder / result).parent == folder


# --------------------------------------------------------------------------------------------
# Authorized origins and the read-only browser guard (integrations.py, engine.adresse_http)
# --------------------------------------------------------------------------------------------

HOSTS = st.sampled_from(["localhost", "LOCALHOST", "127.0.0.1", "127.5.6.7", "[::1]", "example.com", "Example.COM",
                         "10.0.0.1", "[2001:db8::1]", "localhost.", "evil.com"])
URLS = st.builds(lambda scheme, host, port, path: f"{scheme}://{host}{port}{path}",
                 st.sampled_from(["http", "https", "ftp", "file", "javascript"]), HOSTS,
                 st.sampled_from(["", ":80", ":443", ":8080", ":1", ":65535"]),
                 st.sampled_from(["", "/", "/a?b=1", "#x", "/@evil.com"]))


@QUICK
@given(URLS, st.lists(URLS, max_size=3))
def test_allowed_origin_requires_loopback_or_explicit_permission(url, allow):
    """INV-O1: allowed_origin accepts a URL only when its host is loopback (or 'localhost') or its origin is in
    the explicit allow list; origin() is idempotent and treats an explicit default port like no port."""
    try:
        target = integrations.allowed_origin(url, [a for a in allow if a.split(":")[0] in ("http", "https")])
    except ValueError:
        return
    assert integrations.origin(target) == target
    from urllib.parse import urlsplit
    import ipaddress
    host = urlsplit(url).hostname
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    allowed = set()
    for item in allow:
        try:
            allowed.add(integrations.origin(item))
        except ValueError:
            pass
    assert loopback or target in allowed


def test_origin_keeps_the_explicit_port():
    """INV-O2: two URLs with different explicit ports never share an origin."""
    assert integrations.origin("http://example.com:0/") != integrations.origin("http://example.com:80/")


class FakeResponse:
    def __init__(self, status):
        self.status, self.disposed = status, False

    async def dispose(self):
        self.disposed = True


class FakeRoute:
    def __init__(self, method, url, status, fetch_error):
        from types import SimpleNamespace
        self.request = SimpleNamespace(method=method, url=url)
        self.status, self.fetch_error = status, fetch_error
        self.fetched = self.fulfilled = self.aborted = None
        self.response = None

    async def fetch(self, **options):
        assert options["max_redirects"] == 0
        self.fetched = True
        if self.fetch_error:
            raise RuntimeError("network down\nsecond line")
        self.response = FakeResponse(self.status)
        return self.response

    async def fulfill(self, response):
        self.fulfilled = response

    async def abort(self):
        self.aborted = True


@QUICK
@given(st.sampled_from(["GET", "HEAD", "POST", "PUT", "DELETE", "get"]), URLS,
       st.lists(st.sampled_from(["http://localhost:80", "https://example.com:443", "http://127.0.0.1:8080"]), max_size=3),
       st.sampled_from([200, 204, 301, 302, 303, 304, 307, 308, 404, 500]), st.booleans())
def test_read_only_guard_fulfills_only_authorized_non_redirect_reads(method, url, permitted, status, fetch_error):
    """INV-O3: fulfill_read_only fulfills a request exactly when it is a GET/HEAD to a permitted origin whose
    response is not a redirect; otherwise it aborts it and returns a reason. Every fetched response is disposed."""
    route = FakeRoute(method, url, status, fetch_error)
    reason = asyncio.run(integrations.fulfill_read_only(route, set(permitted)))
    try:
        authorized = method in ("GET", "HEAD") and integrations.origin(url) in permitted
    except ValueError:
        authorized = False
    should_fulfill = authorized and not fetch_error and status not in (301, 302, 303, 307, 308)
    assert (reason is None) == should_fulfill == bool(route.fulfilled)
    assert bool(route.aborted) == (not should_fulfill)
    assert bool(route.fetched) == authorized
    if route.response is not None:
        assert route.response.disposed


@QUICK
@given(st.sampled_from(["http://app.test", "http://localhost:3000", "https://app.test:8443/base/"]),
       st.sampled_from(["/x", "x", "//evil.com/", "http://evil.com", "https://app.test", "http://app.test@evil.com",
                        "/\\evil.com", "\\\\evil.com", "javascript:alert(1)", "http:evil.com", "?q=1", "#f",
                        "http://localhost:3000/a", "HTTP://LOCALHOST:3000/", " http://evil.com", "\thttp://evil.com"]))
def test_same_origin_navigation_stays_on_the_application(base, url):
    """INV-O4: adresse_http(..., meme_origine=True) only returns http(s) URLs whose scheme and authority equal
    the application's."""
    from urllib.parse import urlsplit
    engine.charger_moteur()
    try:
        result = engine.adresse_http(url, base, meme_origine=True)
    except ValueError:
        return
    left, right = urlsplit(result), urlsplit(base)
    assert (left.scheme, left.netloc) == (right.scheme, right.netloc)


# --------------------------------------------------------------------------------------------
# JSON round trips and canonical forms
# --------------------------------------------------------------------------------------------

JSON = st.recursive(st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False, allow_infinity=False)
                    | st.text(max_size=10),
                    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=6), inner, max_size=4),
                    max_leaves=15)


@QUICK
@given(JSON)
def test_private_json_round_trip(tmp_path_factory, value):
    """INV-J1: read_json(write_json(v)) == v for every finite JSON value (strings, numbers, nesting, Unicode)."""
    path = tmp_path_factory.mktemp("state") / "value.json"
    write_json(path, value)
    assert read_json(path) == value
    assert not [p for p in path.parent.iterdir() if p.name.startswith(".private-")]


@pytest.mark.parametrize("value", [math.nan, math.inf, [-math.inf]])
def test_private_json_refuses_non_finite_numbers(tmp_path, value):
    """INV-J2: write_json refuses NaN and infinities (not JSON) and leaves no file behind."""
    with pytest.raises(ValueError):
        write_json(tmp_path / "value.json", value)
    assert list(tmp_path.iterdir()) == []


@QUICK
@given(st.dictionaries(st.text(max_size=5), JSON, max_size=6))
def test_fingerprint_ignores_key_order(value):
    """INV-J3: reproducibility.fingerprint is invariant under dictionary key order."""
    reordered = dict(reversed(list(value.items())))
    assert reproducibility.fingerprint(value) == reproducibility.fingerprint(reordered)


STEP = st.one_of(
    st.fixed_dictionaries({"action": st.just("goto"), "args": st.fixed_dictionaries({"url": st.just("/a")})}),
    st.fixed_dictionaries({"action": st.sampled_from(["click", "cliquer", "hover"]),
                           "target": st.fixed_dictionaries({"name": st.just("Save"), "role": st.just("button")})}),
    st.fixed_dictionaries({"action": st.sampled_from(["type", "saisir"]), "args": st.fixed_dictionaries({"text": st.text(max_size=5)}),
                           "target": st.fixed_dictionaries({"text": st.just("Name")})}),
    st.fixed_dictionaries({"action": st.sampled_from(["wait", "reload", "back"])}),
)
SCENARIO = st.fixed_dictionaries(
    {"url": st.just("http://localhost:3000/"), "steps": st.lists(STEP, max_size=4)},
    optional={"faults": st.lists(st.fixed_dictionaries({"type": st.sampled_from(["slow", "lenteur", "offline"]),
                                                        "start_action": st.integers(0, 3)}), max_size=2),
              "expect": st.fixed_dictionaries({"text": st.just("Saved")}),
              "device": st.just("mobile"), "start": st.just("/home")})


@QUICK
@given(SCENARIO)
def test_scenario_normalization_is_idempotent_and_pure(scenario):
    """INV-J4: normalize_scenario never mutates its input, normalizing twice equals normalizing once, and the
    result survives a JSON round trip unchanged."""
    original = json.loads(json.dumps(scenario))
    once = schema.normalize_scenario(scenario)
    assert scenario == original
    assert schema.normalize_scenario(once) == once
    assert json.loads(json.dumps(once)) == once


# --------------------------------------------------------------------------------------------
# Privacy of exported evidence (privacy.sanitize)
# --------------------------------------------------------------------------------------------

SECRET_VALUE = st.from_regex(r"[A-Za-z0-9]{12,24}", fullmatch=True)


@QUICK
@given(SECRET_VALUE, st.sampled_from(["token", "password", "access_token", "api_key", "session", "email", "code"]),
       st.sampled_from(["{}={}", "https://app.test/cb?x=1&{}={}", "POST body: a=1&{}={}&b=2"]))
def test_credential_parameters_are_redacted(secret, name, template):
    """INV-S1: a credential-named parameter value never survives sanitize, nor a bearer/basic credential,
    nor a value stored under a secret-named key."""
    for text in (template.format(name, secret), f"Authorization: Bearer {secret}", f"Bearer {secret}"):
        assert secret not in json.dumps(privacy.sanitize({"note": text}))
    assert secret not in json.dumps(privacy.sanitize({"password": secret, "nested": [{"apiKey": secret}]}))


@QUICK
@given(st.from_regex(r"[A-Z][a-z]{3,10}( [A-Z][a-z]{3,10})?", fullmatch=True), st.text(max_size=20))
def test_private_literals_are_removed_from_values(literal, noise):
    """INV-S2: a private literal (for example a tester's name) never survives in sanitized string values."""
    assume("[redacted]".find(literal) < 0 and literal not in "[email]")
    value = {"title": f"{noise}{literal}{noise}", "items": [literal, {"x": literal}]}
    assert literal not in json.dumps(privacy.sanitize(value, [literal]), ensure_ascii=False)


@QUICK
@example(["Alice Martin"])
@given(st.lists(st.from_regex(r"[A-Z][a-z]{3,8} [A-Z][a-z]{3,8}", fullmatch=True), min_size=1, max_size=6, unique=True))
def test_private_literals_are_removed_from_keys(names):
    """INV-S3: colliding redactions do not leak names or lose per-user counts."""
    keys = names + [f"user{i}@example.org" for i in range(len(names))]
    counts = dict(zip(keys, range(len(keys))))
    public = privacy.sanitize({"per_user": counts}, names)["per_user"]
    assert list(public.values()) == list(counts.values())
    assert all(key not in json.dumps(public) for key in keys)
    assert list(public) == [base + (f"#{i+1}" if i else "") for base in ("[redacted]", "[email]")
                            for i in range(len(names))]


@QUICK
@example("password", "hunter2secret", False)
@given(st.sampled_from(["password", "api_key", "TOKEN", "clientSecret", "jeton"]),
       st.from_regex(r"private-[a-zA-Z0-9._-]{1,24}", fullmatch=True), st.booleans())
def test_secret_fields_in_serialized_json_are_redacted(key, secret, compact):
    """INV-S4: raw, serialized and once-escaped fields keep the same public siblings."""
    value = {"page": 2, key: secret}
    expected = {"page": 2, key: "[redacted]"}
    text = json.dumps(value, separators=(",", ":") if compact else None)
    assert privacy.sanitize(value) == expected
    assert json.loads(privacy.sanitize(text)) == expected
    assert json.loads(json.loads(privacy.sanitize(json.dumps(text)))) == expected


@QUICK
@example("token", "abc123", "?", "")
@given(st.sampled_from(["token", "session_id", "pwd", "sig", "access_token"]),
       st.from_regex(r"[a-zA-Z0-9._-]{1,24}", fullmatch=True), st.sampled_from(["?", "?n=1&", "?n=1;"]),
       st.sampled_from(["", ")", "]", "&page=3", ";lang=fr"]))
def test_sanitize_is_idempotent(key, value, prefix, suffix):
    """INV-S5: repeat exports preserve redaction markers and URL punctuation."""
    start = f"https://app.test/{prefix}{key}="
    once = privacy.sanitize(start + value + suffix)
    assert once == start + "[redacted]" + suffix
    assert privacy.sanitize(once) == once
