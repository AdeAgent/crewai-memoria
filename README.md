# memoria-crewai

CrewAI integration for [Memoria](https://www.memoriaagent.site) long-term
agent memory: four CrewAI tools plus a memory storage adapter, speaking
MCP over Streamable HTTP directly (JSON-RPC 2.0, no heavy MCP SDK).

A crew that uses this remembers across runs: findings saved by today's
run — with a verified receipt — are recalled by tomorrow's run, a
different crew, or a different agent, instead of dying with the process
or sitting in a local file nobody else can read.

```
CrewAI Agent ── tools ──┐
                        ├── memoria_crewai ── MCP JSON-RPC/HTTPS ── Memoria
CrewAI memory storage ──┘     (httpx)          Bearer mem_...        save_memory
                                                                      find_memory
                                                                      get_receipt
                                                                      record_outcome
```

## Features

- **CrewAI tools** — `memoria_save_memory`, `memoria_find_memory`,
  `memoria_get_receipt`, `memoria_record_outcome` as genuine
  `crewai.tools.BaseTool` subclasses with pydantic `args_schema`.
- **Storage adapter** — `MemoriaMemoryStorage` maps CrewAI memory
  storage conventions (generic, long-term-memory, and record-batch
  calling styles) onto Memoria, so crew memory is shared and durable.
- **Verified receipts** — every save returns a receipt; `verify_receipt`
  / the receipt tool fetch it back and check it is the receipt you
  asked for before you trust the memory.
- **Cross-run by construction** — memory lives server-side; the demo
  and tests prove recall from a *fresh process*.
- **Offline mock mode** — an in-process mock MCP server (optionally
  file-backed) with the same JSON-RPC surface, so CI and demos run
  with no API key and no network.
- **Light dependencies** — `httpx` + `pydantic` only; CrewAI itself is
  an optional extra. The client even falls back to stdlib `urllib`
  if `httpx` is unavailable.

## Install

```bash
pip install .                 # client + tools (httpx, pydantic)
pip install ".[crewai]"       # + CrewAI for running real crews
pip install ".[dev]"          # + pytest for the test suite
```

## Configuration

| Environment variable | Meaning |
|---|---|
| `MEMORIA_API_KEY` | Your Memoria key (`mem_...`). Required for live calls. |
| `MEMORIA_MCP_URL` | MCP endpoint (default `https://www.memoriaagent.site/mcp`). |
| `MEMORIA_PROJECT` | Default project tag scoping saves/recalls. |
| `MEMORIA_MOCK=1` | Offline mock mode: no key, no network. |
| `MEMORIA_MOCK_STORE` | JSON file backing the mock store (cross-process). |

Keep the key in the environment only — never in code, never committed.
See `.env.example`.

## Quick start (offline, no key)

```bash
MEMORIA_MOCK=1 python -m memoria_crewai save \
  --note "Deploy window is Friday 02:00 UTC" --topic ops
MEMORIA_MOCK=1 python examples/cross_run_demo.py
MEMORIA_MOCK=1 python examples/two_agent_crew.py --check
```

## Quick start (live)

```bash
export MEMORIA_API_KEY=mem_...
python -m memoria_crewai tools        # inspect the server's tool schemas
python examples/cross_run_demo.py     # save in one process, recall in another
```

## Use in a crew

```python
from crewai import Agent, Crew, Process, Task
from memoria_crewai import MemoriaClient, memoria_tools

client = MemoriaClient(project="my-crew")     # key from MEMORIA_API_KEY
tools = memoria_tools(client, project="my-crew")

researcher = Agent(
    role="Researcher",
    goal="Find verifiable facts; check memory before researching",
    backstory="You save every key finding to Memoria with its reason.",
    tools=tools,
)
writer = Agent(
    role="Writer",
    goal="Write from recalled findings, not guesses",
    backstory="You recall from Memoria and verify receipts.",
    tools=tools,
)
# ... tasks that tell the agents to recall first, save findings,
# verify a receipt, and record the outcome. Full runnable version:
# examples/two_agent_crew.py
```

## Use as CrewAI memory storage

```python
from memoria_crewai import MemoriaClient, MemoriaMemoryStorage

storage = MemoriaMemoryStorage(
    client=MemoriaClient(project="my-crew"), project="my-crew"
)
storage.save("Competitor launched usage-based pricing",
             metadata={"task": "market scan"})
results = storage.search("competitor pricing", limit=5)
# results[0]["context"] -> the remembered note
```

`reset()` is intentionally a no-op returning `False`: Memoria memories
are append-only with verified receipts, so a crew run cannot wipe the
shared audit trail.

## Client API

```python
from memoria_crewai import MemoriaClient

with MemoriaClient(project="my-crew") as client:
    saved = client.save_memory(
        "Fact worth keeping", reason="why", topic="research",
        confidence=0.9, source="crewai",
    )
    found = client.find_memory("fact", topic="research", limit=5)
    check = client.verify_receipt(saved["receipt_id"])   # {"verified": bool, ...}
    client.record_outcome("success", receipt_id=saved["receipt_id"])
    client.list_tools()   # server schemas = source of truth
```

Tool argument mapping: `save_memory(note, reason, topic, confidence,
visibility, shared_with, source, project)`,
`find_memory(query, topic, limit, project)`, plus `get_receipt` and
`record_outcome`. Extra keyword arguments are passed through untouched,
so if the live schema grows fields, they work without a library update
— check `list_tools()` / `python -m memoria_crewai tools` for the
current server schema.

## Cross-run demo

Session 1 saves a uniquely-marked fact and writes its receipt to a
file; session 2 — a separate OS process — recalls the marker and
verifies the receipt. Nothing is shared in-process, so a pass proves
real persistence.

```bash
python examples/cross_run_demo.py                     # mock if no key
MEMORIA_API_KEY=mem_... python examples/cross_run_demo.py   # live
# or manually:
python examples/cross_run_session1_save.py
python examples/cross_run_session2_recall.py
```

## Tests

```bash
pip install ".[dev]"
python -m pytest tests/ -q            # offline; live test skips w/o key
MEMORIA_API_KEY=mem_... python -m pytest tests/test_cross_run.py -q  # + live
python -m unittest discover -s tests  # also works, no pytest needed
```

Coverage: save/find/receipt/outcome round-trip, topic/project filters,
auth header + `Mcp-Session-Id` propagation, SSE and JSON response
parsing, JSON-RPC/HTTP error handling (without leaking the key), the
four CrewAI tools, all three storage calling conventions, and
fresh-process cross-run recall (mock always, live when a key is set).

## How it talks MCP

Plain Streamable HTTP JSON-RPC: `initialize` (capturing the
`Mcp-Session-Id` response header and echoing it afterwards),
`notifications/initialized`, then `tools/list` / `tools/call` with
`Authorization: Bearer <key>` and
`Accept: application/json, text/event-stream`. Both JSON and SSE
response bodies are parsed; `structuredContent` is preferred, with
JSON-in-text-content as fallback.

## Security notes

- The API key is read from the environment, sent only as the
  `Authorization` header to the configured endpoint, and never logged
  or included in error messages.
- Mock mode never touches the network and uses a placeholder key.
- Memories may be shared per `visibility` / `shared_with`; treat
  saved notes as data other agents will read — no secrets in notes.

## Limitations

- Synchronous client (CrewAI tools are synchronous); wrap in a thread
  if you need async.
- The mock is a test double: token-overlap search and SHA-256
  receipts, not Memoria's production ranking/sharing logic.
- `get_receipt` / `record_outcome` identifier fields are passed
  through; confirm the exact field names against `list_tools()` on
  the live server.

## License

MIT — see [LICENSE](LICENSE).
