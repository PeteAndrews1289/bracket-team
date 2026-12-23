# BP-3: Score brackets and rank the pool

As a pool member, I want points for every winner I picked correctly, so that I can
see where I stand and who wins the pool.

## Interface

Create `bracket_pool/scoring.py`:

```python
class Scoreboard:
    def __init__(self, bracket: dict, entries: dict): ...
    def record(self, game_id: str, winner: str) -> None: ...
    def results(self) -> dict: ...
    def leaderboard(self) -> list[dict]: ...
    def winners(self) -> list[str]: ...
```

- `bracket` has the same shape as in BP-1, and every game also has a `round`: `0` for
  the opening round, `1` for the round of 64, `2` for the round of 32, and so on.
  Smaller brackets have fewer rounds. A game's round is always higher than the rounds
  of the games that feed it.
- `entries` maps each user id to their picks, `{game_id: team}`. It contains only
  brackets that were valid when picks locked.

## Acceptance criteria

1. **Points.** A pick is correct if the picked team won that game. Correct picks earn
   1 point in round 0 and 1 point in round 1. After that the points double each round:
   2 in round 2, 4 in round 3, 8 in round 4, and so on. Wrong picks and games without
   a result earn 0. A wrong pick never affects the points for any other game.
2. `record` saves the winner of a game. Recording a game again corrects its result.
3. `record` raises `ValueError` and changes nothing if the game is not in the bracket,
   if the two teams in the game are not both known yet, or if the winner is not one of
   those two teams. The teams come from the bracket and the results recorded so far.
4. **Corrections.** After a result is corrected, every later result must still make
   sense. A later result is removed if the two teams in that game are no longer both
   known, or if its winner is no longer one of them. Removing a result can cause
   results in later rounds to be removed for the same reasons. All other results stay.
5. `results` returns the current results, `{game_id: winner}`.
6. `leaderboard` returns one entry per user, `{"rank": ..., "user_id": ..., "points": ...}`,
   always based on the current results. The most points comes first, and users with
   equal points are sorted by user id.
7. Users with equal points share a rank, and the next rank skips ahead. Two users tied
   for first are both rank 1, and the next user is rank 3.
8. `winners` returns the user ids with the most points, sorted. A tie for first means a
   shared win. It returns `[]` until every game in the bracket has a result.
9. Entries are final. Changing the `entries` passed in, or anything returned by
   `results` or `leaderboard`, must not change the scoreboard.

## Out of scope

Web pages, live scores, databases, and checking who is allowed to record results. You
may assume the bracket is well formed and does not change after the scoreboard is
created.

Use only the Python standard library.
