"""Breakdown-to-resolution pipeline — tracer slice (Phase B: I1–I3).

Scope of this slice: load the queue, structurally classify every record,
quarantine broken records with reasons, and emit exactly ONE work order for
the first valid ticket in file order. Identity resolution, rules, selection,
and the exactly-once ledger thicken this slice in later phases — the shape of
the outputs and the determinism guarantee never change.
"""
from datetime import datetime
from pathlib import Path

from .audit import quarantined, work_order_created
from .ingest import load_tickets
from .jsonl import write_jsonl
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


def work_order_for(ticket):
    """Tracer-slice work order: pass-through identity + source citation."""
    return {
        "work_order_id": f"WO-{ticket['ticket_id']}",
        "ticket_id": ticket["ticket_id"],
        "vehicle_reg": ticket["vehicle"],
        "created_at": ticket["created_at"],
        "citations": [f"candidate_bundle/tickets.json#{ticket['ticket_id']}"],
    }


def run(tickets_path="candidate_bundle/tickets.json", out_dir="outputs",
        audit_dir="audit", dry_run=False):
    """Process the queue; return the run summary. Writes outputs unless dry_run."""
    tickets = load_tickets(tickets_path)
    valid, broken = [], []
    for ticket in tickets:
        status, reasons = classify(ticket)
        (valid if status == "valid" else broken).append((ticket, reasons))

    summary = {
        "total": len(tickets),
        "valid": len(valid),
        "broken": len(broken),
        "duplicate_extra_occurrences": len(tickets) - len({t["ticket_id"] for t in tickets}),
    }
    if dry_run:
        return summary

    # Tracer contract: exactly one work order — the first valid ticket (I2).
    work_orders = [work_order_for(valid[0][0])] if valid else []
    write_jsonl(Path(out_dir) / "work_orders.jsonl", work_orders)
    write_jsonl(
        Path(out_dir) / "quarantine.jsonl",
        ({"ticket_id": t["ticket_id"], "reasons": reasons} for t, reasons in broken),
    )
    write_audit(
        Path(audit_dir) / "audit.jsonl",
        [quarantined(t["ticket_id"], reasons) for t, reasons in broken]
        + [work_order_created(w) for w in work_orders],
    )
    return summary
