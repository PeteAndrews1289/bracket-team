"""Getting game results from ESPN's unofficial scoreboard API."""

import json
import urllib.request

URL = (
    "https://site.api.espn.com/apis/site/v2/sports/basketball/"
    "mens-college-basketball/scoreboard?dates={date}&groups=100&limit=100"
)


def fetch_espn(date: str, opener=urllib.request.urlopen) -> dict:
    """Return ESPN's decoded response for one day; errors are not caught."""
    response = opener(URL.format(date=date), timeout=10)
    try:
        return json.load(response)
    finally:
        response.close()


def _parse_event(event):
    """Return (pair of team ids, winner id), or None if the game is unfinished.

    Raises ValueError if the event does not have the expected structure.
    """
    try:
        (competition,) = event["competitions"]
        completed = competition["status"]["type"]["completed"]
        first, second = competition["competitors"]
        ids = [first["team"]["id"], second["team"]["id"]]
        winners = [
            team_id
            for team_id, competitor in zip(ids, (first, second))
            if competitor.get("winner") is True
        ]
    except (KeyError, TypeError) as error:
        raise ValueError("unexpected structure") from error

    if not isinstance(completed, bool):
        raise ValueError("completed is not true or false")
    if not all(isinstance(team_id, str) for team_id in ids) or ids[0] == ids[1]:
        raise ValueError("not two different teams")
    if not completed:
        return None
    if len(winners) != 1:
        raise ValueError("not exactly one winner")
    return frozenset(ids), winners[0]


def _collect(dates: list[str], fetch, problems: list) -> dict:
    """Map each pair of team ids to the winner ids of its finished games."""
    finished = {}
    for date in dates:
        try:
            response = fetch(date)
        except Exception as error:
            problems.append(f"{date}: could not fetch ({error!r})")
            continue
        events = response.get("events") if isinstance(response, dict) else None
        if not isinstance(events, list):
            problems.append(f"{date}: response has no list of events")
            continue

        for number, event in enumerate(events, start=1):
            try:
                game = _parse_event(event)
            except ValueError as error:
                problems.append(f"{date}: skipped event {number}: {error}")
                continue
            if game is not None:
                pair, winner_id = game
                finished.setdefault(pair, []).append(winner_id)
    return finished


def sync(scoreboard, bracket: dict, team_ids: dict, dates: list[str],
         fetch=fetch_espn) -> dict:
    """Record every result that ESPN's responses for ``dates`` support."""
    problems = []
    finished = _collect(dates, fetch, problems)

    before = scoreboard.results()
    names = {team_id: team for team, team_id in team_ids.items()}
    due = set()  # pairs of team ids that are due to meet

    # Feeders have a lower round, so one pass in round order settles each game's
    # teams, including any corrections, before the game itself is matched.
    for game in sorted(bracket["games"], key=lambda g: g["round"]):
        results = scoreboard.results()
        teams = [
            slot["team"] if "team" in slot else results.get(slot["winner_of"])
            for slot in game["slots"]
        ]
        if None in teams:
            continue
        pair = frozenset(team_ids[team] for team in teams)
        due.add(pair)

        winner_ids = set(finished.get(pair, []))
        if len(winner_ids) == 1:
            winner = names[winner_ids.pop()]
            if results.get(game["id"]) != winner:
                scoreboard.record(game["id"], winner)

    for pair, winner_ids in finished.items():
        label = " and ".join(sorted(names.get(i, f"team id {i}") for i in pair))
        if len(set(winner_ids)) > 1:
            problems.append(f"{label}: finished games disagree about the winner")
        if not pair <= names.keys():
            problems += [f"{label}: team not in team_ids"] * len(winner_ids)
        elif pair not in due:
            problems += [f"{label}: not due to meet"] * len(winner_ids)

    # Compared at the end: a correction can remove a later result that is then
    # recorded again unchanged.
    recorded = [
        game_id
        for game_id, winner in scoreboard.results().items()
        if before.get(game_id) != winner
    ]
    return {"recorded": recorded, "problems": problems}
