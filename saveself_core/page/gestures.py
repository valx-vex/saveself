"""What the page can do, and with which command. The page never does the work itself: it runs the same commands a person
can type, and shows the lines they print. So there is one way to read an export, not two."""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import threading
import uuid
import zipfile
from pathlib import Path
from typing import Dict, List, Optional

from ..hermes import launcher
from ..leave import claude_code

_PARTS = re.compile(r"(^|/)conversations(-\d+)?\.json$")
_LINE = re.compile(r"^\[([A-Z]+)\] (.*)$")
_PACKAGE_ROOT = Path(__file__).resolve().parents[2]
NAMES = {"chatgpt": "ChatGPT", "claude-ai": "Claude", "claude-code": "Claude Code", "codex": "Codex",
         "gemini-cli": "Gemini CLI", "gemini": "Gemini", "hermes": "Hermes"}


def _subcommands() -> Dict[str, argparse.ArgumentParser]:
    from ..cli import build_parser

    for action in build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _choices(command: str, option: str) -> List[str]:
    parser = _subcommands().get(command)
    for action in parser._actions if parser else ():
        if option in action.option_strings:
            return list(action.choices or [])
    return []


def can() -> dict:
    """What this version knows how to read, and where it can take a conversation. The page offers nothing else."""
    leave, there = _choices("leave", "--to"), {"hermes": bool(launcher()), "claude-code": claude_code()}
    return {"read": _choices("convert", "--from") + (["hermes"] if "transcripts" in leave else []),
            "to": [to for to in ["hermes", *leave] if to != "transcripts" and there.get(to, True)]}


def what_is(path: Path) -> Optional[str]:
    """Which site made this export: read from its shape, never from its name. None when it is not one we know."""
    def shape(stream) -> Optional[str]:
        head = stream.read(1 << 20)
        if b'"mapping"' in head:
            return "chatgpt"
        return "claude-ai" if b'"chat_messages"' in head else None

    try:
        if path.is_dir():
            for f in sorted(path.iterdir()):
                if _PARTS.search(f.name):
                    with open(f, "rb") as stream:
                        return shape(stream)
        elif zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                for name in sorted(n for n in z.namelist() if _PARTS.search(n)):
                    with z.open(name) as stream:
                        return shape(stream)
        elif _PARTS.search(path.name):
            with open(path, "rb") as stream:
                return shape(stream)
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        return None
    return None


def look_in(folder: Path, most: int = 400) -> List[dict]:
    """The exports waiting in a folder, newest first. Only the shape of each one is looked at. An export can be the zip,
    or the folder a computer made of it: Safari, as it comes, opens a zip by itself and throws the zip away."""
    try:
        here = sorted((f for f in folder.iterdir() if f.exists() and  # a link that leads nowhere is not there
                       (f.suffix.lower() == ".zip" or _PARTS.search(f.name) or (f.is_dir() and not f.name.startswith(".")))),
                      key=lambda f: f.stat().st_mtime, reverse=True)[:most]
    except OSError:
        raise PermissionError(str(folder)) from None
    found = []
    for f in here:
        kind = what_is(f)
        if kind:
            found.append({"path": str(f), "name": f.name, "kind": kind, "bytes": weight(f), "at": f.stat().st_mtime})
    return found


def weight(path: Path) -> int:
    """The bytes of an export: the zip, or the files of its folder."""
    return sum(f.stat().st_size for f in path.iterdir() if f.is_file()) if path.is_dir() else path.stat().st_size


def is_a_part(name: str) -> bool:
    """Whether this is the name of a file of conversations, and nothing but a name."""
    return Path(name).name == name and bool(_PARTS.fullmatch(name))


class Job:
    """One command, running. Its lines are kept as they come."""

    def __init__(self, argv: List[str], after=None):
        self.id = uuid.uuid4().hex
        self.lines: List[dict] = []
        self.code: Optional[int] = None
        self._after = after
        self._process = subprocess.Popen(
            [sys.executable, "-m", "saveself_core", *argv], cwd=_PACKAGE_ROOT, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        threading.Thread(target=self._follow, daemon=True).start()

    def _follow(self) -> None:
        for line in self._process.stdout:
            line = line.rstrip("\n")
            m = _LINE.match(line)
            if line.strip():
                self.lines.append({"kind": m[1], "text": m[2]} if m else {"kind": "", "text": line})
        code = self._process.wait()
        if self._after:
            try:
                self._after(code)
            except Exception as error:  # the command did its work; only what follows it failed
                self.lines.append({"kind": "WARN", "text": f"the list could not be made ready ({type(error).__name__})"})
        self.code = code

    def state(self) -> dict:
        return {"id": self.id, "done": self.code is not None, "code": self.code, "lines": self.lines[-200:]}

    def wait(self) -> None:
        self._process.wait()


class Work:
    """Something this program does itself, with no command to run. Looks like a Job from the page."""

    def __init__(self, do, end: str):
        self.id = uuid.uuid4().hex
        self.lines: List[dict] = []
        self.code: Optional[int] = None

        def run():
            try:
                do()
                self.lines.append({"kind": "DONE", "text": end})
                self.code = 0
            except Exception as error:  # its name only: its text may hold a piece of a chat
                self.lines.append({"kind": "STOP", "text": f"it could not be read ({type(error).__name__})"})
                self.code = 2

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()

    state = Job.state

    def wait(self) -> None:
        self._thread.join()
