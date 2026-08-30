from datetime import date, time
import unittest

from meridian.rules import (evaluate_ticket, r1_bs6_gate, r2_hill_route,
                            r3_grounded, r4_jugaad, r6_shakti_sla,
                            r7_vertex_gate, r8_apex_rotation, r9_monsoon)

BS6 = {"vehicle_id": "MF-001", "bs_stage": "BS6", "engine_heater": "Yes",
       "home_hub": "Delhi", "status": "Active"}
BS4 = {"vehicle_id": "MF-002", "bs_stage": "BS4", "engine_heater": "No",
       "home_hub": "Delhi", "status": "Active"}


class TestR1WinterBs6(unittest.TestCase):
    def test_bs4_blocked_delhi_winter(self):
        d = r1_bs6_gate(BS4, "Delhi", date(2026, 1, 15))
        self.assertEqual(d["decision"], "BLOCKED")
        self.assertEqual(d["rule_id"], "R1")
        self.assertTrue(d["citations"])

    def test_bs4_allowed_delhi_summer(self):
        self.assertEqual(r1_bs6_gate(BS4, "Delhi", date(2026, 7, 15))["decision"],
                         "ALLOWED")

    def test_bs6_allowed_winter_delhi(self):
        self.assertEqual(r1_bs6_gate(BS6, "Delhi", date(2026, 1, 15))["decision"],
                         "ALLOWED")

    def test_bs4_allowed_winter_non_ncr(self):
        self.assertEqual(r1_bs6_gate(BS4, "Ludhiana", date(2026, 1, 15))["decision"],
                         "ALLOWED")


class TestR2Hill(unittest.TestCase):
    TL = {"last_brake_work_date": date(2026, 1, 10)}

    def test_hill_winter_no_heater_blocked(self):
        veh = {"vehicle_id": "MF-X", "engine_heater": "No"}
        d = r2_hill_route(veh, "Rudrapur", self.TL, date(2026, 12, 1))
        self.assertEqual(d["decision"], "BLOCKED")

    def test_hill_winter_heater_no_brake_ok(self):
        veh = {"vehicle_id": "MF-X", "engine_heater": "Yes"}
        d = r2_hill_route(veh, "Rudrapur", {"last_brake_work_date": date(2025, 11, 1)},
                          date(2026, 12, 1))
        self.assertEqual(d["decision"], "ALLOWED")

    def test_hill_blocks_recent_brake_work(self):
        veh = {"vehicle_id": "MF-X", "engine_heater": "Yes"}
        d = r2_hill_route(veh, "Nainital", self.TL, date(2026, 1, 15))
        self.assertEqual(d["decision"], "BLOCKED")
        self.assertIn("brake work within 30 days", d["inputs_used"]["block_reasons"])

    def test_brake_boundary_29_vs_31_days(self):
        veh = {"vehicle_id": "MF-X", "engine_heater": "Yes"}
        near = r2_hill_route(veh, "Rudrapur",
                             {"last_brake_work_date": date(2026, 1, 1)},
                             date(2026, 1, 30))  # 29 days
        self.assertEqual(near["decision"], "BLOCKED")
        far = r2_hill_route(veh, "Rudrapur",
                            {"last_brake_work_date": date(2026, 1, 1)},
                            date(2026, 2, 1))  # 31 days
        self.assertEqual(far["decision"], "ALLOWED")

    def test_hill_ok_in_summer(self):
        veh = {"vehicle_id": "MF-X", "engine_heater": "No"}
        self.assertEqual(r2_hill_route(veh, "Rudrapur", self.TL,
                                       date(2026, 6, 1))["decision"], "ALLOWED")


class TestR3Grounded(unittest.TestCase):
    def test_not_overdue_passes(self):
        tl = {"last_service_date": date(2026, 6, 1)}
        self.assertEqual(r3_grounded(BS6, tl, date(2026, 7, 1))["decision"], "OK")

    def test_overdue_grounded_despite_high_severity(self):
        tl = {"last_service_date": date(2025, 12, 1)}
        d = r3_grounded(BS6, tl, date(2026, 8, 1))
        self.assertEqual(d["decision"], "GROUNDED")  # grounds override emergencies

    def test_overdue_boundary_30_days_past_due(self):
        last = date(2026, 1, 1)
        due_plus_30 = date.fromordinal(last.toordinal() + 90 + 30)  # exactly 120 days
        self.assertEqual(r3_grounded(BS6, {"last_service_date": last},
                                     due_plus_30)["decision"], "OK")  # ">30", not ">=30"
        day_after = date.fromordinal(due_plus_30.toordinal() + 1)    # 121 days
        self.assertEqual(r3_grounded(BS6, {"last_service_date": last},
                                     day_after)["decision"], "GROUNDED")

    def test_no_history_unknown(self):
        self.assertEqual(r3_grounded(BS6, {}, date(2026, 1, 1))["decision"], "UNKNOWN")


class TestR4Jugaad(unittest.TestCase):
    def test_open_jugaad_blocks_long_distance(self):
        tl = {"open_jugaad": {"patch_date": date(2026, 1, 1),
                              "deadline": date(2026, 1, 8)}}
        d = r4_jugaad(BS6, tl, date(2026, 1, 5), "Jaipur")
        self.assertEqual(d["decision"], "BLOCKED_LONG_DISTANCE")

    def test_home_region_allowed(self):
        tl = {"open_jugaad": {"patch_date": date(2026, 1, 1),
                              "deadline": date(2026, 1, 8)}}
        d = r4_jugaad(BS6, tl, date(2026, 1, 5), "Delhi")
        self.assertEqual(d["decision"], "ALLOWED_HOME")

    def test_after_deadline_ok(self):
        tl = {"open_jugaad": {"patch_date": date(2026, 1, 1),
                              "deadline": date(2026, 1, 8)}}
        self.assertEqual(r4_jugaad(BS6, tl, date(2026, 1, 9), "Jaipur")["decision"],
                         "OK")


class TestClientRules(unittest.TestCase):
    def test_shakti_36h_not_48(self):
        d = r6_shakti_sla("Shakti Cement", 48)
        self.assertEqual(d["decision"], "PLAN_36H")
        self.assertEqual(d["inputs_used"]["plan_hours"], 36)
        self.assertEqual(d["inputs_used"]["contract_hours"], 48)

    def test_non_shakti_standard(self):
        self.assertEqual(r6_shakti_sla("Apex Chemicals", 48)["decision"], "STANDARD")

    def test_vertex_after_1800_holds_to_morning(self):
        d = r7_vertex_gate("Vertex Retail", time(18, 0))
        self.assertEqual(d["decision"], "SCHEDULED_MORNING")

    def test_vertex_1759_same_day(self):
        self.assertEqual(r7_vertex_gate("Vertex Retail", time(17, 59))["decision"],
                         "SAME_DAY")

    def test_apex_rotation_bans_next_dispatch(self):
        d = r8_apex_rotation("Apex Chemicals", "MF-001", "MF-001")
        self.assertEqual(d["decision"], "ROTATE_DIFFERENT")

    def test_apex_different_vehicle_allowed(self):
        self.assertEqual(r8_apex_rotation("Apex Chemicals", "MF-001", "MF-002")["decision"],
                         "OK")

    def test_monsoon_east_pads_20pct(self):
        d = r9_monsoon("Internal", "Gorakhpur", date(2026, 8, 1), 44)
        self.assertEqual(d["decision"], "PAD_20PCT")
        self.assertEqual(d["inputs_used"]["quoted_hours"], 53)  # 44 * 1.20

    def test_monsoon_west_unpadded(self):
        self.assertEqual(r9_monsoon("Internal", "Ludhiana", date(2026, 8, 1), 44)["decision"],
                         "STANDARD")

    def test_vertex_na_for_other_clients(self):
        self.assertEqual(r7_vertex_gate("Orion Pharma", time(19, 0))["decision"], "N/A")


class TestEvaluateTicket(unittest.TestCase):
    TICKET = {"ticket_id": "TKT-X", "created_at": "2026-04-15T10:00:00",
              "vehicle": "UP-40-IM-3144", "driver_id": "DRV-001",
              "origin_hub": "Delhi", "destination": "Ludhiana",
              "issue": "tyre burst", "severity": "LOW", "client": "Orion Pharma"}

    def test_all_eight_rules_run(self):
        decisions = evaluate_ticket(self.TICKET, BS6, {}, "")
        self.assertEqual(len(decisions), 8)
        self.assertEqual({d["rule_id"] for d in decisions},
                         {"R1", "R2", "R3", "R4", "R6", "R7", "R8", "R9"})

    def test_each_decision_carries_citations(self):
        for d in evaluate_ticket(self.TICKET, BS6, {}, ""):
            self.assertTrue(d["citations"])


if __name__ == "__main__":
    unittest.main()