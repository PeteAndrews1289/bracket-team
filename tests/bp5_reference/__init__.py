"""A sample solution to BP-5, used to check the ticket's tests. Agents can't see it."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SAMPLE = json.loads((HERE.parent.parent / "tickets" / "BP-5" / "sample.json").read_text("utf-8"))
WEB_PY = (HERE / "web.py").read_text(encoding="utf-8")
INDEX = (HERE / "index.html").read_text(encoding="utf-8")

_ALL = {"Q1": "Ash", "Q2": "Cedar", "Q3": "Elm", "Q4": "Gum", "S1": "Ash", "S2": "Elm", "F": "Ash"}


def contract():
    def ok(body, status=200):
        return {"status": status, "body": body}

    def state(name, picks):
        return ok({"name": name, "games": SAMPLE["bracket"]["games"], "picks": picks})

    def endpoint(method, path, request, *responses):
        return {"method": method, "path": path, "purpose": "", "request": request,
                "responses": [{"status": s, "when": "", "body": b} for s, b in responses]}

    problem = {"error": "What went wrong."}
    return {
        "notes": ["Errors are {\"error\": message}."],
        "endpoints": [
            endpoint("GET", "/api/state", None, (200, {})),
            endpoint("GET", "/api/leaderboard", None, (200, [])),
            endpoint("POST", "/api/join", {"name": "Ana"}, (201, {"name": "Ana"}),
                     (403, problem), (409, problem), (422, problem)),
            endpoint("PUT", "/api/picks", {"picks": {"Q1": "Ash"}}, (200, {"missing": []}),
                     (401, problem), (403, problem), (422, problem)),
        ],
        "story": [
            {"scene": "start", "reads": {"/api/state": state(None, {}), "/api/leaderboard": ok([])}},
            {"scene": "join",
             "request": {"method": "POST", "path": "/api/join", "body": {"name": "Ana"}},
             "response": ok({"name": "Ana"}, 201), "reads": {"/api/state": state("Ana", {})}},
            {"scene": "save one pick",
             "request": {"method": "PUT", "path": "/api/picks", "body": {"picks": {"Q1": "Ash"}}},
             "response": ok({"missing": ["Q2", "Q3", "Q4", "S1", "S2", "F"]}),
             "reads": {"/api/state": state("Ana", {"Q1": "Ash"})}},
            {"scene": "save every pick",
             "request": {"method": "PUT", "path": "/api/picks", "body": {"picks": _ALL}},
             "response": ok({"missing": []}),
             "reads": {"/api/state": state("Ana", _ALL),
                       "/api/leaderboard": ok([{"rank": 1, "name": "Ana", "points": 0}])}},
        ],
    }
