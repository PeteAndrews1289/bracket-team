"""Checks BP-6's own tests: correct solutions must pass, and known mistakes must fail.

There are three correct solutions that store data differently, because the ticket leaves
that choice to the developer.
"""
import shutil
from pathlib import Path

import pytest

from team import checks

ROOT = Path(__file__).resolve().parent.parent
TICKET = ROOT / "tickets" / "BP-6"
REFERENCE = ROOT / "tests" / "bp6_reference"

WEB, STORE = "web.py", "storage.py"
# SQLite's other mode keeps recent changes in a second file.
WAL = (STORE, "        try:\n            if", "        try:\n"
       '            self.db.execute("PRAGMA journal_mode=WAL")\n            if')
# Each mistake: the store it starts from, the file, and the change.
MISTAKES = {
    "forgets who is signed in": ("sqlite", WEB, "        sessions[token] = name\n        names[name.casefold()] = name\n        if", "        names[name.casefold()] = name\n        if"),
    "lets taken names be reused": ("sqlite", WEB, "        names[name.casefold()] = name\n        if", "        if"),
    "forgets members without picks": ("sqlite", STORE, "FROM members", "FROM members WHERE data NOT LIKE '%null]'"),
    "forgets unfinished brackets": ("json", WEB, "if picks is not None:", "if picks is not None and len(picks) == len(games):"),
    "restores picks through the deadline check": ("json", WEB, "pool._picks[name] = picks\n", 'pool.submit(name, {"picks": picks})\n'),
    "overwrites the file in place": ("json", STORE, 'new = self.path.with_suffix(".new")', "new = self.path"),
    "stores after answering": ("json", STORE, "        new = self", "        self.members = members\n        import threading\n        threading.Timer(0.3, self.write, [members]).start()\n\n    def write(self, members):\n        new = self"),
    "sends the default error when storing fails": ("sqlite", WEB, "        except Exception:\n            return False\n", "        finally:\n            pass\n"),
    "says saved when it wasn't": ("sqlite", WEB, "            return False\n        return True\n\n    # The", "            return True\n        return True\n\n    # The"),
    "keeps the new picks after a failed save": ("json", WEB, "                pool._picks[name] = previous\n", "                pass\n"),
    "keeps first picks after a failed save": ("json", WEB, "                del pool._picks[name]\n", "                pass\n"),
    "takes the name even if joining fails": ("json", WEB, "        if not stored(name, token, None):", "        names[name.casefold()] = name\n        if not stored(name, token, None):"),
    "starts empty when the data is damaged": ("json", STORE, '            self.members = json.loads(self.path.read_text(encoding="utf-8"))\n', '            try:\n                self.members = json.loads(self.path.read_text(encoding="utf-8"))\n            except ValueError:\n                pass\n'),
    "deletes damaged data": ("sqlite", STORE, "            self.db.close()\n            raise\n", '            self.db.close()\n            (Path(folder) / "pool.db").unlink()\n            raise\n'),
    "always needs a data_dir": ("json", WEB, "if data_dir is not None else None", 'if data_dir is not None else Store(web_dir)'),
}


def score(tmp_path, tests, store, changes=()):
    package = tmp_path / "bracket_pool"
    package.mkdir()
    for name in ("__init__", "picks", "scoring", "submissions"):
        shutil.copy(ROOT / "app" / "bracket_pool" / f"{name}.py", package)
    shutil.copytree(ROOT / "app" / "web", tmp_path / "web")
    files = {WEB: (REFERENCE / "web.py").read_text("utf-8"),
             STORE: (REFERENCE / f"{store}_store.py").read_text("utf-8")}
    for name, old, new in changes:
        assert files[name].count(old) == 1, (name, old)
        files[name] = files[name].replace(old, new)
    for name, text in files.items():
        (package / name).write_text(text, encoding="utf-8")
    return checks.run_tests(tmp_path, TICKET / tests, 180,
                            ROOT / "tickets" / "BP-5" / "sample.json",
                            "real" if tests == "final" else "")


@pytest.mark.parametrize("store,changes", [("sqlite", ()), ("sqlite", [WAL]), ("json", ())],
                         ids=["sqlite", "sqlite-wal", "json"])
@pytest.mark.parametrize("tests", ["feedback", "final"])
def test_correct_solutions_pass(tmp_path, tests, store, changes):
    result = score(tmp_path, tests, store, changes)
    assert result.ok, result.output


@pytest.mark.parametrize("name", MISTAKES)
def test_mistake_is_caught(tmp_path, name):
    store, *change = MISTAKES[name]
    result = score(tmp_path, "final", store, [change])
    assert 0 < result.total and result.passed < result.total, result.output
