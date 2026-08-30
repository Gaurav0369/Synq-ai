from datetime import date
import unittest

from meridian.select import HUB_DISTANCES, eligibility, hub_distance, select_replacement


def vehicle(mf, hub, bs="BS6", year="2021", heater="Yes", reg=None, status="Active"):
    return {"vehicle_id": mf, "home_hub": hub, "bs_stage": bs, "year": year,
            "engine_heater": heater, "registration_number": reg or f"REG-{mf}",
            "status": status}


V_LUCK_A = vehicle("MF-101", "Lucknow")  # origin hub vehicle
V_LUCK_B = vehicle("MF-102", "Lucknow")
V_DEL = vehicle("MF-201", "Delhi")
V_GUR = vehicle("MF-301", "Gurgaon")

INDEX = {v["vehicle_id"]: v for v in (V_LUCK_A, V_LUCK_B, V_DEL, V_GUR)}


class TestHubDistance(unittest.TestCase):
    def test_known_pair(self):
        self.assertEqual(hub_distance("Delhi", "Gurgaon"), 30)
        self.assertEqual(hub_distance("Gurgaon", "Delhi"), 30)  # symmetric

    def test_unknown_pair_is_far(self):
        self.assertEqual(hub_distance("Delhi", "Faridabad"), 10_000)

    def test_table_covers_main_hubs(self):
        for hub in ("Delhi", "Gurgaon", "Jaipur", "Lucknow", "Kanpur",
                    "Ludhiana", "Chandigarh", "Ambala", "Rudrapur"):
            self.assertIn(hub, {k[0] for k in HUB_DISTANCES}
                          | {k[1] for k in HUB_DISTANCES})


class TestEligibility(unittest.TestCase):
    def setUp(self):
        self.incident = {"vehicle": "REG-101", "origin_hub": "Lucknow",
                         "km_from_origin_hub": 20, "destination": "Kanpur",
                         "client": "Internal"}

    def test_active_bs6_no_history_eligible(self):
        ok, reasons = eligibility(V_LUCK_A, self.incident, {}, date(2026, 4, 1))
        self.assertTrue(ok)
        self.assertEqual(reasons, [])

    def test_incident_vehicle_itself_ineligible(self):
        inc = {"vehicle": V_LUCK_A["registration_number"], "origin_hub": "Lucknow",
               "km_from_origin_hub": 20, "destination": "Kanpur", "client": "Internal"}
        ok, reasons = eligibility(V_LUCK_A, inc, {}, date(2026, 4, 1))
        self.assertFalse(ok)
        self.assertIn("is the incident vehicle itself", reasons)

    def test_self_exclusion_is_reg_format_insensitive(self):
        # incident spells the reg differently from the fleet row — must still exclude
        inc = {"vehicle": "reg-mf-101", "origin_hub": "Lucknow",
               "km_from_origin_hub": 20, "destination": "Kanpur", "client": "Internal"}
        ok, _ = eligibility(V_LUCK_A, inc, {}, date(2026, 4, 1))
        self.assertFalse(ok)

    def test_orion_year_floor(self):
        inc = {"vehicle": "REG-101", "origin_hub": "Lucknow",
               "km_from_origin_hub": 20, "destination": "Kanpur",
               "client": "Orion Pharma"}
        ok, reasons = eligibility(vehicle("MF-500", "Lucknow", year="2019"),
                                  inc, {}, date(2026, 4, 1))
        self.assertFalse(ok)
        self.assertTrue(any("Orion" in r for r in reasons))

    def test_bs4_blocked_delhi_winter(self):
        inc = {"vehicle": "REG-101", "origin_hub": "Delhi", "km_from_origin_hub": 10,
               "destination": "Delhi", "client": "Internal"}
        ok, _ = eligibility(vehicle("MF-600", "Delhi", bs="BS4"),
                            inc, {}, date(2026, 1, 10))
        self.assertFalse(ok)

    def test_overdue_service_ineligible(self):
        from datetime import timedelta
        timelines = {"MF-101": {"last_service_date": date(2025, 1, 1)}}
        ok, reasons = eligibility(V_LUCK_A, self.incident, timelines, date(2026, 4, 1))
        self.assertFalse(ok)
        self.assertTrue(any("overdue" in r for r in reasons))


class TestSelectReplacement(unittest.TestCase):
    def test_within_50km_origin_sends_over_closer(self):
        incident = {"vehicle": "REG-101", "origin_hub": "Lucknow",
                    "km_from_origin_hub": 20, "destination": "Kanpur",
                    "client": "Internal"}
        res = select_replacement(incident, INDEX, {}, date(2026, 4, 1))
        self.assertEqual(res["decision"], "SELECTED")
        self.assertEqual(res["selected_home_hub"], "Lucknow")  # origin hub wins
        self.assertIn("ORIGIN_HUB", res["inputs_used"]["source"])
        self.assertEqual(res["selected_vehicle_id"], "MF-101")  # deterministic lowest id

    def test_51km_uses_nearest_eligible_hub(self):
        incident = {"vehicle": "REG-101", "origin_hub": "Lucknow",
                    "km_from_origin_hub": 51, "destination": "Kanpur",
                    "client": "Internal"}
        res = select_replacement(incident, INDEX, {}, date(2026, 4, 1))
        self.assertEqual(res["decision"], "SELECTED")
        self.assertIn("NEAREST_ELIGIBLE_HUB", res["inputs_used"]["source"])
        # nearest hub to Lucknow is Kanpur (70km); no Kanpur vehicle in fixture,
        # so nearest present is Delhi (500) — deterministic pick
        self.assertEqual(res["selected_home_hub"], "Delhi")

    def test_50_51_boundary(self):
        at50 = {"vehicle": "REG-101", "origin_hub": "Lucknow",
                "km_from_origin_hub": 50, "destination": "Kanpur", "client": "Internal"}
        at51 = {**at50, "km_from_origin_hub": 51}
        self.assertIn("ORIGIN_HUB",
                      select_replacement(at50, INDEX, {}, date(2026, 4, 1))["inputs_used"]["source"])
        self.assertIn("NEAREST_ELIGIBLE_HUB",
                      select_replacement(at51, INDEX, {}, date(2026, 4, 1))["inputs_used"]["source"])

    def test_no_candidate_outcome(self):
        assigned = {"MF-101", "MF-102", "MF-201", "MF-301"}
        incident = {"vehicle": "REG-101", "origin_hub": "Lucknow",
                    "km_from_origin_hub": 20, "destination": "Kanpur", "client": "Internal"}
        res = select_replacement(incident, INDEX, {}, date(2026, 4, 1), assigned=assigned)
        self.assertEqual(res["decision"], "NO_CANDIDATE")

    def test_assigned_excluded(self):
        incident = {"vehicle": "REG-101", "origin_hub": "Lucknow",
                    "km_from_origin_hub": 20, "destination": "Kanpur", "client": "Internal"}
        res = select_replacement(incident, INDEX, {}, date(2026, 4, 1),
                                 assigned={"MF-101"})
        self.assertEqual(res["selected_vehicle_id"], "MF-102")  # skips MF-101


if __name__ == "__main__":
    unittest.main()