"""The pool's web API, and the page in front of it."""
import json
import secrets
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from bracket_pool.scoring import Scoreboard
from bracket_pool.submissions import LATE_MESSAGE, Pool

COOKIE = "session"


def create_app(bracket: dict, now, results, web_dir: str) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    pool = Pool(bracket, now)
    members = {}  # session token -> name
    deadline = min(datetime.fromisoformat(g["starts_at"].replace("Z", "+00:00"))
                   for g in bracket["games"] if g.get("starts_at"))
    order = sorted(bracket["games"], key=lambda g: g["round"])

    def me(request):
        return members.get(request.cookies.get(COOKIE))

    def error(status, message):
        return JSONResponse({"error": message}, status)

    async def read_json(request):
        try:
            data = json.loads(await request.body())
        except (ValueError, RecursionError):
            return {}
        return data if isinstance(data, dict) else {}

    @app.get("/api/state")
    async def state(request: Request):
        name = me(request)
        return {"name": name, "games": bracket["games"], "picks": pool.picks(name) if name else {}}

    @app.get("/api/leaderboard")
    async def leaderboard():
        entries = {name: pool.picks(name) for name in members.values()
                   if pool.status(name) in ("complete", "locked")}
        board, latest = Scoreboard(bracket, entries), results()
        for game in order:
            if game["id"] in latest:
                board.record(game["id"], latest[game["id"]])
        return [{"rank": r["rank"], "name": r["user_id"], "points": r["points"]}
                for r in board.leaderboard()]

    @app.post("/api/join")
    async def join(request: Request):
        name = (await read_json(request)).get("name")
        if me(request):
            return error(409, "You have already joined.")
        if now() >= deadline:
            return error(403, LATE_MESSAGE)
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 30:
            return error(422, "Names need 1 to 30 characters.")
        name = name.strip()
        if name.casefold() in {taken.casefold() for taken in members.values()}:
            return error(409, "That name is taken.")
        token = secrets.token_urlsafe(32)
        members[token] = name
        response = JSONResponse({"name": name}, 201)
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict")
        return response

    @app.put("/api/picks")
    async def save(request: Request):
        data, name = await read_json(request), me(request)
        if not name:
            return error(401, "Join the pool first.")
        reply = pool.submit(name, data)
        if not reply["accepted"]:
            return error(403 if reply["message"] == LATE_MESSAGE else 422, reply["message"])
        return {"missing": [p["game_id"] for p in reply["problems"] if p["code"] == "missing_pick"]}

    app.mount("/", StaticFiles(directory=web_dir, html=True))
    return app
