"""QA tests for BP-6: picks survive a restart."""

import builtins
import copy
import errno
import io
import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from bracket_pool.web import create_app

LATE = "Picks needed to be in before the earliest game started."
TAKEN = "That name is taken."
NOT_SAVED = {"message": "Couldn't save. Try again."}

BRACKET = {
    "games": [
        {"id": "F", "round": 2, "starts_at": None,
         "slots": [{"winner_of": "A"}, {"winner_of": "B"}]},
        {"id": "A", "round": 1, "starts_at": "2027-03-01T12:00:00Z",
         "slots": [{"team": "X"}, {"team": "Y"}]},
        {"id": "B", "round": 1,
         "slots": [{"team": "Zoë 🏀"}, {"team": "<W & \"Co\">"}]},
    ]
}
DEADLINE = datetime(2027, 3, 1, 12, tzinfo=timezone.utc)
BEFORE = DEADLINE - timedelta(days=1)

FULL = {"A": "X", "B": "Zoë 🏀", "F": "X"}
OTHER = {"A": "Y", "B": "<W & \"Co\">", "F": "<W & \"Co\">"}
PARTIAL = {"B": "Zoë 🏀"}


class Pool:
    def __init__(self, tmp_path):
        self.web = tmp_path / "web"
        self.web.mkdir()
        (self.web / "index.html").write_text("<p>pool</p>", encoding="utf-8")
        self.data = tmp_path / "data"
        self.data.mkdir()
        self.time = BEFORE
        self.winners = {}
        self.app = None

    def start(self, bracket=BRACKET, **kwargs):
        kwargs.setdefault("data_dir", str(self.data))
        self.app = create_app(
            copy.deepcopy(bracket),
            lambda: self.time,
            lambda: dict(self.winners),
            str(self.web),
            **kwargs,
        )
        return self.app

    def visitor(self, token=None):
        client = TestClient(self.app)
        if token is not None:
            client.cookies.set("session", token)
        return client

    def member(self, name, picks=None):
        client = self.visitor()
        response = client.post("/api/join", json={"name": name})
        assert response.status_code == 200, response.text
        if picks is not None:
            assert save(client, picks).status_code == 200
        return client

    def back(self, client):
        """The same browser, talking to the current app."""
        return self.visitor(client.cookies["session"])


@pytest.fixture
def pool(tmp_path):
    pool = Pool(tmp_path)
    pool.start()
    return pool


def save(client, picks):
    return client.put("/api/picks", json={"picks": picks})


def me(client):
    return client.get("/api/me").json()


def board(client):
    return client.get("/api/leaderboard").json()["rows"]


def names(client):
    return sorted(row["name"] for row in board(client))


def stored_files(folder):
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


# Restarting


def test_everyone_is_back_with_their_picks_after_two_restarts(pool):
    members = {
        "Full": pool.member("Full", FULL),
        "Partial": pool.member("Partial", PARTIAL),
        "Emptied": pool.member("Emptied", FULL),
        "Never": pool.member("Never"),
    }
    assert save(members["Emptied"], {}).status_code == 200
    # A join after other members' saves must not lose them.
    members["Zed <b>"] = pool.member("Zed <b>", OTHER)
    members["Last"] = pool.member("Last")
    before = {name: me(client) for name, client in members.items()}

    pool.start()
    pool.start()

    for name, client in members.items():
        assert me(pool.back(client)) == before[name]
    assert before["Emptied"] == {"name": "Emptied", "picks": {}}
    assert names(pool.visitor()) == ["Full", "Zed <b>"]


def test_changes_made_after_a_restart_survive_the_next_one(pool):
    old = pool.member("Old", FULL)
    idle = pool.member("Idle", PARTIAL)
    pool.start()
    new = pool.member("New", OTHER)
    assert save(pool.back(old), PARTIAL).status_code == 200
    pool.start()

    assert me(pool.back(old)) == {"name": "Old", "picks": PARTIAL}
    assert me(pool.back(idle)) == {"name": "Idle", "picks": PARTIAL}
    assert me(pool.back(new)) == {"name": "New", "picks": OTHER}
    assert names(pool.visitor()) == ["New"]


def test_joined_without_picks_can_save_after_restart_and_cannot_rejoin(pool):
    ana = pool.member("Ana")
    pool.start()
    ana = pool.back(ana)
    again = ana.post("/api/join", json={"name": "Other"})
    assert again.status_code == 409
    assert again.json() == {"message": "You have already joined."}
    assert save(ana, FULL).status_code == 200
    assert me(ana) == {"name": "Ana", "picks": FULL}


@pytest.mark.parametrize(
    "taken, tried",
    [("Ana", "aNA"), ("Straße", "STRASSE"), ("  Bo  ", "bo"), ("Émile", "éMILE")],
)
def test_names_stay_taken_ignoring_case(pool, taken, tried):
    pool.member(taken)  # no picks saved
    pool.start()
    response = pool.visitor().post("/api/join", json={"name": tried})
    assert response.status_code == 409
    assert response.json() == {"message": TAKEN}
    assert "set-cookie" not in response.headers


def test_leaderboard_uses_the_results_returned_now(pool):
    pool.member("Ana", FULL)
    pool.member("Bea", OTHER)
    pool.member("Cy", PARTIAL)
    pool.winners = {"A": "Y"}
    first = board(pool.visitor())
    pool.start()
    assert board(pool.visitor()) == first

    # Results change while stopped: compare with an app that never restarted.
    results = {"A": "X", "B": "Zoë 🏀", "F": "X"}
    pool.winners = results
    pool.start()
    restarted = board(pool.visitor())
    pool.start(data_dir=None)
    pool.member("Ana", FULL)
    pool.member("Bea", OTHER)
    assert restarted == board(pool.visitor())


@pytest.mark.parametrize("late_by", [timedelta(0), timedelta(days=30)])
def test_deadline_passed_while_stopped(pool, late_by):
    ana = pool.member("Ana", FULL)
    idle = pool.member("Idle")
    pool.time = DEADLINE + late_by
    later = copy.deepcopy(BRACKET)
    later["games"][0]["starts_at"] = "2027-03-09T12:00:00Z"
    later["games"][2]["starts_at"] = "2027-03-02T12:00:00Z"
    pool.start(later)

    join = pool.visitor().post("/api/join", json={"name": "New"})
    assert (join.status_code, join.json()) == (403, {"message": LATE})
    for client in (pool.back(ana), pool.back(idle)):
        response = save(client, OTHER)
        assert (response.status_code, response.json()) == (403, {"message": LATE})
    assert me(pool.back(ana)) == {"name": "Ana", "picks": FULL}
    assert me(pool.back(idle)) == {"name": "Idle", "picks": {}}
    assert names(pool.visitor()) == ["Ana"]


# Without data_dir


@pytest.mark.parametrize("kwargs", [{}, {"data_dir": None}])
def test_without_data_dir_nothing_is_kept(tmp_path, monkeypatch, kwargs):
    pool = Pool(tmp_path)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)

    def start():
        pool.app = create_app(
            BRACKET, lambda: BEFORE, lambda: {}, str(pool.web), **kwargs
        )

    start()
    ana = pool.member("Ana", FULL)
    start()
    assert me(pool.back(ana)) == {"name": None, "picks": {}}
    assert board(pool.visitor()) == []
    pool.member("Ana")
    assert stored_files(cwd) == {}
    assert stored_files(pool.data) == {}


def test_empty_data_dir_starts_with_no_members(pool):
    assert board(pool.visitor()) == []
    assert me(pool.visitor()) == {"name": None, "picks": {}}
    pool.start()  # restarting before anything was saved is fine too
    pool.member("Ana")


# Damaged or unreadable data


@pytest.mark.parametrize(
    "damage",
    [
        lambda data: b"",
        lambda data: data[: len(data) // 2],
        lambda data: data[:-1],
        lambda data: b"\x00" * len(data),
        lambda data: b"{}",
        lambda data: data.replace(b"Ana", b"Anb"),
        lambda data: data + b"garbage",
    ],
    ids=["empty", "half", "short", "zeros", "empty-json", "altered", "appended"],
)
def test_damaged_data_stops_the_app_and_is_left_alone(pool, damage):
    pool.member("Ana", FULL)
    for name, content in stored_files(pool.data).items():
        changed = damage(content)
        if changed == content:  # e.g. the name isn't stored as plain text
            changed = content[:-3]
        (pool.data / name).write_bytes(changed)
    damaged = stored_files(pool.data)
    assert damaged, "nothing was stored in data_dir"

    for _ in range(2):  # a second attempt must not quietly succeed
        with pytest.raises(Exception):
            pool.start()
        assert stored_files(pool.data) == damaged


def under(path, folder):
    if not isinstance(path, (str, bytes, os.PathLike)):
        return False
    return os.path.abspath(os.fsdecode(path)).startswith(str(folder))


def test_unreadable_data_stops_the_app(pool, monkeypatch):
    pool.member("Ana", FULL)
    saved = stored_files(pool.data)
    real_open = builtins.open
    hit = []

    def denied(path, *args, **kwargs):
        if under(path, pool.data):
            hit.append(path)
            raise PermissionError(errno.EACCES, "denied")
        return real_open(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "open", denied)
        patch.setattr(io, "open", denied)
        try:
            pool.start()
        except Exception:
            pass
        else:
            if not hit:
                pytest.skip("the data isn't read with open()")
            pytest.fail("create_app started although the data couldn't be read")
    assert stored_files(pool.data) == saved


# Failing and interrupted saves


class HalfWriter:
    """A file whose first write stores only half, then fails."""

    def __init__(self, file, error):
        self._file = file
        self._error = error

    def write(self, data):
        self._file.write(data[: len(data) // 2])
        self._file.flush()
        raise self._error()

    def __getattr__(self, name):
        return getattr(self._file, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._file.close()


def inject(patch, point, folder, error):
    """Make storing fail at one step. Returns a list that is filled if it did."""
    hit = []

    def fail():
        hit.append(point)
        return error()

    if point in ("open", "write"):
        real_open = builtins.open

        def fake_open(path, mode="r", *args, **kwargs):
            writing = any(c in mode for c in "wax+")
            if not (writing and under(path, folder)):
                return real_open(path, mode, *args, **kwargs)
            if point == "open":
                raise fail()
            return HalfWriter(real_open(path, mode, *args, **kwargs), fail)

        patch.setattr(builtins, "open", fake_open)
        patch.setattr(io, "open", fake_open)
    else:
        def broken(*args, **kwargs):
            raise fail()

        for name in {"fsync": ["fsync"], "replace": ["replace", "rename"]}[point]:
            patch.setattr(os, name, broken)
    return hit


def disk_full():
    return OSError(errno.ENOSPC, "No space left on device")


POINTS = ["open", "write", "fsync", "replace"]


@pytest.mark.parametrize("point", POINTS)
def test_failed_save_and_join_change_nothing(pool, monkeypatch, point):
    ana = pool.member("Ana", FULL)

    with monkeypatch.context() as patch:
        hit = inject(patch, point, pool.data, disk_full)
        saved = save(ana, OTHER)
        visitor = pool.visitor()
        joined = visitor.post("/api/join", json={"name": "Bea"})
    if not hit:
        pytest.skip(f"storing doesn't use {point}")

    for response in (saved, joined):
        assert response.status_code == 500
        assert response.json() == NOT_SAVED
    assert "set-cookie" not in joined.headers
    assert me(ana) == {"name": "Ana", "picks": FULL}
    assert me(visitor) == {"name": None, "picks": {}}
    assert names(pool.visitor()) == ["Ana"]

    pool.start()
    assert me(pool.back(ana)) == {"name": "Ana", "picks": FULL}
    pool.member("bea")  # the name is still free


def test_later_successes_do_not_carry_failed_changes(pool, monkeypatch):
    ana = pool.member("Ana", FULL)
    cy = pool.member("Cy")

    with monkeypatch.context() as patch:
        inject(patch, "replace", pool.data, disk_full)
        assert save(ana, OTHER).status_code == 500
    # A join by someone else stores the pool again.
    pool.member("Dee")
    with monkeypatch.context() as patch:
        inject(patch, "replace", pool.data, disk_full)
        failed = pool.visitor().post("/api/join", json={"name": "Bea"})
        assert failed.status_code == 500
    # And so does a save.
    assert save(cy, PARTIAL).status_code == 200
    pool.start()

    assert me(pool.back(ana)) == {"name": "Ana", "picks": FULL}
    assert me(pool.back(cy)) == {"name": "Cy", "picks": PARTIAL}
    pool.member("Bea")


class Stopped(Exception):
    """Stands for the process dying: not an OSError, so nothing handles it."""


@pytest.mark.parametrize("point", POINTS)
def test_stop_during_a_save_leaves_all_old_or_all_new(pool, monkeypatch, point):
    ana = pool.member("Ana", FULL)
    bea = pool.member("Bea", PARTIAL)

    status = None
    with monkeypatch.context() as patch:
        inject(patch, point, pool.data, Stopped)
        try:
            status = save(ana, OTHER).status_code
        except Exception:
            pass
    pool.start()

    picks = me(pool.back(ana))["picks"]
    assert picks in ([OTHER] if status == 200 else [FULL, OTHER])
    assert me(pool.back(bea)) == {"name": "Bea", "picks": PARTIAL}
    # Whatever the stop left behind must not get in the way.
    assert save(pool.back(ana), PARTIAL).status_code == 200
    pool.start()
    assert me(pool.back(ana))["picks"] == PARTIAL


@pytest.mark.parametrize("point", POINTS)
def test_stop_during_the_very_first_join_still_starts(pool, monkeypatch, point):
    with monkeypatch.context() as patch:
        inject(patch, point, pool.data, Stopped)
        try:
            pool.visitor().post("/api/join", json={"name": "Ana"})
        except Exception:
            pass
    pool.start()
    pool.member("Bea", FULL)
    pool.start()
    assert names(pool.visitor()) == ["Bea"]
