"""Cross-run demo, session 2: recall in a fresh process and verify.

Reads the marker/receipt written by session 1, then — in this new
process, with no shared memory — recalls the fact via find_memory and
verifies its receipt via get_receipt. Exits non-zero if either fails.

Live:   MEMORIA_API_KEY=mem_... python examples/cross_run_session2_recall.py
Mock:   MEMORIA_MOCK=1 MEMORIA_MOCK_STORE=/tmp/memoria-mock.json \
            python examples/cross_run_session2_recall.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from memoria_crewai import MemoriaClient  # noqa: E402
from memoria_crewai.storage import _extract_results  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt-file", default=".memoria_demo_receipt.json")
    parser.add_argument("--marker", default=None,
                        help="override the marker from the receipt file")
    args = parser.parse_args()

    with open(args.receipt_file, "r", encoding="utf-8") as fh:
        record = json.load(fh)
    marker = args.marker or record["marker"]
    receipt_id = record.get("receipt_id")
    project = record.get("project")

    client = MemoriaClient(project=project)
    with client:
        found = client.find_memory(marker, topic="cross-run-demo", limit=5)
        results = _extract_results(found)
        recalled = any(marker in (r.get("note") or "") for r in results)
        print(json.dumps(found, indent=2, default=str))
        print(f"recalled marker {marker}: {recalled}")

        verified = None
        if receipt_id:
            check = client.verify_receipt(receipt_id)
            verified = check["verified"]
            print(json.dumps(check, indent=2, default=str))
            print(f"receipt {receipt_id} verified: {verified}")
            client.record_outcome(
                "success" if recalled and verified else "failure",
                receipt_id=receipt_id,
                note="cross-run demo session 2 recall + receipt check",
            )

    ok = recalled and (verified is not False)
    print("SESSION2 PASS" if ok else "SESSION2 FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
