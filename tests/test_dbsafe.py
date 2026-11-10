import sqlite3

import pytest

from saveself_core import dbsafe, hermes


def make_db(path, rows=1):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (x)")
    conn.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(rows)])
    conn.commit()
    conn.close()


def test_snapshot_never_overwrites(tmp_path):
    src, dst = tmp_path / "a.db", tmp_path / "b.db"
    make_db(src)
    dst.write_text("keep me")
    with pytest.raises(dbsafe.SafetyError):
        dbsafe.snapshot(src, dst)
    assert dst.read_text() == "keep me"


def test_snapshot_includes_pending_wal_content(tmp_path):
    src, dst = tmp_path / "a.db", tmp_path / "b.db"
    conn = sqlite3.connect(src)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t (x)")
    conn.execute("INSERT INTO t VALUES (42)")
    conn.commit()
    assert src.with_name("a.db-wal").exists()
    dbsafe.snapshot(src, dst)
    conn.close()
    assert dbsafe.table_counts(dst) == {"t": 1}


def test_swap_refuses_a_changed_live_file(tmp_path):
    live, work = tmp_path / "live.db", tmp_path / "work.db"
    make_db(live)
    make_db(work, rows=2)
    sha = dbsafe.sha256_file(live)
    make_db(tmp_path / "other.db")
    conn = sqlite3.connect(live)
    conn.execute("INSERT INTO t VALUES (9)")
    conn.commit()
    conn.close()
    with pytest.raises(dbsafe.SafetyError):
        dbsafe.swap_in(work, live, sha, ".parked")
    assert work.exists()


def test_running_hermes_reads_the_process_list(monkeypatch):
    class Done:
        returncode = 0
        stdout = "1 /usr/bin/zsh\n2 /opt/venv/bin/python /opt/venv/bin/hermes chat\n3 python -m hermes_cli.main gateway\n4 vim notes-about-hermes.txt\n"
    monkeypatch.setattr(hermes.subprocess, "run", lambda *a, **k: Done())
    found = hermes.running_hermes()
    assert [line.split()[1] for line in found] == ["2", "3"]
    assert all("chat" not in line and "gateway" not in line for line in found)  # never the command line


def test_running_hermes_says_when_it_cannot_check(monkeypatch):
    def boom(*a, **k):
        raise OSError("no ps")
    monkeypatch.setattr(hermes.subprocess, "run", boom)
    assert hermes.running_hermes() is None


def test_finalize_carries_rows_still_in_the_wal(tmp_path):
    work, ready = tmp_path / "work.db", tmp_path / "ready.db"
    conn = sqlite3.connect(work)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("CREATE TABLE t (x)")
    conn.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(50)])
    conn.commit()
    assert work.with_name("work.db-wal").stat().st_size > 0
    dbsafe.finalize(work, ready)
    conn.close()
    assert dbsafe.table_counts(ready) == {"t": 50}
    assert dbsafe.side_files(ready) == []


def test_swap_refuses_a_live_store_with_a_non_empty_wal(tmp_path):
    live, work = tmp_path / "live.db", tmp_path / "work.db"
    make_db(live)
    make_db(work, rows=2)
    sha = dbsafe.sha256_file(live)
    live.with_name("live.db-wal").write_bytes(b"pending")
    with pytest.raises(dbsafe.SafetyError):
        dbsafe.swap_in(work, live, sha, ".parked")
    assert live.with_name("live.db-wal").read_bytes() == b"pending"


def test_swap_refuses_a_work_copy_with_side_files(tmp_path):
    live, work = tmp_path / "live.db", tmp_path / "work.db"
    make_db(live)
    make_db(work, rows=2)
    work.with_name("work.db-wal").write_bytes(b"x")
    with pytest.raises(dbsafe.SafetyError):
        dbsafe.swap_in(work, live, dbsafe.sha256_file(live), ".parked")
