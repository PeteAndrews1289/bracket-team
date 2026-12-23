"""Scripted stand-ins for the agents. The files, tests and routing are all real.

The story: attempt 1 lets an eliminated team advance (the reviewer objects),
attempt 2 crashes on missing picks (QA's test fails), attempt 3 is correct.
"""
from .handoff import AgentResult, Handoff

ELIMINATED_TEAM_CAN_ADVANCE = '''"""Bracket pick validation."""


def validate_picks(bracket, picks):
    teams = {s["team"] for g in bracket["games"] for s in g["slots"] if "team" in s}
    problems = []
    for game in bracket["games"]:
        pick = picks.get(game["id"])
        if not pick:
            problems.append({"game_id": game["id"], "code": "missing_pick"})
        elif pick not in teams:
            problems.append({"game_id": game["id"], "code": "unknown_team"})
    known = {g["id"] for g in bracket["games"]}
    for game_id in sorted(set(picks) - known):
        problems.append({"game_id": game_id, "code": "unknown_game"})
    return problems
'''

CRASHES_ON_MISSING_FEEDER = ELIMINATED_TEAM_CAN_ADVANCE.replace(
    '''    known = {g["id"]''',
    '''        elif pick not in [s["team"] if "team" in s else picks[s["winner_of"]]
                          for s in game["slots"]]:
            problems.append({"game_id": game["id"], "code": "team_not_in_game"})
    known = {g["id"]''')

CORRECT = '''"""Bracket pick validation."""


def validate_picks(bracket, picks):
    """Return a list of problems with a user's picks. Empty means valid."""
    games = {game["id"]: game for game in bracket["games"]}
    teams = {s["team"] for g in games.values() for s in g["slots"] if "team" in s}
    checked = {}

    def check(game_id):
        """Return (problem code or None, teams that could win this game)."""
        if game_id not in checked:
            playing = set()
            for slot in games[game_id]["slots"]:
                playing |= {slot["team"]} if "team" in slot else check(slot["winner_of"])[1]
            pick = picks.get(game_id)
            if pick is None or pick == "":
                code = "missing_pick"
            elif pick not in teams:
                code = "unknown_team"
            elif pick not in playing:
                code = "team_not_in_game"
            else:
                code = None
            # A bad pick leaves the winner undecided, so either side could still advance.
            checked[game_id] = (code, playing if code else {pick})
        return checked[game_id]

    problems = [{"game_id": g, "code": check(g)[0]} for g in games if check(g)[0]]
    unknown = sorted(game_id for game_id in picks if game_id not in games)
    return problems + [{"game_id": g, "code": "unknown_game"} for g in unknown]
'''

UNIT_TESTS = '''from bracket_pool.picks import validate_picks

BRACKET = {"games": [
    {"id": "S1", "slots": [{"team": "Duke"}, {"team": "Iona"}]},
    {"id": "S2", "slots": [{"team": "Kansas"}, {"team": "Drake"}]},
    {"id": "F", "slots": [{"winner_of": "S1"}, {"winner_of": "S2"}]},
]}


def test_valid():
    assert validate_picks(BRACKET, {"S1": "Duke", "S2": "Drake", "F": "Duke"}) == []


def test_unknown_team():
    picks = {"S1": "Duke", "S2": "Drake", "F": "Nowhere"}
    assert validate_picks(BRACKET, picks) == [{"game_id": "F", "code": "unknown_team"}]
'''

QA_TESTS = '''from bracket_pool.picks import validate_picks

BRACKET = {"games": [
    {"id": "OPEN", "slots": [{"team": "Iona"}, {"team": "Drake"}]},
    {"id": "R1", "slots": [{"team": "Duke"}, {"winner_of": "OPEN"}]},
]}


def test_missing_opening_round_pick_is_reported_once():
    assert validate_picks(BRACKET, {"R1": "Iona"}) == [
        {"game_id": "OPEN", "code": "missing_pick"}]
'''


class ScriptedRunner:
    """Plays back a list of versions, one per backend call."""

    def __init__(self, versions=(ELIMINATED_TEAM_CAN_ADVANCE, CRASHES_ON_MISSING_FEEDER, CORRECT)):
        self.versions = list(versions)
        self.prompts = []

    def run(self, role, prompt, workspace, budget_usd):
        self.prompts.append((role, prompt))
        return AgentResult(getattr(self, "_" + role)(workspace), 0.0, 1)

    def _backend(self, work):
        code = self.versions.pop(0) if len(self.versions) > 1 else self.versions[0]
        (work / "bracket_pool" / "__init__.py").write_text("", encoding="utf-8")
        (work / "bracket_pool" / "picks.py").write_text(code, encoding="utf-8")
        (work / "tests" / "test_picks.py").write_text(UNIT_TESTS, encoding="utf-8")
        return Handoff("done", "Implemented validate_picks with unit tests.", [], "reviewer")

    def _reviewer(self, work):
        if "team_not_in_game" not in (work / "bracket_pool" / "picks.py").read_text("utf-8"):
            return Handoff("changes_requested",
                           "Later-round picks aren't checked against earlier ones.",
                           ["bracket_pool/picks.py: S1=Duke, F=Iona returns no problems, but "
                            "criterion 3 requires team_not_in_game for F."], "backend")
        return Handoff("approved", "Every criterion traced. No problems found.", [], "security")

    def _security(self, work):
        return Handoff("approved", "No users, storage or network here, so nothing to attack.",
                       [], "qa")

    def _qa(self, work):
        (work / "qa" / "test_qa.py").write_text(QA_TESTS, encoding="utf-8")
        return Handoff("done", "Wrote a test for a missing opening-round pick.",
                       ["A missing feeder pick must not crash or cascade."], "human")
