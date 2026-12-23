"""Keeps everyone in one JSON file, which is replaced as a whole."""
import json
import os
from pathlib import Path


class Store:
    def __init__(self, folder):
        self.path = Path(folder) / "pool.json"
        self.members = {}

    def load(self):
        if self.path.exists():
            self.members = json.loads(self.path.read_text(encoding="utf-8"))
        return self.members

    def save(self, name, token, picks):
        members = self.members | {name: [token, picks]}
        new = self.path.with_suffix(".new")
        with open(new, "w", encoding="utf-8") as file:
            json.dump(members, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(new, self.path)
        self.members = members
