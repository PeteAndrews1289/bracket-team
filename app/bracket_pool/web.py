"""The web API of the pool, and the server for its page."""

import hashlib
import json
import secrets

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from bracket_pool import storage
from bracket_pool.scoring import Scoreboard
from bracket_pool.submissions import BAD_REQUEST_MESSAGE, LATE_MESSAGE, Pool

SESSION_COOKIE = "session"
SESSION_SECONDS = 60 * 24 * 60 * 60  # 60 days

ALREADY_JOINED_MESSAGE = "You have already joined."
BAD_NAME_REQUEST_MESSAGE = 'Send your name as {"name": text}.'
NAME_LENGTH_MESSAGE = "Names need 1 to 30 characters."
NAME_TAKEN_MESSAGE = "That name is taken."
NOT_JOINED_MESSAGE = "Join the pool first."
BAD_PICKS_MESSAGE = "Those picks don't fit the bracket."
NOT_SAVED_MESSAGE = "Couldn't save. Try again."


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"message": message}, status_code=status)


async def _read_value(request: Request, key: str):
    """Return the value of a JSON body ``{key: value}``, or None if malformed."""
    content_type = request.headers.get("content-type", "")
    if content_type.split(";")[0].strip().lower() != "application/json":
        return None
    try:
        body = json.loads((await request.body()).decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(body, dict) or set(body) != {key}:
        return None
    return body[key]


def _is_utf8(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _session_key(token: str) -> str:
    # Only hashes are kept, so the stored data can't be used to sign in.
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_app(bracket: dict, now, results, web_dir: str,
               data_dir: str | None = None) -> FastAPI:
    """Return the app for one pool.

    The pool is kept in ``data_dir``, or only in memory if that is None. Raises
    if the data there can't be read or is damaged.
    """
    # No documentation pages: they load from other sites.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    # sessions: hash of a session token -> member name
    sessions, saved = ({}, {}) if data_dir is None else storage.load(data_dir)

    def store(new_sessions: dict, picks: dict) -> None:
        if data_dir is not None:
            storage.save(data_dir, new_sessions, picks)

    pool = Pool(bracket, now)
    pool.keep_in(saved, lambda picks: store(sessions, picks))
    games = {game["id"]: game for game in bracket["games"]}
    names = {name.casefold(): name for name in sessions.values()}

    # The handlers are all async and never wait between checking the pool's
    # state and changing it, so requests cannot interfere with each other.

    def member(request: Request):
        token = request.cookies.get(SESSION_COOKIE)
        return None if token is None else sessions.get(_session_key(token))

    def fits(picks: dict) -> bool:
        """Whether every pick is a team its game can have, given the others."""
        return all(
            game_id in games
            and team
            in [
                slot["team"] if "team" in slot else picks.get(slot["winner_of"])
                for slot in games[game_id]["slots"]
            ]
            for game_id, team in picks.items()
        )

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/bracket")
    async def get_bracket():
        return JSONResponse(bracket)

    @app.get("/api/me")
    async def get_me(request: Request):
        name = member(request)
        picks = {} if name is None else pool.picks(name)
        return JSONResponse({"name": name, "picks": picks})

    @app.post("/api/join")
    async def join(request: Request):
        name = await _read_value(request, "name")
        if member(request) is not None:
            return _error(409, ALREADY_JOINED_MESSAGE)
        if pool.is_locked():
            return _error(403, LATE_MESSAGE)
        if not isinstance(name, str) or not _is_utf8(name):
            return _error(422, BAD_NAME_REQUEST_MESSAGE)
        name = name.strip()
        if not 1 <= len(name) <= 30:
            return _error(422, NAME_LENGTH_MESSAGE)
        if name.casefold() in names:
            return _error(409, NAME_TAKEN_MESSAGE)

        token = secrets.token_urlsafe(32)
        key = _session_key(token)
        # Stored first: if that fails, nobody has joined.
        try:
            store({**sessions, key: name}, pool.all_picks())
        except OSError:
            return _error(500, NOT_SAVED_MESSAGE)
        sessions[key] = name
        names[name.casefold()] = name
        response = JSONResponse({"name": name})
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=SESSION_SECONDS,
            path="/",
            httponly=True,
            samesite="strict",
        )
        return response

    @app.put("/api/picks")
    async def put_picks(request: Request):
        picks = await _read_value(request, "picks")
        name = member(request)
        if name is None:
            return _error(401, NOT_JOINED_MESSAGE)
        if pool.is_locked():
            return _error(403, LATE_MESSAGE)
        if not isinstance(picks, dict) or not all(
            isinstance(team, str) and team for team in picks.values()
        ):
            return _error(422, BAD_REQUEST_MESSAGE)
        if not fits(picks):
            return _error(422, BAD_PICKS_MESSAGE)

        try:
            outcome = pool.submit(name, {"picks": picks})
        except OSError:
            return _error(500, NOT_SAVED_MESSAGE)
        # The deadline can pass between the check above and this one.
        if not outcome["accepted"]:
            return _error(403, outcome["message"])
        return JSONResponse(
            {"missing": [game_id for game_id in games if game_id not in picks]}
        )

    @app.get("/api/leaderboard")
    async def get_leaderboard():
        # "complete" before the deadline and "locked" after it both mean that
        # the saved bracket is complete and valid.
        entries = {
            name: pool.picks(name)
            for name in names.values()
            if pool.status(name) in ("complete", "locked")
        }
        scoreboard = Scoreboard(bracket, entries)
        winners = results()
        # A game can only be recorded after the games that feed it.
        for game_id in sorted(winners, key=lambda g: games[g]["round"]):
            scoreboard.record(game_id, winners[game_id])
        rows = [
            {"rank": row["rank"], "name": row["user_id"], "points": row["points"]}
            for row in scoreboard.leaderboard()
        ]
        return JSONResponse({"rows": rows})

    # Mounted last, so that the API routes are matched first.
    app.mount("/", StaticFiles(directory=web_dir, html=True))
    return app
