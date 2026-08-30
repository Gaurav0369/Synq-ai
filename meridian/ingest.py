"""Load the candidate-bundle inputs: ticket queue (I1), fleet/roster (I5/I6),
trips (I8), maintenance xlsx (I8), and email threads (I8)."""
import csv
import json
import re
import zipfile
from pathlib import Path


ALIAS_MAP = {
    "ticketid": "ticket_id",
    "ticket_id": "ticket_id",
    "ticket id": "ticket_id",
    "id": "ticket_id",
    "vehicle number": "vehicle",
    "vehicle no": "vehicle",
    "vehicle": "vehicle",
    "reg": "vehicle",
    "registration": "vehicle",
    "driver id": "driver_id",
    "driver_id": "driver_id",
    "driver": "driver_id",
    "origin hub": "origin_hub",
    "origin_hub": "origin_hub",
    "origin": "origin_hub",
    "km from hub": "km_from_origin_hub",
    "km_from_origin_hub": "km_from_origin_hub",
    "km": "km_from_origin_hub",
    "distance": "km_from_origin_hub",
    "destination": "destination",
    "dest": "destination",
    "issue": "issue",
    "problem": "issue",
    "severity": "severity",
    "priority": "severity",
    "created at": "created_at",
    "created_at": "created_at",
    "date": "created_at",
    "time": "created_at",
    "client": "client",
    "customer": "client",
}

REQUIRED_FIELDS = {"ticket_id", "vehicle", "driver_id", "origin_hub", "km_from_origin_hub", "destination", "issue", "severity", "created_at"}


def _normalize_header(h):
    return re.sub(r"\s+", " ", h.strip().lower().replace("_", " ")).strip()


def _alias_mapping(headers):
    """Deterministic alias mapping for known headers."""
    mapping = {}
    for h in headers:
        norm = _normalize_header(h)
        if norm in ALIAS_MAP:
            mapping[h] = ALIAS_MAP[norm]
    return mapping


def _llm_propose_mapping(headers, sample):
    """Ask LLM to propose mapping for unknown headers — cached, validated."""
    try:
        from . import llm as llm_mod
        from .masking import mask_text, get_salt
        salt = get_salt()
        # mask sample before sending (D8)
        masked_sample = {k: mask_text(str(v), salt) for k, v in sample.items()}
        prompt = (f"Map these CSV headers to internal ticket fields. Headers: {headers}\n"
                  f"Sample record: {masked_sample}\n"
                  f"Internal fields: {sorted(REQUIRED_FIELDS)}\n"
                  f"Return JSON mapping of header->field, only for headers that clearly map. Unknown headers map to null.")
        _, text, _ = llm_mod.complete(prompt)
        # try parse json from text
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return {}
        proposed = json.loads(m.group(0))
        # validate: keys must be subset of headers, values subset of REQUIRED or None
        valid = {}
        for k, v in proposed.items():
            if k in headers and (v in REQUIRED_FIELDS or v is None):
                valid[k] = v
        return valid
    except Exception:
        return {}


def _apply_mapping(rows, mapping):
    """Apply header->field mapping to rows, return list of ticket dicts."""
    out = []
    for row in rows:
        ticket = {}
        for hdr, val in row.items():
            field = mapping.get(hdr)
            if field:
                ticket[field] = val.strip() if isinstance(val, str) else val
        # also handle km as int if needed
        if "km_from_origin_hub" in ticket and ticket["km_from_origin_hub"] != "":
            try:
                ticket["km_from_origin_hub"] = int(str(ticket["km_from_origin_hub"]).strip())
            except Exception:
                pass
        out.append(ticket)
    return out


class IngestError(RuntimeError):
    """Raised when an input file cannot be read or parsed — with a clean message."""


def load_tickets_any(path, use_llm=True):
    """Adaptive loader: JSON list or CSV with alias mapping + LLM fallback."""
    p = Path(path)
    if p.suffix.lower() == ".json":
        return load_tickets(path)
    if p.suffix.lower() == ".csv":
        rows = load_csv(path)
        if not rows:
            return []
        headers = list(rows[0].keys())
        mapping = _alias_mapping(headers)
        # if mapping covers at least ticket_id and vehicle, use it
        if "ticket_id" in mapping.values() and "vehicle" in mapping.values():
            return _apply_mapping(rows, mapping)
        # try LLM fallback
        if use_llm:
            llm_map = _llm_propose_mapping(headers, rows[0])
            # validate llm map: must map ticket_id
            combined = {**mapping, **{k: v for k, v in llm_map.items() if v}}
            if "ticket_id" in combined.values():
                # ensure no hallucinated headers
                if all(k in headers for k in combined.keys()):
                    mapped = _apply_mapping(rows, combined)
                    # validate at least one maps cleanly
                    if mapped and any("ticket_id" in m and "vehicle" in m for m in mapped):
                        return mapped
        # fallback: quarantine shape — return raw rows with SCHEMA_MISMATCH
        raise IngestError(f"{p}: unknown CSV shape headers {headers} — no mapping")
    # fallback try json
    return load_tickets(path)


def load_tickets(path):
    """Return the list of ticket dicts from tickets.json, in file order."""
    p = Path(path)
    try:
        with p.open(encoding="utf-8") as f:
            tickets = json.load(f)
    except json.JSONDecodeError as e:
        raise IngestError(f"{p}: malformed JSON at line {e.lineno}: {e.msg}") from e
    except OSError as e:
        raise IngestError(f"{p}: cannot read file ({e.strerror})") from e
    if not isinstance(tickets, list):
        raise IngestError(f"{p}: expected a JSON list of tickets")
    return tickets


def load_csv(path):
    """Return CSV rows as dicts with stripped values, preserving file order."""
    p = Path(path)
    try:
        with p.open(encoding="utf-8", newline="") as f:
            rows = []
            for row in csv.DictReader(f):
                # skip None key from extra columns (trailing commas)
                clean = {}
                for k, v in row.items():
                    if k is None:
                        continue
                    if isinstance(v, list):
                        v = ",".join(v)
                    clean[k] = (v or "").strip()
                rows.append(clean)
    except OSError as e:
        raise IngestError(f"{p}: cannot read file ({e.strerror})") from e
    if not rows:
        raise IngestError(f"{p}: no rows found")
    return rows


def load_xlsx(path):
    """Parse a '.xlsx' with inline strings using stdlib zipfile + regex.

    Maintains the zero-dependency constraint (DECISIONS.md D1). Handles the
    two cell styles found in the maintenance log: t="inlineStr" (<is><t>…)
    and numeric <v>…</v>. Returns a list of dicts keyed by the header row.
    """
    p = Path(path)
    try:
        with zipfile.ZipFile(p) as z:
            sheet = next((n for n in z.namelist()
                          if re.match(r"xl/worksheets/sheet\d+\.xml$", n)), None)
            if sheet is None:
                raise IngestError(f"{p}: no worksheet found")
            xml = z.read(sheet).decode("utf-8", "ignore")
    except (OSError, zipfile.BadZipFile) as e:
        raise IngestError(f"{p}: cannot read xlsx ({getattr(e, 'msg', str(e))})") from e

    rows = re.findall(r"<row[^>]*>(.*?)</row>", xml, re.S)
    header, result = None, []
    for row in rows:
        cells = []
        for cm in re.finditer(r"<c\b([^>]*)>(.*?)</c>", row, re.S):
            inner = cm.group(2)
            t = re.search(r"<t[^>]*>(.*?)</t>", inner, re.S)
            v = re.search(r"<v>(.*?)</v>", inner, re.S)
            cells.append((t.group(1) if t else (v.group(1) if v else "")).strip())
        if header is None:
            header = cells
            continue
        if header and cells:
            result.append({k: v for k, v in zip(header, cells) if k})
    if not header:
        raise IngestError(f"{p}: no header row found")
    return result


def iter_trips_csv(path):
    """Stream meridian_trips.csv rows as dicts — 10k rows, read one at a time."""
    p = Path(path)
    try:
        with p.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                yield {k: (v or "").strip() for k, v in row.items()}
    except OSError as e:
        raise IngestError(f"{p}: cannot read file ({e.strerror})") from e


def load_emails(directory, salt):
    """Return sorted [{file, text}] for every .txt thread in the emails dir.

    Content is masked at load time — email threads carry planted PII.
    """
    d = Path(directory)
    if not d.is_dir():
        raise IngestError(f"{d}: not a directory")
    from .masking import mask_text
    messages = []
    for f in sorted(d.glob("*.txt")):
        try:
            raw = f.read_text(encoding="utf-8")
        except OSError as e:
            raise IngestError(f"{f}: cannot read ({e.strerror})") from e
        messages.append({"file": f.name, "text": mask_text(raw, salt)})
    return messages
