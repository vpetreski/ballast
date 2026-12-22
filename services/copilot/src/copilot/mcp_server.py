"""The same four questions for any MCP client, over stdio: `python -m copilot.mcp_server`. It holds no credential."""

import os
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

from copilot import tools, web

INSTRUCTIONS = (
    "Explains events of the simulated Ballast grid. Every answer carries `sentences`: statements that the copilot has"
    " verified against the cited rows. State facts about an event only in these words, and give their query_id."
    " Nothing here can change anything: a person in the control room decides on a change of the response curve."
)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

EventId = Annotated[str, Field(description="An event_id from list_events")]


def server(copilot_url: str) -> MCPServer[Any]:
    ask = tools.Tools(copilot_url)
    mcp: MCPServer[Any] = MCPServer("ballast-copilot", instructions=INSTRUCTIONS, log_level="WARNING")

    def answer(question: Any, *args: str | int) -> Any:
        try:
            return question(*args)
        except web.Refused as e:
            raise ToolError(e.why) from None
        except (OSError, ValueError) as e:
            raise ToolError(f"the copilot did not answer: {e}") from None

    @mcp.tool(description=tools.EVENTS, annotations=READ_ONLY, structured_output=False)
    def list_events() -> Any:
        return answer(ask.list_events)

    @mcp.tool(description=tools.READ_EVENT, annotations=READ_ONLY, structured_output=False)
    def read_event(event_id: EventId) -> Any:
        return answer(ask.read_event, event_id)

    @mcp.tool(description=tools.READ_TELEMETRY, annotations=READ_ONLY, structured_output=False)
    def read_telemetry(
        event_id: EventId,
        scope: Annotated[str, Field(description=tools.SCOPE)],
        metric: Annotated[str, Field(description=tools.METRIC)],
    ) -> Any:
        return answer(ask.read_telemetry, event_id, scope, metric)

    @mcp.tool(description=tools.TRY_CURVE, annotations=READ_ONLY, structured_output=False)
    def try_curve(event_id: EventId, deadband_uhz: int, full_at_uhz: int) -> Any:
        return answer(ask.try_curve, event_id, deadband_uhz, full_at_uhz)

    return mcp


if __name__ == "__main__":
    server(os.environ.get("COPILOT_URL", "http://copilot:7460")).run("stdio")
