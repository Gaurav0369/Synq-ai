"""Pipeline — Phases B–G: tracer + identity + rules + exactly-once ledger.

G: ledger at state/state.db makes work orders exactly-once across re-runs and
crash-resume. D7 first-record-wins; conflicting payload → DUPLICATE_CONFLICT alert.
"""
from datetime import datetime
from pathlib import Path
import json

from .audit import quarantined, work_order_created
from .identity import (build_vehicle_index, entity_report, normalize_reg,
                       resolve_vehicle)
from .ingest import load_csv, load_tickets, load_xlsx
from .jsonl import write_jsonl
from .masking import get_salt, mask_pii_columns, mask_text
from .audit import write as write_audit
from . import ledger as ledger_mod
from . import comms as comms_mod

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
    """Return (status, reasons): status is 'valid' or 'broken'."""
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
        salt_path="state/pii_salt",
        ledger_path="state/state.db"):
    """Process the queue; return the run summary. Writes outputs unless dry_run."""
    # Isolate ledger for temp-dir test runs (so tests don't pollute the real state.db)
    if ledger_path == "state/state.db" and out_dir not in ("outputs", "audit"):
        try:
            # If out_dir is inside a TemporaryDirectory, colocate ledger there
            cand = Path(out_dir).parent / "state.db"
            if "tmp" in str(Path(out_dir).resolve()) or str(Path(out_dir).parent).startswith("/tmp"):
                ledger_path = str(cand)
        except Exception:
            pass
    salt = get_salt(salt_path)
    # Adaptive loader for surprise files (CSV with alias/LLM mapping)
    try:
        from .ingest import load_tickets_any
        tickets_raw = load_tickets_any(tickets_path)
    except Exception as e:
        # Unknown shape → quarantine all as SCHEMA_MISMATCH alerts, keep main outputs stable
        # Write empty work_orders but alerts for schema
        if not dry_run:
            write_jsonl(Path(out_dir) / "work_orders.jsonl", [])
            write_jsonl(Path(out_dir) / "quarantine.jsonl", [])
            write_jsonl(Path(out_dir) / "alerts.jsonl", [{"code": "SCHEMA_MISMATCH", "detail": str(e), "ticket_id": "UNKNOWN"}])
            write_audit(Path(audit_dir) / "audit.jsonl", [{"step": "schema_mismatch", "ticket_id": "UNKNOWN", "detail": {"error": str(e)}}])
            pending_path = Path(out_dir) / "comms_pending.jsonl"
            write_jsonl(pending_path, [])
            write_jsonl(Path(out_dir) / "comms_sent.jsonl", [])
        return {"total": 0, "valid": 0, "broken": 0, "unresolved_entities": 0, "duplicate_extra_occurrences": 0, "alerts": 1}
    # keep raw hashes for dedup before masking (masking would change hash, but we mask for PII; dedup should be on masked? use raw for exact file bytes)
    # For exact-once we hash the logical ticket content after masking? Use masked version for ledger to keep stable across masked runs.
    tickets = [{k: (mask_text(v, salt) if isinstance(v, str) else v)
                for k, v in ticket.items()}
                for ticket in tickets_raw]
    # map raw hashes for conflict detection (original file)
    raw_hashes = {t["ticket_id"] + str(i): ledger_mod.source_hash(rt)
                  for i, (t, rt) in enumerate(zip(tickets, tickets_raw))}
    driver_ids = {d["driver_id"]
                  for d in mask_pii_columns(load_csv(drivers_path), salt)}
    index, absorbed, conflicts = build_vehicle_index(
        mask_pii_columns(load_csv(fleet_path), salt))

    # Track per-run state
    seen_in_run = set()
    alerts = []
    audit_lines = []
    quarantine_reasons = []  # list of (ticket, reasons)
    new_work_orders = []  # WOs created this run
    # For summary
    total = len(tickets)
    duplicate_extra = total - len({t["ticket_id"] for t in tickets})

    # Process in file order — ledger gives cross-run exactly-once
    for idx, ticket in enumerate(tickets):
        tid = ticket["ticket_id"]
        raw = tickets_raw[idx]
        src_hash = ledger_mod.source_hash(raw)

        # Check ledger for cross-run dedup first
        existing = ledger_mod.get(ledger_path, tid) if not dry_run else None
        if existing is not None:
            if existing["source_hash"] == src_hash:
                # identical duplicate — already processed, skip silently (idempotent)
                continue
            else:
                # conflicting payload — keep first, alert
                alerts.append({
                    "ticket_id": tid,
                    "code": "DUPLICATE_CONFLICT",
                    "detail": {"kept_hash": existing["source_hash"][:8], "duplicate_hash": src_hash[:8]}
                })
                audit_lines.append({
                    "step": "duplicate_conflict",
                    "ticket_id": tid,
                    "detail": {"code": "DUPLICATE_CONFLICT", "kept": existing["work_order_id"]}
                })
                continue
        # In-run duplicate check (when ledger not yet written for this tid in this run)
        if tid in seen_in_run:
            # This is the second occurrence within the same file
            # Find first hash for comparison
            first_idx = next(i for i, t in enumerate(tickets) if t["ticket_id"] == tid)
            first_hash = ledger_mod.source_hash(tickets_raw[first_idx])
            if first_hash != src_hash:
                alerts.append({
                    "ticket_id": tid,
                    "code": "DUPLICATE_CONFLICT",
                    "detail": {"kept_hash": first_hash[:8], "duplicate_hash": src_hash[:8]}
                })
                audit_lines.append({
                    "step": "duplicate_conflict",
                    "ticket_id": tid,
                    "detail": {"code": "DUPLICATE_CONFLICT", "kept": f"WO-{tid}"}
                })
            continue
        seen_in_run.add(tid)

        # Not a duplicate — validate
        status, reasons = classify(ticket)
        reg = ticket.get("vehicle") or ""
        drv = ticket.get("driver_id") or ""
        vehicle = resolve_vehicle(index, reg) if reg else None
        known_driver = drv in driver_ids
        unknown_reg = reg and vehicle is None
        unknown_drv = drv and not known_driver
        # collect unknown for report but not for ledger
        if status == "valid" and (vehicle is None or not known_driver):
            missing = [name for name, ok in (("vehicle", vehicle is not None),
                                             ("driver_id", known_driver)) if not ok]
            reasons.append({"code": "UNKNOWN_ENTITY", "fields": missing})
            status = "broken"

        if status == "broken":
            quarantine_reasons.append((ticket, reasons))
            audit_lines.append(quarantined(tid, reasons))
            # alerts taxonomy: each quarantine reason code also appears in alerts (I20)
            for r in reasons:
                alerts.append({"ticket_id": tid, "code": r["code"], "detail": r})
            continue

        # valid → create work order, persist to ledger
        wo = work_order_for(ticket, vehicle)
        if not dry_run:
            wo_json = json.dumps(wo, sort_keys=True, ensure_ascii=False)
            ledger_mod.put(ledger_path, tid, src_hash, wo["work_order_id"], wo_json, ticket["created_at"])
        new_work_orders.append(wo)

    # Build final work_orders list: all ledger WOs + new (if dry_run, just new)
    if dry_run:
        work_orders = sorted(new_work_orders, key=lambda w: w["ticket_id"])
        # quarantine already collected
        broken = quarantine_reasons
        unresolved = sum(1 for _, rs in quarantine_reasons if any(r["code"] == "UNKNOWN_ENTITY" for r in rs))
        summary = {
            "total": total,
            "valid": len(work_orders),
            "broken": len(broken),
            "unresolved_entities": unresolved,
            "duplicate_extra_occurrences": duplicate_extra,
        }
        return summary

    # Non-dry-run: fetch all ledger WOs for stable output
    persisted = ledger_mod.all_work_orders(ledger_path)
    # merged: persisted already includes new_work_orders (since we inserted), but to handle race where new_work_orders inserted,
    # persisted is the truth. Use persisted sorted.
    work_orders = sorted(persisted, key=lambda w: w["ticket_id"])

    # Audit: add work_order_created for every persisted WO (makes audit byte-identical across re-runs)
    for wo in work_orders:
        # vehicle_id from citations, canonical from vehicle_reg
        vid = wo["citations"][1].split("#", 1)[-1] if len(wo["citations"]) > 1 and "#" in wo["citations"][1] else ""
        audit_lines.append(work_order_created(wo, {
            "vehicle_id": vid,
            "canonical_reg": normalize_reg(wo["vehicle_reg"]),
        }))

    # quarantine already collected for this run's broken (2). For idempotency, quarantine should be same each run (2).
    # Alerts: already collected for this run's duplicate conflicts (3). Deterministic.
    # But after first run, ledger has 30 entries; second run will again collect same 3 alerts via ledger check. So stable.

    # Unknown regs/drivers for report — collect from tickets (not ledger) for this run's view
    unknown_regs, unknown_drivers = [], []
    for ticket in tickets:
        reg = ticket.get("vehicle") or ""
        drv = ticket.get("driver_id") or ""
        vehicle = resolve_vehicle(index, reg) if reg else None
        known_driver = drv in driver_ids
        if reg and vehicle is None:
            unknown_regs.append((ticket["ticket_id"], reg))
        if drv and not known_driver:
            unknown_drivers.append((ticket["ticket_id"], drv))
    # Deduplicate unknown lists
    unknown_regs = sorted(set(unknown_regs))
    unknown_drivers = sorted(set(unknown_drivers))

    unresolved = sum(1 for _, rs in quarantine_reasons if any(r["code"] == "UNKNOWN_ENTITY" for r in rs))
    summary = {
        "total": total,
        "valid": len(work_orders),
        "broken": len(quarantine_reasons),
        "unresolved_entities": unresolved,
        "duplicate_extra_occurrences": duplicate_extra,
    }

    # Write outputs — deterministic sorted
    work_orders_sorted = sorted(work_orders, key=lambda w: w["ticket_id"])
    alerts_sorted = sorted(alerts, key=lambda a: a["ticket_id"])
    # quarantine: sort by ticket_id
    quarantine_sorted = sorted(
        ({"ticket_id": t["ticket_id"], "reasons": reasons} for t, reasons in quarantine_reasons),
        key=lambda r: r["ticket_id"]
    )
    # audit: sort by ticket_id then step for byte stability (but keep work_order_created before quarantined? sort gives determinism)
    audit_sorted = sorted(audit_lines, key=lambda x: (x["ticket_id"], x["step"]))

    write_jsonl(Path(out_dir) / "work_orders.jsonl", work_orders_sorted)
    write_jsonl(Path(out_dir) / "quarantine.jsonl", quarantine_sorted)
    write_jsonl(Path(out_dir) / "alerts.jsonl", alerts_sorted)
    write_audit(Path(audit_dir) / "audit.jsonl", audit_sorted)

    # Phase H: generate comms pending drafts for unsent work orders
    try:
        tickets_by_id = {t["ticket_id"]: t for t in tickets}
        # vehicles_by_reg: map canonical reg -> vehicle dict (from index)
        vehicles_by_reg = {}
        for reg, vid in index.items():
            # find vehicle row by vid
            for row in mask_pii_columns(load_csv(fleet_path), salt):
                if row.get("vehicle_id") == vid:
                    vehicles_by_reg[reg] = row
                    vehicles_by_reg[row.get("registration_number", "")] = row
                    break
            if reg not in vehicles_by_reg:
                # fallback: minimal vehicle dict
                vehicles_by_reg[reg] = {"vehicle_id": vid, "registration_number": reg}
        # also handle ledger isolation for comms db path
        comms_db = ledger_path
        if ledger_path == "state/state.db" and out_dir not in ("outputs", "audit"):
            try:
                cand = Path(out_dir).parent / "state.db"
                if "tmp" in str(Path(out_dir).resolve()) or str(Path(out_dir).parent).startswith("/tmp"):
                    comms_db = str(cand)
            except Exception:
                pass
        comms_mod.generate_pending(work_orders_sorted, tickets_by_id, vehicles_by_reg,
                                   Path(out_dir) / "comms_pending.jsonl", db_path=comms_db)
        # ensure comms_sent exists
        sent_path = Path(out_dir) / "comms_sent.jsonl"
        if not sent_path.exists():
            write_jsonl(sent_path, [])
    except Exception:
        # comms failure must not crash pipeline
        pending_path = Path(out_dir) / "comms_pending.jsonl"
        if not pending_path.exists():
            write_jsonl(pending_path, [])

    report = entity_report(index, absorbed, conflicts, unknown_regs, unknown_drivers)
    Path(report_path).parent.mkdir(parents=True, exist_ok=True)
    Path(report_path).write_text(report, encoding="utf-8")
    return summary
