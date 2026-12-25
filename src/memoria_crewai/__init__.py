"""CrewAI integration for Memoria long-term memory (MCP, Streamable HTTP).

Quick start::

    from memoria_crewai import MemoriaClient, memoria_tools

    client = MemoriaClient()            # MEMORIA_API_KEY from the env
    tools = memoria_tools(client)       # CrewAI BaseTool list for an Agent
    client.save_memory("...", topic="research")
    client.find_memory("...")           # recalls across runs/processes

Offline (no key, no network): ``MemoriaClient(mock=True)`` or
``MEMORIA_MOCK=1``.
"""

from .client import DEFAULT_BASE_URL, MemoriaClient, MemoriaError
from .mock import MockMemoriaStore, MockMemoriaTransport
from .storage import MemoriaMemoryStorage
from .tools import (
    CREWAI_AVAILABLE,
    MemoriaFindTool,
    MemoriaOutcomeTool,
    MemoriaReceiptTool,
    MemoriaSaveTool,
    memoria_tools,
)

__version__ = "0.1.0"

__all__ = [
    "DEFAULT_BASE_URL",
    "MemoriaClient",
    "MemoriaError",
    "MemoriaMemoryStorage",
    "MemoriaSaveTool",
    "MemoriaFindTool",
    "MemoriaReceiptTool",
    "MemoriaOutcomeTool",
    "memoria_tools",
    "MockMemoriaStore",
    "MockMemoriaTransport",
    "CREWAI_AVAILABLE",
    "__version__",
]
