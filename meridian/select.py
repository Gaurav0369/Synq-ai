"""Replacement selection (R5) — origin-within-50km vs nearest eligible hub.

The transcript's "rule overrides the obvious choice": within 50 km of the
origin hub the origin hub sends — even when another hub is geographically
closer — because small-hub trucks are reserved for premium clients. Beyond
50 km, the nearest hub with an eligible vehicle supplies.

Distances between hubs are an explicit DATA table (approximate road km,
documented approximation for candidate ordering — not asserted as GPS truth).
"""
from .enrich import brake_work_within_days, jugaad_locked
from .identity import normalize_reg
from .rules import (CIT, HILL_DESTINATIONS, HILL_MONTHS,
                    r1_bs6_gate)

WINDOW_KM = 50
ORION_MIN_YEAR = 2020

# Approximate road distances (km) between Meridian hubs — data table (R5).
HUB_DISTANCES = {
    ("Delhi", "Gurgaon"): 30, ("Delhi", "Jaipur"): 280, ("Delhi", "Ambala"): 200,
    ("Delhi", "Chandigarh"): 250, ("Delhi", "Ludhiana"): 310, ("Delhi", "Kanpur"): 440,
    ("Delhi", "Lucknow"): 500, ("Delhi", "Rudrapur"): 260,
    ("Gurgaon", "Jaipur"): 260, ("Gurgaon", "Ambala"): 230, ("Gurgaon", "Chandigarh"): 300,
    ("Gurgaon", "Ludhiana"): 340, ("Gurgaon", "Kanpur"): 470, ("Gurgaon", "Lucknow"): 530,
    ("Gurgaon", "Rudrapur"): 290,
    ("Jaipur", "Ambala"): 460, ("Jaipur", "Chandigarh"): 510, ("Jaipur", "Ludhiana"): 560,
    ("Jaipur", "Kanpur"): 620, ("Jaipur", "Lucknow"): 680, ("Jaipur", "Rudrapur"): 640,
    ("Ambala", "Chandigarh"): 60, ("Ambala", "Ludhiana"): 140, ("Ambala", "Kanpur"): 560,
    ("Ambala", "Lucknow"): 640, ("Ambala", "Rudrapur"): 240,
    ("Chandigarh", "Ludhiana"): 100, ("Chandigarh", "Kanpur"): 610,
    ("Chandigarh", "Lucknow"): 690, ("Chandigarh", "Rudrapur"): 290,
    ("Ludhiana", "Kanpur"): 650, ("Ludhiana", "Lucknow"): 730, ("Ludhiana", "Rudrapur"): 390,
    ("Kanpur", "Lucknow"): 70, ("Kanpur", "Rudrapur"): 330,
    ("Lucknow", "Rudrapur"): 260,
}


def hub_distance(hub_a, hub_b):
    key = tuple(sorted((hub_a, hub_b)))
    return HUB_DISTANCES.get(key, 10_000)  # unknown pair: far (never beats a known hub)


def _vehicle_year(vehicle):
    try:
        return int(vehicle.get("year") or 0)
    except (TypeError, ValueError):
        return 0
def eligibility(vehicle, incident, timelines, trip_date):
    """Return (eligible, reasons) for one candidate vehicle.

    Stack (transcript + client rules): Active + BS6-in-Delhi-winter (R1) +
    heater/no-recent-brake on hills (R2) + not overdue (R3) + no open jugaad
    (R4) + Orion year floor + not the incident vehicle + not already assigned.
    """
    reasons = []
    if vehicle.get("status", "").lower() != "active":
        reasons.append("not active")
    if r1_bs6_gate(vehicle, incident.get("destination", ""), trip_date)["decision"] == "BLOCKED":
        reasons.append("BS stage blocked on route (R1)")
    hill = (incident.get("destination") in HILL_DESTINATIONS
            and trip_date.month in HILL_MONTHS)
    if hill:
        if vehicle.get("engine_heater", "").lower() != "yes":
            reasons.append("no heater for hill route (R2)")
        timeline = timelines.get(vehicle.get("vehicle_id", ""))
        if timeline and brake_work_within_days(timeline, trip_date, 30):
            reasons.append("brake work within 30 days (R2)")
    timeline = timelines.get(vehicle.get("vehicle_id", ""))
    if timeline:
        last = timeline.get("last_service_date")
        if last is not None and (trip_date - last).days > 90 + 30:
            reasons.append("overdue service (R3)")
        if jugaad_locked(timeline, trip_date):
            reasons.append("open jugaad (R4)")
    if incident.get("client") == "Orion Pharma" and _vehicle_year(vehicle) < ORION_MIN_YEAR:
        reasons.append(f"Orion requires >= {ORION_MIN_YEAR} (pharma)")
    if normalize_reg(vehicle.get("registration_number", "")) == \
            normalize_reg(incident.get("vehicle", "")):
        reasons.append("is the incident vehicle itself")
    return (not reasons, reasons)


def select_replacement(incident, vehicle_index, timelines, trip_date, assigned=()):
    """Pick one replacement vehicle per R5; return a decision-shaped dict.

    Within 50 km the origin hub supplies (override nearest — the transcript's
    "obvious choice" reversal); beyond 50 km the nearest eligible hub supplies.
    Explicit NO_CANDIDATE rather than ever crashing.
    """
    origin = incident.get("origin_hub", "")
    try:
        km = float(incident.get("km_from_origin_hub") or 0)
    except (TypeError, ValueError):
        km = 0.0
    candidates = []
    for vehicle in vehicle_index.values():
        ok, reasons = eligibility(vehicle, incident, timelines, trip_date)
        if ok and vehicle["vehicle_id"] not in assigned:
            candidates.append((hub_distance(origin, vehicle.get("home_hub", "")), vehicle))

    if km <= WINDOW_KM:
        pool = [c for c in candidates if c[1].get("home_hub") == origin]
        source = f"ORIGIN_HUB (<={WINDOW_KM}km): {origin}"
    else:
        pool = list(candidates)
        source = f"NEAREST_ELIGIBLE_HUB (>{WINDOW_KM}km)"

    pool.sort(key=lambda c: (c[0], c[1]["vehicle_id"]))
    if not pool:
        return {"rule_id": "R5", "decision": "NO_CANDIDATE", "rule_text": CIT["R5"],
                "citations": [CIT["R5"]],
                "inputs_used": {"origin_hub": origin, "km_from_origin": km,
                                "eligible_count": len(candidates), "source": source},
                "candidate_vehicle_ids": []}
    winner = pool[0][1]
    return {
        "rule_id": "R5", "decision": "SELECTED", "rule_text": CIT["R5"],
        "citations": [CIT["R5"]],
        "inputs_used": {"origin_hub": origin, "km_from_origin": km, "source": source,
                        "eligible_count": len(candidates)},
        "candidate_vehicle_ids": [v["vehicle_id"] for _, v in pool],
        "selected_vehicle_id": winner["vehicle_id"],
        "selected_home_hub": winner.get("home_hub", ""),
    }