"""Budget gate properties. Host request IDs and all amounts are synthetic."""
from decimal import Decimal, Inexact, ROUND_UP, localcontext
from fractions import Fraction
import json

from hypothesis import example, given, settings, strategies as st
import pytest

from chaosfolk import cli, usage


def event(index, cost):
    return {"id": str(index), "source": "host", "currency": "USD", "cost": cost,
            "input_tokens": 1, "output_tokens": 1}


@settings(max_examples=40, deadline=None)
@given(st.lists(st.integers(0, 10**10), min_size=1, max_size=12), st.sampled_from([-1, 0, 1]))
@example([100_000_000] * 10, 0)
@example([100_000_000, 700_000_000], 0)
@example([799_999_999], 1)
def test_gate_matches_rational_oracle_across_order_retries_and_storage(units, delta):
    events = [event(i, n / 10**9) for i, n in enumerate(units)]
    limit = max(0, sum(units) + delta) / 10**9
    exact = sum(Fraction(str(item["cost"])) for item in events)
    expected = "stop" if exact >= Fraction(str(limit)) else "continue"
    with localcontext(prec=1, rounding=ROUND_UP, Emax=2, Emin=-2) as ctx:
        ctx.traps[Inexact] = True
        for storage, records in (("disk", events), ("memory", events[::-1])):
            result = usage.summarize(iter(records + records[:2]), max_cost=limit, dedup_storage=storage)
            assert result["gate"] == expected
            assert result["events"] == len(events)
            assert result["known_cost"] == result["cost"] == float(round(exact, 8))
            assert json.loads(json.dumps(result)) == result


@pytest.mark.parametrize("storage", ["memory", "disk"])
def test_partial_costs_and_binary64_extremes(storage):
    def gate(*costs, limit):
        rows = (event(i, cost) for i, cost in enumerate(costs))
        return usage.summarize(rows, max_cost=limit, dedup_storage=storage)["gate"]

    assert gate(None, 0.1, 0.7, limit=0.8) == "stop"
    assert gate(None, limit=0) == "stop"
    for amount, rounded in [(5e-9, 0), (15e-9, 2e-8)]:
        row = usage.summarize([event(0, amount)], max_cost=amount, dedup_storage=storage)
        assert row["gate"] == "stop" and row["cost"] == rounded
    assert gate(None, 0.1, limit=0.8) == "unknown"
    assert gate(1e308, 5e-324, limit=10**308 + 1) == "continue"
    assert gate(5e-324, 1e308, limit=10**308) == "stop"


@pytest.mark.parametrize("field,bad", [("cost", True), ("input_tokens", True), ("output_tokens", 1.0)])
@pytest.mark.parametrize("storage", ["memory", "disk"])
def test_invalid_duplicate_is_not_equal_to_one(field, bad, storage):
    valid = event(0, 1)
    invalid = {**valid, field: bad}
    for rows in ([valid, invalid], [invalid, valid]):
        with pytest.raises(ValueError, match=field):
            usage.summarize(rows, dedup_storage=storage)


def run_cli(path, storage, limit, *costs):
    rows = [json.dumps(event(i, None)).replace("null", cost) for i, cost in enumerate(costs)]
    path.write_text("\n".join(rows + [rows[0]]), encoding="utf-8")
    # Bind the value explicitly: Python 3.12 otherwise treats -1e-400 as a flag.
    return cli.main(["usage", "--input", str(path), f"--max-cost={limit}", "--dedup-storage", storage])


@pytest.mark.parametrize("storage", ["memory", "disk"])
def test_cli_preserves_exact_literals_and_refuses_excessive_scale(tmp_path, capsys, storage):
    path = tmp_path / "host.jsonl"
    for costs, limit, code in [
        (["9007199254740992"], "9007199254740993", 0),
        (["0.79999999999999999"], "0.8", 0),
        (["0.8"], "0.80000000000000001", 0),
        (["0.79999999999999999", "1e-17"], "0.8", 1),
        (["1e308", "1e-4096"], "1" + 307 * "0" + "1", 0),
    ]:
        assert run_cli(path, storage, limit, *costs) == code
        report = json.loads(capsys.readouterr().out, parse_float=Decimal)
        assert report["max_cost"] == Decimal(limit)
        assert report["events"] == len(costs)
        assert report["gate"] == ("stop" if code else "continue")
    assert run_cli(path, storage, "1", "1e-4097") == 2
    assert run_cli(path, storage, "1e-4097", "0") == 2
    for invalid in ("-1e-400", "NaN", "Infinity", "1e309"):
        assert run_cli(path, storage, "1", invalid) == 2
        assert "usage: cost must be finite and non-negative" in capsys.readouterr().out
        assert run_cli(path, storage, invalid, "0") == 2
        assert "max-cost must be finite and non-negative" in capsys.readouterr().out


@pytest.mark.parametrize("storage", ["memory", "disk"])
def test_cli_conflicting_duplicate_cannot_hide_behind_float_rounding(tmp_path, storage):
    path = tmp_path / "host.jsonl"
    row = json.dumps(event(0, 0.8))
    path.write_text(row + "\n" + row.replace("0.8", "0.80000000000000001"), encoding="utf-8")
    assert cli.main(["usage", "--input", str(path), "--dedup-storage", storage]) == 2
