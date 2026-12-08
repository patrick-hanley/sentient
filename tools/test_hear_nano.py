"""brain/hear.py with SENTIENT_EARS_ENGINE=nano: the sidecar writes the words down; when it fails, Parakeet takes over."""
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from brain import config, hear  # noqa: E402


def speech():
    t = np.arange(16000) / 16000
    return (np.sin(2 * np.pi * 220 * t) * 8000).astype(np.int16)


class FakeNano(BaseHTTPRequestHandler):
    got = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")

    def do_POST(self):
        x = np.frombuffer(self.rfile.read(int(self.headers["Content-Length"])), dtype="<f4")
        FakeNano.got.append(x)
        b = b"Dyno, what do dinosaurs eat?"
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


class NanoEars(unittest.TestCase):
    def setUp(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeNano)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()

    def test_nano_writes_the_words(self):
        with mock.patch.object(config, "EARS_ENGINE", "nano"), mock.patch.object(config, "NANO_URL", self.url), \
                mock.patch.object(hear.Ears, "_parakeet") as pk:
            e = hear.Ears()
            self.assertTrue(e.ok and e.nano)
            pk.assert_not_called()
            self.assertEqual(e.transcribe(speech()), "Dyno, what do dinosaurs eat?")
            self.assertLessEqual(float(np.abs(FakeNano.got[-1]).max()), 1.0)     # levelled float audio, not raw int16

    def test_falls_back_to_parakeet(self):
        def fake_parakeet(self):
            self.ok, self.nano, self.rec = True, False, mock.Mock()
            self.rec.create_stream.return_value.result.text = " parakeet words "
        with mock.patch.object(config, "EARS_ENGINE", "nano"), mock.patch.object(config, "NANO_URL", self.url), \
                mock.patch.object(hear.Ears, "_parakeet", fake_parakeet):
            e = hear.Ears()
            with mock.patch.object(config, "NANO_URL", "http://127.0.0.1:9"):      # nothing listens there: the call fails
                self.assertEqual(e.transcribe(speech()), "parakeet words")
            self.assertFalse(e.nano)

    def test_missing_sidecar_uses_parakeet(self):
        with mock.patch.object(config, "EARS_ENGINE", "nano"), mock.patch.object(config, "NANO_URL", "http://127.0.0.1:9"), \
                mock.patch.object(hear.Ears, "_nano_up", return_value=False), mock.patch.object(hear.Ears, "_parakeet") as pk:
            hear.Ears()
            pk.assert_called_once()


if __name__ == "__main__":
    unittest.main()
