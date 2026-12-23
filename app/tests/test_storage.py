import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bracket_pool.submissions import LATE_MESSAGE
from bracket_pool.web import create_app

ROOT = Path(__file__).resolve().parent.parent
BRACKET = json.loads((ROOT / "sample.json").read_text(encoding="utf-8"))["bracket"]
EARLY = datetime(2027, 3, 17, 12, tzinfo=timezone.utc)
LATE = datetime(2027, 3, 18, 16, tzinfo=timezone.utc)
FULL = {"Q1": "Ash", "Q2": "Cedar", "Q3": "Elm", "Q4": "Gum",
        "S1": "Ash", "S2": "Elm", "F": "Ash"}
NOT_SAVED = {"message": "Couldn't save. Try again."}


@pytest.fixture
def start(tmp_path):
    web = tmp_path / "web"
    data = tmp_path / "data"
    web.mkdir()
    data.mkdir()

    def make(time=EARLY, data_dir=str(data)):
        return create_app(BRACKET, lambda: time, dict, str(web), data_dir)

    make.data = data
    return make


def join(app, name):
    client = TestClient(app)
    assert client.post("/api/join", json={"name": name}).status_code == 200
    return client


def move(client, app):
    """The same browser, talking to another app."""
    other = TestClient(app)
    other.cookies.set("session", client.cookies["session"])
    return other


def save(client, picks):
    return client.put("/api/picks", json={"picks": picks})


def fail(*args):
    raise OSError(28, "No space left on device")


def test_restart_keeps_members_and_picks(start):
    app = start()
    ana = join(app, "Ana")
    bo = join(app, "Bo")
    assert save(ana, FULL).status_code == 200

    app = start()
    assert move(ana, app).get("/api/me").json() == {"name": "Ana", "picks": FULL}
    assert move(bo, app).get("/api/me").json() == {"name": "Bo", "picks": {}}
    rows = TestClient(app).get("/api/leaderboard").json()["rows"]
    assert rows == [{"rank": 1, "name": "Ana", "points": 0}]
    taken = TestClient(app).post("/api/join", json={"name": "ANA"})
    assert taken.status_code == 409
    assert save(move(bo, app), {"Q1": "Ash"}).status_code == 200
    assert move(bo, start()).get("/api/me").json()["picks"] == {"Q1": "Ash"}


def test_deadline_applies_after_restart(start):
    ana = join(start(), "Ana")
    save(ana, FULL)
    client = move(ana, start(LATE))
    assert save(client, {}).json() == {"message": LATE_MESSAGE}
    assert client.get("/api/me").json()["picks"] == FULL


@pytest.mark.parametrize("target", ["fsync", "replace"])
def test_failed_save_changes_nothing(start, monkeypatch, target):
    app = start()
    ana = join(app, "Ana")
    save(ana, {"Q1": "Ash"})
    monkeypatch.setattr(os, target, fail)

    response = save(ana, FULL)
    assert (response.status_code, response.json()) == (500, NOT_SAVED)
    visitor = TestClient(app)
    response = visitor.post("/api/join", json={"name": "Bo"})
    assert (response.status_code, response.json()) == (500, NOT_SAVED)
    assert "set-cookie" not in response.headers
    assert ana.get("/api/me").json()["picks"] == {"Q1": "Ash"}

    monkeypatch.undo()
    assert move(ana, start()).get("/api/me").json()["picks"] == {"Q1": "Ash"}
    join(app, "Bo")


@pytest.mark.parametrize("damage", [
    lambda content: b"",
    lambda content: content[:-5],
    lambda content: content.replace(b"Ana", b"Anb"),
])
def test_damaged_data_stops_the_start(start, damage):
    join(start(), "Ana")
    (path,) = start.data.iterdir()
    damaged = damage(path.read_bytes())
    path.write_bytes(damaged)
    with pytest.raises(ValueError):
        start()
    assert path.read_bytes() == damaged


def test_unfinished_save_is_ignored(start):
    ana = join(start(), "Ana")
    (start.data / "pool.json.tmp").write_bytes(b"half")
    assert move(ana, start()).get("/api/me").json()["name"] == "Ana"


def test_session_token_is_not_stored(start):
    ana = join(start(), "Ana")
    (path,) = start.data.iterdir()
    assert ana.cookies["session"].encode() not in path.read_bytes()


def test_without_data_dir_nothing_is_kept(start):
    ana = join(start(data_dir=None), "Ana")
    client = move(ana, start(data_dir=None))
    assert client.get("/api/me").json() == {"name": None, "picks": {}}
    assert list(start.data.iterdir()) == []
