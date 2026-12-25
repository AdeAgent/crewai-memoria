"""In-process mock of the Memoria MCP server (offline / CI mode).

Implements the same JSON-RPC surface as the live endpoint —
``initialize``, ``tools/list``, ``tools/call`` for ``save_memory``,
``find_memory``, ``get_receipt`` and ``record_outcome`` — with real
persistence semantics: memories saved through one client instance are
found by another, and with ``store_path`` (or ``MEMORIA_MOCK_STORE``)
the store is a JSON file, so a *fresh process* recalls what an earlier
process saved. That is what makes the cross-run test meaningful without
a network or an API key.

Receipts carry a SHA-256 hash over the memory content, mirroring the
live service's verified-receipt idea. This mock is a test double, not a
reimplementation of Memoria's ranking/sharing logic.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .client import TransportResponse

TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "name": "save_memory",
        "description": "Save a memory note with an optional reason/topic.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "note": {"type": "string"},
                "reason": {"type": "string"},
                "topic": {"type": "string"},
                "confidence": {"type": "number"},
                "visibility": {"type": "string"},
                "shared_with": {"type": ["array", "string"]},
                "source": {"type": "string"},
                "project": {"type": "string"},
            },
            "required": ["note"],
        },
    },
    {
        "name": "find_memory",
        "description": "Find memories matching a query.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "topic": {"type": "string"},
                "limit": {"type": "integer"},
                "project": {"type": "string"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_receipt",
        "description": "Get the verified receipt for a saved memory.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "receipt_id": {"type": "string"},
                "memory_id": {"type": "string"},
            },
        },
    },
    {
        "name": "record_outcome",
        "description": "Record the outcome of using a recalled memory.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "outcome": {"type": "string"},
                "receipt_id": {"type": "string"},
                "memory_id": {"type": "string"},
                "note": {"type": "string"},
            },
        },
    },
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tokens(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


class MockMemoriaStore:
    """Dict-backed store, optionally persisted to a JSON file."""

    def __init__(self, store_path: Optional[str] = None):
        self.store_path = store_path
        self._lock = threading.Lock()
        self.data: Dict[str, Any] = {"memories": [], "receipts": {}, "outcomes": []}
        if store_path and os.path.exists(store_path):
            with open(store_path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                self.data.update(loaded)

    def _persist(self) -> None:
        if not self.store_path:
            return
        directory = os.path.dirname(os.path.abspath(self.store_path))
        os.makedirs(directory, exist_ok=True)
        tmp = f"{self.store_path}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=2)
        os.replace(tmp, self.store_path)

    def save_memory(self, args: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            memory_id = f"mem_{uuid.uuid4().hex[:16]}"
            receipt_id = f"rcpt_{uuid.uuid4().hex[:16]}"
            digest = hashlib.sha256(
                json.dumps(
                    {"note": args.get("note"), "topic": args.get("topic"),
                     "project": args.get("project")},
                    sort_keys=True,
                ).encode("utf-8")
            ).hexdigest()
            memory = {
                "memory_id": memory_id,
                "note": args.get("note"),
                "reason": args.get("reason"),
                "topic": args.get("topic"),
                "confidence": args.get("confidence"),
                "visibility": args.get("visibility"),
                "shared_with": args.get("shared_with"),
                "source": args.get("source"),
                "project": args.get("project"),
                "created_at": _now(),
            }
            receipt = {
                "receipt_id": receipt_id,
                "memory_id": memory_id,
                "hash": digest,
                "status": "verified",
                "created_at": memory["created_at"],
            }
            self.data["memories"].append(memory)
            self.data["receipts"][receipt_id] = receipt
            self._persist()
            return {"memory": memory, "receipt": receipt,
                    "receipt_id": receipt_id, "memory_id": memory_id}

    def find_memory(self, args: Dict[str, Any]) -> Dict[str, Any]:
        query_tokens = _tokens(args.get("query", ""))
        limit = int(args.get("limit") or 10)
        scored = []
        for memory in self.data["memories"]:
            if args.get("topic") and memory.get("topic") != args["topic"]:
                continue
            if args.get("project") and memory.get("project") != args["project"]:
                continue
            haystack = _tokens(
                f"{memory.get('note') or ''} {memory.get('topic') or ''} "
                f"{memory.get('reason') or ''}"
            )
            overlap = len(query_tokens & haystack)
            # Exact substring (e.g. a unique marker) always matches.
            if args.get("query") and args["query"] in (memory.get("note") or ""):
                overlap += 100
            if overlap:
                scored.append((overlap, memory))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        results = [
            {**memory, "score": score} for score, memory in scored[:limit]
        ]
        return {"results": results, "count": len(results)}

    def get_receipt(self, args: Dict[str, Any]) -> Dict[str, Any]:
        receipt_id = args.get("receipt_id")
        if receipt_id and receipt_id in self.data["receipts"]:
            return dict(self.data["receipts"][receipt_id])
        memory_id = args.get("memory_id") or receipt_id
        for receipt in self.data["receipts"].values():
            if receipt["memory_id"] == memory_id:
                return dict(receipt)
        return {"error": "receipt not found", "receipt_id": receipt_id}

    def record_outcome(self, args: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            outcome = {
                "outcome_id": f"out_{uuid.uuid4().hex[:16]}",
                "outcome": args.get("outcome"),
                "receipt_id": args.get("receipt_id"),
                "memory_id": args.get("memory_id"),
                "note": args.get("note"),
                "created_at": _now(),
            }
            self.data["outcomes"].append(outcome)
            self._persist()
            return {"recorded": True, **outcome}


class MockMemoriaTransport:
    """Transport double speaking MCP JSON-RPC to a MockMemoriaStore."""

    def __init__(
        self,
        store: Optional[MockMemoriaStore] = None,
        store_path: Optional[str] = None,
    ):
        self.store = store or MockMemoriaStore(store_path=store_path)
        self.requests: List[Dict[str, Any]] = []  # for test assertions
        self.session_id = f"mock-session-{uuid.uuid4().hex[:8]}"

    def send(self, payload: Dict[str, Any], headers: Dict[str, str]) -> TransportResponse:
        self.requests.append({"payload": payload, "headers": dict(headers)})
        method = payload.get("method")
        request_id = payload.get("id")
        params = payload.get("params") or {}

        def ok(result: Any, extra_headers: Optional[Dict[str, str]] = None):
            body = {"jsonrpc": "2.0", "id": request_id, "result": result}
            return TransportResponse(
                status=200,
                headers={"content-type": "application/json", **(extra_headers or {})},
                text=json.dumps(body),
            )

        if method == "initialize":
            return ok(
                {
                    "protocolVersion": params.get("protocolVersion", "2025-03-26"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "memoria-mock", "version": "0.1.0"},
                },
                extra_headers={"mcp-session-id": self.session_id},
            )
        if method and method.startswith("notifications/"):
            return TransportResponse(status=202, headers={}, text="")
        if method == "tools/list":
            return ok({"tools": TOOL_SCHEMAS})
        if method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            handler = getattr(self.store, name, None)
            if handler is None or name not in {t["name"] for t in TOOL_SCHEMAS}:
                return ok({
                    "isError": True,
                    "content": [{"type": "text",
                                 "text": json.dumps({"error": f"unknown tool {name}"})}],
                })
            data = handler(args)
            return ok({
                "structuredContent": data,
                "content": [{"type": "text", "text": json.dumps(data)}],
                "isError": bool(isinstance(data, dict) and data.get("error")),
            })
        body = {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32601, "message": f"method not found: {method}"},
        }
        return TransportResponse(status=200, headers={}, text=json.dumps(body))

    def close(self) -> None:
        pass
