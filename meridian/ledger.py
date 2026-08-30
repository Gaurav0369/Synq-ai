"""Ledger — exactly-once deduplication (Phase G, I17).

SQLite at state/state.db, table `processed(ticket_id PRIMARY KEY, source_hash, work_order_id, work_order_json, created_at)`.
D7: first record wins; conflicting payload → DUPLICATE_CONFLICT alert, never a second work order.
Acid, file-backed, survives restarts — `make clean` removes it.
"""
import hashlib
import json
import sqlite3
from pathlib import Path


DEFAULT_DB = Path("state/state.db")


def _db(path=DEFAULT_DB):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p)
    con.execute(
        "CREATE TABLE IF NOT EXISTS processed "
        "(ticket_id TEXT PRIMARY KEY, source_hash TEXT NOT NULL, "
        "work_order_id TEXT, work_order_json TEXT, created_at TEXT)"
    )
    con.commit()
    return con


def source_hash(ticket: dict) -> str:
    """Deterministic hash of the raw ticket dict (sorted keys, compact)."""
    blob = json.dumps(ticket, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def get(path, ticket_id: str):
    con = _db(path)
    try:
        row = con.execute(
            "SELECT ticket_id, source_hash, work_order_id, work_order_json, created_at "
            "FROM processed WHERE ticket_id=?",
            (ticket_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "ticket_id": row[0],
            "source_hash": row[1],
            "work_order_id": row[2],
            "work_order_json": row[3],
            "created_at": row[4],
        }
    finally:
        con.close()


def put(path, ticket_id: str, src_hash: str, work_order_id: str, work_order_json: str, created_at: str):
    """INSERT OR IGNORE — first wins. Returns True if inserted, False if already present."""
    con = _db(path)
    try:
        cur = con.execute(
            "INSERT OR IGNORE INTO processed VALUES (?,?,?,?,?)",
            (ticket_id, src_hash, work_order_id, work_order_json, created_at),
        )
        con.commit()
        return cur.rowcount == 1
    finally:
        con.close()


def all_work_orders(path):
    """Return list of work_order dicts sorted by ticket_id (deterministic)."""
    con = _db(path)
    try:
        rows = con.execute("SELECT work_order_json FROM processed WHERE work_order_json IS NOT NULL ORDER BY ticket_id").fetchall()
        out = []
        for (j,) in rows:
            if j:
                out.append(json.loads(j))
        return out
    finally:
        con.close()


def all_ticket_ids(path):
    con = _db(path)
    try:
        rows = con.execute("SELECT ticket_id FROM processed ORDER BY ticket_id").fetchall()
        return [r[0] for r in rows]
    finally:
        con.close()


def clear(path=DEFAULT_DB):
    p = Path(path)
    if p.exists():
        p.unlink()
