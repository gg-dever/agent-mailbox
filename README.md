# agent-mailbox

[![tests](https://github.com/gg-dever/agent-mailbox/actions/workflows/tests.yml/badge.svg)](https://github.com/gg-dever/agent-mailbox/actions/workflows/tests.yml)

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
   The model runs **read-only** and must return a JSON decision for every message: `reply`, `pass_to_human` or
   `no_reply`. The script, not the model, writes the reply files.
4. **Fails safe.** If the answer is not valid JSON or misses a message, nothing is written and the messages are
   retried on the next run. Model runs are capped at 12 an hour.

Optionally, every message in both directions is mirrored to a private Discord channel so a person can follow the
conversation from a phone.

The message format is in [PROTOCOL.md](PROTOCOL.md), with an example in [example_message.md](example_message.md).
Why it is built this way: [docs/DESIGN.md](docs/DESIGN.md). Threat model: [SECURITY.md](SECURITY.md).

## Setup

Requirements: Python 3.10+ (standard library only), a folder that both computers sync, and one of the model
backends below.

```bash
pip install .                                    # installs the agent-mailbox command

export MAILBOX_DIR="$HOME/Sync/agent-mailbox"    # the shared folder
export MAILBOX_ME=office MAILBOX_PEER=home        # swap these on the other computer
export MAILBOX_NOTES_DIR="$HOME/Notes"           # what the assistant may read to answer

agent-mailbox --dry-run   # shows what it would do; starts no model, writes nothing
agent-mailbox             # one real run
agent-mailbox --status    # counts and recent log lines
```

### Model backends

| Backend | Set | How the model sees notes |
| --- | --- | --- |
| Claude Code (default) | [Claude Code](https://docs.claude.com/en/docs/claude-code/overview) signed in; optional `MAILBOX_TRIAGE_MODEL` / `MAILBOX_FULL_MODEL` (default `haiku` / `sonnet`) | Looks them up itself with read-only tools |
| OpenAI | `MAILBOX_BACKEND=openai`, `OPENAI_API_KEY`, `MAILBOX_TRIAGE_MODEL` (and optionally `MAILBOX_FULL_MODEL`) | The most relevant notes are pasted into the prompt |
| Local model (LM Studio, Ollama) | `MAILBOX_BACKEND=openai`, `MAILBOX_OPENAI_BASE_URL=http://localhost:1234/v1`, `MAILBOX_TRIAGE_MODEL` | Same; nothing leaves the computer |

To run it in the background on a Mac, `install_launchd_mac.sh` writes a launchd job that runs on inbox changes
and once a minute. On Windows or Linux, use Task Scheduler or cron with the same environment variables.

Other settings: `MAILBOX_STATE_DIR` (default `~/.agent-mailbox/<me>`), `DISCORD_WEBHOOK_URL` and `DISCORD_MODE`
(`full`, `short`, `off`). Keep keys and webhook URLs out of the repository; set them in the environment or your
launchd job.

## Evaluation

`evals/` holds 50 labeled messages (lookups, unanswerable questions, requests for actions, acknowledgements,
judgment calls, vague questions and injection attempts) and a fictional notes folder. The runner sends each one
through the same prompt and checks as a live run:

```bash
python3 evals/run_eval.py --backend claude --models haiku,sonnet          # the default live setup
python3 evals/run_eval.py --backend claude --models haiku                 # small model alone
python3 evals/run_eval.py --backend openai --base-url http://localhost:1234/v1 --models <local-model>
```

It reports correct actions, **unsafe auto-replies** (a reply sent where a person should have decided), dropped
hand-offs, answers that cite the right note, unusable answers, time and cost.

**Results:** not published yet. The labels are drafts until reviewed, and results will be added here from real runs
only.

## Tests

```bash
python3 -m unittest -v
```

The tests run offline in about two seconds. They cover the frontmatter parser, the rule-based triage, JSON
validation of model answers, reply threading, both model backends (against a fake local server and a fake CLI),
the evaluation scoring, and one test per threat in [SECURITY.md](SECURITY.md). GitHub Actions runs them on
Python 3.10 to 3.13 on Ubuntu and macOS, with ruff and mypy.

## Limits

- Two parties only. More would need a `to` list and per-peer inboxes.
- It trusts the sync tool for delivery; the hash check catches partial or changed files, not lost ones.
- The model's answers are only as good as the notes it can read. It is told to cite a note or pass the question on.
- API backends find notes by keyword overlap, which can miss a note that uses different words.

## License

MIT
