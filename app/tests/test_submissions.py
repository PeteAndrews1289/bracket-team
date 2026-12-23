from datetime import datetime, timedelta, timezone

import pytest

from bracket_pool.submissions import LATE_MESSAGE, Pool

EASTERN = timezone(timedelta(hours=-4))
DEADLINE = datetime(2027, 3, 16, 18, 40, tzinfo=EASTERN)
TICK = timedelta(microseconds=1)

# The earliest game is in a later position and a later round than the first one.
BRACKET = {
    "games": [
        {
            "id": "A",
            "slots": [{"team": "Duke"}, {"team": "Iona"}],
            # Later than the deadline, though its local time reads earlier.
            "starts_at": "2027-03-16T18:00:00-07:00",
        },
        {"id": "B", "slots": [{"team": "Yale"}, {"team": "Drake"}], "starts_at": None},
        {
            "id": "F",
            "slots": [{"winner_of": "A"}, {"winner_of": "B"}],
            "starts_at": "2027-03-16T18:40:00-04:00",
        },
        {"id": "G", "slots": [{"winner_of": "F"}, {"team": "Kent"}]},
    ]
}
GOOD = {"A": "Duke", "B": "Yale", "F": "Duke", "G": "Duke"}
LATE = {"accepted": False, "message": LATE_MESSAGE}


class Clock:
    def __init__(self):
        self.time = DEADLINE - timedelta(days=1)

    def __call__(self):
        return self.time


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def pool(clock):
    return Pool(BRACKET, clock)


def test_on_time_just_before_deadline(pool, clock):
    clock.time = (DEADLINE - TICK).astimezone(timezone.utc)
    assert pool.submit("u", {"picks": GOOD}) == {"accepted": True, "problems": []}
    assert pool.picks("u") == GOOD


@pytest.mark.parametrize("delay", [timedelta(0), TICK, timedelta(days=30)])
@pytest.mark.parametrize("request_body", [{"picks": {}}, {"picks": GOOD}, None, "x"])
def test_late_changes_nothing(pool, clock, delay, request_body):
    pool.submit("u", {"picks": {"A": "Iona"}})
    clock.time = DEADLINE + delay
    assert pool.submit("u", request_body) == LATE
    assert pool.picks("u") == {"A": "Iona"}


def test_keep_in_restores_picks_and_stores_before_changing(pool):
    stored = []
    pool.keep_in({"u": {"A": "Iona"}}, stored.append)
    assert pool.picks("u") == {"A": "Iona"}
    pool.submit("v", {"picks": GOOD})
    assert stored == [{"u": {"A": "Iona"}, "v": GOOD}]


def test_failed_store_changes_nothing(pool):
    def fail(picks):
        raise OSError("disk full")

    pool.keep_in({"u": {"A": "Iona"}}, fail)
    with pytest.raises(OSError):
        pool.submit("u", {"picks": GOOD})
    assert pool.picks("u") == {"A": "Iona"}


def test_utc_z_suffix(clock):
    bracket = {"games": [{**BRACKET["games"][0], "starts_at": "2027-03-16T22:40:00Z"}]}
    pool = Pool(bracket, clock)
    clock.time = DEADLINE
    assert pool.submit("u", {"picks": {}}) == LATE


def test_submission_replaces_all_picks(pool):
    pool.submit("u", {"picks": GOOD})
    result = pool.submit("u", {"picks": {"A": "Iona", "B": None}})
    assert result["accepted"]
    assert [p["game_id"] for p in result["problems"]] == ["B", "F", "G"]
    assert pool.picks("u") == {"A": "Iona", "B": None}


@pytest.mark.parametrize(
    "request_body",
    [
        None,
        "picks",
        [],
        {},
        {"picks": None},
        {"picks": [["A", "Duke"]]},
        {"picks": {1: "Duke"}},
        {"picks": {"A": 1}},
        {"picks": {"A": ["Duke"]}},
    ],
)
def test_malformed_request(pool, request_body):
    pool.submit("u", {"picks": GOOD})
    result = pool.submit("u", request_body)
    assert result["accepted"] is False
    assert result["message"] and result["message"] != LATE_MESSAGE
    assert pool.picks("u") == GOOD


@pytest.mark.parametrize(
    "picks, before, after",
    [
        (GOOD, "complete", "locked"),
        ({"A": "Duke"}, "needs_changes", "invalid"),
        ({}, "needs_changes", "invalid"),
    ],
)
def test_status(pool, clock, picks, before, after):
    assert pool.status("u") == "not_submitted"
    pool.submit("u", {"picks": picks})
    assert pool.status("u") == before
    clock.time = DEADLINE
    assert pool.status("u") == after
    assert pool.status("other") == "not_submitted"


def test_saved_picks_cannot_be_changed_from_outside(pool, clock):
    sent = dict(GOOD)
    pool.submit("u", {"picks": sent})
    clock.time = DEADLINE
    sent["A"] = "Iona"
    pool.picks("u")["A"] = "Iona"
    assert pool.picks("u") == GOOD
