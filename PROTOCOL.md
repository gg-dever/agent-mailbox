# Message protocol

One Markdown file per message, written into the **receiver's** inbox folder (`to-<receiver>/`).
The file name is the message `id` plus `.md`. Files whose names start with `_` or `.` are ignored, so a side can keep
notes such as `_waiting.md` in the folder.

```
---
id: 20261202-2150-home-check-report     unique; also the file name without .md
from: home                              sender's name (MAILBOX_ME on that side)
to: office                              receiver's name
kind: request | reply | fyi
needs_human: false | true               true = a person must decide; never answered automatically
thread: <id of the first message in the conversation>
in_reply_to: <id being answered, or blank>
hop: 0                                  automatic replies so far in this thread
created: 2026-12-02T21:50:00-06:00
---
The message in plain words.
```

## Rules each side follows

| Incoming message | What happens | Model run? |
|---|---|---|
| `from` is this side | ignored (own message) | no |
| `to` is someone else | ignored | no |
| `kind: fyi`, or an empty `reply` | logged, notification | no |
| `needs_human: true` | handed to a person (notification) | no |
| `hop` ≥ 3, or this side already sent 3 automatic replies in the thread | thread stopped, person notified | no |
| a symlink, or not a regular file | ignored | no |
| larger than 200 KB | not read; person notified | no |
| changed less than 30 s ago | left for the next run (still syncing) | no |
| anything else | batched for the model | yes, once per batch |

A reply sets `hop` to the incoming `hop + 1`, keeps the `thread`, and sets `in_reply_to` to the incoming `id`.
When the model chooses `pass_to_human`, the reply is written with `needs_human: true`, so the other side will not
answer it automatically either.
