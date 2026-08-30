import json
import tempfile
import unittest
from pathlib import Path

from meridian.pipeline import run

BUNDLE_TICKETS = Path("candidate_bundle/tickets.json")


def read_jsonl(p):
    return [json.loads(l) for l in Path(p).read_text(encoding="utf-8").splitlines() if l.strip()]


class TestAudit(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("bundle not present")

    def test_every_emitted_line_traceable(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            wos = read_jsonl(Path(td)/"out"/"work_orders.jsonl")
            audit = read_jsonl(Path(td)/"audit"/"audit.jsonl")
            # every work order should have audit
            for wo in wos:
                self.assertTrue(any(a["ticket_id"] == wo["ticket_id"] and a["step"] == "work_order_created" for a in audit), wo["ticket_id"])

    def test_reconstruct_decision_from_audit(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            audit = read_jsonl(Path(td)/"audit"/"audit.jsonl")
            # pick one audit line and ensure it has detail
            wo_audits = [a for a in audit if a["step"] == "work_order_created"]
            self.assertTrue(len(wo_audits) > 0)
            sample = wo_audits[0]
            self.assertIn("detail", sample)
            self.assertIn("work_order_id", sample["detail"])
