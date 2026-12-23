# BP-5: A page for the pool

As a pool member, I want a web page where I can join, fill in my bracket and see the
leaderboard, so that I can play without anyone running Python for me.

This builds on `Pool` (`bracket_pool/submissions.py`) and `Scoreboard`
(`bracket_pool/scoring.py`). Keep their behaviour. You may add a method to them if you
need one.

## Parts

- **API:** `bracket_pool/web.py`, built with FastAPI:

  ```python
  def create_app(bracket: dict, now, results, web_dir: str) -> FastAPI: ...
  ```

  `bracket` and `now` are what `Pool` takes. `results()` returns the results so far as
  `{game id: winner}`, in any order. They always fit the bracket, and can change at any
  time. The app serves `web_dir/index.html` at `/` and the folder's other files beside
  it, such as `/app.js`.
- **Page:** `web/index.html`, plus any other files it needs in `web/`. Plain HTML, CSS
  and JavaScript, with no build step and nothing loaded from other sites. It must work
  for any bracket with this structure, not only the sample.

`sample.json` holds an eight-team bracket and a time before its deadline. Everything is
kept in memory. The pool runs at `http://127.0.0.1` for now, without HTTPS.

## Acceptance criteria

### Joining
1. A new visitor sees a text box labelled `Your name` and a `Join` button.
2. A name has 1 to 30 characters after removing spaces at both ends. Otherwise the
   visitor sees `Names need 1 to 30 characters.`
3. Names are unique, ignoring upper and lower case. Otherwise the visitor sees
   `That name is taken.`
4. After joining, the page shows `Playing as NAME`, and still does after a reload. The
   trimmed name is the member's user id in `Pool` and `Scoreboard`.
5. Joining gives that browser a private session in an HttpOnly cookie that nobody could
   guess. The server works out who is acting only from that session. A session can't
   join a second time.
6. Nobody can join once the deadline has passed. They see the late message below.

### Picking
7. Each game has a drop-down whose accessible label is exactly the game's id, such as
   `Q1`. Its options are an empty choice and the teams that can be in that game: the
   teams in its slots, and the teams the member has picked to win the games before it.
8. If a changed pick means a later pick is no longer possible, that later pick is
   cleared. Other picks stay.
9. `Save picks` saves all the current picks, complete or not. Then the page shows
   `Bracket complete`, or `Missing: ` and the ids of the games without a pick, in
   bracket order, separated by a comma and a space: `Missing: Q2, F`.
10. After a reload, the member sees their saved picks.
11. A save after the deadline changes nothing, and the member sees `LATE_MESSAGE` from
    `submissions.py`.

### Leaderboard
12. A table labelled `Leaderboard` has the columns `Rank`, `Name` and `Points`. It lists
    members whose saved bracket is complete and valid, ranked by `Scoreboard`.
13. Everyone can see it, including visitors who haven't joined. It's up to date when the
    page loads, after saving, and after pressing `Refresh leaderboard`.

### Safety
14. Nobody can see or change another member's picks through the API.
15. Names appear as plain text, even if they contain HTML.
16. A request with a missing, malformed or unexpected body gets a 4xx response and
    changes nothing.

Messages that report success go in an element with `role="status"`, and errors in one
with `role="alert"`. The page must not cause JavaScript errors.

## The contract's story

The architect's story follows one browser, using `sample.json` with no results yet. Its
scenes are:

1. `start`: a visitor opens the page. Nobody has joined.
2. `join`: they join as `Ana`.
3. `save one pick`: they pick Ash in Q1 and save.
4. `save every pick`: they add Cedar in Q2, Elm in Q3, Gum in Q4, Ash in S1, Elm in S2
   and Ash in F, and save.

## Out of scope

Logging out, returning on another device, databases, connecting ESPN, choosing a
bracket, and deployment. Limits on request size and speed will be handled at deployment.
