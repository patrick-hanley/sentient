"""UDP/HTTP link to the toy-client firmware (firmware/toy-client)."""
from __future__ import annotations

import logging
import socket
import threading
import time
import urllib.error
import urllib.request
import collections
import json
from dataclasses import dataclass, field

import numpy as np

from . import config
from .aec import AecManager, PathStore, speaker_ref, wire_to_ref
from .barge import BargeDetector
from .floor import FloorControl

log = logging.getLogger("atoms")


def ulaw_encode(pcm: np.ndarray) -> bytes:
    """int16 -> G.711 mu-law bytes (numpy; audioop is gone in Python 3.13)."""
    s = pcm.astype(np.int32)
    sign = (s < 0).astype(np.int32)
    mag = np.minimum(np.abs(s), 32635) + 0x84
    exp = np.clip(np.floor(np.log2(mag)).astype(np.int32) - 7, 0, 7)
    mant = (mag >> (exp + 3)) & 0x0F
    return (~((sign << 7) | (exp << 4) | mant) & 0xFF).astype(np.uint8).tobytes()


def encode_for_atom(pcm16k: bytes) -> tuple[bytes, str]:
    """16 kHz int16 speech -> (wire bytes, query string) per PLAY_CODEC / PLAY_RATE."""
    x = np.frombuffer(pcm16k, "<i2")
    rate = config.PLAY_RATE
    if rate != config.SAMPLE_RATE:
        n = int(len(x) * rate / config.SAMPLE_RATE)
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x.astype(np.float32)).astype(np.int16)
    if config.PLAY_CODEC == "ulaw":
        return ulaw_encode(x), f"fmt=ulaw&rate={rate}"
    return x.astype("<i2").tobytes(), f"fmt=pcm&rate={rate}"


TAIL_FRAMES = int(config.MIC_TAIL_S * 50) + 10   # 20 ms frames: the whole post-playback mic tail and a little more
MIC_RESTART_GAP_S = 0.15     # no mic packet for this long: the stream stopped and is starting again
FRAME_MS = 20            # one mic packet
MIC_RESTART_FRAMES = 2        # ...and its first 40 ms hold the restart click


@dataclass
class Atom:
    mac: str
    ip: str
    toy: str
    cam: bool = False
    last_seen: float = 0.0
    rms: float = 0.0
    pkts: int = 0
    lost: int = 0                               # mic packets missing by sequence number (UDP loss)
    last_seq: int = -1
    clock_off: float | None = None              # atom_clock - brain_monotonic at clock_ref, seconds (from SYNC/SYNCR); use off()
    clock_rate: float = 0.0                     # how fast that offset moves (the two crystals differ by tens of ppm), s per s
    clock_ref: float = 0.0
    sync_rtt: float = 9.9
    sync_samples: collections.deque = field(default_factory=lambda: collections.deque(maxlen=400))
    sync_sent: dict = field(default_factory=dict)
    hport: int = 0                              # test rigs only: HTTP port of a virtual Atom (real ones use 80)
    local_until: float = 0.0                    # the toy is playing one of its own flash clips until then (mics stay off)

    def add_sync(self, sent: float, rtt: float, atom_s: float) -> None:
        """One SYNC round trip. The offset is re-estimated from the last SYNC_WINDOW_S of pings: the ones with the shortest
        round trips (least skewed, NTP-style), with a straight line through them so the offset follows the crystals' drift.
        (Before: the single best ping EVER was kept, so the offset went stale by the drift, about 0.1 s per hour at 30 ppm.)"""
        mid = sent + rtt / 2
        self.sync_samples.append((mid, atom_s - mid, rtt))
        recent = [s for s in self.sync_samples if s[0] >= mid - config.SYNC_WINDOW_S]
        best = min(recent, key=lambda s: s[2])
        good = [s for s in recent if s[2] <= best[2] * 1.5 + 0.001]
        self.sync_rtt, self.clock_ref = best[2], mid
        if len(good) >= 8 and good[-1][0] - good[0][0] >= 30:
            t = np.array([s[0] - mid for s in good])
            rate, off = np.polyfit(t, np.array([s[1] for s in good]), 1)
            self.clock_rate, self.clock_off = float(np.clip(rate, -3e-4, 3e-4)), float(off)
        else:
            self.clock_rate, self.clock_off = 0.0, best[1]

    def off(self, now: float) -> float:
        """atom_clock - brain_monotonic at brain time `now`."""
        return self.clock_off + self.clock_rate * (now - self.clock_ref)

    @property
    def base(self) -> str:
        return f"{self.ip}:{self.hport}" if self.hport else self.ip
    flags: dict = field(default_factory=dict)   # from HELLO: fw, codec repair counters (sfix/sfail/mfix/mfail), clips
    clips: dict = field(default_factory=dict)   # clip name -> seconds, stored in the Atom's flash (firmware 3+)
    fs: tuple = (0, 0)                          # (total, used) bytes of clip storage
    tail: collections.deque = field(default_factory=lambda: collections.deque(maxlen=TAIL_FRAMES))   # mic frames of the MIC_TAIL window


class AtomHub:
    monitor = None   # brain.spectrum.Monitor, set by main
    on_imu = None    # Director sets this: called (toy, event) for 'IMU <event>' from firmware 3.5+
    play_id, on_barge, _barged, _barge_toy, _barge_frames, _barge_live = 0, None, False, None, [], frozenset()
    on_question = None
    talking = None   # class defaults so a hub built without __init__ (test doubles) still works
    aec = None       # brain.aec.AecManager: other toys' mics hear the talker, the brain subtracts it (docs/aec.md)
    mute_until = 0.0
    _suspect = None  # duck-then-confirm (config.DUCK_CONFIRM): the cut-in being checked while the talker is lowered
    _ducked = None   # the toy whose level is lowered right now
    _duck_vad = None
    """Tracks Atoms, feeds mic frames to `on_audio(toy, pcm)`, plays speech back.

    Mics are globally muted while any toy talks (+ MIC_TAIL_S) so toys never
    hear each other as "the child".
    """

    def __init__(self, on_audio, on_button=None):
        self.on_audio = on_audio
        self.on_button = on_button or (lambda toy, kind: None)
        self.on_playback = None   # Director sets this: called (toy, 'PLAYING'|'PLAYED', brain_monotonic_time)
        self.on_online = None   # main sets this: called (in a thread) when an Atom appears or moves IP
        self.atoms: dict[str, Atom] = {}
        self.by_ip: dict[str, Atom] = {}
        self.by_addr: dict[tuple, Atom] = {}   # (ip, udp port) of virtual Atoms that share one address
        self.mac_map = config.load_mac_map()
        self.mute_until = 0.0
        self.force_mute = False
        self.talking: str | None = None
        self.play_id = 0
        self.barge = BargeDetector()
        self.aec = AecManager(paths=PathStore(config.AEC_PATHS_FILE) if config.AEC_PERSIST else None) if config.AEC else None
        self.on_barge = None          # main wires the director: barge_in(toy)
        self.on_question = None       # main wires the director: asked(toy), after a toy's line that ends in a question
        self._barged = False
        self._barge_toy, self._barge_frames, self._barge_live = None, [], set()
        self._play_lock = threading.Lock()
        self.response_active = threading.Event()
        self._http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("0.0.0.0", config.BRAIN_PORT))

    def sync_clocks(self, rounds=4):
        """Send SYNC pings; Atoms answer SYNCR with their clock (firmware 3.3+; older ones ignore it)."""
        for a in list(self.atoms.values()):
            for i in range(rounds):
                key = f"{int(time.monotonic() * 1000) % 100000}{i}"
                a.sync_sent[key.encode()] = time.monotonic()
                dest = (a.ip, self.udp_port_of(a)) if a.hport else (a.ip, config.ATOM_PORT)
                self.sock.sendto(b"SYNC " + key.encode(), dest)
                time.sleep(.02)
            if len(a.sync_sent) > 32:
                a.sync_sent.clear()

    def calibrate(self, toy: str) -> bool:
        """Ask a toy to learn its upright pose from the next 2 s of stillness (firmware 3.5+)."""
        a = self.atoms.get(toy)
        if not a:
            return False
        self.sock.sendto(b"CALIB", (a.ip, self.udp_port_of(a) if a.hport else config.ATOM_PORT))
        return True

    def play_local(self, toy: str, name: str) -> bool:
        """Ask a toy to play one of its own flash clips (blocking until it ends). Used to test IMU sounds from the dashboard."""
        a = self.atoms.get(toy)
        if not a:
            return False
        dur = self._send(toy, f"http://{a.base}/playclip?name={name}", None, a.clips.get(name, 4.0), "clip " + name)
        return dur is not None

    def stop_all(self) -> None:
        for toy in list(self.atoms):
            self.stop(toy)

    def stop(self, toy: str) -> None:
        """Barge-in: cut the toy's playback at once (firmware 3.3+)."""
        a = self.atoms.get(toy)
        if a:
            self.sock.sendto(b"STOP", (a.ip, self.udp_port_of(a) if a.hport else config.ATOM_PORT))
            if self.aec is not None:
                self.aec.stopped(toy, time.monotonic())   # the reference stops where the speaker does

    def udp_port_of(self, a: Atom) -> int:
        return next((addr[1] for addr, x in self.by_addr.items() if x is a), config.ATOM_PORT)

    @property
    def floor(self) -> FloorControl:
        if "_floor" not in self.__dict__:   # lazy: test doubles build AtomHub without __init__
            self._floor = FloorControl()
        return self._floor

    def start(self):
        threading.Thread(target=self._rx, daemon=True, name="atoms-rx").start()
        threading.Thread(target=self._health_loop, daemon=True, name="atoms-health").start()

    STATUS_KEYS = {"spk_fix": "sfix", "spk_fail": "sfail", "mic_fix": "mfix", "mic_fail": "mfail", "vol": "vol",
                   "imu": "imu", "clips": "clips", "fw": "fw", "rssi": "rssi"}

    def poll_health(self, toy: str) -> dict | None:
        """Read the toy's /status and refresh its flags. Firmware 3.8+ sends HELLO only until the brain is known, so the
        codec repair/failure counters in the first HELLO go stale; this keeps the dashboard honest. A rising failure
        counter is a hardware problem (Atom <-> Voice Base contact), logged as a warning."""
        a = self.atoms.get(toy)
        if not a or self.talking == toy:
            return None
        try:
            with self._http.open(f"http://{a.base}/status", timeout=3) as r:
                st = json.loads(r.read())
        except (urllib.error.URLError, OSError, TimeoutError, ValueError):
            return None
        for k in ("spk_fail", "mic_fail"):
            old, new = int(a.flags.get(self.STATUS_KEYS[k], 0) or 0), int(st.get(k, 0) or 0)
            if new > old:
                log.warning("HARDWARE %s: %s %d -> %d (codec settings did not stick: check the Atom/Voice Base contact)",
                            toy, k, old, new)
        for k, f in self.STATUS_KEYS.items():
            if k in st:
                a.flags[f] = str(st[k])
        return st

    def _health_loop(self):
        while True:
            time.sleep(config.HEALTH_POLL_S)
            for t in self.online():
                self.poll_health(t)

    # ---------- registry ----------
    def _toy_for_mac(self, mac: str, forced: str | None = None) -> str:
        if forced in config.TOY_ORDER:   # virtual Atoms (tools/virtual_atoms.py) pick their toy; never persisted
            return forced
        if mac not in self.mac_map:
            used = set(self.mac_map.values())
            free = [t for t in config.TOY_ORDER if t not in used]
            self.mac_map[mac] = free[0] if free else f"extra{len(self.mac_map)}"
            config.save_mac_map(self.mac_map)
            log.warning("new Atom %s assigned to %s (edit %s to change)", mac, self.mac_map[mac], config.MAC_MAP_FILE)
        return self.mac_map[mac]

    def online(self) -> list[str]:
        now = time.time()
        return [t for t in config.TOY_ORDER if t in self.atoms and now - self.atoms[t].last_seen < 10]

    # ---------- duck, then confirm (config.DUCK_CONFIRM) ----------
    # A suspected cut-in used to stop the toy at once. Now the talking toy is lowered (UDP "DUCK <percent>": firmware 3.12+, a
    # non-persistent speaker volume, never the NVS-saved /volume) and the stop waits for the child to keep talking
    # (DUCK_CONFIRM_MS of speech); if the speech stops (DUCK_MISS_MS) or DUCK_WINDOW_MS passes, the level comes back ("UNDUCK").
    def _can_duck(self) -> bool:
        a = self.atoms.get(self.talking) if self.talking else None
        return bool(config.DUCK_CONFIRM and a is not None and a.flags.get("duck") == "1")

    def duck_gain(self) -> float:
        return 10 ** (config.DUCK_DB / 20)

    def _udp(self, toy: str, msg: bytes) -> None:
        a = self.atoms.get(toy)
        if a:
            self.sock.sendto(msg, (a.ip, self.udp_port_of(a) if a.hport else config.ATOM_PORT))

    def duck(self, toy: str) -> None:
        pct = max(1, min(100, round(100 * self.duck_gain() ** (1 / config.DUCK_VOL_EXP))))   # volume setting -> amplitude is a power law
        self._udp(toy, b"DUCK %d" % pct)
        self._ducked = toy
        if self.aec is not None:   # the reference follows the speaker: its leftover would otherwise be a loud phantom "child"
            self.aec.ducked(toy, time.monotonic(), self.duck_gain())
        log.info("cut-in suspected over %s: lowered to %d%% of its volume (%.0f dB), waiting up to %d ms for the child to go on",
                 toy, pct, config.DUCK_DB, config.DUCK_WINDOW_MS)

    def unduck(self, toy: str) -> None:
        if self._ducked != toy:
            return
        self._ducked = None
        self._udp(toy, b"UNDUCK")
        if self.aec is not None:
            self.aec.unducked(toy, time.monotonic())

    def _cut_in(self, listener: str, frames, cancelled: bool) -> None:
        """The detector says a child is talking over the talking toy: cut it, or (when ducking is on and the toy can do it) lower it and check."""
        if not self._can_duck():
            self._barge(listener, frames, cancelled)
            return
        last = [float(np.sqrt(np.mean(np.asarray(f, np.float32) ** 2))) for f in list(frames)[-6:]]
        self._suspect = dict(toy=listener, talker=self.talking, frames=list(frames), cancelled=cancelled, n=0, voiced=0, miss=0,
                             rms=sum(last) / max(1, len(last)))
        self.duck(self.talking)

    def _suspect_frame(self, toy: str, pcm) -> None:
        """One more mic frame while a cut-in is being checked: speech from the same mic confirms it, quiet drops it."""
        s = self._suspect
        if toy != s["toy"] or s["talker"] != self.talking:
            if s["talker"] != self.talking:   # the line ended meanwhile
                self._suspect = None
            return
        if self._duck_vad is None:
            import webrtcvad
            self._duck_vad = webrtcvad.Vad(config.VAD_AGGRESSIVENESS)
        s["frames"].append(pcm)
        s["n"] += 1
        speech = (float(np.sqrt(np.mean(np.asarray(pcm, np.float32) ** 2))) >= 0.5 * s["rms"]
                  and self._duck_vad.is_speech(np.asarray(pcm, "<i2").tobytes(), config.SAMPLE_RATE))
        s["voiced"], s["miss"] = (s["voiced"] + 1, 0) if speech else (s["voiced"], s["miss"] + 1)
        if s["voiced"] * FRAME_MS >= config.DUCK_CONFIRM_MS:
            self._suspect = None
            log.info("cut-in confirmed after %d ms: stopping %s", s["n"] * FRAME_MS, s["talker"])
            frames = s["frames"] if s["cancelled"] else s["frames"] + [pcm]   # (the loudness path hands on all but the last frame)
            self._barge(s["toy"], frames, s["cancelled"])
        elif s["miss"] * FRAME_MS >= config.DUCK_MISS_MS or s["n"] * FRAME_MS >= config.DUCK_WINDOW_MS:
            self._suspect = None
            log.info("cut-in not confirmed after %d ms: %s back to its level", s["n"] * FRAME_MS, s["talker"])
            self.unduck(s["talker"])

    def _barge(self, toy: str, frames, cancelled: bool = False) -> None:
        if cancelled:   # echo-cancelled residual from the child's true start (brain/aec.py)
            log.info("barge-in: %s heard the child over %s through the echo canceller: cutting the toy", toy, self.talking)
        else:
            log.info("barge-in: %s heard the child over %s (loudness %.1fx the leakage): cutting the toy", toy, self.talking, self.barge.max_ratio)
        self._barged, self._barge_toy, self._barge_frames = True, toy, [] if cancelled else frames
        self._barge_live = {toy}
        if cancelled:   # the speaker's mics are still gated until its /play returns: hand the child's words on now, in order
            for f in frames:
                self.on_audio(toy, f)
            try:        # ...and from the other listening toys too, each from the same moment: whichever mic the brain picks has the whole line
                for other, fr in self.aec.cut_in_others(toy, self.talking).items():
                    for f in fr:
                        self.on_audio(other, f)
                    self._barge_live.add(other)
            except Exception:  # noqa: BLE001
                log.exception("cut-in: could not hand over the other mics' start of the line")
        self.floor.human_start()
        try:
            self.on_barge(toy)
        except Exception:  # noqa: BLE001
            log.exception("barge-in handler failed")

    def muted(self) -> bool:
        now = time.time()
        return self.force_mute or now < self.mute_until or any(now < a.local_until for a in self.atoms.values())

    # ---------- receive ----------
    def _rx(self):
        while True:
            try:
                data, (ip, port) = self.sock.recvfrom(2048)
            except OSError:
                continue
            try:
                self._handle(data, ip, port)
            except Exception:  # noqa: BLE001 — one bad packet must never kill the ears
                log.exception("bad packet from %s: %r", ip, data[:40])

    def _handle(self, data: bytes, ip: str, port: int = 0):
        if True:
            now = time.time()
            if data[:1] == b"M":
                a = self.by_addr.get((ip, port)) or self.by_ip.get(ip)
                if a is None or len(data) < 5:
                    return
                # fw <3.7: 3 + 640 bytes. fw 3.7+: the same plus the capture esp_timer time (int64 us) of the first sample.
                pcm = np.frombuffer(data[3:643], "<i2") if len(data) >= 643 else np.frombuffer(data[3:], "<i2")
                cap = None
                if len(data) >= 651 and a.clock_off is not None:
                    cap = int.from_bytes(data[643:651], "little", signed=True) / 1e6 - a.off(time.monotonic())   # brain time
                if 0 < getattr(a, "last_mic", 0.0) < now - MIC_RESTART_GAP_S:   # (last_seen also counts the toy's other packets)
                    a.restart = MIC_RESTART_FRAMES
                a.last_mic = now
                if getattr(a, "restart", 0) > 0:
                    # A mic that starts again (after its toy played a clip) opens with a click: a step to about -9400 that dies away
                    # in 30 ms, twenty times a voice (measured Nov 28). Those frames are passed on as quiet.
                    a.restart -= 1
                    pcm = np.zeros(len(pcm), dtype="<i2")
                a.last_seen, a.pkts = now, a.pkts + 1
                seq = data[1] | data[2] << 8
                if a.last_seq >= 0:
                    gap = (seq - a.last_seq - 1) & 0xFFFF
                    if 0 < gap <= 50:       # larger jumps are resyncs (reboot, /play upload), not loss
                        a.lost += gap
                a.last_seq = seq
                a.rms = 0.8 * a.rms + 0.2 * float(np.sqrt(np.mean(pcm.astype(np.float32) ** 2)))
                if self.monitor is not None:   # before the mute gate: we want to hear our own toys too
                    self.monitor.add(a.toy, pcm)
                out = None
                if self.aec is not None:   # while a toy talks: the residual (its voice subtracted); else the frame as it came
                    try:
                        out = self.aec.feed(a.toy, pcm, seq, time.monotonic(), cap)
                    except Exception:  # noqa: BLE001 — a canceller bug must never silence the ears
                        log.exception("echo canceller failed; falling back to the loudness barge-in detector")
                        self.aec = None
                clean = out.pcm if out is not None and (out.cancelling or out.mag) else pcm
                if self.muted() and not self.force_mute and not self.talking and not self._barged:
                    a.tail.append(clean)        # the MIC_TAIL after a toy stops: kept, so a child who starts right away is not cut
                elif self.talking:
                    a.tail.clear()
                if not self.muted() or (self._barged and a.toy in self._barge_live):   # after a barge the mics that were handed the line's start are live at once
                    if a.tail:
                        tail, a.tail = list(a.tail), collections.deque(maxlen=TAIL_FRAMES)
                        for f in tail:
                            self.on_audio(a.toy, f)
                    if self._barge_frames and a.toy == self._barge_toy:   # the start of the interrupting speech, kept in RAM
                        frames, self._barge_frames = self._barge_frames, []
                        for f in frames[:-1]:
                            self.on_audio(a.toy, f)
                    self.on_audio(a.toy, clean)
                elif (config.BARGE_IN and self.on_barge and self.talking and a.toy != self.talking
                      and not self.force_mute and not self._barged):
                    if self._suspect is not None:   # a cut-in is being checked (the toy is lowered)
                        self._suspect_frame(a.toy, clean)
                    elif out is not None and out.cancelling:
                        if out.barge:
                            self._cut_in(a.toy, out.barge, True)
                    else:   # no usable echo model yet for this pair (first ~0.5 s of a clip, no clock sync): loudness-ratio fallback
                        frames = self.barge.feed(a.toy, pcm, self.play_id)
                        if frames:
                            self._cut_in(a.toy, frames, False)
            elif data.startswith(b"HELLO"):
                parts = data.decode(errors="replace").split()
                mac = parts[1]
                flags = dict(p.split("=", 1) for p in parts[2:] if "=" in p)
                hport = int(flags.get("hport", 0))
                toy = self._toy_for_mac(mac, flags.get("toy") if hport else None)
                a = self.atoms.get(toy)
                if a is None or a.ip != ip or a.hport != hport:
                    log.info("Atom %s (%s) online at %s %s", toy, mac, ip, flags)
                    if a is not None:
                        self.by_ip.pop(a.ip, None)
                    a = Atom(mac=mac, ip=ip, toy=toy, hport=hport)
                    self.atoms[toy] = a
                    self.by_ip[ip] = a
                    if hport:
                        self.by_addr[(ip, port)] = a
                    if self.on_online:
                        threading.Thread(target=self.on_online, args=(toy,), daemon=True, name=f"online-{toy}").start()
                a.flags = flags
                a.cam = flags.get("cam") == "1"
                a.last_seen = now
                self.sock.sendto(b"ACK", (ip, port) if hport else (ip, config.ATOM_PORT))
            elif data[:5] == b"SYNCR":
                a = self.by_addr.get((ip, port)) or self.by_ip.get(ip)
                parts = data.split()
                if a and len(parts) == 3 and (sent := a.sync_sent.pop(parts[1], None)) is not None:
                    a.add_sync(sent, time.monotonic() - sent, int(parts[2]) / 1e6)
            elif data[:3] == b"IMU":
                a = self.by_addr.get((ip, port)) or self.by_ip.get(ip)
                parts = data.decode(errors="replace").split()
                if a and len(parts) == 2:
                    if parts[1] in ("calibrated", "provisional"):
                        a.flags["imu"] = "2" if parts[1] == "calibrated" else "1"
                    elif self.on_imu:
                        self.on_imu(a.toy, parts[1])
            elif data[:7] == b"PLAYING" or data[:6] == b"PLAYED":
                a = self.by_addr.get((ip, port)) or self.by_ip.get(ip)
                parts = data.split()
                if a and self.talking is None:   # the toy is playing one of its own flash clips (IMU snore, yell...): mics stay off for it
                    # per toy and bounded (a lost PLAYED packet must not mute the house for a minute); a brain play finishing
                    # elsewhere cannot clobber it because muted() reads it separately from mute_until
                    a.local_until = time.time() + (12.0 if parts[0] == b"PLAYING" else config.MIC_TAIL_S)
                if a and self.on_playback:
                    when = time.monotonic()                       # arrival time: the fallback without a clock offset
                    if a.clock_off is not None and len(parts) == 2:
                        when = int(parts[1]) / 1e6 - a.off(when)   # the Atom's own timestamp, in brain time
                    if self.aec is not None and self.talking == a.toy:   # the brain's own clip: where it sits on the listeners' timelines
                        (self.aec.playing if parts[0] == b"PLAYING" else self.aec.played)(a.toy, when)
                    self.on_playback(a.toy, parts[0].decode(), when)
            elif data.startswith(b"BTN"):
                a = self.by_addr.get((ip, port)) or self.by_ip.get(ip)
                if a:
                    self.on_button(a.toy, data.decode().split()[-1])
            elif data.startswith(b"POWER"):      # firmware 3.15: power saving switched (also by a click on a saving toy)
                a = self.by_addr.get((ip, port)) or self.by_ip.get(ip)
                if a:
                    a.flags["eco"] = "1" if data.split()[-1] == b"save" else "0"
                    log.info("%s power saving %s", a.toy, a.flags["eco"] == "1" and "ON" or "off")

    # ---------- HTTP ----------
    def capture(self, toy: str, timeout: float = 3.0, force: bool = False) -> bytes | None:
        # force=True: the child asked the toy to look (camera policy, brain/camera.py) or a parent is enrolling: allowed mid-turn
        if config.PAUSE_CAPTURE_DURING_TURN and self.response_active.is_set() and not force:
            return None
        a = self.atoms.get(toy)
        if not a or not a.cam:
            return None
        try:
            with self._http.open(f"http://{a.base}/capture", timeout=timeout) as response:
                return response.read()
        except (urllib.error.URLError, OSError, TimeoutError):
            return None

    # ---------- clips stored on the Atom (firmware toy-client-3+) ----------
    def list_clips(self, toy: str) -> dict | None:
        """name -> seconds of audio on the Atom, or None if its firmware has no clip storage."""
        a = self.atoms.get(toy)
        if not a:
            return None
        try:
            with self._http.open(f"http://{a.base}/clips", timeout=5) as r:
                d = json.loads(r.read())
        except (urllib.error.URLError, OSError, TimeoutError, ValueError):
            return None
        if not d.get("fs"):
            return None
        # mu-law: 1 byte/sample. Empty files are leftovers of an interrupted upload: treat as missing.
        a.clips = {n: size / config.SAMPLE_RATE for n, size in d.get("clips", {}).items() if size > 0}
        a.fs = (int(d.get("total", 0)), int(d.get("used", 0)))
        return a.clips

    def set_volume(self, toy: str, vol: int) -> bool:
        """Hardware speaker volume 0..255 (0 = silent), saved on the Atom (firmware 3.2+)."""
        a = self.atoms.get(toy)
        if not a:
            return False
        vol = max(0, min(255, int(vol)))
        try:
            with self._http.open(urllib.request.Request(f"http://{a.base}/volume?v={vol}", data=b"", method="POST"),
                                 timeout=5) as r:
                r.read()
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            log.warning("volume on %s failed: %s", toy, e)
            return False
        a.flags["vol"] = str(vol)
        return True

    def set_power(self, toy: str, save: bool) -> bool:
        """Power saving on the Atom (firmware 3.15+): mic, speaker and camera off until ?save=0 or a click."""
        a = self.atoms.get(toy)
        if not a:
            return False
        try:
            with self._http.open(urllib.request.Request(f"http://{a.base}/power?save={int(save)}", data=b"", method="POST"),
                                 timeout=5) as r:
                ok = r.read().startswith(b"OK")
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            log.warning("power on %s failed: %s", toy, e)
            return False
        if ok:
            a.flags["eco"] = "1" if save else "0"
        return ok

    def clear_clips(self, toy: str) -> None:
        a = self.atoms.get(toy)
        if not a:
            return
        try:
            with self._http.open(urllib.request.Request(f"http://{a.base}/clipclear", data=b"", method="POST"), timeout=30) as r:
                r.read()
            a.clips = {}
            a.fs = (a.fs[0], 0)   # flash is empty now: don't keep judging 'storage full' by the old figure
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            log.warning("clip clear on %s failed: %s", toy, e)

    def put_clip(self, toy: str, name: str, pcm16k: bytes) -> bool:
        a = self.atoms.get(toy)
        if not a or not pcm16k:
            return False
        if a.flags.get("fw") == "toy-client-3":   # that build's web server overflows its stack on uploads
            log.warning("%s runs toy-client-3 (upload crash bug): reflash to 3.1+ before storing clips", toy)
            return False
        body = ulaw_encode(np.frombuffer(pcm16k, "<i2"))
        for attempt in range(3):   # flash erases can stall the Atom for a moment: be patient, retry
            req = urllib.request.Request(f"http://{a.base}/clip?name={name}", data=body, method="PUT",
                                         headers={"Content-Type": "application/octet-stream"})
            try:
                with self._http.open(req, timeout=30) as r:
                    r.read()
                a.clips[name] = len(body) / config.SAMPLE_RATE
                a.fs = (a.fs[0], a.fs[1] + (len(body) + 4095) // 4096 * 4096)   # LittleFS 4 KB blocks
                return True
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                log.warning("clip upload to %s failed (try %d/3): %s", toy, attempt + 1, e)
                time.sleep(2)
        return False

    def note_said(self, toy: str, text: str):
        """A toy is about to say this (RAM only): words a mic picks up while it plays are the toy's own (Director._own_voice)."""
        if not hasattr(self, "said_log"):
            self.said_log = collections.deque(maxlen=40)
        self.said_log.append((time.time(), toy, text))

    def _asked(self, toy: str) -> bool:
        """The toy's last words (noted in the last 30 s) end in a question."""
        for t, who, text in reversed(getattr(self, "said_log", ())):
            if who == toy:
                return time.time() - t < 30 and text.rstrip(" \"')").endswith("?")
        return False

    def play_line(self, toy: str, text: str, voices, **kw) -> float:
        """Fixed lines (fillers, canned scene): play from the Atom's own flash when stored there,
        otherwise synthesize and stream as usual."""
        self.note_said(toy, text)
        a = self.atoms.get(toy)
        name = voices.clip_id(toy, text)
        if a and name in a.clips:
            ref = None
            if self.aec is not None and (pcm := voices.cached(toy, text)):   # the clip's sound, as the Atom's flash holds it (mu-law)
                ref = wire_to_ref(ulaw_encode(np.frombuffer(pcm, "<i2")))
            dur = self._send(toy, f"http://{a.base}/playclip?name={name}", None, a.clips[name], "clip " + name, ref=ref, **kw)
            if dur is not None:
                return dur
            a.clips.pop(name, None)   # missing on the Atom after all: fall back
        return self.play(toy, voices.render(toy, text, persist=True), **kw)

    def _send(self, toy, url, body, dur, what, *, on_dispatch=None, raise_on_error=False, ref=None, open_mics=False):
        """POST to the Atom and wait: it replies only after its speaker has finished, so the
        reply time is the true end of speech. Returns seconds, or None if a clip was missing."""
        with self._play_lock:
            self.talking = toy
            self.play_id += 1
            self._barged, self._barge_live = False, set()
            self._suspect = None
            self.floor.agent_start(toy)
            if not open_mics:   # open_mics: a story sound (brain/story.py). The child reads on, so the other toys keep listening
                self.mute_until = max(self.mute_until, time.time() + dur + 2.0)   # (echo-cancelled; a sound has no words to mishear)
            if ref is not None and self.aec is not None:   # what the speaker will play: the other toys' mics hear it
                self.aec.begin(toy, speaker_ref(ref, self.atoms[toy].flags.get("vol") if toy in self.atoms else None), time.monotonic())
            try:
                req = urllib.request.Request(url, data=body or b"", method="POST",
                                             headers={"Content-Type": "application/octet-stream"})
                t0 = time.monotonic()
                if on_dispatch:
                    on_dispatch()
                with self._http.open(req, timeout=15 + dur) as response:
                    response.read()
                log.info("play %s: %.1fs audio (%s), done after %.1fs (%.1fs network/switch overhead)",
                         toy, dur, what, time.monotonic() - t0, time.monotonic() - t0 - dur)
            except urllib.error.HTTPError as e:
                if e.code == 404 and body is None:
                    return None
                log.warning("play to %s failed: %s", toy, e)
                if raise_on_error:
                    raise
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                log.warning("play to %s failed: %s", toy, e)
                if raise_on_error:
                    raise
            finally:
                self._suspect = None
                self.unduck(toy)   # whatever ended the line, the next one starts at the toy's own level
                if not open_mics:
                    self.mute_until = time.time() if self._barged else time.time() + config.MIC_TAIL_S   # cut by the child: listen now
                if self._barged:
                    self.floor.human_end()
                elif getattr(self, "barge", None) is not None and self.barge.max_ratio:
                    log.info("barge-in check: loudest other-mic moment was %.1fx the leakage (cut-in needs %.1fx)", self.barge.max_ratio, config.BARGE_RATIO)
                self.talking = None
                self.floor.agent_end(toy)
                if self.on_question and not self._barged and self._asked(toy):
                    try:
                        self.on_question(toy)
                    except Exception:  # noqa: BLE001
                        log.exception("question handler failed")
                if self.aec is not None:
                    for line in self.aec.finish(toy):
                        log.info(line)
        return dur

    def play(self, toy: str, pcm: bytes, *, on_dispatch=None, raise_on_error=False, open_mics=False) -> float:
        """Blocking: sends speech to `toy`, returns after it has finished playing."""
        a = self.atoms.get(toy)
        dur = len(pcm) / 2 / config.SAMPLE_RATE
        if not a or not pcm:
            log.warning("play: %s offline — line dropped", toy)
            if raise_on_error:
                raise RuntimeError(f"{toy} is offline or its audio is empty")
            return 0.0
        body, query = encode_for_atom(pcm)
        ref = wire_to_ref(body, config.PLAY_CODEC if config.PLAY_CODEC == "ulaw" else "pcm", config.PLAY_RATE) if self.aec is not None else None
        if config.PLAY_LEAD_MS > 0:      # firmware 3.13+: playback starts once this much has arrived (older firmware ignores it)
            query += f"&lead={config.PLAY_LEAD_MS}"
        self._send(toy, f"http://{a.base}/play?{query}", body, dur, f"{len(body) // 1024} KB {query}",
                   on_dispatch=on_dispatch, raise_on_error=raise_on_error, ref=ref, open_mics=open_mics)
        return dur
