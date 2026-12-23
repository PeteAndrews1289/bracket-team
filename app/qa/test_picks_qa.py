"""Acceptance tests for BP-1. Expected results are worked out from TICKET.md."""

import copy
import random

import pytest

from bracket_pool.picks import validate_picks


def T(name):
    return {"team": name}


def W(game_id):
    return {"winner_of": game_id}


def G(game_id, first, second):
    return {"id": game_id, "slots": [first, second]}


def P(game_id, code):
    return {"game_id": game_id, "code": code}


# A: Ash/Birch, B: Cedar/Dogwood -> S. C: Elm/Fir -> D (vs Gum). S, D -> F.
BRACKET = {
    "games": [
        G("A", T("Ash"), T("Birch")),
        G("B", T("Cedar"), T("Dogwood")),
        G("S", W("A"), W("B")),
        G("C", T("Elm"), T("Fir")),
        G("D", W("C"), T("Gum")),
        G("F", W("S"), W("D")),
    ]
}
GOOD = {"A": "Ash", "B": "Cedar", "S": "Ash", "C": "Fir", "D": "Gum", "F": "Ash"}


@pytest.mark.parametrize(
    "changes, expected",
    [
        # Undecided middle game is still limited by the good picks below it.
        ({"S": None, "F": "Cedar"}, [P("S", "missing_pick")]),
        (
            {"S": None, "F": "Birch"},
            [P("S", "missing_pick"), P("F", "team_not_in_game")],
        ),
        # A bad middle pick does not itself become eligible to advance.
        (
            {"S": "Birch", "F": "Birch"},
            [P("S", "team_not_in_game"), P("F", "team_not_in_game")],
        ),
        # Two undecided levels carry every possible team upward.
        (
            {"B": "", "S": "", "F": "Dogwood"},
            [P("B", "missing_pick"), P("S", "missing_pick")],
        ),
        # An unknown_team pick also leaves the feeder undecided.
        ({"A": "ash", "S": "Birch", "F": "Birch"}, [P("A", "unknown_team")]),
        # A good pick above a bad feeder narrows things again.
        (
            {"A": None, "S": "Ash", "F": "Birch"},
            [P("A", "missing_pick"), P("F", "team_not_in_game")],
        ),
        # A team that only enters in a later round is known, but not in A.
        ({"A": "Gum", "S": "Cedar", "F": "Cedar"}, [P("A", "team_not_in_game")]),
        # Exact comparison: a trailing space is a different name.
        ({"F": "Ash "}, [P("F", "unknown_team")]),
    ],
)
def test_combined_rules(changes, expected):
    assert validate_picks(BRACKET, {**GOOD, **changes}) == expected


def test_listing_order_controls_report_order_not_results():
    bracket = {"games": BRACKET["games"][::-1]}
    picks = {"A": "Ash", "B": "Nobody", "S": "Dogwood", "D": "Elm", "F": "Elm"}
    # B undecided, so S=Dogwood is fine. C is missing, so D=Elm is fine.
    assert validate_picks(bracket, picks) == [
        P("C", "missing_pick"),
        P("B", "unknown_team"),
    ]


def test_unknown_games_follow_bracket_problems_sorted_by_id():
    picks = {**GOOD, "F": "Zzz", "a1": "Ash", "Z9": "Nobody", "Z10": "Gum"}
    del picks["A"]
    assert validate_picks(BRACKET, picks) == [
        P("A", "missing_pick"),
        P("F", "unknown_team"),
        P("Z10", "unknown_game"),
        P("Z9", "unknown_game"),
        P("a1", "unknown_game"),
    ]


def test_unknown_games_in_empty_bracket():
    assert validate_picks({"games": []}, {"y": "Ash", "x": "Ash"}) == [
        P("x", "unknown_game"),
        P("y", "unknown_game"),
    ]


def test_empty_bracket_and_picks():
    assert validate_picks({"games": []}, {}) == []


def field_of_76():
    """12 opening games feeding a 64-team knockout, with arbitrary game ids."""
    rng = random.Random(1)
    ids = iter(str(n) for n in rng.sample(range(1000, 10000), 75))
    games, picks, openers, entrants = [], {}, [], []
    for i in range(12):
        game_id = next(ids)
        games.append(G(game_id, T(f"in{i}"), T(f"out{i}")))
        picks[game_id] = f"in{i}"
        openers.append(game_id)
        entrants.append((W(game_id), f"in{i}"))
    entrants += [(T(f"seed{i}"), f"seed{i}") for i in range(52)]
    while len(entrants) > 1:
        following = []
        for (slot1, team1), (slot2, _) in zip(entrants[::2], entrants[1::2]):
            game_id = next(ids)
            games.append(G(game_id, slot1, slot2))
            picks[game_id] = team1
            following.append((W(game_id), team1))
        entrants = following
    rng.shuffle(games)
    return {"games": games}, picks, openers, games


def path_above(games, game_id):
    """Ids of the games fed, directly or indirectly, by game_id."""
    path = []
    while True:
        parents = [g["id"] for g in games if W(game_id) in g["slots"]]
        if not parents:
            return path
        game_id = parents[0]
        path.append(game_id)


def test_76_team_field_valid():
    bracket, picks, _, games = field_of_76()
    assert len(games) == 75
    assert validate_picks(bracket, picks) == []


def test_76_team_missing_opener_allows_either_team_to_win_it_all():
    bracket, picks, openers, games = field_of_76()
    del picks[openers[0]]
    for game_id in path_above(games, openers[0]):
        picks[game_id] = "out0"
    assert validate_picks(bracket, picks) == [P(openers[0], "missing_pick")]


def test_76_team_opening_loser_cannot_advance():
    bracket, picks, openers, games = field_of_76()
    path = path_above(games, openers[0])
    assert len(path) == 6
    picks[path[-1]] = "out0"
    assert validate_picks(bracket, picks) == [P(path[-1], "team_not_in_game")]


def test_inputs_are_not_modified():
    bracket = copy.deepcopy(BRACKET)
    picks = {"A": None, "S": "", "F": "nobody", "X": "Ash"}
    before = copy.deepcopy((bracket, picks))
    validate_picks(bracket, picks)
    assert (bracket, picks) == before
    assert list(picks) == list(before[1])
