"""QA tests for the web API of BP-5."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from bracket_pool.web import create_app

LATE = "Picks needed to be in before the earliest game started."
NAME_LENGTH = "Names need 1 to 30 characters."
TAKEN = "That name is taken."
BYE = "<b>Bye & Co</b>"

# Listed final first; the earliest game is listed last; six teams with two byes.
BRACKET = {
    "games": [
        {"id": "F", "round": 3, "starts_at": None,
         "slots": [{"winner_of": "S1"}, {"winner_of": "S2"}]},
        {"id": "S1", "round": 2, "slots": [{"team": "Top"}, {"winner_of": "A"}]},
        {"id": "S2", "round": 2, "starts_at": None,
         "slots": [{"winner_of": "B"}, {"team": BYE}]},
        {"id": "A", "round": 1, "starts_at": "2027-03-02T12:00:00Z",
         "slots": [{"team": "X"}, {"team": "Y"}]},
        {"id": "B", "round": 1, "starts_at": "2027-03-01T12:00:00Z",
         "slots": [{"team": "Z"}, {"team": "W"}]},
    ]
}
ORDER = ["F", "S1", "S2", "A", "B"]
DEADLINE = datetime(2027, 3, 1, 12, tzinfo=timezone.utc)

PICKS_X = {"A": "X", "B": "Z", "S1": "X", "S2": "Z", "F": "X"}
PICKS_TOP = {"A": "Y", "B": "Z", "S1": "Top", "S2": BYE, "F": "Top"}


class Server:
    def __init__(self, web_dir):
        self.time = DEADLINE - timedelta(days=1)
        self.winners = {}
        self.app = create_app(
            BRACKET, lambda: self.time, lambda: dict(self.winners), str(web_dir)
        )

    def visitor(self):
        return TestClient(self.app)

    def member(self, name):
        client = self.visitor()
        response = client.post("/api/join", json={"name": name})
        assert response.status_code == 200, response.text
        return client

    def lock(self):
        # After the earliest game, but before the other timed game.
        self.time = DEADLINE + timedelta(seconds=1)


@pytest.fixture
def server(tmp_path):
    (tmp_path / "index.html").write_text("<p>pool page</p>", encoding="utf-8")
    (tmp_path / "app.js").write_text("// pool script", encoding="utf-8")
    return Server(tmp_path)


def save(client, picks):
    return client.put("/api/picks", json={"picks": picks})


def rows(client):
    return [
        (r["rank"], r["name"], r["points"])
        for r in client.get("/api/leaderboard").json()["rows"]
    ]


def assert_error(response, status, message=None):
    assert response.status_code == status, response.text
    body = response.json()
    assert isinstance(body.get("message"), str) and body["message"]
    if message is not None:
        assert body["message"] == message


def cookie_attributes(response):
    parts = [p.strip() for p in response.headers["set-cookie"].split(";")]
    name, value = parts[0].split("=", 1)
    attributes = {}
    for part in parts[1:]:
        key, _, val = part.partition("=")
        attributes[key.lower()] = val.lower()
    return name, value, attributes


# Session cookie


def test_session_cookie_lasts_60_days_and_is_otherwise_unchanged(server):
    response = server.visitor().post("/api/join", json={"name": "Ana"})
    name, token, attributes = cookie_attributes(response)
    assert name == "session"
    assert attributes["max-age"] == str(60 * 24 * 60 * 60)
    assert "httponly" in attributes
    assert attributes["samesite"] == "strict"
    assert attributes["path"] == "/"
    assert "secure" not in attributes
    assert "domain" not in attributes
    assert len(token) >= 22  # 128 bits in base64
    assert token not in response.text


def test_tokens_differ_and_are_not_the_name(server):
    tokens = [server.member(n).cookies["session"] for n in ("Ana", "Bo", "Cy")]
    assert len(set(tokens)) == 3
    for token in tokens:
        forged = server.visitor()
        forged.cookies.set("session", token[:-1])
        assert forged.get("/api/me").json() == {"name": None, "picks": {}}


def test_reopened_browser_with_the_cookie_is_still_the_member(server):
    first = server.member("Ana")
    save(first, {"A": "X"})
    reopened = server.visitor()
    reopened.cookies.set("session", first.cookies["session"])
    assert reopened.get("/api/me").json() == {"name": "Ana", "picks": {"A": "X"}}


def test_forged_cookie_is_a_visitor(server):
    server.member("Ana")
    forged = server.visitor()
    forged.cookies.set("session", "Ana")
    assert forged.get("/api/me").json() == {"name": None, "picks": {}}
    assert_error(save(forged, {"A": "X"}), 401)


# Joining


@pytest.mark.parametrize("name", ["", "    ", "\t\n", "a" * 31])
def test_bad_name_length_is_refused_without_a_session(server, name):
    client = server.visitor()
    response = client.post("/api/join", json={"name": name})
    assert_error(response, 422, NAME_LENGTH)
    assert "set-cookie" not in response.headers
    assert client.post("/api/join", json={"name": "Ana"}).status_code == 200


@pytest.mark.parametrize("name", ["a", "a" * 30, "\U0001F3C0" * 30])
def test_name_length_is_counted_after_trimming(server, name):
    client = server.visitor()
    response = client.post("/api/join", json={"name": f"   {name}   "})
    assert response.json() == {"name": name}
    assert client.get("/api/me").json()["name"] == name


@pytest.mark.parametrize("second", ["ANA", "  ana  "])
def test_name_is_unique_ignoring_case_and_outer_spaces(server, second):
    server.member("Ana")
    client = server.visitor()
    response = client.post("/api/join", json={"name": second})
    assert_error(response, 409, TAKEN)
    assert client.get("/api/me").json()["name"] is None


def test_session_cannot_join_twice_before_or_after_deadline(server):
    client = server.member("Ana")
    assert_error(client.post("/api/join", json={"name": "Bo"}), 409)
    server.lock()
    assert_error(client.post("/api/join", json={"name": "Cy"}), 409)
    assert client.get("/api/me").json()["name"] == "Ana"
    server.time = DEADLINE - timedelta(days=1)
    server.member("Bo")  # the refused attempt did not reserve the name


def test_nobody_joins_after_the_deadline(server):
    server.lock()
    client = server.visitor()
    response = client.post("/api/join", json={"name": "Ana"})
    assert_error(response, 403, LATE)
    assert "set-cookie" not in response.headers
    assert_error(client.post("/api/join", json={"wrong": 1}), 403, LATE)


# Picking


def test_bracket_is_returned_as_given(server):
    assert server.visitor().get("/api/bracket").json() == BRACKET


def test_missing_is_in_bracket_order_and_picks_survive(server):
    client = server.member("Ana")
    assert save(client, {}).json() == {"missing": ORDER}
    assert save(client, {"B": "W", "S1": "Top"}).json() == {
        "missing": ["F", "S2", "A"]
    }
    assert client.get("/api/me").json()["picks"] == {"B": "W", "S1": "Top"}
    assert save(client, PICKS_TOP).json() == {"missing": []}
    assert client.get("/api/me").json()["picks"] == PICKS_TOP


@pytest.mark.parametrize(
    "picks",
    [
        {"S1": "X"},                     # feeder not picked
        {"A": "Y", "S1": "X"},           # feeder picked otherwise
        {"A": "X", "F": "X"},            # skips a round
        {"A": "Z"},                      # team from another game
        {"A": "x"},                      # wrong case
        {"nope": "X"},
        {"A": "X", "nope": "X"},
    ],
)
def test_impossible_picks_save_nothing(server, picks):
    client = server.member("Ana")
    save(client, PICKS_X)
    assert_error(save(client, picks), 422)
    assert client.get("/api/me").json()["picks"] == PICKS_X
    assert rows(client) == [(1, "Ana", 0)]


def test_late_save_changes_nothing(server):
    client = server.member("Ana")
    save(client, PICKS_X)
    server.lock()
    assert_error(save(client, PICKS_TOP), 403, LATE)
    assert_error(save(client, {}), 403, LATE)
    assert_error(client.put("/api/picks", content=b"junk"), 403, LATE)
    assert client.get("/api/me").json() == {"name": "Ana", "picks": PICKS_X}
    assert rows(server.visitor()) == [(1, "Ana", 0)]


def test_saving_without_joining_is_refused_even_when_late(server):
    client = server.visitor()
    assert_error(save(client, PICKS_X), 401)
    server.lock()
    assert_error(save(client, PICKS_X), 401)
    assert rows(client) == []


# Leaderboard


def test_only_complete_brackets_are_listed(server):
    ana = server.member("Ana")
    server.member("Never saved")
    bo = server.member("Bo")
    save(bo, {"A": "X"})
    save(ana, PICKS_X)
    assert rows(server.visitor()) == [(1, "Ana", 0)]
    save(ana, {k: v for k, v in PICKS_X.items() if k != "F"})
    assert rows(server.visitor()) == []


def test_scoring_ties_and_changing_results(server):
    for name, picks in (("Cy", PICKS_TOP), ("Bo", PICKS_X), ("Ana", PICKS_X)):
        save(server.member(name), picks)
    visitor = server.visitor()

    # Later games first: A=1, S1=2, F=4 points.
    server.winners = {"F": "X", "S1": "X", "S2": "Z", "B": "Z", "A": "X"}
    # Ana/Bo: 1+1+2+2+4 = 10. Cy: only B = 1.
    assert rows(visitor) == [(1, "Ana", 10), (1, "Bo", 10), (3, "Cy", 1)]

    server.lock()
    server.winners = {"S1": "Top", "A": "Y", "B": "W"}
    # Cy: A 1 + S1 2 = 3. Ana/Bo: 0.
    assert rows(visitor) == [(1, "Cy", 3), (2, "Ana", 0), (2, "Bo", 0)]

    server.winners = {}
    assert [(r, p) for r, _, p in rows(visitor)] == [(1, 0), (1, 0), (1, 0)]


# Safety


def test_members_only_touch_their_own_picks(server):
    ana = server.member("Ana")
    bo = server.member("Bo")
    save(ana, PICKS_X)
    save(bo, PICKS_TOP)
    assert ana.get("/api/me").json() == {"name": "Ana", "picks": PICKS_X}
    assert bo.get("/api/me").json() == {"name": "Bo", "picks": PICKS_TOP}
    assert_error(bo.put("/api/picks", json={"picks": {}, "name": "Ana"}), 422)
    assert ana.get("/api/me").json()["picks"] == PICKS_X
    visitor = server.visitor()
    assert visitor.get("/api/me").json() == {"name": None, "picks": {}}
    assert ana.cookies["session"] not in visitor.get("/api/leaderboard").text


def test_html_in_names_is_returned_unchanged(server):
    name = "<img src=x onerror=a()>"
    client = server.member(name)
    save(client, PICKS_X)
    assert client.get("/api/me").json()["name"] == name
    assert rows(client) == [(1, name, 0)]


JSON = "application/json"
BAD_BODIES = [
    (b"", JSON),
    (b"{", JSON),
    (b"null", JSON),
    (b"[]", JSON),
    (b'"text"', JSON),
    (b"\xff\xfe", JSON),
    (b"[" * 100_000, JSON),
    (b"{}", JSON),
]


@pytest.mark.parametrize(
    "body,content_type",
    BAD_BODIES
    + [
        (b'{"name": "Ana"}', "text/plain"),
        (b"name=Ana", "application/x-www-form-urlencoded"),
        (b'{"name": null}', JSON),
        (b'{"name": 5}', JSON),
        (b'{"name": ["Ana"]}', JSON),
        (b'{"name": "Ana", "extra": 1}', JSON),
        (b'{"name": "\\ud800"}', JSON),
    ],
)
def test_malformed_join_changes_nothing(server, body, content_type):
    client = server.visitor()
    response = client.post(
        "/api/join", content=body, headers={"Content-Type": content_type}
    )
    assert_error(response, 422)
    assert "set-cookie" not in response.headers
    server.member("Ana")


@pytest.mark.parametrize(
    "body,content_type",
    BAD_BODIES
    + [
        (b'{"picks": {}}', "text/plain"),
        (b'{"picks": null}', JSON),
        (b'{"picks": []}', JSON),
        (b'{"picks": {"A": null}}', JSON),
        (b'{"picks": {"A": ""}}', JSON),
        (b'{"picks": {"A": 1}}', JSON),
        (b'{"picks": {"A": ["X"]}}', JSON),
        (b'{"picks": {"A": "\\ud800"}}', JSON),
        (b'{"picks": {"\\ud800": "X"}}', JSON),
        (b'{"picks": {}, "extra": 1}', JSON),
    ],
)
def test_malformed_save_changes_nothing(server, body, content_type):
    client = server.member("Ana")
    save(client, PICKS_X)
    response = client.put(
        "/api/picks", content=body, headers={"Content-Type": content_type}
    )
    assert_error(response, 422)
    assert client.get("/api/me").json()["picks"] == PICKS_X


# Serving


def test_serves_the_page_and_its_files(server):
    client = server.visitor()
    assert "pool page" in client.get("/").text
    assert "pool script" in client.get("/app.js").text


@pytest.mark.parametrize("path", ["/api/bracket", "/api/me", "/api/leaderboard"])
def test_reads_are_not_cached(server, path):
    response = server.visitor().get(path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
