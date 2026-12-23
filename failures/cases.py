"""The eight ways to break it. Each arranges, breaks, observes, asserts and cleans up, and needs none of the others."""

import json
import time
from collections import Counter, defaultdict
from threading import Thread

import expected
from expected import US, fall, island
from stack import Failed, Stack, docker, until

EVENTS, ORDERS, ACKS = "grid.events.v1", "dispatch.commands.v1", "device.acks.v1"
VERDICTS, MANIFESTS, POSTINGS = "delivery.verified.v1", "delivery.manifest.v1", "ledger.postings.v1"
EVIDENCE, METERS, AWARDS = "device.evidence.v1", "meter.readings.v1", "market.awards.v1"

NEAR_HZ = 0.03  # the simulator and the reference model are two programs, and a look at the grid takes a moment
NEAR_J = 0.005
SERVICES = ("kafka", "postgres", "edge", "gateway", "pulse", "dispatch", "forecast", "market", "ledger")


class Case:
    """Prints what is compared, and keeps it for the report."""

    def __init__(self) -> None:
        self.asserted: list[dict] = []

    def note(self, text: str) -> None:
        print("    ", text, flush=True)

    def check(self, what: str, wanted, seen, ok: bool | None = None) -> None:
        ok = wanted == seen if ok is None else ok
        print("ok  " if ok else "FAIL", what, "| expected", wanted, "| saw", seen, flush=True)
        self.asserted.append({"what": what, "expected": wanted, "seen": seen})
        if not ok:
            raise Failed(what)


# Faster than life, but not much: at ten times, a pause of a tenth of a second on a busy machine is a second of the island, and
# the live path then loses the very readings that a case is about.
SPEED = 3
REPLAY_SPEED = 10


class Trip:
    """A run of 150 scenario seconds in which the largest unit is lost after five."""

    def __init__(self, stack: Stack, speed: float, just_before=lambda: None):
        state = until("a quiet island with every home armed", lambda: quiet(stack), 120)
        award = next(a for a in stack.topic(AWARDS) if a["period_start_us"] <= state["scenario_us"] < a["period_end_us"])
        if award["period_end_us"] - state["scenario_us"] < 600 * US:
            raise Failed("the period that was sold ends in a few minutes: start from a clean ./ballast up")
        self.homes, self.speed = state["homes"], speed
        self.fall = fall(award["awarded_w"] // self.homes)
        # The name of an event contains the second in which it opens. Fall well inside one, so that there is one right name.
        stack.kafka("listen")
        just_before()
        state = stack.get("10/v1/state")
        time.sleep((0.35 - state["scenario_us"] / US - self.fall.opens_s) % 1)
        told = stack.ask("10/v1/trips", {"case": "B", "speed": speed})
        self.stack, self.began_us, self.ends_us = stack, told["began_us"], told["ends_at_us"]
        self.opens_us = self.began_us + round(self.fall.opens_s * US)
        # Somebody looks at the island all the time, also while we wait for Docker: the deepest moment lasts only a second or two.
        self.seen: list[dict] = []
        Thread(target=self._look, daemon=True).start()

    def _look(self) -> None:
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline and not (self.seen and self.seen[-1]["scenario_us"] >= self.ends_us):
            state = self.stack.ask("10/v1/state")
            if state and state["scenario_us"] >= self.began_us:
                self.seen.append(state)
            time.sleep(0.05)

    def after_s(self, state: dict) -> float:
        return (state["scenario_us"] - self.began_us) / US

    def watch(self, until_s: float, enough=lambda state: False) -> list[dict]:
        """What the island itself has shown up to a moment of the run."""
        until("the run to go on", lambda: self.seen and (self.after_s(self.seen[-1]) >= until_s or enough(self.seen[-1])), 200, 0.02)
        return list(self.seen)


def quiet(stack: Stack) -> dict | None:
    state = stack.ask("10/v1/state")
    if not state or state["trip"] or not state["gateway"]["streams"]:  # after a restart it takes the homes seconds to connect again
        return None
    return state if state["armed"] == state["homes"] and not state["gateway"]["unconfirmed"] else None


def as_the_model(case: Case, trip: Trip, states: list[dict]) -> None:
    """The homes hold the grid as they would alone, at every moment we looked."""
    states = [s for s in states if s["trip"]]
    apart = max(abs(s["frequency_uhz"] / US - trip.fall.hz(trip.after_s(s))) for s in states)
    lowest, alone = min(s["frequency_uhz"] for s in states) / US, fall(0, homes_act=False)
    case.check(f"the frequency follows the reference model in {len(states)} looks", f"within {NEAR_HZ} Hz", f"{apart:.3f} Hz apart", apart <= NEAR_HZ)
    case.check("the homes hold it: nobody is cut off", {"lowest_hz": round(trip.fall.nadir_hz, 3), "cut_w": 0},
               {"lowest_hz": round(lowest, 3), "cut_w": max(s["customers_cut_w"] for s in states)},
               abs(lowest - trip.fall.nadir_hz) <= NEAR_HZ and not any(s["customers_cut_w"] for s in states))  # fmt: skip
    case.note(f"without the homes the model falls to {alone.nadir_hz:.3f} Hz and cuts customers off after {alone.cut_after_s} s")


def named(stack: Stack, trip: Trip) -> dict[str, list[dict]]:
    """What pulse has said about this run, by event."""
    events = defaultdict(list)
    for e in stack.topic(EVENTS):
        if trip.began_us <= e["opened_at_us"] < trip.ends_us:
            events[e["event_id"]].append(e)
    return events


def closed(stack: Stack, trip: Trip, patience_s: float = 150) -> dict:
    def last():
        return next((e for told in named(stack, trip).values() for e in told if e["phase"] == "CLOSED"), None)

    return until("the end of the event in grid.events.v1", last, patience_s)


def one_right_name(case: Case, stack: Stack, trip: Trip, late_s: float = 1.0) -> dict:
    """One event with the name that a second reader of the same topic gives it, and it is the fall of the model."""
    event = closed(stack, trip)
    wanted = expected.heard(stack.kafka("readings", from_us=trip.began_us, to_us=trip.ends_us))
    case.check("one event, named after the second in which most homes were first heard below 49.8 Hz",
               [wanted["event_id"]], sorted(named(stack, trip)))  # fmt: skip
    late = (event["opened_at_us"] - trip.opens_us) / US
    case.check("it opens when the model falls", f"up to {late_s:.0f} s later", f"{late:.2f} s later", -0.15 <= late <= late_s)
    return event


def as_deep(case: Case, trip: Trip, event: dict) -> None:
    case.check("its depth is the model's", f"{trip.fall.nadir_hz:.3f} Hz ± {NEAR_HZ}", f"{event['nadir_uhz'] / US:.3f} Hz",
               abs(event["nadir_uhz"] / US - trip.fall.nadir_hz) <= NEAR_HZ)  # fmt: skip


def paid(case: Case, stack: Stack, trip: Trip, event_id: str, liar: str = "") -> dict[str, dict]:
    """One verdict per home, the joules of the physics, and books that follow from both. Returns the verdicts."""
    until("the manifest of the event", lambda: any(m["event_id"] == event_id for m in stack.topic(MANIFESTS)), 120)
    told = defaultdict(set)
    for v in stack.topic(VERDICTS):
        if v["event_id"] == event_id:
            told[v["device_id"]].add((v["verdict"], v["accepted_j"], v["metered_j"], v["owed_j"]))
    honest = [f"home-{n:05d}" for n in range(1, trip.homes + 1) if f"home-{n:05d}" != liar]
    case.check("one verdict for each home, however often it was told", {"homes": trip.homes, "verdicts": trip.homes},
               {"homes": len(told), "verdicts": sum(map(len, told.values()))})  # fmt: skip
    case.check("every honest home delivered", {"DELIVERED": len(honest)}, dict(Counter(v[0] for d in honest for v in told[d])))
    joules = [v[1] for d in honest for v in told[d]]
    want = trip.fall.home_j
    case.check("each is credited the energy that the physics asks of it", f"{want} J ± {NEAR_J:.1%}", f"{min(joules)} to {max(joules)} J",
               all(abs(j - want) <= NEAR_J * want for j in joules))  # fmt: skip
    accepted = {device: j for device, verdicts in told.items() for _, j, _, _ in verdicts}
    manifests = {(m["deliveries"], m["accepted_j"], m["deliveries_sha256"]) for m in stack.topic(MANIFESTS) if m["event_id"] == event_id}
    case.check("one manifest, and it adds up", [(trip.homes, sum(accepted.values()), island.manifest_sha256(accepted))], sorted(manifests))
    books(case, stack)
    return {device: dict(zip(("verdict", "accepted_j", "metered_j", "owed_j"), next(iter(v)))) for device, v in told.items()}


def wanted_books(stack: Stack) -> Counter:
    """Every balance, worked out again from the awards and the verdicts of all settled events."""
    settled = {m["event_id"]: m["award_id"] for m in stack.topic(MANIFESTS)}
    awards = {a["award_id"]: (a, defaultdict(dict)) for a in stack.topic(AWARDS)}
    for v in stack.topic(VERDICTS):
        if v["event_id"] in settled:
            awards[settled[v["event_id"]]][1][v["event_id"]][v["device_id"]] = v
    total: Counter = Counter()
    for award, events in awards.values():
        total.update(expected.balances(award, events))
    return total


def told_books(stack: Stack) -> Counter:
    """The balances somebody has who only reads ledger.postings.v1 and keeps the first posting of each id."""
    total: Counter = Counter()
    for posting in {p["posting_id"]: p for p in reversed(stack.topic(POSTINGS))}.values():
        total[posting["account_id"]] += posting["amount_micros"]
    return total


def books_of(stack: Stack, accounts) -> Counter:
    answers = {a: stack.ask(f"80/v1/accounts/{a}") for a in accounts}
    return Counter({a: sum(answer["balance_micros"].values()) for a, answer in answers.items() if answer})


def short(balances: Counter) -> str:
    kinds = Counter()
    for account, micros in balances.items():
        kinds[account.partition(":")[0]] += micros
    return ", ".join(f"{kind} {micros}" for kind, micros in sorted(kinds.items()))


def books(case: Case, stack: Stack) -> None:
    """The money, from the inside of the ledger and from its topic, against the tariff written a second time."""

    def done():
        b = stack.ask("80/v1/books")
        return b and not b["unpublished_postings"] and b["settled_events"] >= len({m["event_id"] for m in stack.topic(MANIFESTS)})

    until("the ledger to settle every event", done, 90)
    want, told = wanted_books(stack), told_books(stack)
    have = books_of(stack, want.keys() | told.keys())
    same = +want == +have == +told and -want == -have == -told
    case.check(f"every one of {len(want)} balances is what the tariff gives, in the ledger and in its topic", short(want), short(have), same)
    b = stack.get("80/v1/books")
    case.check("the books balance", (0, 0, []), (b["sum_micros"], b["unbalanced_entries"], b["parked_events"]))


def heard_by_nobody(case: Case, stack: Stack, away: tuple[str, ...]) -> None:
    """These are away from before the trip until every home has written its evidence. Everybody is paid all the same.

    No live reading of this fall ever reaches Kafka, so the only witnesses are the homes and the meters, and what they signed.
    They measure ten times a second while the frequency moves, so here the model itself knows the name of the event.
    """
    trip = Trip(stack, SPEED, just_before=lambda: stack.each("stop", *away))
    waiting = trip.watch(150, enough=lambda s: s["gateway"]["unconfirmed"] >= 2 * trip.homes)
    dead = {service: stack.state(service) for service in away}
    case.check(f"{' and '.join(away)} away for the whole fall: homes and meters keep what they have signed",
               (dict.fromkeys(away, "exited"), 2 * trip.homes), (dead, waiting[-1]["gateway"]["unconfirmed"]))  # fmt: skip
    as_the_model(case, trip, waiting)
    stack.each("start", *away)
    until("the homes to hand it in", lambda: quiet(stack), 120)
    signed = {m["device_id"] for m in stack.topic(EVIDENCE) if trip.began_us <= m["inner"]["from_us"] < trip.ends_us}
    case.check("all of the evidence arrives", trip.homes, len(signed))
    live = stack.kafka("readings", from_us=trip.began_us, to_us=trip.opens_us + round(trip.fall.above_again_s * US))
    case.check("and no live reading of the fall ever does", 0, len(live))

    def over():
        return [e for told in named(stack, trip).values() for e in told if e["phase"] == "CLOSED"]

    try:
        until("the event to be named", over, 120)
    except Failed:
        pass  # the comparison says it better
    name = island.event_id("island", trip.opens_us)
    case.check("the event is named all the same, once, after the second in which the model falls below 49.8 Hz", [name], sorted(named(stack, trip)))
    as_deep(case, trip, over()[0])
    paid(case, stack, trip, name)
    talk_freely(stack)


def rest(stack: Stack) -> None:
    """Whatever a case did or left undone: everything runs, nothing lies, the island is quiet."""
    for service in SERVICES:
        state = stack.state(service)
        if state != "running":
            stack.each("unpause" if state == "paused" else "start", service)
    for port in ("10", "20", "30", "40", "50", "70", "80"):
        stack.get(f"{port}/healthz")
    until("the island to be quiet", lambda: quiet(stack), 200)
    until("pulse to see it", lambda: calm(stack), 60)
    stack.ask("10/v1/faults", {})


def calm(stack: Stack) -> bool:
    seen = stack.ask("40/v1/grid")
    return bool(seen) and seen["reporting"] and (seen["event"] is None or seen["event"]["phase"] == "CLOSED")


def talk_freely(stack: Stack) -> None:
    """While Kafka was away, the gateway asked the homes to report less often, and that wears off within a minute. With 50
    homes in fast motion pulse would see too little of the next trip. A restarted edge has forgotten it."""
    until("the run to end", lambda: quiet(stack), 60)
    stack.each("restart", "edge")


# 1


CLOUD = ("kafka", "gateway", "dispatch")


def cloud_dead(case: Case, stack: Stack) -> None:
    away_at_the_trip(case, stack, CLOUD)
    heard_by_nobody(case, stack, CLOUD)


def away_at_the_trip(case: Case, stack: Stack, cloud: tuple[str, ...]) -> None:
    trip = Trip(stack, speed=1, just_before=lambda: stack.each("stop", *cloud))
    states = trip.watch(5 + 7)
    dead = {service: stack.state(service) for service in cloud}
    case.check("Kafka, the gateway and dispatch are dead when the unit trips, and for seven seconds after",
               (dict.fromkeys(cloud, "exited"), 0), (dead, max(s["gateway"]["streams"] for s in states)))  # fmt: skip
    as_the_model(case, trip, states)
    stack.each("start", *cloud)
    case.note("the cloud comes back")

    # Pulse did not hear the beginning, so it opens the event late: with the first homes that are heard again.
    event = one_right_name(case, stack, trip, late_s=trip.fall.above_again_s - trip.fall.opens_s)
    paid(case, stack, trip, event["event_id"])
    talk_freely(stack)


# 2


def leader_killed(case: Case, stack: Stack) -> None:
    killed_while_arming(case, stack)
    killed_while_settling(case, stack)


SIDE = ("edge", "gateway", "forecast", "market", "dispatch")
SIDE_HOMES = 2000


def led(container: str) -> list[int]:
    """The terms in which this dispatch says it has led. Two that say the same is what must never happen."""
    lines = (json.loads(line) for line in docker("logs", container).splitlines() if line.startswith("{"))
    return [line["epoch"] for line in lines if line["msg"] == "leading"]


def killed_while_arming(case: Case, stack: Stack) -> None:
    """An award is armed once in its life, so this needs an island of its own."""
    side = Stack(f"{stack.project}-side")
    env = {"BALLAST_PROJECT": side.project, "BALLAST_BESIDE": stack.project, "BALLAST_HOMES": str(SIDE_HOMES)}

    def compose(*args: str) -> str:
        return side.compose(*args, services=SIDE, extra=("failures/side.yaml",), env=env)

    try:
        compose("up", "--detach", "--no-build", *(s for s in SIDE if s != "dispatch"))
        until("the topics", lambda: side.state("topics") == "exited", 60)
        [award] = until("the award", lambda: side.topic(AWARDS), 90)
        side.each("pause", "gateway")  # no home can answer, so the arming cannot be over when we strike
        compose("up", "--detach", "--no-build", "--no-deps", "--scale", "dispatch=2", "dispatch")
        until("the first order", lambda: side.topic(ORDERS), 60, 0.01)
        both = [side.container("dispatch", n) for n in (1, 2)]
        terms = [(epoch, c) for c in both for epoch in led(c)]
        case.check("two dispatches, and no term of office has two leaders", len(terms), len({epoch for epoch, _ in terms}))
        epoch, leader = max(terms)
        docker("kill", leader)
        out, answers = len(side.topic(ORDERS)), len(side.topic(ACKS))
        case.check("the leader is killed between its orders and their answers", "some orders, 0 answers", f"{out} orders, {answers} answers",
                   out > 0 and answers == 0)  # fmt: skip
        side.each("unpause", "gateway")

        def answered():
            return len({a["device_id"] for a in side.topic(ACKS) if a["outcome"] == "ACCEPTED"}) == SIDE_HOMES

        until("every home to confirm its order", answered, 90)
        until("the second dispatch to finish the arming",
              lambda: side.sql("dispatch", "select bool_and(held_w = asked_w) from shares") == "t", 60)  # fmt: skip
        orders = defaultdict(set)
        for order in side.topic(ORDERS):
            if order["inner"]["kind"] == "ARM" and order["inner"]["award_id"] == award["award_id"]:
                orders[order["device_id"]].add(order["inner"]["curve"]["power_limit_w"])
        [other] = [c for c in both if c != leader]
        case.check("the other one took over, in a term of its own", f"above {epoch}", max(led(other), default=0), max(led(other), default=0) > epoch)
        terms = [e for c in both for e in led(c)]
        case.check("and still no term has two leaders", len(terms), len(set(terms)))
        case.check("no home was ever ordered to give two different powers", {"homes": SIDE_HOMES, "powers": SIDE_HOMES},
                   {"homes": len(orders), "powers": sum(map(len, orders.values()))})  # fmt: skip
        worst = sum(max(watts) for watts in orders.values())
        case.check("if every order ever sent were obeyed, it would be what was sold", f"{award['awarded_w']} W", f"{worst} W")
        side.ports = docker("port", side.container("edge"), "7410").rpartition(":")[2]
        case.check("every home stands ready", SIDE_HOMES, side.get("/v1/state")["armed"])
    finally:
        side.close()
        compose("down", "--volumes", "--remove-orphans", "--timeout", "2")


def killed_while_settling(case: Case, stack: Stack) -> None:
    first, second = stack.container("dispatch"), f"{stack.project}-dispatch-beside"
    epoch = int(stack.sql("dispatch", "select epoch from lease"))
    stack.compose("run", "--detach", "--no-deps", "--name", second, "dispatch", services=("dispatch",))
    try:
        trip = Trip(stack, SPEED)
        # We hold the table of manifests, so the leader stops inside the transaction that settles the event.
        with stack.holding("dispatch", "manifests"):
            stuck = "select client_addr from pg_stat_activity where wait_event_type = 'Lock' and query like 'insert into manifests%'"
            leader = until("the leader to stand in the middle of the settlement", lambda: stack.sql("dispatch", stuck), 60)
            names = {docker("inspect", "--format={{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", c): c for c in (first, second)}
            docker("kill", names[leader])
        event = one_right_name(case, stack, trip)
        as_deep(case, trip, event)
        until("the other one to lead", lambda: int(stack.sql("dispatch", "select epoch from lease")) > epoch, 30)
        case.check("the leader is killed inside the transaction that settles; the other one took over", f"epoch {epoch + 1}",
                   "epoch " + stack.sql("dispatch", "select epoch from lease"))  # fmt: skip
        paid(case, stack, trip, event["event_id"])
    finally:
        if stack.state("dispatch") != "running":
            stack.each("start", "dispatch")
            stack.get("30/healthz")
        docker("rm", "--force", second)


# 3


def kafka_restarted(case: Case, stack: Stack) -> None:
    killed_twice(case, stack)
    heard_by_nobody(case, stack, ("kafka",))


def killed_twice(case: Case, stack: Stack) -> None:
    trip = Trip(stack, speed=2)
    trip.watch(11)
    until("the event to be open", lambda: named(stack, trip), 30)
    stack.each("kill", "kafka")
    stack.each("start", "kafka")
    case.note("Kafka is killed and started again while the event is open")
    trip.watch(trip.fall.hands_in_s - 10)
    stack.each("kill", "kafka")
    waiting = trip.watch(150, enough=lambda s: s["gateway"]["unconfirmed"] >= 2 * trip.homes)[-1]["gateway"]["unconfirmed"]
    case.check("Kafka is dead when the homes hand in their evidence: they keep it, and so do their meters", f"{2 * trip.homes} messages",
               f"{waiting} messages", waiting >= 2 * trip.homes)  # fmt: skip
    stack.each("start", "kafka")
    event = one_right_name(case, stack, trip)
    as_deep(case, trip, event)
    paid(case, stack, trip, event["event_id"])
    for topic in (EVIDENCE, METERS):
        ids = {m["meta"]["message_id"] for m in stack.topic(topic) if trip.began_us <= m["inner"]["from_us"] < trip.ends_us}
        case.check(f"{topic} has one of each home", trip.homes, len(ids))
    talk_freely(stack)


# 4


def live_disturbed(case: Case, stack: Stack) -> None:
    trip = Trip(stack, SPEED)
    live = one_right_name(case, stack, trip)
    as_deep(case, trip, live)
    paid(case, stack, trip, live["event_id"])
    until("the run to end", lambda: quiet(stack), 60)

    def retold(**disturbance) -> dict:
        """The event that a pulse without a memory finds in the same readings."""
        stack.each("stop", "pulse")
        stack.empty_database("pulse")
        stack.kafka("forget_readings")
        stack.each("start", "pulse")
        stack.get("40/healthz")
        done = stack.kafka("replay", speed=REPLAY_SPEED, **disturbance)
        case.note(f"{taken} readings of the run become {done['written']} in the topic, {done['overtaken']} of them overtaken by a newer one")
        events = until("pulse to find the event again", lambda: [e for e in stack.ask("40/v1/events") or [] if e["closed_at_us"]], 60)
        return events[0] if len(events) == 1 else {"events": events}

    stack.each("stop", "gateway")  # so that nothing new mixes with what we tell again
    taken = stack.kafka("take", from_us=trip.began_us)
    calm = retold(delay_us=0, copy_delay_us=0, seed=0)
    case.check("told again in order, it is the event of the run", live["event_id"], calm.get("event_id"))
    wild = retold(delay_us=900_000, copy_delay_us=20_000_000, seed=trip.began_us)
    case.check("shuffled by up to 0.9 s, and all of it repeated up to 20 s later: the same event in every field", calm, wild)
    stack.each("start", "gateway")
    until("grid.events.v1 to have it three times", lambda: len(told := named(stack, trip)[live["event_id"]]) >= 6 and told, 30)
    case.check("and nobody was told another name", [live["event_id"]], sorted(named(stack, trip)))


# 5


def slow_consumers(case: Case, stack: Stack) -> None:
    trip = Trip(stack, SPEED)
    trip.watch(5.5)
    stack.each("pause", "pulse", "ledger")
    case.note("pulse and the ledger are frozen half a second after the trip")
    trip.watch(trip.fall.hands_in_s + 1)
    states = trip.watch(150, enough=lambda s: not s["gateway"]["unconfirmed"])
    as_the_model(case, trip, states)
    case.check("every home has handed in its evidence", "0 messages left", f"{states[-1]['gateway']['unconfirmed']} messages left")
    until("dispatch to read it", lambda: not stack.kafka("lag", group="dispatch", topic=EVIDENCE), 30)
    frozen = {service: stack.state(service) for service in ("pulse", "ledger")}
    case.check("and dispatch has read it all, while the two are still frozen", {"pulse": "paused", "ledger": "paused"}, frozen)

    stack.each("unpause", "pulse")
    event = one_right_name(case, stack, trip)
    as_deep(case, trip, event)
    alone = expected.heard(stack.kafka("readings", from_us=trip.began_us, to_us=trip.ends_us))
    case.check("what pulse caught up with is what a reader finds who was never frozen", alone, {k: event[k] for k in alone})
    until("dispatch to settle", lambda: any(m["event_id"] == event["event_id"] for m in stack.topic(MANIFESTS)), 90)
    case.check("dispatch settles while the ledger is still frozen", "paused", stack.state("ledger"))
    stack.each("unpause", "ledger")
    paid(case, stack, trip, event["event_id"])


# 6


def lying_home(case: Case, stack: Stack) -> None:
    liar = "home-00007"
    stack.ask("10/v1/faults", {"lying_device": liar})
    trip = Trip(stack, SPEED)
    event = one_right_name(case, stack, trip)
    as_deep(case, trip, event)
    verdicts = paid(case, stack, trip, event["event_id"], liar=liar)
    case.check("the liar is named, and nobody else", [liar], [d for d, v in verdicts.items() if v["verdict"] == "DISPUTED"])
    got = Counter()
    for p in {p["posting_id"]: p for p in stack.topic(POSTINGS) if p["event_id"] == event["event_id"]}.values():
        got[p["account_id"]] += p["amount_micros"]
    case.check("it is paid nothing for the event", 0, got[f"member:{liar}"])
    price = next(a for a in stack.topic(AWARDS) if a["award_id"] == "award-1")["utilisation_price_micros_per_mwh"]
    worth = trip.fall.home_j * price // expected.JOULES_PER_MWH
    case.check("what its meter saw is held back for it, not kept", f"{worth} ± {NEAR_J:.1%}", got[f"held:{liar}"],
               abs(got[f"held:{liar}"] - worth) <= NEAR_J * worth)  # fmt: skip


# 7


def wrong_clock(case: Case, stack: Stack) -> None:
    early, ahead_us = "home-00012", 30 * US
    stack.ask("10/v1/faults", {"clock_skew_device": early})
    trip = Trip(stack, SPEED)
    event = one_right_name(case, stack, trip)
    as_deep(case, trip, event)
    verdicts = paid(case, stack, trip, event["event_id"])
    begins = {t: next(m["inner"]["from_us"] for m in stack.topic(t) if m["device_id"] == early and trip.began_us <= m["inner"]["from_us"] < trip.ends_us)
              for t in (EVIDENCE, METERS)}  # fmt: skip
    case.check(f"{early} dates its evidence 30 s after its meter", ahead_us, begins[EVIDENCE] - begins[METERS])
    case.check("its evidence still overlaps the event, so it counts, and it earns what the others earn",
               ("DELIVERED", verdicts["home-00001"]["accepted_j"]), (verdicts[early]["verdict"], verdicts[early]["accepted_j"]))  # fmt: skip


# 8


def ledger_rebuilt(case: Case, stack: Stack) -> None:
    if not stack.topic(MANIFESTS):
        trip = Trip(stack, SPEED)
        paid(case, stack, trip, closed(stack, trip)["event_id"])
    books(case, stack)
    before = books_of(stack, wanted_books(stack))
    told = len(stack.topic(POSTINGS))
    stack.each("stop", "ledger")
    stack.empty_database("ledger")  # and nothing else: no offset is touched, no topic, no other service
    stack.each("start", "ledger")
    stack.get("80/healthz")
    books(case, stack)
    after = books_of(stack, before)
    changed = [a for a in before if before[a] != after[a]]
    case.check(f"none of {len(before)} balances has changed", (short(before), []), (short(after), changed))
    contents = defaultdict(set)
    said = ("account_id", "entry_id", "kind", "amount_micros", "currency", "award_id", "event_id", "reverses_entry_id")
    for p in stack.topic(POSTINGS):
        contents[p["posting_id"]].add(tuple(p[k] for k in said))
    case.note(f"the topic had {told} postings and has {len(stack.topic(POSTINGS))}")
    case.check("no posting id has two contents in the topic", 0, sum(len(c) > 1 for c in contents.values()))


CASES = {
    1: ("The cloud is dead when the unit trips", cloud_dead),
    2: ("The dispatch leader is killed in the middle", leader_killed),
    3: ("Kafka is restarted during an event", kafka_restarted),
    4: ("Live telemetry is repeated and out of order", live_disturbed),
    5: ("Two consumers are slow", slow_consumers),
    6: ("A home lies", lying_home),
    7: ("A home has a wrong clock", wrong_clock),
    8: ("The ledger is rebuilt from nothing", ledger_rebuilt),
}
