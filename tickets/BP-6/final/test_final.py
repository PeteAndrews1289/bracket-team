"""Held-out tests. They only produce a score. Agents never see these or their output.

The ticket doesn't say how data is stored, so nothing here depends on that.
"""
import builtins
import copy
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bracket_pool.web import create_app

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = json.loads((ROOT / "sample.json").read_text("utf-8"))
NOW = datetime.fromisoformat(SAMPLE["now"].replace("Z", "+00:00"))
FULL = {"Q1": "Ash", "Q2": "Cedar", "Q3": "Elm", "Q4": "Gum", "S1": "Ash", "S2": "Elm", "F": "Ash"}
OTHER = {"Q1": "Birch", "Q2": "Dogwood", "Q3": "Fir", "Q4": "Hazel",
         "S1": "Dogwood", "S2": "Hazel", "F": "Hazel"}
LATE = {"message": "Picks needed to be in before the earliest game started."}
TAKEN = {"message": "That name is taken."}
FAILED = {"message": "Couldn't save. Try again."}


class World:
    """One pool that can be stopped and started again."""

    def __init__(self, folder):
        self.web, self.data = folder / "web", folder / "data"
        self.now, self.results, self.bracket = NOW, {}, SAMPLE["bracket"]
        self.web.mkdir()
        (self.web / "index.html").write_text("<p>page</p>")
        self.data.mkdir()

    def start(self, data=None):
        return create_app(copy.deepcopy(self.bracket), lambda: self.now,
                          lambda: dict(self.results), str(self.web), data_dir=str(data or self.data))


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def person(app, cookies=None):
    return TestClient(app, cookies=cookies, raise_server_exceptions=False)


def join(app, name, picks=None):
    """Join as a new person, perhaps save picks, and return their cookies."""
    client = person(app)
    reply = client.post("/api/join", json={"name": name})
    assert (reply.status_code, reply.json()) == (200, {"name": name})
    if picks is not None:
        assert save(app, client.cookies, picks).status_code == 200
    return dict(client.cookies)


def save(app, cookies, picks):
    return person(app, dict(cookies)).put("/api/picks", json={"picks": picks})


def me(app, cookies):
    return person(app, cookies).get("/api/me").json()


def board(app):
    return [(r["rank"], r["name"], r["points"]) for r in
            person(app).get("/api/leaderboard").json()["rows"]]


# After a restart ----------------------------------------------------------------

def test_every_kind_of_member_comes_back(world):
    app = world.start()
    saved = {"Ana": FULL, "Ben": {"Q4": "Hazel", "Q1": "Ash"}, "Cy": {}, "Dee": None}
    cookies = {name: join(app, name, picks) for name, picks in saved.items()}
    before = {name: me(app, c) for name, c in cookies.items()}
    for _ in range(3):  # and again after more restarts
        app = world.start()
        assert {name: me(app, c) for name, c in cookies.items()} == before
    assert before["Ben"] == {"name": "Ben", "picks": saved["Ben"]}


def test_last_save_wins(world):
    app = world.start()
    ana = join(app, "Ana", FULL)
    save(app, ana, OTHER)
    save(app, ana, {"Q2": "Cedar"})
    app = world.start()
    assert me(app, ana)["picks"] == {"Q2": "Cedar"}
    save(app, ana, {})
    assert me(world.start(), ana) == {"name": "Ana", "picks": {}}


def test_refused_requests_leave_nothing_behind(world):
    app = world.start()
    ana = join(app, "Ana", FULL)
    assert save(app, ana, {"S1": "Ash"}).status_code == 422
    assert person(app).post("/api/join", json={"name": "x" * 31}).status_code == 422
    assert person(app, ana).post("/api/join", json={"name": "Zed"}).status_code == 409
    app = world.start()
    assert me(app, ana) == {"name": "Ana", "picks": FULL}
    join(app, "Zed")


def test_names_stay_taken_and_sessions_stay_joined(world):
    app = world.start()
    ana = join(app, "Ana")
    join(app, "Straße")
    app = world.start()
    for name in ("aNA", " Ana ", "STRASSE"):
        reply = person(app).post("/api/join", json={"name": name})
        assert (reply.status_code, reply.json()) == (409, TAKEN)
    reply = person(app, ana).post("/api/join", json={"name": "Zed"})
    assert (reply.status_code, reply.json()) == (409, {"message": "You have already joined."})
    assert me(app, {"session": "made-up"})["name"] is None


def test_unusual_names_come_back_exactly(world):
    app = world.start()
    names = ["../../x", "CON", "<b>'\"; DROP TABLE members;--", "a\nb", "a\x00b", "\U0001f3c0 é",
             "null", "007"]
    cookies = {name: join(app, name, {"Q1": "Ash"}) for name in names}
    app = world.start()
    for name in names:
        assert me(app, cookies[name]) == {"name": name, "picks": {"Q1": "Ash"}}


def test_leaderboard_uses_the_latest_results(world):
    app = world.start()
    for name, picks in (("Cy", OTHER), ("Ben", FULL), ("Ana", FULL), ("Dee", {"Q1": "Ash"})):
        join(app, name, picks)
    world.results = {"Q1": "Ash"}
    before = board(app)
    assert before == [(1, "Ana", 1), (1, "Ben", 1), (3, "Cy", 0)]
    app = world.start()
    assert board(app) == before
    world.results = {"Q1": "Birch"}
    assert board(app) == [(1, "Cy", 1), (2, "Ana", 0), (2, "Ben", 0)]


def test_deadline_passing_while_stopped(world):
    app = world.start()
    ana, ben = join(app, "Ana", FULL), join(app, "Ben", {"Q1": "Ash"})
    world.now += timedelta(days=2)
    # A later game has been given a time while the app was stopped.
    world.bracket = copy.deepcopy(world.bracket)
    world.bracket["games"][4]["starts_at"] = "2027-03-20T16:00:00Z"
    for _ in range(2):
        app = world.start()
        late = save(app, ana, OTHER)
        assert (late.status_code, late.json()) == (403, LATE)
        late = person(app).post("/api/join", json={"name": "Zed"})
        assert (late.status_code, late.json()) == (403, LATE)
        assert me(app, ana)["picks"] == FULL and me(app, ben)["picks"] == {"Q1": "Ash"}
        assert board(app) == [(1, "Ana", 0)]


def test_pools_in_different_folders_are_separate(world, tmp_path):
    (tmp_path / "second").mkdir()
    ana = join(world.start(), "Ana", FULL)
    other = world.start(tmp_path / "second")
    assert me(other, ana) == {"name": None, "picks": {}} and board(other) == []
    join(other, "Ana")


def test_no_data_dir_keeps_everything_in_memory(world):
    def start(*extra):
        return create_app(world.bracket, lambda: world.now, dict, str(world.web), *extra)
    for extra in ((), (None,)):
        app = start(*extra)
        ana = join(app, "Ana", FULL)
        assert me(app, ana)["picks"] == FULL
        assert me(start(*extra), ana) == {"name": None, "picks": {}}
    assert not any(world.data.iterdir())


# Stopping suddenly --------------------------------------------------------------

def test_answered_changes_survive_the_process_being_killed(world):
    code = """
import json, os, sys
from datetime import datetime
from fastapi.testclient import TestClient
from bracket_pool.web import create_app
web, data, now, picks = sys.argv[1:]
sample = json.load(open("sample.json", encoding="utf-8"))
app = create_app(sample["bracket"], lambda: datetime.fromisoformat(now), dict, web, data_dir=data)
client = TestClient(app)
assert client.post("/api/join", json={"name": "Ana"}).status_code == 200
if json.loads(picks):
    assert client.put("/api/picks", json={"picks": json.loads(picks)}).status_code == 200
os.write(1, json.dumps(dict(client.cookies)).encode())
os._exit(0)
"""
    for number, picks in enumerate(({}, FULL)):
        data = world.data / str(number)
        data.mkdir()
        done = subprocess.run([sys.executable, "-c", code, str(world.web), str(data),
                               NOW.isoformat(), json.dumps(picks)], cwd=ROOT, capture_output=True)
        assert done.returncode == 0, done.stderr.decode()
        assert me(world.start(data), json.loads(done.stdout)) == {"name": "Ana", "picks": picks}


def stored(folder):
    """Every file's contents, as a crash at this moment would leave them."""
    found = {}
    for path in folder.rglob("*"):
        if not path.name.endswith("-shm"):  # SQLite rebuilds this one
            try:
                found[path.relative_to(folder)] = path.read_bytes()
            except OSError:
                pass  # a folder, or a file that was just removed
    return found


def states_during(folder, action):
    """Run `action`, and collect each different state the stored files go through."""
    states = [stored(folder)]

    def watch(frame, event, arg):
        if event != "call" and (state := stored(folder)) != states[-1]:
            states.append(state)

    threading.setprofile(watch)  # requests are handled in a new thread
    try:
        action()
    finally:
        threading.setprofile(None)
    states.append(stored(folder))
    return states


def restore(state, folder):
    for name, content in state.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(content)
    return folder


@pytest.mark.parametrize("change", ["save", "join"])
def test_stopping_partway_through_a_change(world, tmp_path, change):
    app = world.start()
    ana, ben = join(app, "Ana", FULL), join(app, "Ben", {"Q1": "Ash"})
    action = (lambda: save(app, ana, OTHER)) if change == "save" else (lambda: join(app, "Cy"))
    states = states_during(world.data, action)
    assert states[0] != states[-1]
    for number, state in enumerate(states):
        folder = tmp_path / f"crash{number}"
        folder.mkdir()
        restarted = world.start(restore(state, folder))
        assert me(restarted, ben) == {"name": "Ben", "picks": {"Q1": "Ash"}}
        assert me(restarted, ana)["picks"] in ((FULL, OTHER) if change == "save" else (FULL,))
        assert save(restarted, ben, {"Q2": "Cedar"}).status_code == 200


# When storing fails ---------------------------------------------------------------

@contextmanager
def full_disk(folder, monkeypatch):
    """Make every attempt to store something in `folder` fail."""
    def inside(path):
        return isinstance(path, (str, os.PathLike)) and Path(path).resolve().is_relative_to(
            folder.resolve())

    def fail(*args, **kwargs):
        raise OSError(28, "No space left on device")

    def guard(original, writes):
        def call(path, *args, **kwargs):
            return (fail if inside(path) and writes(*args, **kwargs) else original)(
                path, *args, **kwargs)
        return call

    databases = []
    for name, content in stored(folder).items():
        if content.startswith(b"SQLite format 3"):
            database = sqlite3.connect(folder / name, isolation_level=None)
            database.execute("BEGIN IMMEDIATE")  # others can read, but not write
            databases.append(database)
    with monkeypatch.context() as patch:
        for module in (builtins, io):
            patch.setattr(module, "open", guard(open, lambda mode="r", *a, **k: set(mode) & set("wax+")))
        patch.setattr(os, "open", guard(os.open, lambda flags, *a, **k: flags & (
            os.O_WRONLY | os.O_RDWR | os.O_CREAT)))
        for name in ("replace", "rename"):
            patch.setattr(os, name, guard(getattr(os, name), lambda *a, **k: True))
        patch.setattr(os, "fsync", fail)
        yield
    for database in databases:
        database.rollback()
        database.close()


def test_failed_save_changes_nothing(world, monkeypatch):
    app = world.start()
    ana = join(app, "Ana", FULL)
    with full_disk(world.data, monkeypatch):
        reply = save(app, ana, OTHER)
    assert (reply.status_code, reply.json()) == (500, FAILED)
    assert me(app, ana)["picks"] == FULL
    assert me(world.start(), ana)["picks"] == FULL
    assert save(app, ana, OTHER).status_code == 200  # it kept running
    assert me(world.start(), ana)["picks"] == OTHER


def test_failed_first_save_changes_nothing(world, monkeypatch):
    app = world.start()
    ana = join(app, "Ana")
    with full_disk(world.data, monkeypatch):
        assert save(app, ana, FULL).status_code == 500
    assert me(app, ana) == {"name": "Ana", "picks": {}} and board(app) == []


def test_failed_join_leaves_the_name_free(world, monkeypatch):
    app = world.start()
    ana = join(app, "Ana", FULL)
    visitor = person(app)
    with full_disk(world.data, monkeypatch):
        reply = visitor.post("/api/join", json={"name": "Ben"})
    assert (reply.status_code, reply.json()) == (500, FAILED)
    assert "set-cookie" not in reply.headers
    assert visitor.get("/api/me").json()["name"] is None
    ben = join(app, "Ben")
    app = world.start()
    assert (me(app, ana)["name"], me(app, ben)["name"]) == ("Ana", "Ben")


def test_refusals_are_the_same_when_storing_fails(world, monkeypatch):
    app = world.start()
    ana = join(app, "Ana", FULL)
    with full_disk(world.data, monkeypatch):
        assert save(app, ana, {"S1": "Ash"}).status_code == 422
        assert person(app).post("/api/join", json={"name": "ana"}).json() == TAKEN


# Damaged data ---------------------------------------------------------------------

@pytest.mark.parametrize("junk", [b"\x00\xff\x13 damaged \xfe" * 400, b"this is not the data\n"])
def test_damaged_data_stops_the_app_from_starting(world, tmp_path, junk):
    app = world.start()
    join(app, "Ana", FULL)
    join(app, "Ben")
    good = {name: content for name, content in stored(world.data).items()
            if content and not name.name.endswith(("-wal", "-journal"))}
    assert good
    for number, name in enumerate(good):
        folder = tmp_path / f"damaged{number}"
        folder.mkdir()
        damaged = good | {name: junk}
        restore(damaged, folder)
        with pytest.raises(Exception):
            world.start(folder)
        after = stored(folder)
        assert {name: after.get(name) for name in damaged} == damaged


# The page ---------------------------------------------------------------------------

def test_page_works_across_a_restart(browser, tmp_path, monkeypatch):
    import kit
    from playwright.sync_api import expect

    def picked():
        return {g: page.get_by_label(g, exact=True).input_value() for g in FULL}

    def press_save():
        page.get_by_role("button", name="Save picks", exact=True).click()

    data = tmp_path / "data"
    data.mkdir()
    site = kit.RealSite(data_dir=str(data))
    context = browser.new_context()
    context.set_default_timeout(3000)
    page = context.new_page()
    try:
        page.goto(site.url)
        page.get_by_label("Your name", exact=True).fill("Ana")
        page.get_by_role("button", name="Join", exact=True).click()
        for game, team in FULL.items():
            page.get_by_label(game, exact=True).select_option(team)
        press_save()
        expect(page.get_by_role("status")).to_contain_text("Bracket complete")

        site.close()
        site = kit.RealSite(port=int(site.url.rsplit(":", 1)[1]), data_dir=str(data))
        page.reload()
        expect(page.get_by_text("Playing as Ana")).to_be_visible()
        expect(page.get_by_role("table", name="Leaderboard")).to_contain_text("Ana")
        assert picked() == FULL

        page.get_by_label("F", exact=True).select_option("Elm")
        page.set_default_timeout(15000)
        with full_disk(data, monkeypatch):
            press_save()
            expect(page.get_by_role("alert")).to_contain_text(FAILED["message"], timeout=15000)
        press_save()
        expect(page.get_by_role("status")).to_contain_text("Bracket complete")
        page.reload()
        expect(page.get_by_text("Playing as Ana")).to_be_visible()
        assert picked() == FULL | {"F": "Elm"}
    finally:
        context.close()
        site.close()
