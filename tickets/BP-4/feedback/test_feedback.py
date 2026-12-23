"""Acceptance tests whose failures are sent back to the developer agent.

Based on two real 2026 games: Howard beat UMBC 86-83, then lost to Michigan 101-80.
"""
import io
import json

from bracket_pool.feed import fetch_espn, sync
from bracket_pool.scoring import Scoreboard

BRACKET = {"games": [
    {"id": "OPEN", "round": 0, "slots": [{"team": "Howard"}, {"team": "UMBC"}]},
    {"id": "R64", "round": 1, "slots": [{"team": "Michigan"}, {"winner_of": "OPEN"}]},
]}
IDS = {"Howard": "47", "UMBC": "2378", "Michigan": "130"}


def event(first, second, winner, completed=True, state="post"):
    return {"id": "1", "competitions": [{
        "status": {"type": {"state": state, "completed": completed}},
        "competitors": [{"team": {"id": t}, "score": "70", "winner": t == winner}
                        for t in (first, second)]}]}


DAYS = {"20260317": {"events": [event("47", "2378", "47")]},
        "20260319": {"events": [event("130", "47", "130")]}}


def test_results_are_recorded():
    board = Scoreboard(BRACKET, {"ana": {"OPEN": "Howard", "R64": "Michigan"}})
    report = sync(board, BRACKET, IDS, list(DAYS), DAYS.__getitem__)
    assert sorted(report["recorded"]) == ["OPEN", "R64"] and report["problems"] == []
    assert board.results() == {"OPEN": "Howard", "R64": "Michigan"}
    assert board.leaderboard()[0]["points"] == 2


def test_second_sync_changes_nothing():
    board = Scoreboard(BRACKET, {})
    sync(board, BRACKET, IDS, list(DAYS), DAYS.__getitem__)
    assert sync(board, BRACKET, IDS, list(DAYS), DAYS.__getitem__) == {
        "recorded": [], "problems": []}


def test_unfinished_games_are_ignored():
    board = Scoreboard(BRACKET, {})
    day = {"events": [event("47", "2378", "47", completed=False, state="in")]}
    assert sync(board, BRACKET, IDS, ["d"], lambda d: day) == {"recorded": [], "problems": []}


def test_outage_keeps_results():
    board = Scoreboard(BRACKET, {})
    board.record("OPEN", "Howard")

    def down(date):
        raise OSError("no connection")

    report = sync(board, BRACKET, IDS, ["d"], down)
    assert report["recorded"] == [] and len(report["problems"]) == 1
    assert board.results() == {"OPEN": "Howard"}


def test_fetch_builds_the_url():
    calls = []

    def opener(url, timeout):
        calls.append((url, timeout))
        return io.BytesIO(json.dumps({"events": []}).encode())

    assert fetch_espn("20260317", opener) == {"events": []}
    assert calls == [("https://site.api.espn.com/apis/site/v2/sports/basketball/"
                      "mens-college-basketball/scoreboard?dates=20260317&groups=100&limit=100", 10)]
