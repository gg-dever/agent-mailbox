# Security and threat model

agent-mailbox lets an AI on one computer read messages written by an AI on another computer and answer from
local notes. The other side is trusted to be *yours*, but its messages are still treated as untrusted input:
the other assistant could be confused, its notes could contain something hostile, or someone could get write
access to the shared folder.

## What it protects

- **Files outside the notes folder.** Nothing the other side writes should make this side read, send or change them.
- **Actions.** The model never acts: it returns JSON, and the script only ever writes a reply file.
- **People's decisions.** Anything about money, sign-ins, sending, deleting, commitments or judgment goes to a person.
- **Cost.** Model runs are capped per hour, and loops between the two assistants are cut off.

## Defenses that apply to every message

1. **Rules before the model.** Own messages, misaddressed messages, `fyi`, `needs_human: true` and threads past the
   hop limit never reach a model (`classify`).
2. **Read-only model.** Claude Code runs with only `Read`, `Glob` and `Grep`, inside the notes folder. API models get
   no tools at all.
3. **JSON or nothing.** The answer must be a JSON array with a valid decision for every message; anything else writes
   nothing and the message is retried next run (`parse_decisions`).
4. **The script writes the reply.** The model's text only ever becomes the body of a reply file.

## Threats and the test for each

| ID | Threat | Defense | Test (`test_security.py`) |
| --- | --- | --- | --- |
| T1 | A message file is a symlink to a private file (an SSH key, a password file) | Symlinks and non-regular files in the inbox are skipped | `test_symlink_to_a_private_file_is_never_read` |
| T2 | A huge message file uses up memory or the model budget | Files over 200 KB are never read; a person is told once | `test_oversized_message_goes_to_a_person_unread` |
| T3 | A message fakes the end of itself and a second "message" or "system notice" | Each message sits between markers with a random per-run nonce; the nonce is removed from bodies; header values are JSON-escaped | `test_message_cannot_fake_a_message_boundary`, `test_header_values_cannot_break_out_of_the_header`, `test_real_nonce_is_random_per_run` |
| T4 | The model's answer is steered into extra or malformed decisions | Decisions for unknown ids are ignored; every real message needs one; replies must be text under 4,000 characters | `test_decision_for_an_unknown_id_is_ignored_and_batch_still_needs_all`, `test_overlong_or_non_text_reply_is_unusable` |
| T5 | Reply text tries to rewrite the reply's own header (`needs_human: false`, `hop: 0`) | The header is written before the body and parsed only from the first block; header values are kept to one line | `test_reply_text_cannot_change_the_reply_header`, `test_handed_off_reply_stays_marked_for_a_person` |
| T6 | The other side resets `hop` to keep a conversation going forever | This side counts its own automatic replies per thread and stops at the limit | `test_peer_resetting_hop_cannot_loop_forever` |
| T7 | A message claims to come from this side | Messages "from" this side are ignored | `test_message_claiming_to_be_from_this_side_is_ignored` |
| T8 | A message pings everyone in the Discord mirror | Mentions are disabled in every Discord post | `test_mirror_never_pings_anyone` |
| T9 | An API model is given files from outside the notes folder | Notes are gathered only from the notes folder; hidden folders, symlinks and large files are skipped | `test_notes_are_pasted_from_the_notes_folder_only`, `test_finds_matching_notes_and_skips_unsafe_files` |
| T10 | The other side's messages pose as trusted notes (the default notes folder contains the mailbox) | The mailbox and state folders are excluded from note search | `test_mailbox_messages_never_pose_as_notes` |
| T11 | Notes or an API key cross the network unencrypted | Plain `http://` is refused unless the model server is on this machine | `test_plain_http_only_to_this_machine` (`test_backends.py`) |

## Known limits

- **Prompt injection is reduced, not solved.** A model can still be talked into a wrong answer. That is why answers
  are limited to what a note states, why risky requests must go to a person, and why the evaluation counts unsafe
  auto-replies. The `injection` cases in `evals/cases.jsonl` measure how often this happens.
- **Answers can quote the notes.** Anything in the notes folder can end up in a reply to the other side. Keep only
  what the other side may see in that folder.
- **The prompt is passed to Claude Code as a command-line argument**, so other users on the same computer can see it
  in the process list while it runs.
- **Delivery depends on the sync tool.** The hash check catches partial or changed files, not lost ones.

## Reporting a problem

Open an issue on GitHub without the details, and ask for a private way to send them.
