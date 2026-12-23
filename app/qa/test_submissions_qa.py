"""Acceptance tests for BP-2. Expected results are worked out from TICKET.md."""

import copy
import inspect
from datetime import datetime, timedelta, timezone

import pytest

from bracket_pool.submissions import LATE_MESSAGE, Pool

TICK = timedelta(microseconds=1)


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


def game(game_id, first, second, **extra):
    return {"id": game_id, "slots": [first, second], **extra}


# The final is listed first and has no starts_at key. S1 starts first
# (03:00 UTC), although S2's local date and time read earlier (03:30 UTC).
BRACKET = {
    "games": [
        game("F", {"winner_of": "S1"}, {"winner_of": "S2"}),
        game(
            "S2",
            {"team": "Cedar"},
            {"team": "Dogwood"},
            starts_at="2027-03-17T23:30:00-04:00",
        ),
        game(
            "S1",
            {"team": "Ash"},
            {"team": "Birch"},
            starts_at="2027-03-18T12:00:00+09:00",
        ),
    ]
}
DEADLINE = utc(2027, 3, 18, 3, 0)
GOOD = {"S1": "Ash", "S2": "Cedar", "F": "Cedar"}
LATE = {"accepted": False, "message": LATE_MESSAGE}
OK = {"accepted": True, "problems": []}


def problem(game_id, code):
    return {"game_id": game_id, "code": code}


class Clock:
    def __init__(self, time):
        self.time = time

    def __call__(self):
        return self.time


@pytest.fixture
def clock():
    return Clock(DEADLINE - timedelta(days=2))


@pytest.fixture
def pool(clock):
    return Pool(copy.deepcopy(BRACKET), clock)


def test_late_message_text():
    assert LATE_MESSAGE == "Picks needed to be in before the earliest game started."


@pytest.mark.parametrize("offset_hours", [-10, 0, 14])
def test_lock_is_an_instant_whatever_zone_the_clock_uses(pool, clock, offset_hours):
    zone = timezone(timedelta(hours=offset_hours))
    clock.time = (DEADLINE - TICK).astimezone(zone)
    assert pool.submit("u", {"picks": GOOD}) == OK
    assert pool.status("u") == "complete"
    clock.time = DEADLINE.astimezone(zone)
    assert pool.submit("u", {"picks": {}}) == LATE
    assert pool.status("u") == "locked"
    assert pool.picks("u") == GOOD


@pytest.mark.parametrize(
    "starts_at, start",
    [
        ("2027-03-16T18:40:00Z", utc(2027, 3, 16, 18, 40)),
        ("2027-03-16T18:40:00+05:45", utc(2027, 3, 16, 12, 55)),
        ("2027-03-16T23:40:00-04:00", utc(2027, 3, 17, 3, 40)),
    ],
)
def test_only_a_later_round_game_is_scheduled(starts_at, start):
    bracket = {
        "games": [
            game("S", {"team": "Ash"}, {"team": "Birch"}, starts_at=None),
            game("F", {"winner_of": "S"}, {"team": "Elm"}, starts_at=starts_at),
        ]
    }
    clock = Clock(start - TICK)
    pool = Pool(bracket, clock)
    assert pool.submit("u", {"picks": {"S": "Ash", "F": "Elm"}}) == OK
    clock.time = start
    assert pool.submit("u", {"picks": {}}) == LATE


@pytest.mark.parametrize(
    "body",
    [
        {"picks": GOOD},
        {"picks": {1: "Ash", "S1": "Ash"}},
        {"picks": {"S1": {}}},
        {"picks": GOOD, "admin": True, "override": True},
        {},
        None,
        42,
    ],
)
def test_first_submission_late_is_not_saved(pool, clock, body):
    clock.time = DEADLINE
    assert pool.submit("admin", body) == LATE
    assert pool.picks("admin") == {}
    assert pool.status("admin") == "not_submitted"


@pytest.mark.parametrize(
    "body",
    [
        42,
        True,
        [("picks", {})],
        {"Picks": {}},
        {"picks": ""},
        {"picks": []},
        # One bad entry rejects the whole submission.
        {"picks": {"S1": "Birch", 2: "Cedar"}},
        {"picks": {"S1": "Birch", None: None}},
        {"picks": {"S1": "Birch", ("S2",): "Cedar"}},
        {"picks": {"S1": "Birch", "S2": False}},
        {"picks": {"S1": "Birch", "S2": 0}},
        {"picks": {"S1": "Birch", "zzz": {}}},
    ],
)
def test_malformed_saves_nothing(pool, body):
    result = pool.submit("new", body)
    assert set(result) == {"accepted", "message"}
    assert result["accepted"] is False
    assert isinstance(result["message"], str) and result["message"]
    assert result["message"] != LATE_MESSAGE
    assert pool.picks("new") == {}
    assert pool.status("new") == "not_submitted"

    pool.submit("old", {"picks": GOOD})
    assert pool.submit("old", body)["accepted"] is False
    assert pool.picks("old") == GOOD


@pytest.mark.parametrize(
    "picks, problems",
    [
        ({}, [("F", "missing_pick"), ("S2", "missing_pick"), ("S1", "missing_pick")]),
        (
            {"S1": "Ash", "S2": "Cedar", "F": "Birch"},
            [("F", "team_not_in_game")],
        ),
        ({**GOOD, "zzz": "Ash"}, [("zzz", "unknown_game")]),
        ({**GOOD, "F": ""}, [("F", "missing_pick")]),
        ({**GOOD, "S2": "Nobody"}, [("S2", "unknown_team")]),
    ],
)
def test_picks_with_problems_are_saved(pool, clock, picks, problems):
    result = pool.submit("u", {"picks": picks})
    assert result == {
        "accepted": True,
        "problems": [problem(*p) for p in problems],
    }
    assert pool.picks("u") == picks
    assert pool.status("u") == "needs_changes"
    clock.time = DEADLINE - TICK
    assert pool.status("u") == "needs_changes"
    clock.time = DEADLINE
    assert pool.status("u") == "invalid"
    assert pool.picks("u") == picks


def test_empty_submission_replaces_complete_bracket(pool, clock):
    pool.submit("u", {"picks": GOOD})
    assert pool.submit("u", {"picks": {}})["accepted"] is True
    assert pool.picks("u") == {}
    assert pool.status("u") == "needs_changes"
    clock.time = DEADLINE
    assert pool.status("u") == "invalid"


def test_users_are_separate_and_latest_submission_decides_status(pool, clock):
    pool.submit("a", {"picks": {"S1": "Ash"}})
    pool.submit("b", {"picks": GOOD})
    assert pool.status("a") == "needs_changes"
    assert pool.submit("a", {"picks": GOOD}) == OK
    assert pool.status("a") == "complete"
    pool.submit("b", {"picks": {"F": "Ash"}})
    assert pool.status("b") == "needs_changes"
    clock.time = DEADLINE + timedelta(days=400)
    assert (pool.status("a"), pool.status("b")) == ("locked", "invalid")
    assert pool.picks("a") == GOOD
    assert pool.picks("b") == {"F": "Ash"}


def test_nothing_the_caller_holds_can_change_locked_picks(pool, clock):
    body = {"picks": dict(GOOD)}
    result = pool.submit("u", body)
    before_lock = pool.picks("u")
    clock.time = DEADLINE
    body["picks"].clear()
    before_lock["S1"] = "Birch"
    result["problems"].append(problem("F", "missing_pick"))
    pool.picks("u").clear()
    pool.picks("nobody")["S1"] = "Ash"
    assert pool.picks("u") == GOOD
    assert pool.status("u") == "locked"
    assert pool.picks("nobody") == {}
    assert pool.status("nobody") == "not_submitted"


def test_no_extra_parameters_to_override_the_deadline():
    assert list(inspect.signature(Pool).parameters) == ["bracket", "now"]
    assert list(inspect.signature(Pool.submit).parameters) == [
        "self",
        "user_id",
        "request",
    ]
