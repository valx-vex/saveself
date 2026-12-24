"""Finding the Hermes a person really has: a pip one, or the one its installer lays out."""
import json
import os
import sys
from pathlib import Path

import pytest

from saveself_core import cli, hermes


def _script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """A Hermes as its installer lays it out: code in a folder, an interpreter that does not know it, a shell launcher."""
    code = tmp_path / "hermes-agent"
    code.mkdir()
    (code / "hermes_bootstrap.py").write_text("")
    (code / "hermes_constants.py").write_text("")
    (code / "persistence_assembly.py").write_text(
        "import contextlib\n"
        "def profile_scope(home): return home\n"
        "@contextlib.contextmanager\n"
        "def open_persistence(scope, eager):\n"
        "    (scope / 'state.db').write_bytes(b'')\n"
        "    yield\n")
    (code / "hermes_state.py").write_text("")
    said = json.dumps([sys.executable, "-I", "-c", "…"])
    _script(tmp_path / "home" / ".local" / "bin" / "hermes", f"""#!/bin/sh
case "$1" in
  --print-runtime-command) echo '{said}' ;;
  --run-module) printf "sys.path = [\\n    '{tmp_path}/other',\\n    '{code}',\\n]\\nUSER_BASE: 'x'\\n" ;;
esac
""")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")  # the Terminal was not opened again
    return code


def test_the_launcher_of_an_installed_hermes_says_which_python(installed):
    python, how = hermes.hermes_python(None)
    assert python == hermes.InstalledPython(Path(sys.executable), installed)
    assert how.startswith("asked ")
    assert hermes.can_import_hermes(python, installed.parent) == (True, f"{sys.executable} imports hermes_state and hermes_constants")
    assert not hermes.can_import_hermes(Path(sys.executable), installed.parent)[0]


def test_a_script_run_there_gets_its_own_arguments(installed, tmp_path):
    import subprocess

    script = _script(tmp_path / "say.py", "import sys, hermes_state\nprint(sys.argv[1:], __name__)\n")
    python, _how = hermes.hermes_python(None)
    out = subprocess.run(hermes.command(python, str(script), "-c", "a b"), capture_output=True, text=True).stdout
    assert out == "['-c', 'a b'] __main__\n"


def test_a_launcher_that_says_nothing_is_not_taken_for_a_python(tmp_path, monkeypatch):
    _script(tmp_path / "bin" / "hermes", "#!/bin/sh\nexit 0\n")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    python, why = hermes.hermes_python(None)
    assert python is None and "--hermes-python" in why


def test_a_pip_hermes_is_found_as_before(tmp_path, monkeypatch):
    _script(tmp_path / "bin" / "hermes", f"#!{sys.executable}\n")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    assert hermes.hermes_python(None)[0] == Path(sys.executable)


def test_a_hermes_never_used_makes_its_own_store(house, capsys, monkeypatch):
    house["live"].unlink()
    made = []

    def make(python, home, db):
        import sqlite3
        made.append(db)
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT)")
        conn.commit()
        conn.close()
        return True

    monkeypatch.setattr(hermes, "make_store", make)
    assert cli.main(["doctor", "--source", str(house["source"])]) == 0
    assert cli.main(["import", "--source", str(house["source"]), "--dry-run"]) == 0
    assert not made and not house["live"].exists()
    assert cli.main(["import", "--source", str(house["source"])]) == 0
    assert made == [Path(os.path.realpath(house["live"]))]
    assert "it made its own empty session store" in capsys.readouterr().out


def test_a_wrong_path_is_never_taken_for_a_new_hermes(house, tmp_path, monkeypatch):
    monkeypatch.setattr(hermes, "make_store", lambda *_: pytest.fail("a store was made"))
    assert cli.main(["import", "--source", str(house["source"]), "--state-db", str(tmp_path / "typo.db")]) == 2
    house["live"].unlink()
    assert cli.main(["import", "--source", str(house["source"]), "--profile", "typo"]) == 2


def test_make_store_goes_through_hermes(installed, tmp_path):
    python, _how = hermes.hermes_python(None)
    home = tmp_path / "hermes-home"
    home.mkdir()
    assert hermes.make_store(python, home, home / "state.db")


def test_a_conversation_keeps_the_title_its_person_knows(tmp_path, monkeypatch):
    import importlib.util
    import types

    from saveself_core.folder import SIDE_DIR
    from saveself_core.transcripts import INDEX

    monkeypatch.setitem(sys.modules, "hermes_constants", types.SimpleNamespace(get_hermes_home=lambda: tmp_path))
    monkeypatch.setitem(sys.modules, "hermes_state", types.SimpleNamespace(SessionDB=object))
    spec = importlib.util.spec_from_file_location("engine_for_titles", cli.IMPORTER)
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    assert engine.titles_of(tmp_path) == {}
    # the id says which transcript it comes from, always the same way: Hermes forgets everything else we wrote
    from datetime import datetime, timezone
    day = datetime(2025, 5, 25, 8, 0, tzinfo=timezone.utc)
    one, again, other = (engine.generate_hermes_session_id(day, p) for p in ("/a/x.jsonl", "/a/x.jsonl", "/b/x.jsonl"))
    assert one == again != other
    from saveself_core.from_hermes import OUR_ID
    assert OUR_ID.fullmatch(one) and not OUR_ID.fullmatch("20250525_080000_0123456789ab") and not OUR_ID.fullmatch("session_20250525_080000_ab12cd")
    side = tmp_path / SIDE_DIR
    side.mkdir()
    (side / INDEX).write_text(json.dumps([
        {"source": "chatgpt", "file": "a.jsonl", "name": "  The   garden\n\u0007 in June \ud83d"},
        {"source": "chatgpt", "file": "b.jsonl", "name": "x" * 300},
        {"source": "chatgpt", "file": "-chatgpt/c.jsonl", "title": " "},
        {"source": "chatgpt", "file": "-chatgpt/d.jsonl", "title": None}, "not an entry",
    ]))
    titles = engine.titles_of(tmp_path)
    assert titles["-chatgpt/a.jsonl"].startswith("The garden in June")
    assert len(titles["-chatgpt/b.jsonl"]) == 80
    assert set(titles) == {"-chatgpt/a.jsonl", "-chatgpt/b.jsonl"}
