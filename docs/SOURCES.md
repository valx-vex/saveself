# What comes in, exactly

Every command below also works as `hermes saveself …` when SAVESELF is installed as a Hermes plugin. The page (`saveself`, alone) runs these same commands for you.

All of them write the same thing: a folder of transcripts, one file per conversation, in the format Claude Code uses. The folder is yours, is readable by you alone, and holds nothing specific to SAVESELF or to Hermes. What is not a word you exchanged goes beside it, in `outside-the-thread/`.

## Your ChatGPT chats

Ask ChatGPT for your data export, keep the zip somewhere safe, then:

```sh
saveself convert --from chatgpt ~/Downloads/your-export.zip --out ~/saveself-chatgpt
```

`convert` reads the zip as it is (old exports with one `conversations.json`, newer ones split in several files) and writes one transcript per conversation.

- **Kept:** the words of both sides, exactly, one record per message; what was said aloud (the transcriptions); the text typed next to a picture; the original dates and each message's own id.
- **The branch you were on.** Edited and regenerated answers are counted; `--keep-branches` also writes them, as alternate takes.
- **Set aside, not lost:** what a message sent to a tool (a canvas, a memory note) goes to `outside-the-thread/`.
- **Stays in your export, and is counted:** pictures, sounds, attached files, the model's reasoning, tool output and hidden messages.
- **Your custom instructions and saved memories:** we found no list of them in the export. Copy them by hand. In older exports, what the model wrote to its memory about you (messages sent to `bio`) is in `outside-the-thread/`.
- `--gpt g-…` keeps the conversations of one custom GPT.

The same export converted twice gives the same files. Only counts are printed, never a line or a title.

## Your claude.ai chats

claude.ai keeps your chats in the cloud. You can ask it for an export (Settings, Privacy, Export data, at the time of writing): it sends you links to a few zips. Download them yourself, the links do not work from a terminal. Then:

```bash
saveself convert --from claude-ai ~/Downloads/conversations-000.zip --out ~/saveself-claude-ai
saveself doctor  --source ~/saveself-claude-ai
saveself import  --source ~/saveself-claude-ai
```

`convert` reads the export (the zip, the folder that holds it, or the `conversations.json` inside) and writes Claude Code transcripts, the format the import already reads. It needs no Hermes store, changes nothing of yours, and prints counts, never a line of a chat. The output folder must be new or empty (so that nothing left from an earlier run is imported by mistake), or one that `convert` made before, and it is created readable by you alone. If the site sent several zips, put them in one folder and give that folder. Every file is written whole or not at all. Add `--uuid <start of an id>` to take only one conversation (repeat it for several).

What comes along: both sides' words, the thinking (stored as reasoning, never sent back to a model), the tool calls and their results, search hits with their title, link and text, attached files that came with their text. The name and summary of each conversation are written to `outside-the-thread/conversations.json` (the imported sessions are titled by the conversation id and date, so that file is how you find a chat by the name you know it by). What is counted and not imported: images and binary files (the export only keeps their name, so each is marked `[file attached, not imported: ...]` in the text), the citations the site attached to a text and the short summaries of a hidden thought (neither is counted), and the branches of a conversation other than the one that ends at its latest message. Some blocks are left out of the thread but never thrown away: `token_budget` is only counted, and the text the site injected into your messages is written under `outside-the-thread/`, one file per conversation.

Two things to know: the text of an attached file follows your words inside the same message, and the times inside one answer are put in order, so a thread never goes back in time.

An export is not trusted: a conversation that cannot be converted is skipped and counted by the name of its error (the others go on, and the command then exits with code 3); a tool result that answers no tool call is kept as a note in the text rather than as a result (the import refuses a result with no call); a message with no parent link (older chats have none at all) follows the message before it in the export, so such a conversation is kept whole, in the order of the export, and counted; an export cut in the middle stops the run and says so, and what was written before is complete.

By default a conversation keeps one branch, the one that ends at its latest message, and the others are only counted. If you edited or regenerated messages and want the abandoned branches too, add `--keep-branches`: each branch left behind becomes an **alternate take**, a session of its own (the whole path from the start of the conversation to the end of that branch, named after the message it ends on), written under `-claude-ai-alternate-takes/` with an index in `outside-the-thread/alternate-takes.json`. Nothing is lost, but the start every take shares with its conversation is written again in each one, so the import is larger. It is off by default for that reason.

**A later export.** To bring in what you said since, ask the site for a new export and convert it into the same folder. The files already there keep their path, so `import` skips what it already has (it says which conversations have changed since, and leaves them), and only the new conversations come in (the names index and the takes index keep their earlier entries). Converting a later export into a different folder would bring every chat in a second time. With `--keep-branches`, a later export in which you went back to an older branch can bring in again, as a take, a branch you already have.

You can stop after `convert`: the folder is yours, with nothing Hermes-specific in it.

## Your Codex sessions

```sh
saveself convert --from codex ~/.codex/sessions --out ~/saveself-codex
```

One session file (plain or compressed `.jsonl.zst`) becomes one transcript: your words and the model's, its tool calls and their results, the dates. Left out and counted: system and developer messages, the context Codex adds by itself, reasoning (it is encrypted in those files) and pictures. Compressed sessions need Python 3.14 or newer, or the `zstd` tool; without either, the command says how many it could not read.

## Your Gemini CLI sessions

```sh
saveself convert --from gemini-cli ~/.gemini/tmp --out ~/saveself-gemini
```

Both session formats (`.json` and `.jsonl`): your words and the model's, tool calls and results, the dates. Left out and counted: thoughts, error and information lines, pictures, messages you rewound. Gemini in the browser or on the phone is not supported yet.

## Leaving

The door opens both ways. `leave` never writes to Hermes.

```sh
saveself leave --to claude-code --source ~/saveself-chatgpt          # then `claude --resume`
saveself leave --to files --source ~/saveself-chatgpt --out ~/my-conversations --called "their name"
saveself leave --to files --from-hermes --out ~/my-conversations      # from your Hermes store, read only
```

`--to files` writes an `index.html` you can open, and one page and one Markdown file per conversation. Pictures stay where they are, and are counted. A conversation that went on in Claude Code after you took it there is left alone.
