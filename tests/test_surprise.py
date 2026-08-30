import json
import hashlib
import tempfile
import unittest
from pathlib import Path

from meridian.pipeline import run

BUNDLE_TICKETS = Path("candidate_bundle/tickets.json")
SURPRISE = Path("tests/fixtures/surprise_v2.csv")


def read_jsonl(p):
    return [json.loads(l) for l in Path(p).read_text(encoding="utf-8").splitlines() if l.strip()]


class TestSurprise(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists() or not SURPRISE.exists():
            self.skipTest("bundle or surprise not present")

    def test_alt_format_processes_valid_once(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=SURPRISE, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            wos = read_jsonl(Path(td)/"out"/"work_orders.jsonl")
            # surprise has 2 unique valid (9001,9003), 1 broken, 1 duplicate
            self.assertEqual(len(wos), 2)
            self.assertEqual({w["ticket_id"] for w in wos}, {"TKT-9001", "TKT-9003"})

    def test_unknown_fields_quarantined_with_alert(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=SURPRISE, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            q = read_jsonl(Path(td)/"out"/"quarantine.jsonl")
            alerts = read_jsonl(Path(td)/"out"/"alerts.jsonl")
            # TKT-9002 missing vehicle should be quarantined
            self.assertTrue(any(r["ticket_id"] == "TKT-9002" for r in q))
            self.assertTrue(len(alerts) >= 1)

    def test_dup_and_broken_inside_surprise_handled(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=SURPRISE, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            wos = read_jsonl(Path(td)/"out"/"work_orders.jsonl")
            # duplicate 9001 should be exactly once
            self.assertEqual(sum(1 for w in wos if w["ticket_id"] == "TKT-9001"), 1)

    def test_main_outputs_unaffected(self):
        # Run main bundle, hash, then run surprise in separate temp, main hash unchanged
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/main_out", audit_dir=f"{td}/main_audit",
                report_path=f"{td}/main_report.md", ledger_path=f"{td}/main_state.db")
            main_wos = read_jsonl(Path(td)/"main_out"/"work_orders.jsonl")
            main_hash = hashlib.sha256(Path(td+"/main_out/work_orders.jsonl").read_bytes()).hexdigest()
            # surprise in different out dir
            run(tickets_path=SURPRISE, out_dir=f"{td}/surp_out", audit_dir=f"{td}/surp_audit",
                report_path=f"{td}/surp_report.md", ledger_path=f"{td}/surp_state.db")
            # main still same
            self.assertEqual(len(main_wos), 30)
            self.assertEqual(main_hash, hashlib.sha256(Path(td+"/main_out/work_orders.jsonl").read_bytes()).hexdigest())
