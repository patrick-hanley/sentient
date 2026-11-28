"""First token and first whole line from the model when the child's words go in as text, with and without a HEARD line asked
for. Run on the Jetson with the brain stopped, in a folder holding v/ (the output of variants.py)."""
import sys, os, re, json, time, glob, numpy as np
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
def load(root):
    L = {}
    for f in glob.glob(f"{root}/*-meta.json"):
        for m in json.load(open(f)): L[m["id"]] = m["line"]
    return L
from brain import llm
from brain.director import system_prompt
HEAD = ("[TOYS HERE] DYNO, SAGE, PENNY (only these toys may speak)\n[SCENE] All cameras are off; a toy looks only when the child asks.\n[HEARD BY] PENNY (closest to the child).\n")
L = load("v"); ids = sorted(L)[::6]
b = llm.LiteRTBackend(system_prompt()); b.warm()
def go(prompt, wav=None):
    t = time.time(); t1 = tl = None; o = ""
    for d in b.stream(prompt, wav=wav):
        t1 = t1 or time.time() - t; o += d
        if tl is None and re.search(r"^(DYNO|SAGE|PENNY):.*[.!?\n]", o, re.M): tl = time.time() - t
    return t1, tl or time.time() - t, time.time() - t, o
R = {"text": [], "text_noheard": [], "text_noheard2": []}
for i in ids:
    b.warm(); R["text"].append(go(HEAD + f'The child said: "{L[i]}"\nReply.')[:3])
    b.warm(); r = go(HEAD + f'The child said: "{L[i]}"\nReply with the toy lines only: no HEARD line.'); R["text_noheard"].append(r[:3]); print(repr(L[i]), "->", r[3].replace("\n", " | ")[:110], flush=True)
    b.warm(); r = go(HEAD + f'HEARD: {L[i]}\nReply with the toy lines only.'); R["text_noheard2"].append(r[:3]); print("     2 ->", r[3].replace("\n", " | ")[:110], flush=True)
for k, v in R.items():
    a = np.array(v); print(f"{k:16} first token {np.median(a[:,0]):.2f}s  first line {np.median(a[:,1]):.2f}s  whole reply {np.median(a[:,2]):.2f}s  (n={len(a)})")
