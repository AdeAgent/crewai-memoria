"""Cross-run demo, session 1: save a memory and print its receipt.

Run this, then run cross_run_session2_recall.py in a *new* process.
The marker is unique per demo run, so session 2 can only find it if
the memory really persisted outside this process.

Live:   MEMORIA_API_KEY=mem_... python examples/cross_run_session1_save.py
Mock:   MEMORIA_MOCK=1 MEMORIA_MOCK_STORE=/tmp/memoria-mock.json \
            python examples/cross_run_session1_save.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from memoria_crewai import MemoriaClient  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--marker", default=f"marker-{uuid.uuid4().hex[:12]}")
    parser.add_argument("--receipt-file", default=".memoria_demo_receipt.json")
    parser.add_argument("--project", default=os.environ.get(
        "MEMORIA_PROJECT", "crewai-memoria-demo"))
    args = parser.parse_args()

    client = MemoriaClient(project=args.project)
    with client:
        saved = client.save_memory(
            note=(
                f"Cross-run demo fact {args.marker}: the CrewAI researcher "
                "found that verified receipts make agent memory auditable."
            ),
            reason="cross-run persistence test (session 1 of 2)",
            topic="cross-run-demo",
            confidence=0.95,
            source="crewai-memoria-example",
        )
    receipt_id = None
    if isinstance(saved, dict):
        receipt_id = saved.get("receipt_id") or (
            (saved.get("receipt") or {}).get("receipt_id")
            if isinstance(saved.get("receipt"), dict) else None
        )
    record = {"marker": args.marker, "receipt_id": receipt_id,
              "project": args.project, "saved": saved}
    with open(args.receipt_file, "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2, default=str)
    print(json.dumps(record, indent=2, default=str))
    print(f"SESSION1 SAVED marker={args.marker} receipt_id={receipt_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
