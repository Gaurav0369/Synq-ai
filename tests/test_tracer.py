import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from meridian.pipeline import run

BUNDLE_TICKETS = Path("candidate_bundle/tickets.json")


def read_jsonl(path):
    return [json.loads(line)
            for line in Path(path).read_text(encoding="utf-8").splitlines()]


class TestTracerWorkOrder(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")

    def test_work_order_schema_and_content(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit")
            (wo,) = read_jsonl(Path(td) / "out" / "work_orders.jsonl")
        self.assertEqual(set(wo), {"work_order_id", "ticket_id",
                                   "vehicle_reg", "created_at", "citations"})
        self.assertEqual(wo["ticket_id"], "TKT-0027")  # first valid, file order
        self.assertEqual(wo["work_order_id"], "WO-TKT-0027")
        self.assertEqual(wo["vehicle_reg"], "UP40IM3144")  # fleet-master stored form (MF-037)
        self.assertEqual(set(wo["citations"]), {
            "candidate_bundle/tickets.json#TKT-0027",
            "candidate_bundle/fleet_master.csv#MF-037",
        })

    def test_exactly_one_work_order_despite_duplicates(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit")
            wos = read_jsonl(Path(td) / "out" / "work_orders.jsonl")
        self.assertEqual(len(wos), 1)


class TestAuditTrail(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")

    def test_audit_line_schema_and_steps(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit")
            lines = read_jsonl(Path(td) / "audit" / "audit.jsonl")
        self.assertEqual(len(lines), 3)  # 2 quarantined + 1 work order
        for line in lines:
            self.assertEqual(set(line), {"step", "ticket_id", "detail"})
        self.assertEqual({line["step"] for line in lines},
                         {"quarantined", "work_order_created"})


class TestDeterminism(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")

    def test_double_run_byte_identical(self):
        hashes = []
        for _ in range(2):
            with tempfile.TemporaryDirectory() as td:
                run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out",
                    audit_dir=f"{td}/audit")
                blob = b""
                for name in ("out/work_orders.jsonl", "out/quarantine.jsonl",
                             "audit/audit.jsonl"):
                    blob += (Path(td) / name).read_bytes()
                hashes.append(hashlib.sha256(blob).hexdigest())
        self.assertEqual(hashes[0], hashes[1])


if __name__ == "__main__":
    unittest.main()
