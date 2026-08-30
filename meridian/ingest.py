"""Load the candidate-bundle inputs: ticket queue (I1), fleet/roster (I5/I6),
trips (I8), maintenance xlsx (I8), and email threads (I8)."""
import csv
import json
import re
import zipfile
from pathlib import Path


class IngestError(RuntimeError):
    """Raised when an input file cannot be read or parsed — with a clean message."""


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
            rows = [{k: (v or "").strip() for k, v in row.items()}
                    for row in csv.DictReader(f)]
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
