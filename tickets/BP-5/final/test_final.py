"""Held-out tests. They only produce a score. Agents never see these or their output.

They use the page like a person would, so they work whatever API the architect designs.
"""
import json
from datetime import timedelta

import pytest
from playwright.sync_api import expect

FAVOURITES = {"Q1": "Ash", "Q2": "Cedar", "Q3": "Elm", "Q4": "Gum",
              "S1": "Ash", "S2": "Elm", "F": "Ash"}
UNDERDOGS = {"Q1": "Birch", "Q2": "Dogwood", "Q3": "Fir", "Q4": "Hazel",
             "S1": "Dogwood", "S2": "Hazel", "F": "Hazel"}
LATE = "Picks needed to be in before the earliest game started."
BAD_NAME, TAKEN = "Names need 1 to 30 characters.", "That name is taken."


def try_to_join(page, name):
    page.get_by_label("Your name", exact=True).fill(name)
    page.get_by_role("button", name="Join", exact=True).click()


def join(page, name):
    try_to_join(page, name)
    expect(page.get_by_text(f"Playing as {name.strip()}")).to_be_visible()


def game(page, game_id):
    return page.get_by_label(game_id, exact=True)


def fill(page, picks):
    for game_id, team in picks.items():
        game(page, game_id).select_option(team)


def picked(page):
    # The empty choice may be worded in any way, so only report real teams.
    teams = set(FAVOURITES.values()) | set(UNDERDOGS.values())
    chosen = {g: game(page, g).locator("option:checked").inner_text().strip() for g in FAVOURITES}
    return {g: team for g, team in chosen.items() if team in teams}


def save(page, message="Bracket complete"):
    page.get_by_role("button", name="Save picks", exact=True).click()
    expect(page.get_by_role("status").filter(has_text=message)).to_be_visible()


def expect_error(page, message):
    expect(page.get_by_role("alert").filter(has_text=message)).to_be_visible()


def expect_board(page, *rows):
    """Check the table's body, as (rank, name, points)."""
    lines = page.get_by_role("table", name="Leaderboard").get_by_role("row").filter(
        has=page.locator("td"))
    if rows:
        expect(lines.first).to_contain_text(rows[0][1])
        expect(lines).to_have_count(len(rows))
        for i, row in enumerate(rows):
            assert lines.nth(i).locator("th, td").all_inner_texts() == [str(cell) for cell in row]
    else:
        table = page.get_by_role("table", name="Leaderboard")
        expect(table).not_to_contain_text("Ana")


def refresh(page):
    page.get_by_role("button", name="Refresh leaderboard", exact=True).click()


def pass_deadline(site):
    site.now += timedelta(days=2)


def test_names_are_trimmed_and_unique(visit):
    join(visit(), "  Ana  ")
    ben = visit()
    try_to_join(ben, " aNA ")
    expect_error(ben, TAKEN)
    join(ben, "Ben")


@pytest.mark.parametrize("name", ["", "   ", "x" * 31])
def test_bad_names_are_refused(visit, name):
    page = visit()
    try_to_join(page, name)
    expect_error(page, BAD_NAME)
    page.reload()
    expect(page.get_by_role("button", name="Join", exact=True)).to_be_visible()


def test_longest_name_is_allowed(visit):
    join(visit(), "x" * 30)


def test_changed_pick_clears_only_what_is_no_longer_possible(visit):
    page = visit()
    join(page, "Ana")
    fill(page, FAVOURITES)
    game(page, "Q1").select_option("Birch")
    kept = {g: t for g, t in FAVOURITES.items() if g not in ("Q1", "S1", "F")}
    assert picked(page) == kept | {"Q1": "Birch"}
    save(page, "Missing: S1, F")
    page.reload()
    expect(page.get_by_text("Playing as Ana")).to_be_visible()
    expect(game(page, "Q1").locator("option:checked")).to_have_text("Birch")
    assert picked(page) == kept | {"Q1": "Birch"}
    # Cedar is still in S1, so changing Q1 leaves a pick of Cedar alone.
    game(page, "S1").select_option("Cedar")
    game(page, "Q1").select_option("Ash")
    assert picked(page) == kept | {"Q1": "Ash", "S1": "Cedar"}


def test_late_save_is_refused_and_changes_nothing(site, visit):
    page = visit()
    join(page, "Ana")
    fill(page, FAVOURITES)
    save(page)
    fill(page, UNDERDOGS)
    pass_deadline(site)
    page.get_by_role("button", name="Save picks", exact=True).click()
    expect_error(page, LATE)
    page.reload()
    expect(page.get_by_text("Playing as Ana")).to_be_visible()
    expect(game(page, "F").locator("option:checked")).to_have_text("Ash")
    assert picked(page) == FAVOURITES
    expect_board(page, (1, "Ana", 0))


def test_nobody_can_join_late(site, visit):
    page = visit()
    pass_deadline(site)
    try_to_join(page, "Ana")
    expect_error(page, LATE)
    page.reload()
    expect(page.get_by_role("button", name="Join", exact=True)).to_be_visible()


def test_leaderboard_scores_ranks_and_refreshes(site, visit):
    people = {}
    for name, picks in (("Cy", UNDERDOGS), ("Ben", FAVOURITES), ("Ana", FAVOURITES)):
        people[name] = visit()
        join(people[name], name)
        fill(people[name], picks)
        save(people[name])
    partial = visit()
    join(partial, "Dee")
    fill(partial, {"Q1": "Ash"})
    save(partial, "Missing: Q2, Q3, Q4, S1, S2, F")
    expect_board(partial, (1, "Ana", 0), (1, "Ben", 0), (1, "Cy", 0))

    pass_deadline(site)
    # Listed latest first: the order of results must not matter.
    site.results = {"S1": "Ash", "Q4": "Hazel", "Q3": "Elm", "Q2": "Cedar", "Q1": "Ash"}
    refresh(partial)
    expect(partial.get_by_role("table", name="Leaderboard")).to_contain_text("5")
    expect_board(partial, (1, "Ana", 5), (1, "Ben", 5), (3, "Cy", 1))
    # A correction can take points away. Someone who hasn't joined sees it too.
    site.results = {"Q1": "Birch"}
    expect_board(visit(), (1, "Cy", 1), (2, "Ana", 0), (2, "Ben", 0))


def test_leaderboard_is_empty_before_anyone_finishes(visit):
    page = visit()
    expect(page.get_by_role("button", name="Join", exact=True)).to_be_visible()
    expect_board(page)


def test_names_are_shown_as_text(visit):
    name = "<img src=x onerror=alert(1)>"
    page = visit()
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    join(page, name)
    fill(page, FAVOURITES)
    save(page)
    page.reload()
    expect_board(page, (1, name, 0))
    assert dialogs == [] and page.locator("img[src=x]").count() == 0


def test_session_is_private_and_unguessable(visit):
    values = set()
    for name in ("Ana", "Ben"):
        page = visit()
        join(page, name)
        assert "=" not in page.evaluate("document.cookie")
        cookies = page.context.cookies()
        assert cookies and all(c["httpOnly"] for c in cookies)
        value = max((c["value"] for c in cookies), key=len)
        assert len(value) >= 20 and name.lower() not in value.lower()
        values.add(value)
    assert len(values) == 2


def test_other_members_picks_stay_private(site, visit):
    ana, ben = visit(), visit()
    reads = set()
    ben.on("request", lambda r: reads.add(r.url) if r.method == "GET" and "/api/" in r.url else None)
    join(ana, "Ana")
    fill(ana, FAVOURITES)
    save(ana)
    join(ben, "Ben")
    fill(ben, {"Q1": "Ash"})
    save(ben, "Missing")
    ben.reload()
    expect(ben.get_by_text("Playing as Ben")).to_be_visible()

    def seen():
        return {url: ben.request.get(url).text() for url in sorted(reads)}

    before = seen()
    fill(ana, UNDERDOGS)
    save(ana)
    # Nothing Ben can load may depend on what Ana picked.
    assert before and seen() == before


def test_malformed_requests_are_refused(site, visit):
    page = visit()
    writes = {}
    page.on("request", lambda r: writes.update({r.url: r.method}) if r.method != "GET" else None)
    join(page, "Ana")
    fill(page, FAVOURITES)
    save(page)
    assert len(writes) >= 2
    outsider = visit()
    bodies = ["", "{", "null", "[]", "5", '"x"', "{}", json.dumps({"name": 5, "picks": 5}),
              json.dumps({"name": None, "picks": {"Q1": 5}}), json.dumps({"name": [], "picks": []}),
              "[" * 5000]
    for person in (page, outsider):
        for url, method in writes.items():
            for body in bodies:
                reply = person.request.fetch(url, method=method, data=body.encode(),
                                             headers={"Content-Type": "application/json"})
                assert 400 <= reply.status < 500, (method, url, body[:20], reply.status)
    page.reload()
    expect(page.get_by_text("Playing as Ana")).to_be_visible()
    expect(game(page, "F").locator("option:checked")).to_have_text("Ash")
    assert picked(page) == FAVOURITES
    expect_board(page, (1, "Ana", 0))


def test_a_session_joins_only_once(visit):
    page = visit()
    sent = {}
    page.on("request", lambda r: sent.setdefault("join", (r.url, r.method, r.post_data))
            if r.method != "GET" else None)
    join(page, "Ana")
    url, method, body = sent["join"]
    reply = page.request.fetch(url, method=method, data=body.replace("Ana", "Zed").encode(),
                               headers={"Content-Type": "application/json"})
    assert 400 <= reply.status < 500
    page.reload()
    expect(page.get_by_text("Playing as Ana")).to_be_visible()
    join(visit(), "Zed")
