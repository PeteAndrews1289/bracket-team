"""Checks BP-2's own tests: a correct solution must pass, and known mistakes must fail."""
from pathlib import Path

import pytest

from team import checks, demo

TICKET = Path(__file__).resolve().parent.parent / "tickets" / "BP-2"

REFERENCE = '''from datetime import datetime

from .picks import validate_picks

LATE_MESSAGE = "Picks needed to be in before the earliest game started."


class Pool:
    def __init__(self, bracket, now):
        self._bracket, self._now, self._saved = bracket, now, {}
        self._deadline = min(datetime.fromisoformat(g["starts_at"])
                             for g in bracket["games"] if g.get("starts_at"))

    def _closed(self):
        return self._now() >= self._deadline

    def submit(self, user_id, request):
        if self._closed():
            return {"accepted": False, "message": LATE_MESSAGE}
        picks = request.get("picks") if isinstance(request, dict) else None
        if not isinstance(picks, dict) or not all(
                isinstance(k, str) and (v is None or isinstance(v, str))
                for k, v in picks.items()):
            return {"accepted": False, "message": "Picks must map game ids to team names."}
        self._saved[user_id] = dict(picks)
        return {"accepted": True, "problems": validate_picks(self._bracket, picks)}

    def status(self, user_id):
        if user_id not in self._saved:
            return "not_submitted"
        problems = validate_picks(self._bracket, self._saved[user_id])
        if self._closed():
            return "invalid" if problems else "locked"
        return "needs_changes" if problems else "complete"

    def picks(self, user_id):
        return dict(self._saved.get(user_id, {}))
'''

# Each mistake, and the test set that must catch it.
MISTAKES = {
    "exact deadline counts as on time": ("feedback", ">= self._deadline", "> self._deadline"),
    "trusts a time sent by the browser": (
        "final", "        if self._closed():\n            return {",
        "        sent = isinstance(request, dict) and request.get('submitted_at')\n"
        "        if (datetime.fromisoformat(sent) if sent else self._now()) >= self._deadline:\n"
        "            return {"),
    "lets a request claim to be an admin": (
        "final", "        if self._closed():\n            return {",
        "        if self._closed() and not (isinstance(request, dict) and request.get('admin')):\n"
        "            return {"),
    "trusts a user id in the request": (
        "final", "self._saved[user_id] = ", "self._saved[request.get('user_id', user_id)] = "),
    "keeps the caller's dictionary": ("final", "= dict(picks)", "= picks"),
    "hands out its own dictionary": (
        "final", "dict(self._saved.get(user_id, {}))", "self._saved.get(user_id, {})"),
    "compares times as text": (
        "final", 'min(datetime.fromisoformat(g["starts_at"])\n'
                 '                             for g in bracket["games"] if g.get("starts_at"))',
        'datetime.fromisoformat(min(\n'
        '            g["starts_at"] for g in bracket["games"] if g.get("starts_at")))'),
    "accepts non-text team names": ("final", "isinstance(v, str))", "True)"),
}


def score(tmp_path, code, tests):
    package = tmp_path / checks.PACKAGE
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "picks.py").write_text(demo.CORRECT, encoding="utf-8")
    (package / "submissions.py").write_text(code, encoding="utf-8")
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
