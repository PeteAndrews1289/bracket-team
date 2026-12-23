"""Checks BP-5's own tests: a correct solution must pass, and known mistakes must fail."""
import json
import shutil
from pathlib import Path

import pytest
from bp5_reference import INDEX, WEB_PY, contract
from test_bp3_ticket import REFERENCE as SCORING

from team import checks

ROOT = Path(__file__).resolve().parent.parent
TICKET = ROOT / "tickets" / "BP-5"

PY, PAGE = "bracket_pool/web.py", "web/index.html"
# Each mistake, the file it is in, and which tests must catch it.
MISTAKES = {
    "renames a field the page uses": ("replay", PY, '{"missing": [p', '{"gaps": [p'),
    "does not serve the page": ("replay", PY, "html=True", "html=False"),
    "sends requests the contract doesn't have": ("fake", PAGE, "{ picks });", "picks);"),
    "loads a script from another site": (
        "fake", PAGE, "<h1>", '<script src="https://example.com/x.js"></script><h1>'),
    "never shows the leaderboard on load": ("fake", PAGE, "load().then(board)", "load()"),
    "compares names exactly": ("final", PY, "name.casefold() in", "name in"),
    "lets people join late": ("final", PY, "if now() >= deadline:", "if False:"),
    "hides the late message": ("final", PAGE, '$("error").textContent = data.error;', ""),
    "keeps picks that are no longer possible": (
        "final", PAGE, "picks[game.id] && !teamsIn", "false && !teamsIn"),
    "lists unfinished brackets": (
        "final", PY, 'in ("complete", "locked")', 'in ("complete", "locked", "needs_changes")'),
    "records results in the order given": (
        "final", PY, "        for game in order:\n            if game[\"id\"] in latest:\n"
        "                board.record(game[\"id\"], latest[game[\"id\"]])",
        "        for g, winner in latest.items():\n            board.record(g, winner)"),
    "puts names on the page as HTML": (
        "final", PAGE, "line.insertCell().textContent", "line.insertCell().innerHTML"),
    "uses the name as the session": ("final", PY, "secrets.token_urlsafe(32)", "name"),
    "lets scripts read the session": ("final", PY, "httponly=True", "httponly=False"),
    "tells everyone who picked what": (
        "final", PY, '"games": bracket["games"], "picks"',
        '"all": {m: pool.picks(m) for m in members.values()}, "games": bracket["games"], "picks"'),
    "crashes on a malformed body": (
        "final", PY, "return data if isinstance(data, dict) else {}", "return data"),
    "lets a session join twice": ("final", PY, "if me(request):", "if False:"),
}


def score(tmp_path, tests, changes=()):
    files = {PY: WEB_PY, PAGE: INDEX, "contract/api.json": json.dumps(contract()),
             "bracket_pool/scoring.py": SCORING, "bracket_pool/__init__.py": ""}
    for name in ("picks", "submissions"):
        files[f"bracket_pool/{name}.py"] = (
            ROOT / "app" / "bracket_pool" / f"{name}.py").read_text("utf-8")
    for name, old, new in changes:
        assert files[name].count(old) == 1, (name, old)
        files[name] = files[name].replace(old, new)
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    folder, server = {"replay": (checks.REPLAY, ""), "fake": (TICKET / "feedback", "fake"),
                      "real": (TICKET / "feedback", "real"),
                      "final": (TICKET / "final", "real")}[tests]
    return checks.run_tests(tmp_path, folder, 180, TICKET / "sample.json", server)


@pytest.mark.parametrize("tests", ["replay", "fake", "real", "final"])
def test_reference_passes(tmp_path, tests):
    result = score(tmp_path, tests)
    assert result.ok, result.output


def test_contract_is_accepted(tmp_path):
    (tmp_path / "contract").mkdir()
    (tmp_path / "contract" / "api.json").write_text(json.dumps(contract()), encoding="utf-8")
    result = checks.check_contract(tmp_path, (TICKET / "scenes.txt").read_text().splitlines())
    assert result.ok, result.output


@pytest.mark.parametrize("name", MISTAKES)
def test_mistake_is_caught(tmp_path, name):
    tests, *change = MISTAKES[name]
    result = score(tmp_path, tests, [change])
    assert 0 < result.total and result.passed < result.total, result.output
