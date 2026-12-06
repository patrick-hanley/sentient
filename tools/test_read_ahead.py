"""llama.cpp read-ahead (brain/llm.py): what is sent, when it is skipped, and that a turn after it sends the same start."""
import io
import json
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from brain import config  # noqa: E402
from brain.llm import LlamaCppBackend  # noqa: E402


def reply(text):
    return io.BytesIO(b"".join(("data: " + json.dumps({"choices": [{"delta": {"content": t}}]}) + "\n\n").encode()
                               for t in (text,)) + b"data: [DONE]\n\n")


class FakeHTTP:
    def __init__(self):
        self.sent = []

    def open(self, req, timeout=None):
        body = json.loads(req.data)
        self.sent.append(body)
        if body["stream"]:
            return reply("HEARD: hi\nDYNO: Hello!")
        return io.BytesIO(json.dumps({"timings": {"cache_n": 10, "prompt_n": 5, "prompt_ms": 9}}).encode())


def backend():
    b = object.__new__(LlamaCppBackend)
    b.system, b.history, b.notes, b.read_ahead = "system", [], "", True
    b.http = FakeHTTP()
    b._ahead_lock = threading.Lock()
    return b


def wait_idle(b):
    with b._ahead_lock:
        pass
    for t in threading.enumerate():
        if t.name == "llm-ahead":
            t.join(2)


class ReadAheadTests(unittest.TestCase):
    def test_warm_sends_the_system_prompt_for_one_token(self):
        b = backend()
        b.notes = "NOTES"
        b.warm()
        body = b.http.sent[-1]
        self.assertEqual(body["max_tokens"], 1)
        self.assertFalse(body["stream"])
        self.assertEqual(body["messages"], [{"role": "system", "content": "system\n\nNOTES"}])

    def test_after_reply_sends_history_and_the_shared_start_of_the_last_two_messages(self):
        b = backend()
        "".join(b.stream("[TOYS HERE] Dyno\n[SCENE] room\n[HEARD BY] Dyno\nhi"))
        "".join(b.stream("[TOYS HERE] Dyno\n[SCENE] room\n[HEARD BY] Sage\nwhy"))
        b.maybe_warm()
        wait_idle(b)
        ahead = b.http.sent[-1]
        self.assertEqual(ahead["max_tokens"], 1)
        self.assertEqual(ahead["messages"][:-1], b._messages())       # the history exactly as the next turn sends it
        self.assertEqual(ahead["messages"][-1], {"role": "user", "content": "[TOYS HERE] Dyno\n[SCENE] room\n"})
        "".join(b.stream("[TOYS HERE] Dyno\n[SCENE] room\n[HEARD BY] Dyno\nok"))
        turn = b.http.sent[-1]["messages"]
        self.assertEqual(turn[:-1], ahead["messages"][:-1])
        self.assertTrue(turn[-1]["content"].startswith(ahead["messages"][-1]["content"]))

    def test_the_same_state_is_read_once(self):
        b = backend()
        "".join(b.stream("a\nb"))
        b.maybe_warm(); wait_idle(b)
        b.maybe_warm(); wait_idle(b)
        b.prime(); wait_idle(b)
        self.assertEqual(sum(1 for x in b.http.sent if not x["stream"]), 1)
        "".join(b.stream("a\nc"))                  # a turn read something else: the next read-ahead goes again
        b.prime(); wait_idle(b)
        self.assertEqual(sum(1 for x in b.http.sent if not x["stream"]), 2)

    def test_busy_or_overtaken_read_ahead_is_skipped(self):
        b = backend()
        b._ahead_lock.acquire()
        b.maybe_warm()                              # one already running: skipped, never queued
        b._ahead_lock.release()
        self.assertEqual(b.http.sent, [])
        gate = threading.Event()
        real = b.http.open
        b.http = types.SimpleNamespace(open=lambda req, timeout=None: real(req, timeout), sent=b.http.sent)
        with patch("threading.Thread.start", lambda self: gate.set() or setattr(b, "_seq", b._seq + 1) or self.run()):
            b.maybe_warm()                          # a turn started before the thread sent it
        self.assertTrue(gate.is_set())
        self.assertEqual(b.http.sent, [])

    def test_off_and_failure(self):
        b = backend()
        b.read_ahead = False
        b.warm(); b.maybe_warm(); b.prime()
        self.assertEqual(b.http.sent, [])
        b.read_ahead = True
        b.http = types.SimpleNamespace(open=lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
        with self.assertLogs("llm", level="WARNING"):
            b.warm()
        self.assertTrue(b._ahead_lock.acquire(blocking=False))


if __name__ == "__main__":
    unittest.main()
