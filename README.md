# Bracket Team

[![Tests](https://github.com/PeteAndrews1289/bracket-team/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/PeteAndrews1289/bracket-team/actions/workflows/tests.yml)

A small software team of AI agents that builds a college basketball bracket pool. A
product manager (PM) turns a request into a ticket. Then an architect, a backend
developer, a frontend developer, a code reviewer, a security reviewer and a QA tester
pass the ticket back and forth, and stop for a person's approval.

**Status:** finished as a proof of concept. People can join the pool on a web page, fill
in an eight-team bracket and see a leaderboard, and their picks survive a restart.

The orchestrator, `BP-1` to `BP-5` and all feedback and held-out tests were written with
Claude Code, outside the team. The team wrote everything in `app/`, and its PM wrote
`BP-6`.

![The finished bracket page, with one member's picks and a leaderboard](docs/images/bracket-page.png)

*The page the team built, with made-up teams and members.*

## Results

| Ticket | Team | Solo | Held-out tests |
| --- | --- | --- | --- |
| BP-1 Check picks | $0.27 | - | 14/14 |
| BP-2 Deadline | $0.67 | - | 27/27 |
| BP-3 Scoring | $0.43 | $0.10 | 17/17 for both |
| BP-4 ESPN results | $0.48 | $0.11 | 48/48 for both |
| BP-5 Web page | $1.29 | $0.22 | 15/15 for both |
| BP-6 Saved picks | $0.99, plus $0.28 for the PM | - | 19/19 |

What this showed:

- **On clear tickets, one agent did as well for about a fifth of the cost.** This is only
  one run of each, so it's a hint, not proof.
- **The stops for a person mattered most.** Reading the design of `BP-5` showed that
  members would be signed out when they closed their browser. The ticket hadn't covered
  it. The solo version, which had no design to read and wasn't told, has that problem
  and still scored 15/15.
- **The extra agents helped when a ticket was unclear.** In `BP-2` the reviewer asked a
  question that settled one. In `BP-6` a QA test from an earlier ticket caught a
  change to an existing interface, though users wouldn't have noticed it.
- **Agents know only what is in front of them.** An answer needs its question beside it,
  and a warning in a summary is lost unless it is also in the ticket.

`BP-6` ran out of budget before security and QA could look at its last small fix. All
tests passed, so its code was copied into `app/` by hand, and its run is still marked
`escalated`. The API contract was then updated by hand to match.

## How a request becomes a ticket

```mermaid
flowchart LR
    R[Your request] --> P[PM agent reads the app]
    P -->|questions| Y[You answer] --> P
    P --> C{Ticket check}
    C -->|badly formed| P
    C -->|pass| H{You approve}
    H -->|changes| P
    H --> T[tickets/]
```

- **The PM lists its guesses** under Assumptions, so you can overrule them. Code checks
  the ticket's form, but only you can tell whether it's the right ticket.
- **The PM never sees or writes tests.** If it misunderstood the request, its own tests
  would repeat the mistake. A run won't start until a ticket has tests.
- It only writes tickets for the Python code so far, not for changes to the page.

## How a ticket moves

```mermaid
flowchart LR
    T[Ticket] --> B[Backend agent]
    B --> U{Unit tests}
    U -->|pass| R{Reviewer agent}
    R -->|approved| S{Security agent}
    S -->|approved| Q[QA agent writes tests]
    Q --> QT{QA tests}
    QT -->|pass| A{Acceptance tests}
    A -->|pass| F[Held-out score]
    F --> H{You approve}
    H --> D[app/]
    U & R & S & QT & A -->|feedback| B
```

Tickets that need a web page have a `sample.json`, and take a longer route:

```mermaid
flowchart LR
    T[Ticket] --> A[Architect writes the API contract]
    A --> H1{You approve the design}
    H1 --> B[Backend agent] --> R{Follows the contract?}
    R -->|yes| F[Frontend agent] --> P{Page works with a fake API?}
    P -->|yes| J{Page works with the real API?}
    J -->|yes| V[Reviews and QA] --> S[Held-out score] --> H2{You approve}
    R -->|no| B
    P -->|no| F
    J -->|no| A
```

- **The contract settles who is wrong.** It includes a story of example requests and
  responses. The backend has to reproduce it, and the page is tried against a fake API
  that plays it back. If both pass but fail together, the contract has a gap.
- **The frontend agent can't read the Python code**, so it can't work around a bad
  contract.
- **The orchestrator is plain Python, not a model.** Agents report in a fixed format
  ([handoff.py](team/handoff.py)), and the [state machine](team/orchestrator.py)
  decides what happens next.
- **Agents never run tests.** The orchestrator does, so an agent can't claim a pass
  that didn't happen.
- **There are two sets of tests per ticket.** Failures in `feedback/` go back to the
  developer. Results from `final/` are only a score and never reach an agent.
- **Every run has limits:** three attempts per agent and $5 by default. An agent that is unsure
  asks you a question, and the run waits.
- **Everything is logged** to `runs/team.db`, including cost per call.

## Setup

Needs Windows, macOS or Linux with Python 3.11 or later. On Windows, keep the virtual
environment at a short path, because long paths can break the install.

```powershell
python -m venv $HOME\.venvs\bracket-team
& $HOME\.venvs\bracket-team\Scripts\Activate.ps1
pip install -r requirements.txt
```

Browser tests use the Edge or Chrome you already have.

The live agents need `ANTHROPIC_API_KEY` set in the terminal. The demo doesn't.

## Commands

| Command | What it does |
| --- | --- |
| `python -m team demo` | Scripted agents with real tests. Free. |
| `python -m team plan BP-6 "what you want"` | The PM turns a request into a ticket. Costs money. |
| `python -m team approve-ticket RUN` | Save the PM's draft in `tickets/`. Doesn't start a run. |
| `python -m team run BP-1` | Live agents. Costs money. |
| `python -m team run BP-1 --mode solo` | One agent alone, with the same tests and limits |
| `python -m team approve-design RUN` | Accept the architect's contract and continue |
| `python -m team preview RUN` | Try a run's page. Saved data stays in `runs/RUN/preview-data/`. |
| `python -m team answer RUN "text"` | Answer a question, ask for changes to a ticket or design, or guide a stuck run |
| `python -m team resume RUN --add-budget 2` | Continue after a failure or budget stop |
| `python -m team show RUN` | Print a run's log |
| `python -m team list` | Compare runs |
| `python -m team approve RUN` | Copy a finished run into `app/` |
| `python -m pytest` | Test the orchestrator |

Change models, effort and limits in [agents.toml](agents.toml), and instructions in
[prompts/](prompts).

## What's next

- Load the real bracket, and connect the ESPN results from `BP-4` to the page.
- Before putting it online: HTTPS, a Secure cookie and request limits. Keep the data
  folder outside `web/`, because everything in there is public.
- Deployment with an approval step, tickets from Jira, and a timeline of each run.
- An agent that writes the tests, separate from the PM.

## Limits

- **This is not a sandbox.** Agents only get file tools, limited to their run's folder.
  But the code they write is executed by the tests with your account's permissions.
  Run it in a VM or container if that matters to you.
- The dollar cap is based on the SDK's own cost estimate, and a call can go slightly
  over it.
- One ticket says little about whether a team beats a single agent. Compare several
  tickets with several runs each.
- `BP-1` was written along with its tests, so the held-out score is only as good as
  those tests.
