# Meridian — Breakdown-to-Resolution Pipeline

Entry for the Synq AI Forward Deployment Challenge. A stdlib-only Python CLI that
consumes a messy breakdown-ticket queue and produces exactly-once work orders,
human-approved client comms, quarantine records, and a complete audit trail —
grounded in the retiring dispatcher's operating rules.

**Design rule:** code explains *how*; this README and DECISIONS.md explain *why*.

## Quickstart (clean machine)
1. Python 3.13+ — standard library only; there is nothing to install.
2. Clone this repo, then copy the challenge input bundle to `./candidate_bundle/`
   (git-ignored on purpose: it contains client PII that must never enter git).
3. Optional LLM: `cp .env.example .env` and fill in a provider. Without it the
   pipeline runs fully offline and stays byte-identical across runs.
4. `make setup && make test && make run`

## What it produces
- `outputs/work_orders.jsonl` — one per unique valid ticket, with citations
- `outputs/comms_pending.jsonl` → human approval via `python3 -m meridian approve`
  → `outputs/comms_sent.jsonl` (exactly once per approved ticket)
- `outputs/quarantine.jsonl` — broken records with reasons, never a crash
- `outputs/alerts.jsonl` — operational alerts (duplicates, schema drift)
- `audit/audit.jsonl` — one line per step per ticket: what, on what data, which rule
- `reports/entity_resolution.md` — identity resolution report (hour-3 artifact)

## The three hard rules (from the challenge)
1. Duplicates processed exactly once; broken records quarantined with an alert.
2. Running the pipeline twice back to back produces byte-identical outputs.
3. A changed-format ticket file degrades safely — alert, never corrupt.

See `DECISIONS.md` for every architectural choice, its alternatives, and its consequences.
