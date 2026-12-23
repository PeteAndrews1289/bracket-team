"""Runs tests on behalf of the agents. Agents never run anything themselves.

The code under test was written by a model and runs with your user account's
permissions. It gets a temporary folder, a time limit and an environment without
your API key, but this is not a security sandbox.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .webkit import story

PACKAGE = "bracket_pool"
WEBKIT = Path(__file__).resolve().parent / "webkit"
REPLAY = WEBKIT / "replay"
# The last four are how Playwright finds an installed browser on Windows.
KEEP_ENV = ("SYSTEMROOT", "SYSTEMDRIVE", "PATH", "PATHEXT", "TEMP", "TMP", "HOME", "LANG",
            "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "USERPROFILE")
OUTPUT_LIMIT = 6000


@dataclass
class CheckResult:
    ok: bool
    passed: int
    total: int
    output: str


def check_contract(workspace, scenes):
    """Check the architect's contract. This only reads data, so no code runs."""
    try:
        data = json.loads((Path(workspace) / "contract" / "api.json").read_text(encoding="utf-8"))
        found = story.problems(data, scenes)
    except (OSError, ValueError, RecursionError) as exc:
        found = [f"contract/api.json could not be read: {exc}"]
    return CheckResult(not found, int(not found), 1, "\n".join(found))


def check_ticket(draft, name, app):
    """Check the parts of the PM's ticket that need no judgment. No code runs."""
    try:
        text = (Path(draft) / "ticket.md").read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        return CheckResult(False, 0, 1, f"draft/ticket.md could not be read: {exc}")
    found, sections, current, fenced = [], {}, "", False
    lines = text.splitlines()
    if not lines or not re.fullmatch(rf"# {re.escape(name)}: \S.*", lines[0]):
        found.append(f"The first line must be `# {name}: ` and a title.")
    for line in lines[1:]:
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            current = line[3:].strip()
        elif current and line.strip():
            sections.setdefault(current, []).append("" if fenced else line)
    for title in ("Acceptance criteria", "Assumptions", "Out of scope"):
        if title not in sections:
            found.append(f"`## {title}` is missing or empty.")
    numbers = [int(m[1]) for line in sections.get("Acceptance criteria", ())
               if (m := re.match(r"(\d+)\. ", line))]
    if not numbers or numbers != list(range(1, len(numbers) + 1)):
        found.append("The acceptance criteria must be numbered 1, 2, 3 and so on.")
    try:
        app = Path(app).resolve()
        requires = Path(draft) / "requires.txt"
        for file in requires.read_text(encoding="utf-8").split() if requires.is_file() else ():
            target = (app / file).resolve()
            if not target.is_relative_to(app) or not target.is_file():
                found.append(f"requires.txt lists {file}, which isn't in the app.")
    except (OSError, ValueError) as exc:
        found.append(f"draft/requires.txt could not be read: {exc}")
    return CheckResult(not found, int(not found), 1, "\n".join(found))


def _environment():
    env = {k: v for k, v in os.environ.items() if k.upper() in KEEP_ENV}
    return env | {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}


def _copy_app(workspace, sample, target):
    """Copy only what the app needs, plus the servers used to try it out."""
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(workspace / PACKAGE, target / PACKAGE, ignore=ignore)
    if sample:
        for folder in ("web", "contract"):
            if (workspace / folder).is_dir():
                shutil.copytree(workspace / folder, target / folder, ignore=ignore)
        (target / "web").mkdir(exist_ok=True)
        shutil.copy(sample, target / "sample.json")
        for name in ("kit.py", "story.py"):
            shutil.copy(WEBKIT / name, target / name)


def run_tests(workspace, tests, timeout=60, sample=None, server=""):
    """Copy the package and one test folder somewhere clean, then run pytest there.

    Only named folders are copied, so a stray conftest.py or pytest.ini in the
    workspace can't influence the result. Web tickets pass their `sample` data, and
    browser tests also say which `server` to use: "fake" or "real".
    """
    workspace, tests = Path(workspace), Path(tests)
    if not (workspace / PACKAGE).is_dir():
        return CheckResult(False, 0, 0, f"The {PACKAGE}/ folder does not exist.")
    if not tests.is_dir() or not any(tests.rglob("test_*.py")):
        return CheckResult(False, 0, 0, f"No test_*.py files were found in {tests.name}/.")
    with tempfile.TemporaryDirectory(prefix="team-", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        _copy_app(workspace, sample, tmp)
        shutil.copytree(tests, tmp / "checks", ignore=shutil.ignore_patterns("__pycache__"))
        (tmp / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        env = _environment()
        if server:
            shutil.copy(WEBKIT / "browser_fixtures.py", tmp / "conftest.py")
            env["TEAM_SERVER"] = server
        command = [sys.executable, "-m", "pytest", "checks", "-q", "--tb=short", "--color=no",
                   "-p", "no:cacheprovider", "--junitxml=report.xml"]
        try:
            done = subprocess.run(command, cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            return CheckResult(False, 0, 0, f"The tests did not finish within {timeout} seconds.")
        output = (done.stdout + done.stderr).replace(str(tmp), "").strip()
        if server and done.returncode == 3:
            # Your computer's problem, not the agents', so don't blame them for it.
            raise RuntimeError(f"The browser tests could not start.\n{output[-500:]}")
        if len(output) > OUTPUT_LIMIT:
            half = OUTPUT_LIMIT // 2
            output = f"{output[:half]}\n... output shortened ...\n{output[-half:]}"
        try:
            suites = list(ET.parse(tmp / "report.xml").getroot().iter("testsuite"))
        except (OSError, ET.ParseError):
            # For example, the code under test ended the whole process.
            return CheckResult(False, 0, 0, output or "The test run ended without a report.")
    total = sum(int(s.get("tests", 0)) for s in suites)
    bad = sum(int(s.get(k, 0)) for s in suites for k in ("failures", "errors", "skipped"))
    return CheckResult(done.returncode == 0 and total > 0 and bad == 0,
                       max(0, total - bad), total, output)


def preview(workspace, sample, port):
    """Serve a run's app on this computer until Ctrl+C.

    Anything the app saves goes in the run's preview-data folder, so it is still there
    the next time. Delete that folder to start again.
    """
    data = Path(workspace).resolve() / "preview-data"
    data.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="team-", ignore_cleanup_errors=True) as tmp:
        _copy_app(Path(workspace), sample, Path(tmp))
        try:
            return subprocess.run([sys.executable, "kit.py", str(port), str(data)], cwd=tmp,
                                  env=_environment()).returncode
        except KeyboardInterrupt:
            return 0
