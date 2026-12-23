--------------------------- MODULE DispatchTrace ---------------------------
(* The same model, with the name of every step written down, so that the Kotlin saga can walk the same path. *)
EXTENDS Dispatch, Sequences

VARIABLE step  \* <<name, home, watts>>, "" and 0 where a step has none

Row(h) == LET s == db'.share[h] IN <<s.epoch, s.version, s.asked, s.held, s.may, IF s.failed THEN 1 ELSE 0>>
Did(name, h, watts) == step' = <<name, h, watts>> \o Row("h1") \o Row("h2") \o Row("h3")

TraceNext ==
    \/ \E i \in Instances :
        \/ TakeOver(i) /\ Did("TakeOver", "", lease')
        \/ StepDown(i) /\ Did("StepDown", "", 0)
        \/ Plan(i) /\ Did("Plan", "", 0)
        \/ End(i) /\ Did("End", "", 0)
        \/ \E h \in Homes :
            \/ Answer(i, h) /\ Did("Answer", h, 0)
            \/ Withdraw(i, h) /\ Did("Withdraw", h, 0)
            \/ Fail(i, h) /\ Did("Fail", h, 0)
            \/ Fault(i, h) /\ Did("Fault", h, 0)
            \/ \E extra \in 1..Capacity : Grant(i, h, extra) /\ Did("Grant", h, extra)
    \/ \E h \in Homes : Accept(h) /\ Did("Accept", h, holds'[h].watts)
    \/ over' = TRUE /\ db.phase # "waiting" /\ PeriodEnds /\ Did("PeriodEnds", "", 0)

TraceSpec == Init /\ step = <<"Init", "", 0>> /\ [][TraceNext]_<<vars, step>>
=============================================================================
