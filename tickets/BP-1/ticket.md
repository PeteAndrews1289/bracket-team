# BP-1: Validate bracket picks

As a pool member, I want to know exactly what is wrong with my picks, so that I
can fix them before the deadline.

## Interface

Create `bracket_pool/picks.py` with one public function:

```python
def validate_picks(bracket: dict, picks: dict) -> list[dict]:
```

A bracket is a list of games. Each game has exactly two slots. A slot holds
either a named team or the winner of an earlier game:

```python
bracket = {
    "games": [
        {"id": "OPEN-1", "slots": [{"team": "Iona"}, {"team": "Drake"}]},
        {"id": "R1-1", "slots": [{"team": "Duke"}, {"winner_of": "OPEN-1"}]},
    ]
}
picks = {"OPEN-1": "Drake", "R1-1": "Duke"}   # game id -> team picked to win
```

The function returns a list of problems. An empty list means the picks are valid.
Each problem is a dict with exactly two keys: `{"game_id": ..., "code": ...}`.

## Acceptance criteria

1. `missing_pick`: a game in the bracket has no pick. A pick of `None` or `""`
   also counts as missing.
2. `unknown_team`: the picked team does not appear anywhere in the bracket.
   Names are compared exactly, including upper and lower case.
3. `team_not_in_game`: the team is in the bracket, but cannot be playing in this
   game according to the user's other picks. For example, a team picked to lose
   in one round cannot win the next.
4. `unknown_game`: there is a pick for a game id that is not in the bracket.
5. Each game id is reported at most once.
6. **One mistake must not cause a chain of errors.** If a feeder game's pick has a
   problem (criteria 1 to 3), its winner is undecided. The slot it feeds can then
   be filled by any team that could be playing in that feeder game, worked out
   with these same rules. If the feeder's pick has no problem, only the picked
   team can fill the slot.
7. Problems for games in the bracket come first, in the order the games are
   listed. `unknown_game` problems come last, sorted by game id.
8. Games can be listed in any order. A game may appear before the games that
   feed it.
9. The function works for any bracket size, including the 76-team field, where
   12 opening-round games feed the round of 64. It must not assume a fixed size
   or a naming pattern for game ids.
10. The inputs are not modified. An empty bracket with no picks is valid.

## Out of scope

You may assume the bracket itself is well formed: game ids and team names are
unique, every `winner_of` refers to a real game, and there are no cycles. Game ids
are strings. Picks are strings or `None`.

Use only the Python standard library.
