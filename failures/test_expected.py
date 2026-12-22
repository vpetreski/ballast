"""The second tariff against the example that services/ledger/README.md works out by hand: python3 -I failures/test_expected.py"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from expected import balances, split  # noqa: E402

HOUR_US = 3_600_000_000
AWARD = {
    "awarded_w": 16_000, "period_start_us": 0, "period_end_us": 4 * HOUR_US,
    "availability_price_micros_per_mw_h": 12_000_000, "utilisation_price_micros_per_mwh": 180_000_000,
}  # fmt: skip


def verdict(name: str, accepted_j: int, metered_j: int) -> dict:
    return {"verdict": name, "owed_j": 100_000, "accepted_j": accepted_j, "metered_j": metered_j}


class Tariff(unittest.TestCase):
    def test_the_worked_example(self):
        event = {
            "home-1": verdict("DELIVERED", 100_000, 100_000),
            "home-2": verdict("SHORT", 40_000, 40_000),
            "home-3": verdict("ABSENT", 0, 0),
            "home-4": verdict("DISPUTED", 0, 70_000),
        }
        self.assertEqual(balances(AWARD, {"e": event}), {
            "operator": -768_000 + 192_000 - 10_500 + 4_500,
            "platform": 38_400 + 700,
            "member:home-1": 192_000 - 19_200 + 5_000 - 500,
            "member:home-2": 192_000 - 19_200 + 2_000 - 4_500 - 200,
            "held:home-4": 192_000 + 3_500,
        })  # fmt: skip

    def test_readiness_is_paid_once_and_the_worst_event_counts(self):
        good = {"home-1": verdict("DELIVERED", 0, 0), "home-2": verdict("DELIVERED", 0, 0)}
        bad = good | {"home-2": verdict("ABSENT", 0, 0)}
        for order in ({"a": good, "b": bad}, {"b": bad, "a": good}):
            books = balances(AWARD, order)
            self.assertEqual((books["member:home-1"], books["member:home-2"]), (384_000 - 38_400, 0))

    def test_parts_equal_the_whole_and_ties_go_to_the_smaller_name(self):
        self.assertEqual(split(8, {"b": 1, "a": 1, "c": 1}), {"a": 3, "b": 3, "c": 2})


if __name__ == "__main__":
    unittest.main()
