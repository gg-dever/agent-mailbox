# agent-mailbox

A small, file-based message channel that lets the AI assistants on two computers talk to each other through a
folder both machines already sync. Each assistant can answer simple questions from its own notes, and anything that
needs a person goes to a person.

I built it so the Claude Code assistant on my Mac and the assistant on another office computer could pass questions
back and forth ("did the letter file arrive?", "where is the June report?") without me relaying them by hand.
This is a cleaned-up, generic version: no names, paths or accounts from that setup.

## How it works

```
 computer A                       shared synced folder                       computer B
 ──────────                       ────────────────────                       ──────────
 agent_mailbox.py  ── writes ──▶  mailbox/to-b/<id>.md  ── read by ──▶  agent_mailbox.py
 agent_mailbox.py  ◀── reads ───  mailbox/to-a/<id>.md  ◀── writes ──  agent_mailbox.py
```

Every minute (or whenever the inbox folder changes) the script:

1. **Checks the inbox for free.** It only reads file stats and SHA-256 hashes. A file must be unchanged for 30 seconds
   before it is read, because sync tools write in pieces. Messages whose hash is already recorded are skipped, and a
   message that was edited after it was read is treated as changed.
2. **Applies fixed rules before any AI runs:** ignore its own messages, only note `fyi` messages, hand
   `needs_human: true` messages to a person (desktop notification), and stop any thread that reaches 3 automatic
   replies.
3. **Wakes the model once per batch**, if anything is left. A small model goes first and can ask for a larger one.
   The model runs **read-only** (Claude Code with only `Read`, `Glob`, `Grep`) and must return a JSON decision for
   every message: `reply`, `pass_to_human` or `no_reply`. The script, not the model, writes the reply files.
4. **Fails safe.** If the answer is not valid JSON or misses a message, nothing is written and the messages are
   retried on the next run. Model runs are capped at 12 an hour.

Optionally, every message in both directions is mirrored to a private Discord channel so a person can follow the
conversation from a phone.

The message format is in [PROTOCOL.md](PROTOCOL.md), with an example in [example_message.md](example_message.md).

## Setup

Requirements: Python 3.9+ (standard library only), [Claude Code](https://docs.claude.com/en/docs/claude-code/overview)
signed in on each computer, and a folder that both computers sync.

```bash
export MAILBOX_DIR="$HOME/Sync/agent-mailbox"   # the shared folder
export MAILBOX_ME=office MAILBOX_PEER=home       # swap these on the other computer
export MAILBOX_NOTES_DIR="$HOME/Notes"           # what the assistant may read to answer

python3 agent_mailbox.py --dry-run   # shows what it would do; starts no model, writes nothing
python3 agent_mailbox.py             # one real run
python3 agent_mailbox.py --status    # counts and recent log lines
```

To run it in the background on a Mac, `install_launchd_mac.sh` writes a launchd job that runs on inbox changes
and once a minute. On Windows or Linux, use Task Scheduler or cron with the same environment variables.

Optional settings: `MAILBOX_TRIAGE_MODEL` / `MAILBOX_FULL_MODEL` (default `haiku` / `sonnet`),
`MAILBOX_STATE_DIR` (default `~/.agent-mailbox/<me>`), `DISCORD_WEBHOOK_URL` and `DISCORD_MODE` (`full`, `short`, `off`).
Keep the webhook URL out of the repository; set it in the environment or your launchd job.

## Tests

```bash
python3 -m unittest -v
```

The tests cover the frontmatter parser, the rule-based triage, JSON validation of model answers, reply threading,
and end-to-end runs with a fake `claude` binary (a reply is written exactly once; unsynced and `needs_human`
messages never reach the model; a bad answer is retried instead of being marked as read).

## Limits

- Two parties only. More would need a `to` list and per-peer inboxes.
- It trusts the sync tool for delivery; the hash check catches partial or changed files, not lost ones.
- The model's answers are only as good as the notes it can read. It is told to cite a note or pass the question on.

## License

MIT
