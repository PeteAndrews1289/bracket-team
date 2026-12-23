"""Checks BP-3's own tests: a correct solution must pass, and known mistakes must fail."""
from pathlib import Path

import pytest

from team import checks

TICKET = Path(__file__).resolve().parent.parent / "tickets" / "BP-3"

REFERENCE = '''class Scoreboard:
    def __init__(self, bracket, entries):
        self._games = {g["id"]: g for g in sorted(bracket["games"], key=lambda g: g["round"])}
        self._entries = {user: dict(picks) for user, picks in entries.items()}
        self._results = {}

    def _possible(self, game_id, winner):
        teams = [s["team"] if "team" in s else self._results.get(s["winner_of"])
                 for s in self._games[game_id]["slots"]]
        return None not in teams and winner in teams

    def record(self, game_id, winner):
        if game_id not in self._games or not self._possible(game_id, winner):
            raise ValueError("That team can't have won that game.")
        self._results[game_id] = winner
        for later in self._games:
            if later in self._results and not self._possible(later, self._results[later]):
                del self._results[later]

    def results(self):
        return dict(self._results)

    def leaderboard(self):
        scores = {}
        for user, picks in self._entries.items():
            scores[user] = sum(2 ** max(0, self._games[g]["round"] - 1)
                               for g, won in self._results.items() if picks.get(g) == won)
        return [{"rank": 1 + sum(p > points for p in scores.values()),
                 "user_id": user, "points": points}
                for user, points in sorted(scores.items(), key=lambda x: (-x[1], x[0]))]

    def winners(self):
        if len(self._results) < len(self._games):
            return []
        return [row["user_id"] for row in self.leaderboard() if row["rank"] == 1]
'''

# Each mistake, and the test set that must catch it.
MISTAKES = {
    "points grow by one": (
        "final", '2 ** max(0, self._games[g]["round"] - 1)', 'max(1, self._games[g]["round"])'),
    "opening round is worth nothing": (
        "final", '2 ** max(0, self._games[g]["round"] - 1)',
        'int(2 ** (self._games[g]["round"] - 1))'),
    "corrections leave later results alone": ("feedback", "del self._results[later]", "pass"),
    "only the next result is removed": (
        "final", "                del self._results[later]",
        "                del self._results[later]\n                break"),
    "keeps a win over an unknown opponent": (
        "final", "for later in self._games:\n            if later in self._results and not "
                 "self._possible(later, self._results[later]):",
        "for later in self._games:\n            if later in self._results and self._results[later] "
        "not in [s.get('team') or self._results.get(s['winner_of']) "
        "for s in self._games[later]['slots']]:"),
    "ranks don't skip after a tie": (
        "final", "sum(p > points for p in scores.values())",
        "len({p for p in scores.values() if p > points})"),
    "names a winner too early": (
        "feedback", "len(self._results) < len(self._games)", "not self._results"),
    "a tie has only one winner": (
        "final", 'if row["rank"] == 1]', 'if row["rank"] == 1][:1]'),
    "accepts a game with one team known": ("final", "None not in teams and winner", "winner"),
    "keeps the caller's entries": ("final", "user: dict(picks)", "user: picks"),
    "hands out its own results": ("final", "return dict(self._results)", "return self._results"),
}


def score(tmp_path, code, tests):
    package = tmp_path / checks.PACKAGE
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "scoring.py").write_text(code, encoding="utf-8")
    return checks.run_tests(tmp_path, TICKET / tests)


@pytest.mark.parametrize("tests", ["feedback", "final"])
def test_reference_passes(tmp_path, tests):
    result = score(tmp_path, REFERENCE, tests)
    assert result.ok, result.output


@pytest.mark.parametrize("name", MISTAKES)
def test_mistake_is_caught(tmp_path, name):
    tests, old, new = MISTAKES[name]
    assert REFERENCE.count(old) == 1
    result = score(tmp_path, REFERENCE.replace(old, new), tests)
    assert 0 < result.passed < result.total, result.output
