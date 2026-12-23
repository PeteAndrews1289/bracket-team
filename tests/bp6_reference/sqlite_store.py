"""Keeps each member in a row of a SQLite database."""
import json
import sqlite3
from pathlib import Path


class Store:
    def __init__(self, folder):
        self.db = sqlite3.connect(Path(folder) / "pool.db", isolation_level=None,
                                  check_same_thread=False)
        try:
            if self.db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("The stored data is damaged.")
            self.db.execute("CREATE TABLE IF NOT EXISTS members (name PRIMARY KEY, data)")
        except Exception:
            self.db.close()
            raise

    def load(self):
        return {json.loads(name): json.loads(data)
                for name, data in self.db.execute("SELECT * FROM members")}

    def save(self, name, token, picks):
        self.db.execute("INSERT OR REPLACE INTO members VALUES (?, ?)",
                        (json.dumps(name), json.dumps([token, picks])))
