"""Synthetic replay results only: a counter cannot overrule a recorded trial."""
import itertools
import unittest

from chaosfolk import reproducibility, scoring


MODES = {f"{journey}/{kind}": mode for journey in ("observed", "reference")
         for kind, mode in (("with_faults", "traitement"), ("without_faults", "temoin"))}


def matrix():
    return {key: dict(demandes=3, fois=3, casses=0) for key in MODES}


class MatrixEvidence(unittest.TestCase):
    def test_all_outcomes_and_declared_counts(self):
        for key, mode in MODES.items():
            cells = matrix()
            for n in range(1, 6):
                for outcomes in itertools.product((False, True), repeat=n):
                    trials = [{"ok": ok} for ok in outcomes]
                    for failed in range(n + 1):
                        cell = dict(mode=mode, demandes=n, fois=n, casses=failed, essais=trials)
                        cells[key] = cell
                        matches = failed == outcomes.count(False)
                        expected = ("inconclusive" if not matches else "all-pass" if not failed
                                    else "failures-observed" if failed == n else "intermittent")
                        result = reproducibility.matrix_summary(cells)
                        self.assertEqual(result["status"], expected, cell)
                        self.assertEqual(result["counts"][key]["failures"], failed)
                        self.assertEqual(scoring.complete(cell, mode), matches and n >= 3)

    def test_corrupt_or_unavailable_evidence_is_inconclusive(self):
        self.assertEqual(reproducibility.matrix_summary(matrix())["status"], "all-pass")
        for key, mode in MODES.items():
            cells = matrix()
            good = dict(cells[key], mode=mode, essais=[dict(ok=True)] * 3)
            other = "temoin" if mode == "traitement" else "traitement"
            bad_trials = [None, {}, {"ok": 1}, {"ok": None}, dict(ok=True, divergence=True),
                          dict(ok=True, rejeu_impossible="timeout"), dict(ok=True, preparation={"status": "invalid"})]
            variants = [None, [], dict(good, mode=other), dict(good, essais=None),
                        dict(good, essais=good["essais"][:2]), dict(good, trial_integrity=False),
                        dict(good, introuvable=True)]
            variants.extend(dict(good, essais=[*good["essais"][:2], trial]) for trial in bad_trials)
            for cell in variants:
                cells[key] = cell
                self.assertEqual(reproducibility.matrix_summary(cells)["status"], "inconclusive", cell)
                self.assertFalse(scoring.complete(cell, mode))

    def test_invalid_trials_remain_in_the_denominator_of_requested_trials(self):
        cells = matrix()
        for key, mode in MODES.items():
            for status in ("reset-verified", "browser-only"):
                trials = [{"ok": True, "preparation": {"status": status}}] * 3
                cells[key] = dict(mode=mode, demandes=3, fois=3, casses=0, essais=trials)
                self.assertEqual(reproducibility.matrix_summary(cells)["status"], "all-pass")
                invalid = dict(cells[key], demandes=4, essais=[*trials, {"ok": None}])
                result = reproducibility.matrix_summary({**cells, key: invalid})
                self.assertEqual(result["status"], "inconclusive")
                self.assertEqual(result["counts"][key]["invalid"], 1)
