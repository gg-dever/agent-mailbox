# Changelog

## 0.2.0 (unreleased)

### Added
- Model backends (`mailbox_backends.py`): Claude Code CLI, as before, or any OpenAI-compatible API
  (OpenAI, LM Studio, Ollama). Backends without file tools get the most relevant notes pasted into the prompt.
- Evaluation harness (`evals/`): 50 labeled messages, a fictional notes folder, and a runner that reports accuracy,
  unsafe auto-replies, dropped hand-offs, cited sources, time and cost.
- Threat model (`SECURITY.md`) with a test for each threat (`test_security.py`).
- Design notes (`docs/DESIGN.md`).
- `pyproject.toml`: `pip install .` installs an `agent-mailbox` command. `--version` flag.
- GitHub Actions: tests on Python 3.10 to 3.13 on Ubuntu and macOS, plus ruff and mypy.

### Changed
- Messages in the prompt are wrapped in markers with a random per-run nonce.
- This side counts its own automatic replies per thread and stops at the hop limit even if the peer resets `hop`.
- Claude Code runs with `--output-format json`, so cost and token counts are logged.
- Requires Python 3.10 or newer.

### Security
- Symlinks and non-regular files in the inbox are skipped.
- Messages over 200 KB are never read; a person is told instead.
- Model replies over 4,000 characters, or that are not text, are rejected as unusable.
- The mailbox and state folders are never searched for notes.
- Plain `http://` model servers are refused unless they run on this machine.

## 0.1.0 (2026-12-03)

- First version: mailbox script, protocol, tests and macOS installer.
