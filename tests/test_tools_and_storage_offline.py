"""Offline CrewAI tool + storage adapter tests (mock transport)."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from memoria_crewai import (  # noqa: E402
    MemoriaClient,
    MemoriaMemoryStorage,
    MockMemoriaStore,
    MockMemoriaTransport,
    memoria_tools,
)


def shared_client():
    store = MockMemoriaStore()
    return MemoriaClient(
        api_key="mem_test_offline",
        transport=MockMemoriaTransport(store=store),
        project="crew-test",
    )


class TestToolsOffline(unittest.TestCase):
    def test_factory_returns_four_named_tools(self):
        tools = memoria_tools(shared_client())
        self.assertEqual(
            [t.name for t in tools],
            ["memoria_save_memory", "memoria_find_memory",
             "memoria_get_receipt", "memoria_record_outcome"],
        )
        for tool in tools:
            self.assertTrue(tool.description)
            self.assertIsNotNone(tool.args_schema)

    def test_save_then_find_through_tools(self):
        save, find, receipt, outcome = memoria_tools(shared_client())
        saved = json.loads(save._run(
            note="Customer prefers email over phone",
            reason="support call", topic="customer", confidence=0.8,
        ))
        self.assertTrue(saved["receipt_id"])

        found = json.loads(find._run(query="customer email preference"))
        self.assertEqual(found["count"], 1)

        check = json.loads(receipt._run(receipt_id=saved["receipt_id"]))
        self.assertTrue(check["verified"])

        recorded = json.loads(outcome._run(
            outcome="success", receipt_id=saved["receipt_id"]))
        self.assertTrue(recorded["recorded"])


class TestStorageOffline(unittest.TestCase):
    def test_generic_save_and_search(self):
        storage = MemoriaMemoryStorage(client=shared_client())
        storage.save("Pricing page converts best with annual toggle",
                     metadata={"experiment": "ab-12"})
        results = storage.search("pricing annual toggle")
        self.assertEqual(len(results), 1)
        self.assertIn("annual toggle", results[0]["context"])

    def test_longterm_memory_convention(self):
        # Older CrewAI: save(task_description, metadata, agent),
        # search(task_description, latest_n=...)
        class FakeAgent:
            role = "Researcher"

        storage = MemoriaMemoryStorage(client=shared_client())
        storage.save("Competitor launched usage-based pricing",
                     {"task": "market scan"}, FakeAgent())
        results = storage.search("competitor pricing", latest_n=3)
        self.assertEqual(len(results), 1)
        self.assertIn("usage-based", results[0]["context"])

    def test_record_batch_convention(self):
        storage = MemoriaMemoryStorage(client=shared_client())
        storage.save_records([
            {"content": "Record one about onboarding"},
            {"note": "Record two about onboarding"},
        ])
        self.assertEqual(len(storage.search("onboarding", limit=10)), 2)

    def test_reset_is_noop_and_memory_survives(self):
        storage = MemoriaMemoryStorage(client=shared_client())
        storage.save("Do not wipe me")
        self.assertFalse(storage.reset())
        self.assertEqual(len(storage.search("wipe")), 1)


if __name__ == "__main__":
    unittest.main()
