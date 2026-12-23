"""Checks BP-4's own tests: a correct solution must pass, and known mistakes must fail."""
from pathlib import Path

import pytest
from test_bp3_ticket import REFERENCE as SCORING

from team import checks

TICKET = Path(__file__).resolve().parent.parent / "tickets" / "BP-4"

REFERENCE = '''import json
import urllib.request

URL = ("https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball"
       "/scoreboard?dates={}&groups=100&limit=100")


def fetch_espn(date, opener=urllib.request.urlopen):
    with opener(URL.format(date), timeout=10) as response:
        return json.load(response)


def read_event(event):
    """Return (pair of team ids, winner id), or None if the game isn't finished."""
    game = event["competitions"][0]
    ids = [side["team"]["id"] for side in game["competitors"]]
    if len(ids) != 2 or len(set(ids)) != 2 or not all(isinstance(i, str) for i in ids):
        raise ValueError("expected two different teams")
    if game["status"]["type"]["completed"] is not True:
        return None
    won = [side["team"]["id"] for side in game["competitors"] if side.get("winner") is True]
    if len(won) != 1:
        raise ValueError("expected one winner")
    return frozenset(ids), won[0]


def sync(scoreboard, bracket, team_ids, dates, fetch=fetch_espn):
    problems, recorded, finished = [], [], {}
    for date in dates:
        try:
            events = fetch(date)["events"]
            if not isinstance(events, list):
                raise ValueError("no list of events")
        except Exception as exc:
            problems.append(f"Skipped {date}: {exc!r}")
            continue
        for event in events:
            try:
                game = read_event(event)
            except Exception as exc:
                problems.append(f"Skipped a game on {date}: {exc!r}")
                continue
            if game:
                finished.setdefault(game[0], set()).add(game[1])
    names = {team_id: name for name, team_id in team_ids.items()}
    matched = set()
    for game in sorted(bracket["games"], key=lambda g: g["round"]):
        results = scoreboard.results()
        teams = [s["team"] if "team" in s else results.get(s["winner_of"]) for s in game["slots"]]
        pair = frozenset(team_ids.get(t) for t in teams)
        if pair not in finished:
            continue
        matched.add(pair)
        if len(finished[pair]) > 1:
            continue
        winner = names[next(iter(finished[pair]))]
        if results.get(game["id"]) != winner:
            scoreboard.record(game["id"], winner)
            recorded.append(game["id"])
    for pair, winners in finished.items():
        if len(winners) > 1:
            problems.append(f"ESPN disagrees about {sorted(pair)}")
        elif pair not in matched:
            problems.append(f"No game in the bracket for {sorted(pair)}")
    return {"recorded": recorded, "problems": problems}
'''

COMPLETED = 'game["status"]["type"]["completed"] is not True'
# Each mistake, and the test set that must catch it.
MISTAKES = {
    "treats postponed games as finished": (
        "final", COMPLETED, 'game["status"]["type"]["state"] != "post"'),
    "picks the winner by comparing scores": (
        "final", '    if len(won) != 1:',
        '    won = [max(game["competitors"], key=lambda s: s["score"])["team"]["id"]]\n'
        '    if len(won) != 1:'),
    "handles games in listing order": (
        "final", 'sorted(bracket["games"], key=lambda g: g["round"])', 'bracket["games"]'),
    "uses the results from before the sync": (
        "feedback", '        results = scoreboard.results()\n', ''),
    "never corrects a result": (
        "final", 'if results.get(game["id"]) != winner:', 'if game["id"] not in results:'),
    "reports unchanged results": (
        "feedback", 'if results.get(game["id"]) != winner:', 'if True:'),
    "lets the last of two conflicting results win": (
        "final", "finished.setdefault(game[0], set()).add(game[1])", "finished[game[0]] = {game[1]}"),
    "only expects network errors": ("final", "        except Exception as exc:\n            problems.append(f\"Skipped {date}:",
                                    "        except OSError as exc:\n            problems.append(f\"Skipped {date}:"),
    "one bad game loses the whole day": (
        "final", '                problems.append(f"Skipped a game on {date}: {exc!r}")\n                continue',
        '                problems.append(f"Skipped a game on {date}: {exc!r}")\n                break'),
    "stays silent about unknown games": ("final", "        elif pair not in matched:", "        elif False:"),
    "accepts a finished game with two winners": ("final", "if len(won) != 1:", "if not won:"),
    "leaves the response open": (
        "final", "    with opener(URL.format(date), timeout=10) as response:\n        return json.load(response)",
        "    return json.load(opener(URL.format(date), timeout=10))"),
}


def score(tmp_path, code, tests):
    package = tmp_path / checks.PACKAGE
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "scoring.py").write_text(SCORING, encoding="utf-8")
    (package / "feed.py").write_text(code, encoding="utf-8")
    return checks.run_tests(tmp_path, TICKET / tests)


@pytest.mark.parametrize("tests", ["feedback", "final"])
def test_reference_passes(tmp_path, tests):
    result = score(tmp_path, REFERENCE, tests)
    assert result.ok, result.output


@pytest.mark.parametrize("name", MISTAKES)
def test_mistake_is_caught(tmp_path, name):
    tests, old, new = MISTAKES[name]
    assert REFERENCE.count(old) == 1
    code = REFERENCE.replace(old, new)
    if name == "uses the results from before the sync":
        code = code.replace("    matched = set()", "    matched = set()\n    results = scoreboard.results()")
    result = score(tmp_path, code, tests)
    assert 0 < result.passed < result.total, result.output
