"""Held-out tests. They only produce a score. Agents never see these or their output."""
from copy import deepcopy

import pytest

from bracket_pool.picks import validate_picks


def problem(game_id, code):
    return {"game_id": game_id, "code": code}


def field(teams, opening):
    """Build a bracket with `opening` play-in games feeding a power-of-two round."""
    names = [f"Team {i}" for i in range(teams)]
    games, entrants = [], []
    for i in range(opening):
        a, b = names.pop(), names.pop()
        games.append({"id": f"open/{i}", "slots": [{"team": a}, {"team": b}]})
        entrants.append({"winner_of": f"open/{i}"})
    entrants = [{"team": n} for n in names] + entrants
    level = 0
    while len(entrants) > 1:
        following = []
        for i in range(0, len(entrants), 2):
            key = f"level{level}/{i // 2}"
            games.append({"id": key, "slots": [entrants[i], entrants[i + 1]]})
            following.append({"winner_of": key})
        entrants, level = following, level + 1
    return {"games": games}


def first_slot_wins(bracket):
    picks = {}
    for game in bracket["games"]:
        slot = game["slots"][0]
        picks[game["id"]] = slot["team"] if "team" in slot else picks[slot["winner_of"]]
    return picks


SEMIS = {"games": [
    {"id": "Q1", "slots": [{"team": "A"}, {"team": "B"}]},
    {"id": "Q2", "slots": [{"team": "C"}, {"team": "D"}]},
    {"id": "S", "slots": [{"winner_of": "Q1"}, {"winner_of": "Q2"}]},
    {"id": "F", "slots": [{"winner_of": "S"}, {"team": "E"}]},
]}


@pytest.mark.parametrize("teams,opening,games", [(2, 0, 1), (64, 0, 63), (68, 4, 67), (76, 12, 75)])
def test_any_field_size(teams, opening, games):
    bracket = field(teams, opening)
    assert len(bracket["games"]) == games
    assert validate_picks(bracket, first_slot_wins(bracket)) == []


def test_game_order_does_not_matter():
    bracket = field(76, 12)
    picks = first_slot_wins(bracket)
    bracket["games"].reverse()
    assert validate_picks(bracket, picks) == []


def test_empty_bracket():
    assert validate_picks({"games": []}, {}) == []


@pytest.mark.parametrize("blank", [None, ""])
def test_blank_picks_are_missing(blank):
    assert validate_picks(SEMIS, {"Q1": "A", "Q2": "C", "S": "A", "F": blank}) == [
        problem("F", "missing_pick")]


def test_names_are_case_sensitive():
    assert validate_picks(SEMIS, {"Q1": "a", "Q2": "C", "S": "A", "F": "A"}) == [
        problem("Q1", "unknown_team")]


def test_undecided_slot_still_respects_good_picks_below_it():
    # S has no pick, so F is open to A or C. B was picked to lose Q1, so B is still wrong.
    picks = {"Q1": "A", "Q2": "C"}
    assert validate_picks(SEMIS, picks | {"F": "C"}) == [problem("S", "missing_pick")]
    assert validate_picks(SEMIS, picks | {"F": "B"}) == [
        problem("S", "missing_pick"), problem("F", "team_not_in_game")]


def test_undecided_slot_opens_through_two_levels():
    assert validate_picks(SEMIS, {"Q2": "C", "F": "B"}) == [
        problem("Q1", "missing_pick"), problem("S", "missing_pick")]


def test_wrong_pick_does_not_advance():
    # E cannot win S, so S is undecided and A is still a legal pick for F.
    assert validate_picks(SEMIS, {"Q1": "A", "Q2": "C", "S": "E", "F": "A"}) == [
        problem("S", "team_not_in_game")]


def test_problem_order_follows_the_bracket():
    bracket = {"games": list(reversed(SEMIS["games"]))}
    result = validate_picks(bracket, {"b": "A", "B": "A"})
    assert [p["game_id"] for p in result] == ["F", "S", "Q2", "Q1", "B", "b"]


def test_inputs_are_not_modified():
    bracket, picks = deepcopy(SEMIS), {"Q1": None, "extra": "A"}
    before = deepcopy(picks)
    validate_picks(bracket, picks)
    assert bracket == SEMIS and picks == before
