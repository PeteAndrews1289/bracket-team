# BP-2: Lock picks at the deadline

As a pool member, I want everyone's picks to lock when the first game starts, so
that nobody can pick winners after seeing results.

This builds on `validate_picks` in `bracket_pool/picks.py` from BP-1. Use it rather
than checking picks again.

## Interface

Create `bracket_pool/submissions.py`:

```python
LATE_MESSAGE = "Picks needed to be in before the earliest game started."

class Pool:
    def __init__(self, bracket: dict, now): ...
    def submit(self, user_id: str, request) -> dict: ...
    def status(self, user_id: str) -> str: ...
    def picks(self, user_id: str) -> dict: ...
```

- `bracket` has the same shape as in BP-1, and games can also have a `starts_at`: an
  ISO 8601 time with a UTC offset, such as `"2027-03-16T18:40:00-04:00"`. It is
  missing or `None` for games that aren't scheduled yet. At least one game has it.
- `now` is a function that returns the server's current time as a timezone-aware
  `datetime`. Tests pass in a fake clock.
- `user_id` is the signed-in user, already checked by the server.
- `request` is the body sent by the user's browser. It should look like
  `{"picks": {"R1-1": "Duke"}}`, but a user can send anything at all.

## Acceptance criteria

1. The deadline is the start time of the earliest scheduled game in the bracket,
   whatever its round and wherever it is listed.
2. Picks lock at exactly that moment. A submission one microsecond earlier is on
   time. A submission at the deadline or later is late.
3. A late submission returns `{"accepted": False, "message": LATE_MESSAGE}` and
   changes nothing. This applies to every late submission, whatever it contains.
4. A submission on time replaces all of that user's saved picks and returns
   `{"accepted": True, "problems": [...]}`, where `problems` is the result of
   `validate_picks`. Picks with problems are still saved, so a user can save an
   unfinished bracket and come back to it. Problems are only about how the bracket was
   filled in. Game results play no part: a team losing never makes a bracket invalid.
5. A submission on time that is not a dict with a `picks` dict, whose keys are all
   strings and whose values are all strings or `None`, returns
   `{"accepted": False, "message": ...}` with a short explanation. It changes
   nothing and does not raise an exception.
6. `status` returns:
   - `"not_submitted"`: the user has no saved picks, before or after the deadline
   - `"needs_changes"`: before the deadline, the saved picks have problems
   - `"complete"`: before the deadline, the saved picks have no problems
   - `"invalid"`: from the deadline on, the saved picks have problems. An incomplete
     bracket is therefore invalid.
   - `"locked"`: from the deadline on, the saved picks have no problems
7. `picks` returns the user's saved picks, or `{}` if there are none.
8. **There are no exceptions to the deadline, including for admins.** Once picks are
   locked, nothing may change a saved bracket, and the code offers no way to extend,
   reopen or override the deadline.

## Out of scope

Storing picks in a database, web pages, and signing in. Data can be kept in memory.
You may assume the bracket is well formed and does not change after the pool is
created.

Use only the Python standard library.
