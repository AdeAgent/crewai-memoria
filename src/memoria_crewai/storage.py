"""Memoria as a CrewAI memory storage backend.

CrewAI's memory storage interface has shifted across releases
(long-term memory ``save(task_description, metadata, agent)`` /
``search(task_description, latest_n)`` in older versions; record-based
``save(records)`` in newer unified memory). This adapter accepts all of
those calling conventions and maps them onto Memoria's
``save_memory`` / ``find_memory``, so a crew's memory survives process
restarts and is shared across runs instead of living in a local file.

Memoria memories are append-only with verified receipts, so ``reset()``
is intentionally a no-op: wiping shared long-term memory from a crew
run would destroy the audit trail. It returns ``False`` to say so.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from .client import MemoriaClient

logger = logging.getLogger(__name__)


def _extract_results(payload: Any) -> List[Dict[str, Any]]:
    """Normalise find_memory payloads of several plausible shapes."""
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        for key in ("results", "memories", "items", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return [r for r in value if isinstance(r, dict)]
        if payload.get("note"):
            return [payload]
    return []


class MemoriaMemoryStorage:
    """Storage adapter: CrewAI memory in, Memoria MCP out.

    Args:
        client: Existing :class:`MemoriaClient` (created from the
            environment when omitted).
        project: Project tag scoping this crew's memories.
        topic: Default topic tag for saved memories.
        source: Source label recorded with each memory.
    """

    def __init__(
        self,
        client: Optional[MemoriaClient] = None,
        project: Optional[str] = None,
        topic: str = "crewai-memory",
        source: str = "crewai",
    ):
        self.client = client or MemoriaClient(project=project)
        self.project = project
        self.topic = topic
        self.source = source

    # -- save ----------------------------------------------------------------

    def save(self, *args: Any, **kwargs: Any) -> Any:
        """Save one memory. Accepts the CrewAI conventions:

        - ``save(value, metadata=None)``                  (generic)
        - ``save(task_description, metadata, agent)``     (long-term memory)
        - ``save(records=[...])`` / ``save([...])``      (record batches)
        """
        records = kwargs.pop("records", None)
        if records is None and args and isinstance(args[0], (list, tuple)):
            records = list(args[0])
            args = args[1:]
        if records is not None:
            return [self._save_one(record, kwargs) for record in records]

        value = kwargs.pop("value", None)
        if value is None and args:
            value, args = args[0], args[1:]
        metadata = kwargs.pop("metadata", None)
        if metadata is None and args:
            metadata, args = args[0], args[1:]
        agent = kwargs.pop("agent", None)
        if agent is None and args:
            agent = args[0]
        return self._save_one(
            value, kwargs, metadata=metadata, agent=agent
        )

    def _save_one(self, value: Any, options: Dict[str, Any],
                  metadata: Optional[Dict[str, Any]] = None,
                  agent: Any = None) -> Any:
        if isinstance(value, dict):
            metadata = {**(value.get("metadata") or {}), **(metadata or {})}
            note = (
                value.get("note") or value.get("content")
                or value.get("context") or value.get("value")
                or json.dumps(value, default=str)
            )
        else:
            note = str(value)
        reason_parts = []
        if agent is not None:
            reason_parts.append(f"agent={getattr(agent, 'role', agent)}")
        if metadata:
            reason_parts.append(
                "metadata=" + json.dumps(metadata, default=str)[:500]
            )
        return self.client.save_memory(
            note,
            reason=options.get("reason") or ("; ".join(reason_parts) or None),
            topic=options.get("topic") or self.topic,
            confidence=options.get("confidence"),
            source=options.get("source") or self.source,
            project=options.get("project") or self.project,
        )

    # Newer record-based alias.
    def save_records(self, records: List[Any], **kwargs: Any) -> List[Any]:
        return [self._save_one(record, kwargs) for record in records]

    # -- search ----------------------------------------------------------------

    def search(self, query: str, limit: int = 5,
               latest_n: Optional[int] = None,
               score_threshold: Optional[float] = None,
               **kwargs: Any) -> List[Dict[str, Any]]:
        """Recall memories, normalised to CrewAI-ish result dicts.

        Each result carries ``context`` (the note text, the key older
        CrewAI long-term memory expects), plus ``memory_id``,
        ``receipt_id`` when present, ``score`` and the raw payload.
        """
        effective_limit = latest_n or limit
        payload = self.client.find_memory(
            query,
            topic=kwargs.get("topic"),
            limit=effective_limit,
            project=kwargs.get("project") or self.project,
        )
        results = []
        for item in _extract_results(payload):
            score = item.get("score")
            if (score_threshold is not None and isinstance(score, (int, float))
                    and score < score_threshold):
                continue
            results.append({
                "context": item.get("note") or item.get("content") or "",
                "memory_id": item.get("memory_id") or item.get("id"),
                "receipt_id": item.get("receipt_id"),
                "topic": item.get("topic"),
                "score": score,
                "metadata": {
                    k: item.get(k)
                    for k in ("reason", "source", "project", "created_at")
                    if item.get(k) is not None
                },
                "raw": item,
            })
        return results

    # -- lifecycle ---------------------------------------------------------------

    def reset(self) -> bool:
        """No-op by design: Memoria memory is append-only and receipted."""
        logger.warning(
            "MemoriaMemoryStorage.reset() is a no-op: Memoria memories "
            "are append-only with verified receipts."
        )
        return False
