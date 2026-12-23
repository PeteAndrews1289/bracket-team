"""Acceptance tests. Failures go back to the developer."""
import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bracket_pool.web import create_app

SAMPLE = json.loads((Path(__file__).resolve().parent.parent / "sample.json").read_text("utf-8"))
NOW = datetime.fromisoformat(SAMPLE["now"].replace("Z", "+00:00"))
PICKS = {"Q1": "Ash", "Q2": "Cedar", "Q3": "Elm", "Q4": "Gum", "S1": "Ash", "S2": "Elm", "F": "Ash"}


@pytest.fixture
def start(tmp_path):
    """Start the app. Calling it again with the same folder is a restart."""
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("<p>page</p>")
    (tmp_path / "data").mkdir()

    def start(**options):
        options = options or {"data_dir": str(tmp_path / "data")}
        return create_app(SAMPLE["bracket"], lambda: NOW, dict, str(tmp_path / "web"), **options)

    return start


def join(app, name):
    """Join as a new person and return their cookies."""
    client = TestClient(app)
    assert client.post("/api/join", json={"name": name}).status_code == 200
    return dict(client.cookies)


def test_members_and_picks_survive_a_restart(start):
    app = start()
    ana, ben = join(app, "Ana"), join(app, "Ben")
    saved = TestClient(app, cookies=ana).put("/api/picks", json={"picks": PICKS})
    assert saved.json() == {"missing": []}

    app = start()
    assert TestClient(app, cookies=ana).get("/api/me").json() == {"name": "Ana", "picks": PICKS}
    assert TestClient(app, cookies=ben).get("/api/me").json() == {"name": "Ben", "picks": {}}
    assert TestClient(app).get("/api/leaderboard").json() == {
        "rows": [{"rank": 1, "name": "Ana", "points": 0}]}
    taken = TestClient(app).post("/api/join", json={"name": "ANA"})
    assert (taken.status_code, taken.json()) == (409, {"message": "That name is taken."})


def test_member_can_keep_changing_picks_after_a_restart(start):
    app = start()
    ana = join(app, "Ana")
    TestClient(app, cookies=ana).put("/api/picks", json={"picks": PICKS})
    changed = {"Q1": "Birch"}
    assert TestClient(start(), cookies=ana).put(
        "/api/picks", json={"picks": changed}).status_code == 200
    assert TestClient(start(), cookies=ana).get("/api/me").json()["picks"] == changed


@pytest.mark.parametrize("options", [{"data_dir": None}])
def test_without_data_dir_a_new_app_is_empty(start, options):
    ana = join(start(**options), "Ana")
    app = start(**options)
    assert TestClient(app, cookies=ana).get("/api/me").json() == {"name": None, "picks": {}}
    join(app, "Ana")
