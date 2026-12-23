------------------------------ MODULE Dispatch ------------------------------
(***************************************************************************)
(* One award, a few homes, two instances of the dispatch service that both  *)
(* believe they may lead. The order book lives in a database; orders reach  *)
(* the homes through a network that loses, repeats and reorders them.       *)
(*                                                                          *)
(* The actions Plan, Answer, Withdraw, Fail, Fault, Grant and End are the   *)
(* functions of the same names in services/dispatch, file Saga.kt.          *)
(***************************************************************************)
EXTENDS Integers, FiniteSets, TLC

CONSTANTS
    Homes, Instances,
    Capacity,        \* watts one home can give
    Target,          \* watts sold: what the leader tries to have confirmed
    Ceiling,         \* watts that may ever be out there, confirmed or not
    MaxEpoch,        \* how many leadership terms a run has
    Unlucky,         \* the homes that may refuse or break
    LastSilence,     \* the leader loses patience only with orders up to this version. It keeps the number of states finite.
    AnswersHeard,    \* TRUE: a leader learns what homes have accepted. FALSE: it never does.
    FencedDatabase,  \* TRUE: a write fails unless the writer holds the newest term
    EpochAtHome      \* TRUE: a home compares (epoch, version); FALSE: only the version

ASSUME /\ Target % Cardinality(Homes) = 0
       /\ Target <= Ceiling
       /\ Ceiling <= Capacity * Cardinality(Homes)
       /\ Unlucky \subseteq Homes

VARIABLES
    lease,  \* the newest leadership term the database has granted
    mind,   \* what each instance believes: its term, and without a fence also its own copy of the saga
    db,     \* the saga as committed
    sent,   \* every order ever committed to the outbox. The network may deliver any of them, at any time, again and
            \* again, or never. A relay that pauses and publishes an hour late is already covered by this.
    holds,  \* the newest order each home has accepted. It is on flash: a restart does not lose it.
    acks,   \* every order a home has accepted. The home repeats its acknowledgement until it gets through, restarts
            \* included, so what can happen is only that a leader learns of it late: when it takes the step Answer.
    over    \* the award's period has ended, so every ARM order has expired

vars == <<lease, mind, db, sent, holds, acks, over>>

-----------------------------------------------------------------------------
Down == [epoch |-> 0]
NoOrder == [epoch |-> 0, version |-> 0, watts |-> 0]
NewShare == [epoch |-> 0, version |-> 0, asked |-> 0, held |-> 0, may |-> 0, failed |-> FALSE]
    \* epoch, version: the newest order. asked: its watts. held: the watts the home confirmed.
    \* may: the most the home could be holding, whatever was lost on the way.

RECURSIVE Sum(_, _)
Sum(f, S) == IF S = {} THEN 0 ELSE LET x == CHOOSE x \in S : TRUE IN f[x] + Sum(f, S \ {x})

Covered(saga) == Sum([h \in Homes |-> saga.share[h].asked], Homes)
Armed(saga) == \* confirmed, and still wanted: not from a home that has reported itself broken
    Sum([h \in Homes |-> IF saga.share[h].held < saga.share[h].asked THEN saga.share[h].held ELSE saga.share[h].asked], Homes)
Committed(saga) == Sum([h \in Homes |-> saga.share[h].may], Homes)
Answered(s) == s.asked = s.held /\ s.may = s.held

Older(a, b) == a.epoch < b.epoch \/ (a.epoch = b.epoch /\ a.version < b.version)
HomeTakes(new, old) == IF EpochAtHome THEN Older(old, new) ELSE old.version < new.version

(* The service leads from a copy of the saga in memory. Behind the fence that copy always equals the database, because
   nobody else can have written since the copy was made; keeping it apart would only multiply the states. *)
Copy(saga) == IF FencedDatabase THEN 0 ELSE saga
Mine(i) == IF FencedDatabase THEN db ELSE mind[i].saga

Init ==
    /\ lease = 0
    /\ mind = [i \in Instances |-> Down]
    /\ db = [phase |-> "waiting", share |-> [h \in Homes |-> NewShare]]
    /\ sent = {}
    /\ holds = [h \in Homes |-> NoOrder]
    /\ acks = {}
    /\ over = FALSE

-----------------------------------------------------------------------------
(* Leadership. A pause needs no action of its own: a paused instance simply takes no step until it does. *)

TakeOver(i) ==  \* the lease ran out, whether its holder died or only paused
    /\ mind[i] = Down
    /\ lease < MaxEpoch
    /\ lease' = lease + 1
    /\ mind' = [mind EXCEPT ![i] = [epoch |-> lease + 1, saga |-> Copy(db)]]
    /\ UNCHANGED <<db, sent, holds, acks, over>>

StepDown(i) ==  \* a crash, or a write that the fence refused. The last term does not crash: see Fairness.
    /\ mind[i] # Down
    /\ mind[i].epoch < MaxEpoch
    /\ mind' = [mind EXCEPT ![i] = Down]
    /\ UNCHANGED <<lease, db, sent, holds, acks, over>>

(* One transaction: the saga and its orders are committed together, or not at all. *)
Commit(i, saga, orders) ==
    /\ FencedDatabase => mind[i].epoch = lease
    /\ db' = saga
    /\ mind' = [mind EXCEPT ![i].saga = Copy(saga)]
    /\ sent' = sent \cup orders
    /\ UNCHANGED <<lease, holds, acks, over>>

Ask(i, s, watts, failed) ==  \* the next order to one home
    [epoch |-> mind[i].epoch, version |-> s.version + 1, asked |-> watts, held |-> s.held,
     may |-> IF watts > s.may THEN watts ELSE s.may, failed |-> failed]
OrderOf(h, s) == [home |-> h, epoch |-> s.epoch, version |-> s.version, watts |-> s.asked]

Change(i, h, s) ==
    Commit(i, [Mine(i) EXCEPT !.share[h] = s], {OrderOf(h, s)})

-----------------------------------------------------------------------------
(* The saga *)

Leads(i, phase) == mind[i] # Down /\ Mine(i).phase = phase

Plan(i) ==
    /\ Leads(i, "waiting") /\ ~over
    /\ LET share == [h \in Homes |-> Ask(i, Mine(i).share[h], Target \div Cardinality(Homes), FALSE)]
       IN Commit(i, [phase |-> "arming", share |-> share], {OrderOf(h, share[h]) : h \in Homes})

Answer(i, h) ==  \* the home confirmed the newest order, so nothing older can still take effect there
    /\ Leads(i, "arming") /\ AnswersHeard
    /\ LET s == Mine(i).share[h] IN
        /\ ~Answered(s)
        /\ OrderOf(h, s) \in acks
        /\ Commit(i, [Mine(i) EXCEPT !.share[h] = [s EXCEPT !.held = s.asked, !.may = s.asked]], {})

Withdraw(i, h) ==  \* it stayed silent past the deadline: back to what it confirmed. Once it answers that, it may be asked again.
    /\ Leads(i, "arming")
    /\ LET s == Mine(i).share[h] IN
        /\ s.asked > s.held /\ s.version <= LastSilence
        /\ Change(i, h, Ask(i, s, s.held, s.failed))

Fail(i, h) ==  \* it refused: back to what it confirmed, and never ask for more
    /\ Leads(i, "arming") /\ h \in Unlucky
    /\ LET s == Mine(i).share[h] IN
        /\ ~s.failed /\ ~Answered(s)
        /\ Change(i, h, Ask(i, s, s.held, TRUE))

Fault(i, h) ==  \* the home reported itself broken: take everything back
    /\ Leads(i, "arming") /\ h \in Unlucky
    /\ LET s == Mine(i).share[h] IN
        \/ s.asked > 0 /\ Change(i, h, Ask(i, s, 0, TRUE))
        \/ s.asked = 0 /\ ~s.failed /\ Commit(i, [Mine(i) EXCEPT !.share[h].failed = TRUE], {})

Grant(i, h, extra) ==  \* watts that another home lost move here, if there is room under the ceiling
    /\ Leads(i, "arming")
    /\ LET saga == Mine(i)
           s == saga.share[h]
       IN  /\ Answered(s) /\ ~s.failed
           /\ s.asked + extra <= Capacity
           /\ Covered(saga) + extra <= Target
           /\ Committed(saga) + extra <= Ceiling
           /\ Change(i, h, Ask(i, s, s.asked + extra, FALSE))

End(i) ==  \* every ARM order has expired by itself; RELEASE says so to whoever listens
    /\ mind[i] # Down /\ Mine(i).phase # "released" /\ over
    /\ LET old == Mine(i).share
           told == {h \in Homes : old[h].asked > 0 \/ old[h].may > 0}
           share == [h \in Homes |-> IF h \in told THEN [Ask(i, old[h], 0, old[h].failed) EXCEPT !.held = 0, !.may = 0] ELSE old[h]]
       IN Commit(i, [phase |-> "released", share |-> share], {OrderOf(h, share[h]) : h \in told})

-----------------------------------------------------------------------------
(* The homes and the clock *)

Accept(h) ==
    /\ ~over  \* later an ARM order is refused as expired, and a RELEASE changes nothing that is checked here
    /\ \E m \in sent :
        /\ m.home = h
        /\ HomeTakes(m, holds[h])
        /\ holds' = [holds EXCEPT ![h] = [epoch |-> m.epoch, version |-> m.version, watts |-> m.watts]]
        /\ acks' = acks \cup {m}
    /\ UNCHANGED <<lease, mind, db, sent, over>>

PeriodEnds ==
    /\ ~over
    /\ over' = TRUE
    /\ UNCHANGED <<lease, mind, db, sent, holds, acks>>

Saga(i) ==
    \/ Plan(i)
    \/ End(i)
    \/ \E h \in Homes : Answer(i, h) \/ Withdraw(i, h) \/ Fail(i, h) \/ Fault(i, h)
                      \/ \E extra \in 1..Capacity : Grant(i, h, extra)

DuringThePeriod ==
    \/ \E i \in Instances : TakeOver(i) \/ StepDown(i) \/ Saga(i)
    \/ \E h \in Homes : Accept(h)

Next == DuringThePeriod \/ PeriodEnds

(* What liveness assumes: somebody always takes a lease that is free, terms stop changing in the end, and the leader of the
   last term keeps running. *)
SomebodyLeads ==
    /\ WF_vars(\E i \in Instances : TakeOver(i))
    /\ \A i \in Instances : WF_vars(Plan(i)) /\ WF_vars(End(i)) /\ \A h \in Homes : WF_vars(Answer(i, h))

(* And that time passes. Nothing is assumed about the homes or the network: they may stay silent. *)
Spec == Init /\ [][Next]_vars /\ SomebodyLeads /\ WF_vars(PeriodEnds)

(* A period long enough for arming, in which every home answers in the end, perhaps after the leader has lost patience with
   all of them. A home that is silent for ever is not covered: what it may hold counts against the ceiling to the end. *)
LongPeriod ==
    /\ Init /\ [][DuringThePeriod]_vars /\ SomebodyLeads
    /\ \A h \in Homes : WF_vars(Accept(h)) /\ \A i \in Instances : WF_vars(\E extra \in 1..Capacity : Grant(i, h, extra))

-----------------------------------------------------------------------------
(* Safety *)

(* What the homes really hold, added up, never passes the ceiling. *)
CommitmentBounded == ~over => Sum([h \in Homes |-> holds[h].watts], Homes) <= Ceiling

(* The books never understate a home: neither what it holds, nor what an order still on its way could make it hold. *)
BooksAreHonest ==
    ~over => /\ Committed(db) <= Ceiling
             /\ \A h \in Homes : holds[h].watts <= db.share[h].may
             /\ \A m \in sent : HomeTakes(m, holds[m.home]) => m.watts <= db.share[m.home].may

NeverOlder == [][\A h \in Homes : ~Older(holds'[h], holds[h])]_vars

(* Liveness *)
ArmedForGood == <>[](Armed(db) = Target)
ReleasedAtTheEnd == over ~> (db.phase = "released")

Symmetric == Permutations(Homes) \cup Permutations(Instances)
=============================================================================
