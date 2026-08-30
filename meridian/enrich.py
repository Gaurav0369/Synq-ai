"""Per-vehicle maintenance timeline (I10).

Consumes masked maintenance rows, classifies each note, and builds the facts
the rules engine will cite: last service date, last brake-work date (with a
30-day predicate for the hill-route rule), open jugaad deadline (+7 days,
Ramendra R4) and its home-region lock, and the odometer with documented
conflict handling (latest entry wins; same-date ties take the max).
"""
from datetime import date, datetime, timedelta

from .identity import normalize_reg
from .notes import classify_note

BRAKE_WORK = "brake_work"
JUGAAD_OPEN = "jugaad_open"


def parse_date(value):
    """'2026-01-02' -> date; anything unparseable -> None (never a crash)."""
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def build_timelines(maint_rows, salt):
    """Return {canonical_reg: timeline} from masked/classified maintenance rows.

    Each row is expected as {date, vehicle, odometer_km, mechanic, notes}.
    Mechanic is a PII column — masked; notes run through mask_text + classify_note.
    """
    from .masking import mask_pii_columns, mask_text

    timelines = {}
    for row in mask_pii_columns(maint_rows, salt):
        reg = normalize_reg(row.get("vehicle") or "")
        if not reg:
            continue
        note = mask_text(row.get("notes") or "", salt)
        row_date = parse_date(row.get("date"))
        odometer = None
        try:
            odometer = int(float(row.get("odometer_km") or 0)) or None
        except (TypeError, ValueError):
            pass
        labels = classify_note(note)

        t = timelines.setdefault(reg, {
            "canonical_reg": reg,
            "rows": [],
            "last_service_date": None,
            "last_brake_work_date": None,
            "open_jugaad": None,        # {patch_date, deadline}
            "odometer_current": None,
            "odometer_entries": [],
        })
        t["rows"].append({"date": row_date, "note": note, "labels": labels,
                          "odometer_km": odometer})
        if row_date is not None:
            if t["last_service_date"] is None or row_date > t["last_service_date"]:
                t["last_service_date"] = row_date
            if BRAKE_WORK in labels:
                if (t["last_brake_work_date"] is None
                        or row_date > t["last_brake_work_date"]):
                    t["last_brake_work_date"] = row_date
            if JUGAAD_OPEN in labels:
                if t["open_jugaad"] is None or row_date > t["open_jugaad"]["patch_date"]:
                    t["open_jugaad"] = {"patch_date": row_date,
                                        "deadline": row_date + timedelta(days=7)}
        if odometer is not None:
            t["odometer_entries"].append((row_date or date.min, odometer))

    for t in timelines.values():
        if t["odometer_entries"]:
            best_date = max(d for d, _ in t["odometer_entries"])
            same_day = [v for d, v in t["odometer_entries"] if d == best_date]
            t["odometer_current"] = max(same_day)  # latest date, max on tie (D5)
        values = sorted({v for _, v in t["odometer_entries"]})
        t["odometer_conflicts"] = values if len(values) > 1 else []
        t.pop("odometer_entries", None)
    return timelines


def brake_work_within_days(timeline, reference, days=30):
    """True if the vehicle had any brake work in the last `days` days (R2)."""
    last = timeline.get("last_brake_work_date")
    return last is not None and (reference - last).days <= days


def jugaad_locked(timeline, reference):
    """True if an open jugaad's 7-day deadline has not yet passed (R4)."""
    open_patch = timeline.get("open_jugaad")
    return open_patch is not None and reference <= open_patch["deadline"]