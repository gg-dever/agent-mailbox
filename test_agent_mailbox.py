"""Tests for agent_mailbox.py. Run: python3 -m unittest -v"""
import importlib
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(tmp, fake_answer=None):
    """Import agent_mailbox with a fresh temp mailbox and, optionally, a fake 'claude' that prints fake_answer."""
    env = {"MAILBOX_DIR": str(tmp / "box"), "MAILBOX_ME": "office", "MAILBOX_PEER": "home",
           "MAILBOX_NOTES_DIR": str(tmp), "MAILBOX_STATE_DIR": str(tmp / "state"), "DISCORD_MODE": "off"}
    if fake_answer is not None:
        fake = tmp / "fake_claude.py"
        fake.write_text(f"#!{sys.executable}\nprint({fake_answer!r})\n")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        env["CLAUDE_BIN"] = str(fake)
    os.environ.update(env)
    sys.path.insert(0, str(HERE))
    import agent_mailbox
    return importlib.reload(agent_mailbox)


def drop(mb, name, meta, body, age=60):
    """Write a message into this side's inbox, aged past the settle time."""
    mb.INBOX.mkdir(parents=True, exist_ok=True)
    p = mb.INBOX / name
    p.write_text("---\n" + "\n".join(f"{k}: {v}" for k, v in meta.items()) + "\n---\n" + body + "\n")
    t = time.time() - age
    os.utime(p, (t, t))
    return p


BASE = {"id": "m1", "from": "home", "to": "office", "kind": "request", "needs_human": "false",
        "thread": "m1", "in_reply_to": "", "hop": "0"}


class Rules(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.mb = load(self.tmp)

    def msg(self, **kw):
        return {"meta": {**BASE, **kw}, "body": "Is the June report in the notes?", "name": "m1.md", "changed": False}

    def test_frontmatter(self):
        meta, body = self.mb.front("---\nid: x\nkind: fyi\n---\nhello")
        self.assertEqual(meta, {"id": "x", "kind": "fyi"})
        self.assertEqual(body, "hello")

    def test_classify(self):
        c = self.mb.classify
        self.assertEqual(c(self.msg()), "auto")
        self.assertEqual(c(self.msg(**{"from": "office"})), "own")
        self.assertEqual(c(self.msg(to="someone-else")), "not_for_us")
        self.assertEqual(c(self.msg(kind="fyi")), "fyi")
        self.assertEqual(c(self.msg(needs_human="true")), "human")
        self.assertEqual(c(self.msg(hop="3")), "hop_limit")

    def test_parse_decisions_requires_every_message(self):
        batch = [self.msg()]
        ok = json.dumps([{"id": "m1", "action": "reply", "text": "Yes. (Source: reports/june.md)"}])
        self.assertIn("m1", self.mb.parse_decisions("noise " + ok + " noise", batch))
        self.assertIsNone(self.mb.parse_decisions("[]", batch))                                  # missing decision
        self.assertIsNone(self.mb.parse_decisions('[{"id":"m1","action":"delete","text":"x"}]', batch))  # bad action
        self.assertIsNone(self.mb.parse_decisions('[{"id":"m1","action":"reply","text":""}]', batch))    # empty reply
        self.assertIsNone(self.mb.parse_decisions("not json", batch))

    def test_reply_increments_hop_and_keeps_thread(self):
        p = self.mb.write_reply(self.msg(hop="1", thread="t0"), {"action": "reply", "text": "Done."})
        meta, body = self.mb.front(p.read_text())
        self.assertEqual((meta["hop"], meta["thread"], meta["in_reply_to"], meta["from"]), ("2", "t0", "m1", "office"))
        self.assertEqual(body.strip(), "Done.")


class EndToEnd(unittest.TestCase):
    def test_reply_written_and_not_repeated(self):
        tmp = Path(tempfile.mkdtemp())
        answer = json.dumps([{"id": "m1", "action": "reply", "text": "Yes, it is there. (Source: reports/june.md)"}])
        mb = load(tmp, answer)
        drop(mb, "m1.md", BASE, "Is the June report in the notes?")
        mb.process()
        replies = list(mb.OUTBOX.glob("*.md"))
        self.assertEqual(len(replies), 1)
        self.assertIn("Source: reports/june.md", replies[0].read_text())
        mb.process()                                       # same message again: already seen, no second reply
        self.assertEqual(len(list(mb.OUTBOX.glob("*.md"))), 1)

    def test_unsynced_and_human_messages_never_reach_the_model(self):
        tmp = Path(tempfile.mkdtemp())
        mb = load(tmp, "this would be an unusable answer")
        drop(mb, "fresh.md", {**BASE, "id": "fresh"}, "still syncing", age=0)   # inside settle window
        drop(mb, "h.md", {**BASE, "id": "h", "needs_human": "true"}, "Please approve the invoice.")
        mb.process()
        self.assertEqual(mb.load_state()["wakes"], [])     # no model run at all
        self.assertEqual(list(mb.OUTBOX.glob("*.md")), [])

    def test_bad_model_answer_is_retried_not_marked_seen(self):
        tmp = Path(tempfile.mkdtemp())
        mb = load(tmp, "sorry, no JSON here")
        drop(mb, "m1.md", BASE, "question")
        mb.process()
        self.assertNotIn("m1.md", mb.load_state()["seen"])
        self.assertEqual(list(mb.OUTBOX.glob("*.md")), [])


if __name__ == "__main__":
    unittest.main()
