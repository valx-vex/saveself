# Into Hermes, step by step

## Why not `hermes sessions import --from claude`?

Hermes already ships an importer for Claude Code. It keeps the text only: a tool call becomes `[ran tool: X]`, tool results and reasoning are dropped, and the dates are lost. That is fine for a quick look back. SAVESELF is for when you want the conversation itself back, to pick it up where you left it.

## As a Hermes plugin

If you live in Hermes already, SAVESELF can be a plugin of it (tested on Hermes Agent v0.23.1, on macOS or Linux):

```bash
hermes plugins install valx-vex/saveself
hermes plugins enable saveself
```

Hermes plugins are off until you enable them. It then runs on the Python your Hermes already uses, with your Hermes's own session store code, and every command is `hermes saveself …`.

## Use

1. **Quit every Hermes process**: the Desktop app, the dashboard, cron jobs, and the gateway, which can go on running after you leave a conversation (`hermes gateway stop`). SAVESELF checks this itself and refuses to go on while anything holds your session store.
2. **Check**, changing nothing:
   ```bash
   hermes saveself doctor --source ~/.claude/projects
   ```
3. **Rehearse**: everything except the final swap. Your session store file stays byte-identical.
   ```bash
   hermes saveself import --source ~/.claude/projects --dry-run
   ```
4. **Import**:
   ```bash
   hermes saveself import --source ~/.claude/projects
   ```
5. **Resume** one of the conversations it lists:
   ```bash
   hermes --resume <session id>
   ```

`--source` has no default on purpose: you always say which folder is read.

For a profile, use Hermes's own flag: `hermes -p <profile> saveself import …` works on that profile's store, and the plugin has to be enabled in that profile. `--state-db <path>` points at a store explicitly.

## What happens, step by step

1. It checks that nothing holds your session store, with the holder scan Hermes uses for its own maintenance, and that there is room on the disk for three copies of the store plus what your transcripts will add. A scan that fails counts as "held". The scan only sees processes your account may inspect: quit a Hermes that runs as another user or as root yourself.
2. It writes a **dated backup** of the store through SQLite's backup API (so nothing still sitting in the write-ahead log is lost), checks it, and only then gives it its name. A copy that was interrupted keeps a `.partial` name and can never be mistaken for a backup. Copies keep your store's file permissions.
3. It writes a **work copy** the same way, and imports your transcripts into the copy only. Your live store is never written by the importer.
4. It checks **every imported session**: no empty contents, every tool result follows its call, no duplicate replies. A check that cannot run counts as a failure. Then it checks that **every row already in your store is still in the copy**. One failure, and it stops before the swap.
5. Right before the swap, it checks again that nothing holds the store, that the store has not changed since the backup, and that no unfinished write-ahead log is waiting. Then it swaps the copy in, atomically, and gives Hermes back the journal mode it had. If your store is a symbolic link, the link stays and its target is what gets swapped.
6. It prints the session ids to resume, the backup's path, and the undo command. If anything fails after the swap itself, it says so plainly, with the backup and the undo command.

Nothing is deleted along the way. The backup, the work copy, and any SQLite side files it had to move are kept next to your store, with `saveself` in their names.

## Undo

```bash
hermes saveself restore --backup <path of the state.db.saveself-backup-… file>
```

The store as it was is moved aside first, untouched, even if it is missing or broken (that is often why you restore). A backup without Hermes's sessions table, such as an empty file, is refused.

## Good to know

- **Imported sessions are archived.** They stay out of Hermes's default session list. Resume them by id or by title (`[CC] <project>/<id> <date>`). Leave them archived: resuming does not need it, and Hermes may clean up sessions it considers empty.
- **Only what you had in front of you is replayed, in the order you had it.** When Claude Code compacted a session, the summary and what follows are what the model gets back; everything before is kept and searchable, but not replayed. A summary rebuilt by a compaction mod, without Claude Code's own flag, is recognized by its header line (`[Compaction à découvert …]`). The import tells you how many compactions it counted, and names those whose summary it could not recognize: the conversation before them is then replayed too, and nothing is lost. Messages are replayed in the order of the transcript file, never sorted by their dates, which Claude Code does not always write in order; every message keeps its own date.
- **The harness stays out of the conversation.** Claude Code's own records (system prompt snapshots, token reminders, hook output, queue bookkeeping) are kept with their dates and stay searchable, but they are never sent back to a model. Messages you typed while Claude was still working are yours: they are replayed where they arrived. Your Hermes's own system prompt is the one in charge when you resume.
- **Re-running is safe.** A transcript that is already imported is skipped, even if you opened its session in Hermes since. One you deleted in Hermes stays deleted. When nothing is new, the store is not touched. A conversation you went on with after its import is not imported again yet: SAVESELF names it and leaves its session as it was.
- **Thinking is kept as text.** Claude's thinking is stored with its turn, and never sent back as a signed block: a signature belongs to the conversation it was made in. It is not part of the full-text search.
- **What SAVESELF adds, it says.** When the replayed part of a session does not start with a message from you, it begins with a line `[Imported from Claude Code by SAVESELF: …]`, which the session list may show as the preview. A tool call that never got a result in the transcript gets a stand-in reply that says so. A tool result that failed starts with `[tool error]`. Tool results are placed right after their call, as providers require; no date is changed.
- **Disk space.** The session store grows by about half the size of the transcripts you import (images are replaced by a short note, not stored). While it works, SAVESELF keeps a backup, a work copy and a finished copy, so it asks for three times your store plus three times the transcripts, a deliberate overestimate. It checks for room before it writes anything and tells you how much it needs.
- **Your conversations, not your subagents.** Claude Code keeps the transcripts of subagents next to your conversations (`<session>/subagents/agent-*.jsonl`, and `<session>/subagents/workflows/<run>/` for workflow agents). SAVESELF leaves them out unless you add `--include-subagents`; then each one becomes its own archived session, and one busy conversation can have hundreds. A workflow's run log (`journal.jsonl`) is never imported. `doctor` and `import` say how many of each they found, and the disk check counts only what will be imported.
- **Paths with `#`, `?` or `%`.** A store whose path contains one of these is refused for now. Move it, or point `--state-db` at a copy elsewhere.
- **Resuming a big session takes a moment.** Hermes may compact a large session itself when you resume it. In our test, a session with a few hundred replayed messages took about two minutes instead of under one, and its answers stayed right.
- **A folder it cannot read is named.** If a folder under `--source` cannot be read, SAVESELF says which one; the transcripts in it are not imported. If `--source` itself cannot be read, it stops before writing anything.
- **One transcript that fails stops the whole import**, before the swap: SAVESELF names the file and its error type. The file is never changed; to import the others, point `--source` at a copy of the folder without it.
- **Hermes 1.1 and later limits one conversation** to 10,000 messages and 5 MB. A longer one is not imported: the command names it and counts it, the others go in, and `saveself leave --to files` still gives you all of it to read.
- **Very long sessions.** Hermes refuses to resume a session over 20,000 messages unless you run `hermes config set sessions.max_resume_messages 0`.
- **What it prints.** Counts, ids and session titles (the title your conversation had where it came from, or one made from the project name and date). Never a message of your conversations.
- **Your Claude Code folder** is only ever read.
- **Rehearsing on a copy of your whole Hermes home?** Give the copy its own identity first. A copy that keeps your real home's gateway tokens or messaging names can receive, and answer, messages meant for your real Hermes. (`--dry-run` needs no copy: it never swaps.)
