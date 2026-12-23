import pytest

from bracket_pool.scoring import Scoreboard


def game(game_id, round_number, first, second):
    return {"id": game_id, "round": round_number, "slots": [first, second]}


def team(name):
    return {"team": name}


def won(game_id):
    return {"winner_of": game_id}


# Listed latest round first, so that listing order cannot be relied on.
BRACKET = {
    "games": [
        game("F", 3, won("S"), team("Elm")),
        game("S", 2, won("A"), won("B")),
        game("A", 1, won("O"), team("Birch")),
        game("B", 1, team("Cedar"), team("Dogwood")),
        game("O", 0, team("Ash"), team("Yew")),
    ]
}
CHALK = {"O": "Ash", "A": "Ash", "B": "Cedar", "S": "Ash", "F": "Ash"}
RESULTS = [("O", "Ash"), ("B", "Cedar"), ("A", "Ash"), ("S", "Ash"), ("F", "Ash")]


def played(entries):
    board = Scoreboard(BRACKET, entries)
    for game_id, winner in RESULTS:
        board.record(game_id, winner)
    return board


def row(rank, user_id, points):
    return {"rank": rank, "user_id": user_id, "points": points}


def test_points_by_round():
    board = Scoreboard(BRACKET, {"u": CHALK})
    totals = []
    for game_id, winner in RESULTS:
        board.record(game_id, winner)
        totals.append(board.leaderboard()[0]["points"])
    assert totals == [1, 2, 3, 5, 9]


def test_wrong_pick_does_not_affect_other_games():
    board = played({"u": {**CHALK, "O": "Yew"}})
    assert board.leaderboard() == [row(1, "u", 8)]


def test_ties_share_rank_and_win():
    board = played({"c": {}, "b": CHALK, "a": CHALK})
    assert board.leaderboard() == [row(1, "a", 9), row(1, "b", 9), row(3, "c", 0)]
    assert board.winners() == ["a", "b"]


def test_no_winners_until_every_game_has_a_result():
    board = Scoreboard(BRACKET, {"u": CHALK})
    for game_id, winner in RESULTS[:-1]:
        board.record(game_id, winner)
        assert board.winners() == []


@pytest.mark.parametrize(
    "game_id, winner",
    [("Z", "Ash"), ("S", "Cedar"), ("B", "Ash"), ("B", None)],
)
def test_bad_record_changes_nothing(game_id, winner):
    board = Scoreboard(BRACKET, {})
    board.record("B", "Cedar")
    with pytest.raises(ValueError):
        board.record(game_id, winner)
    assert board.results() == {"B": "Cedar"}


def test_correction_removes_results_in_a_chain():
    board = played({"u": CHALK})
    board.record("O", "Yew")
    assert board.results() == {"O": "Yew", "B": "Cedar"}
    assert board.leaderboard() == [row(1, "u", 1)]
    assert board.winners() == []


def test_correction_keeps_results_that_still_make_sense():
    board = played({})
    board.record("B", "Dogwood")
    assert board.results() == {**dict(RESULTS), "B": "Dogwood"}


def test_entries_and_returned_values_are_isolated():
    entries = {"u": dict(CHALK)}
    board = played(entries)
    entries["u"]["F"] = "Elm"
    entries["v"] = CHALK
    board.results().clear()
    board.leaderboard()[0]["points"] = 100
    assert board.results() == dict(RESULTS)
    assert board.leaderboard() == [row(1, "u", 9)]
