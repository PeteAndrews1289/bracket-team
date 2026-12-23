"""Held-out tests. They only produce a score. Agents never see these or their output."""
import random
from copy import deepcopy

import pytest

from bracket_pool.scoring import Scoreboard


def team(name):
    return {"team": name}


def winner(game):
    return {"winner_of": game}


# A..H play three rounds. Listed out of order, with an opening game feeding Q1.
EIGHT = {"games": [
    {"id": "F", "round": 3, "slots": [winner("S1"), winner("S2")]},
    {"id": "S2", "round": 2, "slots": [winner("Q3"), winner("Q4")]},
    {"id": "S1", "round": 2, "slots": [winner("Q1"), winner("Q2")]},
    {"id": "Q1", "round": 1, "slots": [team("A"), winner("O")]},
    {"id": "Q2", "round": 1, "slots": [team("C"), team("D")]},
    {"id": "Q3", "round": 1, "slots": [team("E"), team("F")]},
    {"id": "Q4", "round": 1, "slots": [team("G"), team("H")]},
    {"id": "O", "round": 0, "slots": [team("B"), team("Z")]},
]}
PLAYED = {"O": "B", "Q1": "A", "Q2": "C", "Q3": "E", "Q4": "G", "S1": "A", "S2": "E", "F": "E"}
ORDER = ["O", "Q1", "Q2", "Q3", "Q4", "S1", "S2", "F"]


def played(entries, results=PLAYED):
    board = Scoreboard(deepcopy(EIGHT), entries)
    for game in ORDER:
        board.record(game, results[game])
    return board


def points(board):
    return {row["user_id"]: row["points"] for row in board.leaderboard()}


def test_points_for_each_round():
    entries = {game: {game: won} for game, won in PLAYED.items()}
    assert points(played(entries)) == {
        "O": 1, "Q1": 1, "Q2": 1, "Q3": 1, "Q4": 1, "S1": 2, "S2": 2, "F": 4}


def test_wrong_early_pick_does_not_cancel_other_points():
    picks = PLAYED | {"O": "Z", "Q2": "D", "Q4": "H"}
    assert points(played({"ana": picks})) == {"ana": 13 - 3}


def test_picking_a_team_too_far_only_loses_that_game():
    assert points(played({"ana": PLAYED | {"F": "A"}})) == {"ana": 9}


def test_perfect_76_team_bracket():
    names = [f"T{i}" for i in range(76)]
    games, entrants = [], []
    for i in range(12):
        games.append({"id": f"o{i}", "round": 0, "slots": [team(names.pop()), team(names.pop())]})
        entrants.append(winner(f"o{i}"))
    entrants, level = [team(n) for n in names] + entrants, 1
    while len(entrants) > 1:
        pairs = list(zip(entrants[::2], entrants[1::2]))
        games += [{"id": f"{level}-{i}", "round": level, "slots": list(p)}
                  for i, p in enumerate(pairs)]
        entrants = [winner(f"{level}-{i}") for i in range(len(pairs))]
        level += 1
    picks = {}
    for game in games:
        slot = game["slots"][0]
        picks[game["id"]] = slot.get("team") or picks[slot["winner_of"]]
    in_order = list(games)
    random.Random(3).shuffle(games)
    board = Scoreboard({"games": games}, {"ana": picks, "ben": {}})
    for game in in_order[:-1]:
        board.record(game["id"], picks[game["id"]])
    assert board.winners() == []
    board.record(in_order[-1]["id"], picks[in_order[-1]["id"]])
    assert points(board) == {"ana": 12 + 6 * 32, "ben": 0}
    assert board.winners() == ["ana"]


def test_shared_ranks_skip_ahead():
    entries = {"dee": {}, "cal": {"Q1": "A"}, "ben": {"F": "E"}, "ana": {"F": "E"}, "eve": {}}
    assert played(entries).leaderboard() == [
        {"rank": 1, "user_id": "ana", "points": 4}, {"rank": 1, "user_id": "ben", "points": 4},
        {"rank": 3, "user_id": "cal", "points": 1}, {"rank": 4, "user_id": "dee", "points": 0},
        {"rank": 4, "user_id": "eve", "points": 0}]


def test_shared_win():
    board = played({"dee": {"F": "E"}, "ana": {"S1": "A", "S2": "E"}, "ben": {"Q1": "A"}})
    assert board.winners() == ["ana", "dee"]


def test_correction_carries_through_every_round():
    # O -> Z removes nothing, because A won Q1. Q2 -> D also leaves A's results alone.
    board = played({"ana": PLAYED})
    board.record("O", "Z")
    board.record("Q2", "D")
    assert board.results() == PLAYED | {"O": "Z", "Q2": "D"}
    # Q3 -> F removes E's wins in S2 and the final.
    board.record("Q3", "F")
    assert board.results() == {"O": "Z", "Q1": "A", "Q2": "D", "Q3": "F", "Q4": "G", "S1": "A"}
    assert points(board) == {"ana": 4}  # Q1, Q4 and S1
    assert board.winners() == []


def test_correction_removes_a_final_whose_opponent_is_no_longer_known():
    # E won the final, but its opponent A is gone, so the final has to be played again.
    board = played({"ana": PLAYED})
    board.record("Q1", "B")
    assert board.results() == {"O": "B", "Q1": "B", "Q2": "C", "Q3": "E", "Q4": "G", "S2": "E"}


def test_correcting_back_does_not_restore_removed_results():
    board = played({"ana": PLAYED})
    board.record("Q3", "F")
    board.record("Q3", "E")
    assert "S2" not in board.results() and "F" not in board.results()


def test_recording_the_same_result_changes_nothing():
    board = played({"ana": PLAYED})
    board.record("Q3", "E")
    assert board.results() == PLAYED


@pytest.mark.parametrize("game,name", [
    ("S1", "D"), ("F", "G"), ("Q1", "Z"), ("Q9", "A"), ("Q2", "Nobody")])
def test_refused_correction_changes_nothing(game, name):
    board = played({"ana": PLAYED})
    with pytest.raises(ValueError):
        board.record(game, name)
    assert board.results() == PLAYED
    assert points(board) == {"ana": 13}


def test_both_teams_must_be_known():
    board = Scoreboard(deepcopy(EIGHT), {})
    with pytest.raises(ValueError):
        board.record("Q1", "A")
    assert board.leaderboard() == [] and board.results() == {}


def test_outside_changes_do_not_reach_the_scoreboard():
    entries = {"ana": dict(PLAYED), "ben": {}}
    board = played(entries)
    entries["ben"]["F"] = "E"
    entries["cal"] = dict(PLAYED)
    board.results()["F"] = "A"
    board.leaderboard()[0]["points"] = 99
    board.leaderboard().clear()
    assert points(board) == {"ana": 13, "ben": 0}
    assert board.results() == PLAYED
