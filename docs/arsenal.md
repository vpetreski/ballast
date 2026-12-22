# Ideas, and where they are

One row per idea: where to read it, which test would notice if it broke, and when to leave it out. The last column matters most. None of these is good in
itself, and each is more code to understand.

[`checks/arsenal.py`](../checks/arsenal.py) opens every link and looks for the name in the file. How it all fits together is in [System design](system-design.md); why it was chosen, in the
[decisions](adr/README.md).

## Staying correct when things crash

| Idea | What it does here | Code | Test | Leave it out when |
|---|---|---|---|---|
| **Transactional outbox** | The decision and the message about it are one transaction. Sending comes later and may repeat. | [`db.outbox`](../services/dispatch/src/main/kotlin/Settlement.kt) | [`messages leave in the order in which they were decided`](../services/dispatch/src/test/kotlin/FenceTest.kt) | Nobody else needs to hear about the change |
| **Leader lease with a fence** | A leader that slept too long can write nothing: its epoch is checked by the statement that writes. | [`fun <T> write`](../services/dispatch/src/main/kotlin/Database.kt) | [`an old leader that wakes up can write nothing`](../services/dispatch/src/test/kotlin/FenceTest.kt) | The work can be split so that nobody has to lead |
| **Saga** | Ten thousand homes cannot share a transaction, so each step has a way back, and the total stays bounded meanwhile. | [`ceiling`](../services/dispatch/src/main/kotlin/Saga.kt) | [`the homes never hold more than the ceiling`](../services/dispatch/src/test/kotlin/SagaTest.kt) | One database can do it in one transaction |
| **Idempotent consumer** | The id comes from the content, so hearing a message twice changes nothing. | [`Entry`](../services/ledger/src/main/java/io/vanja/ballast/ledger/domain/Entry.java) | [`anyOrderAndDuplicationGivesTheSameJournal`](../services/ledger/src/test/java/io/vanja/ballast/ledger/domain/LedgerPropertyTest.java) | Never leave it out behind a queue |
| **Offsets stored with the data** | What was read and how far it was read are one transaction in PostgreSQL. | [`ADVANCE`](../services/members/lib/members/projection.rb) | [`test_kills_duplicates_disorder_and_garbage_change_nothing`](../services/members/test/integration/projection_test.rb) | The result does not live in a database with transactions |
| **Checkpoint that lies behind** | A restart reads a little again instead of missing a little. | [`Pulse.Positions`](../services/pulse/lib/pulse/positions.ex) | [`killed as the grid falls`](../services/pulse/test/integration/pulse_test.exs) | Reading again would cost more than losing |
| **Completeness by manifest** | A list says how long it is and what its hash is. Until it fits, nobody is paid. | [`Manifest`](../services/ledger/src/main/java/io/vanja/ballast/ledger/domain/Manifest.java) | [`aManifestThatDoesNotMatchPaysNobody`](../services/ledger/src/test/java/io/vanja/ballast/ledger/domain/LedgerPropertyTest.java) | Acting on part of a list does no harm |
| **Poison messages** | What can never be used is kept with its reason and holds up nobody. | [`set_aside`](../services/market/src/Store.cs) | [`Random_bytes_never_break_the_reader`](../services/market/tests/RulesTest.cs) | Order matters so much that stopping is right |

## Data

| Idea | What it does here | Code | Test | Leave it out when |
|---|---|---|---|---|
| **Append-only books** | A correction is a new entry. The database itself refuses to change or unbalance the old ones. | [`refuse_change`](../services/ledger/src/main/resources/db/migration/V1__books.sql) | [`theDatabaseItselfRefusesToChangeOrUnbalanceTheBooks`](../services/ledger/src/integrationTest/java/io/vanja/ballast/ledger/LedgerIntegrationTest.java) | The past does not matter, or a law wants it erased |
| **Read model of its own (CQRS)** | The statement has its own tables, made for reading, and can be thrown away. | [`Statement`](../services/members/lib/members/statement.rb) | [`test_the_order_of_arrival_changes_nothing`](../services/members/test/statement_test.rb) | One set of tables serves both sides well |
| **Exact money** | Whole millionths, and a split whose parts add up to the whole. | [`split`](../services/ledger/src/main/java/io/vanja/ballast/ledger/domain/Shares.java) | [`partsAlwaysEqualTheWholeAndStayWithinOneOfTheExactShare`](../services/ledger/src/test/java/io/vanja/ballast/ledger/domain/SharesTest.java) | It is a chart and not an invoice |
| **Event time and watermark** | The picture is as new as its slowest source, except for a source that went silent. | [`Pulse.Frontier`](../services/pulse/lib/pulse/frontier.ex) | [`is as far as the slowest partition`](../services/pulse/test/pulse/frontier_test.exs) | The time of arrival is good enough |
| **Contracts first** | One set of Protobuf files, code generated for nine languages, one list of who writes what. | [`compression`](../contracts/topics.toml) | [`def main`](../checks/topics.py) | One team, one language, one deployment |

## Load

| Idea | What it does here | Code | Test | Leave it out when |
|---|---|---|---|---|
| **Two paths by what a loss costs** | On one stream, live readings are dropped and evidence waits. | [`offer`](../services/gateway/live.go) | [`TestLiveReadingsNeverMakeTheStreamWait`](../services/gateway/session_test.go) | Everything on the stream has the same value |
| **Backpressure** | A sender that is not confirmed stops sending. The limit is a number, not the memory. | [`WINDOW`](../services/edge/crates/edge/src/concentrator.rs) | [`TestEvidenceWaitsOnTheStreamWhileOrdersStillGoDown`](../services/gateway/session_test.go) | The source cannot wait. Then decide what to drop |
| **Bulkhead** | A stream that is stuck, or a district that crashes, stays alone with it. | [`Pulse.District`](../services/pulse/lib/pulse/district.ex) | [`a district that crashes comes back by itself`](../services/pulse/test/integration/pulse_test.exs) | The parts cannot do anything useful alone |
| **Retry with jitter** | A gateway that returns does not meet all its clients in the same moment. | [`backoff`](../services/edge/crates/edge/src/concentrator.rs) | [`backoff_grows_and_stays_bounded`](../services/edge/crates/edge/src/concentrator.rs) | There is one client |
| **Newest value only** | A slow browser gets the latest picture and never a queue of old ones. | [`Pulse.Live`](../services/pulse/lib/pulse/live.ex) | [`a browser that stops reading gets the newest picture`](../services/pulse/test/pulse/http_test.exs) | Every step matters to the reader |

## Proof

| Idea | What it does here | Code | Test | Leave it out when |
|---|---|---|---|---|
| **Model checking** | The protocol for orders is written in TLA+ and searched for a history that breaks it. | [`CommitmentBounded`](../spec/Dispatch.tla) | [`the saga walks every path exported from the TLA+ model`](../services/dispatch/src/test/kotlin/SagaTest.kt) | The protocol fits into one transaction |
| **Property tests** | Rules that hold for any input, tried on thousands of random ones. | [`Auction`](../services/market/src/Auction.cs) | [`One_more_offer_at_or_below_the_price_never_raises_it`](../services/market/tests/AuctionTest.cs) | There is no rule, only examples |
| **Shared test vectors** | Every language must give the same answer to the same questions. | [`cases`](../conformance/vectors/droop.json) | [`droop_matches_every_vector_exactly`](../services/edge/crates/island-core/tests/conformance.rs) | The rule exists once |
| **Two models of the physics** | A second model that shares no code with the first says whether the first is right. | [`def simulate`](../conformance/reference/island.py) | [`homes_acting_alone_match_the_reference`](../services/edge/crates/island-core/tests/conformance.rs) | A measurement of the real thing is available |
| **Kill tests** | The real process, killed in the middle, again and again. | [`Keeper`](../services/edge/crates/edge/src/keeper.rs) | [`killed_at_any_moment_it_loses_nothing_and_doubles_nothing`](../services/edge/crates/edge/tests/process.rs) | The process keeps nothing |
| **Architecture as a test** | The domain does not know the framework, and the build fails if it learns. | [`Ledger`](../services/ledger/src/main/java/io/vanja/ballast/ledger/domain/Ledger.java) | [`ArchitectureTest`](../services/ledger/src/test/java/io/vanja/ballast/ledger/ArchitectureTest.java) | The service has one screen of code |

## AI and forecasting

| Idea | What it does here | Code | Test | Leave it out when |
|---|---|---|---|---|
| **A model that cannot state facts** | The model may suggest a sentence. A program recomputes it from the evidence or throws it away. | [`def check`](../services/copilot/src/copilot/check.py) | [`test_nothing_else_passes_whatever_it_cites`](../services/copilot/tests/test_check.py) | A wrong sentence costs nothing |
| **No rights for the model** | It runs in a process of its own, without a database, a password or a way to decide. | [`def tool`](../services/copilot/src/copilot/claude.py) | [`test_a_model_that_obeys_an_attacker_achieves_nothing`](../services/copilot/tests/test_claude.py) | Never, if it reads text by strangers |
| **A fallback without a model** | No key, no answer or no true answer: the rules write the explanation. | [`def write`](../services/copilot/src/copilot/rules.py) | [`test_without_a_usable_answer_the_rules_write`](../services/copilot/tests/test_claude.py) | The rules could not say anything useful |
| **A person decides** | The approval is a signed-in act, recorded once. | [`Operator`](../services/copilot/src/copilot/signin.py) | [`test_only_an_operator_decides_and_only_once`](../services/copilot/tests/test_stack.py) | The step is harmless and can be undone |
| **MCP server that can only ask** | Other assistants can read the evidence through the same door, and nothing else. | [`def server`](../services/copilot/src/copilot/mcp_server.py) | [`test_a_client_can_ask_and_nothing_else`](../services/copilot/tests/test_mcp.py) | Nobody will connect one |
| **Quantiles and not averages** | The forecast says how much is there nine times in ten, for homes that fail together. | [`def quantiles`](../services/forecast/src/forecast/model.py) | [`test_quantiles_never_cross_and_never_pass_what_is_there`](../services/forecast/tests/test_fleet.py) | Too much and too little cost the same |
| **Backtest without the future** | Each forecast is made with what was known then, and compared with simple rivals. | [`def folds`](../services/forecast/training/backtest.py) | [`test_forecasts_use_only_the_past`](../services/forecast/tests/test_training.py) | There is no history yet |

## The page

| Idea | What it does here | Code | Test | Leave it out when |
|---|---|---|---|---|
| **The same physics in the browser** | The Rust model runs as WebAssembly, so the page can be asked anything without a server. | [`wasm_bindgen`](../services/edge/crates/island-wasm/src/lib.rs) | [`the outcome the page prints is the outcome of the reference`](../services/control-room/tests/unit/run.test.ts) | The result is a table of ten rows |
| **Graceful degradation** | Each panel has its own source, and says so when that is gone. | [`Panel`](../services/control-room/src/live/Panel.tsx) | [`with every service missing the page still works`](../services/control-room/tests/browser/live.spec.ts) | The page means nothing without all of its data |
| **Works without WebGL, a mouse or motion** | The picture has a second painter, every control has a key, and movement can be refused. | [`webgl`](../services/control-room/src/stage/lights.ts) | [`everything works from the keyboard`](../services/control-room/tests/browser/demo.spec.ts) | Never |
