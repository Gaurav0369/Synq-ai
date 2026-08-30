"""CLI entry: python -m meridian run | approve | ask | explain | llm-smoke | llm-cache-flush."""
import argparse
import json
import sys
from pathlib import Path

from .pipeline import run


def smoke(prompt=None):
    """One live (or cached) call to the provider, printing the result."""
    from .llm import LLMDisabledError, LLMError, complete
    p = prompt or "Reply with the single word OK."
    try:
        params, text, hit = complete(p)
        print(f"cache={hit}")
        print(text)
        return 0
    except LLMDisabledError:
        print("offline (MERIDIAN_LLM_DISABLED=1) - no call, using fallback")
        return 0
    except LLMError as e:
        print(f"LLM unavailable: {e}")
        return 1


def cache_flush():
    """Drop the on-disk LLM cache (used for live demos)."""
    from .llm import flush_cache
    flush_cache()
    print("llm cache cleared")
    return 0


def explain(ticket_id, tickets_path="candidate_bundle/tickets.json",
            fleet_path="candidate_bundle/fleet_master.csv",
            maint_path="candidate_bundle/maintenance_log.xlsx"):
    """Print the full citable decision trace for one ticket (Phase F)."""
    import json
    from datetime import date

    from .enrich import build_timelines
    from .ingest import load_tickets, load_csv, load_xlsx
    from .identity import build_vehicle_index, normalize_reg, resolve_vehicle
    from .masking import get_salt
    from .rules import evaluate_ticket
    from .select import select_replacement

    salt = get_salt()
    tickets = {t["ticket_id"]: t for t in load_tickets(tickets_path)}
    ticket = tickets.get(ticket_id)
    if ticket is None:
        print(f"no ticket {ticket_id} in queue")
        return 1
    index, _, _ = build_vehicle_index(load_csv(fleet_path))
    vehicle = resolve_vehicle(index, ticket.get("vehicle") or "")
    timelines = build_timelines(load_xlsx(maint_path), salt)
    timeline = timelines.get(normalize_reg(ticket.get("vehicle") or ""), {})
    trip_date = date.fromisoformat(ticket["created_at"][:10])
    decisions = evaluate_ticket(ticket, vehicle, timeline, "")
    selection = select_replacement(ticket, index, timelines, trip_date)
    for d in decisions:
        print(json.dumps(d, sort_keys=True))
    print(json.dumps(selection, sort_keys=True))
    return 0


def approve_cli(args):
    from .comms import approve_pending, load_pending
    pending = load_pending(args.pending)
    if not pending:
        print("no pending messages")
        return 0
    # Non-interactive modes for tests / automation
    if args.yes:
        result = approve_pending(pending_path=args.pending, sent_path=args.sent,
                                 db_path=args.db, approved_by=args.approved_by)
        print(f"approved {result['approved']} messages")
        return 0
    if args.ticket:
        result = approve_pending(pending_path=args.pending, sent_path=args.sent,
                                 db_path=args.db, approved_by=args.approved_by,
                                 approve_ids=[args.ticket])
        print(f"approved {result['approved']} for {args.ticket}")
        return 0
    # Interactive
    for draft in pending:
        print(f"\n--- {draft['message_id']} ticket {draft['ticket_id']} to {draft['recipient']} ---")
        print(draft["body"][:400])
        print(f"citations: {draft.get('citations',[])}")
        try:
            ans = input("Approve? [y/N/q]: ").strip().lower()
        except EOFError:
            ans = "n"
        if ans == "q":
            break
        if ans == "y":
            approve_pending(pending_path=args.pending, sent_path=args.sent,
                            db_path=args.db, approved_by=args.approved_by,
                            approve_ids=[draft["ticket_id"]])
            print("approved")
        else:
            print("declined (stays pending)")
    return 0


def ask_cli(question):
    from .ask import ask
    answer = ask(question)
    print(json.dumps(answer, indent=2, sort_keys=True))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="meridian", description="Meridian breakdown-to-resolution pipeline"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run_p = sub.add_parser("run", help="process the breakdown ticket queue")
    run_p.add_argument("--dry-run", action="store_true",
                       help="report counts without writing any outputs")
    run_p.add_argument("--tickets", default="candidate_bundle/tickets.json",
                       help="path to the ticket queue file")
    sub.add_parser("llm-smoke", help="one cached live LLM call (I8b verify)")
    sub.add_parser("llm-cache-flush", help="clear the on-disk LLM cache")
    expl_p = sub.add_parser("explain", help="print the rule decision trace for a ticket")
    expl_p.add_argument("ticket_id", help="TKT-xxxx")
    appr_p = sub.add_parser("approve", help="approve pending comms (human gate)")
    appr_p.add_argument("--pending", default="outputs/comms_pending.jsonl", help="pending path")
    appr_p.add_argument("--sent", default="outputs/comms_sent.jsonl", help="sent path")
    appr_p.add_argument("--db", default="state/state.db", help="state db")
    appr_p.add_argument("--approved-by", default="operator", help="approver name")
    appr_p.add_argument("--yes", action="store_true", help="approve all without prompt")
    appr_p.add_argument("--ticket", help="approve single ticket id")
    ask_p = sub.add_parser("ask", help="ask a question over the store (grounded)")
    ask_p.add_argument("question", nargs="+", help="question text")
    args = parser.parse_args(argv)

    if args.command == "run":
        print(json.dumps(run(tickets_path=args.tickets, dry_run=args.dry_run),
                         sort_keys=True))
    elif args.command == "llm-smoke":
        return smoke()
    elif args.command == "llm-cache-flush":
        return cache_flush()
    elif args.command == "explain":
        return explain(args.ticket_id)
    elif args.command == "approve":
        return approve_cli(args)
    elif args.command == "ask":
        return ask_cli(" ".join(args.question))


if __name__ == "__main__":
    main()
