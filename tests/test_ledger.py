import hashlib
import json
import tempfile
import unittest
from pathlib import Path
import sqlite3

from meridian.pipeline import run
from meridian import ledger as ledger_mod

BUNDLE_TICKETS = Path("candidate_bundle/tickets.json")


def read_jsonl(path):
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


class TestLedger(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")

    def test_duplicate_ids_yield_single_work_order(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            wos = read_jsonl(Path(td) / "out" / "work_orders.jsonl")
        for dup in ("TKT-0009", "TKT-0020", "TKT-0024"):
            self.assertEqual(sum(1 for w in wos if w["ticket_id"] == dup), 1, dup)

    def test_first_record_wins_policy(self):
        # The kept WO must correspond to the first occurrence in file order (without "(sync copy)")
        raw = json.loads(BUNDLE_TICKETS.read_text(encoding="utf-8"))
        first_0020 = next(t for t in raw if t["ticket_id"] == "TKT-0020")
        self.assertNotIn("sync copy", first_0020["resolution_note"])
        second_0020 = [t for t in raw if t["ticket_id"] == "TKT-0020"][1]
        self.assertIn("sync copy", second_0020["resolution_note"])
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            wos = read_jsonl(Path(td) / "out" / "work_orders.jsonl")
            wo_0020 = next(w for w in wos if w["ticket_id"] == "TKT-0020")
            # WO should be from first occurrence: vehicle/dates same, but ensure ledger kept first hash
            con = sqlite3.connect(f"{td}/state.db")
            row = con.execute("SELECT source_hash FROM processed WHERE ticket_id='TKT-0020'").fetchone()
            con.close()
            self.assertEqual(row[0], ledger_mod.source_hash(first_0020))
            self.assertNotEqual(row[0], ledger_mod.source_hash(second_0020))

    def test_conflicting_duplicate_alerts_not_reprocessed(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            alerts = read_jsonl(Path(td) / "out" / "alerts.jsonl")
            dup_alerts = [a for a in alerts if a["code"] == "DUPLICATE_CONFLICT"]
            self.assertEqual(len(dup_alerts), 3)
            self.assertEqual({a["ticket_id"] for a in dup_alerts}, {"TKT-0009", "TKT-0020", "TKT-0024"})
            wos = read_jsonl(Path(td) / "out" / "work_orders.jsonl")
            self.assertEqual(len(wos), 30)
            # Rerun with same ledger — alerts still 3, WOs still 30
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            alerts2 = read_jsonl(Path(td) / "out" / "alerts.jsonl")
            wos2 = read_jsonl(Path(td) / "out" / "work_orders.jsonl")
            self.assertEqual(len([a for a in alerts2 if a["code"] == "DUPLICATE_CONFLICT"]), 3)
            self.assertEqual(len(wos2), 30)

    def test_ledger_writes_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            ledger_path = f"{td}/state.db"
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=ledger_path)
            con = sqlite3.connect(ledger_path)
            count1 = con.execute("SELECT COUNT(*) FROM processed").fetchone()[0]
            con.close()
            # second run should not increase row count
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=ledger_path)
            con = sqlite3.connect(ledger_path)
            count2 = con.execute("SELECT COUNT(*) FROM processed").fetchone()[0]
            con.close()
            self.assertEqual(count1, 30)
            self.assertEqual(count2, 30)
            # direct put with same key should be idempotent
            tid = "TKT-0001"
            h = ledger_mod.get(ledger_path, tid)["source_hash"]
            inserted = ledger_mod.put(ledger_path, tid, h, f"WO-{tid}", '{"dummy":1}', "2026-01-01T00:00:00")
            self.assertFalse(inserted)

    def test_work_order_count_equals_unique_valid(self):
        with tempfile.TemporaryDirectory() as td:
            summary = run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                          report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            wos = read_jsonl(Path(td) / "out" / "work_orders.jsonl")
        self.assertEqual(summary["valid"], 30)
        self.assertEqual(len(wos), 30)
        self.assertEqual(len({w["ticket_id"] for w in wos}), 30)
