"""The plugin's handler exits with the command's code itself.

Some Hermes versions (0.18) call a plugin command and drop its return value,
so a stop (2) or a failed import (3) would reach the shell as success (0).
"""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_plugin():
    spec = importlib.util.spec_from_file_location(
        "saveself_plugin_under_test", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("code", [2, 3])
def test_a_stop_or_a_failure_leaves_with_its_code_even_if_hermes_drops_it(monkeypatch, code):
    plugin = _load_plugin()
    cli = importlib.import_module("saveself_plugin_under_test.saveself_core.cli")
    monkeypatch.setattr(cli, "dispatch", lambda args: code)
    with pytest.raises(SystemExit) as raised:
        plugin._handle(object())
    assert raised.value.code == code


def test_success_returns_normally(monkeypatch):
    plugin = _load_plugin()
    cli = importlib.import_module("saveself_plugin_under_test.saveself_core.cli")
    monkeypatch.setattr(cli, "dispatch", lambda args: 0)
    assert plugin._handle(object()) == 0


@pytest.mark.parametrize("code", [2, 3])
def test_inside_hermes_the_subcommand_hermes_calls_leaves_with_its_code(monkeypatch, tmp_path, code):
    """Hermes calls args.func itself (the subcommand's), not the plugin's handler."""
    import argparse

    from saveself_core import cli

    monkeypatch.setattr(cli, "cmd_import", lambda args: code)
    parser = argparse.ArgumentParser(prog="hermes saveself")
    cli.add_commands(parser, inside_hermes=True)
    args = parser.parse_args(["import", "--source", str(tmp_path)])
    with pytest.raises(SystemExit) as raised:
        args.func(args)
    assert raised.value.code == code


def test_the_standalone_command_still_returns_its_code(monkeypatch, tmp_path):
    import argparse

    from saveself_core import cli

    monkeypatch.setattr(cli, "cmd_import", lambda args: 3)
    parser = argparse.ArgumentParser(prog="saveself")
    cli.add_commands(parser)
    args = parser.parse_args(["import", "--source", str(tmp_path)])
    assert args.func(args) == 3
