"""Breakdown-to-resolution pipeline — tracer + identity (Phases B–C: I1–I6).

Load the queue, classify every record (structural then entity checks),
quarantine broken records with reasons, resolve vehicle/driver identity
against the fleet master and roster, emit exactly ONE work order for the
first valid ticket, and write the entity resolution report. Rules,
selection, and the exactly-once ledger thicken this slice in later phases —
output shapes and the determinism guarantee never change.
"""
from datetime import datetime
from pathlib import Path

from .audit import quarantined, work_order_created
from .identity import (build_vehicle_index, entity_report, normalize_reg,
                       resolve_vehicle)
from .ingest import load_csv, load_tickets
from .jsonl import write_jsonl
from .masking import get_salt, mask_pii_columns, mask_text
from .audit import write as write_audit

# Fields every structurally valid ticket must have (non-null, non-empty).
CRITICAL_FIELDS = (
    "vehicle",
    "origin_hub",
    "destination",
    "issue",
    "severity",
    "driver_id",
    "km_from_origin_hub",
)


def classify(ticket):
    """Return (status, reasons): status is 'valid' or 'broken'.

    Structural validation only — entity checks (unknown driver, unknown
    vehicle) belong to the identity phase (I5/I6), per one-concept-per-phase.
    """
    reasons = []
    missing = [f for f in CRITICAL_FIELDS if ticket.get(f) in (None, "")]
    if missing:
        reasons.append({"code": "MISSING_FIELD", "fields": missing})
    try:
        datetime.fromisoformat(ticket["created_at"])
    except (KeyError, TypeError, ValueError):
        reasons.append({"code": "BAD_DATE", "value": ticket.get("created_at")})
    return ("broken" if reasons else "valid", reasons)


def work_order_for(ticket, vehicle):
    """Work order with fleet-master identity and source citations (README schema)."""
    return {
        "work_order_id": f"WO-{ticket['ticket_id']}",
        "ticket_id": ticket["ticket_id"],
        "vehicle_reg": vehicle["registration_number"],
        "created_at": ticket["created_at"],
        "citations": [
            f"candidate_bundle/tickets.json#{ticket['ticket_id']}",
            f"candidate_bundle/fleet_master.csv#{vehicle['vehicle_id']}",
        ],
    }


def run(tickets_path="candidate_bundle/tickets.json",
        fleet_path="candidate_bundle/fleet_master.csv",
        drivers_path="candidate_bundle/drivers_roster.csv",
        report_path="reports/entity_resolution.md",
        out_dir="outputs", audit_dir="audit", dry_run=False,
        salt_path="state/pii_salt"):
    """Process the queue; return the run summary. Writes outputs unless dry_run."""
    salt = get_salt(salt_path)
    tickets = [{k: (mask_text(v, salt) if isinstance(v, str) else v)
                for k, v in ticket.items()}
               for ticket in load_tickets(tickets_path)]
    driver_ids = {d["driver_id"]
                  for d in mask_pii_columns(load_csv(drivers_path), salt)}
    index, absorbed, conflicts = build_vehicle_index(
        mask_pii_columns(load_csv(fleet_path), salt))

    valid, broken = [], []
    unknown_regs, unknown_drivers = [], []
    unresolved = 0
    for ticket in tickets:
        status, reasons = classify(ticket)
        reg = ticket.get("vehicle") or ""
        drv = ticket.get("driver_id") or ""
        vehicle = resolve_vehicle(index, reg) if reg else None
        known_driver = drv in driver_ids
        if reg and vehicle is None:
            unknown_regs.append((ticket["ticket_id"], reg))
        if drv and not known_driver:
            unknown_drivers.append((ticket["ticket_id"], drv))
        if status == "valid" and (vehicle is None or not known_driver):
            missing = [name for name, ok in (("vehicle", vehicle is not None),
                                             ("driver_id", known_driver)) if not ok]
            reasons.append({"code": "UNKNOWN_ENTITY", "fields": missing})
            status, unresolved = "broken", unresolved + 1
        if status == "valid":
            valid.append((ticket, vehicle))
        else:
            broken.append((ticket, reasons))

    summary = {
        "total": len(tickets),
        "valid": len(valid),
        "broken": len(broken),
        "unresolved_entities": unresolved,
        "duplicate_extra_occurrences": len(tickets) - len({t["ticket_id"] for t in tickets}),
    }
    if dry_run:
        return summary

    # Tracer contract: exactly one work order — the first valid ticket (I2).
    audit_lines = [quarantined(t["ticket_id"], reasons) for t, reasons in broken]
    work_orders = []
    if valid:
        ticket, vehicle = valid[0]
        work_order = work_order_for(ticket, vehicle)
        work_orders.append(work_order)
        audit_lines.append(work_order_created(work_order, {
            "vehicle_id": vehicle["vehicle_id"],
            "canonical_reg": normalize_reg(vehicle["registration_number"]),
        }))
    write_jsonl(Path(out_dir) / "work_orders.jsonl", work_orders)
    write_jsonl(
        Path(out_dir) / "quarantine.jsonl",
        ({"ticket_id": t["ticket_id"], "reasons": reasons} for t, reasons in broken),
    )
    write_audit(Path(audit_dir) / "audit.jsonl", audit_lines)

    report = entity_report(index, absorbed, conflicts, unknown_regs, unknown_drivers)
    Path(report_path).parent.mkdir(parents=True, exist_ok=True)
    Path(report_path).write_text(report, encoding="utf-8")
    return summary
