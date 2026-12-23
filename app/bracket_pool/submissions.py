"""Submitting picks, which lock when the earliest game starts."""

from datetime import datetime, timezone

from bracket_pool.picks import validate_picks

LATE_MESSAGE = "Picks needed to be in before the earliest game started."
BAD_REQUEST_MESSAGE = 'Send picks as {"picks": {game id: team name}}.'


def _parse_time(text: str) -> datetime:
    # Before Python 3.11, fromisoformat does not accept "Z" for UTC.
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text).astimezone(timezone.utc)


class Pool:
    """Each user's picks for one bracket, kept in memory."""

    def __init__(self, bracket: dict, now):
        self._bracket = bracket
        self._store = None
        self._now = now
        self._deadline = min(
            _parse_time(game["starts_at"])
            for game in bracket["games"]
            if game.get("starts_at") is not None
        )
        self._picks = {}  # user id -> saved picks

    def keep_in(self, saved: dict, store) -> None:
        """Start from ``saved`` picks, by user id, and keep changes with ``store``.

        ``store`` is called with all the picks before a change is made; if it
        raises, the change is not made.
        """
        self._picks = {user_id: dict(picks) for user_id, picks in saved.items()}
        self._store = store

    def _locked(self) -> bool:
        return self._now() >= self._deadline

    def is_locked(self) -> bool:
        """Whether the deadline has passed."""
        return self._locked()

    def submit(self, user_id: str, request) -> dict:
        """Replace the user's saved picks, if on time and well formed."""
        # Checked first: a late request is refused whatever it contains.
        if self._locked():
            return {"accepted": False, "message": LATE_MESSAGE}

        picks = request.get("picks") if isinstance(request, dict) else None
        if not isinstance(picks, dict) or not all(
            isinstance(game_id, str) and (team is None or isinstance(team, str))
            for game_id, team in picks.items()
        ):
            return {"accepted": False, "message": BAD_REQUEST_MESSAGE}

        # Copied so that later changes to the request cannot change saved picks.
        changed = {**self._picks, user_id: dict(picks)}
        if self._store is not None:
            self._store(changed)
        self._picks = changed
        return {"accepted": True, "problems": validate_picks(self._bracket, picks)}

    def status(self, user_id: str) -> str:
        saved = self._picks.get(user_id)
        # An accepted empty submission is saved too, so {} is not "no picks".
        if saved is None:
            return "not_submitted"
        problems = validate_picks(self._bracket, saved)
        if self._locked():
            return "invalid" if problems else "locked"
        return "needs_changes" if problems else "complete"

    def all_picks(self) -> dict:
        """Return a copy of everyone's saved picks, by user id."""
        return {user_id: dict(picks) for user_id, picks in self._picks.items()}

    def picks(self, user_id: str) -> dict:
        """Return a copy of the user's saved picks, or {} if there are none."""
        return dict(self._picks.get(user_id, {}))
