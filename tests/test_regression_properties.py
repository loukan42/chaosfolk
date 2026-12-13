"""Property tests for bugs fixed in earlier releases.

Each test names the fix it protects (CHANGELOG entry, commit or issue). The
properties hold for every generated input, so a variant of the original bug
fails here even when the example-based regression test still passes.
"""
from contextlib import contextmanager
import copy
import json
import math
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import string
import sys
import tempfile
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlsplit

from hypothesis import HealthCheck, assume, given, settings, strategies as st
import pytest

from chaosfolk import campaigns, chaos, chaos_jobs, engine, install, mcp_server, privacy, regression, reporting, scoring, user
from chaosfolk.cli import DIRECT_COMMANDS, EXTENSIONS
from chaosfolk.fault_index import FaultIndex

# Windows runners are slow and file-system calls vary widely: no per-example deadline.
FAST = settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
SLOW = settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])

ALNUM = string.ascii_letters + string.digits
# A recognizable secret: never a substring of the fixed text around it.
secrets_ = st.text(alphabet=ALNUM, min_size=6, max_size=20).map(lambda value: "Zq9" + value)
hosts = st.from_regex(r"[a-z]{1,10}(\.[a-z]{2,6}){1,2}", fullmatch=True)


@contextmanager
def temporary_folder():
    # Hypothesis reruns the body; a pytest tmp_path would be shared by every example.
    with tempfile.TemporaryDirectory(prefix="chaosfolk-prop-") as folder:
        yield Path(folder)


# --------------------------------------------------------------------------
# privacy.sanitize: 0.8.0 "Redact credentials in any URL scheme ... without
# swallowing the closing quote or bracket" and the security review (#24):
# "the sanitized export also redacts JWTs, basic credentials and cookie or
# authorization header text".
# --------------------------------------------------------------------------

@FAST
@given(scheme=st.sampled_from(["https", "http", "wss", "ws", "postgres", "postgresql", "redis", "rediss", "amqp",
                               "mongodb+srv", "ftp", "sftp", "s3", "git+ssh"]),
       username=st.text(alphabet=ALNUM, min_size=1, max_size=10), secret=secrets_, host=hosts,
       before=st.sampled_from(["", "see ", "url=", '"', "(", "DSN: "]))
def test_url_credentials_are_redacted_in_every_scheme(scheme, username, secret, host, before):
    text = f"{before}{scheme}://{username}:{secret}@{host}/path"
    out = privacy.sanitize(text)
    assert secret not in out
    assert f"{scheme}://[redacted]@{host}/path" in out


CLOSERS = [('"', '"'), ("'", "'"), ("(", ")"), ("[", "]"), ("<", ">"), ("{", "}")]


@FAST
@given(name=st.sampled_from(["token", "access_token", "password", "secret", "api_key"]), value=secrets_,
       pair=st.sampled_from(CLOSERS), host=hosts)
def test_redacted_url_values_keep_their_closing_delimiter(name, value, pair, host):
    opening, closing = pair
    text = f"link {opening}https://{host}/cb?{name}={value}{closing} after"
    out = privacy.sanitize(text)
    assert value not in out
    assert out.endswith(f"{closing} after")
    assert out.replace("[redacted]", "").count(closing) == text.count(closing)


credential_names = st.sampled_from(["sig", "signature", "X-Amz-Signature", "X-Amz-Credential", "otp", "SAMLResponse",
                                    "client_secret", "id_token", "refresh_token", "code", "sid", "session_id", "pwd",
                                    "password", "token"])


@FAST
@given(name=credential_names, upper=st.booleans(), value=secrets_, host=hosts,
       position=st.sampled_from(["query", "after-parameter", "fragment", "form-body", "text"]))
def test_credential_parameters_are_redacted_wherever_they_appear(name, upper, value, host, position):
    name = name.upper() if upper else name
    prefix = {"query": f"https://{host}/cb?", "after-parameter": f"https://{host}/cb?x=1&",
              "fragment": f"https://{host}/cb#x=1&", "form-body": "", "text": "body: "}[position]
    out = privacy.sanitize(f"{prefix}{name}={value}")
    assert value not in out
    assert f"{name}=[redacted]" in out


@FAST
@given(name=credential_names, value=secrets_, host=hosts,
       prefix=st.sampled_from(["https://{host}/cb?x=1;", "https://{host}/cb;x=1;", "x=1;", "theme=dark;"]))
def test_credential_parameters_after_a_semicolon_are_redacted(name, value, host, prefix):
    out = privacy.sanitize(f"{prefix.format(host=host)}{name}={value}")
    assert value not in out


b64url = st.text(alphabet=ALNUM + "_-", min_size=8, max_size=40)


@FAST
@given(header=st.sampled_from(["Cookie", "Set-Cookie", "Authorization", "Proxy-Authorization", "X-Api-Key",
                               "X-Auth-Token"]),
       case=st.sampled_from([str, str.lower, str.upper]), value=secrets_,
       tail=st.sampled_from(["", "; Path=/", " extra words"]))
def test_credential_header_lines_are_redacted(header, case, value, tail):
    out = privacy.sanitize(f"request headers\n{case(header)}: {value}{tail}\nAccept: */*")
    assert value not in out
    assert out.endswith("\nAccept: */*")


@FAST
@given(payload=b64url, signature=b64url, basic=st.text(alphabet=ALNUM + "+/", min_size=8, max_size=40),
       around=st.sampled_from([("", ""), ("jwt ", " end"), ('{"id":"', '"}')]))
def test_bare_jwts_and_basic_credentials_are_redacted(payload, signature, basic, around):
    jwt = f"eyJ{payload}.{signature}.{signature[:5]}"
    basic = "Zq9" + basic
    out = privacy.sanitize(f"{around[0]}{jwt}{around[1]} / Basic {basic}")
    assert jwt not in out and payload not in out
    assert basic not in out


# --------------------------------------------------------------------------
# engine.lire_journal: 0.8.0 "Preserve Unicode line separators inside JSONL
# event text when reading saved evidence."
# --------------------------------------------------------------------------

SEPARATORS = "  \x85\x1c\x1d\x1e\x0b\x0c"


@FAST
@given(messages=st.lists(
    st.tuples(st.text(max_size=20), st.sampled_from(SEPARATORS), st.text(max_size=20)).map("".join),
    min_size=1, max_size=5))
def test_journal_reading_keeps_unicode_line_separators_inside_events(messages):
    with temporary_folder() as folder:
        with (folder / "journal.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
            for index, message in enumerate(messages):
                stream.write(json.dumps({"type": "anomalie", "h": "h01", "n": index, "message": message},
                                        ensure_ascii=False) + "\n")
        events = engine.lire_journal(folder)
    assert [event["message"] for event in events] == messages


# --------------------------------------------------------------------------
# fault_index: 0.8.0 "Score fault windows from the disk index when a journey
# carries integer timestamps beyond SQLite's range".
# --------------------------------------------------------------------------

stamps = st.one_of(st.integers(0, 200_000), st.integers(2**63 - 50, 2**63 + 50), st.integers(2**64, 2**70))
actions = st.fixed_dictionaries({
    "action": st.sampled_from(["click", "type", "flag", "giveup", "done", "look", "think"]),
    "resultat": st.sampled_from(["ok", "ko", None]),
    "gravite": st.sampled_from(["blocking", "minor", None]),
})


@st.composite
def journeys(draw, fault_stamps, action_stamps=stamps):
    by_user = {}
    for person in draw(st.lists(st.sampled_from(["h01", "h02", "h03"]), min_size=1, max_size=3, unique=True)):
        times = sorted(draw(st.lists(action_stamps, min_size=1, max_size=12)))
        by_user[person] = [dict(draw(actions), t=t, h=person) for t in times]
    faults = draw(st.lists(st.tuples(st.sampled_from(sorted(by_user)), fault_stamps,
                                     st.one_of(st.none(), st.integers(0, 100_000))), min_size=1, max_size=6))
    return by_user, [(person, start, None if span is None else start + span) for person, start, span in faults]


def blocking(value):
    return value == "blocking"


def judge(storage, by_user, faults):
    with FaultIndex(storage, blocking) as index:
        return [index.outcome(person, by_user, start, end) for person, start, end in faults]


@SLOW
@given(case=journeys(st.integers(0, 200_000)))
def test_disk_fault_index_matches_memory_with_out_of_range_action_stamps(case):
    by_user, faults = case
    assert judge("disk", by_user, faults) == judge("memory", by_user, faults)


# Journeys read back from the report database always have stamps inside SQLite's integer range; only the
# fault window bounds can fall outside it. Against such stamps the disk index must answer exactly.
in_range_stamps = st.one_of(st.integers(0, 200_000), st.integers(2**63 - 50, 2**63 - 1), st.integers(-2**63, -2**63 + 50))


@SLOW
@given(case=journeys(st.one_of(st.integers(2**63 - 40_000, 2**64), st.integers(-2**64, -2**63)), in_range_stamps))
def test_disk_fault_index_accepts_out_of_range_fault_stamps(case):
    by_user, faults = case
    assert judge("disk", by_user, faults) == judge("memory", by_user, faults)


# --------------------------------------------------------------------------
# campaigns.merge_map: 0.8.0 "count a session's map contribution once" and
# "tolerate a map aggregate missing a recorded route".
# --------------------------------------------------------------------------

route_names = st.sampled_from(["/", "/orders", "/orders/:id", "/cart", "/login"])


@st.composite
def map_parts(draw):
    routes = {}
    for name in draw(st.lists(route_names, max_size=5, unique=True)):
        visits = draw(st.integers(0, 20))
        routes[name] = {"visits": visits, "failures": draw(st.integers(0, visits))}
    edges = {}
    for start, end in draw(st.lists(st.tuples(route_names, route_names), max_size=4, unique=True)):
        edges[f"{start} -> {end}"] = {"from": start, "to": end, "count": draw(st.integers(0, 9)),
                                     "via": draw(st.lists(st.sampled_from(["click", "goto", "back"]), max_size=2))}
    return {"routes": routes, "edges": edges, "discovered": draw(st.lists(route_names, max_size=3))}


def empty_map():
    return {"routes": {}, "edges": {}, "discovered": []}


def counters(total):
    return ({name: (node["visits"], node["failures"], node["campaigns"]) for name, node in total["routes"].items()},
            {key: edge["count"] for key, edge in total["edges"].items()})


@FAST
@given(history=st.lists(st.tuples(st.sampled_from(["c1", "c2", "c3"]), map_parts()), max_size=6), part=map_parts(),
       campaign=st.sampled_from(["c1", "c2", "c3"]))
def test_recording_the_same_session_map_twice_counts_it_once(history, part, campaign):
    total = empty_map()
    for name, earlier in history:
        total = campaigns.merge_map(total, copy.deepcopy(earlier), name)
    once = campaigns.merge_map(copy.deepcopy(total), copy.deepcopy(part), campaign)
    twice = campaigns.merge_map(copy.deepcopy(once), copy.deepcopy(part), campaign)
    assert counters(twice) == counters(once)


@FAST
@given(history=st.lists(st.tuples(st.sampled_from(["c1", "c2", "c3"]), map_parts()), min_size=1, max_size=8))
def test_map_totals_equal_the_latest_contribution_of_each_campaign(history):
    total, latest = empty_map(), {}
    for name, part in history:
        total = campaigns.merge_map(total, copy.deepcopy(part), name)
        latest[name] = part
    for route, (visits, failures, seen) in counters(total)[0].items():
        assert visits == sum(p["routes"].get(route, {}).get("visits", 0) for p in latest.values())
        assert failures == sum(p["routes"].get(route, {}).get("failures", 0) for p in latest.values())
        assert seen == sum(bool(p["routes"].get(route, {}).get("visits")) for p in latest.values())


@FAST
@given(first=map_parts(), second=map_parts(), lost=route_names)
def test_merge_tolerates_an_aggregate_that_lost_a_recorded_route(first, second, lost):
    total = campaigns.merge_map(empty_map(), copy.deepcopy(first), "c1")
    total["routes"].pop(lost, None)
    campaigns.merge_map(total, copy.deepcopy(second), "c1")


# --------------------------------------------------------------------------
# campaigns: 0.8.0 "prevent explicit fingerprints from escaping output
# folders" and #24 "campaign evidence paths stay inside the session".
# --------------------------------------------------------------------------

path_texts = st.one_of(
    st.text(max_size=40),
    st.lists(st.sampled_from(["..", ".", "a", "b.json", "/", "\\", "C:", "~", "%2e%2e"]), max_size=8).map("/".join),
)


@FAST
@given(key=path_texts)
def test_explicit_fingerprints_name_one_file_inside_the_scenario_folder(key):
    assume(key)
    name = campaigns.fingerprint_filename(key)
    assert re.fullmatch(r"[a-f0-9]{12}|[a-f0-9]{64}", name)
    for flavour in (PurePosixPath, PureWindowsPath):
        root = flavour("project") / "scenarios"
        assert (root / f"{name}.json").parent == root


@FAST
@given(steps=st.lists(st.sampled_from(["..", ".", "session", "sub", "x"]), min_size=1, max_size=6),
       absolute=st.booleans())
def test_proof_summaries_never_read_outside_the_session(steps, absolute):
    with temporary_folder() as root:
        session = root / "session"
        (session / "sub").mkdir(parents=True)
        proof = {"nom": "outside", "mode": "traitement", "fois": 3, "demandes": 3, "casses": 3}
        (root / "proof.json").write_text(json.dumps(proof), encoding="utf-8")
        (session / "proof.json").write_text(json.dumps(dict(proof, nom="inside")), encoding="utf-8")
        relative = "/".join([*steps, "proof.json"])
        path = str(root / "proof.json") if absolute else relative
        expected_inside = not absolute and (session / relative).resolve().is_relative_to(session.resolve())
        summary = campaigns.proof_summary(session, path)
    if expected_inside:
        assert summary is None or summary["nom"] == "inside"
    else:
        assert summary is None


# --------------------------------------------------------------------------
# mcp_server: 0.8.0 "Reject malformed MCP tool names without stopping the server."
# --------------------------------------------------------------------------

json_values = st.recursive(st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=8),
                           lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=6), inner,
                                                                                       max_size=3),
                           max_leaves=8)


@FAST
@given(name=json_values, arguments=json_values, method=st.sampled_from(["tools/call", "tools/list", "ping", "other"]))
def test_mcp_server_answers_every_tool_call_without_raising(name, arguments, method):
    with temporary_folder() as folder:
        server = mcp_server.Server(folder)
        assert "result" in server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        response = server.handle({"jsonrpc": "2.0", "id": 2, "method": method,
                                  "params": {"name": name, "arguments": arguments}})
    assert response["id"] == 2 and ("result" in response) != ("error" in response)
    json.dumps(response)


# --------------------------------------------------------------------------
# install.is_chaosfolk: 0.8.0 "Identify installed skills by their exact
# frontmatter name".
# --------------------------------------------------------------------------

@FAST
@given(other=st.from_regex(r"[a-z0-9][a-z0-9_-]{0,20}", fullmatch=True),
       quote=st.sampled_from(["", '"', "'"]), mention=st.booleans())
def test_only_the_exact_frontmatter_name_identifies_the_installed_skill(other, quote, mention):
    with temporary_folder() as folder:
        def identified(frontmatter_name, body):
            (folder / "SKILL.md").write_text(f"---\nname: {quote}{frontmatter_name}{quote}\ndescription: x\n---\n{body}",
                                             encoding="utf-8")
            return install.is_chaosfolk(folder)

        body = f"name: {install.SKILL_NAME}\n" if mention else "Body.\n"
        assert identified(install.SKILL_NAME, body)
        for name in (install.SKILL_NAME + "-" + other, install.SKILL_NAME + other, other + install.SKILL_NAME):
            if name != install.SKILL_NAME:
                assert not identified(name, body)


# --------------------------------------------------------------------------
# regression.portable_scenario: 0.8.0 "Refuse portable exports containing
# recognized authentication URLs or sensitive controls, including French
# password labels and OTP autocomplete metadata."
# --------------------------------------------------------------------------

def scenario(url, steps=()):
    return {"url": url, "etapes": list(steps), "attendu": []}


@FAST
@given(host=hosts, name=st.sampled_from(["access_token", "id_token", "code", "state_token", "otp", "sig",
                                         "SAMLResponse", "pwd", "jeton", "session_id"]),
       where=st.sampled_from(["query", "fragment", "hash-router"]), value=secrets_, field=st.sampled_from(["url", "depart"]))
def test_portable_export_refuses_authentication_data_anywhere_in_an_address(host, name, where, value, field):
    parameter = f"{name}={value}"
    address = {"query": f"https://{host}/cb?{parameter}", "fragment": f"https://{host}/cb#{parameter}",
               "hash-router": f"https://{host}/#/callback?{parameter}"}[where]
    sc = scenario(f"https://{host}/")
    sc[field] = address
    with pytest.raises(ValueError, match="authentication"):
        regression.portable_scenario(sc)


@FAST
@given(label=st.sampled_from(["Mot de passe", "mot_de_passe", "MOT-DE-PASSE", "Jeton", "pwd", "Password",
                              "api key", None]),
       key=st.sampled_from(["nom", "placeholder", "testid", "css"]), text=st.text(max_size=10))
def test_portable_export_refuses_typing_into_credential_inputs(label, key, text):
    target = {"sensitive": True} if label is None else {key: label}
    step = {"action": "type", "args": {"texte": text}, "cible": target}
    with pytest.raises(ValueError, match="credential"):
        regression.portable_scenario(scenario("https://app.test/", [step]))


# --------------------------------------------------------------------------
# scoring: 0.8.0 "Keep incomplete audit scores provisional and leave the
# numerical score empty until a check has a result", and "distinguish 1/5
# from 5/5 without treating execution errors as successful trials".
# --------------------------------------------------------------------------

findings = st.lists(st.fixed_dictionaries({"titre": st.text(max_size=10),
                                           "gravite": st.sampled_from(["bloquant", "gênant", "mineur"])}), max_size=3)


@FAST
@given(found=findings, completion=st.one_of(st.none(), st.sampled_from(["running", "stopped", "partial", "complete"])),
       tested=st.one_of(st.none(), st.just(0), st.just([]), st.integers(1, 9)),
       done=st.booleans())
def test_incomplete_or_untested_audits_stay_provisional_and_unscored(found, completion, tested, done):
    journal = [{"type": "action", "h": "h01", "n": 1, "t": 1, "action": "done" if done else "click", "resultat": "ok"}]
    data = {"constats": {"constats": found}, "journal": journal,
            "audit_session": {"completion": completion, "tested": tested}}
    score = scoring.score_report(data)
    if completion != "complete":
        assert score["provisional"] is True
    if not tested:
        assert score["note"] is None and score["pillars"] == []


trial = st.fixed_dictionaries({"ok": st.one_of(st.booleans(), st.none(), st.just("error"), st.just(0))},
                              optional={"divergence": st.one_of(st.none(), st.booleans(), st.text(max_size=5))})


@FAST
@given(trials=st.lists(trial, min_size=3, max_size=8), mode=st.sampled_from(["traitement", "temoin"]))
def test_replay_trials_with_execution_errors_never_count_as_complete(trials, mode):
    failed = sum(t["ok"] is False for t in trials)
    series = {"mode": mode, "fois": len(trials), "demandes": len(trials), "casses": failed, "essais": trials}
    valid = all(type(t["ok"]) is bool and not t.get("divergence") for t in trials)
    assert scoring.complete(series, mode) == valid
    if scoring.passes(series, mode):
        assert all(t["ok"] is True for t in trials)


# --------------------------------------------------------------------------
# chaos_jobs: #24 "`chaos schedule add` always registers the job disabled",
# and 0.8.0 "prevent an old attempt from releasing the lease of a newer one".
# --------------------------------------------------------------------------

@FAST
@given(name=st.from_regex(r"[a-z][a-z0-9-]{0,15}", fullmatch=True), enabled=st.booleans(),
       max_runs=st.integers(1, 10000), interval=st.integers(60, 86400))
def test_scheduled_jobs_are_always_registered_disabled(name, enabled, max_runs, interval):
    with temporary_folder() as folder:
        job = chaos_jobs.validate_job({"name": name, "argv": [sys.executable, "-c", "pass"], "enabled": enabled,
                                       "max_runs": max_runs, "interval": interval, "environment": "test"}, folder)
    assert job["enabled"] is False


@SLOW
@given(codes=st.lists(st.integers(0, 125), min_size=2, max_size=4))
def test_an_expired_attempt_never_overwrites_the_newer_attempt_result(codes):
    """Each attempt outlives its lease; a newer one starts before the older one finishes."""
    job = {"id": "job-id", "name": "nightly", "argv": ["unused"], "cwd": ".", "interval": 60, "timeout": 1,
           "max_runs": 100, "enabled": True, "window": None, "environment": "test"}
    finished = []

    def run_job(job, run_number):
        if run_number < len(codes):
            # The lease (timeout + 30 s) and the interval have both expired.
            chaos_jobs.run_due(now=1000 + 100 * run_number)
        finished.append(run_number)
        return codes[run_number - 1]

    with temporary_folder() as folder, \
            mock.patch.object(engine, "FICHIER_ACTIF", folder / "active.json"), \
            mock.patch.object(chaos_jobs, "run_job", run_job), \
            mock.patch.object(chaos_jobs, "asyncio", SimpleNamespace(run=lambda value: value)):
        with chaos_jobs.store() as db:
            db.execute("INSERT INTO jobs VALUES (?,?,?,0,0,NULL)", (job["name"], json.dumps(job), 0))
        chaos_jobs.run_due(now=1000)
        with chaos_jobs.store() as db:
            runs, running_until, last_code = db.execute("SELECT runs,running_until,last_code FROM jobs").fetchone()
    assert finished == list(range(len(codes), 0, -1))
    assert runs == len(codes)
    assert running_until == 0
    assert last_code == codes[-1]


# --------------------------------------------------------------------------
# chaos.Ledger: 6baf210 "Concurrent admissions still enforce the same
# active-injection limit and cooldown" (and "cooldown survives release").
# --------------------------------------------------------------------------

ledger_steps = st.lists(st.tuples(st.sampled_from(["claim", "release"]), st.sampled_from(["api", "ui"]),
                                  st.integers(0, 40), st.integers(0, 5)), min_size=1, max_size=20)


@SLOW
@given(steps=ledger_steps, max_active=st.integers(1, 3), min_interval=st.integers(0, 30))
def test_shared_admission_respects_the_active_limit_and_cooldown(steps, max_active, min_interval):
    policy = chaos.validate({"max_active": max_active, "min_interval": min_interval})
    with temporary_folder() as folder:
        ledger = chaos.Ledger(folder / "state.db")
        now, admitted, active = 0, [], {}
        for index, (operation, group, advance, which) in enumerate(steps):
            now += advance
            if operation == "release":
                owner = sorted(active)[which % len(active)] if active else "nobody"
                ledger.release("scope", owner)
                active.pop(owner, None)
                continue
            owner = f"o{index}"
            if ledger.claim("scope", owner, "f", group, "offline", policy, now=now) is None:
                # Leases last 30 s unless released.
                active = {key: expires for key, expires in active.items() if expires > now}
                assert len(active) < max_active
                assert all(now - time >= min_interval for name, time in admitted if name == group)
                admitted.append((group, now))
                active[owner] = now + 30


# --------------------------------------------------------------------------
# engine: #24 "download names are reduced to a base name"; b406600 "`goto`
# and `tab new` stay on the origin of the tested app".
# --------------------------------------------------------------------------

@FAST
@given(name=st.one_of(path_texts, st.none()))
def test_download_names_are_one_component_inside_the_downloads_folder(name):
    safe = engine.nom_de_fichier_sur(name)
    assert safe and safe not in (".", "..") and len(safe) <= 150
    assert "/" not in safe and "\\" not in safe
    for flavour in (PurePosixPath, PureWindowsPath):
        folder = flavour("session") / "telechargements"
        assert (folder / f"h01-{safe}").parent == folder


addresses = st.one_of(
    st.text(max_size=30),
    st.tuples(st.sampled_from(["", "/", "//", "http://", "https://", "HTTP://", "javascript:", "file:///", "\\\\",
                               "http:", "ftp://", "data:text/html,"]),
              st.sampled_from(["", "app.test", "app.test:3000", "evil.test", "app.test@evil.test",
                               "evil.test#app.test", "localhost:3000"]),
              st.sampled_from(["", "/orders", "?q=1", "/../x"])).map("".join),
)


@FAST
@given(url=addresses)
def test_user_navigation_never_leaves_the_tested_origin(url):
    engine.charger_moteur()
    base = "http://app.test:3000/orders/1"
    try:
        result = engine.adresse_http(url, base, meme_origine=True)
    except ValueError:
        return
    parsed = urlsplit(result)
    assert (parsed.scheme, parsed.netloc) == ("http", "app.test:3000")


# --------------------------------------------------------------------------
# user.py: b406600 "Simulated users act through `python -m chaosfolk.user`,
# which refuses every leader command".
# --------------------------------------------------------------------------

LEADER = sorted(engine.COMMANDES_CHEF | set(EXTENSIONS) | DIRECT_COMMANDS)


@FAST
@given(prefix=st.sampled_from([[], ["--key", "0" * 32], ["--state-dir", "state"],
                               ["--state-dir", "state", "--key", "a" * 32]]),
       command=st.one_of(st.sampled_from(LEADER), st.text(max_size=8).filter(lambda x: not user.IDENTIFIER.fullmatch(x))),
       rest=st.lists(st.text(max_size=8), max_size=4))
def test_user_entry_point_refuses_every_leader_command(prefix, command, rest):
    assume(command not in ("help", "-h", "--help"))
    with mock.patch.dict(os.environ), mock.patch.object(engine, "FICHIER_ACTIF", engine.FICHIER_ACTIF), \
            mock.patch.object(engine, "principal") as principal, mock.patch("sys.stderr"):
        assert user.main([*prefix, command, *rest]) == 2
    principal.assert_not_called()


# --------------------------------------------------------------------------
# reporting: 0.8.0 "Fail report generation with a clear error when evidence
# contains NaN or Infinity", "Parse report data as JSON so a supplied
# __proto__ field cannot inject inherited ... fields"; #24 "typed secrets are
# masked in reports" and the report language check.
# --------------------------------------------------------------------------

TEMPLATE = '<html lang="en"><head></head><body><script>const data=/*__DONNEES__*/null;</script></body></html>'
report_text = st.one_of(st.text(max_size=12),
                        st.sampled_from(["</script>", "</SCRIPT >", "<!--", " ", " ", "__proto__",
                                         "constructor", '"); alert(1); ("', "\\", "${x}"]))
report_values = st.recursive(st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False, allow_infinity=False)
                             | report_text,
                             lambda inner: st.lists(inner, max_size=3) | st.dictionaries(report_text, inner, max_size=3),
                             max_leaves=10)


def embedded_data(html):
    literal = re.search(r'JSON\.parse\("((?:[^"\\]|\\.)*)"\)', html, re.S)[1]
    assert " " not in literal and " " not in literal
    assert "<" not in literal  # no </script> or <!-- can close or alter the script element
    def refuse(constant):
        raise ValueError(constant)
    return json.loads(json.loads('"' + literal + '"'), parse_constant=refuse)


@SLOW
@given(data=st.dictionaries(report_text.filter(lambda key: key not in ("lang", "journal")), report_values, max_size=4),
       language=st.sampled_from(["en", "fr"]))
def test_reports_embed_any_evidence_as_inert_json(data, language):
    with temporary_folder() as folder:
        reporting.write_reports(folder, TEMPLATE, data, [], language)
        for name, lang in (("report-en.html", "en"), ("rapport-fr.html", "fr"), ("rapport.html", language)):
            html = (folder / name).read_text(encoding="utf-8")
            assert html.startswith(f'<html lang="{lang}">')
            assert embedded_data(html) == {**data, "lang": lang}


@SLOW
@given(data=st.dictionaries(st.text(max_size=5), report_values, max_size=3),
       bad=st.sampled_from([math.nan, math.inf, -math.inf]), key=st.text(max_size=5))
def test_reports_refuse_non_finite_numbers_without_leaving_files(data, bad, key):
    data = {**data, key: {"value": [bad]}}
    with temporary_folder() as folder:
        with pytest.raises(ValueError):
            reporting.write_reports(folder, TEMPLATE, data, [], "en")
        assert list(folder.iterdir()) == []


@FAST
@given(language=st.text(max_size=12).filter(lambda value: value not in ("en", "fr")))
def test_reports_refuse_languages_other_than_en_and_fr(language):
    with temporary_folder() as folder:
        with pytest.raises(ValueError):
            reporting.write_reports(folder, TEMPLATE, {}, [], language)
        assert list(folder.iterdir()) == []


@FAST
@given(secret=secrets_, label=st.text(max_size=10), extra=st.dictionaries(st.sampled_from(["lent", "entree"]),
                                                                        st.booleans()))
def test_text_typed_into_sensitive_fields_never_reaches_the_report(secret, label, extra):
    event = {"type": "action", "h": "h01", "n": 1, "t": 5, "action": "type", "resultat": "ok",
             "args": {"texte": secret, **extra}, "cible": {"nom": label, "sensitive": True}}
    with reporting.JournalSpool([event]) as spool:
        encoded = list(spool.encoded_events())
        decoded = list(spool.events())
    assert secret not in "".join(encoded)
    assert decoded[0]["args"]["texte"] == "[masked]"


# Follow-up to #46: exercise the command boundary, not just version_tuple or
# individual template fragments. No installer or generated command is executed.
@FAST
@given(major=st.integers(4, 10), minor=st.integers(0, 100), patch=st.integers(0, 100))
def test_check_installer_hint_agrees_with_supported_psutil_releases(major, minor, patch):
    from contextlib import redirect_stdout
    import io
    from chaosfolk import cli

    installed = f"{major}.{minor}.{patch}"
    output = io.StringIO()
    with (mock.patch("importlib.metadata.version", {"psutil": installed, "playwright": "1.66.0"}.__getitem__),
          mock.patch("compileall.compile_dir"),
          mock.patch.object(engine, "agent_installe", return_value=(None, None, "ok")),
          mock.patch.object(engine, "tester_navigateur", return_value=("synthetic", "1")), redirect_stdout(output)):
        result = cli.main(["check"])
    supported = major in {6, 7}
    assert result == (0 if supported else 1)
    assert ("psutil : OK" if supported else "psutil : MANQUE") in output.getvalue()
    assert output.getvalue().count('pip install --upgrade "psutil>=6,<8"') == int(not supported)


@SLOW
@given(shell=st.sampled_from(["powershell", "posix"]), users=st.integers(1, 4), seed=st.integers(1, 1000))
def test_user_sheet_instructions_match_the_selected_shell(shell, users, seed):
    from chaosfolk.draw import tirer_horde

    with temporary_folder() as folder:
        personas, _ = tirer_horde("ux", users, ["Create a project"], seed, {"nom": "Demo"})
        engine.ecrire_json(folder / "personas.json", personas)
        opts = SimpleNamespace(dossier=str(folder), donnees="Fake names", interdits="External actions",
                               budget=20, shell=shell)
        assert engine.commande_fiches(opts) == 0
        sheets = list((folder / "fiches").glob("*.md"))
        assert len(sheets) == users
        for path in sheets:
            sheet = path.read_text(encoding="utf-8")
            assert "--thought 'short reaction'" in sheet and '--thought "' not in sheet
            assert ("'it''s blocked'" if shell == "powershell" else "'it'\\''s blocked'") in sheet
