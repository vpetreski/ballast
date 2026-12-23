"""What must come out, worked out without asking any service: the fall from the reference model, the money from the tariff.

The tariff is written a second time here, from the table in services/ledger/README.md. It shares no code with the ledger.
"""

import sys
from bisect import bisect
from collections import Counter
from functools import cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "conformance/reference"))
import island  # noqa: E402

US = 1_000_000
JOULES_PER_MWH = 3_600_000_000
SC = island.SCENARIO


class Fall:
    """One trip as the reference model tells it, with every home delivering `share_w` at full power."""

    def __init__(self, share_w: int, homes_act: bool = True):
        run = island.simulate(share_w * SC["homes"]["count"] / 1e6 if homes_act else 0.0)
        self.times = [t for t, *_ in run["trace"]]
        self.hertz = [hz for _, hz, *_ in run["trace"]]
        self.nadir_hz = run["nadir_hz"]
        self.cut_after_s = run["first_cut_after_trip_s"]
        self.home_j = round(run["homes_energy_mj"] * 1e6 / SC["homes"]["count"])
        low = [t for t, hz in zip(self.times, self.hertz) if hz < SC["detector"]["open_below_hz"]]
        # The homes measure what the frequency was one window ago.
        self.opens_s = low[0] + SC["droop"]["measurement_delay_s"]
        self.above_again_s = low[-1]
        asked = [t for t, hz in zip(self.times, self.hertz) if hz < SC["grid"]["nominal_hz"] - SC["droop"]["deadband_hz"]]
        # A home closes its book after 30 s without being asked for power, and hands it in.
        self.hands_in_s = asked[-1] + SC["droop"]["measurement_delay_s"] + 30

    def hz(self, at_s: float) -> float:
        """The frequency so many seconds after the run began."""
        n = min(max(bisect(self.times, at_s), 1), len(self.times) - 1)
        (t0, t1), (f0, f1) = self.times[n - 1 : n + 1], self.hertz[n - 1 : n + 1]
        return f0 + (f1 - f0) * min(max((at_s - t0) / (t1 - t0), 0.0), 1.0)


fall = cache(Fall)


def heard(readings: list[tuple[str, int, int, int]]) -> dict | None:
    """The first event in these live readings, (device, sequence, microseconds, microhertz), in whatever order they come.

    The live path may lose readings, so the model cannot say in which second the homes were *heard* to be in trouble. This
    can. It follows the rule in services/pulse/README.md and shares no code with pulse, and it sees everything at once.
    """
    slots: dict[int, dict[str, tuple[int, int]]] = {}
    for device, sequence, at_us, uhz in readings:
        slot = slots.setdefault(at_us // 100_000, {})
        slot[device] = max(slot.get(device, (0, 0)), (sequence, uhz))
    low, high, wait_us = (round(SC["detector"][k] * US) for k in ("open_below_hz", "close_above_hz", "close_after_s"))
    votes: dict[str, tuple[int, int]] = {}
    event, calm_us, before_us = None, None, None
    for number in sorted(slots):
        for device, reading in slots[number].items():
            votes[device] = max(votes.get(device, (0, 0)), reading)
        if len(votes) < 5:
            continue  # two broken sensors must not decide: the next tenth of a second joins this one
        uhz = sorted(f for _, f in votes.values())[(len(votes) - 1) // 2]
        votes, at_us = {}, number * 100_000
        if event is None and uhz < low:
            event = {"event_id": island.event_id("island", at_us), "opened_at_us": at_us, "nadir_uhz": uhz, "nadir_at_us": at_us}
        elif event:
            if uhz < event["nadir_uhz"]:
                event |= {"nadir_uhz": uhz, "nadir_at_us": at_us}
            if uhz <= high:
                calm_us = None
            elif calm_us is None or at_us - before_us > 2 * US:
                calm_us = at_us
            if calm_us is not None and at_us - calm_us >= wait_us:
                return event | {"closed_at_us": at_us}
        before_us = at_us
    return event


def split(whole: int, weights: dict[str, int]) -> Counter:
    """Rounded down, and what is left over goes to the largest remainders, ties to the smaller name."""
    total = sum(weights.values())
    if whole == 0 or total == 0:
        return Counter()
    parts = Counter({name: whole * weight // total for name, weight in weights.items()})
    by_remainder = sorted(weights, key=lambda name: (-(whole * weights[name] % total), name))
    for name in by_remainder[: whole - sum(parts.values())]:
        parts[name] += 1
    return parts


def balances(award: dict, events: dict[str, dict[str, dict]]) -> Counter:
    """Every account after one award with these events: {event: {device: verdict message}}."""
    books: Counter = Counter()
    price = award["utilisation_price_micros_per_mwh"]

    def move(whole: int, weights: dict[str, int], other: str, sign: int) -> Counter:
        parts = split(whole, weights)
        for account, part in parts.items():
            books[account] += sign * part
            books[other] -= sign * part
        return parts

    def fee(earned: Counter) -> None:
        own = {account: micros for account, micros in earned.items() if account.startswith("member:")}
        move(sum(own.values()) // 10, own, "platform", -1)

    worst: dict[str, str] = {}
    severity = ["DELIVERED", "SHORT", "DISPUTED", "ABSENT"]
    for homes in events.values():
        energy, missing = {}, {}
        for device, v in sorted(homes.items()):
            disputed = v["verdict"] == "DISPUTED"
            energy[f"held:{device}" if disputed else f"member:{device}"] = v["metered_j"] if disputed else v["accepted_j"]
            if v["verdict"] == "SHORT":
                missing[f"member:{device}"] = v["owed_j"] - v["accepted_j"]
            worst[device] = max(worst.get(device, "DELIVERED"), v["verdict"], key=severity.index)
        earned = move(sum(energy.values()) * price // JOULES_PER_MWH, energy, "operator", 1)
        move(sum(missing.values()) * price * 3 // (JOULES_PER_MWH * 2), missing, "operator", -1)
        fee(earned)

    if worst:
        period_us = award["period_end_us"] - award["period_start_us"]
        ready = award["awarded_w"] * period_us * award["availability_price_micros_per_mw_h"] // (US * 3600 * US)
        shares = move(ready, {f"{'held' if s == 'DISPUTED' else 'member'}:{d}": 1 for d, s in sorted(worst.items())}, "operator", 1)
        lost = {account: shares[account] for account in shares if worst[account.partition(":")[2]] == "ABSENT"}
        move(sum(lost.values()), lost, "operator", -1)
        fee(Counter({account: micros for account, micros in shares.items() if account not in lost}))
    return Counter({account: micros for account, micros in books.items() if micros})
