"""What the homes last said. Order and repetition of their messages change nothing."""

from dataclasses import dataclass

import numpy as np
from ballast.device.v1.device_pb2 import DEVICE_HEALTH_OK, DeviceState

from forecast.model import HOLD_S, Fleet, Model, home_key

KWH = 3_600_000  # joules


@dataclass(frozen=True, order=True, slots=True)
class Home:
    """One report. Comparing two of a home gives the newer one; the other fields only decide between equals."""

    at_us: int
    device_id: str
    district_id: str
    rated_w: int
    above_floor_j: int
    healthy: bool

    @classmethod
    def read(cls, m: DeviceState) -> Home:
        if not m.device_id or not m.district_id:
            raise ValueError("a report without a home or a district")
        if m.rated_power_w < 0 or m.stored_j < 0 or m.household_floor_j < 0:
            raise ValueError("a report with a negative power or energy")
        healthy = m.health == DEVICE_HEALTH_OK
        return cls(
            m.meta.event_time_us, m.device_id, m.district_id, m.rated_power_w, m.stored_j - m.household_floor_j, healthy
        )

    @property
    def spare_j(self) -> int:
        """What is left above the household's floor after rated power for 15 minutes. The rule dispatch arms by."""
        return self.above_floor_j - self.rated_w * HOLD_S

    @property
    def eligible(self) -> bool:
        return self.healthy and self.spare_j >= 0


class Homes:
    def __init__(self) -> None:
        self._newest: dict[str, Home] = {}

    def __len__(self) -> int:
        return len(self._newest)

    def take(self, home: Home) -> bool:
        """Whether this changed what can be promised. A home that accepts an order reports again, and nothing is new."""
        held = self._newest.get(home.device_id)
        if held is not None and home <= held:
            return False
        self._newest[home.device_id] = home
        return held is None or (held.district_id, held.rated_w, held.above_floor_j, held.healthy) != (
            home.district_id,
            home.rated_w,
            home.above_floor_j,
            home.healthy,
        )

    def fleet(self, model: Model) -> Fleet:
        homes = self._newest.values()
        districts = tuple(sorted({h.district_id for h in homes}))
        place = {d: n for n, d in enumerate(districts)}
        counted = [h for h in homes if h.eligible]
        return Fleet(
            districts=districts,
            remembered_as=tuple(model.column(d) for d in districts),
            key=np.array([home_key(h.device_id) for h in counted], np.uint64),
            district=np.array([place[h.district_id] for h in counted], np.int64),
            rated_w=np.array([h.rated_w for h in counted], np.int64),
            spare_kwh=np.array([h.spare_j / KWH for h in counted], np.float64),
            known_w=sum(h.rated_w for h in homes),
        )
