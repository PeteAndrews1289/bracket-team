"""Validation of a pool member's bracket picks."""


def validate_picks(bracket: dict, picks: dict) -> list[dict]:
    """Return the problems with ``picks``; an empty list means they are valid.

    Each problem is ``{"game_id": ..., "code": ...}``. Problems for games in the
    bracket come first, in bracket order, then unknown games sorted by id.
    """
    games = {game["id"]: game for game in bracket["games"]}
    teams = {
        slot["team"]
        for game in games.values()
        for slot in game["slots"]
        if "team" in slot
    }

    codes = {}  # game id -> problem code, only for games with a problem
    winners = {}  # game id -> set of teams that may advance from the game

    # Feeders are resolved before the games they feed. An explicit stack is used
    # so that a very deep bracket cannot hit Python's recursion limit.
    for start_id in games:
        stack = [start_id]
        while stack:
            game_id = stack[-1]
            if game_id in winners:
                stack.pop()
                continue

            slots = games[game_id]["slots"]
            unresolved = [
                slot["winner_of"]
                for slot in slots
                if "winner_of" in slot and slot["winner_of"] not in winners
            ]
            if unresolved:
                stack.extend(unresolved)
                continue

            contenders = set()
            for slot in slots:
                if "team" in slot:
                    contenders.add(slot["team"])
                else:
                    contenders |= winners[slot["winner_of"]]

            pick = picks.get(game_id)
            if pick is None or pick == "":
                codes[game_id] = "missing_pick"
            elif pick not in teams:
                codes[game_id] = "unknown_team"
            elif pick not in contenders:
                codes[game_id] = "team_not_in_game"

            # A bad pick leaves the winner undecided: any contender may advance.
            winners[game_id] = contenders if game_id in codes else {pick}
            stack.pop()

    problems = [
        {"game_id": game_id, "code": codes[game_id]}
        for game_id in games
        if game_id in codes
    ]
    # None and "" mean "no pick", so they are not picks for an unknown game.
    problems += [
        {"game_id": game_id, "code": "unknown_game"}
        for game_id in sorted(picks)
        if game_id not in games and picks[game_id] not in (None, "")
    ]
    return problems
