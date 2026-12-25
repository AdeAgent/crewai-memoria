"""Two-agent CrewAI crew with Memoria long-term memory.

Agent 1 (Researcher) recalls prior findings, does the research task,
and saves the key finding to Memoria. Agent 2 (Writer) recalls from
Memoria — including findings saved by *previous runs* of this crew —
and writes the brief. Run it twice: the second run starts from what
the first one remembered.

Requirements:
    pip install "memoria-crewai[crewai]"     # or: pip install crewai
    export MEMORIA_API_KEY=mem_...           # your Memoria key
    export OPENAI_API_KEY=sk-...             # or your CrewAI LLM config

Offline smoke check (no LLM, no key) — just verifies imports/tools:
    MEMORIA_MOCK=1 python examples/two_agent_crew.py --check
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from memoria_crewai import MemoriaClient, memoria_tools  # noqa: E402

PROJECT = os.environ.get("MEMORIA_PROJECT", "crewai-memoria-demo")


def build_crew(topic: str):
    """Construct the crew. Imported lazily so --check needs no CrewAI."""
    from crewai import Agent, Crew, Process, Task

    client = MemoriaClient(project=PROJECT)
    tools = memoria_tools(client, project=PROJECT)
    save_tool, find_tool = tools[0], tools[1]

    researcher = Agent(
        role="Researcher",
        goal=f"Find the most important, verifiable facts about {topic}",
        backstory=(
            "You check long-term memory before researching, so you never "
            "redo work a previous run already did. You save every key "
            "finding to Memoria with its reason, so future runs and "
            "other agents can build on it."
        ),
        tools=[find_tool, save_tool],
        verbose=True,
    )
    writer = Agent(
        role="Writer",
        goal="Write a short, accurate brief from remembered findings",
        backstory=(
            "You write only from findings you can recall from Memoria "
            "or that the researcher handed you — never from guesses. "
            "You record the outcome when the brief is done."
        ),
        tools=tools,  # find + save + receipt + outcome
        verbose=True,
    )

    research_task = Task(
        description=(
            f"1) Use memoria_find_memory to recall anything already known "
            f"about '{topic}'. 2) Research what is missing. 3) Save each "
            f"key finding with memoria_save_memory (topic='research', "
            f"with a reason). 4) Report the findings and the receipt ids "
            f"returned by the saves."
        ),
        expected_output="Key findings about the topic, each with its Memoria receipt id.",
        agent=researcher,
    )
    writing_task = Task(
        description=(
            f"Use memoria_find_memory to recall the research findings "
            f"about '{topic}' (including any from earlier runs), verify "
            f"one receipt with memoria_get_receipt, then write a brief "
            f"of at most 200 words. Finish by recording the outcome with "
            f"memoria_record_outcome."
        ),
        expected_output="A <=200-word brief grounded in recalled Memoria findings.",
        agent=writer,
        context=[research_task],
    )

    return Crew(
        agents=[researcher, writer],
        tasks=[research_task, writing_task],
        process=Process.sequential,
        verbose=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", default="agent long-term memory")
    parser.add_argument(
        "--check", action="store_true",
        help="offline check: build tools against the mock, no LLM call",
    )
    args = parser.parse_args()

    if args.check:
        client = MemoriaClient(project=PROJECT, mock=True)
        tools = memoria_tools(client, project=PROJECT)
        print("tools:", [t.name for t in tools])
        saved = client.save_memory(
            f"Check memory about {args.topic}", topic="research",
            reason="two_agent_crew --check",
        )
        print("saved receipt:", saved["receipt_id"])
        found = client.find_memory(args.topic)
        print("recalled:", found["count"], "memory(ies)")
        print("CHECK OK (mock mode; install crewai + set keys for a live run)")
        return 0

    if not os.environ.get("MEMORIA_API_KEY"):
        print("MEMORIA_API_KEY is not set; export your mem_ key first "
              "(or run with --check for the offline mock).", file=sys.stderr)
        return 2
    try:
        crew = build_crew(args.topic)
    except ImportError as exc:
        print(f"CrewAI is not installed ({exc}). "
              "Install it with: pip install crewai", file=sys.stderr)
        return 2
    result = crew.kickoff()
    print("\n=== Crew result ===\n")
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
