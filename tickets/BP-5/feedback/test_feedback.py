"""The contract's story, acted out in a browser.

Runs twice: with a fake API that plays back the contract, then with the real backend.
"""
from playwright.sync_api import expect

LATER_PICKS = {"Q2": "Cedar", "Q3": "Elm", "Q4": "Gum", "S1": "Ash", "S2": "Elm", "F": "Ash"}


def join(page, name="Ana"):
    page.get_by_label("Your name", exact=True).fill(name)
    page.get_by_role("button", name="Join", exact=True).click()
    expect(page.get_by_text(f"Playing as {name}")).to_be_visible()


def game(page, game_id):
    return page.get_by_label(game_id, exact=True)


def save(page, message):
    page.get_by_role("button", name="Save picks", exact=True).click()
    expect(page.get_by_role("status").filter(has_text=message)).to_be_visible()


def test_join_save_and_reload(visit):
    page = visit()
    board = page.get_by_role("table", name="Leaderboard")
    expect(board).to_contain_text("Points")
    join(page)

    game(page, "Q1").select_option("Ash")
    save(page, "Missing: Q2, Q3, Q4, S1, S2, F")
    expect(board).not_to_contain_text("Ana")

    for game_id, team in LATER_PICKS.items():
        game(page, game_id).select_option(team)
    save(page, "Bracket complete")
    expect(board.get_by_role("row").filter(has_text="Ana")).to_contain_text("1")

    page.reload()
    expect(page.get_by_text("Playing as Ana")).to_be_visible()
    for game_id, team in {"Q1": "Ash", **LATER_PICKS}.items():
        expect(game(page, game_id).locator("option:checked")).to_have_text(team)
    expect(board).to_contain_text("Ana")


def test_later_rounds_offer_only_the_picked_teams(visit):
    page = visit()
    join(page)
    expect(game(page, "Q1").locator("option")).to_have_count(3)
    expect(game(page, "S1").locator("option")).to_have_count(1)
    game(page, "Q1").select_option("Ash")
    game(page, "Q2").select_option("Dogwood")
    options = game(page, "S1").locator("option")
    expect(options).to_have_count(3)
    assert {"Ash", "Dogwood"} <= set(options.all_inner_texts())
