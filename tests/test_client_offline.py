"""Offline client tests against the mock MCP server (no key, no network).

Run with pytest or plain unittest:
    python -m pytest tests/ -q
    python -m unittest discover -s tests -v
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from memoria_crewai import MemoriaClient, MemoriaError, MockMemoriaTransport  # noqa: E402
from memoria_crewai.client import TransportResponse, _parse_rpc_body  # noqa: E402


def mock_client(**kwargs):
    transport = MockMemoriaTransport()
    return MemoriaClient(api_key="mem_test_offline", transport=transport,
                         **kwargs), transport


class TestClientOffline(unittest.TestCase):
    def test_save_find_receipt_outcome_roundtrip(self):
        client, _ = mock_client(project="test-proj")
        saved = client.save_memory(
            "The deploy window is Friday 02:00 UTC",
            reason="ops decision", topic="ops", confidence=0.9,
        )
        self.assertTrue(saved["receipt_id"].startswith("rcpt_"))
        self.assertEqual(saved["receipt"]["status"], "verified")
        self.assertEqual(len(saved["receipt"]["hash"]), 64)  # sha256 hex

        found = client.find_memory("deploy window Friday")
        self.assertEqual(found["count"], 1)
        self.assertIn("Friday", found["results"][0]["note"])

        check = client.verify_receipt(saved["receipt_id"])
        self.assertTrue(check["verified"])
        self.assertEqual(check["receipt"]["memory_id"], saved["memory_id"])

        outcome = client.record_outcome(
            "success", receipt_id=saved["receipt_id"], note="used in brief"
        )
        self.assertTrue(outcome["recorded"])

    def test_unknown_receipt_is_not_verified(self):
        client, _ = mock_client()
        check = client.verify_receipt("rcpt_does_not_exist")
        self.assertFalse(check["verified"])

    def test_find_filters_by_topic_and_project(self):
        client, _ = mock_client()
        client.save_memory("alpha fact", topic="a", project="p1")
        client.save_memory("alpha other", topic="b", project="p2")
        self.assertEqual(
            client.find_memory("alpha", topic="a")["count"], 1)
        self.assertEqual(
            client.find_memory("alpha", project="p2")["count"], 1)
        self.assertEqual(client.find_memory("alpha")["count"], 2)

    def test_list_tools_exposes_four_memoria_tools(self):
        client, _ = mock_client()
        names = {t["name"] for t in client.list_tools()}
        self.assertEqual(
            names,
            {"save_memory", "find_memory", "get_receipt", "record_outcome"},
        )

    def test_auth_header_and_session_id_propagation(self):
        client, transport = mock_client()
        client.save_memory("header check")
        methods = [r["payload"]["method"] for r in transport.requests]
        self.assertEqual(methods[0], "initialize")
        self.assertIn("notifications/initialized", methods)
        for request in transport.requests:
            self.assertEqual(
                request["headers"]["Authorization"], "Bearer mem_test_offline")
        # After initialize, the server session id must be echoed back.
        later = [r for r in transport.requests
                 if r["payload"]["method"] == "tools/call"]
        self.assertEqual(
            later[0]["headers"]["Mcp-Session-Id"], transport.session_id)

    def test_missing_key_without_mock_raises(self):
        env = dict(os.environ)
        env.pop("MEMORIA_API_KEY", None)
        env.pop("MEMORIA_MOCK", None)
        old = os.environ.copy()
        os.environ.clear()
        os.environ.update(env)
        try:
            with self.assertRaises(MemoriaError):
                MemoriaClient()
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_sse_response_parsing(self):
        body = (
            "event: message\n"
            'data: {"jsonrpc":"2.0","method":"notifications/progress"}\n\n'
            "event: message\n"
            'data: {"jsonrpc":"2.0","id":7,"result":{"ok":true}}\n\n'
        )
        message = _parse_rpc_body(body, request_id=7)
        self.assertEqual(message["result"], {"ok": True})

    def test_jsonrpc_error_raises(self):
        class ErrorTransport:
            def send(self, payload, headers):
                if payload["method"] == "initialize":
                    result = {"protocolVersion": "2025-03-26",
                              "capabilities": {}, "serverInfo": {}}
                    return TransportResponse(
                        200, {}, json.dumps(
                            {"jsonrpc": "2.0", "id": payload.get("id"),
                             "result": result}))
                if payload["method"].startswith("notifications/"):
                    return TransportResponse(202, {}, "")
                return TransportResponse(
                    200, {}, json.dumps(
                        {"jsonrpc": "2.0", "id": payload.get("id"),
                         "error": {"code": -32000, "message": "boom"}}))

            def close(self):
                pass

        client = MemoriaClient(api_key="mem_x", transport=ErrorTransport())
        with self.assertRaises(MemoriaError):
            client.find_memory("anything")

    def test_http_error_raises_without_leaking_key(self):
        class HttpErrorTransport:
            def send(self, payload, headers):
                return TransportResponse(401, {}, "unauthorized")

            def close(self):
                pass

        client = MemoriaClient(api_key="mem_secret_value",
                               transport=HttpErrorTransport())
        with self.assertRaises(MemoriaError) as ctx:
            client.find_memory("anything")
        self.assertIn("401", str(ctx.exception))
        self.assertNotIn("mem_secret_value", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
