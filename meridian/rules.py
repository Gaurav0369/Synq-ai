"""Dispatcher rules engine — the transcript's rules as citable pure functions.

Every rule takes structured inputs and returns a decision dict:
    {rule_id, decision, rule_text, citations[], inputs_used}
All decision-making is deterministic code (DECISIONS.md D4); the LLM never
decides — it only ever composes language around these results.
"""
from datetime import date, datetime, time

from .enrich import brake_work_within_days, jugaad_locked

# --- season / geography (data, from the transcript) ---
DELHI_NCR = ("Delhi", "Gurgaon", "Faridabad", "Noida", "Ghaziabad")
WINTER_MONTHS = {1, 2, 10, 11, 12}          # Oct–Feb
HILL_DESTINATIONS = ("Rudrapur", "Nainital")
HILL_MONTHS = {1, 2, 11, 12}                # Nov–Feb
MONSOON_MONTHS = {7, 8, 9}
EAST_OF_LUCKNOW = ("Gorakhpur", "Varanasi", "Patna", "Kolkata")
SERVICE_INTERVAL_DAYS = 90                  # quarterly (email 21: "service can wait till next quarter")
SHAKTI_SLA_HOURS = 36                       # email 01: contract 48h is "legacy language"
VERTEX_GATE_HOUR = 18                       # email 09/10: Ludhiana gate closes 18:00 sharp
MONSOON_PAD = 1.20

CIT = {
    "R1": "dispatcher_interview.txt: 'October to February, no BS4 vehicle goes on "
          "any Delhi NCR route ... winter mein pollution restrictions'",
    "R2": "dispatcher_interview.txt: 'Rudrapur ... November to February ... must have "
          "an engine heater ... never send a vehicle on a hill route if it has had "
          "any brake work in the last thirty days'",
    "R3": "dispatcher_interview.txt: 'any vehicle that is more than 30 days past its "
          "due service date is grounded. It does not move, I don't care what the "
          "emergency is' (due = last service + 90 days, email 21)",
    "R4": "dispatcher_interview.txt: 'every jugaad of his is a seven day clock ... "
          "until then that vehicle does not leave its home region'",
    "R5": "dispatcher_interview.txt: 'If a vehicle breaks down within 50 kilometers "
          "of its origin hub, the replacement comes from the origin hub. Always.' "
          "Beyond 50 km, nearest hub with an eligible vehicle.",
    "R6": "emails/thread_01_shakti_sla.txt: 'our working window is 36 hours door to "
          "door ... The 48 hour line in the contract is legacy language'",
    "R7": "emails/thread_09_vertex_gate.txt: 'Gate closes 6 pm sharp' + "
          "dispatcher_interview.txt: 'deliver next morning at 8 ... never marked as "
          "a failed delivery. It is a scheduled morning delivery.'",
    "R8": "emails/thread_13_apex_rotation.txt: 'rotate vehicles after any incident' "
          "+ dispatcher_interview.txt: 'that same truck does not go back to Apex on "
          "the very next dispatch.'",
    "R9": "emails/thread_23_internal_monsoon.txt: 'July to September, for anything "
          "east of Lucknow, quote ETA with twenty percent padding'",
}


def _resp(rule_id, decision, rule_text, **inputs):
    return {"rule_id": rule_id, "decision": decision, "rule_text": rule_text,
            "citations": [CIT[rule_id]], "inputs_used": inputs}
def r1_bs6_gate(vehicle, destination, trip_date):
    """Oct–Feb + route touches Delhi NCR -> BS4 blocked (BS6 only)."""
    bs = (vehicle or {}).get("bs_stage", "")
    winter = trip_date.month in WINTER_MONTHS
    touches_ncr = destination in DELHI_NCR
    blocked = winter and touches_ncr and bs == "BS4"
    return _resp(
        "R1", "BLOCKED" if blocked else "ALLOWED",
        "No BS4 vehicle on any Delhi NCR route from October to February.",
        vehicle_id=(vehicle or {}).get("vehicle_id", ""), bs_stage=bs,
        destination=destination, trip_month=trip_date.month, touches_ncr=touches_ncr,
    )


def r2_hill_route(vehicle, destination, timeline, reference):
    """Nov–Feb hill route: need engine heater AND no brake work in last 30 days."""
    hill = destination in HILL_DESTINATIONS and reference.month in HILL_MONTHS
    reasons = []
    if hill:
        if (vehicle or {}).get("engine_heater", "").lower() != "yes":
            reasons.append("no engine heater")
        if brake_work_within_days(timeline, reference, 30):
            reasons.append("brake work within 30 days")
    return _resp(
        "R2", "BLOCKED" if reasons else "ALLOWED",
        "Nov-Feb hill routes require an engine heater and no brake work in 30 days.",
        vehicle_id=(vehicle or {}).get("vehicle_id", ""),
        destination=destination, reference=reference.isoformat(),
        block_reasons=reasons,
    )


def r3_grounded(vehicle, timeline, reference):
    """Overdue service (> due + 30 days past) -> grounded, no exceptions."""
    last = timeline.get("last_service_date")
    if last is None:
        return _resp("R3", "UNKNOWN",
                     "No service history — cannot establish overdue status.",
                     vehicle_id=(vehicle or {}).get("vehicle_id", ""))
    days_since = (reference - last).days
    overdue = days_since > SERVICE_INTERVAL_DAYS + 30
    return _resp(
        "R3", "GROUNDED" if overdue else "OK",
        "Any vehicle more than 30 days past its due service date is grounded.",
        vehicle_id=(vehicle or {}).get("vehicle_id", ""),
        last_service=last.isoformat(), days_since_service=days_since,
        service_interval_days=SERVICE_INTERVAL_DAYS, overdue=overdue,
    )


def r4_jugaad(vehicle, timeline, reference, destination):
    """Open jugaad: home region only until permanent repair (7-day clock)."""
    locked = jugaad_locked(timeline, reference)
    home = vehicle.get("home_hub", "")
    allowed_home = locked and destination == home
    return _resp(
        "R4",
        "ALLOWED_HOME" if allowed_home else ("BLOCKED_LONG_DISTANCE" if locked else "OK"),
        "A vehicle with an open jugaad may not leave its home region until permanent repair.",
        vehicle_id=vehicle.get("vehicle_id", ""),
        home_hub=home, destination=destination, lock="OPEN" if locked else "NONE",
    )


def r6_shakti_sla(client, window_hours):
    plan = SHAKTI_SLA_HOURS if client == "Shakti Cement" else window_hours
    return _resp(
        "R6", f"PLAN_{SHAKTI_SLA_HOURS}H" if client == "Shakti Cement" else "STANDARD",
        "Shakti is planned to 36 hours regardless of the 48-hour contract line.",
        client=client, contract_hours=48, plan_hours=plan)


def r7_vertex_gate(client, eta_datetime):
    if client != "Vertex Retail":
        return _resp("R7", "N/A", "Vertex gate rule applies only to Vertex Retail.",
                     client=client)
    late = eta_datetime.hour >= VERTEX_GATE_HOUR
    return _resp(
        "R7",
        "SCHEDULED_MORNING" if late else "SAME_DAY",
        "Vertex Ludhiana gate closes 18:00. After 18:00 hold at last halt, deliver "
        "08:00 as a scheduled morning delivery — never a failed attempt.",
        client=client, eta=eta_datetime.isoformat(), gate_hour=VERTEX_GATE_HOUR,
    )


def r8_apex_rotation(client, vehicle_reg, apex_incident_reg):
    if client != "Apex Chemicals":
        return _resp("R8", "N/A", "Apex rotation applies only to Apex Chemicals.",
                     client=client)
    rotate = apex_incident_reg == vehicle_reg
    return _resp(
        "R8",
        "ROTATE_DIFFERENT" if rotate else "OK",
        "A truck with an incident on an Apex run does not go on the next Apex dispatch.",
        client=client, vehicle_reg=vehicle_reg, incident_reg=apex_incident_reg,
    )


def r9_monsoon(client, destination, trip_date, eta_hours):
    apply = (trip_date.month in MONSOON_MONTHS and destination in EAST_OF_LUCKNOW)
    quoted = int(round(eta_hours * MONSOON_PAD)) if apply else eta_hours
    return _resp(
        "R9", "PAD_20PCT" if apply else "STANDARD",
        "Jul–Sep east of Lucknow: quote ETA padded by twenty percent upfront.",
        destination=destination, month=trip_date.month,
        eta_hours=eta_hours, quoted_hours=quoted,
    )


def evaluate_ticket(ticket, vehicle, timeline, apex_incident_reg):
    """Run every applicable rule for one resolved ticket; return decision list."""
    trip_date = date.fromisoformat(ticket["created_at"][:10])
    return [
        r1_bs6_gate(vehicle, ticket.get("destination", ""), trip_date),
        r2_hill_route(vehicle, ticket.get("destination", ""), timeline, trip_date),
        r3_grounded(vehicle, timeline, trip_date),
        r4_jugaad(vehicle, timeline, trip_date, ticket.get("destination", "")),
        r6_shakti_sla(ticket.get("client", ""), 48),
        r7_vertex_gate(ticket.get("client", ""),
                       datetime.combine(trip_date, time(hour=18))),
        r8_apex_rotation(ticket.get("client", ""),
                         (vehicle or {}).get("vehicle_id", ""), apex_incident_reg),
        r9_monsoon(ticket.get("client", ""), ticket.get("destination", ""),
                   trip_date, 44),
    ]