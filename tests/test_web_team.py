"""Tests for the web flow, using scripted agents. Tests, servers and browser are real."""
import json
import shutil
from copy import deepcopy
from pathlib import Path

import pytest
from bp5_reference import INDEX, WEB_PY, contract

from team import checks
from team.claude_agents import refusal
from team.handoff import AgentResult, Handoff
from team.orchestrator import Orchestrator
from team.store import Store
from team.webkit import story

ROOT = Path(__file__).resolve().parent.parent
SCENES = (ROOT / "tickets" / "BP-5" / "scenes.txt").read_text().splitlines()
UNIT = "from bracket_pool.web import create_app\ndef test_it(): assert create_app\n"


class Team:
    """Each role plays a list of files or handoffs, repeating the last one."""

    def __init__(self, **plays):
        self.plays = {"architect": [contract()], "backend": [WEB_PY], "frontend": [INDEX]} | plays
        self.calls, self.prompts = [], []

    def run(self, role, prompt, work, budget):
        self.calls.append(role)
        self.prompts.append((role, prompt))
        plays = self.plays.get(role, [None])
        play = plays.pop(0) if len(plays) > 1 else plays[0]
        if isinstance(play, Handoff):
            return AgentResult(play, 0.01, 1)
        if role == "architect":
            (work / "contract" / "api.json").write_text(json.dumps(play), encoding="utf-8")
        if role in ("backend", "fullstack"):
            (work / "bracket_pool" / "web.py").write_text(play, encoding="utf-8")
            (work / "tests" / "test_web.py").write_text(UNIT, encoding="utf-8")
        if role == "frontend":
            (work / "web" / "index.html").write_text(play, encoding="utf-8")
        if role == "fullstack":
            (work / "web" / "index.html").write_text(INDEX, encoding="utf-8")
        if role == "qa":
            (work / "qa" / "test_web_qa.py").write_text(UNIT, encoding="utf-8")
        status = "approved" if role in ("reviewer", "security") else "done"
        return AgentResult(Handoff(status, "Finished."), 0.01, 1)

    def last_prompt(self, role):
        return [p for r, p in self.prompts if r == role][-1]


@pytest.fixture
def make(tmp_path, monkeypatch):
    shutil.copytree(ROOT / "tickets", tmp_path / "tickets")
    for name in ("bracket_pool", "tests"):
        # The app as it was before BP-5: later work would be tested against the scripted page.
        shutil.copytree(ROOT / "app" / name, tmp_path / "app" / name, ignore=shutil.ignore_patterns(
            "__pycache__", "web.py", "storage.py", "test_web.py", "test_storage.py"))

    def build(runner, final=False, **options):
        if not final:  # the held-out browser tests are slow, and checked elsewhere
            real = checks.run_tests
            monkeypatch.setattr(checks, "run_tests", lambda work, tests, *a, **k: (
                checks.CheckResult(True, 1, 1, "") if tests.name == "final"
                else real(work, tests, *a, **k)))
        team = Orchestrator(tmp_path, Store(tmp_path / "runs" / "team.db"), runner)
        run_id = team.start("BP-5", **options)
        return team, run_id, team.advance(run_id)

    return build


def finish(team, run_id):
    team.approve_design(run_id)
    return team.advance(run_id)


def test_design_waits_for_you_then_everyone_builds(make):
    runner = Team()
    team, run_id, state = make(runner, final=True)
    assert state["status"] == "design" and runner.calls == ["architect"]
    with pytest.raises(ValueError):
        team.approve(run_id)
    state = finish(team, run_id)
    assert state["status"] == "ready" and state["final"]["ok"]
    assert runner.calls == ["architect", "backend", "frontend", "reviewer", "security", "qa"]
    team.approve(run_id)
    assert (team.root / "app" / "web" / "index.html").is_file()
    assert (team.root / "app" / "bracket_pool" / "scoring.py").is_file()


def test_you_can_ask_for_a_different_design(make):
    runner = Team()
    team, run_id, _ = make(runner)
    team.answer(run_id, "Use fewer endpoints.")
    state = team.advance(run_id)
    assert state["status"] == "design" and runner.calls == ["architect"] * 2
    assert "Use fewer endpoints." in runner.last_prompt("architect")
    assert state["attempts"]["architect"] == 1  # changing your mind isn't a failure


def test_unusable_contract_goes_back_before_you_see_it(make):
    bad = contract()
    del bad["story"][-1]
    runner = Team(architect=[bad, contract()])
    _, _, state = make(runner)
    assert state["status"] == "design" and runner.calls == ["architect"] * 2
    assert "exactly these scenes" in runner.last_prompt("architect")


def test_backend_that_breaks_the_contract_fixes_it_alone(make):
    runner = Team(backend=[WEB_PY.replace('{"missing": [p', '{"gaps": [p'), WEB_PY])
    team, run_id, _ = make(runner)
    state = finish(team, run_id)
    assert state["status"] == "ready"
    assert runner.calls[:4] == ["architect", "backend", "backend", "frontend"]
    assert "contract tests failed" in runner.last_prompt("backend")
    assert '"gaps"' in runner.last_prompt("backend")


def test_page_that_breaks_the_contract_is_the_frontends_problem(make):
    runner = Team(frontend=[INDEX.replace("{ picks });", "{ choices: picks });"), INDEX])
    team, run_id, _ = make(runner)
    state = finish(team, run_id)
    assert state["status"] == "ready"
    assert runner.calls[:4] == ["architect", "backend", "frontend", "frontend"]
    assert "but the contract's story has" in runner.last_prompt("frontend")


def test_parts_that_only_fail_together_go_to_the_architect(make):
    # Browsers send an Origin header that the contract never mentioned.
    strict = WEB_PY.replace("        if now() >= deadline:", '''        if "origin" in request.headers:
            return error(403, "Not from a browser.")
        if now() >= deadline:''')
    runner = Team(backend=[strict, WEB_PY])
    team, run_id, _ = make(runner)
    state = finish(team, run_id)
    assert state["status"] == "design" and runner.calls[-1] == "architect"
    assert "page tests with the real API failed" in runner.last_prompt("architect")
    state = finish(team, run_id)
    assert state["status"] == "ready"
    assert "contract has changed" in runner.last_prompt("backend")


def test_developer_can_reject_the_contract(make):
    problem = Handoff("contract_problem", "There is no way to load the picks.")
    runner = Team(frontend=[problem, INDEX])
    team, run_id, _ = make(runner)
    state = finish(team, run_id)
    assert state["status"] == "design"
    assert "no way to load the picks" in runner.last_prompt("architect")


def test_reviewer_chooses_who_fixes_it_and_others_are_not_asked_again(make):
    runner = Team(reviewer=[Handoff("changes_requested", "Errors are hidden.", [], "frontend"),
                            None])
    team, run_id, _ = make(runner)
    state = finish(team, run_id)
    assert state["status"] == "ready"
    assert runner.calls == ["architect", "backend", "frontend", "reviewer", "frontend",
                            "reviewer", "security", "qa"]


def test_each_agent_has_its_own_attempts(make):
    broken = INDEX.replace("{ picks });", "{ choices: picks });")
    runner = Team(frontend=[broken, broken, INDEX],
                  backend=[WEB_PY.replace("201)", "200)"), WEB_PY])
    team, run_id, _ = make(runner, max_attempts=2)
    state = finish(team, run_id)
    assert state["status"] == "escalated" and "frontend agent has used 2" in state["reason"]
    assert state["attempts"] == {"architect": 1, "backend": 2, "frontend": 2}
    team.answer(run_id, "Copy the body from the story.")
    assert team.advance(run_id)["status"] == "ready"


def test_solo_uses_one_agent_and_no_contract(make):
    runner = Team(fullstack=[WEB_PY])
    _, _, state = make(runner, mode="solo")
    assert state["status"] == "ready" and runner.calls == ["fullstack"]


@pytest.mark.parametrize("break_it,message", [
    (lambda c: c.pop("endpoints"), "structure"),
    (lambda c: c.update(story="none"), "structure"),
    (lambda c: c["endpoints"][0].update(path="/api/{id}"), "no parameters"),
    (lambda c: c["story"][0]["reads"].pop("/api/state"), "must include /api/state"),
    (lambda c: c["story"][1]["response"].update(status=299), "status 299"),
    (lambda c: c["story"][1]["request"].update(path="/api/other"), "not in `endpoints`"),
])
def test_contract_check_explains_problems(break_it, message):
    data = deepcopy(contract())
    break_it(data)
    assert message in " ".join(story.problems(data, SCENES))


@pytest.mark.parametrize("tool,data,allowed", [
    ("Read", {"file_path": "contract/api.json"}, True),
    ("Grep", {"pattern": "x", "path": "web"}, True),
    ("Write", {"file_path": "web/app.js"}, True),
    ("Read", {"file_path": "bracket_pool/web.py"}, False),
    ("Read", {"file_path": "BRACKET_POOL/web.py"}, False),
    ("Read", {"file_path": "web/../bracket_pool/web.py"}, False),
    ("Grep", {"pattern": "x"}, False),
    ("Glob", {"pattern": "**/*.py"}, False),
    ("Glob", {"pattern": "*", "path": "bracket_pool"}, False),
    ("Write", {"file_path": "contract/api.json"}, False),
])
def test_frontend_cannot_see_the_python_code(tmp_path, tool, data, allowed):
    for folder in ("bracket_pool", "web", "contract"):
        (tmp_path / folder).mkdir()
    assert (refusal(tmp_path, ["web"], tool, data, ["bracket_pool"]) == "") is allowed
