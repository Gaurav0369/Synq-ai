"""CLI entry: python -m meridian run [--dry-run] [--tickets PATH].

Verbs (approve, ask, explain) arrive with their phases — never earlier.
"llm-smoke" / "llm-cache-flush" are the I8b manual-verification tools.
"""
import argparse
import json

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
    args = parser.parse_args(argv)

    if args.command == "run":
        print(json.dumps(run(tickets_path=args.tickets, dry_run=args.dry_run),
                         sort_keys=True))
    elif args.command == "llm-smoke":
        return smoke()
    elif args.command == "llm-cache-flush":
        return cache_flush()


if __name__ == "__main__":
    main()
