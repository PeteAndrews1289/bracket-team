"""Command line for the team. Run `python -m team --help`."""
import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from . import checks
from .orchestrator import MODES, Orchestrator
from .store import Store

ROOT = Path(__file__).resolve().parent.parent


def describe(event):
    actor, kind, data = event["actor"], event["kind"], event["data"]
    if kind == "working":
        text = f"working (attempt {data['attempt']})..."
    elif kind == "handoff":
        text = "\n".join([f"{data['status']}: {data['summary']}",
                          *(f"{'':15}- {e}" for e in data["evidence"])])
    elif actor == "tests" and kind != "scored":
        text = f"{data['suite']} {kind} ({data['passed']}/{data['total']})"
    elif kind == "scored":
        text = f"held-out score {data['passed']}/{data['total']}"
    elif kind == "moved":
        text = f"-> {data['to']}"
    else:
        detail = data.get("reason") or data.get("error") or data.get("text") or ""
        text = f"{kind} {detail}".strip()
    cost = f"  [${event['cost_usd']:.3f}]" if event["cost_usd"] else ""
    return f"{actor:<13}  {text}{cost}"


def summary(run_id, state):
    lines = [f"\nRun {run_id}: {state['status']} after {state['attempt']} attempt(s), "
             f"${state['cost_usd']:.2f} of ${state['budget_usd']:.2f} used"]
    if state["reason"]:
        lines.append(state["reason"])
    if state["status"] == "ready":
        score = state["final"]
        lines.append(f"Held-out tests: {score['passed']}/{score['total']}")
        lines.append(f"Look at runs/{run_id}/, then approve with: python -m team approve {run_id}")
        if (ROOT / "runs" / run_id / "web" / "index.html").is_file():
            lines.append(f"Try the page yourself first with: python -m team preview {run_id}")
    elif state["status"] == "design":
        lines.append(f"Read runs/{run_id}/contract/api.json, then either:\n"
                     f"  python -m team approve-design {run_id}\n"
                     f'  python -m team answer {run_id} "what to change"')
    elif state["status"] == "ticket":
        lines.append(f"Read runs/{run_id}/draft/ticket.md, starting with Assumptions. You can "
                     f"edit it yourself. Then either:\n"
                     f"  python -m team approve-ticket {run_id}\n"
                     f'  python -m team answer {run_id} "what to change"')
    elif state["reason"].startswith("Out of budget"):
        lines.append(f"Continue with: python -m team resume {run_id} --add-budget 1")
    elif state["status"] in ("waiting", "escalated"):
        lines.append(f'Reply with: python -m team answer {run_id} "your answer"')
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="team", description="A small team of coding agents.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="scripted agents, real tests; free, no API key")
    run = commands.add_parser("run", help="work on a ticket with live agents (costs money)")
    run.add_argument("ticket")
    run.add_argument("--mode", choices=MODES, default="team",
                     help="solo uses one agent and no reviews, for comparison")
    run.add_argument("--budget", type=float, default=5.0, help="dollar cap (default 5)")
    run.add_argument("--attempts", type=int, default=3)
    plan = commands.add_parser("plan", help="turn a request into a ticket (costs money)")
    plan.add_argument("ticket", help="an unused id, such as BP-6")
    plan.add_argument("request", help="what you want, in your own words")
    plan.add_argument("--budget", type=float, default=1.0, help="dollar cap (default 1)")
    answer = commands.add_parser("answer", help="answer a question or guide a stuck run")
    answer.add_argument("run_id")
    answer.add_argument("text")
    resume = commands.add_parser("resume", help="continue after a crash or budget stop")
    resume.add_argument("run_id")
    resume.add_argument("--add-budget", type=float, default=0.0)
    preview = commands.add_parser("preview", help="open a web run's app on this computer")
    preview.add_argument("run_id")
    preview.add_argument("--port", type=int, default=8000)
    for name, text in (("approve-design", "accept a design and continue with live agents"),
                       ("approve-ticket", "save a planned ticket in tickets/"),
                       ("approve", "copy a finished run into app/"), ("show", "print a run's log")):
        commands.add_parser(name, help=text).add_argument("run_id")
    commands.add_parser("list", help="compare all runs")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    def show(event):
        print(describe(event), flush=True)

    if args.command == "demo":
        from .demo import ScriptedRunner
        with tempfile.TemporaryDirectory(prefix="team-demo-") as tmp:
            shutil.copytree(ROOT / "tickets", Path(tmp) / "tickets")
            team = Orchestrator(tmp, Store(Path(tmp) / "runs" / "team.db"), ScriptedRunner(), show)
            state = team.advance(team.start("BP-1"))
            print(f"\nDemo finished: {state['status']}, held-out tests "
                  f"{state['final']['passed']}/{state['final']['total']}. Nothing was saved.")
        return 0

    store = Store(ROOT / "runs" / "team.db")
    try:
        if args.command == "list":
            for r in store.runs():
                score = f"{r['final']['passed']}/{r['final']['total']}" if r["final"] else "-"
                print(f"{r['id']}  {r['ticket']:<6} {r['mode']:<5} {r['status']:<10} "
                      f"attempts {r['attempt']}  held-out {score:<6} ${r['cost_usd']:.2f}")
            return 0
        if args.command == "show":
            store.load(args.run_id)
            for event in store.events(args.run_id):
                print(event["at"][11:19], describe(event))
                if event["actor"] == "tests" and event["kind"] == "failed":
                    print(event["data"]["output"])
            return 0
        if args.command == "approve":
            Orchestrator(ROOT, store, None, show).approve(args.run_id)
            return 0
        if args.command == "approve-ticket":
            Orchestrator(ROOT, store, None, show).approve_ticket(args.run_id)
            ticket = store.load(args.run_id)["ticket"]
            print(f"\nSaved in tickets/{ticket}/. It needs tests in feedback/ and final/ "
                  "before the team can build it.")
            return 0
        if args.command == "preview":
            state = store.load(args.run_id)
            sample = Orchestrator(ROOT, store, None).sample(state["ticket"])
            work = ROOT / "runs" / args.run_id
            if not sample or not (work / checks.PACKAGE / "web.py").is_file():
                raise ValueError(f"Run {args.run_id} has no web app to preview.")
            return checks.preview(work, sample, args.port)
        from .claude_agents import ClaudeRunner
        team = Orchestrator(ROOT, store, ClaudeRunner(ROOT), show)
        if args.command == "plan":
            run_id = team.plan(args.ticket, args.request, budget_usd=args.budget)
        elif args.command == "run":
            run_id = team.start(args.ticket, args.mode, args.attempts, args.budget)
        else:
            run_id = args.run_id
            if args.command == "answer":
                team.answer(run_id, args.text)
            elif args.command == "approve-design":
                team.approve_design(run_id)
            else:
                team.resume(run_id, args.add_budget)
        print(summary(run_id, team.advance(run_id)))
        return 0
    except (KeyError, ValueError, RuntimeError) as exc:
        print(exc.args[0], file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
