import json
import tempfile
import unittest
from pathlib import Path

from meridian.pipeline import run

BUNDLE = Path("candidate_bundle")
BUNDLE_TICKETS = BUNDLE / "tickets.json"


def read_jsonl(path):
    return [json.loads(line)
            for line in Path(path).read_text(encoding="utf-8").splitlines()]


class TestPipelineResolution(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")

    def test_every_valid_ticket_resolves(self):
        with tempfile.TemporaryDirectory() as td:
            summary = run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out",
                          audit_dir=f"{td}/audit", report_path=f"{td}/report.md")
        self.assertEqual(summary["unresolved_entities"], 0)

    def test_work_order_carries_fleet_identity_and_two_citations(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out",
                audit_dir=f"{td}/audit", report_path=f"{td}/report.md")
            wos = read_jsonl(Path(td) / "out" / "work_orders.jsonl")
        self.assertEqual(len(wos), 30)
        tkt27 = next(w for w in wos if w["ticket_id"] == "TKT-0027")
        self.assertEqual(tkt27["vehicle_reg"], "UP40IM3144")  # fleet-master stored form (MF-037)
        self.assertEqual(set(tkt27["citations"]), {
            "candidate_bundle/tickets.json#TKT-0027",
            "candidate_bundle/fleet_master.csv#MF-037",
        })

    def test_audit_records_resolved_identity(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out",
                audit_dir=f"{td}/audit", report_path=f"{td}/report.md")
            lines = read_jsonl(Path(td) / "audit" / "audit.jsonl")
        wo_lines = [l for l in lines if l["step"] == "work_order_created"]
        self.assertEqual(len(wo_lines), 30)
        tkt27 = next(l for l in wo_lines if l["ticket_id"] == "TKT-0027")
        self.assertEqual(tkt27["detail"]["vehicle_id"], "MF-037")
        self.assertEqual(tkt27["detail"]["canonical_reg"], "UP40IM3144")

    def test_unknown_entities_demote_valid_tickets(self):
        synthetic = [{
            "ticket_id": "TKT-SYNTH", "created_at": "2026-01-15T10:00:00",
            "vehicle": "UP40IM3144", "driver_id": "DRV-999",
            "origin_hub": "Delhi", "destination": "Jaipur", "issue": "tyre burst",
            "severity": "HIGH", "km_from_origin_hub": 12, "client": "Internal",
            "status": "OPEN", "resolution_note": "",
        }]
        with tempfile.TemporaryDirectory() as td:
            tickets_path = Path(td) / "tickets.json"
            tickets_path.write_text(json.dumps(synthetic), encoding="utf-8")
            summary = run(tickets_path=tickets_path, out_dir=f"{td}/out",
                          audit_dir=f"{td}/audit", report_path=f"{td}/report.md")
            quarantine = read_jsonl(Path(td) / "out" / "quarantine.jsonl")
        self.assertEqual(summary["unresolved_entities"], 1)
        self.assertEqual(summary["valid"], 0)
        (record,) = quarantine
        self.assertEqual(record["reasons"][-1]["code"], "UNKNOWN_ENTITY")
        self.assertIn("driver_id", record["reasons"][-1]["fields"])


if __name__ == "__main__":
    unittest.main()
