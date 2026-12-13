"""Offline report equivalence: body bytes, projected URLs and the benchmark oracle."""
from copy import deepcopy
import json
from pathlib import Path

from hypothesis import example, given, settings, strategies as st
import pytest

from chaosfolk import engine, reporting


@given(st.lists(st.text(max_size=60), max_size=50), st.integers(2, 128))
@example(["", '<"\\\n', "\u2028\u2029", "\U0001f331", "x" * 130], 6)
def test_batched_fragments_keep_identical_escaped_bytes(values, limit):
    events = [json.dumps({"value": value}, ensure_ascii=False) for value in values]
    batches = list(reporting._journal_chunks(iter(events), limit))
    assert all(len(chunk) <= limit or chunk in events for chunk in batches)
    escaped = "".join(map(reporting._literal, batches))
    assert escaped.encode("utf-8") == reporting._literal(", ".join(events)).encode("utf-8")


@given(st.lists(st.text(min_size=1, max_size=12), max_size=15))
@example(["caf\u00e9", "other", "caf\u00e9"])
@settings(deadline=None, max_examples=50)
def test_action_url_projection_keeps_last_matching_unicode_reference(names):
    events = [{"type": "action", "h": name, "n": 1, "url": f"/step/{i}"} for i, name in enumerate(names)]
    expected = {(e["h"], 1): {"url": e["url"]} for e in events}
    with reporting.JournalSpool(events) as spool:
        assert spool.action_urls([*expected, ("missing", 2)]) == expected


@pytest.mark.parametrize("progressive", [False, True])
def test_benchmark_checks_all_three_reports_and_not_just_event_counts(tmp_path, monkeypatch, progressive):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import benchmark_reporting as benchmark

    monkeypatch.setattr(reporting, "INLINE_JOURNAL_BYTES", 1 if progressive else 1_000_000)
    monkeypatch.setattr(reporting, "DETAIL_CHUNK_EVENTS", 2)
    events = [{"type": "action", "h": "h01", "n": i, "t": i, "action": "click",
               "pense": f"Step {i}: caf\u00e9 \u2028", "url": f"/{i}"} for i in range(5)]
    (tmp_path / "journal.jsonl").write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
    names = ("report-en.html", "rapport-fr.html", "rapport.html")
    benchmark.baseline_report(tmp_path)
    expected = {name: benchmark.embedded(tmp_path / name) for name in names}
    assert engine.rapport(tmp_path) == 0
    for name in names:
        actual = benchmark.embedded(tmp_path / name)
        assert benchmark.check_evidence(tmp_path, expected[name], actual) is progressive
        edited = deepcopy(expected[name])
        edited["journal"][-1]["pense"] = "Different evidence, same event count"
        with pytest.raises(ValueError, match="differ"):
            benchmark.check_evidence(tmp_path, edited, actual)

    if progressive:
        name = "rapport.html"
        actual = benchmark.embedded(tmp_path / name)
        actual["journal"][-1]["_detail"] = 0
        with pytest.raises(ValueError, match="Playback index"):
            benchmark.check_evidence(tmp_path, expected[name], actual)
        actual["journal_details"]["chunks"].pop()
        with pytest.raises(ValueError, match="Missing event chunks"):
            benchmark.check_evidence(tmp_path, expected[name], actual)
