# Changelog

## Unreleased

- Uninstalling after only opening the page no longer speaks of conversations: there are none.

## 0.2.0 (beta)

- **A page you can click.** `saveself` opens it in your browser, on your own computer: say where they are now and where they go, drop the export, look for one sentence you remember.
- **The same door in your terminal.** `saveself tui`: arrows where there are arrows, plain numbers everywhere else.
- **One line to install, one line to remove.** On a Mac it leaves an icon in your Applications folder. It never asks for a password, and your conversations stay when you remove it.
- **You can leave, too.** `saveself leave` takes conversations on to Claude Code, or out as plain pages anybody can read without us.
- Codex sessions compressed by Codex (`.jsonl.zst`) are read; when this Python cannot open them, the command says so and exits with 3.
- `hermes saveself convert --from gemini-cli`: both Gemini CLI session formats.
- `hermes saveself convert --from codex`: reads Codex session files and writes transcripts that `import` reads, tool calls and results included.
- `hermes saveself convert --from chatgpt`: reads a ChatGPT data export as a stream and writes transcripts that `import` reads. Voice transcriptions and text next to pictures are kept; everything left out is counted by type; the same export gives the same bytes.
- Every converted record carries the identity of the message it came from (`saveself: {from, id}`), for both sources.
- A conversation id can no longer take the name of an index file.
- `hermes saveself convert --from claude-ai`: reads an export of your claude.ai chats (the zip, its folder, or `conversations.json`) as a stream and writes Claude Code transcripts that `doctor` and `import` already read. Both sides' words, thinking, tool calls and their results (search hits keep title, link and text) and attached files that came with their text are kept; images, binary files, citations and the summaries of hidden thoughts are not imported. The name and summary of each conversation go to `outside-the-thread/conversations.json`, the text the site injected to `outside-the-thread/`. Standard library only, needs no Hermes store, prints counts and never a line of a chat.
- An export is not trusted. A conversation with missing parent links (older chats have none at all) is kept whole, in the order of the export, and counted; a tool result that answers no call is kept as a note in the text; a repeated call id is renamed; half an emoji becomes U+FFFD; a conversation that cannot be converted is skipped and counted by the name of its error, and the command exits with exit code 3; a cut download or a failure to write stops the run and says so; every file is written whole or not at all. The output folder must be new or empty, or one an earlier convert made (a later export is converted into the same folder, so that the import skips what it already has); `~` in `--out` is expanded.
- `--keep-branches` (off by default) also writes each abandoned branch as an alternate take, a session of its own named after the message it ends on, with an index in `outside-the-thread/alternate-takes.json`.

## 0.1.1

- A compaction summary rebuilt by a compaction mod (no Claude Code flag, a `[Compaction à découvert …]` header line) is recognized. Records the harness wrote between a boundary and its summary (hook output, a subagent's record, a lone tool reply) no longer hide it.
- The import says how many compactions it counted, and names those whose summary it could not recognize.
- Messages are stored and replayed in the order of the transcript file, not sorted by date: the replay of a compacted session starts with its summary again.
- A line of a transcript that is not a JSON object is skipped and counted, instead of failing the whole file. An unreadable `--source` is refused. `--limit` counts only the transcripts it imports.

## 0.1.0

First release.

- `hermes saveself doctor`, `import` (with `--dry-run`) and `restore`.
- Import into a work copy, a replay check on every imported session, then an atomic swap with a dated backup. Nothing is ever deleted.
- Holder scan through Hermes's own maintenance check; an unfinished scan counts as "held".
- Your conversations by default; subagent transcripts only with `--include-subagents`, each as its own archived session; workflow journals never. `doctor` and `import` say how many of each they found.
- A conversation that grew after its import is named, not imported again.
- A transcript that fails is named with its error type and the way forward; a folder under `--source` that cannot be read is named instead of skipped in silence.
- Disk check sized on a measured import (the store grows by about half the transcripts), counted generously.
- Tested end to end on Hermes Agent v0.23.1 in a throwaway home, with synthetic transcripts.
