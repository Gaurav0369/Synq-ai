"""Entity resolution (Phase C: I4–I6).

Canonical registration keys, the vehicle index built from fleet_master
(ID'd rows beat orphan rows — DECISIONS.md D5), and the hour-3
entity-resolution report. Deterministic: same inputs, same bytes.
"""

# Fields compared when an orphan row is absorbed into an identified row.
# A disagreement on any of these (both values present, values differ) is a
# recorded conflict — never a silent merge.
COMPARE_FIELDS = ("model", "year", "bs_stage", "engine_heater", "home_hub",
                  "capacity_tonnes")


def normalize_reg(raw):
    """Canonical registration: uppercase, alphanumeric only.

    'UP-40-IM-3144', 'up40im3144', 'UP 40 IM 3144' -> 'UP40IM3144'.
    """
    return "".join(ch for ch in (raw or "").upper() if ch.isalnum())


def _diffs(kept, other):
    """Fields where both rows have a value and the values disagree."""
    return {f: [kept[f], other[f]] for f in COMPARE_FIELDS
            if kept.get(f) and other.get(f) and kept[f] != other[f]}


def _conflict(reg, kept, other):
    return {
        "canonical_reg": reg,
        "kept_vehicle_id": kept["vehicle_id"],
        "other_row": {f: other.get(f, "") for f in ("vehicle_id", "year", "model")},
        "fields": _diffs(kept, other),
    }


def build_vehicle_index(fleet_rows):
    """Group fleet rows by canonical registration and resolve each group.

    Returns (index, absorbed, conflicts):
      index     canonical_reg -> kept row (the single truth for that vehicle)
      absorbed  orphan rows (blank vehicle_id) merged into an identified row
      conflicts kept-vs-absorbed disagreements, both values preserved
    """
    grouped = {}
    for row in fleet_rows:
        reg = normalize_reg(row.get("registration_number"))
        if reg:
            grouped.setdefault(reg, []).append(row)

    index, absorbed, conflicts = {}, [], []
    for reg, rows in grouped.items():
        identified = [r for r in rows if r.get("vehicle_id")]
        orphans = [r for r in rows if not r.get("vehicle_id")]
        if identified:
            # D5 rule 1: an identified row always beats an orphan.
            # D5 rule 2: two identified rows -> lower vehicle_id wins (deterministic).
            kept = min(identified, key=lambda r: r["vehicle_id"])
        else:
            kept = orphans.pop(0)  # reg known only from orphans: first in file order
        for other in identified:
            if other is not kept:
                conflicts.append(_conflict(reg, kept, other))
        for orphan in orphans:
            if _diffs(kept, orphan):
                conflicts.append(_conflict(reg, kept, orphan))
            absorbed.append(orphan)
        index[reg] = kept
    return index, absorbed, conflicts


def resolve_vehicle(index, raw_reg):
    """Return the kept fleet row for a raw ticket registration, or None."""
    return index.get(normalize_reg(raw_reg))


def entity_report(index, absorbed, conflicts, unknown_regs, unknown_drivers):
    """Render reports/entity_resolution.md — the hour-3 artifact."""
    lines = [
        "# Entity Resolution Report",
        "",
        "Generated deterministically by the meridian pipeline — same inputs, same bytes.",
        "",
        "## Overview",
        f"- Distinct vehicles (canonical registrations): **{len(index)}**",
        f"- Orphan fleet rows absorbed into identified rows: **{len(absorbed)}**",
        f"- Conflicts recorded (both values kept, resolution documented): **{len(conflicts)}**",
        "",
        "## Precedence rules (DECISIONS.md D5)",
        "1. Fleet rows **with** `vehicle_id` beat orphan rows (blank `vehicle_id`) "
        "for the same canonical registration.",
        "2. If two identified rows ever share a registration, the lower `vehicle_id` "
        "wins (deterministic tie-break).",
        "3. Any disagreement between the kept row and an absorbed row is recorded "
        "as a conflict below — **never silently merged**.",
        "4. Workshop odometer beats yard-check odometer in the maintenance log "
        "(client email, thread 22).",
        "",
        "## Conflicts",
    ]
    if conflicts:
        for c in conflicts:
            detail = ", ".join(f"{f}: {v[0]} vs {v[1]}" for f, v in c["fields"].items())
            lines.append(f"- `{c['canonical_reg']}` (kept `{c['kept_vehicle_id']}`) — {detail}")
    else:
        lines.append("- none")
    lines += [
        "",
        "## Orphans absorbed",
        f"- {len(absorbed)} orphan rows matched an identified row by canonical "
        "registration and were merged into it.",
        "",
        "## Unknown entities",
    ]
    if unknown_regs or unknown_drivers:
        for ticket_id, reg in unknown_regs:
            lines.append(f"- registration `{reg}` on {ticket_id} matches no fleet row")
        for ticket_id, drv in unknown_drivers:
            lines.append(f"- driver `{drv}` on {ticket_id} matches no roster row")
    else:
        lines.append("- none")
    return "\n".join(lines) + "\n"
