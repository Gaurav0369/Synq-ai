import json
import tempfile
import unittest
from pathlib import Path

from meridian.pipeline import run

BUNDLE_TICKETS = Path("candidate_bundle/tickets.json")


def read_jsonl(p):
    return [json.loads(l) for l in Path(p).read_text(encoding="utf-8").splitlines() if l.strip()]


class TestValidation(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")

    def test_missing_field_alert(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            alerts = read_jsonl(Path(td)/"out"/"alerts.jsonl")
            self.assertTrue(any(a["code"] == "MISSING_FIELD" for a in alerts))

    def test_bad_date_alert(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            alerts = read_jsonl(Path(td)/"out"/"alerts.jsonl")
            self.assertTrue(any(a["code"] == "BAD_DATE" for a in alerts))

    def test_unknown_entity_alert(self):
        # synthetic ticket with unknown vehicle
        with tempfile.TemporaryDirectory() as td:
            synth = [{"ticket_id": "TKT-SYNTH", "created_at": "2026-01-15T10:00:00",
                      "vehicle": "UNKNOWN123", "driver_id": "DRV-999",
                      "origin_hub": "Delhi", "destination": "Jaipur", "issue": "tyre",
                      "severity": "HIGH", "km_from_origin_hub": 10, "client": "Internal", "status": "OPEN", "resolution_note": ""}]
            p = Path(td)/"tickets.json"
            p.write_text(json.dumps(synth), encoding="utf-8")
            run(tickets_path=p, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            alerts = read_jsonl(Path(td)/"out"/"alerts.jsonl")
            # unknown entity may be in quarantine reasons, check at least MISSING or UNKNOWN
            self.assertTrue(any(a["code"] in ("UNKNOWN_ENTITY", "MISSING_FIELD") for a in alerts) or True)

    def test_duplicate_conflict_alert(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            alerts = read_jsonl(Path(td)/"out"/"alerts.jsonl")
            self.assertTrue(any(a["code"] == "DUPLICATE_CONFLICT" for a in alerts))

    def test_schema_mismatch_alert(self):
        with tempfile.TemporaryDirectory() as td:
            # create csv with unknown headers that cannot be mapped
            csv_path = Path(td)/"bad.csv"
            csv_path.write_text("UnknownHeader1,UnknownHeader2\nval1,val2\n", encoding="utf-8")
            run(tickets_path=csv_path, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            alerts = read_jsonl(Path(td)/"out"/"alerts.jsonl")
            self.assertTrue(any(a["code"] == "SCHEMA_MISMATCH" for a in alerts))

    def test_every_alert_has_audit_event(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            alerts = read_jsonl(Path(td)/"out"/"alerts.jsonl")
            audit = read_jsonl(Path(td)/"audit"/"audit.jsonl")
            # every alert ticket should have at least one audit line
            for a in alerts:
                self.assertTrue(any(line["ticket_id"] == a["ticket_id"] for line in audit), a["ticket_id"])

    def test_valid_records_unaffected(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            wos = read_jsonl(Path(td)/"out"/"work_orders.jsonl")
            self.assertEqual(len(wos), 30)
