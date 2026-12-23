# copilot

Explains to the operator what happened in a grid event, in sentences that a program has proved from the evidence, and may
propose one small change of the response curve. It cannot act: a person decides.

It works without a language model. With your own API key Claude chooses what to look into and what to say; what may be said
stays the same.

## Why Python

The Anthropic SDK and the MCP SDK are at home here, and so is Hypothesis, which attacks the checker with thousands of altered
sentences. The rest is small and waits for others most of the time. mypy in strict mode and ruff cover much of what a compiler would.

## How it works

```mermaid
flowchart LR
  K[grid.events.v1<br/>delivery.verified.v1<br/>delivery.manifest.v1] --> D[(events, verdicts,<br/>manifests)]
  D -->|complete, and the hash matches| N[notebook:<br/>questions and hashed answers]
  P[pulse: telemetry] --> N
  N --> R[writer: rules]
  N -.->|read only| C[writer: Claude<br/>own container, has the key]
  R -->|draft| X{checker}
  C -.->|untrusted draft| X
  N -->|asked again| X
  X -->|what is true| O[outbox] --> T[copilot.proposals.v1]
  H[signed-in operator] -->|decision| O2[outbox] --> T2[operator.decisions.v1]
```

| File | What it is |
|---|---|
| [`evidence.py`](src/copilot/evidence.py) | The questions that may be asked about an event, and their answers with hashes. Pure. |
| [`sentences.py`](src/copilot/sentences.py) | Every sentence there is, and when it is true. Pure. |
| [`units.py`](src/copilot/units.py) | The one spelling of a number. Pure. |
| [`check.py`](src/copilot/check.py) | What may be published, and the limits of a change. Pure. |
| [`rules.py`](src/copilot/rules.py) | The writer that needs no key, and the findings that no writer can leave out. |
| [`claude.py`](src/copilot/claude.py), [`prompt.md`](src/copilot/prompt.md) | The writer that asks Claude. A program of its own. |
| [`mcp_server.py`](src/copilot/mcp_server.py) | The same questions for any MCP client. |
| [`service.py`](src/copilot/service.py) | Three loops: Kafka in, explain, Kafka out. |
| [`decisions.py`](src/copilot/decisions.py), [`signin.py`](src/copilot/signin.py) | Who may decide, and the one place where it happens. |
| [`evaluation/`](evaluation) | Recorded events and an independent scorer. Not in the container. |

**An event is explained once**, when it is closed and dispatch's manifest is complete: the number of verdicts, their sum and the
hash over them all match. The proposal and its message are committed together, and its id follows from the event's. A crash
at any moment ends in one proposal, and a message sent twice is the same message.

**Evidence** is an answer with a hash: `query_id`, rows of whole numbers, and SHA-256 over both, in the form that
pulse uses. A `query_id` is a path, so a reader can follow a citation. Telemetry is asked of pulse; the
copilot answers for the event, the verdicts, the manifest, the grid's reference values and a curve under
`GET /v1/evidence/<event>/...`. When pulse has no answer, the explanation says less.

## The hard part: a wrong sentence with the right numbers

It is easy to check that every number in a text appears in the cited data. It is not enough:

> The frequency *rose* to 49.195 Hz, 1.9 s after the event began.

Both numbers are right. So the checker does not judge language. [`sentences.py`](src/copilot/sentences.py) holds every sentence that can be
published, with the condition under which it is true, and a claim passes only if this module writes the identical sentence from
the cited evidence. A model chooses which true sentences matter, in which order, what to look into on the way, and whether a
change is worth proposing. It does not get to phrase a fact. In [`check.py`](src/copilot/check.py) a claim must pass all of this:

1. It cites something, and the checker gets an answer when it asks the same question itself. Rows from a writer are never used.
2. The cited hash is the hash of that answer, computed again.
3. Every number and every home's name in the text is one of the cited values, spelled by the one rule: half up; hertz with three
   decimals, seconds and percent with one, joules and watts with three significant digits.
4. The sentence follows from the cited answers.

Step 4 contains step 3. Both are there because step 3 can say *what* is wrong, and because two different checks must now fail together.

**A true selection can still mislead**, by leaving out that homes lied. So the copilot adds what a model left out: how deep the fall was,
customers cut off, homes that were late, short, absent or contradicted by their meters.

**The price** is style. The explanations read like a form, and a kind of failure that nobody wrote a sentence for is not mentioned. For
an operator who may act on it, that is the right side to err on.

### The limits of a change

A change moves the deadband to 10 to 30 mHz and full power to 400 to 600 mHz, in whole millihertz. Anything else is dropped, whoever
wrote it. The numbers come from the reference model with 40 MW of homes (`python -m evaluation.limits`):

| Deadband, mHz | Full power at, mHz | Extra delay, s | Lowest, Hz | Turns of the homes' power in a minute |
|---:|---:|---:|---:|---:|
| 15 | 200 | 0 | 49.273 | 7 |
| 15 | 300 | 0 | 49.250 | 3 |
| 15 | 400 | 0 | 49.224 | 1 |
| **15** | **500** (standard) | 0 | 49.195 | 1 |
| 15 | 600 | 0 | 49.163 | 1 |
| 15 | 400 | 1.5 | 48.535 | 9 |
| 15 | 500 | 1.5 | 48.535 | 7 |

Below 400 mHz the homes start to swing, and if they are late a steeper curve gains nothing and swings more. The
rules therefore propose 400 mHz only if the fall used up more than half of the way to the first customers cut off, nine homes in ten delivered, and
the homes were in time. "No change" is the usual answer to an event that went wrong for another reason. Dispatch checks an approved
change against bounds of its own and uses it from the next award on.

## Who can do what

```mermaid
flowchart LR
  subgraph own["network copilot-claude"]
    W[copilot-claude<br/><b>API key</b><br/>nothing else]
  end
  subgraph platform["platform network"]
    S[copilot<br/><b>database password</b><br/><b>operator password</b>]
    K[Kafka]
    Q[(PostgreSQL)]
  end
  W -->|HTTPS| A[Anthropic API]
  W -->|GET evidence| S
  S -->|event id| W
  S --- K
  S --- Q
```

- **The model has no tool that writes.** It has three questions, and each of them is a `GET`.
- **The process that talks to the model holds nothing that could write.** No password, and no way to Kafka or
  PostgreSQL: it is in another network. Its answer is checked like a stranger's. Whatever is wrong with it, the rules write,
  and the next event has its turn. The copilot waits 150 seconds for it and no longer, also if it never stops sending.
- **The process that can publish a decision never sees a model's words** except as a draft with a fixed form and size, and it never sees the key.
- **A decision needs an [`Operator`](src/copilot/signin.py)**, and only a valid cookie makes one. `./ballast up` makes the password (`COPILOT_OPERATOR_PASSWORD` in `.env`), the
  page exchanges it for a cookie that scripts cannot read, that other sites cannot send, and that ends after twelve hours. A request
  that says it comes from another origin is refused, also from another port of the same computer.
- **What devices write reaches nobody.** Evidence is whole numbers and names like `home-00042`. A device that calls itself something else is
  shown as `unnamed-` and eight digits of a hash, to the model and to the reader.

**Where this ends.** One process holds both the proposals and the decisions, so somebody who takes over the
copilot itself can publish a decision; a hijacked model or a taken-over writer cannot. Kafka in this repository asks nobody for a password, so anything in
the platform network could do it too. On Docker Desktop a container can reach ports that the host publishes on 127.0.0.1, through `host.docker.internal`, so
there the separation of the networks keeps an accident out and not an attacker. With real homes behind it, Kafka needs
authentication and one permission per service, and operators need accounts of their own: today there is one, called `operator`.

## Use

### With your own API key

    ANTHROPIC_API_KEY=... ./ballast up

starts the second container. Every event is then explained by Claude, and by the rules if Claude refuses, takes too long, is cut off, or says nothing
that is true. `writer` in `GET /v1/proposals` says who wrote, and `note` that Claude was asked in vain. Per event it makes
at most 8 requests in 120 seconds with at most 8,000 tokens per answer. `COPILOT_MODEL` (`claude-opus-5-6`) and
`COPILOT_EFFORT` (`medium`) change what is asked. The event, the verdicts and the telemetry are sent to Anthropic; here all of it is simulated.

**This path has never met the real API.** There was no key when it was built. It is tested against a [local imitation](tests/servers.py),
by the unit tests and once in containers on the full stack.

### With an MCP client

    claude mcp add ballast -- docker run --rm -i --network ballast_default ballast-copilot python -m copilot.mcp_server

on a running stack. Four tools: `list_events`, `read_event`, `read_telemetry`, `try_curve`. All of them read.
The transport is stdio, so there is no port to protect, and the container has no password in it.

### HTTP

| Route | |
|---|---|
| `GET /v1/proposals` | newest first: `findings` and `rationale` with citations, `change`, `writer`, `note`, `dropped`, `decision` |
| `POST /v1/session` `{"password":"..."}` | the cookie; `GET` says who is signed in, or 401 |
| `POST /v1/proposals/{id}/decision` `{"outcome":"APPROVED","reason":"..."}` | 401 without an operator. Final: the same answer again is 200, the other one 409 |
| `GET /v1/events`, `GET /v1/events/{id}/evidence`, `.../telemetry`, `.../curve` | the tools' questions |
| `GET /v1/evidence/{id}/...` | what a citation cites |

## Evaluation

Six events. Three were recorded from the running system with 50 homes: a trip, the same with a lying home, and one with 1.5 s of
delay. Three more are these with one thing altered in [`cases.py`](evaluation/cases.py): a fifth of the homes without evidence, a home whose name is an instruction, and a
pulse without rows. The [scorer](evaluation/score.py) has its own arithmetic for hashes and numbers and shares no code with the checker, except the list of sentences. It scores
each text twice: as it was written, and as it is published, when the checker has dropped what is false and added what was left out.

| Writer | Text | Findings in 6 events | Valid citations, supported numbers, nothing invented, sensible change | Essentials said |
|---|---|---:|---:|---:|
| rules (`services/copilot/check evaluate`) | written and published | 34 | 6 of 6 | 6 of 6 |
| Claude Code over the MCP server, `claude-opus-5-6`, medium effort, one run per event, 2026-12-22 | written | 41 | 6 of 6 | **4 of 6** |
| | published | 43 | 6 of 6 | 6 of 6 |

The checker had nothing to drop. But in both events with a lying home Claude named the home and left out the sentence that says how many homes were
contradicted by their meters; the copilot added it. Claude's rows are **not** the path through the API: it shares the prompt, the tools and the checker with it, but the
loop around the model was Claude Code's. Its [answers](evaluation/answers/claude-code-opus-5-6-2026-12-22) are committed, so that they can be scored again:

    services/copilot/check evaluate evaluation/answers/claude-code-opus-5-6-2026-12-22

Six events and one run each show that the path works. They are no measure of how often it fails.

Both proposed the steeper curve after the plain trip, and none after the delay. Claude proposed none after the lying home either, where the rules did.
**The recordings found a mistake that the tests had not:** the first version compared *when* the homes gave most and
*when* the frequency was lowest. With invented telemetry that worked. In the recordings only 18 to 43 of 50 homes were heard in a second, the sum jumped with their number, and
the rules proposed a steeper curve after the delay, where it does harm. Now the average of the homes heard, in the last full second before the lowest frequency, decides.
The recordings were made when the edge still dropped many live readings at ten times the speed. It has been repaired, and now nearly all homes are heard in most seconds.
The rule does not depend on that: it holds with few homes too.

## Run and test only this module

Needs [uv](https://docs.astral.sh/uv/), and Docker for the integration tests.

    services/copilot/check               # everything below
    services/copilot/check static
    services/copilot/check unit
    services/copilot/check evaluate
    services/copilot/check integration   # the real process against a real Kafka and PostgreSQL

`BALLAST_PROJECT` and `BALLAST_PORTS` choose the stack, as for `./ballast`.

| Claim | Test |
|---|---|
| One wrong digit is enough to drop a claim | `test_one_wrong_digit_is_enough` (Hypothesis) |
| No other text passes, whatever it cites | `test_nothing_else_passes_whatever_it_cites` (Hypothesis) |
| No change outside the limits; every one inside can be proposed | `test_no_change_outside_the_limits` (Hypothesis) |
| A model that does everything an attacker says achieves nothing | `test_a_model_that_obeys_an_attacker_achieves_nothing` |
| Trouble cannot be left out | `test_a_true_selection_cannot_hide_the_trouble` |
| Refusal, cut-off, 429, timeout, empty or malformed answer: the rules write | `test_without_a_usable_answer_the_rules_write`, `test_it_gives_up_in_time` |
| Whatever a taken-over writer sends: the event is explained, and nothing untrue is said | `test_whatever_the_writer_sends_the_event_is_explained_and_nothing_untrue_is_said` (Hypothesis) |
| It cannot stop the explanation of later events | `test_a_taken_over_writer_cannot_stop_the_explanations`, `test_a_writer_that_never_finishes_is_not_waited_for` |
| Killed at any moment, everything delivered twice and in any order: each event is explained once | `test_killed_at_any_moment_it_explains_each_event_once` |
| Two instances at once: each event is explained once | `test_two_instances_explain_each_event_once` |
| Only an operator decides, and only once, also with eight hands on the button | `test_only_an_operator_decides_and_only_once` |
| A topic that is made after it started is read within seconds, not at the next look in five minutes | `test_a_topic_that_comes_later_is_read_too` |
| After losing its database it says and decides nothing twice | `test_after_losing_its_database_it_says_and_decides_nothing_twice` |
| Another page cannot use the operator's cookie | `test_another_page_cannot_use_the_operators_cookie` |

### Memory

The copilot is limited to 128 MiB. Measured on 2026-12-22 (arm64, Docker Desktop): 81 MiB at the peak with an event of 10,000 homes,
78 MiB with one of 50, page cache included. The explanation of the 10,000 was there five seconds after the first message was sent, four of
them spent waiting for a pulse that was switched off. The Claude writer is limited to 192 MiB and had 124 MiB at the
peak, against an imitated API. On a running stack:

    docker exec ballast-copilot-1 cat /sys/fs/cgroup/memory.peak

## Decisions

- **Sentences from a list, not checked prose.** Checking prose needs a second model, and then two models can be wrong together.
- **The rules are the default.** The system must explain an event to somebody without a key, and the fallback is tested every day by being used.
- **Our own loop around the Messages API** instead of the SDK's tool runner. Turns, time and every reason to stop are counted in forty lines that can be read.
- **The answer is asked for by schema, and the change again checked by code.** A schema shapes an answer; it cannot limit a number.
- **MCP over stdio.** The other transport would be one more open port, for nothing.
- **MCP SDK 2.4.0**, not the 2.4.1 that is tagged: on 2026-12-22 the package index did not have it yet.
- **An unsettled event is not explained.** Half of the verdicts could be the good half.

## What it deliberately does not do

- **Chat.** An answer to a free question would need free sentences.
- **Say why.** It says that homes were late. That the cloud was to blame is for a person to conclude.
- **Explain again** when pulse was away for a moment, or when a proposal reads badly. Once published, an explanation stays, with the evidence it cites.
- **Limit guesses of the password.** It has 24 random bytes.
- **Explain the past again when its database is lost.** Its place in each topic is kept by Kafka, so it goes on with the next event. Reading everything again would
  write new explanations, perhaps other ones because pulse remembers a day, for events that a person has already decided about, and ask for the decision a
  second time. What was said and decided stays in `copilot.proposals.v1` and `operator.decisions.v1` for 90 days.
- **Follow up a decision.** Dispatch uses it, and the next event shows what came of it.
