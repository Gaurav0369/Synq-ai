import unittest
from pathlib import Path

from meridian.ingest import IngestError, load_tickets

BUNDLE_TICKETS = Path("candidate_bundle/tickets.json")


class TestIngest(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")

    def test_loads_all_records_in_file_order(self):
        tickets = load_tickets(BUNDLE_TICKETS)
        self.assertEqual(len(tickets), 35)
        self.assertEqual(tickets[0]["ticket_id"], "TKT-0027")

    def test_known_broken_records_present(self):
        ids = {t["ticket_id"] for t in load_tickets(BUNDLE_TICKETS)}
        self.assertLessEqual({"TKT-9101", "TKT-9102"}, ids)

    def test_queue_shape_matches_profiled_ground_truth(self):
        tickets = load_tickets(BUNDLE_TICKETS)
        counts = {}
        for t in tickets:
            counts[t["ticket_id"]] = counts.get(t["ticket_id"], 0) + 1
        expected = {f"TKT-{i:04d}": 1 for i in range(1, 31)}
        expected.update({"TKT-9101": 1, "TKT-9102": 1,
                         "TKT-0009": 2, "TKT-0020": 2, "TKT-0024": 2})
        self.assertEqual(counts, expected)


class TestIngestErrors(unittest.TestCase):
    def test_malformed_json_raises_clean_error(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "tickets.json"
            p.write_text("{not json", encoding="utf-8")
            with self.assertRaises(IngestError) as cm:
                load_tickets(p)
            self.assertIn("malformed JSON", str(cm.exception))

    def test_missing_file_raises_clean_error(self):
        with self.assertRaises(IngestError):
            load_tickets(Path("nope/missing.json"))

    def test_non_list_root_raises_clean_error(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "tickets.json"
            p.write_text('{"tickets": []}', encoding="utf-8")
            with self.assertRaises(IngestError):
                load_tickets(p)


if __name__ == "__main__":
    unittest.main()
