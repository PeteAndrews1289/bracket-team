"""The state machine that moves a ticket between agents, tests and you.

A run goes through the stages of its flow in order (see FLOWS). When something fails,
`_send_back` returns the run to the agent that has to fix it, and the later stages are
repeated. An agent whose work wasn't affected is skipped the second time.

Planning a ticket is a short flow of its own, which ends when you approve the ticket.

There is no model in here. Agents report; this file decides.
"""
import hashlib
import re
import secrets
import shutil
from pathlib import Path

from . import checks

MODES = ("team", "solo")
FOLDERS = (checks.PACKAGE, "tests", "qa", "contract", "web")  # everything agents can deliver

# A ticket with a sample.json needs a web page, so it uses the "web" flow.
FLOWS = {
    ("plan", "plan"): ("plan", "ticket"),
    ("code", "team"): ("build", "unit", "review", "security", "qa", "acceptance", "final"),
    ("code", "solo"): ("build", "unit", "acceptance", "final"),
    ("web", "team"): ("design", "contract", "build", "unit", "replay", "frontend", "page",
                      "together", "review", "security", "qa", "final"),
    ("web", "solo"): ("build", "unit", "together", "final"),
}
AGENT_FOR = {"plan": "pm", "design": "architect", "build": "backend", "frontend": "frontend",
             "review": "reviewer", "security": "security", "qa": "qa"}
STAGE_OF = {"pm": "plan", "architect": "design", "backend": "build", "fullstack": "build",
            "frontend": "frontend"}
WRITES_DRAFT = {"design": "architect", "ticket": "pm"}  # who changes what you're asked to approve


def fingerprint(workspace):
    """Identify the exact files that were tested, so nothing else can be approved."""
    digest = hashlib.sha256()
    for folder in FOLDERS:
        for path in sorted((workspace / folder).rglob("*") if (workspace / folder).is_dir() else ()):
            if path.is_file() and "__pycache__" not in path.parts:
                digest.update(path.relative_to(workspace).as_posix().encode() + b"\0")
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


class Orchestrator:
    def __init__(self, root, store, runner, on_event=None):
        self.root, self.store, self.runner = Path(root), store, runner
        self.on_event = on_event or (lambda event: None)

    # Commands you can give -------------------------------------------------

    def start(self, ticket, mode="team", max_attempts=3, budget_usd=5.0):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if not (self.ticket_dir(ticket) / "ticket.md").is_file():
            raise ValueError(f"There is no ticket called {ticket}")
        requires = self.ticket_dir(ticket) / "requires.txt"
        for name in requires.read_text("utf-8").split() if requires.is_file() else ():
            if not (self.root / "app" / name).is_file():
                raise ValueError(f"{ticket} builds on app/{name}, which doesn't exist yet. "
                                 "Approve the run that created it first.")
        for folder in ("feedback", "final"):
            if not any((self.ticket_dir(ticket) / folder).rglob("test_*.py")):
                raise ValueError(f"{ticket} has no tests in tickets/{ticket}/{folder}/ yet, so "
                                 "nothing could check the work. Add them first.")
        run_id = secrets.token_hex(3)
        work = self.workspace(run_id)
        for folder in FOLDERS:
            existing = self.root / "app" / folder
            if existing.is_dir():
                shutil.copytree(existing, work / folder)
            else:
                (work / folder).mkdir(parents=True)
        shutil.copy(self.ticket_dir(ticket) / "ticket.md", work / "TICKET.md")
        flow = "web" if (self.ticket_dir(ticket) / "sample.json").is_file() else "code"
        if sample := self.sample(ticket):
            shutil.copy(sample, work / "sample.json")
        builders = ["architect", "backend", "frontend"] if flow == "web" else ["backend"]
        if (flow, mode) == ("web", "solo"):
            builders = ["fullstack"]
        return self._create(run_id, ticket, flow, mode, builders, max_attempts, budget_usd)

    def plan(self, ticket, request, max_attempts=3, budget_usd=1.0):
        """Have the PM turn your request into a ticket."""
        if not re.fullmatch(r"[A-Z]+-[0-9]+", ticket):
            raise ValueError("A ticket id looks like BP-6.")
        if self.ticket_dir(ticket).exists():
            raise ValueError(f"tickets/{ticket}/ already exists. Choose another id.")
        if not request.strip():
            raise ValueError("Say what you want the app to do.")
        run_id = secrets.token_hex(3)
        work = self.workspace(run_id)
        for folder in ("draft", "past_tickets"):
            (work / folder).mkdir(parents=True)
        # Only what the PM may see: the app without its tests, and tickets without theirs.
        for folder in (checks.PACKAGE, "web", "contract"):
            if (self.root / "app" / folder).is_dir():
                shutil.copytree(self.root / "app" / folder, work / folder,
                                ignore=shutil.ignore_patterns("__pycache__"))
        for past in (self.root / "tickets").glob("*/ticket.md"):
            shutil.copy(past, work / "past_tickets" / f"{past.parent.name}.md")
        return self._create(run_id, ticket, "plan", "plan", ["pm"], max_attempts, budget_usd,
                            request=request.strip())

    def _create(self, run_id, ticket, flow, mode, builders, max_attempts, budget_usd, **extra):
        state = {"ticket": ticket, "mode": mode, "flow": flow, "status": "running",
                 "stage": FLOWS[flow, mode][0], "todo": builders,
                 "attempt": 1, "attempts": {role: 1 for role in builders},
                 "max_attempts": max_attempts, "budget_usd": budget_usd,
                 "cost_usd": 0.0, "feedback": {}, "answers": [], "reason": "", "stuck": "",
                 "asked": "", "final": None, "fingerprint": "",
                 "base": fingerprint(self.root / "app")} | extra
        self.store.create(run_id, state)
        self._log(run_id, state, "orchestrator", "started", {"ticket": ticket, "mode": mode})
        return run_id

    def answer(self, run_id, text):
        """Answer an agent's question, or give guidance and one more attempt after a stop."""
        state = self._load(run_id)
        if role := WRITES_DRAFT.get(state["status"]):  # wanting changes isn't a failure
            self._reopen(state, role, f"The product owner wants changes:\n{text}")
        elif state["status"] not in ("waiting", "escalated"):
            raise ValueError(f"Run {run_id} is {state['status']}, so there is nothing to answer.")
        elif state["stuck"]:
            state["max_attempts"] += 1
            self._count(state, state["stuck"])
            self._reopen(state, state["stuck"])
        # Every agent call starts with no memory, so an answer needs its question beside it.
        asked = state.get("asked")
        state["answers"].append(f"{asked}\n  Answer: {text}" if asked else text)
        state.update(status="running", reason="", stuck="", asked="")
        self._log(run_id, state, "human", "answered", {"text": text})

    def approve_design(self, run_id):
        """Accept the architect's contract, so the developers can start."""
        state = self._load(run_id)
        if state["status"] != "design":
            raise ValueError(f"Run {run_id} is {state['status']}, so no design needs approval.")
        state.update(status="running", reason="")
        for role in ("backend", "frontend"):
            if role not in state["todo"]:  # it already worked from an earlier contract
                state["todo"].append(role)
                state["feedback"][role] = ("The contract has changed since you finished. "
                                           "Update your work to match it.")
        self._log(run_id, state, "human", "approved the design", {})
        self._next(run_id, state)

    def approve_ticket(self, run_id):
        """Save the PM's draft as a real ticket. This never starts a run."""
        state = self._load(run_id)
        if state["status"] != "ticket":
            raise ValueError(f"Run {run_id} is {state['status']}, so no ticket needs approval.")
        # Checked again, because you may have edited the draft yourself.
        result = self._check_ticket(run_id, state)
        if not result.ok:
            raise ValueError(f"The draft isn't ready:\n{result.output}")
        target, draft = self.ticket_dir(state["ticket"]), self.workspace(run_id) / "draft"
        if target.exists():
            raise ValueError(f"tickets/{state['ticket']}/ already exists.")
        target.mkdir(parents=True)
        for name in ("ticket.md", "requires.txt"):
            if (draft / name).is_file():
                shutil.copy(draft / name, target / name)
        state.update(status="approved", reason="")
        self._log(run_id, state, "human", "approved the ticket", {})

    def resume(self, run_id, add_budget=0.0):
        """Continue after a crash, a failed call or a budget stop."""
        state = self._load(run_id)
        if state["status"] not in ("running", "escalated"):
            raise ValueError(f"Run {run_id} is {state['status']}, so it can't be resumed.")
        if state["stuck"]:
            raise ValueError("This run is out of attempts. Use `answer` to guide another one.")
        state["budget_usd"] += add_budget
        state.update(status="running", reason="")
        self._log(run_id, state, "human", "resumed", {"add_budget": add_budget})

    def approve(self, run_id):
        state = self.store.load(run_id)
        if state["status"] != "ready":
            raise ValueError(f"Run {run_id} is {state['status']}, not ready for approval.")
        work = self.workspace(run_id)
        if fingerprint(work) != state["fingerprint"]:
            raise ValueError("The files changed after they were tested. Start a new run.")
        # Runs from before this check existed started from an empty app/.
        if fingerprint(self.root / "app") != state.get("base", hashlib.sha256().hexdigest()):
            raise ValueError("app/ has changed since this run started, so approving it would "
                             "overwrite newer work. Start a new run.")
        for folder in FOLDERS:
            target = self.root / "app" / folder
            if not (work / folder).is_dir():  # a run from before this folder existed
                continue
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(work / folder, target, ignore=shutil.ignore_patterns("__pycache__"))
        state["status"] = "approved"
        self._log(run_id, state, "human", "approved", {"copied_to": "app/"})

    def advance(self, run_id):
        """Run until the ticket is ready, needs you, or has to stop."""
        while (state := self._load(run_id))["status"] == "running":
            getattr(self, "_" + state["stage"])(run_id, state)
        return state

    # Stages ----------------------------------------------------------------

    def _plan(self, run_id, state):
        self._develop(run_id, state)

    def _ticket(self, run_id, state):
        """Code checks the ticket's form. Whether it's the right ticket is your call."""
        if self._judge(run_id, state, "ticket check", self._check_ticket(run_id, state), "pm"):
            self._stop(run_id, state, "ticket", "The ticket is ready for you to read.")

    def _design(self, run_id, state):
        self._develop(run_id, state)

    def _contract(self, run_id, state):
        scenes = (self.ticket_dir(state["ticket"]) / "scenes.txt").read_text("utf-8").splitlines()
        result = checks.check_contract(self.workspace(run_id), scenes)
        if self._judge(run_id, state, "contract check", result, "architect"):
            self._stop(run_id, state, "design", "The design is ready for you to read.")

    def _build(self, run_id, state):
        self._develop(run_id, state)

    def _unit(self, run_id, state):
        result = self._run(run_id, state, self.workspace(run_id) / "tests")
        if self._judge(run_id, state, "unit tests", result, self._builder(state)):
            self._next(run_id, state)

    def _replay(self, run_id, state):
        """Does the backend do what the contract says?"""
        result = self._run(run_id, state, checks.REPLAY)
        if self._judge(run_id, state, "contract tests", result, "backend"):
            self._next(run_id, state)

    def _frontend(self, run_id, state):
        self._develop(run_id, state)

    def _page(self, run_id, state):
        """Does the page work with an API that does exactly what the contract says?"""
        result = self._run(run_id, state, self._feedback_tests(state), "fake")
        if self._judge(run_id, state, "page tests with a fake API", result, "frontend"):
            self._next(run_id, state)

    def _together(self, run_id, state):
        """Both halves follow the contract. If they still don't fit, the contract has a gap."""
        blamed = "architect" if state["mode"] == "team" else self._builder(state)
        result = self._run(run_id, state, self._feedback_tests(state), "real")
        if self._judge(run_id, state, "page tests with the real API", result, blamed):
            self._next(run_id, state)

    def _review(self, run_id, state):
        handoff = self._ask(run_id, state)
        if handoff and handoff.status == "approved":
            self._next(run_id, state)
        elif handoff:
            notes = "\n".join([handoff.summary, *(f"- {e}" for e in handoff.evidence)])
            self._send_back(run_id, state, self._fixer(state, handoff),
                            f"The reviewer requested changes:\n{notes}")

    def _security(self, run_id, state):
        handoff = self._ask(run_id, state)
        if handoff and handoff.status == "approved":
            self._next(run_id, state)
        elif handoff:
            notes = "\n".join([handoff.summary, *(f"- {e}" for e in handoff.evidence)])
            self._send_back(run_id, state, self._fixer(state, handoff),
                            f"The security reviewer requested changes:\n{notes}")

    def _qa(self, run_id, state):
        if self._ask(run_id, state):
            result = self._run(run_id, state, self.workspace(run_id) / "qa")
            if self._judge(run_id, state, "QA tests", result, self._builder(state)):
                self._next(run_id, state)

    def _acceptance(self, run_id, state):
        result = self._run(run_id, state, self._feedback_tests(state))
        if self._judge(run_id, state, "acceptance tests", result, self._builder(state)):
            self._next(run_id, state)

    def _final(self, run_id, state):
        """Score once with held-out tests. The output is for you, never for an agent."""
        work = self.workspace(run_id)
        server = "real" if self.sample(state["ticket"]) else ""  # allows browser tests
        result = self._run(run_id, state, self.ticket_dir(state["ticket"]) / "final", server)
        state["final"] = {"passed": result.passed, "total": result.total, "ok": result.ok}
        state["fingerprint"] = fingerprint(work)
        state["status"] = "ready"
        self._log(run_id, state, "tests", "scored", state["final"] | {"output": result.output})

    # Helpers ---------------------------------------------------------------

    def workspace(self, run_id):
        return self.root / "runs" / run_id

    def ticket_dir(self, ticket):
        return self.root / "tickets" / ticket

    def sample(self, ticket):
        """The bracket to try the app with. Tickets without one use the newest there is."""
        own = self.ticket_dir(ticket) / "sample.json"
        if own.is_file():
            return own
        if not (self.root / "app" / "web" / "index.html").is_file():
            return None  # there is no page yet, so nothing needs a sample
        return max((self.root / "tickets").glob("*/sample.json"), default=None,
                   key=lambda path: (len(path.parent.name), path.parent.name))

    def _check_ticket(self, run_id, state):
        return checks.check_ticket(self.workspace(run_id) / "draft", state["ticket"],
                                   self.root / "app")

    def _load(self, run_id):
        """Load a run's state, filling in what runs from before the web flow don't have."""
        state = self.store.load(run_id)
        if "flow" not in state:
            stuck = "backend" if state["reason"].startswith("Out of attempts") else ""
            state |= {"flow": "code", "attempts": {"backend": state["attempt"]}, "stuck": stuck,
                      "todo": ["backend"] if state["stage"] == "build" else [],
                      "feedback": {"backend": state["feedback"]} if state["feedback"] else {}}
        return state

    def _feedback_tests(self, state):
        return self.ticket_dir(state["ticket"]) / "feedback"

    def _run(self, run_id, state, tests, server=""):
        options = {}
        if sample := self.sample(state["ticket"]):
            options = {"sample": sample, "server": server, "timeout": 180}
        return checks.run_tests(self.workspace(run_id), tests, **options)

    def _builder(self, state):
        """The agent that writes the Python code."""
        return "fullstack" if (state["flow"], state["mode"]) == ("web", "solo") else "backend"

    def _fixer(self, state, handoff):
        """Reviewers suggest who should fix a problem. Only accept someone who can."""
        return handoff.send_to if handoff.send_to in state["attempts"] else self._builder(state)

    def _develop(self, run_id, state):
        """Let an agent that produces files do its work, unless nothing changed for it."""
        role = self._builder(state) if state["stage"] == "build" else AGENT_FOR[state["stage"]]
        if role not in state["todo"]:
            self._next(run_id, state)
        elif handoff := self._ask(run_id, state):
            if handoff.status == "contract_problem":
                notes = "\n".join([handoff.summary, *(f"- {e}" for e in handoff.evidence)])
                self._send_back(run_id, state, "architect",
                                f"The {role} agent can't work from the contract:\n{notes}")
            else:
                state["todo"].remove(role)
                state["feedback"].pop(role, None)
                self._next(run_id, state)

    def _ask(self, run_id, state):
        """Call the agent for this stage. Returns None if the run has to pause."""
        role = self._builder(state) if state["stage"] == "build" else AGENT_FOR[state["stage"]]
        attempt = state["attempts"].get(role, state["attempt"])
        remaining = state["budget_usd"] - state["cost_usd"]
        if remaining <= 0.01:
            self._stop(run_id, state, "escalated", "Out of budget. Use `resume --add-budget`.")
            return None
        work = self.workspace(run_id)
        # The reviewer and QA judge the work itself, not the developer's account of it.
        before = fingerprint(work)
        self.on_event({"actor": role, "kind": "working", "data": {"attempt": attempt},
                       "cost_usd": 0.0})
        result = self.runner.run(role, self._prompt(role, state), work, remaining)
        state["cost_usd"] = round(state["cost_usd"] + result.cost_usd, 6)
        if result.handoff is None:
            self._log(run_id, state, role, "failed",
                      {"error": result.error, "turns": result.turns}, result.cost_usd)
            self._stop(run_id, state, "escalated", f"The {role} agent failed: {result.error}")
            return None
        data = result.handoff.to_dict() | {"turns": result.turns, "attempt": attempt,
                                           "changed_files": fingerprint(work) != before}
        self._log(run_id, state, role, "handoff", data, result.cost_usd)
        pauses = ("question", "blocked", *(() if "architect" in state["attempts"]
                                           else ("contract_problem",)))
        if result.handoff.status in pauses:
            state["asked"] = "\n".join([f"The {role} agent asked: {result.handoff.summary}",
                                        *(f"  {e}" for e in result.handoff.evidence)])
            self._stop(run_id, state, "waiting",
                       f"{role} ({result.handoff.status}): {result.handoff.summary}")
            return None
        return result.handoff

    def _prompt(self, role, state):
        parts = [f"Work on ticket {state['ticket']}. Read TICKET.md first."]
        if role == "pm":
            parts = [f"Plan ticket {state['ticket']}. The product owner's request:\n\n"
                     f"{state['request']}"]
        if feedback := state["feedback"].get(role):
            parts.append("The files from your previous attempt are still here. They came back "
                         f"with this feedback:\n\n{feedback}")
        if state["answers"]:
            parts.append("Answers and guidance from the product owner:\n"
                         + "\n".join(f"- {a}" for a in state["answers"]))
        return "\n\n".join(parts)

    def _judge(self, run_id, state, name, result, blamed):
        """Log a test result. On failure, send the run back to the agent to blame."""
        self._log(run_id, state, "tests", "passed" if result.ok else "failed",
                  {"suite": name, "passed": result.passed, "total": result.total,
                   "output": result.output})
        if not result.ok:
            self._send_back(run_id, state, blamed, f"The {name} failed:\n\n{result.output}")
        return result.ok

    def _send_back(self, run_id, state, role, feedback):
        state["feedback"][role] = feedback
        if state["attempts"][role] >= state["max_attempts"]:
            state["stuck"] = role
            self._stop(run_id, state, "escalated", f"Out of attempts: the {role} agent has used "
                       f"{state['attempts'][role]}. {feedback.splitlines()[0]}")
            return
        self._count(state, role)
        self._reopen(state, role)
        self._go(run_id, state, state["stage"])

    def _count(self, state, role):
        state["attempts"][role] += 1
        state["attempt"] = max(state["attempts"].values())

    def _reopen(self, state, role, feedback=""):
        """Give an agent more work to do, and return to its stage."""
        if feedback:
            state["feedback"][role] = feedback
        if role not in state["todo"]:
            state["todo"].append(role)
        state["stage"] = STAGE_OF[role]

    def _next(self, run_id, state):
        flow = FLOWS[state["flow"], state["mode"]]
        self._go(run_id, state, flow[flow.index(state["stage"]) + 1])

    def _go(self, run_id, state, stage):
        state["stage"] = stage
        self._log(run_id, state, "orchestrator", "moved", {"to": stage, "attempt": state["attempt"]})

    def _stop(self, run_id, state, status, reason):
        state.update(status=status, reason=reason)
        self._log(run_id, state, "orchestrator", status, {"reason": reason})

    def _log(self, run_id, state, actor, kind, data, cost_usd=0.0):
        self.store.record(run_id, state, actor, kind, data, cost_usd)
        self.on_event({"actor": actor, "kind": kind, "data": data, "cost_usd": cost_usd})
