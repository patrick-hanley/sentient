"""Gemma 4 E2B backends.

LiteRTBackend   — LiteRT-LM (Jetson / Pi / Pixel-class). Hears the child's audio directly.
LlamaCppBackend — whisper.cpp transcribes, llama-server runs Gemma GGUF.
GenieXBackend   — VENTUNO Q: whisper transcribes, a local GenieX server runs Gemma GGUF.
Temp WAV/JPEG files are deleted by the caller after streaming and playback finish.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

from . import config, nonspeech

log = logging.getLogger("llm")


def _enter(obj):
    enter = getattr(obj, "__enter__", None)
    return (enter() or obj) if enter else obj


def _text(r) -> str:
    cs = getattr(r, "contents", None)
    if cs:
        return "".join(getattr(c, "text", "") or "" for c in cs
                       if getattr(c, "type", "text") == "text")
    content = r.get("content", []) if isinstance(r, dict) else []
    if isinstance(content, str):
        return content
    return "".join(c.get("text", "") for c in content
                   if isinstance(c, dict) and c.get("type", "text") == "text")


def _sse(response):
    """Read complete SSE events, including multi-line data and error events."""
    data = []
    for raw in response:
        line = raw.decode("utf-8").rstrip("\r\n").lstrip("\ufeff")
        if line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
        elif not line and data:
            payload, data = "\n".join(data), []
            if payload == "[DONE]":
                return
            event = json.loads(payload)
            if "error" in event:
                raise RuntimeError(f"Model stream error: {event['error']}")
            yield event
    # Do not silently accept a truncated response or add it to conversation history.
    if data and "\n".join(data) == "[DONE]":
        return
    raise RuntimeError("Model stream ended before [DONE]")


class LiteRTBackend:
    hears_audio = True
    name = "LiteRT-LM"
    _lock = threading.RLock()   # one conversation: a turn waits for a warm-up (one backend per process)
    _warming = False

    def __init__(self, system: str, gpu: bool = True):
        import litert_lm as lm
        self.lm, self.system, self.conv = lm, system, None
        self.notes = ""            # the parent's notes for the child playing (set_notes): part of the system prompt, never logged
        self.device = "gpu" if gpu else "cpu"
        lm.set_min_log_severity(lm.LogSeverity.ERROR)
        main_be = lm.Backend.GPU() if gpu else lm.Backend.CPU()
        cache = config.DATA / "litert-cache"
        cache.mkdir(parents=True, exist_ok=True)  # LiteRT-LM refuses a missing cache dir
        kw = dict(backend=main_be, audio_backend=lm.Backend.CPU(), vision_backend=main_be,
                  max_num_images=1, cache_dir=str(cache))
        t = time.time()
        try:
            self.engine = _enter(lm.Engine(str(config.MODEL_LITERT), **kw))
        except Exception as e:  # noqa: BLE001
            if not gpu:
                raise
            log.warning("GPU engine failed (%s) — retrying on CPU", e)
            self.device = "cpu"
            kw.update(backend=lm.Backend.CPU(), vision_backend=lm.Backend.CPU())
            self.engine = _enter(lm.Engine(str(config.MODEL_LITERT), **kw))
        log.info("LiteRT-LM engine ready in %.1fs", time.time() - t)
        self.new_conversation()

    spare = None      # a second conversation, system prompt already read (see _spare_up)
    _cut_t = 0.0      # when a turn was last cancelled

    @staticmethod
    def _close(conv):
        if conv is not None and hasattr(conv, "__exit__"):
            try:
                conv.__exit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass

    def _fresh(self):
        # Gemma 4 thinks by default: ~8 s of hidden reasoning per turn. Off for snappy toys.
        return _enter(self.engine.create_conversation(
            messages=[self.lm.Message.system(self.system + ("\n\n" + self.notes if self.notes else ""))],
            thinking_config=self.lm.ThinkingConfig(enable_thinking=False),
            max_output_tokens=120))

    def new_conversation(self):
        self._close(self.conv)
        self.conv = self._fresh()
        self.turns = 0

    def _read(self, conv):
        """One tiny exchange: a fresh conversation reads the system prompt (about 4 s on the Jetson), and whichever
        conversation answered last is the one the engine has at hand (0.24 s to the first word; 0.8 s for another one)."""
        send = getattr(conv, "send_message_async", None)
        for _ in (send(self.WARM) if send else (conv.send_message(self.WARM),)):
            pass

    def _take_spare(self) -> bool:
        """Swap in the conversation that has already read the system prompt (the caller holds the lock)."""
        if self.spare is None:
            return False
        self._close(self.conv)
        self.conv, self.spare, self.turns = self.spare, None, 0
        return True

    def _drop_spare(self):
        self._close(self.spare)
        self.spare = None

    def _spare_up(self):
        """Keep a second conversation ready, its system prompt read. A cancelled conversation answers nothing after, and a fresh
        one costs 3-4 s on its first message: every time a child paused mid-sentence and went on, the answer came that much
        later (live Nov 28). Afterwards the conversation in use is read once more, so it is the one the engine has at hand."""
        with self._lock:
            if self.spare is not None or self._warming:
                return
            self._warming = True
            s, t = None, time.time()
            try:
                s = self._fresh()
                self._read(s)
                self.spare, s = s, None
                self._read(self.conv)
                log.info("spare conversation ready in %.1fs", time.time() - t)
            except Exception as exc:  # noqa: BLE001 - no spare just means the old, slower path
                log.warning("spare conversation failed (%s)", exc)
                self._close(s)
            finally:
                self._warming = False

    def _swap_or_warm(self):
        """After RESET_AFTER_TURNS turns: the spare takes over (or a fresh conversation is read), then a new spare is made."""
        with self._lock:
            if self.turns < config.RESET_AFTER_TURNS:
                return
            took = self._take_spare()
            if not took:
                self.warm()
            log.info("conversation reset after %d turns: %s", config.RESET_AFTER_TURNS, "the spare takes over" if took else "a fresh one was read")
        self._spare_up()

    def _at_hand(self):
        """After a cancel: make the conversation now in use the one the engine has at hand, while the child is still talking."""
        with self._lock:
            t = time.time()
            try:
                self._read(self.conv)
                log.info("conversation at hand in %.1fs", time.time() - t)
            except Exception as exc:  # noqa: BLE001
                log.warning("conversation warm-up failed (%s)", exc)
                self.new_conversation()

    def reset_conversation(self):
        """Forget the conversation (the toys' memory of parent notes included) and start a fresh one."""
        with self._lock:
            self.new_conversation()

    def set_notes(self, notes: str):
        """The private notes go in the system prompt of a fresh conversation: read once, not again on every turn (re-sending
        them each turn cost about 1.5 s a reply and they were copied into the HEARD line, live Nov 27)."""
        with self._lock:
            self.notes = notes or ""
            self._drop_spare()                # it read the old notes
            self.new_conversation()

    # one word back: the old warm-up line ("...Reply with exactly one line: HEARD: -") got the HEARD line and then two seconds of
    # toy chatter nobody heard, every time (measured Nov 28: 3.6 s for a fresh conversation, 2.3 s with this one)
    WARM = "[EVENT] Nothing is happening. Reply with the one word OK and nothing else."

    def warm(self):
        """Start a fresh conversation and prefill the system prompt now, while nobody is waiting. A cold first turn
        measured ~10 s slower on the Pi 5 (Gemma prefills the persona prompt on the first message)."""
        with self._lock:
            self._warming = True
            try:
                self.new_conversation()
                self._read(self.conv)
                self.turns = 0
            except Exception as exc:  # noqa: BLE001 — a failed warm-up just means the next turn is cold
                log.warning("conversation warm-up failed (%s)", exc)
                self.new_conversation()
            finally:
                self._warming = False

    def maybe_warm(self):
        """Called when a reply has been written (the toys are still saying it) and after each turn: when the next turn would
        reset the conversation, do it in the background instead; and keep the spare conversation ready."""
        if self._warming or time.time() - self._cut_t < config.SPARE_AFTER_CUT_S:
            return        # a turn was just cancelled: the child is still talking and the answer comes first
        if self.turns >= config.RESET_AFTER_TURNS:
            threading.Thread(target=self._swap_or_warm, daemon=True, name="llm-warm").start()
        elif self.spare is None:
            threading.Thread(target=self._spare_up, daemon=True, name="llm-spare").start()

    def stream(self, text: str, wav: str | None = None, image: str | None = None):
        with self._lock:
            yield from self._stream(text, wav, image)

    def _stream(self, text, wav, image):
        if self.turns >= config.RESET_AFTER_TURNS:
            self.new_conversation()
        parts = []
        if wav:
            parts.append(self.lm.Content.AudioFile(absolute_path=wav))
        if image:
            img_cls = getattr(self.lm.Content, "ImageFile", None)
            if img_cls:
                parts.append(img_cls(absolute_path=image))
        parts.append(text)
        msg = self.lm.Contents.of(*parts) if len(parts) > 1 else text
        emitted = False
        for attempt in range(2):
            try:
                send_stream = getattr(self.conv, "send_message_async", None)
                chunks = send_stream(msg) if send_stream else (self.conv.send_message(msg),)
                try:
                    for chunk in chunks:
                        delta = _text(chunk)
                        if delta:
                            emitted = True
                            yield delta
                except GeneratorExit:             # the reader stopped early; an engine error below is handled as before
                    if send_stream:
                        self._abort(chunks)
                    raise
                self.turns += 1
                return
            except Exception as exc:
                self.new_conversation()
                # Retrying once speech may have been queued could duplicate an answer.
                if emitted or attempt:
                    raise
                log.warning("send failed before output (%s) — retrying with a new conversation", exc)

    def _abort(self, chunks):
        """The reader stopped early (a forced look, a barge-in, stop). The engine is still generating on its own thread and
        calls back into Python; the next message would replace that callback while it is in use and crash the process
        (SEGV/SIGILL, Nov 15). Cancel the generation and read it to its end before anyone sends again (we hold the lock)."""
        try:
            self.conv.cancel_process()
        except Exception as exc:  # noqa: BLE001
            log.warning("cancel failed (%s)", exc)
        try:
            for _ in chunks:                  # ends on the engine's CANCELLED (or final) chunk
                pass
        except Exception:  # noqa: BLE001
            pass
        close = getattr(chunks, "close", None)
        if close:
            close()
        # a cancelled conversation answers nothing after (measured on the Jetson), and a fresh one reads the whole system prompt
        # on its first message: 2-3 s on the turn after every "the child went on" (live Nov 28). The spare has read it already.
        took = self._take_spare()
        if not took:
            self.new_conversation()
        self._cut_t = time.time()
        log.info("turn cancelled: %s", "the spare conversation takes over" if took else "a fresh conversation (no spare was ready)")
        threading.Thread(target=self._at_hand, daemon=True, name="llm-warm").start()   # ...while the child is still talking

    def ask(self, text: str, wav: str | None = None, image: str | None = None) -> str:
        return "".join(self.stream(text, wav=wav, image=image))

    def complete(self, prompt: str, system: str, image: str | None = None, max_tokens: int = 200) -> str:
        """One-off, stateless call for the parent board (parse a note, read a worksheet, interpret a cue). It runs in
        its own throwaway conversation, so nothing a parent wrote ever enters the toys' conversation memory. The
        toys' conversation is closed for the duration and re-warmed in the background afterwards."""
        with self._lock:
            old, self.conv = self.conv, None
            if old is not None and hasattr(old, "__exit__"):
                try:
                    old.__exit__(None, None, None)
                except Exception:  # noqa: BLE001
                    pass
            tmp = None
            try:
                tmp = _enter(self.engine.create_conversation(
                    messages=[self.lm.Message.system(system)],
                    thinking_config=self.lm.ThinkingConfig(enable_thinking=False),
                    max_output_tokens=max_tokens))
                parts = []
                if image and getattr(self.lm.Content, "ImageFile", None):
                    parts.append(self.lm.Content.ImageFile(absolute_path=image))
                parts.append(prompt)
                msg = self.lm.Contents.of(*parts) if len(parts) > 1 else prompt
                send = getattr(tmp, "send_message_async", None)
                return "".join(_text(c) for c in (send(msg) if send else (tmp.send_message(msg),)))
            finally:
                if tmp is not None and hasattr(tmp, "__exit__"):
                    try:
                        tmp.__exit__(None, None, None)
                    except Exception:  # noqa: BLE001
                        pass
                threading.Thread(target=self.warm, daemon=True, name="llm-warm").start()   # fresh toy conversation


class LlamaCppBackend:
    hears_audio = False
    name = "llama.cpp"

    @property
    def base_url(self):
        return config.LLAMA_URL

    def request_options(self):
        return {"chat_template_kwargs": {"enable_thinking": False}}

    def __init__(self, system: str, gpu: bool = False):
        self.system, self.history, self.notes = system, [], ""
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.server = None
        # Audio straight into Gemma (the mmproj carries the audio encoder), like LiteRT-LM: no Whisper step. This is the runtime a
        # fine-tune can ship on (gemma-kids-social-model-plan.md): a LoRA adapter or a merged GGUF loads here, not in a .litertlm.
        self.hears_audio = bool(config.LLAMA_AUDIO and config.LLAMA_MMPROJ and config.MMPROJ_GGUF.exists())
        self.device = "gpu" if gpu else "cpu"
        if self.hears_audio:
            self.name = "llama.cpp (audio)" + (" + LoRA" if config.LLAMA_LORA else "")
        if not self._healthy():
            exe = config.LLAMA_SERVER or shutil.which("llama-server") or next(
                (str(x) for x in sorted(config.OFFLINE.glob("llamacpp-*/*/llama-server"))), None)
            if not exe:
                raise RuntimeError("llama-server not found (offline/llamacpp-macos-x64/ or brew)")
            cmd = [exe, "-m", str(config.MODEL_GGUF), "--port", config.LLAMA_URL.rsplit(":", 1)[1],
                   "-c", "8192" if self.hears_audio else "4096"]   # audio turns are token-heavy: 4096 filled after ~15 turns
            if config.LLAMA_MMPROJ and config.MMPROJ_GGUF.exists():
                cmd += ["--mmproj", str(config.MMPROJ_GGUF)]
            if gpu:
                cmd += ["-ngl", "99"]
                if config.LLAMA_SPEC:
                    cmd += ["--spec-type", config.LLAMA_SPEC]   # speculative decoding: same words, written faster
            if config.LLAMA_AUDIO:
                cmd += ["-np", "1", "--reasoning-budget", "0"]   # one slot keeps the system prompt cached between turns
            if config.LLAMA_LORA:
                cmd += ["--lora", config.LLAMA_LORA]
            log.info("starting %s", " ".join(cmd))
            self.server = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(240):
                if self._healthy():
                    break
                time.sleep(1)
            else:
                raise RuntimeError("llama-server did not come up")
        if not self.hears_audio:
            self._init_transcriber()

    def reset_conversation(self):
        self.history = []

    def set_notes(self, notes: str):
        """The private notes ride in the system prompt (see LiteRTBackend.set_notes)."""
        self.notes, self.history = notes or "", []

    # Reading ahead (Dec 6). llama-server has one slot and reads a prompt only from where it first differs from what the slot
    # read last. Three times that read can happen while nobody waits:
    #   warm()       at start and after a notes change: the system prompt. The first turn after either read it all, 2.4 s.
    #   maybe_warm() after each reply, while the toys say it: the history as the next turn will send it (the reply as
    #                remembered, the history after a trim). One turn in four read ~500 tokens again, 0.5 s.
    #   prime()      in the pause before a turn: the same, if nothing read it yet.
    # Each also reads the start of the next message: the lines the last two messages began with ([TOYS HERE], [SCENE]).
    # Each sends the messages a turn would send, up to that point, and asks for one token. One at a time: the slot serves one
    # request, so a read-ahead holds a turn back by whatever is left of it. A background read tried on Nov 28 once held a turn
    # 21 s (cause not found): this one is capped at LLAMA_AHEAD_TIMEOUT_S and logs every read. SENTIENT_LLAMA_READ_AHEAD=0: off.
    read_ahead = config.LLAMA_READ_AHEAD
    _ahead_lock = threading.Lock()
    _ahead_key = None       # what the slot holds after the last read-ahead; None once a turn has read something else
    _seq = 0                # turns started; a read-ahead that a turn overtook is not sent
    _prompts = ("", "")     # the last two text messages, for the start they share

    def _messages(self, content=None) -> list:
        notes = getattr(self, "notes", "")
        msgs = [{"role": "system", "content": self.system + ("\n\n" + notes if notes else "")}] + list(self.history)
        if content is not None:
            msgs.append({"role": "user", "content": content})
        return msgs

    def _head(self) -> str:
        head = []
        a, b = self._prompts
        for x, y in zip(a.splitlines(keepends=True), b.splitlines(keepends=True)):
            if x != y:
                break
            head.append(x)
        return "".join(head)

    def _ahead(self, why: str, wait: bool = False):
        if not self.read_ahead:
            return
        msgs = self._messages(self._head() or None)
        key = json.dumps(msgs)
        if key == self._ahead_key or not self._ahead_lock.acquire(timeout=config.LLAMA_AHEAD_TIMEOUT_S if wait else 0):
            return
        seq = self._seq

        def run():
            try:
                if seq != self._seq:
                    return
                t = time.time()
                body = json.dumps({"messages": msgs, "max_tokens": 1, "temperature": 0, "stream": False, **self.request_options()}).encode()
                req = urllib.request.Request(self.base_url + "/v1/chat/completions", data=body, headers={"Content-Type": "application/json"})
                with self.http.open(req, timeout=config.LLAMA_AHEAD_TIMEOUT_S) as response:
                    tm = json.load(response).get("timings") or {}
                if seq == self._seq:
                    self._ahead_key = key
                log.info("llama.cpp read ahead (%s): cache %s, read %s tokens in %.0f ms, %.0f ms in all", why, tm.get("cache_n"),
                         tm.get("prompt_n"), tm.get("prompt_ms", 0), (time.time() - t) * 1000)
            except Exception as exc:  # noqa: BLE001 - a read-ahead that fails costs the next turn the read, nothing more
                log.warning("llama.cpp read ahead (%s) failed: %s", why, exc)
            finally:
                self._ahead_lock.release()
        if wait:
            run()
        else:
            threading.Thread(target=run, daemon=True, name="llm-ahead").start()

    def warm(self):
        """The system prompt (and notes), read now. Called from its own thread at start and after a notes change."""
        self._ahead("system prompt", wait=True)

    def maybe_warm(self):
        """After a reply: the history as the next turn sends it."""
        self._ahead("after reply")

    def prime(self):
        """In the pause before a turn: whatever the reply's read-ahead did not get to."""
        self._ahead("pause")

    def _init_transcriber(self):
        """The fallback transcriber, used only when the brain's own ears (brain/hear.py) fail. Loaded on first use: it held about
        150 MB of RAM from the start for a path that ran zero times in a day (Dec 1)."""
        self.whisper = shutil.which("whisper-cli") or shutil.which("whisper-cpp")
        self.fw = None
        self._fw_lazy = not self.whisper

    def _load_fw(self):
        if getattr(self, "_fw_lazy", False) and self.fw is None:
            self._fw_lazy = False
            try:
                from faster_whisper import WhisperModel  # CPU int8, fully local
                self.fw = WhisperModel(str(config.OFFLINE / "faster-whisper-base.en"), device="cpu", compute_type="int8")
            except Exception:  # noqa: BLE001 - no fallback transcriber: the turn hears nothing rather than the brain failing
                log.exception("fallback transcriber unavailable")

    def _healthy(self) -> bool:
        try:
            with self.http.open(self.base_url + "/health", timeout=1) as response:
                return response.status == 200
        except OSError:
            return False

    def transcribe(self, wav: str) -> str:
        self._load_fw()
        if self.fw is not None:
            segs, _ = self.fw.transcribe(wav, language="en", beam_size=1, vad_filter=True,
                                         condition_on_previous_text=False)
            # drop segments Whisper itself thinks are not speech / is guessing at
            return nonspeech.clean(" ".join(s.text for s in segs if s.no_speech_prob < 0.6 and s.avg_logprob > -1.0).strip())
        if not self.whisper:
            return ""
        out = subprocess.run([self.whisper, "-m", str(config.WHISPER_MODEL), "-f", wav, "-nt", "-np", "-l", "en"],
                             capture_output=True, text=True, timeout=60).stdout
        return nonspeech.clean(" ".join(out.split()).strip())

    # stream(heard=...) starts the reply with the HEARD line already written. Off: it brought round 9's first line 0.3 s forward
    # (1.7 s against 2.0 s after the child stops) but its replies got worse in three spoken runs ("Penguins are real." to four
    # questions in a row, "Not at all." to "Did you miss me?") and 2 turns in 38 had no toy line. SENTIENT_LLAMA_PREFILL=1 to try.
    prefill_heard = config.LLAMA_PREFILL

    def stream(self, text: str, wav: str | None = None, image: str | None = None, heard: str | None = None):
        """heard: the child's words when the ears (brain/hear.py) already wrote them down. The fine-tuned models always open
        with the HEARD line (they were trained to); writing it for them saves the 0.3 s they take to copy it out (Nov 28)."""
        content = text
        opening = f"HEARD: {heard}\n" if heard else ""
        media = []
        if wav and self.hears_audio:
            with open(wav, "rb") as source:
                media.append({"type": "input_audio", "input_audio": {"data": base64.b64encode(source.read()).decode(), "format": "wav"}})
        if image:
            with open(image, "rb") as source:
                b64 = base64.b64encode(source.read()).decode()
            media.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        if media:
            content = media + [{"type": "text", "text": text}]
        self._seq += 1
        self._ahead_key = None
        if isinstance(text, str):
            self._prompts = (self._prompts[1], text)
        while True:
            msgs = self._messages(content)
            if opening:
                msgs.append({"role": "assistant", "content": opening})      # the server goes on from here
            body = json.dumps({"messages": msgs, "max_tokens": 120, "temperature": 0.8,
                               "stream": True, **self.request_options()}).encode()
            req = urllib.request.Request(self.base_url + "/v1/chat/completions", data=body,
                                         headers={"Content-Type": "application/json"})
            try:
                response = self.http.open(req, timeout=120)
                break
            except urllib.error.HTTPError as e:     # 400 = the conversation no longer fits the context: forget the older half
                if e.code != 400 or not self.history:
                    raise
                self.history = self.history[len(self.history) // 4 * 2 + 2:]
                log.info("llama.cpp: conversation too long, %d turns of history kept", len(self.history) // 2)
        parts = []
        with response:
            for event in _sse(response):
                if isinstance(event.get("timings"), dict):
                    self.last_timings = event["timings"]
                for choice in event.get("choices", []):
                    if choice.get("index", 0) != 0:
                        continue
                    reason = choice.get("finish_reason")
                    if reason and reason != "stop":
                        raise RuntimeError(f"Model reply did not complete: {reason}")
                    # The separate reasoning/tool channels are never sent to speech.
                    delta = choice.get("delta", {}).get("content")
                    if isinstance(delta, str) and delta:
                        parts.append(delta)
                        yield delta
        tm = getattr(self, "last_timings", None) or {}
        if tm:   # what the server read again (prompt_n) and kept (cache_n): a turn should read only its own new message
            log.info("llama.cpp timings: cache %s, read %s tokens in %.0f ms, wrote %s at %.1f tok/s", tm.get("cache_n"), tm.get("prompt_n"),
                     tm.get("prompt_ms", 0), tm.get("predicted_n"), tm.get("predicted_per_second", 0))
        if opening and ":" not in "".join(parts):
            # after the HEARD line it was given, the model now and then stops without a toy line (2 turns of 38, live Nov 28):
            # asked again the plain way, where it writes the HEARD line itself
            log.info("llama.cpp: no toy line after the written HEARD line (%d characters); asked again", len("".join(parts)))
            yield "\n"
            yield from self.stream(text, wav=wav, image=image)
            return
        reply = opening + re.sub(r"(?m)^<([A-Z]+)>:", r"\1:", "".join(parts))     # "<DYNO>:" is not remembered that way
        from . import safety   # a line the safety check stopped is remembered as what was said instead, never as the model wrote it
        reply = "\n".join(f"{ln.split(':', 1)[0]}: {safety.REDIRECT}" if ":" in ln and safety.check(ln.split(":", 1)[1]) else ln
                          for ln in reply.splitlines())
        if any((":" in line and not line.upper().startswith("HEARD")) or line.strip() in ("LOOK", "STOP") for line in reply.splitlines()):
            self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
            if len(self.history) >= 2 * config.RESET_AFTER_TURNS:
                # Dropping the oldest turn every turn changed the start of the prompt every turn, so the server read the whole
                # history again each time: 0.2 s to the first word became 1.0-1.3 s from the 9th turn on (measured Nov 28).
                # Now half is dropped at once, and maybe_warm() reads the shorter history while the toys talk (see _ahead).
                self.history = self.history[-config.RESET_AFTER_TURNS:]
        # else: a reply with no toy line is never remembered (seen live: one empty reply in the history and every later turn was empty too)

    def ask(self, text: str, wav: str | None = None, image: str | None = None) -> str:
        return "".join(self.stream(text, wav=wav, image=image))


class GenieXBackend(LlamaCppBackend):
    """Connect to an already running server; never silently start a CPU fallback."""
    prefill_heard = False     # not tried on that server
    read_ahead = False        # nor this
    name = "GenieX"
    device = "server-configured (verify NPU in GenieX)"

    @property
    def base_url(self):
        return config.GENIEX_URL

    def request_options(self):
        return {"model": config.GENIEX_MODEL, "enable_think": False,
                "reasoning_format": "deepseek"}

    def __init__(self, system: str):
        self.system, self.history, self.server = system, [], None
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with self.http.open(self.base_url + "/v1/models", timeout=5) as response:
                models = json.load(response)
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"GenieX is unavailable at {self.base_url}. Start 'geniex serve --compute npu' on the board.") from exc
        available = {item.get("id") for item in models.get("data", [])}
        if config.GENIEX_MODEL not in available:
            raise RuntimeError(f"GenieX model {config.GENIEX_MODEL!r} is not cached. Run 'geniex pull' or set SENTIENT_GENIEX_MODEL to an id from /v1/models.")
        self._init_transcriber()


def make_backend(kind: str, system: str, gpu: bool):
    if kind == "geniex":
        return GenieXBackend(system)
    if kind in ("auto", "litert"):
        try:
            return LiteRTBackend(system, gpu=gpu)
        except ImportError:
            if kind == "litert":
                raise
            log.warning("litert_lm not installed here — using llama.cpp fallback")
    return LlamaCppBackend(system, gpu=gpu and bool(config.LLAMA_AUDIO))
