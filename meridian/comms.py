"""Comms — draft → approve → send (Phase H, I19).

Template-first, LLM polish cached (D4). PII-free by construction (masked at ingestion).
Pending drafts live in outputs/comms_pending.jsonl, sent in outputs/comms_sent.jsonl,
approvals tracked in state/state.db table comms_sent for exactly-once.
"""
import json
import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import llm as llm_mod
from .jsonl import write_jsonl
from .masking import find_pii


def _db(path="state/state.db"):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE IF NOT EXISTS comms_sent "
                "(message_id TEXT PRIMARY KEY, ticket_id TEXT, recipient TEXT, sent_at TEXT, approved_by TEXT)")
    con.commit()
    return con


def is_sent(db_path, ticket_id):
    con = _db(db_path)
    try:
        row = con.execute("SELECT 1 FROM comms_sent WHERE ticket_id=?", (ticket_id,)).fetchone()
        return row is not None
    finally:
        con.close()


def mark_sent(db_path, message_id, ticket_id, recipient, approved_by):
    con = _db(db_path)
    try:
        sent_at = datetime.now(timezone.utc).isoformat()
        con.execute("INSERT OR IGNORE INTO comms_sent VALUES (?,?,?,?,?)",
                    (message_id, ticket_id, recipient, sent_at, approved_by))
        con.commit()
        return sent_at
    finally:
        con.close()


def all_sent_ids(db_path):
    con = _db(db_path)
    try:
        rows = con.execute("SELECT ticket_id FROM comms_sent").fetchall()
        return {r[0] for r in rows}
    finally:
        con.close()


def build_body(work_order, ticket, vehicle):
    """Deterministic template — PII-free because inputs are already masked."""
    client = ticket.get("client", "Client")
    issue = ticket.get("issue", "issue")
    dest = ticket.get("destination", "")
    origin = ticket.get("origin_hub", "")
    # citations from work_order
    cites = ", ".join(work_order.get("citations", []))
    body = (f"Hello {client} team, vehicle {work_order.get('vehicle_reg')} "
            f"(ticket {work_order.get('ticket_id')}) reported '{issue}' "
            f"at {origin} → {dest}. Work order {work_order.get('work_order_id')} "
            f"created. Citations: {cites}.")
    # safety: ensure no raw PII slipped through
    if find_pii(body):
        # should never happen because inputs masked, but guard
        body = "Hello team, work order created. [PII masked]"
    return body


def polish_body(body, ticket_id, cfg=None):
    """LLM polish — cached, fallback to template if disabled or error."""
    prompt = f"Polish this logistics client message to be concise and professional, keep citations intact:\n{body}"
    try:
        _, polished, _ = llm_mod.complete(prompt, cfg=cfg)
        # PII guard on polished output
        if find_pii(polished):
            return body
        return polished.strip() or body
    except (llm_mod.LLMDisabledError, llm_mod.LLMError):
        return body
    except Exception:
        return body


def draft_for(work_order, ticket, vehicle, cfg=None, use_llm=True):
    body = build_body(work_order, ticket, vehicle)
    if use_llm:
        body = polish_body(body, work_order["ticket_id"], cfg=cfg)
    return {
        "message_id": f"MSG-{work_order['ticket_id']}",
        "ticket_id": work_order["ticket_id"],
        "recipient": ticket.get("client", "unknown"),
        "body": body,
        "citations": work_order.get("citations", []),
        "vehicle_reg": work_order.get("vehicle_reg", ""),
        "created_at": work_order.get("created_at", ""),
    }


def generate_pending(work_orders, tickets_by_id, vehicles_by_reg, out_path, db_path="state/state.db", cfg=None, use_llm=True):
    """Return pending drafts for work_orders not yet sent."""
    sent_ids = all_sent_ids(db_path)
    pending = []
    for wo in sorted(work_orders, key=lambda w: w["ticket_id"]):
        tid = wo["ticket_id"]
        if tid in sent_ids:
            continue
        ticket = tickets_by_id.get(tid, {})
        vehicle = vehicles_by_reg.get(wo.get("vehicle_reg", ""), {})
        draft = draft_for(wo, ticket, vehicle, cfg=cfg, use_llm=use_llm)
        # double guard PII
        assert not find_pii(draft["body"]), f"PII in draft {tid}"
        pending.append(draft)
    # write pending file
    write_jsonl(Path(out_path), sorted(pending, key=lambda x: x["ticket_id"]))
    return pending


def load_pending(path="outputs/comms_pending.jsonl"):
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def load_sent(path="outputs/comms_sent.jsonl"):
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def approve_pending(pending_path="outputs/comms_pending.jsonl", sent_path="outputs/comms_sent.jsonl",
                    db_path="state/state.db", approved_by="operator", approve_ids=None):
    """Move approved drafts from pending to sent. approve_ids=None means approve all; else list."""
    pending = load_pending(pending_path)
    sent = load_sent(sent_path)
    sent_ids = {s["ticket_id"] for s in sent}
    # also check db
    sent_ids |= all_sent_ids(db_path)
    new_sent = []
    remaining = []
    for draft in pending:
        tid = draft["ticket_id"]
        should_approve = (approve_ids is None) or (tid in approve_ids)
        # never resend
        if tid in sent_ids:
            continue
        if should_approve:
            sent_at = mark_sent(db_path, draft["message_id"], tid, draft["recipient"], approved_by)
            # also write to sent jsonl
            sent_record = {**draft, "approved_by": approved_by, "sent_at": sent_at}
            new_sent.append(sent_record)
        else:
            remaining.append(draft)
    # rewrite pending with remaining
    write_jsonl(Path(pending_path), sorted(remaining, key=lambda x: x["ticket_id"]))
    # append to sent file (read existing + new)
    all_sent = sent + new_sent
    write_jsonl(Path(sent_path), sorted(all_sent, key=lambda x: x["ticket_id"]))
    return {"approved": len(new_sent), "remaining": len(remaining)}
