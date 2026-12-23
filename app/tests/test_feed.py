import io
import json

import pytest

from bracket_pool.feed import fetch_espn, sync
from bracket_pool.scoring import Scoreboard

BRACKET = {
    "games": [
        # Listed before its feeders to show that bracket order does not matter.
        {"id": "final", "round": 2, "slots": [{"winner_of": "g1"}, {"winner_of": "g2"}]},
        {"id": "g1", "round": 1, "slots": [{"team": "A"}, {"team": "B"}]},
        {"id": "g2", "round": 1, "slots": [{"team": "C"}, {"team": "D"}]},
    ]
}
TEAM_IDS = {"A": "1", "B": "2", "C": "3", "D": "4"}


def event(winner, loser, completed=True):
    competitors = [
        {"team": {"id": TEAM_IDS.get(winner, winner)}, "winner": True},
        {"team": {"id": TEAM_IDS.get(loser, loser)}, "winner": False},
    ]
    return {"competitions": [{
        "status": {"type": {"completed": completed}},
        "competitors": competitors,
    }]}


def run(board, *events):
    return sync(board, BRACKET, TEAM_IDS, ["d"], fetch=lambda date: {"events": list(events)})


@pytest.fixture
def board():
    return Scoreboard(BRACKET, {})


def test_records_all_rounds_in_any_order(board):
    result = run(board, event("C", "A"), event("C", "D"), event("A", "B"))
    assert board.results() == {"g1": "A", "g2": "C", "final": "C"}
    assert sorted(result["recorded"]) == ["final", "g1", "g2"]
    assert result["problems"] == []


def test_correction_rematches_later_games(board):
    run(board, event("A", "B"), event("C", "D"), event("A", "C"))
    result = run(board, event("B", "A"), event("B", "C"))
    assert board.results() == {"g1": "B", "g2": "C", "final": "B"}
    assert sorted(result["recorded"]) == ["final", "g1"]
    assert result["problems"] == []


def test_missing_or_unfinished_games_keep_results(board):
    run(board, event("A", "B"))
    result = run(board, event("B", "A", completed=False))
    assert board.results() == {"g1": "A"}
    assert result == {"recorded": [], "problems": []}


@pytest.mark.parametrize("bad", [
    None,
    {},
    {"competitions": []},
    {"competitions": [None]},
    event("A", "A"),
    event("A", "99"),
    event("A", "C"),
])
def test_bad_event_is_reported_and_others_still_used(board, bad):
    result = run(board, bad, event("C", "D"))
    assert board.results() == {"g2": "C"}
    assert len(result["problems"]) == 1


def test_disagreement_uses_neither(board):
    result = run(board, event("A", "B"), event("B", "A"))
    assert board.results() == {}
    assert len(result["problems"]) == 1


def test_bad_days_are_skipped(board):
    def fetch(date):
        if date == "error":
            raise OSError("down")
        if date == "junk":
            return []
        return {"events": [event("A", "B")]}

    result = sync(board, BRACKET, TEAM_IDS, ["error", "junk", "ok"], fetch=fetch)
    assert result["recorded"] == ["g1"]
    assert len(result["problems"]) == 2


def test_fetch_espn_reads_and_closes():
    response = io.BytesIO(json.dumps({"events": []}).encode())
    calls = []

    def opener(url, timeout):
        calls.append((url, timeout))
        return response

    assert fetch_espn("20260317", opener=opener) == {"events": []}
    assert response.closed
    assert calls == [(
        "https://site.api.espn.com/apis/site/v2/sports/basketball/"
        "mens-college-basketball/scoreboard?dates=20260317&groups=100&limit=100",
        10,
    )]
