"""Kitten TTS 2 render speed on the Jetson CPU, no sound: each family and weight format, same three lines."""
import statistics as st, sys, time
texts = ["I really love big", "Wow, that is a great idea!", "I think dinosaurs are really fun to draw, and I love green ones the most."]
if sys.argv[1] == "old":
    from kittentts import KittenTTS
    runs = [("nano-0.8 int8 (live)", lambda: KittenTTS("KittenML/kitten-tts-nano-0.8-int8"), "Jasper")]
else:
    from kittenml import KittenTTS
    runs = [(f"2-{fam} {w}", (lambda fam=fam, w=w: KittenTTS(f"KittenML/kitten-tts-2-{fam}", weights=w)), None)
            for fam in ("pico", "nano", "mini") for w in ("int8", "int4")]
for name, make, voice in runs:
    try:
        m = make()
    except Exception as e:  # noqa: BLE001
        print(name, "FAILED", str(e)[:120], flush=True); continue
    gen = (lambda t: m.generate(t, voice=voice)) if voice else (lambda t: m.generate(t, language="en"))
    gen(texts[1])
    row = []
    for t in texts:
        ts = []
        for _ in range(5):
            a = time.time(); w = gen(t); ts.append(time.time() - a)
        row.append(f"{len(w)/24000:.1f}s in {st.median(ts)*1000:4.0f} ms")
    print(f"{name:22}", " | ".join(row), flush=True)
