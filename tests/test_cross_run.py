"""Cross-run tests: save in one process, recall in a fresh process.

Offline variant (always runs): file-backed mock store shared via
MEMORIA_MOCK_STORE, two separate interpreter processes.
Live variant (skipped without MEMORIA_API_KEY): same flow against the
real Memoria endpoint.
"""

import os
import subprocess
import sys
import tempfile
import unittest
import uuid

ROOT = os.path.join(os.path.dirname(__file__), "..")
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)


def run_session(script, env, *extra):
    return subprocess.run(
        [sys.executable, os.path.join(ROOT, "examples", script), *extra],
        env=env, capture_output=True, text=True, timeout=120,
    )


class TestCrossRunOffline(unittest.TestCase):
    def test_fresh_process_recall_and_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env.pop("MEMORIA_API_KEY", None)
            env["MEMORIA_MOCK"] = "1"
            env["MEMORIA_MOCK_STORE"] = os.path.join(tmp, "store.json")
            receipt_file = os.path.join(tmp, "receipt.json")
            marker = f"marker-{uuid.uuid4().hex[:12]}"

            s1 = run_session("cross_run_session1_save.py", env,
                             "--marker", marker,
                             "--receipt-file", receipt_file)
            self.assertEqual(s1.returncode, 0, s1.stderr)
            self.assertIn("SESSION1 SAVED", s1.stdout)

            # A brand-new interpreter: nothing shared but the store file,
            # exactly like two crew runs on different days.
            s2 = run_session("cross_run_session2_recall.py", env,
                             "--receipt-file", receipt_file)
            self.assertEqual(s2.returncode, 0, s2.stderr)
            self.assertIn(marker, s2.stdout)
            self.assertIn("SESSION2 PASS", s2.stdout)

    def test_two_clients_shared_store(self):
        from memoria_crewai import (
            MemoriaClient, MockMemoriaStore, MockMemoriaTransport,
        )
        store = MockMemoriaStore()
        run1 = MemoriaClient(api_key="mem_x",
                             transport=MockMemoriaTransport(store=store))
        saved = run1.save_memory("Cross-run fact about zebras",
                                 topic="animals")
        run2 = MemoriaClient(api_key="mem_x",
                             transport=MockMemoriaTransport(store=store))
        found = run2.find_memory("zebras")
        self.assertEqual(found["count"], 1)
        self.assertTrue(run2.verify_receipt(saved["receipt_id"])["verified"])


@unittest.skipUnless(os.environ.get("MEMORIA_API_KEY"),
                     "MEMORIA_API_KEY not set (live cross-run test)")
class TestCrossRunLive(unittest.TestCase):
    def test_live_fresh_process_recall_and_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env.pop("MEMORIA_MOCK", None)
            env.pop("MEMORIA_MOCK_STORE", None)
            receipt_file = os.path.join(tmp, "receipt.json")
            marker = f"marker-{uuid.uuid4().hex[:12]}"

            s1 = run_session("cross_run_session1_save.py", env,
                             "--marker", marker,
                             "--receipt-file", receipt_file)
            self.assertEqual(s1.returncode, 0, s1.stderr)

            s2 = run_session("cross_run_session2_recall.py", env,
                             "--receipt-file", receipt_file)
            self.assertEqual(s2.returncode, 0, s2.stderr)
            self.assertIn("SESSION2 PASS", s2.stdout)


if __name__ == "__main__":
    unittest.main()
