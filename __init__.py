"""SAVESELF as a Hermes plugin: adds `hermes saveself doctor | import | restore`."""


def _setup(parser):
    from .saveself_core.cli import add_commands

    add_commands(parser, inside_hermes=True)


def _handle(args):
    from .saveself_core.cli import dispatch

    return dispatch(args)


def register(ctx):
    ctx.register_cli_command(
        name="saveself",
        help="Bring Claude Code conversations home to Hermes, safely",
        setup_fn=_setup,
        handler_fn=_handle,
        description="Import Claude Code transcripts into a copy of the session store, check that every "
        "imported session can be replayed, then swap the copy in and keep a dated backup.",
    )
