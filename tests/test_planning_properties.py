"""Offline equivalence properties for the planner, independent of Git and the browser."""
from itertools import permutations, product
import re
import unittest
from unittest.mock import patch

from chaosfolk import planning


class PlannerProperties(unittest.TestCase):
    def plan(self, changes, routes, rules=(), all_routes=False):
        data = {"routes": dict.fromkeys(routes), "discovered": list(reversed(routes))}
        with patch.object(planning, "changed_files", return_value=("base", changes)), \
                patch.object(planning, "git", return_value="head"):
            return planning.plan_changes(None, "base", data, list(rules), all_routes)

    def test_suggestions_match_exhaustive_scan_for_each_path_not_each_token(self):
        routes = ["/orders/orders", "/id/ab", "/unseen", "/\u00c9cole/:id", "/\u0130X"]
        routes.extend("/orders" + sep + "edit" for sep in "/?:&.-_")
        paths = ["edit.ts", "id/ab.js", "orders.edit", "\u00e9cole/index", "i\u0307x", "other"]
        paths.extend("ORDERS" + sep + "orders" for sep in "/?:&.-_")
        changes = [{"status": "R100", "paths": [a, b]} for a, b in product(paths, repeat=2)]
        changes.append({"status": "?", "paths": ["edit.ts"]})
        plan = self.plan(changes, routes)
        expected = {}
        self.assertEqual(len(plan["unmapped_changes"]), len(changes))
        for change, actual in zip(changes, plan["unmapped_changes"]):
            hints = []
            for name in sorted(set(routes)):
                tokens = {x.lower() for x in re.split(r"[/?:&.\-_]", name) if len(x) >= 3}
                files = [p for p in change["paths"] if tokens.intersection(re.split(r"[/.\-_]", p.lower()))]
                if files:
                    hints.append(name)
                    expected.setdefault(name, []).append(files)
            self.assertEqual(actual["suggested_routes"], hints)
        self.assertEqual([r["route"] for r in plan["routes"]], sorted(expected))
        for row in plan["routes"]:
            self.assertEqual([r["files"] for r in row["reasons"]], expected[row["route"]])
            self.assertTrue(all(r["confidence"] == "low" for r in row["reasons"]))
            self.assertFalse(row["tested"])
        self.assertTrue(plan["requires_review"] and plan["full_scope_recommended"])

    def test_explicit_match_on_either_side_overrides_hints_for_the_entire_rename(self):
        rule = {"paths": ["src/*"], "routes": ["/chosen"]}
        for paths in permutations(["src/foo", "test/bar"]):
            changes = [{"status": "R100", "paths": list(paths)}]
            with patch.object(planning, "_route_index", side_effect=AssertionError("unnecessary index")):
                plan = self.plan(changes, ["/bar", "/chosen"], [rule], all_routes=True)
            self.assertEqual(plan["unmapped_changes"], [])
            self.assertEqual([[r["confidence"] for r in row["reasons"]] for row in plan["routes"]],
                             [["user-selected"], ["explicit", "user-selected"]])

    def test_overrides_preserve_input_order_and_each_finding_exactly_once(self):
        for ids in permutations("abcd"):
            rows = [{"id": key} for key in ids]
            overrides = {"split": ["a", "a", "d"], "groups": [{"id": "g", "members": ["c", "b"]}]}
            groups = planning.triage(rows, overrides)["groups"]
            members = [[m["entry_id"] for m in g["members"]] for g in groups]
            self.assertEqual(sorted(members), sorted([["a"], ["d"], [k for k in ids if k in "bc"]]))

    def test_invalid_override_ids_are_validation_errors_even_when_unhashable(self):
        for bad in (None, True, 1, [], {}, "unknown"):
            with self.assertRaises(ValueError):
                planning.triage([{"id": "a"}], {"split": [bad]})
            with self.assertRaises(ValueError):
                planning.triage([{"id": "a"}], {"groups": [{"id": "g", "members": ["a", bad]}]})
