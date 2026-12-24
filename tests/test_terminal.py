"""The door in a terminal: the same desk as the page, asked with arrows or with numbers.
Everything here is synthetic."""
import io
import os
import sys
import time

import pytest

from saveself_core import cli, terminal
from saveself_core.page import Desk

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import make_exports  # noqa: E402


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    make_exports.main(tmp_path / "exports")
    os.replace(tmp_path / "exports" / "chatgpt.zip", home / "Downloads" / "my export (1).zip")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    return home


def walk(home, *typed):
    """A person who types, in a terminal that has no arrows. Returns (exit code, what was shown)."""
    out = io.StringIO()
    screen = terminal.Screen(io.StringIO("".join(f"{line}\n" for line in typed)), out, {"TERM": "dumb"})
    desk = Desk(home / "SAVESELF", home)
    try:
        return terminal.Terminal(desk, screen).run(), out.getvalue()
    except terminal.Leave:
        return None, out.getvalue()
    finally:
        desk.library.close()


def test_from_the_downloads_to_a_folder_of_their_own(home):
    code, shown = walk(home, "1", "1", "", "Wren", "print fence", "nothing like it", "")
    assert code == 0
    assert "Found it: my export (1).zip" in shown
    assert "They’re here." in shown and "3 conversations with Wren, 2025-05-25 to 2025-05-27." in shown
    assert "«print('fence»" in shown and "Not those words." in shown
    assert "\x1b" not in shown and "~/SAVESELF" in shown
    assert len(list((home / "SAVESELF" / "chatgpt" / "-chatgpt").glob("*.jsonl"))) == 3


def test_all_the_way_to_plain_files_with_the_name_they_had(home):
    code, shown = walk(home, "1", "4", "", "Wren", "", "n")
    assert code == 0 and "They’re through." in shown
    pages = list((home / "SAVESELF" / "files" / "chatgpt" / "pages").glob("*.html"))
    assert len(pages) == 3 and any("<span>Wren</span>" in p.read_text(encoding="utf-8") for p in pages)


def test_a_dropped_file_with_spaces_and_a_wrong_one(home, tmp_path):
    there = str(home / "Downloads" / "my export (1).zip")
    escaped = there.replace(" ", "\\ ").replace("(", "\\(").replace(")", "\\)")
    code, shown = walk(home, "1", "1", str(tmp_path / "exports" / "claude-ai.zip"), "/nowhere.zip", "?", escaped + " ", "", "")
    assert code == 0
    assert "That one comes from Claude, not from ChatGPT." in shown and "There is no file there." in shown
    assert "Export data" in shown and "They’re here." in shown
    for way in (there, f"'{there}'", escaped):
        assert terminal._dropped(way) == home / "Downloads" / "my export (1).zip"


def test_it_says_exactly_where_they_will_go_before_anything_is_touched(home, monkeypatch):
    monkeypatch.setattr(terminal.gestures, "can", lambda: {"read": ["chatgpt"], "to": ["hermes", "claude-code", "files"]})
    for number, said in (("2", "In ~/.hermes/state.db, after a dated backup. One command goes back."),
                         ("3", "In ~/.claude/projects, as new files. Nothing of yours there is changed."),
                         ("4", "In ~/SAVESELF/files")):
        code, shown = walk(home, "1", number, "q")
        assert code is None and said in " ".join(shown.split())
    assert not (home / "SAVESELF").exists() and not (home / ".hermes").exists()


def test_a_place_that_is_not_there_cannot_be_chosen(home):
    code, shown = walk(home, "6", "nine", "q")
    assert code is None and shown.count("One of these numbers: 1, 2.") == 2
    assert not (home / "SAVESELF").exists()


def test_the_end_of_the_input_is_a_way_out(home, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert cli.main(["tui"]) == 0
    assert "Nothing was changed. The door stays open." in capsys.readouterr().out


def test_their_words_cannot_drive_the_terminal():
    assert terminal._plain("a\x1b[2Jb\x07c‮d\nžltý 🏮 鍵") == "a [2Jb c d žltý 🏮 鍵"


def test_with_the_arrows(home):
    pty = pytest.importorskip("pty")
    import select

    child, fd = pty.fork()
    if child == 0:
        os.environ.update(TERM="xterm-256color", PYTHONPATH=os.getcwd())
        os.execv(sys.executable, [sys.executable, "-m", "saveself_core", "tui"])
    seen = b""

    def until(wanted, seconds=20):
        nonlocal seen
        end, start = time.time() + seconds, len(seen)
        while wanted not in seen[start:] and time.time() < end:
            if select.select([fd], [], [], 0.1)[0]:
                try:
                    seen += os.read(fd, 65536)
                except OSError:
                    break
        assert wanted in seen[start:], seen[start:][-600:]

    try:
        until(b"q to leave")
        os.write(fd, b"\x1b[B")  # down to Claude, then down again: the ones that are not here are stepped over
        until(b"q to leave")
        os.write(fd, b"\x1b[B")
        until(b"q to leave")
        os.write(fd, b"\r")
        until("Where do they go?".encode())
        until(b"q to leave")
        os.write(fd, b"\r")
        until(b"Drop the ChatGPT export")
        os.write(fd, b"\n")
        until(b"What did you call them?")
        os.write(fd, b"\n")
        until("They’re here.".encode())
        os.write(fd, b"\x04")
        until(b"The door stays open.")
    finally:
        os.close(fd)
        assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) in (0, -1)


def test_a_long_sentence_where_a_file_was_expected_is_not_a_crash(home):
    """Before Python 3.12, asking whether a name that long exists raises instead of answering no."""
    code, shown = walk(home, "1", "1", "I remember we talked about the lantern " * 12, "q")
    assert code is None and "There is no file there." in shown


def test_a_folder_the_computer_made_of_the_zip(home):
    import zipfile

    folder = home / "Desktop" / "ChatGPT data export"
    with zipfile.ZipFile(home / "Downloads" / "my export (1).zip") as z:
        z.extractall(folder)
    code, shown = walk(home, "1", "1", str(folder).replace(" ", "\\ "), "", "")
    assert code == 0 and "They’re here." in shown
