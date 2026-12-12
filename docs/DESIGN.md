# Design notes

Why agent-mailbox is built the way it is. Each choice below is a trade-off; the alternative is named so it is
clear what was given up.

## A synced folder, not an API

The two computers already shared a synced folder, so messages are plain Markdown files in it.

- **For:** no server, no open ports, no accounts. Works offline and catches up when sync resumes. Every message is a
  file a person can open, read and delete.
- **Against:** delivery is only as reliable as the sync tool, and there are no read receipts.

## Wait 30 seconds before reading a file

Sync tools often write a file in pieces. Reading too early can catch half a message, and the script would answer
the half. A file must be unchanged for `SETTLE_SECONDS` (30 s) before it is read.

- **Against:** every answer is at least 30 seconds late. For a mailbox between two assistants, that is fine.

## Hashes, not timestamps, decide what is new

Each message's SHA-256 hash is stored once it is handled. A file with the same name and a new hash is treated as
changed and read again, and the model is told it changed. Timestamps alone can move without the content changing
(a sync tool touching files), which would cause duplicate answers.

## Fixed rules before any model

Most messages never need a model: the side's own messages, `fyi` notes, messages marked `needs_human`, and threads
past the hop limit. Checking these in code first means:

- **It is free when idle.** No model starts unless a real question arrived.
- **The safety rules cannot be talked out of.** A message cannot convince plain Python to skip a rule.

## Small model first, larger only if needed

The small model sees every batch and may answer `ESCALATE` if the question needs real work. Only then does the
larger model run. The evaluation (`evals/run_eval.py --models small,large`) measures whether this saves money
without losing accuracy, compared with either model alone.

## The model decides; the script writes

The model returns JSON decisions and has no write access. The script validates every decision and writes the reply
files itself.

- **For:** a model cannot delete, send or edit anything, whatever a message says.
- **Against:** the model cannot do useful actions either. That is deliberate: actions go to a person.

## Fail safe: a bad answer writes nothing

If the answer is not valid JSON, misses a message, or uses an unknown action, nothing is written and nothing is
marked as read. The same messages are retried next run. A missing answer is better than a wrong one.

## Two kinds of backend

- **Claude Code CLI:** the model looks up notes itself with read-only tools. Best answers on large note folders.
- **OpenAI-compatible APIs:** OpenAI, or a local model in LM Studio or Ollama. These get no tools; the script finds
  the most relevant notes by plain keyword overlap and pastes them in. Simpler, cheaper, and with a local model
  nothing leaves the computer, but answers are limited to the notes the search finds.

The keyword search is deliberately plain (no embeddings, no extra packages), so the tool keeps working with the
Python standard library alone. Its quality is measured by the "answered with the right source" line of the
evaluation.

## Bounded by design

- **Hop limit:** at most 3 automatic replies per thread. Each side also counts its own replies, so a peer that resets
  the counter cannot keep a loop going.
- **Hourly cap:** at most 12 model runs an hour.
- **Lock file:** two runs never overlap.

## What happened in real use

> **To be written by Gage.** One real incident from running this between two office computers: what went wrong,
> how it was noticed, and what changed because of it. (This section is a placeholder on purpose: it must come from
> real use.)
