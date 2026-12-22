"""The only place where a decision is made. It takes an Operator, and only `signin` can tell who is one."""

from typing import Any, Literal

from ballast.copilot.v1.copilot_pb2 import DECISION_OUTCOME_APPROVED, DECISION_OUTCOME_REJECTED, OperatorDecision

from copilot import store
from copilot.clock import wall_us
from copilot.signin import Operator

DECISIONS = "operator.decisions.v1"
type Outcome = Literal["APPROVED", "REJECTED"]
OUTCOMES = {"APPROVED": DECISION_OUTCOME_APPROVED, "REJECTED": DECISION_OUTCOME_REJECTED}


class No(Exception):
    def __init__(self, status: int, why: str) -> None:
        super().__init__(why)
        self.status, self.why = status, why


def decide(db: store.Db, operator: Operator, proposal_id: str, outcome: Outcome, reason: str) -> dict[str, Any]:
    """Stores the decision and the message about it together. The first is final; the same again is no news."""
    with db.transaction():
        proposal = db.execute(
            "select change, closed_at_us from proposals where proposal_id = %s for update", (proposal_id,)
        ).fetchone()
        if proposal is None:
            raise No(404, "there is no such proposal")
        if proposal["change"] is None:
            raise No(409, "this proposal asks for no change, so there is nothing to decide")
        made = db.execute(
            "select outcome, operator_id, reason from decisions where proposal_id = %s", (proposal_id,)
        ).fetchone()
        if made is not None:
            if made["outcome"] != outcome:
                raise No(409, f"it was already {made['outcome'].lower()}, and a decision is final")
            return made
        now_us = store.scenario_now_us(db)
        if now_us is None:
            raise No(503, "the scenario's clock is not known yet")
        message = OperatorDecision(
            proposal_id=proposal_id, outcome=OUTCOMES[outcome], operator_id=operator.operator_id, reason=reason
        )
        message.meta.message_id = f"decision-{proposal_id}"
        message.meta.event_time_us = now_us
        message.meta.produced_at.FromMicroseconds(wall_us())
        message.meta.producer = "copilot"
        message.change.deadband_uhz = proposal["change"]["deadband_uhz"]
        message.change.full_at_uhz = proposal["change"]["full_at_uhz"]
        db.execute(
            "insert into decisions values (%s, %s, %s, %s, %s)",
            (proposal_id, outcome, operator.operator_id, reason, now_us),
        )
        store.send(db, DECISIONS, proposal_id, message.SerializeToString(), "")
    return {"outcome": outcome, "operator_id": operator.operator_id, "reason": reason}
