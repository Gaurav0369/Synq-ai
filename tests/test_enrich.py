from datetime import date, timedelta
import unittest

from meridian.enrich import (brake_work_within_days, build_timelines,
                             jugaad_locked)
from meridian.ingest import load_xlsx
from meridian.identity import normalize_reg

BUNDLE = __import__("pathlib").Path("candidate_bundle")

SALT = "timeline-test-salt"


def rows_for(*rows):
    return list(rows)


class TestTimelineFacts(unittest.TestCase):
    def test_synthetic_timeline(self):
        rows = [
            {"date": "2026-05-01", "vehicle": "UP40IM3144", "odometer_km": "60000",
             "mechanic": "Ramesh", "notes": "brake pad naya lagwaya, repair kiya"},
            {"date": "2026-06-01", "vehicle": "UP40IM3144", "odometer_km": "60100",
             "mechanic": "Guddu", "notes": "radiator band kiya jugaad se, "
                                           "permanent repair baaki"},
            {"date": "2026-07-01", "vehicle": "UP40IM3144", "odometer_km": "60999",
             "mechanic": "Anand", "notes": "battery replaced. road test OK"},
        ]
        timelines = build_timelines(rows, SALT)
        t = timelines["UP40IM3144"]
        self.assertEqual(t["last_brake_work_date"], date(2026, 5, 1))
        self.assertIsNotNone(t["open_jugaad"])
        self.assertEqual(t["open_jugaad"]["patch_date"], date(2026, 6, 1))
        self.assertEqual(t["open_jugaad"]["deadline"], date(2026, 6, 8))  # +7
        self.assertEqual(t["odometer_current"], 60999)  # latest date wins
        self.assertTrue(brake_work_within_days(t, date(2026, 5, 20), 30))
        self.assertFalse(brake_work_within_days(t, date(2026, 7, 1), 30))
        self.assertFalse(jugaad_locked(t, date(2026, 6, 9)))   # after deadline: free
        self.assertTrue(jugaad_locked(t, date(2026, 6, 8)))    # on deadline: still locked

    def test_mechanic_column_masked(self):
        rows = [{"date": "2026-01-01", "vehicle": "UP40IM3144", "odometer_km": "1",
                 "mechanic": "Ramesh", "notes": "battery replaced"}]
        timelines = build_timelines(rows, SALT)
        # mechanic cell is masked away by column policy before ever reaching a note
        self.assertTrue(all(r["note"].startswith("battery") for t in timelines.values()
                            for r in t["rows"]))

    def test_odometer_conflict_listed(self):
        rows = [
            {"date": "2026-01-01", "vehicle": "CH12AB3456", "odometer_km": "100",
             "mechanic": "A", "notes": "battery replaced"},
            {"date": "2026-02-01", "vehicle": "CH12AB3456", "odometer_km": "900",
             "mechanic": "B", "notes": "battery replaced"},
        ]
        t = build_timelines(rows, SALT)["CH12AB3456"]
        self.assertEqual(t["odometer_current"], 900)          # latest wins
        self.assertEqual(t["odometer_conflicts"], [100, 900])  # both kept, D5


class TestRealMaintenance(unittest.TestCase):
    def setUp(self):
        if not (BUNDLE / "maintenance_log.xlsx").exists():
            self.skipTest("candidate bundle not present")

    def test_real_jugaad_deadline(self):
        rows = load_xlsx(BUNDLE / "maintenance_log.xlsx")
        t = build_timelines(rows, SALT).get(normalize_reg("ch40ik6238"))
        self.assertIsNotNone(t)
        self.assertIsNotNone(t["open_jugaad"])
        self.assertEqual((t["open_jugaad"]["deadline"]
                          - t["open_jugaad"]["patch_date"]).days, 7)

    def test_some_vehicle_has_brake_history(self):
        rows = load_xlsx(BUNDLE / "maintenance_log.xlsx")
        timelines = build_timelines(rows, SALT)
        any_brake = any(t["last_brake_work_date"] for t in timelines.values())
        self.assertTrue(any_brake)

    def test_mechanic_values_absent_after_mask(self):
        rows = load_xlsx(BUNDLE / "maintenance_log.xlsx")
        raw_mechanics = {r.get("mechanic", "") for r in rows if r.get("mechanic")}
        timelines = build_timelines(rows, SALT)
        blob = "".join(r["note"] for t in timelines.values() for r in t["rows"])
        for m in raw_mechanics:
            if len(m) >= 3:
                self.assertNotIn(m, blob)


if __name__ == "__main__":
    unittest.main()