"""Tests for the orchestrator itself, using scripted agents. No API calls."""
import shutil
from pathlib import Path

import pytest

from team import checks, demo, handoff
from team.claude_agents import ClaudeRunner, refusal
from team.handoff import AgentResult, Handoff
from team.orchestrator import Orchestrator
from team.store import Store

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def make(tmp_path):
    shutil.copytree(ROOT / "tickets", tmp_path / "tickets")
    store = Store(tmp_path / "runs" / "team.db")
    return lambda runner: Orchestrator(tmp_path, store, runner)


def trail(team, run_id):
    return [(e["actor"], e["data"].get("status") or e["kind"]) for e in team.store.events(run_id)
            if e["kind"] not in ("moved", "started")]


def test_full_story_ends_ready_and_can_be_approved(make):
    team = make(demo.ScriptedRunner())
    run_id = team.start("BP-1")
    state = team.advance(run_id)
    assert (state["status"], state["attempt"]) == ("ready", 3)
    assert state["final"]["ok"]
    assert trail(team, run_id) == [
        ("backend", "done"), ("tests", "passed"), ("reviewer", "changes_requested"),
        ("backend", "done"), ("tests", "passed"), ("reviewer", "approved"),
        ("security", "approved"), ("qa", "done"), ("tests", "failed"),
        ("backend", "done"), ("tests", "passed"), ("reviewer", "approved"),
        ("security", "approved"), ("qa", "done"), ("tests", "passed"), ("tests", "passed"), ("tests", "scored")]
    assert not (team.root / "app").exists()
    team.approve(run_id)
    assert (team.root / "app" / "bracket_pool" / "picks.py").read_text("utf-8") == demo.CORRECT


def test_feedback_reaches_the_developer(make):
    runner = demo.ScriptedRunner()
    team = make(runner)
    team.advance(team.start("BP-1"))
    prompts = [p for role, p in runner.prompts if role == "backend"]
    assert "aren't checked against earlier ones" in prompts[1]
    assert "QA tests failed" in prompts[2] and "KeyError" in prompts[2]


def test_held_out_failures_are_never_sent_to_an_agent(make):
    # Passes the feedback tests, but fails on any bracket with more than ten games.
    flawed = demo.CORRECT.replace(
        "        if game_id not in checked:",
        "        if len(games) > 10: raise RuntimeError('secret')\n        if game_id not in checked:")
    runner = demo.ScriptedRunner([flawed])
    team = make(runner)
    state = team.advance(team.start("BP-1"))
    assert state["status"] == "ready" and not state["final"]["ok"]
    assert "secret" not in str(runner.prompts) and "secret" not in str(state["feedback"])


def test_security_rejection_goes_back_to_the_developer(make):
    class Suspicious(demo.ScriptedRunner):
        rejected = False

        def _security(self, work):
            if self.rejected:
                return super()._security(work)
            self.rejected = True
            return Handoff("changes_requested", "Late picks are accepted.", ["picks.py:1: attack"])

    runner = Suspicious([demo.CORRECT])
    team = make(runner)
    state = team.advance(team.start("BP-1"))
    assert (state["status"], state["attempt"]) == ("ready", 2)
    assert [role for role, _ in runner.prompts] == [
        "backend", "reviewer", "security", "backend", "reviewer", "security", "qa"]
    assert "security reviewer requested changes:\nLate picks are accepted.\n- picks.py:1: attack" \
        in runner.prompts[3][1]


def test_solo_mode_uses_one_agent(make):
    runner = demo.ScriptedRunner()
    team = make(runner)
    state = team.advance(team.start("BP-1", mode="solo"))
    assert {role for role, _ in runner.prompts} == {"backend"}
    assert (state["status"], state["attempt"]) == ("ready", 3)


def test_stops_after_the_attempt_limit_then_accepts_guidance(make):
    runner = demo.ScriptedRunner([demo.ELIMINATED_TEAM_CAN_ADVANCE] * 2 + [demo.CORRECT])
    team = make(runner)
    run_id = team.start("BP-1", max_attempts=2)
    state = team.advance(run_id)
    assert state["status"] == "escalated" and state["reason"].startswith("Out of attempts")
    with pytest.raises(ValueError):
        team.resume(run_id)
    team.answer(run_id, "Check each pick against its feeder games.")
    assert team.advance(run_id)["status"] == "ready"
    assert "Check each pick against its feeder games." in [p for role, p in runner.prompts if role == "backend"][-1]


class Fake:
    """Returns prepared results, then behaves like the scripted team."""

    def __init__(self, *results):
        self.results, self.then = list(results), demo.ScriptedRunner([demo.CORRECT])
        self.budgets = []

    def run(self, role, prompt, workspace, budget):
        self.budgets.append(budget)
        return self.results.pop(0) if self.results else self.then.run(role, prompt, workspace, budget)


def test_question_pauses_until_answered(make):
    runner = Fake(AgentResult(Handoff("question", "Are partial brackets allowed?")))
    team = make(runner)
    run_id = team.start("BP-1")
    state = team.advance(run_id)
    assert state["status"] == "waiting" and "partial brackets" in state["reason"]
    team.answer(run_id, "No, report each missing pick.")
    state = team.advance(run_id)
    assert (state["status"], state["attempt"]) == ("ready", 1)
    assert "No, report each missing pick." in runner.then.prompts[0][1]


def test_failed_call_still_counts_its_cost_and_can_resume(make):
    runner = Fake(AgentResult(None, 0.4, 3, "error_max_turns"))
    team = make(runner)
    run_id = team.start("BP-1")
    state = team.advance(run_id)
    assert state["status"] == "escalated" and state["cost_usd"] == 0.4
    team.resume(run_id)
    assert team.advance(run_id)["status"] == "ready"
    assert runner.budgets[1] == pytest.approx(4.6)


def test_budget_stops_the_run(make):
    runner = Fake(AgentResult(None, 1.0, 1, "stopped"))
    team = make(runner)
    run_id = team.start("BP-1", budget_usd=1.0)
    team.advance(run_id)
    team.resume(run_id)
    assert "Out of budget" in team.advance(run_id)["reason"]
    assert len(runner.budgets) == 1
    team.resume(run_id, add_budget=2.0)
    assert team.advance(run_id)["status"] == "ready"


def test_files_changed_after_testing_cannot_be_approved(make):
    team = make(demo.ScriptedRunner([demo.CORRECT]))
    run_id = team.start("BP-1")
    with pytest.raises(ValueError):
        team.approve(run_id)
    team.advance(run_id)
    (team.workspace(run_id) / "bracket_pool" / "extra.py").write_text("x = 1")
    with pytest.raises(ValueError, match="changed"):
        team.approve(run_id)


def test_ticket_waits_for_the_work_it_builds_on(make):
    team = make(demo.ScriptedRunner([demo.CORRECT]))
    with pytest.raises(ValueError, match="Approve the run"):
        team.start("BP-2")
    run_id = team.start("BP-1")
    team.advance(run_id)
    team.approve(run_id)
    second = team.start("BP-2")
    assert (team.workspace(second) / "bracket_pool" / "picks.py").is_file()


def test_approval_cannot_overwrite_newer_work(make):
    team = make(demo.ScriptedRunner([demo.CORRECT]))
    first, second = team.start("BP-1", mode="solo"), team.start("BP-1", mode="solo")
    for run_id in (first, second):
        team.advance(run_id)
    team.approve(first)
    with pytest.raises(ValueError, match="overwrite"):
        team.approve(second)


# Test runner ------------------------------------------------------------------

def run_code(tmp_path, code, test="from bracket_pool import x\ndef test_a(): assert x", timeout=30):
    for folder in ("bracket_pool", "tests"):
        (tmp_path / folder).mkdir()
    (tmp_path / "bracket_pool" / "__init__.py").write_text(code)
    (tmp_path / "tests" / "test_a.py").write_text(test)
    return checks.run_tests(tmp_path, tmp_path / "tests", timeout=timeout)


def test_code_that_exits_cleanly_does_not_count_as_a_pass(tmp_path):
    assert not run_code(tmp_path, "import os; os._exit(0)").ok


def test_skipped_tests_do_not_count_as_a_pass(tmp_path):
    result = run_code(tmp_path, "x = 1", "import pytest\n@pytest.mark.skip\ndef test_a(): pass")
    assert not result.ok


def test_endless_code_times_out(tmp_path):
    assert "did not finish" in run_code(tmp_path, "while True: pass", timeout=3).output


def test_api_key_is_hidden_from_code_under_test(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    assert run_code(tmp_path, "import os; x = 'ANTHROPIC_API_KEY' not in os.environ").ok


# Agent boundaries ---------------------------------------------------------------

@pytest.mark.parametrize("tool,data,allowed", [
    ("Read", {"file_path": "TICKET.md"}, True),
    ("Write", {"file_path": "bracket_pool/picks.py"}, True),
    ("Grep", {"pattern": "a..b"}, True),
    ("Glob", {"pattern": "**/*.py"}, True),
    ("StructuredOutput", {"status": "done"}, True),
    ("Write", {"file_path": "TICKET.md"}, False),
    ("Write", {"file_path": "qa/test_qa.py"}, False),
    ("Write", {"file_path": "bracket_pool/../qa/test_qa.py"}, False),
    ("Read", {"file_path": "../../tickets/BP-1/final/test_final.py"}, False),
    ("Read", {"file_path": "C:/Windows/win.ini"}, False),
    ("Grep", {"pattern": "x", "path": ".."}, False),
    ("Glob", {"pattern": "../../tickets/**"}, False),
    ("Bash", {"command": "dir"}, False),
    ("PowerShell", {"command": "dir"}, False),
])
def test_tool_boundaries(tmp_path, tool, data, allowed):
    work = tmp_path / "runs" / "abc"
    work.mkdir(parents=True)
    assert (refusal(work, ["bracket_pool", "tests"], tool, data) == "") is allowed


def test_empty_write_list_is_read_only(tmp_path):
    assert refusal(tmp_path, [], "Write", {"file_path": "bracket_pool/picks.py"})


def test_each_role_builds_valid_sdk_options(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    runner = ClaudeRunner(ROOT)
    for role in handoff.ROLES:
        options = runner.options(role, tmp_path, 0.25)
        assert options.max_budget_usd == 0.25
        assert "Bash" not in options.tools
    for role in ("reviewer", "security"):
        assert "Write" not in runner.options(role, tmp_path, 1).tools


@pytest.mark.parametrize("bad", [None, {}, {"status": "approved", "summary": "x"},
                                 {"status": "done", "summary": " "}])
def test_malformed_handoffs_are_rejected(bad):
    with pytest.raises(ValueError):
        handoff.parse("backend", bad)
