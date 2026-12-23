# BP-4: Get results from ESPN

As a pool member, I want scores to update from ESPN, so that nobody has to type in
results and any correction ESPN makes reaches everyone's score.

This builds on `Scoreboard` in `bracket_pool/scoring.py` from BP-3. Don't change it.

## Interface

Create `bracket_pool/feed.py`:

```python
def fetch_espn(date: str, opener=urllib.request.urlopen) -> dict: ...

def sync(scoreboard, bracket: dict, team_ids: dict, dates: list[str],
         fetch=fetch_espn) -> dict: ...
```

- `bracket` is the bracket the scoreboard was created with, in the shape from BP-3.
- `team_ids` maps every team name in the bracket to its ESPN team id, for example
  `{"Howard": "47"}`. Ids are strings and are unique.
- `dates` lists the days to check, such as `["20260317", "20260319"]`.
- `fetch(date)` returns the decoded response for one day, or raises an exception.

## What ESPN sends

The API is unofficial and undocumented, so treat everything in a response as
unreliable. This is a real finished game, cut down to the useful fields:

```json
{"events": [{
  "id": "401856435",
  "date": "2026-03-17T22:40Z",
  "competitions": [{
    "status": {"type": {"name": "STATUS_FINAL", "state": "post", "completed": true}},
    "competitors": [
      {"team": {"id": "47", "displayName": "Howard Bison"}, "score": "86", "winner": true},
      {"team": {"id": "2378", "displayName": "UMBC Retrievers"}, "score": "83", "winner": false}
    ]
  }]
}]}
```

Seen in real responses:
- Scheduled games have `"completed": false` and no `winner`. Teams that aren't decided
  yet have ids such as `"-1"`.
- Postponed and cancelled games have `"state": "post"` but `"completed": false`.
- Scores are text, not numbers.

Each event has one competition. The responses contain only NCAA tournament games.

## Acceptance criteria

1. `fetch_espn` calls `opener(url, timeout=10)`, reads the response as JSON, closes it
   and returns the decoded data. Errors are left to the caller. The URL is
   `https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard?dates=DATE&groups=100&limit=100`,
   with `DATE` replaced.
2. A game is finished only if `completed` is `true`. All other well-formed games are
   ignored and are not problems.
3. The winner is the one competitor whose `winner` is `true`. Never work it out from
   the scores.
4. A finished game belongs to the bracket game in which those two teams are currently
   due to meet, based on the bracket and the results so far. The order of competitors,
   events and dates makes no difference: one call to `sync` records everything the
   responses support, through as many rounds as possible.
5. If ESPN's winner differs from the recorded one, the result is corrected through
   `Scoreboard.record`. Later games are then matched using the corrected teams.
6. `sync` never removes or changes a result just because a game is missing from the
   responses or is no longer marked as finished.
7. Bad data never raises an exception and never stops the rest from being processed:
   - If `fetch` raises any `Exception`, or a response is not a dict with an `events`
     list, that day is skipped.
   - If an event doesn't have the structure above, that event is skipped. This includes
     a game without exactly two different teams, and a finished game without exactly
     one winner.
   - If finished games disagree about who won between the same two teams, neither is
     used. Repeats that agree are fine.
8. `sync` returns `{"recorded": [...], "problems": [...]}`.
   - `recorded` lists the ids of the bracket games whose result was added or changed,
     in any order, each once. If nothing changed, it is empty.
   - `problems` lists short descriptions, in any order. There is at least one for each
     skipped day, each skipped event and each disagreement. There is also one for each
     finished game that has a team not in `team_ids`, or whose teams are not due to
     meet in the bracket. If there were no problems, it is empty.

## Out of scope

Running on a schedule, retrying, and loading the bracket or team ids from ESPN. The
pick deadline is not affected by anything ESPN sends.

Unit tests must not use the network. Use only the Python standard library.
