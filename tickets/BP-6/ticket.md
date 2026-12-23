# BP-6: Keep picks after a restart

As a pool member, I want my picks to still be there after the app restarts, so that I
don't have to join and fill in my bracket again.

This builds on `create_app` (`bracket_pool/web.py`) and `Pool`
(`bracket_pool/submissions.py`) from BP-5 and BP-2. Apart from what is written here, the
app behaves as it does today. The page in `web/` doesn't change.

## Interface

`create_app` gets one optional argument:

```python
def create_app(bracket: dict, now, results, web_dir: str,
               data_dir: str | None = None) -> FastAPI: ...
```

- `data_dir` is an existing folder that the app can write to and that is kept between
  restarts. It is empty the first time. Only one running app uses it at a time.
- A restart means calling `create_app` again with the same `data_dir` and bracket. The
  earlier app gets no more requests, but it may have stopped suddenly, without any
  chance to clean up.
- The bracket has the same games and teams after a restart. Games that had no
  `starts_at` may have one now, always later than the deadline.

## Acceptance criteria

### After a restart with the same `data_dir`
1. Every member's last successfully saved picks are back, complete or not. `GET /api/me`
   returns them exactly as it did before the restart.
2. A browser that had joined is still joined under the same name, using the session
   cookie it already has. This includes members who haven't saved any picks. Before the
   deadline, they can go on changing and saving their picks.
3. Names stay taken, ignoring upper and lower case. Joining with one from another
   browser gets the usual 409 and `That name is taken.`
4. The leaderboard lists the same members with the same picks as before, scored against
   what `results()` returns now.
5. The deadline still applies. If it has passed, including while the app was stopped,
   joining and saving are refused with `LATE_MESSAGE`, and saved picks can still be
   seen but not changed.

### Saving
6. Once the app has answered a join or a save with success, that change survives a
   restart, even if the app stops suddenly straight afterwards.
7. If the app stops suddenly during a save, the member has either all of their previous
   picks or all of the new ones after the restart, never a mixture. The app still
   starts, and other members' data is unaffected.
8. If a join or a save that would otherwise succeed can't be stored in `data_dir`, for
   example because the disk is full, the response has status 500 and the body
   `{"message": "Couldn't save. Try again."}`. Nothing changes, either now or after a
   restart: a failed save leaves the previous picks, and a failed join sets no cookie
   and leaves the name free. The app keeps running.

### Starting
9. With an empty `data_dir`, the app starts with no members.
10. If the stored data can't be read or is damaged, `create_app` raises an exception. It
    doesn't start with members or picks missing, and it leaves the stored data as it was.
11. Without `data_dir`, or with `None`, the app keeps everything in memory as it does
    today, and a new app starts with no members.

## Assumptions

- Members stay joined after a restart, and names stay taken. Otherwise members couldn't
  get back to their own picks, because there is no other way to sign in.
- Members who have joined but not saved any picks are kept too.
- "Restart" includes crashes and sudden stops, not only a clean shutdown.
- If a change can't be stored, the member sees `Couldn't save. Try again.` and the change
  isn't made, so nobody believes picks are safe when they aren't.
- If the stored data is damaged, the app refuses to start and leaves the data alone, so
  that someone can try to rescue it. It doesn't quietly start an empty pool.
- A `data_dir` is for one pool with one bracket. A new pool gets a new, empty folder.

## Out of scope

- Choices in the page that haven't been saved with `Save picks`.
- Picks made before this ticket is in use. They exist only in memory and can't be
  recovered.
- Storing game results. They still come from `results()`.
- Returning on another device or after losing the cookie, and logging out. The session
  cookie still lasts 60 days from joining.
- Backups, repairing damaged data, and a history of earlier picks.
- Restarting with different games or teams, and several apps sharing one `data_dir`.
- Updating `contract/api.json`. Where it differs from this ticket, follow the ticket.
