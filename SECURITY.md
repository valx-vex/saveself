# Security Policy

## Reporting a vulnerability

Use GitHub's **"Report a vulnerability"** button under the repository's Security tab. That opens a private advisory. Please do not open a public issue for a suspected vulnerability.

Include what you did, what happened, what you expected, and the commit you tested.

This is a small project with no support commitment. Expect a first answer in days, not hours.

## What SAVESELF touches

- It **reads** your Claude Code transcripts folder (`--source`). It never writes there.
- It **writes** next to your Hermes session store: a dated backup, a work copy, an import report (counts and ids only), and, at the end, the swapped-in store. It never deletes a file.
- It runs the importer with the Python your Hermes runs on, as your user. It makes no network connection.

## Threat model

SAVESELF is a local, single-user tool. It assumes your machine and your account are trusted. Your transcripts can contain anything you ever pasted into Claude Code, including secrets: once imported, they are in your Hermes session store, with the same protection as the rest of it.
