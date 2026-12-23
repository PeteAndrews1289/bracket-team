"""Held-out tests. They only produce a score. Agents never see these or their output."""
import io
import json
from copy import deepcopy

import pytest

from bracket_pool.feed import fetch_espn, sync
from bracket_pool.scoring import Scoreboard

# Listed from the final down, so nothing can rely on the listing order.
BRACKET = {"games": [
    {"id": "F", "round": 3, "slots": [{"winner_of": "S1"}, {"winner_of": "S2"}]},
    {"id": "S2", "round": 2, "slots": [{"winner_of": "Q3"}, {"winner_of": "Q4"}]},
    {"id": "S1", "round": 2, "slots": [{"winner_of": "Q1"}, {"winner_of": "Q2"}]},
    {"id": "Q4", "round": 1, "slots": [{"team": "G"}, {"team": "H"}]},
    {"id": "Q3", "round": 1, "slots": [{"team": "E"}, {"team": "F"}]},
    {"id": "Q2", "round": 1, "slots": [{"team": "C"}, {"team": "D"}]},
    {"id": "Q1", "round": 1, "slots": [{"team": "A"}, {"team": "B"}]},
]}
IDS = {name: str(100 + i) for i, name in enumerate("ABCDEFGH")}
GAMES = [("A", "B"), ("C", "D"), ("E", "F"), ("G", "H"), ("A", "C"), ("E", "G"), ("E", "A")]
RESULTS = {"Q1": "A", "Q2": "C", "Q3": "E", "Q4": "G", "S1": "A", "S2": "E", "F": "E"}


def event(won, lost, completed=True, name="STATUS_FINAL", state="post", scores=("70", "60"),
          flip=False):
    sides = [{"team": {"id": IDS.get(won, won)}, "score": scores[0], "winner": True},
             {"team": {"id": IDS.get(lost, lost)}, "score": scores[1], "winner": False}]
    return {"id": f"{won}{lost}", "date": "2026-03-19T19:00Z", "competitions": [{
        "status": {"type": {"name": name, "state": state, "completed": completed}},
        "competitors": sides[::-1] if flip else sides}]}


def run(board, *days):
    return sync(board, deepcopy(BRACKET), dict(IDS), list(range(len(days))),
                lambda i: {"events": days[i]})


@pytest.fixture
def board():
    return Scoreboard(deepcopy(BRACKET), {"ana": dict(RESULTS)})


@pytest.fixture
def full(board):
    for game in ("Q1", "Q2", "Q3", "Q4", "S1", "S2", "F"):
        board.record(game, RESULTS[game])
    return board


def test_one_sync_fills_every_round_in_any_order(board):
    events = [event(w, l, flip=i % 2 == 0) for i, (w, l) in enumerate(GAMES)]
    report = run(board, events[:3:-1], events[3::-1])
    assert board.results() == RESULTS
    assert sorted(report["recorded"]) == sorted(RESULTS) and report["problems"] == []
    assert board.winners() == ["ana"]


def test_winner_flag_beats_the_score(board):
    # As text, "101" sorts before "71". The flag also wins if the score looks wrong.
    run(board, [event("A", "B", scores=("101", "71")), event("C", "D", scores=("0", "2"))])
    assert board.results() == {"Q1": "A", "Q2": "C"}


@pytest.mark.parametrize("name,state", [
    ("STATUS_POSTPONED", "post"), ("STATUS_CANCELED", "post"), ("STATUS_IN_PROGRESS", "in")])
def test_only_completed_games_count(board, name, state):
    game = event("A", "B", completed=False, name=name, state=state)
    assert run(board, [game]) == {"recorded": [], "problems": []}
    assert board.results() == {}


def test_scheduled_game_with_undecided_teams_is_not_a_problem(board):
    game = event("-1", "-2", completed=False, name="STATUS_SCHEDULED", state="pre")
    for side in game["competitions"][0]["competitors"]:
        del side["winner"]
    assert run(board, [game]) == {"recorded": [], "problems": []}


def test_correction_replays_later_rounds(full):
    # ESPN changes Q3 to F, and F then wins the semi-final and the final.
    report = run(full, [event("F", "A"), event("F", "G"), event("F", "E")])
    assert full.results() == RESULTS | {"Q3": "F", "S2": "F", "F": "F"}
    assert sorted(report["recorded"]) == ["F", "Q3", "S2"] and report["problems"] == []


def test_correction_leaves_games_that_no_longer_fit_as_problems(full):
    report = run(full, [event("F", "E"), event("E", "G"), event("E", "A")])
    assert full.results() == {"Q1": "A", "Q2": "C", "Q3": "F", "Q4": "G", "S1": "A"}
    assert report["recorded"] == ["Q3"] and len(report["problems"]) >= 2


def test_missing_or_reopened_games_keep_their_results(full):
    assert run(full, [])["problems"] == []
    assert run(full, [event("B", "A", completed=False, state="in")]) == {
        "recorded": [], "problems": []}
    assert full.results() == RESULTS


def test_disagreement_uses_neither_and_agreement_is_fine(board):
    report = run(board, [event("A", "B"), event("C", "D")],
                 [event("B", "A"), event("C", "D", flip=True)])
    assert board.results() == {"Q2": "C"}
    assert report["recorded"] == ["Q2"] and report["problems"]


def test_disagreement_keeps_an_earlier_result(full):
    report = run(full, [event("B", "A"), event("A", "B")])
    assert full.results() == RESULTS and report["recorded"] == [] and report["problems"]


@pytest.mark.parametrize("error", [OSError("x"), ValueError("x"), KeyError("x"), RuntimeError()])
def test_one_bad_day_does_not_stop_the_others(board, error):
    def fetch(date):
        if date == "bad":
            raise error
        return {"events": [event("A", "B")]}

    report = sync(board, BRACKET, IDS, ["bad", "good"], fetch)
    assert report["recorded"] == ["Q1"] and len(report["problems"]) == 1


@pytest.mark.parametrize("payload", [None, [], "down", 5, {}, {"events": None}, {"events": {}}])
def test_malformed_day(board, payload):
    days = [payload, {"events": [event("A", "B")]}]
    report = sync(board, BRACKET, IDS, [0, 1], days.__getitem__)
    assert report["recorded"] == ["Q1"] and len(report["problems"]) == 1


def broken(change):
    game = event("C", "D")
    change(game["competitions"][0])
    return game


BROKEN = [
    None, 7, "game", [], {}, {"competitions": None}, {"competitions": []},
    {"competitions": [None]}, {"competitions": [{}]},
    broken(lambda c: c.update(status=None)),
    broken(lambda c: c["status"].update(type="final")),
    broken(lambda c: c.update(competitors=None)),
    broken(lambda c: c["competitors"].pop()),
    broken(lambda c: c["competitors"].append(c["competitors"][1])),
    broken(lambda c: c["competitors"].__setitem__(1, None)),
    broken(lambda c: c["competitors"][1].update(team=None)),
    broken(lambda c: c["competitors"][1]["team"].pop("id")),
    broken(lambda c: c["competitors"][1]["team"].update(id=["103"])),
    broken(lambda c: c["competitors"][1]["team"].update(id=IDS["C"])),
    broken(lambda c: c["competitors"][1].update(winner=True)),
    broken(lambda c: c["competitors"][0].update(winner=False)),
]


@pytest.mark.parametrize("bad", BROKEN)
def test_malformed_event_is_skipped(board, bad):
    report = run(board, [deepcopy(bad), event("A", "B")])
    assert board.results() == {"Q1": "A"}
    assert report["recorded"] == ["Q1"] and report["problems"]
    assert all(isinstance(p, str) and p for p in report["problems"])


@pytest.mark.parametrize("won,lost", [("A", "999"), ("999", "998"), ("A", "H")])
def test_games_outside_the_bracket_are_reported(board, won, lost):
    report = run(board, [event(won, lost)])
    assert report["recorded"] == [] and report["problems"]
    assert board.results() == {}


def test_inputs_are_not_modified(board):
    day = {"events": [event("A", "B"), None]}
    bracket, ids, before = deepcopy(BRACKET), dict(IDS), deepcopy(day)
    sync(board, bracket, ids, ["d"], lambda d: day)
    assert (bracket, ids, day) == (BRACKET, IDS, before)


def test_fetch_closes_the_response_and_passes_errors_on():
    response = io.BytesIO(json.dumps({"events": [1]}).encode())
    assert fetch_espn("20260319", lambda url, timeout: response) == {"events": [1]}
    assert response.closed

    def refuse(url, timeout):
        raise TimeoutError

    with pytest.raises(TimeoutError):
        fetch_espn("20260319", refuse)
    with pytest.raises(ValueError):
        fetch_espn("20260319", lambda url, timeout: io.BytesIO(b"<html>"))
