"""SAVESELF as a Hermes plugin: adds `hermes saveself doctor | import | restore | convert`."""


def _setup(parser):
    from .saveself_core.cli import add_commands

    add_commands(parser, inside_hermes=True)


def _handle(args):
    import sys

    from .saveself_core.cli import dispatch

    code = dispatch(args)
    # Some Hermes versions (0.18) call a plugin command and drop its return value. Leave with
    # the code ourselves, so a stop (2) or a failed import (3) never reaches the shell as success.
    if isinstance(code, int) and code != 0:
        sys.exit(code)
    return code


def register(ctx):
    ctx.register_cli_command(
        name="saveself",
        help="Bring Claude Code conversations home to Hermes, safely",
        setup_fn=_setup,
        handler_fn=_handle,
        description="Import Claude Code transcripts into a copy of the session store, check that every "
        "imported session can be replayed, then swap the copy in and keep a dated backup.",
    )
