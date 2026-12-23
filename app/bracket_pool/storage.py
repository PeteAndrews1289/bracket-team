"""Keeping the pool's members and their picks in a folder.

Everything is in one file: a line with the SHA-256 of the rest, then JSON.
"""

import contextlib
import hashlib
import json
import os

FILE_NAME = "pool.json"


def _digest(body: bytes) -> bytes:
    return hashlib.sha256(body).hexdigest().encode("ascii")


def load(data_dir: str) -> tuple[dict, dict]:
    """Return (sessions, picks) as last saved, or two empty dicts if never saved.

    Raises if the data can't be read or is damaged. Nothing is changed.
    """
    try:
        with open(os.path.join(data_dir, FILE_NAME), "rb") as file:
            content = file.read()
    except FileNotFoundError:
        return {}, {}
    digest, _, body = content.partition(b"\n")
    if digest != _digest(body):
        raise ValueError(f"the stored data in {data_dir!r} is damaged")
    data = json.loads(body)
    return data["sessions"], data["picks"]


def save(data_dir: str, sessions: dict, picks: dict) -> None:
    """Replace the stored data; if this raises OSError, it is unchanged.

    The new data is written to a second file, which then replaces the first in
    one step, so a sudden stop leaves either all the old data or all the new.
    """
    body = json.dumps({"sessions": sessions, "picks": picks}).encode("ascii")
    path = os.path.join(data_dir, FILE_NAME)
    temporary = path + ".tmp"
    try:
        with open(temporary, "wb") as file:
            file.write(_digest(body) + b"\n" + body)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(temporary)
        raise
    _sync_folder(data_dir)


def _sync_folder(data_dir: str) -> None:
    """Make the replacement itself survive a power cut, where possible."""
    if os.name == "nt":  # Windows cannot open a folder like this.
        return
    # The new data is already in place, so a failure here must not be reported
    # as a change that wasn't made.
    with contextlib.suppress(OSError):
        folder = os.open(data_dir, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
