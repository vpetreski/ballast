"""What a model may use, through the Claude writer or through MCP: four questions to the copilot. Every one is a GET."""

from typing import Any
from urllib.parse import quote, urlencode

from copilot import web

EVENTS = (
    "Lists the grid events that are settled and can be explained, newest first."
    " Times are microseconds of scenario time."
)
READ_EVENT = (
    "Everything the copilot knows about one settled grid event without asking for telemetry: the event, the reference"
    " values of the grid, the verdicts on the homes' deliveries, and the settlement's manifest."
    " `sentences` lists what may be said about them."
)
READ_TELEMETRY = (
    "What the homes reported live around the event: one row [moment in microseconds, value] per second. Ask for the"
    " whole grid, or for one district, which can show where power was missing. Ask only for what you need."
    " `sentences` lists what may be said about the answer; it is empty when seconds are missing."
)
SCOPE = '"grid", or a district: "district-00" to "district-19"'
METRIC = (
    '"homes_power_w" (what the homes heard in that second gave together; comes with `reporting`), "reporting" (how many'
    ' homes were heard in that second) or "frequency_median_uhz"'
)
TRY_CURVE = (
    "Compares a response curve with the standard one at the frequency where an event begins. Use it before proposing a"
    " change. Within deadband_uhz of the nominal frequency a home gives nothing (10000 to 30000 microhertz); from"
    " full_at_uhz on it gives full power (400000 to 600000 microhertz). Both in steps of 1000."
)


class Tools:
    def __init__(self, copilot_url: str) -> None:
        self._url = copilot_url

    def list_events(self) -> Any:
        return web.ask(f"{self._url}/v1/events")

    def read_event(self, event_id: str) -> Any:
        return self._evidence(event_id, "")

    def read_telemetry(self, event_id: str, scope: str, metric: str) -> Any:
        return self._evidence(event_id, "/telemetry?" + urlencode({"scope": scope, "metric": metric}))

    def try_curve(self, event_id: str, deadband_uhz: int, full_at_uhz: int) -> Any:
        return self._evidence(
            event_id, "/curve?" + urlencode({"deadband_uhz": deadband_uhz, "full_at_uhz": full_at_uhz})
        )

    def _evidence(self, event_id: str, question: str) -> Any:
        return web.ask(f"{self._url}/v1/events/{quote(event_id, safe='')}/evidence{question}", timeout_s=20)
