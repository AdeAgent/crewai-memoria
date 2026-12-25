"""Run the full cross-run demo: session 1 saves, session 2 recalls.

Each session is a separate OS process. With MEMORIA_API_KEY set this
tests the live Memoria service; without a key it automatically uses
the offline mock with a temporary file-backed store, so it also runs
in CI:

    python examples/cross_run_demo.py            # mock if no key
    MEMORIA_API_KEY=mem_... python examples/cross_run_demo.py   # live
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))


def main() -> int:
    env = dict(os.environ)
    live = bool(env.get("MEMORIA_API_KEY")) and env.get("MEMORIA_MOCK") != "1"
    tmpdir = tempfile.mkdtemp(prefix="memoria-cross-run-")
    receipt_file = os.path.join(tmpdir, "receipt.json")
    if not live:
        env["MEMORIA_MOCK"] = "1"
        env["MEMORIA_MOCK_STORE"] = os.path.join(tmpdir, "mock-store.json")
        print("mode: offline mock (set MEMORIA_API_KEY for the live service)")
    else:
        print("mode: live Memoria (MEMORIA_API_KEY present)")

    marker = f"marker-{uuid.uuid4().hex[:12]}"
    for script, extra in (
        ("cross_run_session1_save.py",
         ["--marker", marker, "--receipt-file", receipt_file]),
        ("cross_run_session2_recall.py",
         ["--receipt-file", receipt_file]),
    ):
        print(f"\n--- {script} (fresh process) ---")
        proc = subprocess.run(
            [sys.executable, os.path.join(HERE, script), *extra], env=env
        )
        if proc.returncode != 0:
            print(f"CROSS-RUN FAIL: {script} exited {proc.returncode}")
            return proc.returncode
    print("\nCROSS-RUN PASS: saved in one process, recalled + receipt "
          "verified in another.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
