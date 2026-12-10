"""Same prompt as the live brain with the ears on (the brain writes HEARD; the model is told not to). First piece of a reply: model's first text -> first audio rendered, FIRST_PIECE_WORDS 0 (old) vs 4. Text turns against the
live llama-server and the Kitten sidecar; nothing is played."""
import logging, statistics as st, sys, threading, time, urllib.request
sys.path.insert(0, "/data/sentient")
logging.basicConfig(level=logging.WARNING)
from brain import config
from brain.main import system_prompt
from brain.llm import LlamaCppBackend
from brain.director import ReplyLines

SAID = ["Hi Dyno!", "What is your favorite color?", "Why is the sky blue?", "Can we play a game?", "I have a dog named Max.",
        "Sage, do you like rain?", "What do penguins eat?", "Tell me a joke.", "I am sad today.", "Penny, what are you doing?",
        "How many legs does a spider have?", "Let us count to five.", "Do you remember my dog?", "Goodnight toys."]
KITTEN = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8099/"


def kitten(text):
    r = urllib.request.Request(KITTEN + "?voice=Jasper&speed=1.0", data=text.encode(), method="POST")
    return len(urllib.request.urlopen(r, timeout=20).read()) / 2 / 24000


b = LlamaCppBackend(system_prompt())
b.set_notes("firstpiece bench %d" % time.time())
b.warm()
res = {0: [], 4: []}
for rnd in range(int(sys.argv[2]) if len(sys.argv) > 2 else 2):
    for i, s in enumerate(SAID):
        words = (0, 4)[(i + rnd) % 2]
        config.FIRST_PIECE_WORDS = words
        prompt = ("[TOYS HERE] Dyno, Sage, Penny (only these toys may speak)\n[SCENE] A child's bedroom, evening.\n"
                  f"[HEARD BY] Dyno (closest to the child).\nThe child said: \"{s}\"\nReply with the toy lines only: no HEARD line.")
        got = {}

        def on_line(toy, text):
            if "piece" in got:
                return
            got["piece"], got["at"] = text, time.time()

            def render():
                got["audio_s"] = kitten(text)
                got["done"] = time.time()
            got["th"] = threading.Thread(target=render)
            got["th"].start()

        p = ReplyLines({"dyno", "sage", "penny"}, on_line, lambda h: None)
        p.feed(f"HEARD: {s}\n")      # the brain writes the HEARD line from the ears' words (director, ears first)
        wrote = []
        b.prime()
        time.sleep(0.15)
        first = None
        for d in b.stream(prompt):
            if first is None and d.strip():
                first = time.time()
            p.feed(d)
            wrote.append(d)
        p.feed("\n")
        if "HEARD" in "".join(wrote):
            print("  (the model wrote a HEARD line too)")
        if "th" not in got:
            print("no toy line:", s)
            continue
        got["th"].join()
        row = (round((got["at"] - first) * 1000), round((got["done"] - got["at"]) * 1000), round((got["done"] - first) * 1000))
        res[words].append(row)
        print(f"words={words} wait {row[0]:4d} ms  render {row[1]:4d} ms  total {row[2]:4d} ms  ({got['audio_s']:.1f} s audio) | {got['piece']}",
              flush=True)
        b.maybe_warm()
        time.sleep(1.5)
for w, rows in res.items():
    tot = sorted(r[2] for r in rows)
    print(f"FIRST_PIECE_WORDS={w}: n={len(rows)} median wait {st.median(r[0] for r in rows):.0f}  render "
          f"{st.median(r[1] for r in rows):.0f}  total {st.median(tot):.0f} ms, p90 total {tot[int(len(tot) * .9)]}")
