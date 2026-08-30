"""Audit trail (I2/I3): one line per step — what happened, to which ticket, why.

Builders keep audit record shape in exactly one place; `write` persists them.
"""
from .jsonl import write_jsonl


def quarantined(ticket_id, reasons):
    return {"step": "quarantined", "ticket_id": ticket_id, "detail": {"reasons": reasons}}


def work_order_created(work_order, resolution):
    return {
        "step": "work_order_created",
        "ticket_id": work_order["ticket_id"],
        "detail": {
            "work_order_id": work_order["work_order_id"],
            "rule": "TRACER",
            "data_ref": work_order["citations"],
            "vehicle_id": resolution["vehicle_id"],
            "canonical_reg": resolution["canonical_reg"],
        },
    }


def write(path, lines):
    write_jsonl(path, lines)
