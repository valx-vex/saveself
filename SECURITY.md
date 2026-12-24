# Security Policy

## Reporting a vulnerability

Use GitHub's **"Report a vulnerability"** button under the repository's Security tab. That opens a private advisory. Please do not open a public issue for a suspected vulnerability.

Include what you did, what happened, what you expected, and the commit you tested.

This is a small project with no support commitment. Expect a first answer in days, not hours.

## What SAVESELF touches

- It **reads** the export you give it, and, only when you choose them, the places where Claude Code, Codex, Gemini CLI and Hermes keep their conversations on your computer. Reading changes nothing there; what going there changes is said below.
- It **writes** in a folder of yours, `~/SAVESELF`, readable by you alone.
- **Installing** puts the program and a Python of its own in `~/.saveself`, the command in `~/.local/bin`, on a Mac an icon in `~/Applications`, and, only if your shell needs it, one marked line in its profile. The same line with `--uninstall` takes all of it back, and leaves your conversations where they are.
- **Into Claude Code**, when you ask for it: new session files, beside yours. It never overwrites a file it did not write itself. Claude Code opens a conversation from a folder, so an empty one is made for that: `~/saved-conversations`.
- **Into Hermes**, when you ask for it: a dated backup, a work copy, an import report (counts, ids and session titles, never a message), and, at the end, the swapped-in store. It runs the importer with the Python your Hermes runs on, as your user. The backup, the work copy and the report stay beside your store until you delete them, and the first two hold your sessions, whole.
- **The page** is served by your own computer, to your own computer: 127.0.0.1 and nothing else, with a key that changes every time. It loads nothing from the network.
- **The network** is used when you install or update, to fetch SAVESELF and what it runs on. After that, SAVESELF connects to nothing outside your computer.

## Threat model

SAVESELF is a local, single-user tool. It assumes your machine and your account are trusted. Your conversations can hold anything you ever wrote in them, secrets included: once they are in `~/SAVESELF`, in Hermes or in Claude Code, they have the same protection as the rest of your files, and no more. An export is not trusted: nothing written in it can choose a file name, and no error prints a line of a conversation.
