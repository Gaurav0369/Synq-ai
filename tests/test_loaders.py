import unittest
from pathlib import Path

from meridian.ingest import (IngestError, iter_trips_csv, load_csv,
                             load_emails, load_tickets, load_xlsx)

BUNDLE = Path("candidate_bundle")


class TestLoaders(unittest.TestCase):
    def setUp(self):
        if not (BUNDLE / "tickets.json").exists():
            self.skipTest("candidate bundle not present")

    def test_fleet_and_roster_counts(self):
        fleet = load_csv(BUNDLE / "fleet_master.csv")
        roster = load_csv(BUNDLE / "drivers_roster.csv")
        self.assertEqual(len(fleet), 118)      # 100 vehicles + 18 orphans
        self.assertEqual(len(roster), 60)

    def test_trips_streamed_count(self):
        self.assertEqual(sum(1 for _ in iter_trips_csv(BUNDLE / "meridian_trips.csv")), 10000)

    def test_maintenance_xlsx_rows_and_header(self):
        rows = load_xlsx(BUNDLE / "maintenance_log.xlsx")
        self.assertEqual(len(rows), 250)
        self.assertEqual(set(rows[0]), {"date", "vehicle", "odometer_km",
                                        "mechanic", "notes"})

    def test_maintenance_temperature_hmm(self):
        """Row for ch40ik6238 carries a jugaad note (drives I9/I10)."""
        rows = load_xlsx(BUNDLE / "maintenance_log.xlsx")
        note = next(r["notes"] for r in rows if "ch40ik6238" in r["vehicle"].lower())
        self.assertIn("jugaad", note.lower())

    def test_xlsx_missing_file_raises(self):
        with self.assertRaises(IngestError):
            load_xlsx(Path("nope/missing.xlsx"))

    def test_emails_40_sorted_and_masked(self):
        messages = load_emails(BUNDLE / "emails", "unit-salt")
        self.assertEqual(len(messages), 40)
        self.assertTrue(messages[0]["file"].startswith("thread_01"))
        self.assertEqual(len({m["file"] for m in messages}), 40)
        # the planted personal number in thread_24 must be masked on load
        joined = "\n".join(m["text"] for m in messages)
        self.assertNotIn("93118 40522", joined)

    def test_tickets_still_load(self):
        self.assertEqual(len(load_tickets(BUNDLE / "tickets.json")), 35)


if __name__ == "__main__":
    unittest.main()