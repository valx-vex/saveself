"""Tests written from the adversarial review of 10/11/2026: each one pins a way data could be lost."""
import os
import sqlite3
import subprocess
import sys
import types
from pathlib import Path

import pytest

from saveself_core import cli, dbsafe, hermes, holders
from tests.conftest import FAKE, sessions


def make_store(path, wal=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    if wal:
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT)")
    conn.execute("INSERT INTO sessions VALUES ('native_1', 'a native session')")
    conn.commit()
    conn.close()
    os.chmod(path, 0o600)


def run(house, *extra, home=None):
    return cli.main(["import", "--hermes-home", str(home or house["home"]), "--source", str(house["source"]), *extra])


def test_read_only_opens_name_the_right_file_even_with_a_hash_or_question_mark(tmp_path):
    odd = tmp_path / "odd#home?x"
    odd.mkdir()
    make_store(odd / "state.db")
    dbsafe.snapshot(odd / "state.db", odd / "copy.db")
    assert sessions(odd / "copy.db") == ["native_1"]
    assert dbsafe.missing_rows(odd / "state.db", odd / "copy.db") == {"sessions": 0}
    assert not (tmp_path / "odd").exists()  # no stray empty database named after the path's prefix


def test_an_import_into_a_store_whose_path_has_a_hash_is_refused_before_any_write(house, tmp_path):
    odd = tmp_path / "odd#home"
    odd.mkdir()
    make_store(odd / "state.db")
    before = dbsafe.sha256_file(odd / "state.db")
    assert run(house, home=odd) == 2
    assert dbsafe.sha256_file(odd / "state.db") == before
    assert sorted(p.name for p in odd.iterdir()) == ["state.db"]


def test_a_row_dropped_by_the_engine_stops_the_swap(house, monkeypatch):
    monkeypatch.setenv("FAKE_DROP_NATIVE", "1")
    before = dbsafe.sha256_file(house["live"])
    assert run(house) == 3
    assert dbsafe.sha256_file(house["live"]) == before


def test_a_holder_appearing_before_the_swap_stops_it(house, monkeypatch):
    calls = []

    def held_on_second_call(path):
        calls.append(1)
        return ([], []) if len(calls) == 1 else ([(9, "hermes", "state.db")], [])

    monkeypatch.setattr(hermes, "open_file_holders", held_on_second_call)
    before = dbsafe.sha256_file(house["live"])
    assert run(house) == 2
    assert dbsafe.sha256_file(house["live"]) == before
    assert len(list(house["home"].glob("state.db.saveself-ready-*"))) == 1


def test_a_symlinked_store_keeps_its_link(house, tmp_path):
    target = tmp_path / "elsewhere" / "state.db"
    make_store(target)
    home = tmp_path / "linked-home"
    home.mkdir()
    (home / "state.db").symlink_to(target)
    assert run(house, home=home) == 0
    assert (home / "state.db").is_symlink()
    assert sessions(target) == ["imported_aaaa1111", "imported_bbbb2222", "native_1"]
    assert len(list(target.parent.glob("state.db.saveself-backup-*"))) == 1


def test_a_failure_after_the_swap_says_the_swap_happened(house, monkeypatch, capsys):
    make_store(house["live"].with_name("unused.db"))
    conn = sqlite3.connect(house["live"])
    conn.execute("PRAGMA journal_mode=WAL")
    conn.close()

    def broken(path, mode):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(dbsafe, "set_journal_mode", broken)
    assert run(house) == 4
    out = capsys.readouterr().out
    assert "swap is DONE" in out and "restore --backup" in out


def test_restore_works_when_the_store_is_gone(house):
    assert run(house) == 0
    (backup,) = sorted(house["home"].glob("state.db.saveself-backup-*"))
    house["live"].unlink()
    assert cli.main(["restore", "--hermes-home", str(house["home"]), "--backup", str(backup)]) == 0
    assert sessions(house["live"]) == ["native_1"]


def test_restore_works_when_the_store_is_broken_and_keeps_it(house):
    assert run(house) == 0
    (backup,) = sorted(house["home"].glob("state.db.saveself-backup-*"))
    house["live"].write_bytes(b"not a database at all")
    assert cli.main(["restore", "--hermes-home", str(house["home"]), "--backup", str(backup)]) == 0
    assert sessions(house["live"]) == ["native_1"]
    (kept,) = sorted(house["home"].glob("state.db.saveself-before-restore-*"))
    assert kept.read_bytes() == b"not a database at all"


def test_restore_refuses_an_empty_backup(house, tmp_path):
    empty = tmp_path / "state.db.saveself-backup-empty"
    empty.write_bytes(b"")
    before = dbsafe.sha256_file(house["live"])
    assert cli.main(["restore", "--hermes-home", str(house["home"]), "--backup", str(empty)]) == 2
    assert dbsafe.sha256_file(house["live"]) == before


def test_an_unknown_engine_status_stops(house, monkeypatch):
    monkeypatch.setenv("FAKE_UNKNOWN_STATUS", "1")
    before = dbsafe.sha256_file(house["live"])
    assert run(house) == 3
    assert dbsafe.sha256_file(house["live"]) == before


def test_a_replay_check_that_could_not_run_is_a_failure(house, monkeypatch):
    monkeypatch.setenv("FAKE_REPLAY_CANNOT", "1")
    before = dbsafe.sha256_file(house["live"])
    assert run(house) == 3
    assert dbsafe.sha256_file(house["live"]) == before


def test_copies_keep_the_store_private(house):
    os.chmod(house["live"], 0o600)  # Hermes creates its store 0600
    assert run(house) == 0
    for f in house["home"].glob("state.db*"):
        if f.name.endswith((".json",)) or "saveself" in f.name or f.name == "state.db":
            assert dbsafe.file_mode(f) & 0o077 == 0, f.name


def test_snapshot_never_overwrites_an_existing_database(tmp_path):
    src, dst = tmp_path / "a.db", tmp_path / "b.db"
    make_store(src)
    make_store(dst)
    before = dbsafe.sha256_file(dst)
    with pytest.raises(dbsafe.SafetyError):
        dbsafe.snapshot(src, dst)
    assert dbsafe.sha256_file(dst) == before


def test_an_interrupted_copy_never_carries_a_backup_name(tmp_path, monkeypatch):
    src, dst = tmp_path / "a.db", tmp_path / "state.db.saveself-backup-x"
    make_store(src)

    def fail(path, own=False):
        raise dbsafe.SafetyError("simulated")

    monkeypatch.setattr(dbsafe, "check_integrity", fail)
    with pytest.raises(dbsafe.SafetyError):
        dbsafe.snapshot(src, dst)
    assert not dst.exists()
    assert dst.with_name(dst.name + ".partial").exists()


@pytest.mark.parametrize("answer, expected", [
    ([], False),
    ([(4321, "/x/state.db")], True),
    ([(-1, "uninspectable: access denied")], None),
])
def test_the_hermes_holder_scan_is_read_three_ways(monkeypatch, tmp_path, answer, expected):
    fake = types.ModuleType("hermes_state_holders")
    fake.foreign_state_db_holders = lambda path: answer
    monkeypatch.setitem(sys.modules, "hermes_state_holders", fake)
    held, details, method = holders.check(tmp_path / "state.db")
    assert held is expected
    assert method == "Hermes holder scan"


def _sans_scan_hermes(monkeypatch):
    """An older Hermes (or none): the upstream holder scan cannot be imported."""
    monkeypatch.setitem(sys.modules, "hermes_state_holders", None)


def test_without_the_hermes_scan_a_real_holder_is_found_by_its_open_files(monkeypatch, tmp_path):
    pytest.importorskip("psutil")
    _sans_scan_hermes(monkeypatch)
    store = tmp_path / "state.db"
    make_store(store)
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import sqlite3,sys,time;c=sqlite3.connect(sys.argv[1]);c.execute('BEGIN IMMEDIATE');"
         "print('ok',flush=True);time.sleep(30)", str(store)],
        stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "ok"
        held, details, method = holders.check(store)
        assert held is True
        assert method == "open files"
        assert any(f"PID {holder.pid} " in d for d in details)
    finally:
        holder.kill()
        holder.wait()


def test_without_the_hermes_scan_a_quiet_store_passes_even_with_other_hermes_running(monkeypatch, tmp_path):
    pytest.importorskip("psutil")
    _sans_scan_hermes(monkeypatch)
    monkeypatch.setattr(hermes, "running_hermes", lambda: ["PID 9 (hermes)"])  # another house, elsewhere
    store = tmp_path / "state.db"
    make_store(store)
    held, details, method = holders.check(store)
    assert held is False
    assert method == "open files"


def test_an_uninspectable_process_that_could_hold_the_store_is_not_a_pass(monkeypatch, tmp_path):
    _sans_scan_hermes(monkeypatch)
    monkeypatch.setattr(hermes, "open_file_holders", lambda path: ([], ["python3.11"]))
    held, details, method = holders.check(tmp_path / "state.db")
    assert held is None
    assert method == "open files"


def test_without_psutil_the_process_list_still_stands_in(monkeypatch, tmp_path):
    _sans_scan_hermes(monkeypatch)
    monkeypatch.setattr(hermes, "open_file_holders", lambda path: None)
    monkeypatch.setattr(hermes, "running_hermes", lambda: ["PID 9 (hermes)"])
    held, details, method = holders.check(tmp_path / "state.db")
    assert held is True
    assert method == "process list"


def test_a_failed_hermes_holder_scan_is_not_a_pass(monkeypatch, tmp_path):
    fake = types.ModuleType("hermes_state_holders")

    def boom(path):
        raise RuntimeError("scan failed")

    fake.foreign_state_db_holders = boom
    monkeypatch.setitem(sys.modules, "hermes_state_holders", fake)
    held, details, method = holders.check(tmp_path / "state.db")
    assert held is None


def test_a_null_id_in_the_copy_does_not_hide_a_lost_row(tmp_path):
    before, after = tmp_path / "b.db", tmp_path / "a.db"
    make_store(before)
    conn = sqlite3.connect(after)
    conn.execute("CREATE TABLE sessions (id TEXT, title TEXT)")
    conn.execute("INSERT INTO sessions VALUES (NULL, 'odd')")
    conn.commit()
    conn.close()
    assert dbsafe.missing_rows(before, after) == {"sessions": 1}


def test_restore_keeps_the_old_store_openable_with_its_last_writes(house):
    assert run(house) == 0
    (backup,) = sorted(house["home"].glob("state.db.saveself-backup-*"))
    holder = sqlite3.connect(house["live"])
    holder.execute("PRAGMA journal_mode=WAL")
    holder.execute("PRAGMA wal_autocheckpoint=0")
    holder.execute("INSERT INTO sessions VALUES ('late_write', 'written just before the restore')")
    holder.commit()
    assert house["live"].with_name("state.db-wal").stat().st_size > 0
    assert cli.main(["restore", "--hermes-home", str(house["home"]), "--backup", str(backup), "--assume-stopped"]) == 0
    holder.close()
    (kept,) = sorted(p for p in house["home"].glob("state.db.saveself-before-restore-*") if not p.name.endswith(("-wal", "-shm", "-journal")))
    assert "late_write" in sessions(kept)
    assert sessions(house["live"]) == ["native_1"]
