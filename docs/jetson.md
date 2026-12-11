# Jetson Orin Nano Super as the brain (set up Oct 30 2026)

JetPack 6.2 (L4T R36.4.3) booted from a 128 GB SD card (`jp62-orin-nano-sd-card-image.zip` from NVIDIA, written with `dd`), set up
headless over the USB-C serial console (`screen /dev/cu.usbmodem… 115200`) because there was no HDMI. A 1 TB NVMe is `/data`.

| Item | Value |
|---|---|
| Host | `sentient@sentient-jetson.local` (key auth, passwordless sudo), 192.168.2.6 on the Mac's shared ethernet |
| Power | `jetson-perf.service`: `nvpmodel -m 2` (MAXN_SUPER) + `jetson_clocks` at boot |
| Storage | NVMe ext4 at `/data` (fstab, `nofail`): repo `/data/sentient`, model `/data/models/model.litertlm`, the ears' recogniser `/data/sentient/offline/asr/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8` ([hearing](hearing.md)), llama.cpp CUDA build `/data/build`, Kitten venv `/data/bench-k312` |
| Services | `sentient-brain` (`--backend litert`, GPU, `SENTIENT_VISION=never`; dashboard `:8080`, Parent Board `:8090`), `sentient-kitten` (port 8099), `jetson-perf` |
| Fine-tune work | `/data/ft`: original weights `gemma-4-E2B-it`, its own venv, tuned models `toys-round<N>-Q4_0.gguf` (3.4 GB each), scores in `eval/` |
| Toys' network | NetworkManager hotspot `sentient-hotspot` on `wlP1p1s0` (SSID `sentient-brain`, 2.4 GHz ch 6, 10.42.0.1); the password is the private one in `firmware/toy-client/secrets.h`, not the public default |
| Toy names | `brain/data/toys.json` maps MAC → name; it is NOT auto-correct on a new brain (arrival order), so copy it from the old brain |

Install steps used: `bash tools/setup_brain.sh` (SKIP_HOTSPOT=1), then `pip install numpy opencv-python-headless webrtcvad-wheels piper-tts cryptography`
from PyPI (not in the wheelhouse), `uv venv --python 3.12 /data/bench-k312` + the KittenTTS wheel, the Gemma model from
`litert-community/gemma-4-E2B-it-litert-lm` on Hugging Face, and a CUDA llama.cpp build (`-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=87`).

## Measured (same prompts, brain system prompt; `tools/llm_bench.py`)

| | first token | first line | whole reply |
|---|---|---|---|
| Jetson LiteRT CPU | 1.14 s | 2.5 s | 5.8 s |
| **Jetson LiteRT GPU** | **0.24 s** | **0.84 s** | **2.3 s** |
| llama.cpp CUDA (llama-bench, Q4_0) | pp256 1291 tok/s | | tg 30 tok/s |

Live event turns (toy-side timestamps): first audible sample **1.06–1.09 s** after the turn starts, vs about 4 s on the Pi 5.
A real spoken-question turn was not yet measured (adds the ~0.6 s end-of-speech wait and Gemma hearing the audio).

## Trying a tuned model in the brain
The tuned models run on llama.cpp, not LiteRT. A systemd drop-in switches the service and removing it switches back:

```
# /run/systemd/system/sentient-brain.service.d/trial.conf
[Service]
Environment=SENTIENT_GGUF=/data/ft/toys-round8-Q4_0.gguf SENTIENT_LLAMA_AUDIO=1
Environment=SENTIENT_LLAMA_SERVER=/data/build/llama.cpp/build/bin/llama-server
ExecStart=
ExecStart=/data/sentient/.venv-brain/bin/python -m brain.main --backend llamacpp
```

Then `sudo systemctl daemon-reload && sudo systemctl restart sentient-brain`. The drop-in is in `/run`, so a reboot returns to
the stock model. Merging an adapter needs the brain stopped and 16 GB of temporary swap (`tools/finetune/README.md`).

## To do
Done since: spoken-question turns are timed on every turn (the dashboard's latency breakdown and the turn log, `LATENCY.md`),
and the Parent Board PIN is set on this brain. Still open: try vision on the GPU (`docs/vision.md`, Jetson to-do).

## Dec 10: making Gemma faster (`tools/speed_bench.py`, `tools/speed_run.sh`; brain stopped, nothing played)

Round 12 (Q4_0) on llama-server, the live text turn (14 child lines, 28-42 turns per setting), FIRST_PIECE_WORDS 4. "First
piece" = request sent to the first piece the voice would get. Medians; current settings measured five times (338-358 ms).

| Setting | First piece | p90 | Whole reply | Writing |
|---|---|---|---|---|
| Current (flash attention auto = on) | ~350 ms | ~510 ms | ~570 ms | 34.2 tok/s |
| Flash attention off | 636 ms | 880 | 880 | 23.7 |
| KV cache q8_0 | 382 | 527 | 590 | 32.5 |
| `-ub 128` | 358 | 449 | 562 | 34.3 |
| **`--spec-type ngram-cache`** (3 runs) | **294 / 308 / 305** | **383-487** | **468-514** | 36.5-38.1 |
| `--spec-type ngram-simple` / `ngram-mod` | 366 / 362 | 483 / 550 | 559 / 588 | 34 |
| Google's E2B MTP drafter, Q8_0 (3 runs) | 322 / 314 / 321 | 416-453 | 510-552 | 36.3-38.4 |
| MTP drafter Q4_0 | 330 | 419 | 550 | 37.5 |
| MTP + ngram-cache | 298 | 396 | 468 | 35.7 |
| Gemma 3 270M as draft | 362 | 503 | 580 | 34.2 |
| Q4_K_M / Q4_K_S | 388 / 393 | 598 / 576 | 712 / 642 | 28.6 / 29.1 |
| IQ4_NL / IQ4_XS | 361 / 464 | 552 / 672 | 592 / 822 | 33.0 / 25.1 |
| Q3_K_M | 552 | 761 | 931 | 20.7 |
| Prompt line "first sentence one to three words" | 340 | 478 | 556 | 34.3 |

- **Live since Dec 10: `--spec-type ngram-cache`** (`SENTIENT_LLAMA_SPEC`, empty = off): about 50 ms off the first piece and
  ~120 ms off the slow tail. Speculative decoding checks every guessed word with the model, so the replies are the same kind
  as before; no extra model is loaded.
- Google's MTP drafter (`ggml-org/gemma-4-E2B-it-GGUF`, `mtp-*.gguf`, in `/data/models/draft`) guesses right only ~28% of the
  time on the fine-tuned model at temperature 0.8; with ngram-cache it adds nothing. Gemma 3 270M as draft: no gain.
- Every other quantization is slower than Q4_0 on this GPU (Q4_0 has the fastest CUDA kernels); the files are all 3.2-3.4 GB
  because the per-layer embedding table dominates. Kept in `/data/ft/toys-round12-*.gguf`, f16 in `merged-round12-f16.gguf`.
- A short first sentence: the prompt line shortened it (5 -> 3 words) but saved only ~10 ms, because the first piece already
  goes after four words. Not worth a training round; not adopted.
- First text arrives ~125 ms after the request in every setting: that is reading the new turn (~75 tokens), not writing.
