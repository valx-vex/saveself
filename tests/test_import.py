import os
import sqlite3

import pytest

from saveself_core import cli, dbsafe, hermes
from tests.conftest import sessions


# chmod 0 does not stop root from reading: those two tests prove nothing as root.
ROOT_SKIP = pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root reads everything")


def run(house, *extra):
    return cli.main(["import", "--hermes-home", str(house["home"]), "--source", str(house["source"]), *extra])


def leftovers(house, kind):
    return sorted(house["home"].glob(f"state.db.saveself-{kind}-*"))


def test_import_swaps_in_the_copy_and_keeps_a_backup(house, capsys):
    assert run(house) == 0
    assert sessions(house["live"]) == ["imported_aaaa1111", "imported_bbbb2222", "native_1"]
    (backup,) = leftovers(house, "backup")
    assert sessions(backup) == ["native_1"]
    assert len(leftovers(house, "work")) == 1  # kept for inspection, never deleted
    assert leftovers(house, "ready") == []  # it became the live store
    out = capsys.readouterr().out
    assert "hermes --resume imported_aaaa1111" in out


def test_dry_run_leaves_the_live_store_byte_identical(house):
    before = dbsafe.sha256_file(house["live"])
    assert run(house, "--dry-run") == 0
    assert dbsafe.sha256_file(house["live"]) == before
    assert len(leftovers(house, "work")) == 1


def test_a_holder_of_the_store_stops_before_any_copy(house, monkeypatch):
    monkeypatch.setattr(hermes, "open_file_holders", lambda path: ([(123, "hermes", "state.db")], []))
    assert run(house) == 2
    assert leftovers(house, "backup") == []


def test_running_hermes_stops_before_any_copy_without_psutil(house, monkeypatch):
    monkeypatch.setattr(hermes, "open_file_holders", lambda path: None)
    monkeypatch.setattr(hermes, "running_hermes", lambda: ["123 hermes chat"])
    assert run(house) == 2
    assert leftovers(house, "backup") == []


def test_an_impossible_process_check_is_not_a_pass(house, monkeypatch):
    monkeypatch.setattr(hermes, "open_file_holders", lambda path: None)
    monkeypatch.setattr(hermes, "running_hermes", lambda: None)
    assert run(house) == 2
    assert leftovers(house, "backup") == []
    assert run(house, "--assume-stopped") == 0


def test_an_import_error_leaves_the_live_store_untouched(house, monkeypatch):
    monkeypatch.setenv("FAKE_IMPORT_ERROR", "1")
    before = dbsafe.sha256_file(house["live"])
    assert run(house) == 3
    assert dbsafe.sha256_file(house["live"]) == before


def test_an_import_error_names_the_file_and_the_way_forward(house, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_IMPORT_ERROR", "1")
    assert run(house) == 3
    out = capsys.readouterr().out
    assert "aaaa1111.jsonl (ValueError)" in out
    assert "point --source at a copy of the folder without" in out
    assert "exited with code" not in out  # a failed transcript is not a crash of the importer


def test_a_failed_replay_check_leaves_the_live_store_untouched(house, monkeypatch):
    monkeypatch.setenv("FAKE_REPLAY_FAIL", "1")
    before = dbsafe.sha256_file(house["live"])
    assert run(house) == 3
    assert dbsafe.sha256_file(house["live"]) == before


def test_a_live_store_that_changed_during_the_import_is_not_replaced(house, monkeypatch):
    monkeypatch.setenv("FAKE_TOUCH_LIVE", str(house["live"]))
    assert run(house) == 2
    assert "imported_aaaa1111" not in sessions(house["live"])
    assert len(leftovers(house, "work")) == 1


def test_side_files_are_parked_never_deleted(house):
    wal = house["live"].with_name("state.db-wal")
    wal.write_bytes(b"")
    assert run(house) == 0
    assert not wal.exists()
    assert len(list(house["home"].glob("state.db-wal.saveself-parked-*"))) == 1


def test_restore_puts_the_backup_back(house):
    assert run(house) == 0
    (backup,) = leftovers(house, "backup")
    assert cli.main(["restore", "--hermes-home", str(house["home"]), "--backup", str(backup)]) == 0
    assert sessions(house["live"]) == ["native_1"]
    assert len(list(house["home"].glob("state.db.saveself-before-restore-*"))) == 1


def test_a_missing_source_stops_at_once(house, tmp_path):
    assert cli.main(["import", "--hermes-home", str(house["home"]), "--source", str(tmp_path / "nope")]) == 2


def test_source_is_required(house):
    import pytest
    with pytest.raises(SystemExit):
        cli.main(["import", "--hermes-home", str(house["home"])])


def test_nothing_new_to_import_leaves_the_live_store_untouched(house):
    assert run(house) == 0
    after_first = dbsafe.sha256_file(house["live"])
    house_files = list(house["source"].glob("**/*.jsonl"))
    for f in house_files:
        f.unlink()
    assert run(house) == 0
    assert dbsafe.sha256_file(house["live"]) == after_first


def test_a_wal_store_gets_its_journal_mode_back(house):
    conn = sqlite3.connect(house["live"])
    conn.execute("PRAGMA journal_mode=WAL")
    conn.close()
    assert run(house) == 0
    assert dbsafe.journal_mode(house["live"]) == "wal"


def test_not_enough_disk_stops_before_any_copy(house, monkeypatch):
    monkeypatch.setattr(dbsafe, "room_free", lambda db: 1024)
    assert run(house) == 2
    assert leftovers(house, "backup") == []


def _with_subagents(house):
    sub = house["source"] / "-tmp-project" / "aaaa1111" / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-x1.jsonl").write_text('{"type": "user"}\n')
    wf = sub / "workflows" / "wf_1"
    wf.mkdir(parents=True)
    (wf / "agent-w1.jsonl").write_text('{"type": "user"}\n')
    (wf / "journal.jsonl").write_text('{"type": "launched"}\n')


def test_doctor_and_import_say_what_they_found_and_what_is_left_out(house, capsys):
    _with_subagents(house)
    assert cli.main(["doctor", "--hermes-home", str(house["home"]), "--source", str(house["source"])]) == 0
    assert run(house, "--dry-run") == 0
    out = capsys.readouterr().out
    assert out.count("2 conversation(s)") == 2
    assert out.count("2 subagent transcript(s), 0 MB,") == 2
    assert out.count("left out (add --include-subagents to bring them)") == 2
    assert out.count("1 workflow journal(s), never imported") == 2


def test_subagents_are_left_out_by_default_without_being_errors(house, capsys):
    _with_subagents(house)
    assert run(house) == 0
    assert sessions(house["live"]) == ["imported_aaaa1111", "imported_bbbb2222", "native_1"]
    out = capsys.readouterr().out
    assert "subagent files left out: 3" in out  # two transcripts and the journal beside them
    assert "3 file(s) in subagents folders were left out" in out


def test_include_subagents_brings_them_and_never_a_journal(house, capsys):
    _with_subagents(house)
    assert run(house, "--include-subagents") == 0
    assert sessions(house["live"]) == ["imported_aaaa1111", "imported_agent-w1", "imported_agent-x1",
                                       "imported_bbbb2222", "native_1"]
    out = capsys.readouterr().out
    assert "brought in as their own sessions" in out
    assert "no conversation in it: 1" in out


def test_a_conversation_too_long_for_this_hermes_is_named_and_keeps_nobody_out(house, capsys, monkeypatch):
    monkeypatch.setenv("FAKE_TOO_LONG", "1")
    assert run(house) == 0
    assert sessions(house["live"]) == ["imported_bbbb2222", "native_1"]
    out = capsys.readouterr().out
    assert "[WARN] 1 conversation(s) are longer than what this version of Hermes accepts" in out
    assert "aaaa1111.jsonl (12000 messages)" in out and "NOT imported" in out


def test_room_counts_subagents_only_when_they_are_brought(house, monkeypatch):
    _with_subagents(house)
    seen = []
    real = dbsafe.room_needed
    monkeypatch.setattr(dbsafe, "room_needed", lambda db, transcripts=0: seen.append(transcripts) or real(db, transcripts))
    assert run(house, "--dry-run") == 0
    assert run(house, "--dry-run", "--include-subagents") == 0
    main_bytes = 2 * len('{"type": "user"}\n')
    assert seen == [main_bytes, 2 * main_bytes]


def test_a_source_with_only_subagents_swaps_nothing(house, tmp_path, capsys):
    before = dbsafe.sha256_file(house["live"])
    only = tmp_path / "only-subagents"
    sub = only / "-p" / "sess" / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-z.jsonl").write_text('{"type": "user"}\n')
    assert cli.main(["import", "--hermes-home", str(house["home"]), "--source", str(only)]) == 0
    assert dbsafe.sha256_file(house["live"]) == before
    assert "nothing new to import" in capsys.readouterr().out


def test_a_transcript_changed_since_its_import_is_named_not_an_error(house, monkeypatch, capsys):
    assert run(house) == 0
    after = dbsafe.sha256_file(house["live"])
    capsys.readouterr()
    monkeypatch.setenv("FAKE_CHANGED", "1")
    assert run(house) == 0
    assert dbsafe.sha256_file(house["live"]) == after
    out = capsys.readouterr().out
    assert "2 of them changed since their import" in out
    assert "were not imported again" in out


@ROOT_SKIP
def test_an_unreadable_folder_under_the_source_is_said_not_silently_skipped(house, capsys):
    hidden = house["source"] / "-tmp-hidden"
    hidden.mkdir()
    (hidden / "cccc3333.jsonl").write_text('{"type": "user"}\n')
    hidden.chmod(0)
    try:
        assert cli.main(["doctor", "--hermes-home", str(house["home"]), "--source", str(house["source"])]) == 1
        assert run(house) == 0  # what can be read is imported
        out = capsys.readouterr().out
        assert out.count("1 folder(s) under the source could not be read") == 2
        assert "-tmp-hidden" in out
    finally:
        hidden.chmod(0o755)


@ROOT_SKIP
def test_a_source_that_cannot_be_read_stops_before_anything_is_written(house, capsys):
    before = dbsafe.sha256_file(house["live"])
    house["source"].chmod(0)
    try:
        assert run(house) == 2
    finally:
        house["source"].chmod(0o755)
    assert dbsafe.sha256_file(house["live"]) == before
    assert leftovers(house, "backup") == []
    assert "cannot be read" in capsys.readouterr().out


def test_compaction_boundaries_are_shown_and_a_missed_summary_is_named(house, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_BOUNDARIES", "3,1")
    assert run(house, "--dry-run") == 0
    out = capsys.readouterr().out
    assert "compaction boundaries: 3 counted, 1 not counted" in out
    assert "1 compaction boundary(ies) had no summary SAVESELF could recognize" in out


def test_no_note_when_every_boundary_counted(house, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_BOUNDARIES", "2,0")
    assert run(house, "--dry-run") == 0
    out = capsys.readouterr().out
    assert "compaction boundaries: 2 counted, 0 not counted" in out
    assert "had no summary" not in out


def test_a_hermes_still_running_says_how_to_stop_it_in_one_line(house, capsys, monkeypatch):
    """The page shows the lines that carry a word in brackets: everything a person needs has to be in that one."""
    monkeypatch.setattr(hermes, "open_file_holders", lambda path: ([(42, "python3.14", "state.db")], []))
    assert run(house) == 2
    stop = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("[STOP]"))
    assert "hermes gateway stop" in stop and "PID 42 (python3.14)" in stop and "new Terminal window" in stop


def test_a_second_time_every_conversation_still_has_its_line(house, capsys):
    assert run(house) == 0
    capsys.readouterr()
    assert run(house) == 0
    out = capsys.readouterr().out
    assert "nothing new to import" in out
    assert "hermes --resume imported_aaaa1111" in out and "hermes --resume imported_bbbb2222" in out
