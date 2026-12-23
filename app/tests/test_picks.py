import copy

import pytest

from bracket_pool.picks import validate_picks


def team(name):
    return {"team": name}


def winner(game_id):
    return {"winner_of": game_id}


def game(game_id, first, second):
    return {"id": game_id, "slots": [first, second]}


# The final is listed first, before the games that feed it.
BRACKET = {
    "games": [
        game("F", winner("S1"), winner("S2")),
        game("S1", team("Duke"), winner("O")),
        game("S2", team("Kansas"), team("Yale")),
        game("O", team("Iona"), team("Drake")),
    ]
}
GOOD = {"O": "Drake", "S1": "Drake", "S2": "Yale", "F": "Drake"}


def problem(game_id, code):
    return {"game_id": game_id, "code": code}


def test_valid_picks():
    assert validate_picks(BRACKET, GOOD) == []


def test_empty_bracket():
    assert validate_picks({"games": []}, {}) == []


@pytest.mark.parametrize("value", [None, ""])
def test_blank_pick_is_missing(value):
    picks = {**GOOD, "S2": value}
    assert validate_picks(BRACKET, picks) == [problem("S2", "missing_pick")]


def test_absent_picks_are_reported_in_bracket_order():
    assert validate_picks(BRACKET, {}) == [
        problem(game_id, "missing_pick") for game_id in ("F", "S1", "S2", "O")
    ]


def test_team_names_are_case_sensitive():
    picks = {**GOOD, "S2": "yale"}
    assert validate_picks(BRACKET, picks) == [problem("S2", "unknown_team")]


def test_loser_cannot_advance():
    picks = {**GOOD, "F": "Iona"}
    assert validate_picks(BRACKET, picks) == [problem("F", "team_not_in_game")]


@pytest.mark.parametrize("advancing", ["Iona", "Drake"])
def test_bad_feeder_does_not_cascade(advancing):
    picks = {**GOOD, "O": None, "S1": advancing, "F": advancing}
    assert validate_picks(BRACKET, picks) == [problem("O", "missing_pick")]


def test_undecided_winner_carries_through_several_rounds():
    picks = {"S2": "Yale", "F": "Iona"}
    assert validate_picks(BRACKET, picks) == [
        problem("S1", "missing_pick"),
        problem("O", "missing_pick"),
    ]


def test_bad_feeder_still_limits_teams():
    picks = {**GOOD, "O": "Kansas", "S1": "Yale", "F": "Yale"}
    assert validate_picks(BRACKET, picks) == [
        problem("S1", "team_not_in_game"),
        problem("O", "team_not_in_game"),
    ]


def test_unknown_games_come_last_and_sorted():
    picks = {**GOOD, "Z": "Duke", "A": "Nobody", "F": None}
    assert validate_picks(BRACKET, picks) == [
        problem("F", "missing_pick"),
        problem("A", "unknown_game"),
        problem("Z", "unknown_game"),
    ]


def test_inputs_are_not_modified():
    bracket, picks = copy.deepcopy(BRACKET), {**GOOD, "O": None, "X": "Duke"}
    before = copy.deepcopy((bracket, picks))
    validate_picks(bracket, picks)
    assert (bracket, picks) == before


def test_very_deep_bracket():
    games = [game("g0", team("t0"), team("u"))]
    games += [
        game(f"g{i}", winner(f"g{i - 1}"), team(f"t{i}")) for i in range(1, 3000)
    ]
    picks = {g["id"]: "t0" for g in games}
    assert validate_picks({"games": games[::-1]}, picks) == []
