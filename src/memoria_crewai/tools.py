"""CrewAI tools backed by Memoria.

When CrewAI is installed these are genuine ``crewai.tools.BaseTool``
subclasses (``name`` / ``description`` / ``args_schema`` / ``_run``), so
they drop straight into ``Agent(tools=[...])``. When CrewAI is absent
(e.g. CI running the offline tests) a minimal shim with the same
interface is used, so importing this module never requires the heavy
CrewAI dependency. Tool results are JSON strings, as CrewAI expects.
"""

from __future__ import annotations

import json
from typing import Any, List, Optional, Type

try:  # pydantic ships with CrewAI; declared as a core dependency too
    from pydantic import BaseModel, Field
except ImportError:  # pragma: no cover - bare stdlib fallback
    BaseModel = object  # type: ignore[assignment,misc]

    def Field(default=None, **_kwargs):  # type: ignore[no-redef]
        return default


try:
    from crewai.tools import BaseTool

    CREWAI_AVAILABLE = True
except ImportError:
    try:
        from crewai_tools import BaseTool  # type: ignore[no-redef]

        CREWAI_AVAILABLE = True
    except ImportError:
        CREWAI_AVAILABLE = False

        class BaseTool:  # type: ignore[no-redef]
            """Minimal stand-in mirroring the CrewAI BaseTool interface."""

            name: str = ""
            description: str = ""
            args_schema: Optional[Type[Any]] = None

            def __init__(self, **kwargs: Any):
                for key, value in kwargs.items():
                    setattr(self, key, value)

            def _run(self, **kwargs: Any) -> str:  # pragma: no cover
                raise NotImplementedError

            def run(self, **kwargs: Any) -> str:
                return self._run(**kwargs)


from .client import MemoriaClient


class SaveMemoryInput(BaseModel):
    note: str = Field(..., description="The fact/decision to remember, in full.")
    reason: Optional[str] = Field(None, description="Why this is worth remembering.")
    topic: Optional[str] = Field(None, description="Topic tag, e.g. 'research'.")
    confidence: Optional[float] = Field(None, description="Confidence 0.0-1.0.")
    visibility: Optional[str] = Field(None, description="Visibility, if supported.")
    source: Optional[str] = Field(None, description="Where the memory came from.")


class FindMemoryInput(BaseModel):
    query: str = Field(..., description="What to recall, in natural language.")
    topic: Optional[str] = Field(None, description="Restrict to a topic tag.")
    limit: Optional[int] = Field(None, description="Max results to return.")


class GetReceiptInput(BaseModel):
    receipt_id: str = Field(..., description="Receipt id from a save_memory result.")


class RecordOutcomeInput(BaseModel):
    outcome: str = Field(..., description="What happened after using the memory.")
    receipt_id: Optional[str] = Field(None, description="Receipt of the memory used.")
    memory_id: Optional[str] = Field(None, description="Memory id that was used.")
    note: Optional[str] = Field(None, description="Extra detail about the outcome.")


class _MemoriaToolBase(BaseTool):
    """Shared plumbing: holds the client, renders results as JSON."""

    # CrewAI/pydantic: allow arbitrary attributes on the tool instance.
    model_config = {"arbitrary_types_allowed": True}

    def __init__(self, client: Optional[MemoriaClient] = None,
                 project: Optional[str] = None, **kwargs: Any):
        super().__init__(**kwargs)
        # object.__setattr__ works for both pydantic models and the shim.
        object.__setattr__(self, "_client", client or MemoriaClient(project=project))
        object.__setattr__(self, "_project", project)

    @property
    def client(self) -> MemoriaClient:
        return self._client  # type: ignore[attr-defined]

    @staticmethod
    def _render(data: Any) -> str:
        return json.dumps(data, ensure_ascii=False, default=str)


class MemoriaSaveTool(_MemoriaToolBase):
    name: str = "memoria_save_memory"
    description: str = (
        "Save an important fact, decision or finding to Memoria long-term "
        "memory so future runs (and other agents) can recall it. Returns "
        "the memory plus its verified receipt id."
    )
    args_schema: Type[BaseModel] = SaveMemoryInput

    def _run(self, note: str, reason: Optional[str] = None,
             topic: Optional[str] = None, confidence: Optional[float] = None,
             visibility: Optional[str] = None,
             source: Optional[str] = None, **_kwargs: Any) -> str:
        return self._render(self.client.save_memory(
            note, reason=reason, topic=topic, confidence=confidence,
            visibility=visibility, source=source or "crewai",
            project=self._project,  # type: ignore[attr-defined]
        ))


class MemoriaFindTool(_MemoriaToolBase):
    name: str = "memoria_find_memory"
    description: str = (
        "Recall relevant memories from Memoria long-term memory, including "
        "memories saved by earlier runs or other agents. Call this before "
        "starting work that may depend on prior findings."
    )
    args_schema: Type[BaseModel] = FindMemoryInput

    def _run(self, query: str, topic: Optional[str] = None,
             limit: Optional[int] = None, **_kwargs: Any) -> str:
        return self._render(self.client.find_memory(
            query, topic=topic, limit=limit,
            project=self._project,  # type: ignore[attr-defined]
        ))


class MemoriaReceiptTool(_MemoriaToolBase):
    name: str = "memoria_get_receipt"
    description: str = (
        "Fetch and verify the receipt for a previously saved Memoria "
        "memory, proving it was stored."
    )
    args_schema: Type[BaseModel] = GetReceiptInput

    def _run(self, receipt_id: str, **_kwargs: Any) -> str:
        return self._render(self.client.verify_receipt(receipt_id))


class MemoriaOutcomeTool(_MemoriaToolBase):
    name: str = "memoria_record_outcome"
    description: str = (
        "Record the outcome of acting on a recalled Memoria memory "
        "(success, failure, correction) so future recalls improve."
    )
    args_schema: Type[BaseModel] = RecordOutcomeInput

    def _run(self, outcome: str, receipt_id: Optional[str] = None,
             memory_id: Optional[str] = None, note: Optional[str] = None,
             **_kwargs: Any) -> str:
        return self._render(self.client.record_outcome(
            outcome, receipt_id=receipt_id, memory_id=memory_id, note=note,
        ))


def memoria_tools(
    client: Optional[MemoriaClient] = None,
    project: Optional[str] = None,
) -> List[BaseTool]:
    """All four Memoria tools sharing one client, ready for an Agent."""
    shared = client or MemoriaClient(project=project)
    return [
        MemoriaSaveTool(client=shared, project=project),
        MemoriaFindTool(client=shared, project=project),
        MemoriaReceiptTool(client=shared, project=project),
        MemoriaOutcomeTool(client=shared, project=project),
    ]
