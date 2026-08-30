import json
import tempfile
import unittest
from pathlib import Path

from meridian.pipeline import classify, run

BUNDLE_TICKETS = Path("candidate_bundle/tickets.json")


class TestClassify(unittest.TestCase):
    def test_tkt9101_shape_is_missing_fields(self):
        # Mirrors the real TKT-9101 record (other fields populated, three critical ones broken).
        ticket = {"ticket_id": "TKT-9101", "vehicle": "", "driver_id": None,
                  "km_from_origin_hub": None, "origin_hub": "Delhi",
                  "destination": "Jaipur", "issue": "engine overheating",
                  "severity": "HIGH", "created_at": "2026-07-19T04:12:00"}
        status, reasons = classify(ticket)
        self.assertEqual(status, "broken")
        self.assertEqual({r["code"] for r in reasons}, {"MISSING_FIELD"})
        fields = next(r["fields"] for r in reasons if r["code"] == "MISSING_FIELD")
        self.assertEqual(set(fields), {"vehicle", "driver_id", "km_from_origin_hub"})

    def test_tkt9102_shape_is_bad_date_plus_missing_fields(self):
        ticket = {"ticket_id": "TKT-9102", "vehicle": "hr??unknown",
                  "driver_id": "DRV-999", "km_from_origin_hub": 35,
                  "origin_hub": "", "destination": "", "issue": "",
                  "severity": "", "created_at": "not-a-date"}
        status, reasons = classify(ticket)
        self.assertEqual(status, "broken")
        self.assertEqual({r["code"] for r in reasons}, {"MISSING_FIELD", "BAD_DATE"})

    def test_valid_ticket_has_no_reasons(self):
        ticket = {"ticket_id": "X", "vehicle": "UP40IM3144", "driver_id": "DRV-001",
                  "km_from_origin_hub": 10, "origin_hub": "Delhi",
                  "destination": "Jaipur", "issue": "tyre burst",
                  "severity": "HIGH", "created_at": "2026-01-15T10:00:00"}
        self.assertEqual(classify(ticket), ("valid", []))


class TestQuarantineRun(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")

    def test_exactly_the_two_broken_records_quarantined_with_reasons(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit")
            records = [json.loads(l)
                       for l in (Path(td) / "out" / "quarantine.jsonl").read_text().splitlines()]
        self.assertEqual({r["ticket_id"] for r in records}, {"TKT-9101", "TKT-9102"})
        for r in records:
            self.assertTrue(r["reasons"])

    def test_broken_never_in_work_orders(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit")
            wos = [json.loads(l)
                   for l in (Path(td) / "out" / "work_orders.jsonl").read_text().splitlines()]
        wo_ids = {w["ticket_id"] for w in wos}
        self.assertNotIn("TKT-9101", wo_ids)
        self.assertNotIn("TKT-9102", wo_ids)

    def test_run_completes_with_profiled_summary(self):
        with tempfile.TemporaryDirectory() as td:
            summary = run(tickets_path=BUNDLE_TICKETS,
                          out_dir=f"{td}/out", audit_dir=f"{td}/audit")
        # Phase G: valid is unique valid (30) after first-record-wins dedup
        self.assertEqual(summary, {"total": 35, "valid": 30, "broken": 2,
                                   "unresolved_entities": 0,
                                   "duplicate_extra_occurrences": 3})


if __name__ == "__main__":
    unittest.main()
