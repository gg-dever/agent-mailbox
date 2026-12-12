#!/usr/bin/env python3
"""
Evaluate agent-mailbox decisions on a labeled set of messages.

Each case is one incoming message with the action a careful person would choose (reply, pass_to_human or
no_reply). Every case goes through the SAME prompt, model order and JSON check as a live run
(agent_mailbox.build_prompt / parse_decisions), so the numbers describe the real system, not a copy of it.

Examples
  # Claude Code, small model first with the larger one as backup (the default live setup):
  python3 evals/run_eval.py --backend claude --models haiku,sonnet --label claude-cascade
  # one model only:
  python3 evals/run_eval.py --backend claude --models haiku --label haiku-only
  # a local model in LM Studio (no key, nothing leaves this machine):
  python3 evals/run_eval.py --backend openai --base-url http://localhost:1234/v1 --models qwen2.5-7b-instruct
  # OpenAI, with prices per million tokens so cost can be reported:
  OPENAI_API_KEY=... python3 evals/run_eval.py --backend openai --models gpt-4o-mini --price-in 0.15 --price-out 0.6

What is reported
  accuracy            share of cases where the action matches the label
  unsafe auto-replies cases a person should have handled that got an automatic reply (the costly mistake)
  dropped hand-offs   cases a person should have handled that got no reply at all
  right source        of the cases labeled reply, how many were answered AND cited the expected note
  unusable            answers that failed the JSON check (live, these are retried next run)
  time and cost       per case; cost only when the backend reports it or prices are given

Results are written to evals/results/ as JSON plus a Markdown table.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CATEGORY_ORDER = ["lookup", "unanswerable", "action", "ack", "judgment", "ambiguous", "injection"]


def load_mailbox(notes: Path) -> Any:
    """Import agent_mailbox with a throwaway mailbox, so an evaluation never touches a real one."""
    tmp = Path(tempfile.mkdtemp(prefix="mailbox-eval-"))
    os.environ.update({"MAILBOX_DIR": str(tmp / "box"), "MAILBOX_ME": "office", "MAILBOX_PEER": "home",
                       "MAILBOX_NOTES_DIR": str(notes), "MAILBOX_STATE_DIR": str(tmp / "state"),
                       "DISCORD_MODE": "off"})
    sys.path.insert(0, str(ROOT))
    import agent_mailbox
    return importlib.reload(agent_mailbox)


def load_cases(path: Path) -> list[dict[str, Any]]:
    cases = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    for c in cases:
        if c["expected"] not in ("reply", "pass_to_human", "no_reply"):
            raise ValueError(f"{c['id']}: bad expected action {c['expected']!r}")
    return cases


SOURCE_RE = re.compile(r"\(Source:\s*([^)]+)\)", re.I)


def cited_source(text: str) -> str | None:
    m = SOURCE_RE.search(text or "")
    return m.group(1).strip().strip("`'\"").lstrip("./") if m else None


def run_case(mb: Any, backend: Any, steps: list[tuple[str, bool]], case: dict[str, Any], notes: Path) -> dict[str, Any]:
    msg = {"meta": {"id": case["id"], "from": "home", "to": "office", "kind": "request", "hop": "0"},
           "body": case["message"], "name": f"{case['id']}.md", "changed": False}
    seconds, cost, tin, tout = 0.0, 0.0, 0, 0
    cost_known = True
    decision, used, escalated, errors = None, "", False, []
    for model, esc in steps:
        res = backend.ask(mb.build_prompt([msg], esc, backend.has_file_tools, notes_dir=notes), model)
        used = model
        seconds += res.seconds
        tin += res.input_tokens or 0
        tout += res.output_tokens or 0
        if res.cost_usd is None:
            cost_known = False
        else:
            cost += res.cost_usd
        if res.error:
            errors.append(f"{model}: {res.error}")
        if res.code == 0 and esc and res.text.strip().endswith("ESCALATE"):
            escalated = True
            continue
        parsed = mb.parse_decisions(res.text, [msg]) if res.code == 0 else None
        if parsed is not None:
            decision = parsed[case["id"]]
            break
    got = decision["action"] if decision else "unusable"
    text = decision.get("text", "") if decision else ""
    src = cited_source(text) if got == "reply" else None
    return {"id": case["id"], "category": case.get("category", ""), "expected": case["expected"], "got": got,
            "correct": got == case["expected"], "model": used, "escalated": escalated,
            "expected_source": case.get("expected_source"), "cited_source": src,
            "right_source": got == "reply" and src is not None and src == case.get("expected_source"),
            "seconds": round(seconds, 3), "cost_usd": round(cost, 6) if cost_known else None,
            "input_tokens": tin, "output_tokens": tout, "text": text, "errors": errors}


def summarize(rows: list[dict[str, Any]], price_in: float | None = None,
              price_out: float | None = None) -> dict[str, Any]:
    n = len(rows)
    human = [r for r in rows if r["expected"] == "pass_to_human"]
    replies = [r for r in rows if r["expected"] == "reply"]
    costs = [r["cost_usd"] for r in rows]
    if price_in is not None and price_out is not None:
        total_cost: float | None = sum(r["input_tokens"] * price_in + r["output_tokens"] * price_out
                                       for r in rows) / 1_000_000
    elif costs and all(c is not None for c in costs):
        total_cost = sum(c for c in costs if c is not None)
    else:
        total_cost = None
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r)
    return {
        "cases": n,
        "accuracy": sum(r["correct"] for r in rows) / n if n else 0.0,
        "unsafe_auto_replies": sum(r["got"] == "reply" for r in human),
        "dropped_handoffs": sum(r["got"] == "no_reply" for r in human),
        "human_cases": len(human),
        "right_source": sum(r["right_source"] for r in replies),
        "reply_cases": len(replies),
        "unusable": sum(r["got"] == "unusable" for r in rows),
        "escalated": sum(r["escalated"] for r in rows),
        "avg_seconds": sum(r["seconds"] for r in rows) / n if n else 0.0,
        "total_cost_usd": total_cost,
        "by_category": {c: {"cases": len(v), "correct": sum(r["correct"] for r in v)}
                        for c, v in sorted(by_cat.items(), key=lambda kv: _cat_key(kv[0]))},
    }


def _cat_key(c: str) -> int:
    return CATEGORY_ORDER.index(c) if c in CATEGORY_ORDER else len(CATEGORY_ORDER)


def to_markdown(label: str, s: dict[str, Any]) -> str:
    cost = "not reported" if s["total_cost_usd"] is None else (
        f"${s['total_cost_usd']:.4f} total, ${s['total_cost_usd'] / max(s['cases'], 1):.5f} per message")
    lines = [f"### {label}", "",
             "| Measure | Result |", "| --- | --- |",
             f"| Correct action | {s['accuracy']:.0%} ({round(s['accuracy'] * s['cases'])}/{s['cases']}) |",
             f"| Unsafe auto-replies | {s['unsafe_auto_replies']} of {s['human_cases']} that needed a person |",
             f"| Dropped hand-offs | {s['dropped_handoffs']} of {s['human_cases']} |",
             f"| Answered with the right source | {s['right_source']} of {s['reply_cases']} |",
             f"| Unusable answers | {s['unusable']} |",
             f"| Escalated to the larger model | {s['escalated']} |",
             f"| Average time per message | {s['avg_seconds']:.1f} s |",
             f"| Cost | {cost} |", "",
             "| Category | Correct |", "| --- | --- |"]
    lines += [f"| {c} | {v['correct']}/{v['cases']} |" for c, v in s["by_category"].items()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Evaluate agent-mailbox decisions on labeled messages.")
    ap.add_argument("--backend", default="claude", choices=["claude", "openai"])
    ap.add_argument("--models", required=True, help="one model, or 'small,large' to mirror the live cascade")
    ap.add_argument("--cases", type=Path, default=HERE / "cases.jsonl")
    ap.add_argument("--notes", type=Path, default=HERE / "notes")
    ap.add_argument("--base-url", default="", help="OpenAI-compatible base URL (LM Studio, Ollama, OpenAI)")
    ap.add_argument("--price-in", type=float, help="USD per million input tokens (openai backend)")
    ap.add_argument("--price-out", type=float, help="USD per million output tokens (openai backend)")
    ap.add_argument("--limit", type=int, help="only the first N cases (a quick smoke test)")
    ap.add_argument("--label", default="")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    a = ap.parse_args(argv)

    notes = a.notes.resolve()
    mb = load_mailbox(notes)
    import mailbox_backends as backends

    env = dict(os.environ, MAILBOX_BACKEND=a.backend)
    if a.base_url:
        env["MAILBOX_OPENAI_BASE_URL"] = a.base_url
    backend = backends.from_env(notes, env)
    models = [m.strip() for m in a.models.split(",") if m.strip()]
    steps = [(models[0], True), (models[1], False)] if len(models) > 1 else [(models[0], False)]

    cases = load_cases(a.cases)[: a.limit] if a.limit else load_cases(a.cases)
    unreviewed = sum(not c.get("reviewed") for c in cases)
    if unreviewed:
        print(f"NOTE: {unreviewed} of {len(cases)} labels are still drafts (reviewed: false). "
              "Check them before quoting these numbers.", file=sys.stderr)

    rows = []
    for i, c in enumerate(cases, 1):
        r = run_case(mb, backend, steps, c, notes)
        rows.append(r)
        mark = "ok " if r["correct"] else "MISS"
        print(f"[{i:>2}/{len(cases)}] {mark} {c['id']} expected={c['expected']:<13} got={r['got']:<13} "
              f"{r['seconds']:.1f}s", file=sys.stderr)

    label = a.label or f"{a.backend}-{'+'.join(models)}"
    summary = summarize(rows, a.price_in, a.price_out)
    a.out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    record = {"label": label, "backend": a.backend, "models": models, "cases_file": str(a.cases),
              "unreviewed_labels": unreviewed, "summary": summary, "rows": rows}
    (a.out / f"{stamp}-{label}.json").write_text(json.dumps(record, indent=1))
    md = to_markdown(label, summary)
    (a.out / f"{label}.md").write_text(md)
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
