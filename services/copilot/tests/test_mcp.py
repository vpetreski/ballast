"""The MCP server as a client starts it: a process of its own, over stdio."""

import json
import os
import sys
from pathlib import Path
from typing import Any

import anyio
from mcp import ClientSession, StdioServerParameters, stdio_client

from evaluation import replay
from tests.servers import served
from tests.worlds import EVENT_ID, notebook, pulse

HERE = Path(__file__).parents[1]


def test_a_client_can_ask_and_nothing_else() -> None:
    async def talk(url: str) -> dict[str, Any]:
        env = {"PATH": os.environ["PATH"], "PYTHONPATH": "src", "COPILOT_URL": url}
        server = StdioServerParameters(command=sys.executable, args=["-m", "copilot.mcp_server"], env=env, cwd=HERE)
        async with stdio_client(server) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            about = {"event_id": EVENT_ID}
            return {
                "tools": tools,
                "events": await client.call_tool("list_events", {}),
                "event": await client.call_tool("read_event", about),
                "power": await client.call_tool("read_telemetry", about | {"scope": "grid", "metric": "reporting"}),
                "wrong": await client.call_tool(
                    "read_telemetry", about | {"scope": "all; drop", "metric": "reporting"}
                ),
                "missing": await client.call_tool("read_event", {"event_id": "../proposals"}),
            }

    with served(replay.app({EVENT_ID: notebook(ask=pulse(lambda _: 50, heard=50))})) as url:
        said = anyio.run(talk, url)
    assert [t.name for t in said["tools"]] == ["list_events", "read_event", "read_telemetry", "try_curve"]
    assert all(t.annotations.read_only_hint for t in said["tools"])
    event = json.loads(said["event"].content[0].text)
    assert "The frequency fell to 49.195 Hz, 1.9 s after the event began." in [s["text"] for s in event["sentences"]]
    assert "at least 50 homes were heard" in said["power"].content[0].text
    assert EVENT_ID in said["events"].content[0].text
    assert said["wrong"].is_error
    assert "scope is grid or district-NN" in said["wrong"].content[0].text
    assert said["missing"].is_error
