import unittest
from pathlib import Path

from meridian.identity import build_vehicle_index, normalize_reg, resolve_vehicle
from meridian.ingest import load_csv

FLEET = Path("candidate_bundle/fleet_master.csv")


class TestNormalizeReg(unittest.TestCase):
    def test_all_observed_formats_canonicalize_identically(self):
        variants = ["UP-40-IM-3144", "up40im3144", "UP 40 IM 3144", "UP40IM3144"]
        self.assertEqual({normalize_reg(v) for v in variants}, {"UP40IM3144"})

    def test_normalization_is_idempotent(self):
        self.assertEqual(normalize_reg(normalize_reg("UP-40-IM-3144")),
                         normalize_reg("UP-40-IM-3144"))

    def test_no_false_merge_of_similar_regs(self):
        self.assertNotEqual(normalize_reg("UP40IM3144"), normalize_reg("UP41IM3144"))

    def test_none_and_empty_stay_empty(self):
        self.assertEqual(normalize_reg(None), "")
        self.assertEqual(normalize_reg(""), "")


class TestVehicleIndex(unittest.TestCase):
    def setUp(self):
        if not FLEET.exists():
            self.skipTest("candidate bundle not present")
        self.index, self.absorbed, self.conflicts = build_vehicle_index(load_csv(FLEET))

    def test_profiled_shape(self):
        self.assertEqual(len(self.index), 100)      # 118 rows = 100 vehicles + 18 orphans
        self.assertEqual(len(self.absorbed), 18)
        self.assertEqual(len(self.conflicts), 3)

    def test_conflicts_are_exactly_the_three_year_disagreements(self):
        regs = {c["canonical_reg"] for c in self.conflicts}
        self.assertEqual(regs, {"RJ34GX8933", "CH42HD4155", "UP40IM3144"})
        for c in self.conflicts:
            self.assertIn("year", c["fields"])
            self.assertEqual(len(c["kept_vehicle_id"]), 6)  # kept row is the ID'd one

    def test_identified_row_wins_over_orphan(self):
        row = self.index["UP40IM3144"]
        self.assertEqual(row["vehicle_id"], "MF-037")
        self.assertEqual(row["year"], "2021")  # not the orphan's conflicting 2022

    def test_no_duplicate_vehicle_ids_in_kept_rows(self):
        ids = [r["vehicle_id"] for r in self.index.values() if r["vehicle_id"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_ticket_reg_formats_resolve(self):
        self.assertEqual(resolve_vehicle(self.index, "UP-40-IM-3144")["vehicle_id"], "MF-037")
        self.assertEqual(resolve_vehicle(self.index, "up86cm7252")["vehicle_id"], "MF-015")
        self.assertEqual(resolve_vehicle(self.index, "CH 40 BH 2290")["vehicle_id"], "MF-020")
        self.assertIsNone(resolve_vehicle(self.index, "hr??unknown"))


if __name__ == "__main__":
    unittest.main()
