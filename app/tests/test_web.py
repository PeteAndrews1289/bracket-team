import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bracket_pool.submissions import BAD_REQUEST_MESSAGE, LATE_MESSAGE
from bracket_pool.web import create_app

ROOT = Path(__file__).resolve().parent.parent
BRACKET = json.loads((ROOT / "sample.json").read_text(encoding="utf-8"))["bracket"]
EARLY = datetime(2027, 3, 17, 12, tzinfo=timezone.utc)
LATE = datetime(2027, 3, 18, 16, tzinfo=timezone.utc)
FULL = {"Q1": "Ash", "Q2": "Cedar", "Q3": "Elm", "Q4": "Gum",
        "S1": "Ash", "S2": "Elm", "F": "Ash"}


@pytest.fixture
def clock():
    return {"now": EARLY}


@pytest.fixture
def results():
    return {}


@pytest.fixture
def app(tmp_path, clock, results):
    (tmp_path / "index.html").write_text("<p>page</p>", encoding="utf-8")
    (tmp_path / "app.js").write_text("// script", encoding="utf-8")
    return create_app(BRACKET, lambda: clock["now"], lambda: dict(results),
                      str(tmp_path))


def join(app, name):
    client = TestClient(app)
    assert client.post("/api/join", json={"name": name}).status_code == 200
    return client


def assert_error(response, status, message):
    assert response.status_code == status
    assert response.json() == {"message": message}


def test_serves_page_and_files(app):
    client = TestClient(app)
    assert client.get("/").text == "<p>page</p>"
    assert client.get("/app.js").text == "// script"


def test_bracket_and_visitor(app):
    client = TestClient(app)
    assert client.get("/api/bracket").json() == BRACKET
    response = client.get("/api/me")
    assert response.json() == {"name": None, "picks": {}}
    assert response.headers["cache-control"] == "no-store"


def test_join_trims_name_and_sets_cookie(app):
    client = TestClient(app)
    response = client.post("/api/join", json={"name": "  Ana "})
    assert response.json() == {"name": "Ana"}
    cookie = response.headers["set-cookie"].lower()
    for part in ("session=", "httponly", "samesite=strict", "path=/",
                 "max-age=5184000"):
        assert part in cookie
    assert "secure" not in cookie
    assert client.get("/api/me").json() == {"name": "Ana", "picks": {}}
    assert_error(client.post("/api/join", json={"name": "Bo"}), 409,
                 "You have already joined.")


@pytest.mark.parametrize("name", ["", "   ", "x" * 31])
def test_name_length(app, name):
    response = TestClient(app).post("/api/join", json={"name": name})
    assert_error(response, 422, "Names need 1 to 30 characters.")


def test_name_taken_ignoring_case(app):
    join(app, "Ana")
    response = TestClient(app).post("/api/join", json={"name": " ANA"})
    assert_error(response, 409, "That name is taken.")


@pytest.mark.parametrize("content, content_type", [
    (b"", "application/json"),
    (b"{", "application/json"),
    (b'{"name": "Ana"}', "text/plain"),
    (b'{"name": 1}', "application/json"),
    (b'{"name": "Ana", "x": 1}', "application/json"),
    (b'{"name": "\\ud800"}', "application/json"),
])
def test_malformed_join(app, content, content_type):
    client = TestClient(app)
    response = client.post("/api/join", content=content,
                           headers={"Content-Type": content_type})
    assert_error(response, 422, 'Send your name as {"name": text}.')
    assert client.get("/api/me").json()["name"] is None


def test_save_and_leaderboard(app, results):
    client = join(app, "Ana")
    response = client.put("/api/picks", json={"picks": {"Q1": "Ash"}})
    assert response.json() == {"missing": ["Q2", "Q3", "Q4", "S1", "S2", "F"]}
    assert client.get("/api/leaderboard").json() == {"rows": []}

    assert client.put("/api/picks", json={"picks": FULL}).json() == {"missing": []}
    assert client.get("/api/me").json() == {"name": "Ana", "picks": FULL}
    # Listed with the later game first.
    results.update({"S1": "Ash", "Q2": "Cedar", "Q1": "Ash"})
    rows = TestClient(app).get("/api/leaderboard").json()["rows"]
    assert rows == [{"rank": 1, "name": "Ana", "points": 4}]


@pytest.mark.parametrize("picks", [{"S1": "Ash"}, {"Q1": "Cedar"}, {"X": "Ash"}])
def test_picks_that_do_not_fit(app, picks):
    client = join(app, "Ana")
    assert_error(client.put("/api/picks", json={"picks": picks}), 422,
                 "Those picks don't fit the bracket.")
    assert client.get("/api/me").json()["picks"] == {}


@pytest.mark.parametrize("body", [
    {}, {"picks": []}, {"picks": {"Q1": None}}, {"picks": {"Q1": ""}},
    {"picks": {}, "name": "Ana"},
])
def test_malformed_picks(app, body):
    client = join(app, "Ana")
    assert_error(client.put("/api/picks", json=body), 422, BAD_REQUEST_MESSAGE)


def test_save_needs_a_session(app):
    client = TestClient(app)
    client.cookies.set("session", "made-up")
    assert_error(client.put("/api/picks", json={"picks": {}}), 401,
                 "Join the pool first.")


def test_late_requests(app, clock):
    client = join(app, "Ana")
    client.put("/api/picks", json={"picks": FULL})
    clock["now"] = LATE
    assert_error(client.put("/api/picks", content=b"nonsense"), 403, LATE_MESSAGE)
    assert_error(TestClient(app).post("/api/join", json={"name": "Bo"}), 403,
                 LATE_MESSAGE)
    assert client.get("/api/me").json()["picks"] == FULL
    assert len(client.get("/api/leaderboard").json()["rows"]) == 1
