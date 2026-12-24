"""Finding the person's Hermes: its home, its state.db, its Python, and whether it is running.

Each probe has three outcomes: a value, a refusal with the reason, or "could
not check". Could-not-check is never treated as a pass by the caller.
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple, Union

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


@dataclass(frozen=True)
class InstalledPython:
    """The Python of a Hermes 1.1 or later, as its own installer lays it out: the interpreter
    knows nothing of Hermes, whose code is in *root* and enters through ``hermes_bootstrap``."""

    path: Path
    root: Path

    def __str__(self) -> str:
        return str(self.path)


HermesPython = Union[Path, InstalledPython]

_INSIDE = Path(__file__).resolve().with_name("inside_hermes.py")


def command(python: HermesPython, what: str, *args: str) -> List[str]:
    """The command that runs *what* with Hermes importable: a script, or a word ``inside_hermes.py`` knows."""
    if isinstance(python, InstalledPython):
        return [str(python.path), "-I", str(_INSIDE), str(python.root), what, *args]
    return [str(python), str(_INSIDE), "-", what, *args]


def launcher() -> Optional[str]:
    """The ``hermes`` command: on PATH, or where its installer puts it (a Terminal opened
    before the installation does not have that folder on its PATH yet)."""
    found = shutil.which("hermes")
    if found:
        return found
    usual = Path.home() / ".local" / "bin" / "hermes"
    return str(usual) if os.access(usual, os.X_OK) else None


def _is_code_of_hermes(folder: Path) -> bool:
    return (folder / "hermes_bootstrap.py").is_file() and (folder / "hermes_constants.py").is_file()


def _ask_launcher(command_path: str) -> Optional[InstalledPython]:
    """The Python and the code behind a launcher that is not a Python script, from the launcher
    itself: ``--print-runtime-command`` says which interpreter, ``--run-module site`` which folders."""
    def ask(*args: str) -> str:
        proc = subprocess.run([command_path, *args], capture_output=True, text=True, timeout=60)
        return proc.stdout if proc.returncode == 0 else ""

    try:
        python = Path(json.loads(ask("--print-runtime-command"))[0])
        folders = re.search(r"^sys\.path = (\[.*?^\])", ask("--run-module", "site"), re.MULTILINE | re.DOTALL)
        roots = [Path(p) for p in ast.literal_eval(folders.group(1)) if p] if folders else []
    except (OSError, subprocess.TimeoutExpired, ValueError, SyntaxError, LookupError, TypeError):
        return None
    root = next((folder for folder in roots if _is_code_of_hermes(folder)), None)
    return InstalledPython(python, root) if root and python.is_file() else None


def hermes_python(explicit: Optional[str], inside_hermes: bool = False) -> Tuple[Optional[HermesPython], str]:
    """The Python interpreter Hermes runs on: (python, how it was found) or (None, why not)."""
    if inside_hermes and not explicit:
        import sys
        here = "the Python this Hermes runs on"
        try:
            import hermes_constants
            root = Path(hermes_constants.__file__).resolve().parent
        except Exception:  # noqa: BLE001 - can_import_hermes will say it
            return Path(sys.executable), here
        if _is_code_of_hermes(root) and (root / "persistence_assembly.py").is_file():
            return InstalledPython(Path(sys.executable), root), here
        return Path(sys.executable), here
    if explicit:
        path = Path(explicit).expanduser()
        return (path, "given with --hermes-python") if path.exists() else (None, f"{path} does not exist")
    found = launcher()
    if not found:
        return None, "no `hermes` command on PATH; pass --hermes-python"
    try:
        with open(found, "rb") as handle:
            first = handle.readline().decode("utf-8", "replace").strip()
    except OSError:
        return None, f"cannot read {found}; pass --hermes-python"
    words = first[2:].split() if first.startswith("#!") else []
    if words and words[0].endswith("/env") and len(words) > 1:
        words = [shutil.which(words[1]) or "", words[1]]
        if not words[0]:
            return None, f"cannot resolve `{words[1]}`"
    if words and Path(words[0]).name.lower().startswith(("python", "pypy")):
        return Path(words[0]), f"from the first line of {found}"
    installed = _ask_launcher(found)
    if installed:
        return installed, f"asked {found}"
    return None, f"{found} did not say which Python it runs on; pass --hermes-python"


def can_import_hermes(python: HermesPython, hermes_home: Path) -> Tuple[bool, str]:
    """Whether *python* can import the two Hermes modules the importer needs."""
    env = dict(os.environ, HERMES_HOME=str(hermes_home))
    try:
        proc = subprocess.run(
            command(python, "probe"),
            capture_output=True, text=True, timeout=60, env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"could not run {python} ({type(exc).__name__})"
    if proc.returncode != 0:
        return False, f"{python} cannot import hermes_state / hermes_constants"
    return True, f"{python} imports hermes_state and hermes_constants"


def make_store(python: HermesPython, hermes_home: Path, db: Path) -> bool:
    """Have Hermes make its own empty session store at *db*, as it does the first time it is used."""
    env = dict(os.environ, HERMES_HOME=str(hermes_home))
    try:
        proc = subprocess.run(command(python, "make-store", str(db)), capture_output=True, timeout=120, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0 and db.is_file()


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


# A process that could hold a SQLite store: Hermes itself, a Python or Node program, a SQLite tool.
_PLAUSIBLE_HOLDER = re.compile(r"^(python|node|sqlite|hermes)", re.IGNORECASE)


def open_file_holders(db_path: Path) -> Optional[Tuple[List[Tuple[int, str, str]], List[str]]]:
    """Who has this store (or its -wal/-shm) open, by reading each process's open files.

    Returns (holders, unclear): holders as (pid, program name, file name); unclear lists the
    names of this user's processes that could hold a store but could not be inspected.
    None when psutil is missing (then the caller falls back to the process list).
    Only program names are kept, never command lines: a command line can carry a prompt.
    Processes of other accounts are skipped: they cannot open a store in this home.
    """
    try:
        import psutil
    except Exception:  # noqa: BLE001
        return None
    targets = set()
    for suffix in ("", "-wal", "-shm"):
        targets.add(os.path.realpath(str(db_path) + suffix))
    me, uid = os.getpid(), os.getuid()
    holders: List[Tuple[int, str, str]] = []
    unclear: List[str] = []
    for proc in psutil.process_iter(["pid", "uids", "name"]):
        if proc.pid == me:
            continue
        uids = proc.info.get("uids")
        if uids is not None and uid not in (uids.real, uids.effective):
            continue
        name = proc.info.get("name") or "unknown program"
        try:
            for opened in proc.open_files():
                if os.path.realpath(opened.path) in targets:
                    holders.append((proc.pid, name, Path(opened.path).name))
                    break
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        except psutil.AccessDenied:
            if _PLAUSIBLE_HOLDER.search(name) or PROCESS_PATTERN.search(name):
                unclear.append(name)
    return holders, unclear
