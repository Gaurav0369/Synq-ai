"""CLI entry: python -m meridian run [--dry-run] [--tickets PATH].

More verbs (approve, ask, explain) arrive with their phases — never earlier.
"""
import argparse
import json

from .pipeline import run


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
    args = parser.parse_args(argv)

    if args.command == "run":
        print(json.dumps(run(tickets_path=args.tickets, dry_run=args.dry_run),
                         sort_keys=True))


if __name__ == "__main__":
    main()
