"""Memoria MCP client over Streamable HTTP (JSON-RPC 2.0).

Deliberately dependency-light: no MCP SDK. Requests are plain JSON-RPC
POSTs to the Memoria endpoint with ``Authorization: Bearer <key>``.
``httpx`` is used when available; a stdlib ``urllib`` transport is the
fallback so the package also runs in a bare Python install. Tests inject
:class:`~memoria_crewai.mock.MockMemoriaTransport` instead of a network
transport, which is how the offline/CI mode works.

Protocol notes (MCP Streamable HTTP):
- ``initialize`` first; the server may return an ``Mcp-Session-Id``
  header that must be echoed on every later request.
- Then a ``notifications/initialized`` notification (no ``id``).
- Responses may be plain ``application/json`` or ``text/event-stream``
  (SSE ``data:`` lines); both are parsed here.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

DEFAULT_BASE_URL = "https://www.memoriaagent.site/mcp"
PROTOCOL_VERSION = "2025-03-26"


class MemoriaError(RuntimeError):
    """Raised for transport failures and JSON-RPC error responses."""


@dataclass
class TransportResponse:
    status: int
    headers: Dict[str, str] = field(default_factory=dict)  # keys lower-cased
    text: str = ""


class HttpxTransport:
    """Network transport backed by httpx (the declared dependency)."""

    def __init__(self, url: str, timeout: float = 30.0, httpx_transport: Any = None):
        import httpx  # local import: package must import without httpx too

        self._client = httpx.Client(
            timeout=timeout, transport=httpx_transport, follow_redirects=True
        )
        self.url = url

    def send(self, payload: Dict[str, Any], headers: Dict[str, str]) -> TransportResponse:
        try:
            resp = self._client.post(self.url, json=payload, headers=headers)
        except Exception as exc:  # httpx.ConnectError, TimeoutException, ...
            raise MemoriaError(f"Memoria request failed: {exc}") from exc
        return TransportResponse(
            status=resp.status_code,
            headers={k.lower(): v for k, v in resp.headers.items()},
            text=resp.text,
        )

    def close(self) -> None:
        self._client.close()


class UrllibTransport:
    """Stdlib fallback transport (no third-party dependency)."""

    def __init__(self, url: str, timeout: float = 30.0):
        self.url = url
        self.timeout = timeout

    def send(self, payload: Dict[str, Any], headers: Dict[str, str]) -> TransportResponse:
        req = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return TransportResponse(
                    status=resp.status,
                    headers={k.lower(): v for k, v in resp.headers.items()},
                    text=resp.read().decode("utf-8", "replace"),
                )
        except urllib.error.HTTPError as exc:
            return TransportResponse(
                status=exc.code,
                headers={k.lower(): v for k, v in (exc.headers or {}).items()},
                text=exc.read().decode("utf-8", "replace"),
            )
        except (urllib.error.URLError, TimeoutError) as exc:
            raise MemoriaError(f"Memoria request failed: {exc}") from exc

    def close(self) -> None:
        pass


def _default_transport(url: str, timeout: float):
    try:
        return HttpxTransport(url, timeout=timeout)
    except ImportError:
        return UrllibTransport(url, timeout=timeout)


def _parse_rpc_body(text: str, request_id: Optional[int]) -> Optional[Dict[str, Any]]:
    """Parse a JSON or SSE response body into the JSON-RPC message for us."""
    text = (text or "").strip()
    if not text:
        return None
    if text.startswith("{"):
        return json.loads(text)
    # Server-Sent Events: collect data: lines, pick the message whose
    # id matches our request (servers may interleave notifications).
    messages: List[Dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            chunk = line[len("data:"):].strip()
            if chunk and chunk != "[DONE]":
                try:
                    messages.append(json.loads(chunk))
                except json.JSONDecodeError:
                    continue
    for msg in messages:
        if request_id is not None and msg.get("id") == request_id:
            return msg
    return messages[-1] if messages else None


def _unwrap_tool_result(result: Any) -> Any:
    """Normalise an MCP tools/call result into plain Python data.

    Preference order: ``structuredContent`` -> JSON text in ``content``
    blocks -> raw text -> the result object itself.
    """
    if not isinstance(result, dict):
        return result
    if isinstance(result.get("structuredContent"), (dict, list)):
        return result["structuredContent"]
    texts = [
        block.get("text", "")
        for block in result.get("content", [])
        if isinstance(block, dict) and block.get("type") == "text"
    ]
    if texts:
        joined = "\n".join(t for t in texts if t)
        try:
            return json.loads(joined)
        except (json.JSONDecodeError, ValueError):
            return {"text": joined, "is_error": bool(result.get("isError"))}
    return result


class MemoriaClient:
    """Synchronous client for the Memoria MCP tools.

    Args:
        api_key: Bearer key (``mem_...``). Defaults to ``MEMORIA_API_KEY``.
            Required for live calls; never hard-code or commit it.
        base_url: MCP endpoint. Defaults to ``MEMORIA_MCP_URL`` or the
            public Memoria endpoint.
        project: Default project tag sent with save/find when the caller
            does not pass one. Defaults to ``MEMORIA_PROJECT``.
        transport: Injectable transport (tests / mock mode). Anything
            with ``send(payload, headers) -> TransportResponse``.
        mock: When True (or ``MEMORIA_MOCK=1``) and no transport is
            given, use the in-process mock server. Offline only: nothing
            leaves the machine and no real key is needed.
        timeout: Per-request timeout in seconds.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        project: Optional[str] = None,
        transport: Any = None,
        mock: Optional[bool] = None,
        timeout: float = 30.0,
    ):
        self.base_url = base_url or os.environ.get("MEMORIA_MCP_URL") or DEFAULT_BASE_URL
        self.project = project or os.environ.get("MEMORIA_PROJECT") or None
        if mock is None:
            mock = os.environ.get("MEMORIA_MOCK", "").strip() in ("1", "true", "yes")
        self.mock = bool(mock)
        self.api_key = api_key or os.environ.get("MEMORIA_API_KEY") or None
        if transport is not None:
            self._transport = transport
        elif self.mock:
            from .mock import MockMemoriaTransport

            self._transport = MockMemoriaTransport(
                store_path=os.environ.get("MEMORIA_MOCK_STORE") or None
            )
            if not self.api_key:
                self.api_key = "mock"  # placeholder, mock mode only
        else:
            if not self.api_key:
                raise MemoriaError(
                    "MEMORIA_API_KEY is not set. Export your mem_ key, or set "
                    "MEMORIA_MOCK=1 for the offline mock."
                )
            self._transport = _default_transport(self.base_url, timeout)
        self._session_id: Optional[str] = None
        self._next_id = 0
        self._initialized = False
        self.server_info: Dict[str, Any] = {}

    # -- low-level JSON-RPC -------------------------------------------------

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _rpc(self, method: str, params: Optional[Dict[str, Any]] = None,
             notification: bool = False) -> Any:
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        request_id: Optional[int] = None
        if not notification:
            self._next_id += 1
            request_id = self._next_id
            payload["id"] = request_id
        if params is not None:
            payload["params"] = params
        resp = self._transport.send(payload, self._headers())
        session = resp.headers.get("mcp-session-id")
        if session:
            self._session_id = session
        if resp.status >= 400:
            raise MemoriaError(
                f"Memoria {method} failed with HTTP {resp.status}: "
                f"{resp.text[:300]}"
            )
        if notification:
            return None
        message = _parse_rpc_body(resp.text, request_id)
        if message is None:
            raise MemoriaError(f"Memoria {method} returned an empty response")
        if "error" in message and message["error"]:
            err = message["error"]
            raise MemoriaError(
                f"Memoria {method} JSON-RPC error "
                f"{err.get('code')}: {err.get('message')}"
            )
        return message.get("result")

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        result = self._rpc(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "memoria-crewai", "version": "0.1.0"},
            },
        )
        if isinstance(result, dict):
            self.server_info = result.get("serverInfo", {}) or {}
        self._rpc("notifications/initialized", {}, notification=True)
        self._initialized = True

    # -- MCP surface ---------------------------------------------------------

    def list_tools(self) -> List[Dict[str, Any]]:
        """Return the server's tool definitions (source of truth for schemas)."""
        self._ensure_initialized()
        result = self._rpc("tools/list", {})
        if isinstance(result, dict):
            return result.get("tools", []) or []
        return []

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Any:
        self._ensure_initialized()
        result = self._rpc(
            "tools/call", {"name": name, "arguments": arguments or {}}
        )
        data = _unwrap_tool_result(result)
        if isinstance(result, dict) and result.get("isError"):
            raise MemoriaError(f"Memoria tool {name} returned an error: {data}")
        return data

    # -- Memoria tools --------------------------------------------------------

    def save_memory(
        self,
        note: str,
        reason: Optional[str] = None,
        topic: Optional[str] = None,
        confidence: Optional[float] = None,
        visibility: Optional[str] = None,
        shared_with: Optional[Any] = None,
        source: Optional[str] = None,
        project: Optional[str] = None,
        **extra: Any,
    ) -> Any:
        """Persist a memory; returns the server payload incl. its receipt."""
        args: Dict[str, Any] = {"note": note}
        for key, value in (
            ("reason", reason), ("topic", topic), ("confidence", confidence),
            ("visibility", visibility), ("shared_with", shared_with),
            ("source", source), ("project", project or self.project),
        ):
            if value is not None:
                args[key] = value
        args.update(extra)
        return self.call_tool("save_memory", args)

    def find_memory(
        self,
        query: str,
        topic: Optional[str] = None,
        limit: Optional[int] = None,
        project: Optional[str] = None,
        **extra: Any,
    ) -> Any:
        """Recall memories matching ``query`` (works across runs/processes)."""
        args: Dict[str, Any] = {"query": query}
        for key, value in (
            ("topic", topic), ("limit", limit),
            ("project", project or self.project),
        ):
            if value is not None:
                args[key] = value
        args.update(extra)
        return self.call_tool("find_memory", args)

    def get_receipt(self, receipt_id: Optional[str] = None, **extra: Any) -> Any:
        """Fetch the verified receipt for a saved memory.

        Extra keyword arguments are passed through untouched, so callers
        can use whichever identifier the live server schema expects
        (inspect it with :meth:`list_tools`).
        """
        args: Dict[str, Any] = {}
        if receipt_id is not None:
            args["receipt_id"] = receipt_id
        args.update(extra)
        return self.call_tool("get_receipt", args)

    def record_outcome(
        self,
        outcome: Optional[str] = None,
        receipt_id: Optional[str] = None,
        memory_id: Optional[str] = None,
        note: Optional[str] = None,
        **extra: Any,
    ) -> Any:
        """Record what happened after a recalled memory was used."""
        args: Dict[str, Any] = {}
        for key, value in (
            ("outcome", outcome), ("receipt_id", receipt_id),
            ("memory_id", memory_id), ("note", note),
        ):
            if value is not None:
                args[key] = value
        args.update(extra)
        return self.call_tool("record_outcome", args)

    def verify_receipt(self, receipt_id: str) -> Dict[str, Any]:
        """Fetch a receipt and check it really is the one we asked for.

        Returns ``{"verified": bool, "receipt": <server payload>}``.
        ``verified`` means the server returned a receipt whose id (under
        any of the usual field names) matches ``receipt_id``; when the
        payload carries no id field at all, presence of a hash/status is
        accepted and reported as-is rather than over-claimed.
        """
        try:
            receipt = self.get_receipt(receipt_id)
        except MemoriaError as exc:
            return {"verified": False, "receipt": None, "error": str(exc)}
        verified = False
        if isinstance(receipt, dict):
            ids = [
                receipt.get(k)
                for k in ("receipt_id", "id", "memory_id")
                if receipt.get(k)
            ]
            nested = receipt.get("receipt")
            if isinstance(nested, dict):
                ids += [
                    nested.get(k)
                    for k in ("receipt_id", "id", "memory_id")
                    if nested.get(k)
                ]
            if ids:
                verified = receipt_id in ids
            else:
                verified = any(
                    receipt.get(k) for k in ("hash", "sha256", "status", "created_at")
                )
        return {"verified": bool(verified), "receipt": receipt}

    # -- lifecycle -------------------------------------------------------------

    def close(self) -> None:
        close = getattr(self._transport, "close", None)
        if callable(close):
            close()

    def __enter__(self) -> "MemoriaClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
