"""Properties of offline report projection, using synthetic evidence summaries."""
import itertools
import unittest

from chaosfolk.reporting import JournalSpool
from chaosfolk.scoring import console_penalty, property_status, score_report, status

METRICS = {"fault": None, "missions": 0, "console_errors": 0, "has_actions": False}


def series(failed):
    return {"mode": "traitement", "fois": 3, "demandes": 3, "casses": failed}


def score(findings, properties):
    return score_report({"constats": {"constats": findings, "proprietes": properties}},
                        journal_metrics=METRICS)


class ScoringProjectionProperties(unittest.TestCase):
    def test_http_success_or_client_error_cannot_hide_a_server_error(self):
        for codes in ((500, 404), (204, 502, 403), (404, 501, 503)):
            events = [{"type": "anomalie", "genre": "http", "message": f"{code} https://demo.invalid/orders"}
                      for code in codes]
            for order in itertools.permutations(events):
                self.assertEqual(console_penalty(order), 2)
                self.assertEqual(console_penalty(order * 3), 2)
                with JournalSpool(dict(event, t=index) for index, event in enumerate(order)) as journal:
                    self.assertEqual(journal.scoring_metrics()["console_errors"], 2)

    def test_missing_or_malformed_references_cannot_project_a_property(self):
        for malformed in (None, "", " ", [], {}, False, 2.5):
            for reference in (None, malformed, str(malformed)):
                finding = {"id": malformed, "qualification": "defect", "expected_basis": "fixture",
                           "preuves": {"avant": series(3)}}
                property_ = {"constat": reference, "statut": "failed"}
                self.assertEqual(score([finding], [property_]), score([finding], [{"statut": "failed"}]))
        for identifier in ("None", "C1", 1, "unique"):
            finding = {"id": identifier, "qualification": "defect", "expected_basis": "fixture",
                       "preuves": {"avant": series(3)}}
            missing = score([finding], [{"statut": "failed"}])
            linked = score([finding], [{"constat": str(identifier), "statut": "failed"}])
            self.assertGreater(linked["after_fix"]["raw"], missing["after_fix"]["raw"])

    def test_negative_statuses_do_not_award_credit(self):
        for phrasing, dash in itertools.product(("not fixed", "not repaired", "unrepaired", "non réparé", "unfixed", "non tenue", "not passed"),
                                                ("", " — observed")):
            value = phrasing + dash
            self.assertNotEqual(property_status(value), "passed")
            self.assertNotEqual(property_status(value), "fixed")
            self.assertNotEqual(status(value), "fixed")

    def test_complete_label_without_test_execution_has_no_final_grade(self):
        for tested in (False, 0, None):
            data = {"constats": {"constats": [], "proprietes": [{"statut": "passed"}]},
                    "audit_session": {"completion": "complete", "tested": tested}}
            result = score_report(data, journal_metrics=METRICS)
            self.assertIsNone(result["note"])
            self.assertTrue(result["provisional"])

    def test_only_unique_references_can_project_a_property_repair(self):
        statuses = ("passed", "failed", "fixed", "untested")
        for suffix, property_state, multiplicity in itertools.product(range(8), statuses, (1, 2, 3)):
            identifier = f"C{suffix}"
            proven = {"id": identifier, "gravite": "minor", "qualification": "defect",
                      "expected_basis": "fixture assertion", "preuves": {"avant": series(3)}}
            # A different row with the same identifier must not be rewritten or imply a repair.
            other = {"id": identifier, "qualification": "suggestion", "gravite": "blocking"}
            findings = [proven] + [other] * (multiplicity - 1)
            raw = score(findings, [{"constat": identifier, "statut": property_state}])
            unrelated = score(findings, [{"constat": "other", "statut": property_state}])
            with self.subTest(suffix=suffix, status=property_state, multiplicity=multiplicity):
                self.assertEqual(raw["note"], unrelated["note"])
                self.assertEqual(raw["cap"], unrelated["cap"])
                self.assertEqual(raw["after_fix"]["cap"], unrelated["after_fix"]["cap"])
                if multiplicity == 1 and property_state == "failed":
                    self.assertGreater(raw["after_fix"]["raw"], unrelated["after_fix"]["raw"])
                else:
                    self.assertEqual(raw["after_fix"]["raw"], unrelated["after_fix"]["raw"])
                self.assertGreaterEqual(raw["after_fix"]["note"], raw["note"])


if __name__ == "__main__":
    unittest.main()
