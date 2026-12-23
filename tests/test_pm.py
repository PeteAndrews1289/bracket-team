"""Tests for planning a ticket, using a scripted PM. No API calls."""
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from team import __main__ as cli
from team import checks, demo
from team.claude_agents import refusal
from team.handoff import AgentResult, Handoff
from team.orchestrator import Orchestrator
from team.store import Store

ROOT = Path(__file__).resolve().parent.parent
REQUEST = "Picks should survive a restart"
GOOD = """# BP-6: Keep picks

As a member, I want my picks kept, so that a restart doesn't lose them.

## Acceptance criteria

### Saving
1. Picks are kept.
   - Even these.

```python
## Not a heading
```

### Loading
2. Picks come back.

## Assumptions

None.

## Out of scope

Backups.
"""


class ScriptedPM(demo.ScriptedRunner):
    """Plays back one step per call: a Handoff, or the text of a draft to write."""

    def __init__(self, *steps):
        super().__init__([demo.CORRECT])
        self.steps = list(steps)

    def _pm(self, work):
        self.files = sorted(p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file())
        step = self.steps.pop(0)
        if isinstance(step, Handoff):
            return step
        (work / "draft" / "ticket.md").write_text(step, encoding="utf-8")
        (work / "draft" / "requires.txt").write_text("bracket_pool/picks.py\n", encoding="utf-8")
        return Handoff("done", "Drafted.", [])


@pytest.fixture
def make(tmp_path):
    shutil.copytree(ROOT / "tickets", tmp_path / "tickets",
                    ignore=lambda folder, names: [n for n in names if n == "BP-6"])
    for file, text in (("bracket_pool/picks.py", demo.CORRECT), ("bracket_pool/__init__.py", ""),
                       ("tests/test_picks.py", demo.UNIT_TESTS), ("qa/test_qa.py", demo.QA_TESTS)):
        path = tmp_path / "app" / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    store = Store(tmp_path / "runs" / "team.db")
    return lambda runner: Orchestrator(tmp_path, store, runner)


def test_draft_waits_for_you_then_becomes_a_ticket(make):
    team = make(ScriptedPM(GOOD))
    run_id = team.plan("BP-6", REQUEST)
    assert team.advance(run_id)["status"] == "ticket"
    assert not team.ticket_dir("BP-6").exists()
    team.approve_ticket(run_id)
    assert (team.ticket_dir("BP-6") / "ticket.md").read_text("utf-8") == GOOD
    assert (team.ticket_dir("BP-6") / "requires.txt").is_file()
    assert team.store.load(run_id)["status"] == "approved"
    # Nothing runs until there are tests to check the work with.
    with pytest.raises(ValueError, match="has no tests"):
        team.start("BP-6")


def test_pm_never_sees_tests(make):
    runner = ScriptedPM(GOOD)
    team = make(runner)
    team.advance(team.plan("BP-6", REQUEST))
    assert "bracket_pool/picks.py" in runner.files and "past_tickets/BP-5.md" in runner.files
    assert not [f for f in runner.files if "test" in f.replace("past_tickets", "")]


def test_answers_come_back_with_their_questions(make):
    runner = ScriptedPM(Handoff("question", "Two things.", ["1. Stay signed in?", "2. For ever?"]),
                        GOOD)
    team = make(runner)
    run_id = team.plan("BP-6", REQUEST)
    assert team.advance(run_id)["status"] == "waiting"
    team.answer(run_id, "1 yes, 2 no")
    state = team.advance(run_id)
    assert (state["status"], state["attempt"]) == ("ticket", 1)
    prompt = runner.prompts[-1][1]
    assert all(t in prompt for t in (REQUEST, "1. Stay signed in?", "2. For ever?", "1 yes, 2 no"))


def test_you_can_ask_for_changes_without_using_an_attempt(make):
    changed = GOOD.replace("Backups.", "Backups and exports.")
    runner = ScriptedPM(GOOD, changed)
    team = make(runner)
    run_id = team.plan("BP-6", REQUEST)
    team.advance(run_id)
    team.answer(run_id, "Exports are out of scope too")
    assert team.advance(run_id)["attempt"] == 1
    assert "Exports are out of scope too" in runner.prompts[-1][1]
    team.approve_ticket(run_id)
    assert "exports" in (team.ticket_dir("BP-6") / "ticket.md").read_text("utf-8")


def test_badly_formed_draft_goes_back_before_you_see_it(make):
    runner = ScriptedPM(GOOD.replace("## Assumptions", "## Notes"), GOOD)
    team = make(runner)
    state = team.advance(team.plan("BP-6", REQUEST))
    assert (state["status"], state["attempt"]) == ("ticket", 2)
    assert "`## Assumptions` is missing" in runner.prompts[-1][1]


def test_your_own_edits_are_checked_too(make):
    team = make(ScriptedPM(GOOD))
    run_id = team.plan("BP-6", REQUEST)
    with pytest.raises(ValueError):
        team.approve_ticket(run_id)  # not drafted yet
    team.advance(run_id)
    draft = team.workspace(run_id) / "draft" / "ticket.md"
    draft.write_text("oops", encoding="utf-8")
    with pytest.raises(ValueError, match="isn't ready"):
        team.approve_ticket(run_id)
    assert not team.ticket_dir("BP-6").exists()


@pytest.mark.parametrize("ticket,request_text", [
    ("BP-5", REQUEST), ("../BP-6", REQUEST), ("bp6", REQUEST), ("BP-6", "  ")])
def test_bad_plans_are_refused(make, ticket, request_text):
    with pytest.raises(ValueError):
        make(None).plan(ticket, request_text)


@pytest.mark.parametrize("old,new,message", [
    ("BP-6: Keep", "BP-7: Keep", "first line"),
    ("2. Picks", "3. Picks", "numbered"),
    ("1. Picks are kept.", "Picks are kept.", "numbered"),
    ("Backups.", "", "Out of scope"),
])
def test_ticket_check_explains_problems(tmp_path, old, new, message):
    (tmp_path / "ticket.md").write_text(GOOD.replace(old, new), encoding="utf-8")
    result = checks.check_ticket(tmp_path, "BP-6", tmp_path)
    assert not result.ok and message in result.output


@pytest.mark.parametrize("file", ["bracket_pool/nope.py", "../outside.py"])
def test_ticket_can_only_build_on_files_in_the_app(tmp_path, file):
    app, draft = tmp_path / "app", tmp_path / "draft"
    app.mkdir()
    draft.mkdir()
    (tmp_path / "outside.py").write_text("")
    (draft / "ticket.md").write_text(GOOD, encoding="utf-8")
    assert checks.check_ticket(draft, "BP-6", app).ok
    (draft / "requires.txt").write_text(file)
    assert file in checks.check_ticket(draft, "BP-6", app).output


def test_finished_tickets_would_pass_the_numbering_rule():
    # The PM is told to copy their style, so the check has to accept it.
    for path in (ROOT / "tickets").glob("*/ticket.md"):
        output = checks.check_ticket(path.parent, path.parent.name, ROOT / "app").output
        assert "numbered" not in output and "first line" not in output, path


def test_pm_can_only_write_the_draft(tmp_path):
    assert not refusal(tmp_path, ["draft"], "Write", {"file_path": "draft/ticket.md"})
    assert refusal(tmp_path, ["draft"], "Write", {"file_path": "past_tickets/BP-1.md"})


def test_command_line_saves_the_ticket_without_a_key(make, monkeypatch, capsys):
    team = make(ScriptedPM(GOOD))
    run_id = team.plan("BP-6", REQUEST)
    state = team.advance(run_id)
    assert f"approve-ticket {run_id}" in cli.summary(run_id, state)
    monkeypatch.setattr(cli, "ROOT", team.root)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(sys.stdout, "reconfigure", lambda **k: None, raising=False)
    assert cli.main(["approve-ticket", run_id]) == 0
    assert "needs tests" in capsys.readouterr().out


# Work on an app that already has a page ------------------------------------------

def test_python_ticket_gets_the_sample_once_there_is_a_page(make):
    team = make(ScriptedPM())
    assert team.sample("BP-4") is None
    (team.root / "app" / "web").mkdir()
    (team.root / "app" / "web" / "index.html").write_text("<p>hi</p>")
    unit = team.root / "app" / "tests" / "test_sample.py"
    unit.write_text("from pathlib import Path\ndef test_it():\n"
                    "    root = Path(__file__).resolve().parent.parent\n"
                    "    assert (root / 'sample.json').is_file()\n"
                    "    assert (root / 'web' / 'index.html').is_file()\n")
    run_id = team.start("BP-1")
    state = team.advance(run_id)
    assert (state["flow"], state["status"], state["attempt"]) == ("code", "ready", 1)
    assert (team.workspace(run_id) / "sample.json").is_file()


APP = '''from pathlib import Path
from fastapi import FastAPI


def create_app(bracket, now, results, web_dir{extra}):
    app = FastAPI()
    @app.get("/visits")
    def visits():
        file = Path({folder}) / "visits.txt"
        count = int(file.read_text()) + 1 if file.exists() else 1
        file.write_text(str(count))
        return count
    return app
'''


@pytest.mark.parametrize("extra,folder,expected", [
    (", data_dir=None", "data_dir", ["1", "2"]),  # kept between restarts
    ("", "web_dir", ["1", "1"]),                  # an app that doesn't save anything
])
def test_preview_keeps_what_the_app_saves(tmp_path, extra, folder, expected):
    work = tmp_path / "work"
    for name in ("bracket_pool", "web"):
        (work / name).mkdir(parents=True)
    (work / "bracket_pool" / "__init__.py").write_text("")
    (work / "bracket_pool" / "web.py").write_text(APP.format(extra=extra, folder=folder))
    code = ("import sys; from pathlib import Path; from team import checks; "
            "checks.preview(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))")
    seen = []
    for _ in range(2):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, "-c", code, str(work),
                                   str(ROOT / "tickets" / "BP-5" / "sample.json"), str(port)],
                                  cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for attempt in range(100):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/visits") as reply:
                        seen.append(reply.read().decode())
                    break
                except OSError:
                    time.sleep(0.2)
        finally:
            stop(server)
    assert seen == expected


def stop(process):
    """Stop a preview and the server it started."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
    else:
        subprocess.run(["pkill", "-P", str(process.pid)])
        process.kill()
    process.wait(10)
