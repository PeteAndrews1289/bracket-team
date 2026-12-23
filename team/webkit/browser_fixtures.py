"""Pytest fixtures for browser tests. Copied in as conftest.py."""
import os
from urllib.parse import urlsplit

import kit
import pytest
from playwright.sync_api import Error, expect, sync_playwright

expect.set_options(timeout=3000)


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        errors = []
        # Uses a browser that is already installed, so there is nothing to download.
        for options in ({"channel": "msedge"}, {"channel": "chrome"}, {}):
            try:
                found = p.chromium.launch(**options)
                break
            except Error as exc:
                errors.append(str(exc).splitlines()[0])
        else:
            pytest.exit(f"No browser could be started: {errors}", returncode=3)
        yield found
        found.close()


@pytest.fixture
def site():
    site = kit.FakeSite() if os.environ.get("TEAM_SERVER") == "fake" else kit.RealSite()
    yield site
    site.close()
    assert not site.problems, "\n".join(site.problems)


@pytest.fixture
def visit(browser, site):
    """Open the page as a new person, with their own cookies."""
    people = []

    def local_only(route):
        if urlsplit(route.request.url).hostname == "127.0.0.1":
            route.continue_()
        else:
            site.problems.append(f"The page tried to load {route.request.url}")
            route.abort()

    def open_page():
        context = browser.new_context()
        people.append(context)
        context.set_default_timeout(3000)
        context.route("**/*", local_only)
        page = context.new_page()
        page.on("pageerror", lambda e: site.problems.append(f"JavaScript error: {e}"))
        page.goto(site.url)
        return page

    yield open_page
    for context in people:
        context.close()
