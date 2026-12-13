"""Offline report invariants over synthetic data only."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from hypothesis import example, given, settings, strategies as st
import pytest

from chaosfolk import reporting
from chaosfolk.scoring import fault_pillar


@settings(max_examples=25, deadline=None)
@given(st.text(max_size=250), st.sampled_from(["truncated", "longer", "modified"]))
@example("été \u2028\u2029", "modified")
def test_rewrite_restores_exact_detail_bytes(text, damage):
    payload = json.dumps({"proof": text}, ensure_ascii=False)
    with TemporaryDirectory() as folder:
        descriptor = reporting.write_detail_chunk(folder, payload)
        target = Path(folder) / descriptor["file"]
        expected = target.read_bytes()
        target.write_bytes({"truncated": expected[:-1], "longer": expected + b"!",
                            "modified": expected[:-1] + b"!"}[damage])
        assert reporting.write_detail_chunk(folder, payload) == descriptor
        assert target.read_bytes() == expected
        assert not list(target.parent.glob(".details-*.tmp"))


def test_reuse_skips_writes_and_failed_repair_keeps_previous_file(tmp_path, monkeypatch):
    payload = '{"events":[]}'
    descriptor = reporting.write_detail_chunk(tmp_path, payload)
    target = tmp_path / descriptor["file"]

    def interrupted(*args):
        raise OSError("interrupted publish")

    monkeypatch.setattr(Path, "replace", interrupted)
    assert reporting.write_detail_chunk(tmp_path, payload) == descriptor
    target.write_bytes(b"unfinished")
    with pytest.raises(OSError, match="interrupted publish"):
        reporting.write_detail_chunk(tmp_path, payload)
    assert target.read_bytes() == b"unfinished"
    assert not list(target.parent.glob(".details-*.tmp"))


bases = st.sampled_from([0, -(2**53), 2**53, -(2**63), 2**63, -(2**80), 2**80])
times = st.one_of(st.tuples(bases, st.integers(-3, 3)).map(sum),
                  st.sampled_from([-0.5, 0.25, 2.5, float(2**63), -float(2**80)]))


@settings(max_examples=60, deadline=None)
@given(st.lists(times, min_size=1, max_size=25))
@example([2**53 + 1, 2**53])
@example([2**63 + 1, 2**63, -2**63 - 1, -2**63, 2**63])
def test_journal_preserves_input_order_and_stable_numeric_chronology(stamps):
    events = [{"type": "action", "h": "h1", "t": stamp, "n": i, "action": "click" if i % 2 else "done"}
              for i, stamp in enumerate(stamps)]
    expected = sorted(events, key=lambda e: e["t"])
    with reporting.JournalSpool(events) as spool:
        assert [e["n"] for e in spool] == list(range(len(events)))
        assert [e["n"] for e in spool.events(chronological=True)] == [e["n"] for e in expected]
        assert [(a["t"], a["action"]) for a in spool.scored_actions("h1")] == [
            (e["t"], e["action"]) for e in expected]
        assert spool.scoring_metrics()["missions"] == (10 if expected[-1]["action"] == "done" else 0)


def test_numeric_text_timestamps_still_sort_as_numbers():
    with reporting.JournalSpool([{"type": "action", "h": "h1", "t": t}
                                 for t in ("10", "0.5", 2, str(2**63 + 1))]) as spool:
        assert [a["t"] for a in spool.scored_actions("h1")] == [0.5, 2, 10, 2**63 + 1]


@settings(max_examples=40, deadline=None)
@given(bases, st.integers(-2, 2), st.sampled_from([None, 0, 1000]), st.sampled_from([-1, 0, 31000, 31001]))
@example(2**80, 1, None, -1)
@example(-2**63, 0, 0, -1)
@example(2**80, 0, 1000, 31001)
def test_fault_window_matches_memory_around_large_boundaries(base, offset, duration, delta):
    start = base + offset
    faults = [{"type": "panne-debut", "id": "p1", "t": start}]
    if duration is not None:
        faults.append({"type": "panne-fin", "id": "p1", "t": start + duration})
    actions = [{"type": "action", "h": "h1", "action": "click", "t": start - 2},
               {"type": "action", "h": "h1", "action": "giveup", "t": start + delta},
               {"type": "action", "h": "h1", "action": "done", "t": start + 50000}]
    expected = fault_pillar(faults, {"h1": actions})
    assert expected["value"] == (15 if delta < 0 or duration == 1000 and delta > 31000 else 0)
    assert fault_pillar(faults, {"h1": actions}, storage="disk") == expected
    with reporting.JournalSpool([*reversed(actions), *faults]) as spool:
        assert spool.scoring_metrics()["fault"] == expected
