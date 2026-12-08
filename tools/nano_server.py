"""Cohere Transcribe 2 Nano sidecar: the toys' ears as an option to Parakeet (brain/hear.py, SENTIENT_EARS_ENGINE=nano).

The ONNX build (whisperian/cohere-transcribe-2.0-nano-onnx: 8-bit encoder, fp32 decoder) needs onnxruntime 1.32 and torch 2.11
(Python 3.12), which the brain's 3.10 venv cannot take, so it runs in its own venv and answers over loopback, like Kitten.
Measured Dec 7 on the 213 toy-mic recordings (docs/hearing.md): 2.0% words wrong clean (Parakeet 2.6%), 22% with one other talker
(Parakeet 50%), 0.36 s a line on 6 CPU cores, ~0.95 GB.

POST /asr, body = float32 mono 16 kHz audio in -1..1 -> the words as UTF-8 text. GET /health -> "ok". Audio stays in RAM.
    NANO_SRC=/data/nano/onnx-src NANO_DIR=/data/nano/onnx-unpacked python tools/nano_server.py 8098
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np

SRC = os.environ.get("NANO_SRC", "/data/nano/onnx-src")
DIR = Path(os.environ.get("NANO_DIR", "/data/nano/onnx-unpacked"))
THREADS = int(os.environ.get("NANO_THREADS", "4"))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8098


class Nano:
    def __init__(self):
        import onnxruntime as ort
        import torch
        from tokenizers import Tokenizer
        sys.path.insert(0, SRC)
        import transcribe
        self.tr, self.torch = transcribe, torch
        torch.set_num_threads(THREADS)
        self.cfg = json.loads((DIR / "manifest.json").read_text())
        self.sessions = []
        for stage in ("encoder", "cache_init", "decoder"):
            o = ort.SessionOptions()
            o.intra_op_num_threads, o.inter_op_num_threads = THREADS, 1
            o.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            o.enable_cpu_mem_arena = stage == "decoder"
            self.sessions.append(ort.InferenceSession(str(DIR / stage / "model.onnx"), o, providers=["CPUExecutionProvider"]))
        self.tok = Tokenizer.from_file(str(DIR / "tokenizer.json"))
        self.tables = np.fromfile(DIR / "frontend.f32", dtype="<f4")
        self.lock = threading.Lock()

    def __call__(self, x: np.ndarray) -> str:
        with self.lock, self.torch.inference_mode():
            return " ".join(self.tr.transcribe_chunk(c, self.cfg, self.tables, self.sessions, self.tok, "en", "verbatim")
                            for c in self.tr.chunks(x, self.cfg)).strip()


def main():
    nano = Nano()
    t = time.time()
    nano(np.zeros(16000, dtype=np.float32))        # the first run loads everything
    print(f"nano: ready on 127.0.0.1:{PORT}, {THREADS} threads, warm-up {time.time() - t:.2f} s", flush=True)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _reply(self, code, body):
            self.send_response(code)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._reply(200, b"ok") if self.path == "/health" else self._reply(404, b"")

        def do_POST(self):
            if self.path != "/asr":
                return self._reply(404, b"")
            x = np.frombuffer(self.rfile.read(int(self.headers.get("Content-Length", 0))), dtype="<f4")
            try:
                self._reply(200, nano(x).encode() if len(x) >= 3200 else b"")
            except Exception as e:  # noqa: BLE001
                self._reply(500, str(e).encode())

    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()


if __name__ == "__main__":
    main()
