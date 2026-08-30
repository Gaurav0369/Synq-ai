"""Load the raw breakdown-ticket queue from the candidate bundle (I1)."""
import json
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
