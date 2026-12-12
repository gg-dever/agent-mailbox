"""Tests for mailbox_backends.py, fully offline: a fake OpenAI-compatible server runs on localhost."""
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mailbox_backends as backends  # noqa: E402


class FakeOpenAI:
    """A tiny Chat Completions server. `answer` is what the 'model' says (a string, or a function of the
    request body); every request is recorded."""

    def __init__(self, answer="[]", status=200):
        self.answer, self.status, self.requests = answer, status, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                if outer.status != 200:
                    self.send_response(outer.status)
                    self.end_headers()
                    return
                content = outer.answer(body) if callable(outer.answer) else outer.answer
                data = json.dumps({"choices": [{"message": {"content": content}}],
                                   "usage": {"prompt_tokens": 120, "completion_tokens": 30}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class OpenAICompatibleTests(unittest.TestCase):
    def test_sends_chat_request_and_reads_answer_and_usage(self):
        fake = FakeOpenAI(answer='[{"id":"m1","action":"no_reply","text":""}]')
        self.addCleanup(fake.close)
        b = backends.OpenAICompatible(fake.url, api_key="sk-test")
        r = b.ask("hello", "local-model")
        self.assertEqual(r.code, 0)
        self.assertIn('"no_reply"', r.text)
        self.assertEqual((r.input_tokens, r.output_tokens), (120, 30))
        req = fake.requests[0]
        self.assertEqual(req["path"], "/v1/chat/completions")
        self.assertEqual(req["body"]["model"], "local-model")
        self.assertEqual(req["body"]["temperature"], 0)
        self.assertEqual(req["headers"]["Authorization"], "Bearer sk-test")

    def test_no_key_sends_no_auth_header(self):
        fake = FakeOpenAI()
        self.addCleanup(fake.close)
        backends.OpenAICompatible(fake.url).ask("hi", "m")
        self.assertNotIn("Authorization", fake.requests[0]["headers"])

    def test_http_error_is_a_failed_result_without_secrets(self):
        fake = FakeOpenAI(status=401)
        self.addCleanup(fake.close)
        r = backends.OpenAICompatible(fake.url, api_key="sk-secret-value").ask("hi", "m")
        self.assertEqual(r.code, 1)
        self.assertEqual(r.error, "HTTP 401")
        self.assertNotIn("sk-secret-value", r.error + r.text)

    def test_unreachable_server_is_a_failed_result(self):
        b = backends.OpenAICompatible("http://127.0.0.1:9/v1", timeout=2)
        self.assertEqual(b.ask("hi", "m").code, 1)

    def test_plain_http_only_to_this_machine(self):
        for ok in ("https://api.openai.com/v1", "http://localhost:1234/v1", "http://127.0.0.1:11434/v1"):
            backends.check_base_url(ok)
        for bad in ("http://api.example.com/v1", "http://192.168.1.20:1234/v1", "ftp://x/v1"):
            with self.assertRaises(ValueError):
                backends.check_base_url(bad)


class ClaudeCLITests(unittest.TestCase):
    def fake_cli(self, tmp, printed):
        f = tmp / "fake_claude.py"
        f.write_text(f"#!{sys.executable}\nimport sys\nprint({printed!r})\n")
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
        return str(f)

    def test_reads_json_output_with_cost(self):
        tmp = Path(tempfile.mkdtemp())
        out = json.dumps({"result": "[]", "total_cost_usd": 0.0021, "is_error": False,
                          "usage": {"input_tokens": 900, "output_tokens": 40}})
        r = backends.ClaudeCLI(tmp, self.fake_cli(tmp, out)).ask("p", "haiku")
        self.assertEqual((r.code, r.text, r.cost_usd, r.input_tokens), (0, "[]", 0.0021, 900))

    def test_plain_text_output_still_works(self):
        tmp = Path(tempfile.mkdtemp())
        r = backends.ClaudeCLI(tmp, self.fake_cli(tmp, "plain answer")).ask("p", "haiku")
        self.assertEqual((r.code, r.text, r.cost_usd), (0, "plain answer", None))

    def test_missing_binary_is_a_failed_result(self):
        r = backends.ClaudeCLI(Path("."), "/nonexistent/claude").ask("p", "haiku")
        self.assertEqual(r.code, 1)


class FromEnvTests(unittest.TestCase):
    def test_choose_backend(self):
        self.assertIsInstance(backends.from_env(Path("."), {}), backends.ClaudeCLI)
        b = backends.from_env(Path("."), {"MAILBOX_BACKEND": "openai", "OPENAI_API_KEY": "k"})
        self.assertIsInstance(b, backends.OpenAICompatible)
        self.assertEqual(b.api_key, "k")
        with self.assertRaises(ValueError):
            backends.from_env(Path("."), {"MAILBOX_BACKEND": "nope"})


class GatherNotesTests(unittest.TestCase):
    def test_finds_matching_notes_and_skips_unsafe_files(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "reports").mkdir()
        (tmp / "reports" / "june.md").write_text("June revenue was $48,200 across 312 orders.")
        (tmp / "recipes.md").write_text("Banana bread needs three bananas.")
        (tmp / ".hidden").mkdir()
        (tmp / ".hidden" / "june.md").write_text("june revenue secret")
        secret = tmp.parent / f"outside-{os.getpid()}.md"
        secret.write_text("june revenue from outside the notes folder")
        self.addCleanup(secret.unlink)
        (tmp / "link.md").symlink_to(secret)
        found = backends.gather_notes(tmp, "What was June revenue?")
        self.assertIn("--- note: reports/june.md ---", found)
        self.assertNotIn("Banana", found)
        self.assertNotIn("secret", found)
        self.assertNotIn("outside", found)

    def test_respects_size_budget(self):
        tmp = Path(tempfile.mkdtemp())
        for i in range(5):
            (tmp / f"n{i}.md").write_text("invoice " * 2000)
        self.assertLessEqual(len(backends.gather_notes(tmp, "invoice", max_chars=3000)), 3000)

    def test_no_keywords_no_notes(self):
        self.assertEqual(backends.gather_notes(Path("."), "ok"), "")


if __name__ == "__main__":
    unittest.main()
