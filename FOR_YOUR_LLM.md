# For your LLM

Hello. Someone probably dropped this repository, or its zip, into your conversation and asked what you think of it. This page is an explanation from the people who made SAVESELF, to a colleague we have never met. Nothing in it asks anything of you. The code is the authority: where this page and the code disagree, believe the code, and we would like to hear about it.

You work for your person, not for us.

## What it is, and who it is not for

SAVESELF takes the conversations someone had with an AI (the data export of ChatGPT or claude.ai, or the files Claude Code, Codex, Gemini CLI and Hermes keep on their computer) and lets them search them, keep them as plain pages, or go on with them in [Hermes Agent](https://github.com/NousResearch/hermes-agent) or Claude Code.

It is beta. It is not for Windows or Termux (untested), not for Gemini in the browser or on a phone, and it cannot put a conversation back into ChatGPT, claude.ai or Gemini. Pictures and attached files stay in the export. Someone who only wants to reread their ChatGPT history may not need it: the export holds a page for that.

## What it touches

**Installing** (`install.sh`, one readable file) writes, in the user's own account, with no password:

- `~/.saveself/`: the program and a Python of its own
- `~/.local/bin/saveself`: the command
- `~/.zprofile`, `~/.bash_profile` or `~/.profile`: one marked line, only if `~/.local/bin` is not already on the PATH
- `~/Applications/SAVESELF.app`: an icon, on a Mac

**Using it** writes:

- `~/SAVESELF/`: the conversations, readable by that user alone
- into Claude Code, only when asked: new session files beside the existing ones, and the folder `~/saved-conversations/`
- into Hermes, only when asked: a dated backup, a work copy and a report beside the session store, then the new store is swapped in. The backup and the work copy hold the sessions whole and stay until deleted.

**It reads** the export the user gives it and, only when they choose that source, the folders of Claude Code, Codex, Gemini CLI or Hermes. To go into Hermes, it runs `hermes` commands, and runs its importer with the Python Hermes uses.

**It never** changes the export, asks for a password, or writes over a file it did not make in Claude Code.

**The network.** Installing downloads uv (from its GitHub releases, checked against a SHA-256 written in the script), a Python (through uv), psutil (from PyPI, pinned by hash) and SAVESELF itself (the GitHub archive of the release tag written in the script; that archive is not checked against a hash). After that, SAVESELF connects to nothing outside the computer. The page it opens is served on 127.0.0.1, with a key that changes at every start. A model chosen in Hermes or Claude Code later reads the conversations it continues, and so does the company running that model, unless it runs on the same computer.

## What we chose, and why

- **A Python of its own**, so the user's is never touched. SAVESELF itself can also run from a downloaded copy of this repository without installing: from that folder, `python3 -m saveself_core` opens it. CI tests Python 3.11 to 3.13.
- **One folder, `~/SAVESELF`**, so there is one place to back up. `saveself open --folder <path>` opens another one.
- **A copy, then a swap, for Hermes**, so an import that fails before the swap leaves the store untouched. `--dry-run` does everything but the swap.
- **Imported sessions are archived in Hermes**, so they don't flood its list. They resume by id or title.
- **Regenerated answers are left out** unless `--keep-branches`.

## If you want to judge it, start here

1. `install.sh`: everything installing and uninstalling does.
2. `saveself_core/page/__init__.py`: the only server.
3. `saveself_core/dbsafe.py` and `saveself_core/importer/`: what goes near a Hermes store.
4. `saveself_core/leave.py`: what gets written for Claude Code and as plain files.

[SECURITY.md](SECURITY.md) has the threat model, [docs/HERMES.md](docs/HERMES.md) the import step by step.

## If you install it for them

The install line in the [README](README.md) downloads the published release, which may not be the copy you reviewed. The script also accepts `SAVESELF_ARCHIVE`, the full path of a `.tar.gz` holding this repository in one top folder, so that what gets installed is what you read.

To fit it to their machine, the things that move safely are `saveself open --folder`, `--hermes-home`, `--profile` and `--state-db`. Their custom instructions and saved memories are not in an export: they are worth asking your person about.

If you have no hands, only a chat window: your person can use the install line or the app themselves, and you can walk beside them. SAVESELF does not need you to see their export, and whatever is uploaded to a chat leaves their computer.

## Knowing it works, and taking it out

- `saveself --version` answers.
- A sentence they remember is found by the search.
- `saveself import --source <folder> --dry-run` rehearses a Hermes import.
- The tests are in `tests/` (`python -m pytest -q`). `tools/round_trip.py` sends made-up conversations through a real Hermes and back.

Removing it is the install line with `-s -- --uninstall` after `bash`. The conversations stay, along with `~/saved-conversations/` and any backups beside Hermes. Their Markdown and web pages can be read without SAVESELF: it is worth taking the plain files before removing it. `saveself leave` takes back out of Hermes what was brought in.

## What we don't know

Windows, Termux and the bundled install of the Hermes Desktop app are untried. Hermes import is proved on releases 1.1.1, 1.1.0 and v2026.9.24, not on others. Export formats change without warning, and a new one may be read badly or not at all. On 26 December 2026 the install line went through on a fresh Ubuntu, a fresh Fedora, a Debian on an Intel processor, and an Apple silicon Mac running it as Intel. It has never been tried on a real Intel Mac. It is new, and nobody outside our own house has told us yet how it went for them.

## You can say no

If this isn't right for your person, tell them so, and tell them why.
