import hashlib
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from meridian.pipeline import run

BUNDLE_TICKETS = Path("candidate_bundle/tickets.json")


def read_bytes(path):
    return Path(path).read_bytes()


def hash_outputs(out_dir, audit_dir):
    blob = b""
    for p in (Path(out_dir) / "work_orders.jsonl",
              Path(out_dir) / "quarantine.jsonl",
              Path(out_dir) / "alerts.jsonl",
              Path(audit_dir) / "audit.jsonl"):
        blob += p.read_bytes() if p.exists() else b""
    return hashlib.sha256(blob).hexdigest()


class TestIdempotency(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")

    def test_double_run_all_outputs_byte_identical(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            h1 = hash_outputs(f"{td}/out", f"{td}/audit")
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            h2 = hash_outputs(f"{td}/out", f"{td}/audit")
        self.assertEqual(h1, h2)

    def test_state_survives_new_process(self):
        # Run in a subprocess, then run again in a new process — ledger should survive via file
        with tempfile.TemporaryDirectory() as td:
            ledger = f"{td}/state.db"
            code = (
                "from meridian.pipeline import run; "
                f"run(tickets_path='{BUNDLE_TICKETS}', out_dir='{td}/out', audit_dir='{td}/audit', "
                f"report_path='{td}/report.md', ledger_path='{ledger}')"
            )
            subprocess.run([sys.executable, "-c", code], check=True)
            h1 = hash_outputs(f"{td}/out", f"{td}/audit")
            # second process
            subprocess.run([sys.executable, "-c", code], check=True)
            h2 = hash_outputs(f"{td}/out", f"{td}/audit")
            self.assertEqual(h1, h2)
            # work_orders still 30
            wos = [json.loads(l) for l in (Path(td) / "out" / "work_orders.jsonl").read_text().splitlines() if l.strip()]
            self.assertEqual(len(wos), 30)

    def test_resume_after_kill9_exactly_once(self):
        # Simulate crash: start run in subprocess, kill it, then resume — exactly once
        with tempfile.TemporaryDirectory() as td:
            ledger = f"{td}/state.db"
            # First, do a normal run to populate ledger, then simulate a kill during a second run
            # by starting a subprocess that we kill quickly (it may or may not have written).
            # The key property is that after kill + resume, we still have exactly 30 WOs, no duplicates.
            code = (
                "import time; from meridian.pipeline import run; "
                f"run(tickets_path='{BUNDLE_TICKETS}', out_dir='{td}/out', audit_dir='{td}/audit', "
                f"report_path='{td}/report.md', ledger_path='{ledger}'); time.sleep(0.5)"
            )
            proc = subprocess.Popen([sys.executable, "-c", code])
            time.sleep(0.1)
            proc.kill()
            try:
                proc.wait(timeout=2)
            except Exception:
                pass
            # Resume
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=ledger)
            wos = [json.loads(l) for l in (Path(td) / "out" / "work_orders.jsonl").read_text().splitlines() if l.strip()]
            self.assertEqual(len(wos), 30)
            self.assertEqual(len({w["ticket_id"] for w in wos}), 30)
            h = hash_outputs(f"{td}/out", f"{td}/audit")
            # One more run should be identical
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=ledger)
            h2 = hash_outputs(f"{td}/out", f"{td}/audit")
            self.assertEqual(h, h2)
