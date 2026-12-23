"""Acceptance tests whose failures are sent back to the developer agent."""
from datetime import datetime, timedelta

from bracket_pool.submissions import LATE_MESSAGE, Pool

NOON = datetime.fromisoformat("2027-03-16T12:00:00-04:00")
BRACKET = {"games": [
    {"id": "S1", "slots": [{"team": "Duke"}, {"team": "Iona"}],
     "starts_at": "2027-03-16T12:00:00-04:00"},
    {"id": "S2", "slots": [{"team": "Kansas"}, {"team": "Drake"}],
     "starts_at": "2027-03-16T14:30:00-04:00"},
    {"id": "F", "slots": [{"winner_of": "S1"}, {"winner_of": "S2"}]},
]}
FULL = {"S1": "Duke", "S2": "Drake", "F": "Duke"}
LATE = {"accepted": False, "message": LATE_MESSAGE}


class Clock:
    def __init__(self, time):
        self.time = time

    def __call__(self):
        return self.time


def make(before=timedelta(hours=1)):
    clock = Clock(NOON - before)
    return Pool(BRACKET, clock), clock


def test_complete_bracket_locks():
    pool, clock = make()
    assert pool.status("ana") == "not_submitted"
    assert pool.submit("ana", {"picks": FULL}) == {"accepted": True, "problems": []}
    assert pool.status("ana") == "complete"
    clock.time = NOON
    assert pool.status("ana") == "locked"
    assert pool.picks("ana") == FULL


def test_incomplete_bracket_can_be_saved_but_is_invalid_at_the_deadline():
    pool, clock = make()
    assert pool.submit("ana", {"picks": {"S1": "Duke", "S2": "Drake"}}) == {
        "accepted": True, "problems": [{"game_id": "F", "code": "missing_pick"}]}
    assert pool.status("ana") == "needs_changes"
    clock.time = NOON
    assert pool.status("ana") == "invalid"


def test_exact_deadline():
    pool, clock = make(timedelta(microseconds=1))
    assert pool.submit("ana", {"picks": FULL})["accepted"] is True
    clock.time = NOON
    assert pool.submit("ben", {"picks": FULL}) == LATE
    assert pool.status("ben") == "not_submitted"


def test_late_change_keeps_the_saved_picks():
    pool, clock = make()
    pool.submit("ana", {"picks": FULL})
    clock.time = NOON + timedelta(days=2)
    assert pool.submit("ana", {"picks": FULL | {"F": "Drake"}}) == LATE
    assert pool.picks("ana") == FULL


def test_new_submission_replaces_the_old_one():
    pool, _ = make()
    pool.submit("ana", {"picks": FULL})
    pool.submit("ana", {"picks": {"S1": "Iona"}})
    assert pool.picks("ana") == {"S1": "Iona"}


def test_malformed_request_is_refused():
    pool, _ = make()
    pool.submit("ana", {"picks": FULL})
    result = pool.submit("ana", {"picks": "Duke"})
    assert result["accepted"] is False and result["message"]
    assert pool.picks("ana") == FULL
