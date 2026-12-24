import sqlite3
import sys
from pathlib import Path

import pytest

from saveself_core import cli, hermes

FAKE = Path(__file__).resolve().parent / "fake_importer.py"


@pytest.fixture(autouse=True)
def no_house_of_ours(monkeypatch):
    """Whoever runs these tests may have moved their own Hermes or Claude Code: no test may look there."""
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)


@pytest.fixture
def house(tmp_path, monkeypatch):
    """A throwaway Hermes home with a small live store, and a Claude Code source with two transcripts."""
    home = tmp_path / "hermes-home"
    home.mkdir()
    live = home / "state.db"
    conn = sqlite3.connect(live)
    conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT)")
    conn.execute("INSERT INTO sessions VALUES ('native_1', 'a native session')")
    conn.commit()
    conn.close()
    source = tmp_path / "claude-projects" / "-tmp-project"
    source.mkdir(parents=True)
    for name in ("aaaa1111", "bbbb2222"):
        (source / f"{name}.jsonl").write_text('{"type": "user"}\n')
    monkeypatch.setattr(cli, "IMPORTER", FAKE)
    monkeypatch.setattr(hermes, "hermes_python", lambda explicit, inside_hermes=False: (Path(sys.executable), "test"))
    monkeypatch.setattr(hermes, "can_import_hermes", lambda python, home: (True, "test python"))
    monkeypatch.setattr(hermes, "running_hermes", lambda: [])
    monkeypatch.setattr(hermes, "open_file_holders", lambda path: ([], []))  # nobody holds the store
    monkeypatch.setattr(hermes, "active_hermes_home", lambda: home)
    return {"home": home, "live": live, "source": source.parent}


def sessions(path):
    conn = sqlite3.connect(path)
    try:
        return sorted(r[0] for r in conn.execute("SELECT id FROM sessions"))
    finally:
        conn.close()
