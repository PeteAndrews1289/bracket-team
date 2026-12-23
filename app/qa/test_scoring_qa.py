"""Acceptance tests for BP-3. Expected results are worked out from TICKET.md."""

import copy

import pytest

from bracket_pool.scoring import Scoreboard


def T(name):
    return {"team": name}


def W(game_id):
    return {"winner_of": game_id}


def G(game_id, round_number, first, second):
    return {"id": game_id, "round": round_number, "slots": [first, second]}


def row(rank, user_id, points):
    return {"rank": rank, "user_id": user_id, "points": points}


# O is an opening game feeding A. A,B -> S. C,D -> T. S,T -> F.
# Games are deliberately listed from the final downwards.
BRACKET = {
    "games": [
        G("F", 3, W("S"), W("T")),
        G("T", 2, W("C"), W("D")),
        G("S", 2, W("A"), W("B")),
        G("D", 1, T("Gum"), T("Hazel")),
        G("C", 1, T("Elm"), T("Fir")),
        G("B", 1, T("Cedar"), T("Dogwood")),
        G("A", 1, W("O"), T("Birch")),
        G("O", 0, T("Ash"), T("Aspen")),
    ]
}

# In the order they can be recorded.
FULL = {
    "O": "Ash",
    "A": "Ash",
    "B": "Cedar",
    "C": "Elm",
    "D": "Gum",
    "S": "Ash",
    "T": "Elm",
    "F": "Ash",
}

# Right only about C, D and T (and F if Elm wins it).
OTHER = {
    "O": "Aspen",
    "A": "Birch",
    "B": "Dogwood",
    "C": "Elm",
    "D": "Gum",
    "S": "Birch",
    "T": "Elm",
    "F": "Elm",
}


def board_with(results, entries=None):
    board = Scoreboard(copy.deepcopy(BRACKET), entries or {})
    for game_id, winner in results.items():
        board.record(game_id, winner)
    return board


def without(results, *game_ids):
    return {g: w for g, w in results.items() if g not in game_ids}


@pytest.mark.parametrize(
    "last_round, total",
    [(0, 1), (1, 2), (2, 4), (3, 8), (4, 16), (5, 32), (6, 64), (7, 128)],
)
def test_points_by_round(last_round, total):
    # One game per round; totals are 1, +1, +2, +4, +8, ...
    games = [G("g0", 0, T("Ash"), T("t0"))]
    games += [G(f"g{n}", n, W(f"g{n - 1}"), T(f"t{n}")) for n in range(1, 8)]
    picks = {f"g{n}": "Ash" for n in range(8)}
    board = Scoreboard({"games": games[::-1]}, {"u": picks})
    for n in range(last_round + 1):
        board.record(f"g{n}", "Ash")
    assert board.leaderboard() == [row(1, "u", total)]


def test_bracket_without_opening_round():
    bracket = {
        "games": [
            G("x", 1, T("Ash"), T("Birch")),
            G("y", 1, T("Cedar"), T("Dogwood")),
            G("z", 2, W("x"), W("y")),
        ]
    }
    results = {"x": "Ash", "y": "Cedar", "z": "Cedar"}
    board = Scoreboard(bracket, {"u": results})
    for game_id, winner in results.items():
        board.record(game_id, winner)
    assert board.leaderboard() == [row(1, "u", 4)]
    assert board.winners() == ["u"]


def test_full_results_and_wrong_picks_do_not_affect_other_games():
    board = board_with(FULL, {"other": OTHER, "perfect": FULL})
    assert board.results() == FULL
    # perfect: 1 + 4*1 + 2*2 + 4 = 13. other: C 1 + D 1 + T 2 = 4.
    assert board.leaderboard() == [row(1, "perfect", 13), row(2, "other", 4)]
    assert board.winners() == ["perfect"]


@pytest.mark.parametrize(
    "results, game_id, winner",
    [
        ({}, "nope", "Ash"),
        ({}, "A", "Birch"),  # opponent not known yet
        ({}, "S", "Ash"),
        ({"O": "Ash", "A": "Ash"}, "S", "Ash"),  # only one side known
        ({}, "O", "Birch"),  # team from another game
        ({}, "O", "ash"),
        ({}, "O", None),
        ({}, "O", ""),
        (FULL, "A", "Aspen"),  # lost the opener
        (FULL, "O", "Birch"),
        (FULL, "F", "Gum"),  # already eliminated
        (FULL, "nope", "Ash"),
    ],
)
def test_bad_record_raises_and_changes_nothing(results, game_id, winner):
    board = board_with(results, {"u": FULL})
    standings = board.leaderboard()
    with pytest.raises(ValueError):
        board.record(game_id, winner)
    assert board.results() == results
    assert board.leaderboard() == standings


@pytest.mark.parametrize(
    "game_id, winner, removed",
    [
        # Same winner again, or a loser-side change: nothing is removed.
        ("O", "Ash", []),
        ("B", "Dogwood", []),
        ("D", "Hazel", []),
        # S's winner changes, but F's winner (Ash) came from S.
        ("S", "Cedar", ["F"]),
        # T's winner changes; F's winner Ash is still playing.
        ("T", "Gum", []),
        ("A", "Birch", ["S", "F"]),
        # Cascades through every round.
        ("O", "Aspen", ["A", "S", "F"]),
    ],
)
def test_correction_removes_only_what_no_longer_fits(game_id, winner, removed):
    board = board_with(FULL)
    board.record(game_id, winner)
    assert board.results() == {**without(FULL, *removed), game_id: winner}


@pytest.mark.parametrize(
    "game_id, winner, removed",
    [
        # F's winner Elm is still around, but S loses its result, so F must go.
        ("A", "Birch", ["S", "F"]),
        ("O", "Aspen", ["A", "S", "F"]),
        # S changes hands; Elm still plays in F, so F stays.
        ("S", "Cedar", []),
        ("C", "Fir", ["T", "F"]),
    ],
)
def test_correction_when_final_winner_is_from_other_side(game_id, winner, removed):
    final = {**FULL, "F": "Elm"}
    board = board_with(final)
    board.record(game_id, winner)
    assert board.results() == {**without(final, *removed), game_id: winner}


def test_removed_results_stay_removed_and_points_follow():
    board = board_with(FULL, {"other": OTHER, "perfect": FULL})
    board.record("O", "Aspen")
    # perfect: B, C, D, T = 5. other: O, C, D, T = 5.
    assert board.leaderboard() == [row(1, "other", 5), row(1, "perfect", 5)]
    assert board.winners() == []
    board.record("O", "Ash")
    assert board.results() == without(FULL, "A", "S", "F")
    with pytest.raises(ValueError):
        board.record("F", "Elm")
    for game_id in ("A", "S", "F"):
        board.record(game_id, FULL[game_id])
    assert board.winners() == ["perfect"]


def test_shared_ranks_skip_and_ties_sort_by_user_id():
    def picks(a, b, c, d):
        return {
            "O": "Ash", "A": a, "B": b, "C": c, "D": d,
            "S": a, "T": c, "F": a,
        }

    entries = {
        "eve": picks("Birch", "Dogwood", "Fir", "Hazel"),
        "dan": picks("Ash", "Dogwood", "Fir", "Hazel"),
        "cat": picks("Ash", "Cedar", "Fir", "Hazel"),
        "bob": picks("Birch", "Dogwood", "Elm", "Hazel"),
        "amy": picks("Birch", "Dogwood", "Elm", "Gum"),
    }
    board = board_with({}, entries)
    assert board.leaderboard() == [
        row(1, u, 0) for u in ["amy", "bob", "cat", "dan", "eve"]
    ]
    for game_id in ("O", "A", "B", "C", "D"):
        board.record(game_id, FULL[game_id])
    # Everyone has O. amy O,C,D=3; bob O,C=2; cat O,A,B=3; dan O,A=2; eve O=1.
    assert board.leaderboard() == [
        row(1, "amy", 3),
        row(1, "cat", 3),
        row(3, "bob", 2),
        row(3, "dan", 2),
        row(5, "eve", 1),
    ]


def test_winners_wait_for_every_game_and_share_a_tie():
    entries = {"zed": FULL, "other": OTHER, "amy": FULL}
    board = board_with({}, entries)
    for game_id, winner in FULL.items():
        assert board.winners() == []
        board.record(game_id, winner)
    assert board.winners() == ["amy", "zed"]


def test_no_entries():
    board = board_with(FULL)
    assert board.leaderboard() == []
    assert board.winners() == []


def test_entries_and_returned_values_cannot_change_the_scoreboard():
    entries = {"perfect": dict(FULL), "other": dict(OTHER)}
    board = board_with({}, entries)
    entries["other"].update(FULL)
    entries["perfect"].clear()
    entries["late"] = dict(FULL)
    for game_id, winner in FULL.items():
        board.record(game_id, winner)
    expected = [row(1, "perfect", 13), row(2, "other", 4)]
    assert board.leaderboard() == expected

    results = board.results()
    results["F"] = "Elm"
    del results["O"]
    standings = board.leaderboard()
    standings[1]["points"] = 99
    standings[1]["rank"] = 1
    standings[0]["user_id"] = "late"
    standings.clear()
    assert board.results() == FULL
    assert board.leaderboard() == expected
    assert board.winners() == ["perfect"]


def test_scoreboards_do_not_share_results():
    first = board_with({"O": "Ash"})
    second = board_with({})
    assert first.results() == {"O": "Ash"}
    assert second.results() == {}
