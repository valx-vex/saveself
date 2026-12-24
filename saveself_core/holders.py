"""Is anyone holding the session store? Three answers: no, yes (who), or cannot tell.

Inside Hermes (the plugin), the upstream holder scan answers, the same one
Hermes's own maintenance commands use; it fails closed when its scan is
incomplete. Elsewhere (an older Hermes, or the standalone command), the open
files of each process show who holds the store; without psutil, a process
list stands in.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from . import hermes


def _process_name(pid: int) -> str:
    """The program's name only: a full command line can carry a private prompt."""
    try:
        import psutil
        return psutil.Process(pid).name()
    except Exception:  # noqa: BLE001
        return "unknown program"


def check(db_path: Path) -> Tuple[Optional[bool], List[str], str]:
    """(held, details, method). held is False when quiet, True when held, None when we cannot tell."""
    try:
        from hermes_state_holders import foreign_state_db_holders
    except Exception:  # noqa: BLE001 - an older Hermes, or not running inside Hermes at all
        # Who has this very file open: precise, so another Hermes house running elsewhere on
        # the machine does not block the import. Falls back to the process list without psutil.
        scan = hermes.open_file_holders(db_path)
        if scan is not None:
            held_by, unclear = scan
            if held_by:
                return True, [f"PID {pid} ({name}): {fname}" for pid, name, fname in held_by], "open files"
            if unclear:
                return None, [f"incomplete scan: {name} could not be inspected" for name in unclear], "open files"
            return False, [], "open files"
        found = hermes.running_hermes()
        if found is None:
            return None, [], "process list (could not run)"
        return bool(found), found, "process list"
    try:
        holders = foreign_state_db_holders(db_path)
    except Exception as exc:  # noqa: BLE001 - a scan that failed proves nothing
        return None, [f"holder scan failed ({type(exc).__name__})"], "Hermes holder scan"
    if not holders:
        return False, [], "Hermes holder scan"
    details, unknown = [], False
    for pid, target in holders:
        if pid <= 0 or str(target).startswith("uninspectable"):
            unknown = True
            details.append("incomplete scan: a process could not be inspected")  # never its text: it can carry a prompt
        else:
            details.append(f"PID {pid} ({_process_name(pid)}): {Path(str(target).removesuffix(' (deleted)')).name}")
    if unknown and len(details) == sum(1 for d in details if d.startswith("incomplete scan")):
        return None, details, "Hermes holder scan"
    return True, details, "Hermes holder scan"
