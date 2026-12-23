"""Scoring brackets against game results and ranking the pool."""


def _points_for(round_number: int) -> int:
    # Rounds 0 and 1 are worth 1 point; each later round doubles.
    return 2 ** max(round_number - 1, 0)


class Scoreboard:
    """Results of one bracket and the standings of the entries in it."""

    def __init__(self, bracket: dict, entries: dict):
        self._games = {game["id"]: game for game in bracket["games"]}
        # Feeders always have a lower round, so they come before what they feed.
        self._order = sorted(self._games, key=lambda g: self._games[g]["round"])
        # Copied so that later changes to the caller's picks have no effect.
        self._entries = {user: dict(picks) for user, picks in entries.items()}
        self._results = {}  # game id -> winner

    def _teams(self, game_id: str) -> list:
        """The teams in a game; None stands for one that is not known yet."""
        return [
            slot["team"] if "team" in slot else self._results.get(slot["winner_of"])
            for slot in self._games[game_id]["slots"]
        ]

    def _fits(self, game_id: str, winner: str) -> bool:
        teams = self._teams(game_id)
        return None not in teams and winner in teams

    def record(self, game_id: str, winner: str) -> None:
        """Save or correct a winner, removing later results that no longer fit."""
        if game_id not in self._games or not self._fits(game_id, winner):
            raise ValueError(f"cannot record {winner!r} as winner of {game_id!r}")
        self._results[game_id] = winner

        # One pass in round order also handles removals that cause more removals.
        for later_id in self._order:
            if later_id in self._results:
                if not self._fits(later_id, self._results[later_id]):
                    del self._results[later_id]

    def results(self) -> dict:
        return dict(self._results)

    def leaderboard(self) -> list[dict]:
        points = {
            user: sum(
                _points_for(self._games[game_id]["round"])
                for game_id, winner in self._results.items()
                if picks.get(game_id) == winner
            )
            for user, picks in self._entries.items()
        }
        board = []
        for position, user in enumerate(
            sorted(points, key=lambda u: (-points[u], u)), start=1
        ):
            tied = board and board[-1]["points"] == points[user]
            rank = board[-1]["rank"] if tied else position
            board.append({"rank": rank, "user_id": user, "points": points[user]})
        return board

    def winners(self) -> list[str]:
        """The users sharing first place, once every game has a result."""
        if len(self._results) < len(self._games):
            return []
        return [row["user_id"] for row in self.leaderboard() if row["rank"] == 1]
