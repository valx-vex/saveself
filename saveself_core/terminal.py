"""`saveself tui`: the same door as the page, in a terminal. Where are they now, where do they go, and go.

It works on the page's own desk, so it does what the page does and runs the same commands; it only draws and listens.
Arrows and Enter in a terminal; plain numbered questions anywhere else (a pipe, a very old terminal, Windows).
"""
from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import sys
import textwrap
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, List, Optional, Sequence, Tuple

from .page import Desk, Refused, gestures
from .page.library import CLOSE, OPEN

FROM = {"chatgpt": "its export", "claude-ai": "its export", "claude-code": "on this computer", "codex": "on this computer",
        "gemini-cli": "on this computer", "hermes": "on this computer"}
TO = {"stay": ("Here, to read them", "your own folder"), "hermes": ("Hermes", "go on talking"),
      "claude-code": ("Claude Code", "go on in the terminal"), "files": ("Plain files", "forever")}
AWAY = "not on this computer"
# Where exactly, before anything is touched: the words of the page.
GOES = {"stay": "", "hermes": ", after a dated backup. One command goes back.",
        "claude-code": ", as new files. Nothing of yours there is changed.", "files": ""}
BY_FILE = ("chatgpt", "claude-ai")
HOW = {"chatgpt": "In ChatGPT: your profile, Settings, Data controls, Export data. The link can take up to 7 days to come. "
                  "Then it works for 24 hours, so check every day.",
       "claude-ai": "In Claude, on the web or in the desktop app, not on a phone: Settings, Privacy, Export data. The link "
                    "comes by email, lasts 24 hours, and may work only once."}
DOOR = ("  ╱│", " ╱ │", " │ │", " │•│", " │ │", " ╲ │", "──╲│")  # the leaf; then the light, warmer as it goes down
LIGHT = ("255;217;163", "255;212;154", "255;207;145", "255;201;136", "255;196;126", "255;190;117", "255;184;107")
SPILL = "110;84;56"
LOUD = {"WARN", "NOTE", "STOP", "PROBLEM", "CANNOT CHECK"}


class Leave(Exception):
    """The person closed the door: Escape, q, Control-C or the end of the input."""


class Screen:
    """What is written and what is typed. *fancy* is a terminal that moves its cursor and reads one key at a time."""

    COLOURS = {"ghost": "38;2;231;235;242", "muted": "38;2;154;162;181", "phosphor": "38;2;122;215;255",
               "amber": "38;2;255;184;107", "bold": "1"}

    def __init__(self, stdin=None, stdout=None, env=None):
        self.stdin, self.stdout = stdin or sys.stdin, stdout or sys.stdout
        env = os.environ if env is None else env
        terminal = self.stdin.isatty() and self.stdout.isatty() and env.get("TERM", "") not in ("", "dumb")
        try:
            import termios  # noqa: F401 - not on Windows
        except ImportError:
            terminal = False
        self.fancy = terminal
        self.colour = terminal and "NO_COLOR" not in env

    def paint(self, text: str, *names: str) -> str:
        """*text* in one of the house's colours, or in a colour given as red;green;blue."""
        if not self.colour or not text:
            return text
        return f"\x1b[{';'.join(self.COLOURS.get(n) or '38;2;' + n for n in names)}m{text}\x1b[0m"

    @property
    def width(self) -> int:
        return max(40, min(shutil.get_terminal_size((80, 24)).columns, 84))

    def say(self, text: str = "", *names: str) -> None:
        self.stdout.write((self.paint(text, *names) if names else text) + "\n")
        self.stdout.flush()

    def tell(self, text: str, *names: str) -> None:
        """A sentence, folded to the window."""
        for line in textwrap.wrap(text, self.width - 4) or [""]:
            self.say("  " + self.paint(line, *(names or ("muted",))))

    def ask(self, question: str, hint: str = "") -> str:
        self.say()
        self.say("  " + self.paint(question, "bold", "ghost"))
        if hint:
            self.tell(hint)
        self.stdout.write("  " + self.paint("› ", "amber"))
        self.stdout.flush()
        try:
            line = self.stdin.readline()
        except KeyboardInterrupt:
            raise Leave from None
        if not line:
            raise Leave
        return line.strip()

    @contextmanager
    def listening(self) -> Iterator[None]:
        """Key by key, and nothing typed is echoed, from before a menu is drawn until it is answered."""
        import termios
        import tty

        fd = self.stdin.fileno()
        before = termios.tcgetattr(fd)
        tty.setcbreak(fd)
        self.stdout.write("\x1b[?25l")
        try:
            yield
        finally:
            self.stdout.write("\x1b[?25h")
            self.stdout.flush()
            termios.tcsetattr(fd, termios.TCSADRAIN, before)

    def key(self) -> str:
        """One key: up, down, enter, leave, or the character itself."""
        import select

        fd = self.stdin.fileno()
        try:
            typed = os.read(fd, 1)
            if typed == b"\x1b":  # an arrow is three bytes; Escape alone is one
                while len(typed) < 3 and select.select([fd], [], [], 0.05)[0]:
                    typed += os.read(fd, 1)
        except KeyboardInterrupt:
            return "leave"
        return {b"\x1b[A": "up", b"\x1bOA": "up", b"k": "up", b"\x1b[B": "down", b"\x1bOB": "down", b"j": "down", b"\t": "down",
                b"\r": "enter", b"\n": "enter", b" ": "enter", b"\x1b": "leave", b"q": "leave", b"\x03": "leave",
                b"\x04": "leave", b"": "leave"}.get(typed, typed.decode("utf-8", "ignore"))

    def choose(self, label: str, question: str, options: Sequence[Tuple[str, str, bool]]) -> int:
        """The place of the chosen option among *options*: (name, a word about it, can it be chosen)."""
        self.say()
        self.say("  " + self.paint(" ".join(label.upper()), "phosphor"))
        self.say("  " + self.paint(question, "bold", "ghost"))
        self.say()
        can = [i for i, (_name, _about, ready) in enumerate(options) if ready]
        if not can:
            raise Leave
        if not self.fancy:
            return self._numbers(options, can)
        chosen = self._arrows(options, can)
        # The question folds into its answer: the window keeps the journey, not the menus.
        self.stdout.write(f"\x1b[{len(options) + 6}A\x1b[J")
        self.say("  " + self.paint(label.ljust(6), "phosphor") + self.paint(options[chosen][0], "bold", "ghost"))
        return chosen

    def _row(self, i: int, option: Tuple[str, str, bool], on: bool) -> str:
        name, about, ready = option
        room = self.width - 10 - len(name)
        text = f"{name}{about.rjust(room) if room > len(about) + 1 else '  ' + about}"
        if on:
            return "  " + self.paint("● ", "amber") + self.paint(text, "bold", "phosphor")
        return "  " + self.paint("  " if self.fancy else f"{i + 1} ", "muted") + self.paint(text, "ghost" if ready else "muted")

    def _arrows(self, options, can: List[int]) -> int:
        at, first = can[0], True
        with self.listening():
            while True:
                if not first:
                    self.stdout.write(f"\x1b[{len(options) + 2}A")
                first = False
                for i, option in enumerate(options):
                    self.stdout.write("\x1b[2K" + self._row(i, option, i == at) + "\n")
                self.stdout.write("\x1b[2K\n\x1b[2K  " + self.paint("↑ ↓ to move, Enter to choose, q to leave", "muted") + "\n")
                self.stdout.flush()
                key = self.key()
                if key == "leave":
                    raise Leave
                if key == "enter":
                    return at
                if key in ("up", "down"):
                    at = can[(can.index(at) + (1 if key == "down" else -1)) % len(can)]
                elif key.isdigit() and int(key) - 1 in can:
                    at = int(key) - 1

    def _numbers(self, options, can: List[int]) -> int:
        for i, option in enumerate(options):
            self.say(self._row(i, option, False))
        while True:
            answer = self.ask("Which one? Type its number.")
            if answer.lower() in ("q", "quit", "exit"):
                raise Leave
            if answer.isascii() and answer.isdigit() and int(answer) - 1 in can:
                return int(answer) - 1
            self.tell("One of these numbers: " + ", ".join(str(i + 1) for i in can) + ". Or q to leave.", "amber")


def _plain(text: str) -> str:
    """A person's words on a terminal: nothing in them can move the cursor or change its colours."""
    return "".join(ch if unicodedata.category(ch)[0] != "C" else " " for ch in text)


def _day(at: Optional[str]) -> str:
    return at[:10] if at else ""


def _dropped(text: str) -> Path:
    """A path as a terminal writes it when a file is dropped on it: quoted, or with its spaces escaped."""
    try:
        words = shlex.split(text)
    except ValueError:
        words = [text]
    if _there(Path(text.strip("'\"")).expanduser()):
        return Path(text.strip("'\"")).expanduser()
    return Path(words[0] if len(words) == 1 else text).expanduser()


def _there(path: Path) -> bool:
    """Is there something at *path*? A pasted sentence is too long to be a name, and before Python 3.12 that raises."""
    try:
        return path.exists()
    except OSError:
        return False


class Terminal:
    def __init__(self, desk: Desk, screen: Screen):
        self.desk, self.screen = desk, screen

    def welcome(self) -> None:
        s = self.screen
        beside = {1: (("VALXOS", "bold", "ghost"), (" / ", "phosphor"), ("SAVESELF", "bold", "ghost"), ("  beta", "amber")),
                  2: (("The door opens ", "ghost"), ("both ways.", "phosphor")),
                  4: (("SAVESELF sends nothing anywhere.", "muted"),)}
        s.say()
        for i, leaf in enumerate(DOOR):
            last = i == len(DOOR) - 1
            s.say("  " + s.paint(leaf, "phosphor") + s.paint("██████", LIGHT[i]) + s.paint("│" + ("──" if last else "  "), "phosphor")
                  + "   " + "".join(s.paint(text, *tone) for text, *tone in beside.get(i, ())))
        s.say("  " + "    " + s.paint("▀▀▀▀▀▀▀▀", SPILL))
        s.say()

    def source(self, here: Sequence[str], can: dict) -> str:
        ready = [kind in (can["read"] if kind in BY_FILE else here) for kind in FROM]
        kinds = list(FROM)
        return kinds[self.screen.choose("From", "Where are they now?", [
            (gestures.NAMES[k], FROM[k] if ok else AWAY, ok) for k, ok in zip(kinds, ready)])]

    def goal(self, source: str, can: dict) -> str:
        kinds = [k for k in TO if k != source]
        return kinds[self.screen.choose("To", "Where do they go?", [
            (TO[k][0], TO[k][1] if k == "stay" or k in can["to"] else AWAY, k == "stay" or k in can["to"]) for k in kinds])]

    def export(self, source: str) -> str:
        """The key of the export to read, dropped on the window or found in the Downloads."""
        s, name = self.screen, gestures.NAMES[source]
        while True:
            answer = s.ask(f"Drop the {name} export on this window, then press Enter.",
                           "The .zip, or the folder if your computer opened it by itself. It is only read. Or just press Enter, and I will look in your Downloads. "
                           "Type ? if you don’t have one yet.")
            if answer.lower() in ("q", "quit", "exit"):
                raise Leave
            if answer == "?":
                s.say()
                s.tell(HOW[source])
                s.tell("Until it comes, leave the old conversation as it is, and open a new one for anything new.")
                continue
            if answer:
                path = _dropped(answer)
                kind = gestures.what_is(path) if _there(path) else None
                if kind == source:
                    return self.desk._offer(path, kind, gestures.weight(path))["key"]
                if kind:
                    s.tell(f"That one comes from {gestures.NAMES[kind]}, not from {name}.", "amber")
                else:
                    s.tell("There is no file there." if not _there(path) else
                           "That file is not an export this program knows. It should be the .zip the site sent, or the folder your computer made of it.", "amber")
                continue
            try:
                found = [f for f in self.desk.look()["found"] if f["kind"] == source]
            except Refused as no:
                s.tell(no.text.replace("Drop the file on the page instead", "Drop the file on this window instead"), "amber")
                continue
            if not found:
                s.tell(f"There is no {name} export in your Downloads.", "amber")
            elif len(found) == 1:
                s.tell(f"Found it: {_plain(found[0]['name'])}", "phosphor")
                return found[0]["key"]
            else:
                rows = [(_plain(f["name"])[:44], time.strftime("%Y-%m-%d %H:%M", time.localtime(f["at"])), True) for f in found[:9]]
                return found[s.choose("Found", "Which one?", rows)]["key"]

    def follow(self, state: dict, title: str) -> dict:
        """Wait for a job. Its last line is shown while it runs, its warnings when it ends."""
        s, job, turn = self.screen, self.desk.jobs[state["id"]], 0
        s.say()
        s.say("  " + s.paint(title, "bold", "ghost"))
        while job.code is None:
            if s.fancy:
                last = _plain(job.lines[-1]["text"])[:s.width - 8] if job.lines else ""
                s.stdout.write("\r\x1b[2K  " + s.paint("▖▘▝▗"[turn % 4], "amber") + " " + s.paint(last, "muted"))
                s.stdout.flush()
            turn += 1
            time.sleep(0.12)
        if s.fancy:
            s.stdout.write("\r\x1b[2K")
        return job.state()

    def told(self, done: dict, everything: bool = False) -> None:
        for line in done["lines"]:
            if line["kind"] in LOUD:
                self.screen.tell(_plain(line["text"]), "amber")
            elif line["kind"] == "" and re.match(r"\s*(hermes|cd|claude) ", line["text"]):
                self.screen.say("    " + self.screen.paint(_plain(line["text"]).strip(), "phosphor"))
            elif everything:
                self.screen.tell(_plain(line["text"]))

    def they_are_here(self, source: str, called: str) -> None:
        s = self.screen
        read = next((t for t in self.desk.library.totals() if t["source"] == source), None)
        s.say()
        s.say("  " + s.paint("They’re here.", "bold", "phosphor"))
        if read:
            days = " to ".join(dict.fromkeys(d for d in (_day(read["first"]), _day(read["last"])) if d))
            s.tell(f"{read['conversations']} conversations with {called or gestures.NAMES[source]}" + (f", {days}." if days else "."), "ghost")

    def remember(self) -> None:
        """One sentence, until there is none: the moment a person knows it worked."""
        s = self.screen
        while True:
            wanted = s.ask("Look for one sentence you remember", "Or just press Enter to go on.")
            if not wanted:
                return
            found = self.desk.library.search(wanted[:300], take=3)
            if not found:
                s.tell("Not those words. Try two or three you are sure of.", "amber")
            for one in found:
                s.say()
                s.say("  " + s.paint(_plain(one["title"] or "Untitled")[:s.width - 16], "bold", "ghost") + "  " + s.paint(_day(one["at"]), "muted"))
                s.tell(_plain(one["excerpt"].replace(OPEN, "«").replace(CLOSE, "»")), "ghost")

    def run(self) -> int:
        s, desk = self.screen, self.desk
        self.welcome()
        start = desk.start()
        source = self.source(start["here"], start["can"])
        to = self.goal(source, start["can"])
        s.tell(f"In {start['goes'][to]}{GOES[to]}")
        key = self.export(source) if source in BY_FILE else ""
        known = start["called"].get(source, "")
        called = s.ask("What did you call them?", f"You said {_plain(known)}. Press Enter to keep it." if known else
                       "If they had a name, it will be on every page. If not, just press Enter.") or known
        name = gestures.NAMES[source]
        desk.name(source, called)

        done = self.follow(desk.read(key) if key else desk.read_here(source), f"Reading {name}. What you had is only read.")
        self.told(done)
        if source not in {t["source"] for t in desk.library.totals()}:
            s.tell("Nothing could be read, so nothing was taken anywhere. What you had has not moved.", "amber")
            self.told(done, everything=True)
            return done["code"] or 1
        self.they_are_here(source, called)
        self.remember()

        code = done["code"]
        if to != "stay":
            done = self.follow(desk.go(to, source), f"Taking them to {TO[to][0]}.")
            code = done["code"]
            self.told(done, everything=code != 0)
            if code == 0:
                s.say()
                s.say("  " + s.paint("They’re through.", "bold", "phosphor"))
                if to == "files" and s.ask("Open the pages now?", "Enter for yes, n for no.").lower() not in ("n", "no", "q"):
                    desk.open_files(source)
            else:
                s.tell("They did not go through. They are still in your folder, whole, and nothing there was changed.", "amber")
        s.say()
        s.tell(f"SAVESELF keeps them for you in {start['folder']}. Type saveself to open the page and read them.")
        if to == "files" and code == 0:
            s.tell(f"The pages are in {start['goes']['files']}, and they open without SAVESELF. Leave whenever you like.")
        else:
            s.tell("Their words and yours are there, whole, in a form your computer cannot open by itself. For pages that open without SAVESELF, take the plain files, today or another day.")
        s.say()
        return code


def run(root: Path, home: Path) -> int:
    screen = Screen()
    desk = Desk(root, home)
    try:
        return Terminal(desk, screen).run()
    except Leave:
        screen.say()
        screen.tell("Nothing was changed. The door stays open." if not any(desk.jobs) else "What was read is in your folder. The door stays open.")
        return 0
    except KeyboardInterrupt:
        screen.say()
        return 130
    except Refused as no:
        screen.tell(no.text, "amber")
        return 2
    finally:
        desk.library.close()


def cmd_tui(args: argparse.Namespace) -> int:
    home = Path.home()
    return run(Path(args.folder).expanduser() if args.folder else home / "SAVESELF", home)
