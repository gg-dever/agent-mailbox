"""
mailbox_backends.py: the model backends agent_mailbox.py can use.

A backend takes a prompt and a model name and returns a Result. agent_mailbox.py never talks to a model
any other way, so every backend gets the same rules, the same JSON check and the same retry behaviour.

Backends
  claude   Claude Code CLI, run read-only (Read, Glob, Grep) inside the notes folder. The model looks
           up notes itself. This is the original behaviour and the default.
  openai   Any OpenAI-compatible Chat Completions API: OpenAI itself, or a local server such as
           LM Studio or Ollama. These models get no tools at all; instead, the most relevant notes are
           found here (plain keyword search) and pasted into the prompt.

Configuration (environment variables)
  MAILBOX_BACKEND           claude | openai                                   (default: claude)
  CLAUDE_BIN                Claude Code CLI                                   (default: claude)
  MAILBOX_OPENAI_BASE_URL   API base URL                       (default: https://api.openai.com/v1)
                            LM Studio: http://localhost:1234/v1 · Ollama: http://localhost:11434/v1
  MAILBOX_OPENAI_API_KEY    API key (falls back to OPENAI_API_KEY; local servers need none)

Only the Python standard library is used.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"


@dataclass
class Result:
    """What one model run produced. `code` is 0 on success; `text` is the model's raw answer."""

    code: int
    text: str
    seconds: float = 0.0
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None       # only when the backend reports it (Claude Code does)
    error: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


class Backend(Protocol):
    name: str
    has_file_tools: bool                # True: the model reads notes itself. False: notes go in the prompt.

    def ask(self, prompt: str, model: str) -> Result: ...


# ---------------- Claude Code CLI ----------------
class ClaudeCLI:
    """Read-only Claude Code run inside the notes folder (the original behaviour)."""

    name = "claude"
    has_file_tools = True

    def __init__(self, notes_dir: Path, binary: str = "claude", timeout: int = 1200) -> None:
        self.notes_dir, self.binary, self.timeout = notes_dir, binary, timeout

    def ask(self, prompt: str, model: str) -> Result:
        cmd = [self.binary, "-p", prompt, "--model", model, "--allowedTools", "Read,Glob,Grep",
               "--output-format", "json"]
        start = time.monotonic()
        try:
            r = subprocess.run(cmd, cwd=self.notes_dir, capture_output=True, text=True, timeout=self.timeout)
        except (OSError, subprocess.SubprocessError) as e:
            return Result(1, "", time.monotonic() - start, error=f"failed to start: {e}")
        seconds = time.monotonic() - start
        out = (r.stdout or "").strip()
        text, cost, tin, tout = out, None, None, None
        # With --output-format json, Claude Code prints one JSON object whose "result" is the answer.
        # Anything else (an older CLI, a test stand-in) is treated as the plain answer.
        try:
            data = json.loads(out)
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("result"), str):
            text = data["result"].strip()
            cost = _num(data.get("total_cost_usd"))
            raw_usage = data.get("usage")
            usage = raw_usage if isinstance(raw_usage, dict) else {}
            tin, tout = _int(usage.get("input_tokens")), _int(usage.get("output_tokens"))
            if data.get("is_error"):
                return Result(1, text, seconds, tin, tout, cost, error="claude reported an error")
        return Result(r.returncode, text, seconds, tin, tout, cost,
                      error="" if r.returncode == 0 else (r.stderr or "").strip()[-300:])


# ---------------- OpenAI-compatible API ----------------
def _is_local(host: str) -> bool:
    if host in ("localhost", "host.docker.internal"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_base_url(url: str) -> str:
    """Refuse plain http to anything but this machine: notes and the API key would cross the network unencrypted."""
    p = urlparse(url)
    if p.scheme == "https" or (p.scheme == "http" and _is_local(p.hostname or "")):
        return url.rstrip("/")
    raise ValueError(f"refusing {url!r}: use https, or http only for a server on this machine")


class OpenAICompatible:
    """Chat Completions over HTTP. No tools: relevant notes are pasted into the prompt instead."""

    name = "openai"
    has_file_tools = False

    def __init__(self, base_url: str = DEFAULT_OPENAI_BASE_URL, api_key: str = "", timeout: int = 300) -> None:
        self.base_url, self.api_key, self.timeout = check_base_url(base_url), api_key, timeout

    def ask(self, prompt: str, model: str) -> Result:
        body = json.dumps({"model": model, "temperature": 0,
                           "messages": [{"role": "user", "content": prompt}]}).encode()
        headers = {"Content-Type": "application/json", "User-Agent": "agent-mailbox"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(f"{self.base_url}/chat/completions", data=body, headers=headers, method="POST")
        start = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            return Result(1, "", time.monotonic() - start, error=f"HTTP {e.code}")   # never echo headers or the key
        except (OSError, ValueError) as e:
            return Result(1, "", time.monotonic() - start, error=f"request failed: {type(e).__name__}")
        seconds = time.monotonic() - start
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            return Result(1, "", seconds, error="unexpected response shape")
        raw_usage = data.get("usage") if isinstance(data, dict) else None
        usage = raw_usage if isinstance(raw_usage, dict) else {}
        return Result(0, str(text).strip(), seconds,
                      _int(usage.get("prompt_tokens")), _int(usage.get("completion_tokens")))


def from_env(notes_dir: Path, env: dict[str, str] | None = None) -> Backend:
    """Build the backend named by MAILBOX_BACKEND."""
    env = dict(os.environ) if env is None else env
    kind = env.get("MAILBOX_BACKEND", "claude").strip().lower()
    if kind == "claude":
        return ClaudeCLI(notes_dir, env.get("CLAUDE_BIN", "claude"))
    if kind == "openai":
        return OpenAICompatible(env.get("MAILBOX_OPENAI_BASE_URL", DEFAULT_OPENAI_BASE_URL),
                                env.get("MAILBOX_OPENAI_API_KEY") or env.get("OPENAI_API_KEY", ""))
    raise ValueError(f"unknown MAILBOX_BACKEND {kind!r} (use claude or openai)")


# ---------------- notes for backends without file tools ----------------
NOTE_SUFFIXES = (".md", ".txt")
MAX_NOTE_BYTES = 200_000
MAX_NOTES_SCANNED = 2000
STOPWORDS = frozenset({
    "about", "after", "again", "also", "anything", "been", "before", "being", "could", "does", "doing",
    "done", "from", "have", "here", "into", "just", "know", "like", "make", "many", "more", "most", "much",
    "need", "only", "other", "over", "please", "same", "should", "some", "still", "such", "than", "that",
    "their", "them", "then", "there", "these", "they", "this", "those", "very", "want", "were", "what",
    "when", "where", "which", "while", "will", "with", "would", "your",
})


def keywords(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9][a-z0-9\-]{2,}", text.lower()) if w not in STOPWORDS}


def gather_notes(notes_dir: Path, query: str, max_files: int = 5, max_chars: int = 12_000,
                 exclude: tuple[Path, ...] = ()) -> str:
    """Return the notes that best match `query`, as plain text with their paths. Plain keyword overlap:
    no embeddings, no network. Hidden folders, symlinks, large files and the `exclude` folders (the mailbox
    itself, the state folder) are skipped, so the other side's messages can never pose as notes."""
    words = keywords(query)
    if not words or not notes_dir.is_dir():
        return ""
    skip = {e.resolve() for e in exclude}
    scored: list[tuple[int, str, str]] = []
    seen = 0
    for root, dirs, files in os.walk(notes_dir, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith((".", "_")) and (Path(root) / d).resolve() not in skip)
        for name in sorted(files):
            p = Path(root) / name
            if not name.endswith(NOTE_SUFFIXES) or name.startswith((".", "_")) or p.is_symlink():
                continue
            seen += 1
            if seen > MAX_NOTES_SCANNED:
                break
            try:
                if p.stat().st_size > MAX_NOTE_BYTES:
                    continue
                text = p.read_text("utf-8", "replace")
            except OSError:
                continue
            rel = p.relative_to(notes_dir).as_posix()
            hay = keywords(rel.replace("/", " ") + " " + text)
            score = len(words & hay)
            if score:
                scored.append((score, rel, text))
    scored.sort(key=lambda t: (-t[0], t[1]))
    parts, used = [], 0
    for _, rel, text in scored[:max_files]:
        chunk = f"--- note: {rel} ---\n{text.strip()}\n"
        if used + len(chunk) > max_chars:
            chunk = chunk[: max(0, max_chars - used)]
        if not chunk:
            break
        parts.append(chunk)
        used += len(chunk)
    return "\n".join(parts)


def _int(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
