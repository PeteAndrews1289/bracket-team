"""Acceptance tests whose failures are sent back to the developer agent."""
from bracket_pool.picks import validate_picks


def team(name):
    return {"team": name}


def winner(game):
    return {"winner_of": game}


def four_teams():
    return {"games": [
        {"id": "S1", "slots": [team("Duke"), team("Iona")]},
        {"id": "S2", "slots": [team("Kansas"), team("Drake")]},
        {"id": "F", "slots": [winner("S1"), winner("S2")]},
    ]}


def problem(game_id, code):
    return {"game_id": game_id, "code": code}


def test_valid_picks():
    assert validate_picks(four_teams(), {"S1": "Duke", "S2": "Drake", "F": "Drake"}) == []


def test_no_picks_reports_every_game():
    assert validate_picks(four_teams(), {}) == [
        problem("S1", "missing_pick"), problem("S2", "missing_pick"), problem("F", "missing_pick")]


def test_team_picked_to_lose_cannot_advance():
    assert validate_picks(four_teams(), {"S1": "Duke", "S2": "Drake", "F": "Iona"}) == [
        problem("F", "team_not_in_game")]


def test_unknown_team():
    assert validate_picks(four_teams(), {"S1": "Duke", "S2": "Drake", "F": "Nowhere"}) == [
        problem("F", "unknown_team")]


def test_unknown_game_comes_last():
    picks = {"ZZ": "Duke", "S1": "Duke", "S2": "Drake", "AA": "Duke"}
    assert validate_picks(four_teams(), picks) == [
        problem("F", "missing_pick"), problem("AA", "unknown_game"), problem("ZZ", "unknown_game")]


def test_missing_feeder_does_not_cascade():
    assert validate_picks(four_teams(), {"S2": "Drake", "F": "Iona"}) == [
        problem("S1", "missing_pick")]
