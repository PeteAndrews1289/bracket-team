"""Acceptance tests whose failures are sent back to the developer agent."""
import pytest

from bracket_pool.scoring import Scoreboard

BRACKET = {"games": [
    {"id": "S1", "round": 1, "slots": [{"team": "Duke"}, {"team": "Iona"}]},
    {"id": "S2", "round": 1, "slots": [{"team": "Kansas"}, {"team": "Drake"}]},
    {"id": "F", "round": 2, "slots": [{"winner_of": "S1"}, {"winner_of": "S2"}]},
]}
ENTRIES = {
    "ana": {"S1": "Duke", "S2": "Kansas", "F": "Duke"},
    "ben": {"S1": "Iona", "S2": "Drake", "F": "Drake"},
}


def points(board):
    return {row["user_id"]: row["points"] for row in board.leaderboard()}


def test_everyone_starts_level():
    board = Scoreboard(BRACKET, ENTRIES)
    assert board.results() == {}
    assert board.leaderboard() == [{"rank": 1, "user_id": "ana", "points": 0},
                                   {"rank": 1, "user_id": "ben", "points": 0}]
    assert board.winners() == []


def test_points_and_winner():
    board = Scoreboard(BRACKET, ENTRIES)
    board.record("S1", "Duke")
    board.record("S2", "Drake")
    assert points(board) == {"ana": 1, "ben": 1}
    assert board.winners() == []
    board.record("F", "Drake")
    assert board.leaderboard() == [{"rank": 1, "user_id": "ben", "points": 3},
                                   {"rank": 2, "user_id": "ana", "points": 1}]
    assert board.winners() == ["ben"]


def test_correction_recalculates_points():
    board = Scoreboard(BRACKET, ENTRIES)
    board.record("S1", "Duke")
    board.record("S1", "Iona")
    assert points(board) == {"ana": 0, "ben": 1}


def test_correction_removes_an_impossible_later_result():
    board = Scoreboard(BRACKET, ENTRIES)
    for game, team in (("S1", "Duke"), ("S2", "Kansas"), ("F", "Duke"), ("S1", "Iona")):
        board.record(game, team)
    assert board.results() == {"S1": "Iona", "S2": "Kansas"}


@pytest.mark.parametrize("game,team", [("X", "Duke"), ("S1", "Kansas"), ("F", "Duke")])
def test_impossible_results_are_refused(game, team):
    board = Scoreboard(BRACKET, ENTRIES)
    with pytest.raises(ValueError):
        board.record(game, team)
    assert board.results() == {}
