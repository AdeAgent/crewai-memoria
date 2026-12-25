"""Command-line interface: one Memoria operation per process.

This is what the cross-run demo uses — session 1 and session 2 are
separate OS processes, so recall can only work through Memoria itself
(live) or the file-backed mock store (offline), never through shared
in-process state.

Examples:
    MEMORIA_MOCK=1 python -m memoria_crewai save --note "fact" --topic demo
    MEMORIA_API_KEY=mem_... python -m memoria_crewai find --query "fact"
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from .client import MemoriaClient, MemoriaError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="memoria-crewai",
        description="Save/recall Memoria memories from the command line.",
    )
    parser.add_argument("--mock", action="store_true",
                        help="offline mock server (no key, no network)")
    parser.add_argument("--project", default=None, help="project tag")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("save", help="save a memory, print its receipt")
    p.add_argument("--note", required=True)
    p.add_argument("--reason", default=None)
    p.add_argument("--topic", default=None)
    p.add_argument("--confidence", type=float, default=None)
    p.add_argument("--visibility", default=None)
    p.add_argument("--source", default="crewai-cli")

    p = sub.add_parser("find", help="recall memories matching a query")
    p.add_argument("--query", required=True)
    p.add_argument("--topic", default=None)
    p.add_argument("--limit", type=int, default=None)

    p = sub.add_parser("receipt", help="fetch + verify a receipt")
    p.add_argument("--receipt-id", required=True)

    p = sub.add_parser("outcome", help="record an outcome for a memory")
    p.add_argument("--outcome", required=True)
    p.add_argument("--receipt-id", default=None)
    p.add_argument("--memory-id", default=None)
    p.add_argument("--note", default=None)

    sub.add_parser("tools", help="list the server's MCP tools and schemas")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        client = MemoriaClient(
            project=args.project, mock=True if args.mock else None
        )
        with client:
            if args.command == "save":
                result = client.save_memory(
                    args.note, reason=args.reason, topic=args.topic,
                    confidence=args.confidence, visibility=args.visibility,
                    source=args.source,
                )
            elif args.command == "find":
                result = client.find_memory(
                    args.query, topic=args.topic, limit=args.limit
                )
            elif args.command == "receipt":
                result = client.verify_receipt(args.receipt_id)
            elif args.command == "outcome":
                result = client.record_outcome(
                    args.outcome, receipt_id=args.receipt_id,
                    memory_id=args.memory_id, note=args.note,
                )
            elif args.command == "tools":
                result = client.list_tools()
            else:  # pragma: no cover - argparse enforces the set
                raise MemoriaError(f"unknown command {args.command}")
    except MemoriaError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
