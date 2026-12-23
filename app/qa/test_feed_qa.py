"""Acceptance tests for BP-4. Expected results are worked out from TICKET.md."""

import io
import json

import pytest

from bracket_pool.feed import fetch_espn, sync
from bracket_pool.scoring import Scoreboard


def T(name):
    return {"team": name}


def W(game_id):
    return {"winner_of": game_id}


def G(game_id, round_number, first, second):
    return {"id": game_id, "round": round_number, "slots": [first, second]}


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

IDS = {
    "Ash": "1", "Aspen": "2", "Birch": "3", "Cedar": "4", "Dogwood": "5",
    "Elm": "6", "Fir": "7", "Gum": "8", "Hazel": "9",
}

# (winner, loser) of every game, latest round first.
ALL_GAMES = [
    ("Ash", "Elm"),      # F
    ("Elm", "Gum"),      # T
    ("Ash", "Cedar"),    # S
    ("Gum", "Hazel"),    # D
    ("Elm", "Fir"),      # C
    ("Cedar", "Dogwood"),  # B
    ("Ash", "Birch"),    # A
    ("Ash", "Aspen"),    # O
]

FULL = {
    "O": "Ash", "A": "Ash", "B": "Cedar", "C": "Elm",
    "D": "Gum", "S": "Ash", "T": "Elm", "F": "Ash",
}


def competitor(team, winner=None, score="70"):
    data = {"team": {"id": IDS.get(team, team)}, "score": score}
    if winner is not None:
        data["winner"] = winner
    return data


def event(competitors, completed=True, state="post"):
    return {
        "id": "401",
        "date": "2026-03-17T22:40Z",
        "competitions": [{
            "status": {"type": {"state": state, "completed": completed}},
            "competitors": competitors,
        }],
    }


def final(winner, loser):
    return event([competitor(winner, True), competitor(loser, False)])


def feed(*days):
    """A fake fetch: day "0" returns the events in days[0], and so on."""
    def fetch(date):
        return {"events": list(days[int(date)])}
    return fetch


def run(board, *days):
    return sync(board, BRACKET, IDS, [str(i) for i in range(len(days))],
                fetch=feed(*days))


def new_board(entries=None):
    return Scoreboard(BRACKET, entries or {})


# Criterion 1

class Response(io.BytesIO):
    pass


def test_fetch_uses_url_and_timeout_and_closes():
    calls = []
    response = Response(json.dumps({"events": []}).encode())

    def opener(url, timeout=None):
        calls.append((url, timeout))
        return response

    assert fetch_espn("20260317", opener=opener) == {"events": []}
    assert calls == [(
        "https://site.api.espn.com/apis/site/v2/sports/basketball/"
        "mens-college-basketball/scoreboard?dates=20260317&groups=100&limit=100",
        10,
    )]
    assert response.closed


def test_fetch_leaves_errors_to_caller():
    def opener(url, timeout=None):
        raise OSError("down")

    with pytest.raises(OSError):
        fetch_espn("20260317", opener=opener)

    with pytest.raises(ValueError):
        fetch_espn("20260317", opener=lambda url, timeout=None: Response(b"<html>"))


# Criteria 4 and 8

def test_whole_tournament_in_reverse_order_in_one_call():
    board = new_board()
    days = [[final(w, l)] for w, l in ALL_GAMES]
    result = run(board, *days)
    assert board.results() == FULL
    assert sorted(result["recorded"]) == sorted(FULL)
    assert result["problems"] == []

    again = run(board, *days)
    assert again == {"recorded": [], "problems": []}


def test_competitor_order_does_not_matter_and_scores_are_ignored():
    board = new_board()
    game = event([
        competitor("Fir", False, score="99"),
        competitor("Elm", True, score="9"),
    ])
    result = run(board, [game])
    assert board.results() == {"C": "Elm"}
    assert result == {"recorded": ["C"], "problems": []}


# Criteria 2 and 3

def test_unfinished_games_are_ignored_without_problems():
    board = new_board()
    games = [
        # Scheduled, teams not decided.
        event([competitor("-1"), competitor("-2")], completed=False, state="pre"),
        # Postponed.
        event([competitor("Elm"), competitor("Fir")], completed=False),
        # In progress or cancelled, even with a winner flag.
        event([competitor("Gum", True), competitor("Hazel", False)],
              completed=False),
    ]
    assert run(board, games) == {"recorded": [], "problems": []}
    assert board.results() == {}


# Criteria 5 and 6

def test_correction_is_applied_and_later_games_use_new_teams():
    board = new_board({"u": {"C": "Fir", "T": "Fir"}})
    for game_id, winner in [("C", "Elm"), ("D", "Gum"), ("T", "Elm")]:
        board.record(game_id, winner)

    # The later game is listed before the correction it depends on.
    result = run(board, [final("Fir", "Gum")], [final("Fir", "Elm")])

    assert board.results() == {"C": "Fir", "D": "Gum", "T": "Fir"}
    assert sorted(result["recorded"]) == ["C", "T"]
    assert result["problems"] == []
    assert board.leaderboard()[0]["points"] == 3  # 1 for C, 2 for T


def test_stale_later_game_after_correction_is_not_due():
    board = new_board()
    for game_id, winner in [("C", "Elm"), ("D", "Gum"), ("T", "Elm")]:
        board.record(game_id, winner)

    result = run(board, [final("Elm", "Gum"), final("Fir", "Elm")])

    assert board.results() == {"C": "Fir", "D": "Gum"}
    assert "C" in result["recorded"]
    assert len(result["problems"]) >= 1


def test_missing_or_unfinished_games_keep_their_results():
    board = new_board()
    board.record("C", "Elm")
    board.record("D", "Gum")
    unfinished = event([competitor("Elm"), competitor("Fir")], completed=False)

    result = run(board, [unfinished], [])

    assert board.results() == {"C": "Elm", "D": "Gum"}
    assert result == {"recorded": [], "problems": []}


# Criterion 7

def test_bad_days_are_skipped_and_each_is_reported():
    responses = {
        "a": None, "b": [], "c": {}, "d": {"events": None},
        "e": {"events": {}}, "g": {"events": [final("Elm", "Fir")]},
    }

    def fetch(date):
        if date == "f":
            raise RuntimeError("boom")
        return responses[date]

    board = new_board()
    result = sync(board, BRACKET, IDS, list("abcdefg"), fetch=fetch)

    assert board.results() == {"C": "Elm"}
    assert result["recorded"] == ["C"]
    assert len(result["problems"]) >= 6


def _with_competition(**changes):
    bad = final("Gum", "Hazel")
    bad["competitions"][0].update(changes)
    return bad


BAD_EVENTS = [
    None,
    "event",
    [],
    {},
    {"competitions": None},
    {"competitions": []},
    {"competitions": [None]},
    _with_competition(status=None),
    _with_competition(status={"type": {}}),
    _with_competition(competitors=None),
    _with_competition(competitors=[None, None]),
    _with_competition(competitors=[competitor("Gum", True)]),
    _with_competition(competitors=[
        competitor("Gum", True), competitor("Hazel", False),
        competitor("Elm", False)]),
    _with_competition(competitors=[
        competitor("Gum", True), competitor("Gum", False)]),
    _with_competition(competitors=[
        {"team": None, "winner": True}, competitor("Hazel", False)]),
    _with_competition(competitors=[
        {"team": {}, "winner": True}, competitor("Hazel", False)]),
    _with_competition(competitors=[
        {"team": {"id": ["8"]}, "winner": True}, competitor("Hazel", False)]),
    event([competitor("Gum", True), competitor("Hazel", True)]),
    event([competitor("Gum", False, score="90"), competitor("Hazel", False)]),
    event([competitor("Gum", score="90"), competitor("Hazel")]),
]


@pytest.mark.parametrize("bad", BAD_EVENTS)
def test_bad_event_is_reported_and_others_still_processed(bad):
    board = new_board()
    result = run(board, [bad, final("Elm", "Fir")])
    assert board.results() == {"C": "Elm"}
    assert result["recorded"] == ["C"]
    assert len(result["problems"]) >= 1


def test_disagreement_uses_neither_and_keeps_existing_result():
    board = new_board()
    board.record("C", "Elm")

    result = run(
        board,
        [final("Fir", "Elm"), final("Gum", "Hazel")],
        [final("Elm", "Fir"), final("Gum", "Hazel")],
    )

    # Fir v Elm disagrees; the agreeing repeats of Gum v Hazel are fine.
    assert board.results() == {"C": "Elm", "D": "Gum"}
    assert result["recorded"] == ["D"]
    assert len(result["problems"]) >= 1


def test_disagreement_is_not_settled_by_majority():
    board = new_board()
    result = run(board, [
        final("Elm", "Fir"), final("Elm", "Fir"), final("Fir", "Elm"),
    ])
    assert board.results() == {}
    assert result["recorded"] == []
    assert len(result["problems"]) >= 1


# Criterion 8

def test_each_unknown_or_not_due_game_is_reported():
    board = new_board()
    result = run(board, [
        final("Elm", "999"),    # one unknown team
        final("998", "997"),    # both unknown
        final("Elm", "Gum"),    # cannot meet until C and D have results
        final("Cedar", "Fir"),  # never meet in round 1
    ])
    assert board.results() == {}
    assert result["recorded"] == []
    assert len(result["problems"]) >= 4
