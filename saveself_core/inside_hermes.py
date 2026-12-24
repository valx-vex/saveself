"""Run with the Python of a Hermes, never imported by SAVESELF: ``inside_hermes.py ROOT WHAT [ARG…]``.

ROOT is the folder of Hermes's code when its Python does not know it (Hermes 1.1, laid out by its own
installer), or ``-`` when it does. WHAT is ``probe`` (can the session store's code be imported?),
``make-store DB`` (have Hermes make its own empty store), or the path of a script to run there.
"""
import os
import runpy
import sys
from pathlib import Path


def enter(root: str) -> None:
    """What Hermes's own launcher does before anything else."""
    os.environ.pop("PYTHONHOME", None)
    os.environ.pop("PYTHONPATH", None)
    sys.path.insert(0, root)
    import hermes_bootstrap  # noqa: F401


def make_store(db: Path) -> None:
    try:
        from persistence_assembly import open_persistence, profile_scope
    except ImportError:  # Hermes older than 1.1
        from hermes_state import SessionDB

        SessionDB(db_path=db).close()
    else:
        with open_persistence(profile_scope(home=db.parent), eager=True):
            pass


def main() -> None:
    root, what = sys.argv[1], sys.argv[2]
    if root != "-":
        enter(root)
    if what == "probe":
        import hermes_constants  # noqa: F401
        import hermes_state  # noqa: F401
    elif what == "make-store":
        make_store(Path(sys.argv[3]))
    else:
        sys.argv = sys.argv[2:]
        runpy.run_path(what, run_name="__main__")


if __name__ == "__main__":
    main()
