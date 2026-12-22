"""The only place that reads a clock."""

import time
from dataclasses import dataclass

from ballast.sim.v1.clock_pb2 import ClockAnchor


def wall_us() -> int:
    return time.time_ns() // 1000


def stopwatch_s() -> float:
    """For deadlines, and for measuring how long something took."""
    return time.monotonic()


@dataclass(frozen=True, slots=True)
class Anchor:
    """Where scenario time stands and how fast it runs. The highest revision is the one that holds."""

    revision: int
    wall_us: int
    scenario_us: int
    speed_milli: int

    @classmethod
    def read(cls, message: ClockAnchor) -> Anchor:
        if message.speed_milli < 0 or not message.HasField("anchor_wall"):
            raise ValueError("a clock without a wall time, or running backwards")
        return cls(
            message.revision, message.anchor_wall.ToMicroseconds(), message.anchor_scenario_us, message.speed_milli
        )

    def at(self, wall_us: int) -> int:
        return self.scenario_us + (wall_us - self.wall_us) * self.speed_milli // 1000
