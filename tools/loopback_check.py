#!/usr/bin/env python3
"""Check an ES8311 DAC-loopback capture from toy-client 3.11-probe (docs/private/plans/es8311-loopback.md, section 4).

  ssh <jetson> 'curl -s -XPOST "<toy>/loopprobe?secs=6&vol=100&clip=hello"; echo; curl -s <toy>/loopdump' > run.bin
  python tools/loopback_check.py run.bin [run2.bin ...]

The file is the probe's one-line reply, a newline, then int16 LE frames of (L = mic slot, R = DAC tap, X = the words the firmware
wrote to the DAC, placed at the capture index where it was queued), 16 kHz. numpy only.
Prints: R vs X lag/correlation/gain/residual, clip fractions, L vs R acoustic lag, band coherence 300 Hz..4 kHz, 64 ms NLMS ERLE.
"""
import sys
import numpy as np

FS = 16000


def load(path):
    raw = open(path, "rb").read()
    info = ""
    if raw[:2] == b"OK":
        nl = raw.index(b"\n")
        info, raw = raw[:nl].decode(), raw[nl + 1:]
    a = np.frombuffer(raw[: len(raw) // 6 * 6], "<i2").reshape(-1, 3).astype(np.float64)
    return info, a[:, 0], a[:, 1], a[:, 2]


def xcorr_peak(a, b):
    """lag (samples; positive = a is later than b) and normalised peak of the cross-correlation."""
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    c = np.fft.irfft(np.fft.rfft(a, n) * np.conj(np.fft.rfft(b, n)), n)
    c = np.concatenate([c[-(len(b) - 1):], c[: len(a)]])
    lags = np.arange(-(len(b) - 1), len(a))
    k = int(np.argmax(np.abs(c)))
    return int(lags[k]), float(c[k] / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def shift(a, lag, n):
    """a delayed by lag samples, length n (zero filled)."""
    out = np.zeros(n)
    if lag >= 0:
        m = min(n - lag, len(a))
        if m > 0: out[lag: lag + m] = a[:m]
    else:
        m = min(n, len(a) + lag)
        if m > 0: out[:m] = a[-lag: -lag + m]
    return out


def coherence(x, y, f0=300, f1=4000, nper=512):
    w = np.hanning(nper)
    sxx = syy = sxy = 0
    for i in range(0, len(x) - nper, nper // 2):
        X = np.fft.rfft(w * x[i:i + nper]); Y = np.fft.rfft(w * y[i:i + nper])
        sxx = sxx + np.abs(X) ** 2; syy = syy + np.abs(Y) ** 2; sxy = sxy + X * np.conj(Y)
    f = np.fft.rfftfreq(nper, 1 / FS)
    coh = np.abs(sxy) ** 2 / (sxx * syy + 1e-9)
    m = (f >= f0) & (f <= f1)
    return float(np.mean(coh[m]))


def nlms_erle(ref, mic, taps=1024, mu=0.5):
    w = np.zeros(taps); buf = np.zeros(taps); e_pow = d_pow = 0.0
    skip = len(mic) // 3                      # score the last two thirds, after it has converged
    for i in range(len(mic)):
        buf[1:] = buf[:-1]; buf[0] = ref[i]
        e = mic[i] - w @ buf
        w += mu * e * buf / (buf @ buf + 1e-3)
        if i >= skip: e_pow += e * e; d_pow += mic[i] ** 2
    return 10 * np.log10((d_pow + 1e-9) / (e_pow + 1e-9))


def check(path):
    info, L, R, X = load(path)
    print(f"== {path}\n{info}")
    n = len(L)
    act = np.flatnonzero(np.abs(X) > 0)
    if not len(act):
        print("X is empty: nothing was played"); return None
    t0, t1 = act[0], act[-1] + 1
    lag, rho = xcorr_peak(R - R.mean(), X)
    xs = shift(X, lag, n)                                      # X moved to where R carries it
    seg = slice(max(t0 + lag, 0), min(t1 + lag, n))
    g = float(R[seg] @ xs[seg] / (xs[seg] @ xs[seg] + 1e-9))
    res = R[seg] - g * xs[seg]
    res_db = 10 * np.log10((res @ res + 1e-9) / (R[seg] @ R[seg] + 1e-9))
    print(f"R vs X : lag {lag} samples ({lag / FS * 1000:.2f} ms) after the write call index, corr {rho:.4f}, gain {g:.3f}, residual {res_db:.1f} dB (re R)")
    print(f"R idle : rms {np.std(R[: t0 // 2]):.1f} before the clip, DC {R[: t0 // 2].mean():.1f}")
    fx = float(np.mean(np.abs(X[t0:t1]) >= 32767)) * 100
    fr = float(np.mean(np.abs(R[seg]) >= 32767)) * 100
    print(f"clipping: X at full scale {fx:.2f}% of the clip, R {fr:.2f}%")
    Lm = L - L.mean(); Rm = R - R.mean()
    lag2, rho2 = xcorr_peak(Lm[seg], Rm[seg])
    print(f"L vs R : acoustic lag {lag2} samples ({lag2 / FS * 1000:.2f} ms), corr {rho2:.3f}, coherence 0.3-4 kHz {coherence(Lm[seg], Rm[seg]):.3f}, mic rms {np.std(L[seg]):.0f} peak {np.abs(L[seg]).max():.0f}")
    print(f"NLMS 64 ms ERLE (ref R -> mic L): {nlms_erle(Rm[seg], Lm[seg]):.1f} dB")
    return lag


if __name__ == "__main__":
    lags = [check(p) for p in sys.argv[1:]]
    ok = [x for x in lags if x is not None]
    if len(ok) > 1:
        print(f"lag spread over {len(ok)} runs: {max(ok) - min(ok)} samples (pass <= 1)")
