"""Summarize host-reported model usage and gate the next batch."""
import argparse
from contextlib import contextmanager
from decimal import Context, Decimal, DecimalException, Inexact, InvalidOperation, Overflow, ROUND_HALF_EVEN
import json
import math
from pathlib import Path
import sqlite3
import tempfile


def finite_number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


# A finite binary64 has at most 309 integer places; its shortest decimal
# needs at most 324 fractional places. Accept longer JSON literals, too, but
# bound exponent expansion (e.g. 1 + 1e-999999999). With nonnegative inputs
# each prefix is <= the total, so 309 + SCALE digits suffice in any order
# for a finite sum. Trap rather than round until after the gate decision.
_SCALE = 4096


def _amount(value, label, jsonl):
    if jsonl and type(value) is Decimal:
        valid = value.is_finite() and math.isfinite(value)
    else:
        valid = finite_number(value)
    if not valid or value < 0:
        raise ValueError(f"{label} must be finite and non-negative")
    if type(value) is float:
        return Decimal(str(value))
    if type(value) is Decimal and value and value.as_tuple().exponent < -_SCALE:
        raise ValueError(f"{label} supports at most {_SCALE} decimal places")
    return value


class DiskEvents:
    """Keep complete JSON measurements on disk for exact duplicate comparisons."""
    def __init__(self, connection, jsonl=False):
        self.jsonl = jsonl
        self.connection = connection
        self.count = 0

    def get(self, identifier):
        row = self.connection.execute("SELECT payload FROM events WHERE id=?", (identifier,)).fetchone()
        if row:
            return row[0] if self.jsonl else json.loads(row[0])

    def __setitem__(self, identifier, event):
        self.connection.execute("INSERT INTO events VALUES (?, ?)",
                                (identifier, event if self.jsonl else json.dumps(event, ensure_ascii=True)))
        self.count += 1

    def __len__(self):
        return self.count

    def values(self):
        for row in self.connection.execute("SELECT payload FROM events ORDER BY rowid"):
            yield row[0] if self.jsonl else json.loads(row[0])


@contextmanager
def event_store(storage, *, jsonl=False):
    if storage == "memory":
        yield {}
    elif storage == "disk":
        with tempfile.TemporaryDirectory(prefix="chaosfolk-usage-") as folder:
            connection = sqlite3.connect(Path(folder) / "events.sqlite3")
            try:
                # This disposable index needs no durable journal. Keep its page
                # cache bounded; JSON payloads and identities spill to disk.
                connection.execute("PRAGMA journal_mode=OFF")
                connection.execute("PRAGMA synchronous=OFF")
                connection.execute("PRAGMA cache_size=-2048")
                connection.execute("CREATE TABLE events (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
                yield DiskEvents(connection, jsonl)
            finally:
                connection.close()
    else:
        raise ValueError("dedup-storage must be memory or disk")


def summarize(events, currency="USD", max_tokens=None, max_cost=None, *, dedup_storage="memory"):
    with event_store(dedup_storage) as seen:
        return _summarize(events, currency, max_tokens, max_cost, seen)


def _summarize(events, currency, max_tokens, max_cost, seen, *, jsonl=False):
    if currency not in {"USD", "EUR", "GBP"}:
        raise ValueError("Use USD, EUR or GBP; currencies are never converted")
    if max_tokens is not None and (type(max_tokens) is not int or max_tokens < 0):
        raise ValueError("max-tokens must be a non-negative integer")
    limit = _amount(max_cost, "max-cost", jsonl) if max_cost is not None else None
    ctx = Context(prec=309 + _SCALE, Emin=-_SCALE, Emax=308, rounding=ROUND_HALF_EVEN,
                  traps=[Inexact, InvalidOperation, Overflow])
    decode = json.JSONDecoder(parse_float=Decimal).decode if jsonl else None
    tokens, cost = 0, Decimal(0)
    tokens_known = cost_known = True
    for raw in events:
        # Keep raw JSONL in both stores. Re-parsing a duplicate preserves exact
        # decimals without changing the public dict API or retaining the stream.
        item = decode(raw) if decode else raw
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
            raise ValueError("Every usage event needs a stable string id")
        for field in ("input_tokens", "output_tokens"):
            n = item.get(field)
            if n is not None and (type(n) is not int or n < 0):
                raise ValueError(f"{field} must be a non-negative integer or null")
        event_cost = item.get("cost")
        if event_cost is not None:
            event_cost = _amount(event_cost, "cost", jsonl)
            if item.get("currency") != currency:
                raise ValueError("Costs must use the requested currency")
        if item.get("source") != "host":
            raise ValueError("Only measured host usage is accepted; source must be host")
        # Validate even repeated IDs: Python treats True == 1 and 1.0 == 1.
        previous = seen.get(item["id"])
        if previous is not None:
            if item != (decode(previous) if decode else previous):
                raise ValueError("Conflicting duplicate usage event")
            continue
        seen[item["id"]] = raw
        tokens_known = tokens_known and item.get("input_tokens") is not None and item.get("output_tokens") is not None
        cost_known = cost_known and event_cost is not None
        tokens += (item.get("input_tokens") or 0) + (item.get("output_tokens") or 0)
        try:
            if event_cost:
                cost = ctx.add(cost, event_cost)
        except DecimalException:
            raise ValueError("Total cost must be finite") from None
    if not math.isfinite(cost):
        raise ValueError("Total cost must be finite")
    tokens_known = bool(seen) and tokens_known
    cost_known = bool(seen) and cost_known
    exhausted = (max_tokens is not None and tokens >= max_tokens) or (limit is not None and cost >= limit)
    unknown = (max_tokens is not None and not tokens_known) or (max_cost is not None and not cost_known)
    ctx.traps[Inexact] = False
    displayed = ctx.quantize(cost, Decimal("1e-8"))
    if displayed == int(displayed):
        displayed = int(displayed)
    elif not jsonl:
        displayed = float(displayed)
    return {"events": len(seen), "tokens": tokens if tokens_known else None,
            "known_tokens": tokens, "cost": displayed if cost_known else None,
            "known_cost": displayed, "currency": currency,
            "max_tokens": max_tokens, "max_cost": max_cost,
            "gate": "stop" if exhausted else "unknown" if unknown else "continue",
            "enforcement": "Pre-batch check of supplied host measurements. No control over active model requests."}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="chaosfolk usage")
    parser.add_argument("--input", type=Path, required=True, help="host usage JSONL, one event per request")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--currency", choices=("USD", "EUR", "GBP"), default="USD")
    parser.add_argument("--max-tokens", type=int)
    parser.add_argument("--max-cost", help=f"inclusive limit before rounding; costs support up to {_SCALE} decimal places")
    parser.add_argument("--dedup-storage", choices=("memory", "disk"), default="memory",
                        help="keep exact duplicate records in memory (default) or a temporary disk index")
    args = parser.parse_args(argv)
    try:
        limit = Decimal(args.max_cost) if args.max_cost is not None else None
        with args.input.open(encoding="utf-8-sig") as stream, event_store(args.dedup_storage, jsonl=True) as seen:
            result = _summarize((line for line in stream if line.strip()), args.currency,
                                args.max_tokens, limit, seen, jsonl=True)
        # Decimal's finite spelling is a JSON number. Do not recast a precise
        # threshold as a float, or quote the amounts as JSON strings.
        fields = (f"  {json.dumps(key)}: {value if isinstance(value, Decimal) else json.dumps(value)}"
                  for key, value in result.items())
        text = "{\n" + ",\n".join(fields) + "\n}"
        if args.output:
            if args.output.resolve() == args.input.resolve() or (args.output.exists() and args.output.samefile(args.input)):
                raise ValueError("Output must not replace usage measurements")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8")
        print(text)
        return {"continue": 0, "stop": 1, "unknown": 2}[result["gate"]]
    except (OSError, ValueError, sqlite3.Error, DecimalException) as error:
        print(f"usage: {error}")
        return 2
