"""Exact time-window lookups for repeated fault judgments over sorted actions."""
from array import array
from bisect import bisect_left
import math
import sqlite3


def stamp_key(value):
    """SQLite tuple ordered like a finite JSON number, including integers outside int64.

    Keep native numeric comparisons for ordinary stamps. Outside int64 even a
    finite binary64 has no fractional bits, so those two bands can use exact
    decimal integers. The stamp column must have no numeric affinity.
    """
    if isinstance(value, str):  # Older reports relied on SQLite coercing numeric text.
        try:
            value = int(value)
        except ValueError:
            value = float(value)
    if -2**63 <= value < 2**63:
        return 0, value
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Non-finite timestamp")
    return (-1 if value < 0 else 1), str(int(value))


def compare_wide_stamps(left, right):
    left, right = int(left), int(right)
    return (left > right) - (left < right)


class _Journey:
    def __init__(self):
        self.first = self.last = self.recovery = None
        self.done = False

    def observe(self, action):
        stamp = action["t"]
        if self.first is None:
            self.first = stamp
        self.last = stamp
        self.done = action.get("action") == "done"
        if action.get("resultat") == "ok" and action.get("action") not in ("flag", "giveup", "think", "look"):
            self.recovery = stamp

    def outcome(self, start, end):
        if self.last is None or self.last < start or end is not None and self.first > end:
            return None
        instant = end is not None and end - start < 1000
        recovered = (instant or end is None or self.recovery is not None and self.recovery > end
                     or self.done and self.last > end)
        return not self.bad_window(start, end, instant) and recovered


class _MemoryJourney(_Journey):
    def __init__(self, actions, is_blocking):
        super().__init__()
        self.times, self.bad = array("d"), array("Q")
        for action in actions:
            self.observe(action)
            stamp = action["t"]
            # JSON integers outside binary64's exact range keep their ordering.
            if isinstance(self.times, array) and isinstance(stamp, int):
                try:
                    exact = float(stamp) == stamp
                except OverflowError:
                    exact = False
                if not exact:
                    self.times = list(self.times)
            if action.get("action") == "giveup" or action.get("action") == "flag" and is_blocking(action.get("gravite")):
                self.bad.append(len(self.times))
            self.times.append(stamp)

    def bad_window(self, start, end, instant):
        first = bisect_left(self.times, start)
        bad = bisect_left(self.bad, first)
        if bad == len(self.bad):
            return False
        position = self.bad[bad]
        return position < first + 10 if instant else end is None or self.times[position] <= end + 30000


class _DiskJourney(_Journey):
    def __init__(self, connection, identifier, actions, is_blocking):
        super().__init__()
        self.db, self.identifier = connection, identifier

        def rows():
            for action in actions:
                self.observe(action)
                bad = action.get("action") == "giveup" or action.get("action") == "flag" and is_blocking(action.get("gravite"))
                yield identifier, *stamp_key(action["t"]), bad

        self.db.executemany("INSERT INTO actions(person,band,stamp,bad) VALUES (?,?,?,?)", rows())

    def bad_window(self, start, end, instant):
        if instant:
            row = self.db.execute("""SELECT MAX(bad) FROM
                (SELECT bad FROM actions WHERE person=? AND (band,stamp)>=(?,?) ORDER BY band,stamp,seq LIMIT 10)""",
                                  (self.identifier, *stamp_key(start))).fetchone()
        else:
            sql = "SELECT 1 FROM actions WHERE person=? AND bad=1 AND (band,stamp)>=(?,?)"
            values = [self.identifier, *stamp_key(start)]
            if end is not None:
                sql += " AND (band,stamp)<=(?,?)"
                values.extend(stamp_key(end + 30000))
            row = self.db.execute(sql + " LIMIT 1", values).fetchone()
        return bool(row and row[0])


class FaultIndex:
    """Read each affected journey once; use disk for streaming report inputs."""
    def __init__(self, storage, is_blocking):
        if storage not in ("memory", "disk"):
            raise ValueError("Fault index storage must be memory or disk")
        self.storage, self.is_blocking = storage, is_blocking
        self.journeys, self.db = {}, None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.db is not None:
            self.db.close()

    def outcome(self, user, by_user, start, end):
        if user not in self.journeys:
            actions = by_user.get(user, ())
            if self.storage == "disk":
                if self.db is None:
                    self.db = sqlite3.connect("")
                    self.db.execute("PRAGMA cache_size=-1024")
                    self.db.execute("PRAGMA journal_mode=OFF")
                    self.db.execute("PRAGMA synchronous=OFF")
                    self.db.create_collation("wide_stamp", compare_wide_stamps)
                    self.db.execute("CREATE TABLE actions (seq INTEGER PRIMARY KEY, person INTEGER, "
                                    "band INTEGER, stamp COLLATE wide_stamp, bad INTEGER)")
                    self.db.execute("CREATE INDEX actions_time ON actions(person,band,stamp,seq)")
                    self.db.execute("CREATE INDEX actions_bad ON actions(person,bad,band,stamp)")
                journey = _DiskJourney(self.db, len(self.journeys), actions, self.is_blocking)
            else:
                journey = _MemoryJourney(actions, self.is_blocking)
            self.journeys[user] = journey
        return self.journeys[user].outcome(start, end)
