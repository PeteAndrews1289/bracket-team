"""SQLite storage: one row of current state per run, plus an append-only event log."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

TABLES = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, created TEXT NOT NULL, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), at TEXT NOT NULL,
    actor TEXT NOT NULL, kind TEXT NOT NULL, cost_usd REAL NOT NULL, data TEXT NOT NULL);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.executescript(TABLES)

    def _connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def create(self, run_id, state):
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO runs VALUES (?, ?, ?)", (run_id, now(), json.dumps(state)))

    def load(self, run_id):
        with closing(self._connect()) as db:
            row = db.execute("SELECT state FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(f"No run called {run_id}")
        return json.loads(row["state"])

    def record(self, run_id, state, actor, kind, data, cost_usd=0.0):
        """Save the event and the state it led to together, so a crash can't split them."""
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO events (run_id, at, actor, kind, cost_usd, data) "
                       "VALUES (?, ?, ?, ?, ?, ?)",
                       (run_id, now(), actor, kind, cost_usd, json.dumps(data)))
            db.execute("UPDATE runs SET state = ? WHERE id = ?", (json.dumps(state), run_id))

    def events(self, run_id):
        with closing(self._connect()) as db:
            rows = db.execute("SELECT * FROM events WHERE run_id = ? ORDER BY seq", (run_id,))
            return [dict(row) | {"data": json.loads(row["data"])} for row in rows]

    def runs(self):
        with closing(self._connect()) as db:
            rows = db.execute("SELECT * FROM runs ORDER BY created, rowid").fetchall()
        return [{"id": r["id"], "created": r["created"], **json.loads(r["state"])} for r in rows]
