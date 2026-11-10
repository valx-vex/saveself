"""Finding the person's Hermes: its home, its state.db, its Python, and whether it is running.

Each probe has three outcomes: a value, a refusal with the reason, or "could
not check". Could-not-check is never treated as a pass by the caller.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

PROCESS_PATTERN = re.compile(r"(^|[/\s])hermes(-acp)?(\s|$)|hermes_cli|hermes-agent|hermes\.app", re.IGNORECASE)


def active_hermes_home() -> Path:
    """The home of the active Hermes profile when Hermes is importable, else the default."""
    try:
        from hermes_constants import get_hermes_home
        return Path(get_hermes_home())
    except Exception:  # noqa: BLE001 - not inside Hermes
        return default_hermes_home()


def default_hermes_home() -> Path:
    env = os.environ.get("HERMES_HOME")
    return Path(env).expanduser() if env else Path.home() / ".hermes"


def state_db_path(home: Path, profile: Optional[str]) -> Path:
    """Where the session store lives for *home* (and *profile*, if one is named)."""
    if profile:
        return home / "profiles" / profile / "state.db"
    return home / "state.db"


def hermes_python(explicit: Optional[str], inside_hermes: bool = False) -> Tuple[Optional[Path], str]:
    """The Python interpreter Hermes runs on: (path, how it was found) or (None, why not)."""
    if inside_hermes and not explicit:
        import sys
        return Path(sys.executable), "the Python this Hermes runs on"
    if explicit:
        path = Path(explicit).expanduser()
        return (path, "given with --hermes-python") if path.exists() else (None, f"{path} does not exist")
    launcher = shutil.which("hermes")
    if not launcher:
        return None, "no `hermes` command on PATH; pass --hermes-python"
    try:
        with open(launcher, "rb") as handle:
            first = handle.readline().decode("utf-8", "replace").strip()
    except OSError:
        return None, f"cannot read {launcher}; pass --hermes-python"
    if first.startswith("#!"):
        parts = first[2:].strip().split()
        if parts and parts[0].endswith("/env") and len(parts) > 1:
            found = shutil.which(parts[1])
            return (Path(found), f"from the shebang of {launcher}") if found else (None, f"cannot resolve `{parts[1]}`")
        if parts:
            return Path(parts[0]), f"from the shebang of {launcher}"
    return None, f"{launcher} has no Python shebang; pass --hermes-python"


def can_import_hermes(python: Path, hermes_home: Path) -> Tuple[bool, str]:
    """Whether *python* can import the two Hermes modules the importer needs."""
    env = dict(os.environ, HERMES_HOME=str(hermes_home))
    try:
        proc = subprocess.run(
            [str(python), "-c", "import hermes_state, hermes_constants"],
            capture_output=True, text=True, timeout=60, env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"could not run {python} ({type(exc).__name__})"
    if proc.returncode != 0:
        return False, f"{python} cannot import hermes_state / hermes_constants"
    return True, f"{python} imports hermes_state and hermes_constants"


def running_hermes() -> Optional[List[str]]:
    """Hermes processes running now (pid and command), [] if none, None if we could not check."""
    try:
        proc = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    mine = {os.getpid(), os.getppid()}
    found = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        pid_text, _, command = line.partition(" ")
        if not pid_text.isdigit() or int(pid_text) in mine:
            continue
        if PROCESS_PATTERN.search(command):
            program = command.split()[0].rsplit("/", 1)[-1] if command.split() else "?"
            found.append(f"PID {pid_text} ({program})")  # never the command line: it can carry a prompt
    return found
