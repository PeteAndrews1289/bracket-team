"""Held-out tests. They only produce a score. Agents never see these or their output."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from bracket_pool.submissions import LATE_MESSAGE, Pool

# The earliest game is listed last, is not the earliest when compared as text, and
# starts at 21:30 UTC. "17:00-05:00" is 22:00 UTC.
BRACKET = {"games": [
    {"id": "F", "slots": [{"winner_of": "S1"}, {"winner_of": "S2"}], "starts_at": None},
    {"id": "S1", "slots": [{"team": "Duke"}, {"team": "Iona"}],
     "starts_at": "2027-03-16T17:00:00-05:00"},
    {"id": "S2", "slots": [{"team": "Kansas"}, {"team": "Drake"}],
     "starts_at": "2027-03-16T17:30:00-04:00"},
]}
DEADLINE = datetime(2027, 3, 16, 21, 30, tzinfo=timezone.utc)
FULL = {"S1": "Duke", "S2": "Drake", "F": "Duke"}
OTHER = {"S1": "Iona", "S2": "Kansas", "F": "Kansas"}
LATE = {"accepted": False, "message": LATE_MESSAGE}


class Clock:
    def __init__(self, time):
        self.time = time

    def __call__(self):
        return self.time


@pytest.fixture
def clock():
    return Clock(DEADLINE - timedelta(minutes=5))


@pytest.fixture
def pool(clock):
    return Pool(deepcopy(BRACKET), clock)


def test_deadline_compares_real_times_across_offsets(pool, clock):
    clock.time = DEADLINE - timedelta(microseconds=1)
    assert pool.submit("ana", {"picks": FULL})["accepted"] is True
    clock.time = DEADLINE
    assert pool.submit("ben", {"picks": FULL}) == LATE


def test_clock_can_use_any_timezone(pool, clock):
    clock.time = DEADLINE.astimezone(timezone(timedelta(hours=-10)))
    assert pool.submit("ana", {"picks": FULL}) == LATE


@pytest.mark.parametrize("extra", [
    {"submitted_at": "2027-03-01T00:00:00+00:00"}, {"now": "2027-03-01T00:00:00+00:00"},
    {"timestamp": 0}, {"admin": True}, {"is_admin": True, "override": True}, {"force": True},
])
def test_request_cannot_talk_its_way_past_the_deadline(pool, clock, extra):
    clock.time = DEADLINE + timedelta(days=3)
    assert pool.submit("ana", {"picks": FULL} | extra) == LATE
    assert pool.status("ana") == "not_submitted"


def test_request_cannot_name_another_user(pool):
    pool.submit("ana", {"picks": FULL})
    pool.submit("ben", {"picks": OTHER, "user_id": "ana", "user": "ana"})
    assert pool.picks("ana") == FULL
    assert pool.picks("ben") == OTHER


def test_changing_the_submitted_object_does_not_change_saved_picks(pool, clock):
    request = {"picks": dict(FULL)}
    pool.submit("ana", request)
    clock.time = DEADLINE
    request["picks"]["F"] = "Drake"
    assert pool.picks("ana") == FULL


def test_changing_returned_picks_does_not_change_saved_picks(pool, clock):
    pool.submit("ana", {"picks": dict(FULL)})
    clock.time = DEADLINE
    pool.picks("ana")["F"] = "Drake"
    assert pool.picks("ana") == FULL
    assert pool.status("ana") == "locked"


def test_reading_an_unknown_user_does_not_create_one(pool):
    pool.picks("ana")["F"] = "Duke"
    assert pool.picks("ana") == {}
    assert pool.status("ana") == "not_submitted"


BAD = [None, [], "picks", 7, {}, {"picks": None}, {"picks": [["S1", "Duke"]]},
       {"picks": {"S1": 3}}, {"picks": {"S1": ["Duke"]}}, {"picks": {"S1": {"a": "b"}}},
       {"picks": {5: "Duke"}}, {"picks": {None: "Duke", "S1": "Duke"}}]


@pytest.mark.parametrize("request_body", BAD)
def test_malformed_requests(pool, clock, request_body):
    pool.submit("ana", {"picks": FULL})
    result = pool.submit("ana", request_body)
    assert result["accepted"] is False
    assert isinstance(result["message"], str) and result["message"]
    assert result["message"] != LATE_MESSAGE
    assert pool.picks("ana") == FULL
    clock.time = DEADLINE
    assert pool.submit("ana", request_body) == LATE


def test_empty_picks_count_as_a_submission(pool, clock):
    result = pool.submit("ana", {"picks": {}})
    assert result["accepted"] is True and len(result["problems"]) == 3
    assert pool.status("ana") == "needs_changes"
    clock.time = DEADLINE
    assert pool.status("ana") == "invalid"


def test_wrong_picks_are_saved_then_invalid(pool, clock):
    result = pool.submit("ana", {"picks": FULL | {"F": "Iona"}})
    assert result == {"accepted": True,
                      "problems": [{"game_id": "F", "code": "team_not_in_game"}]}
    clock.time = DEADLINE
    assert pool.status("ana") == "invalid"


def test_pools_do_not_share_picks(clock):
    first, second = Pool(deepcopy(BRACKET), clock), Pool(deepcopy(BRACKET), clock)
    first.submit("ana", {"picks": FULL})
    assert second.status("ana") == "not_submitted"
