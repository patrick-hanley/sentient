"""A toy that is asked to spell a word says the word, spells it, and says the word again: "Cat. C-A-T. Cat." (config.SPELL_BANK)

The letters come from the word as the ears wrote it, not from the model, which misspells now and then and never held this form
("C-A-T. Three little letters, and a purr!", live Nov 30). Only a word found in the system word list is spelled this way: the
ears can write a rare word or a name wrongly, and that would be spelled wrong with full confidence. Anything else is left to the
model, which is given the same form as a rule. Words that sound alike (their, there) are spelled as the ears wrote them."""
from __future__ import annotations

import re

from . import config

_TOY = r"(?:dyno|dino|dinah|sage|penny)"
_WORD = r"(?:the word )?([a-z]{2,})"
_TAIL = rf"(?: please| for me| for us| out loud| again| {_TOY})*$"
_ASK = [re.compile(p + _TAIL) for p in (
    rf"\bhow (?:do|would|does|can|could|should) (?:you|i|we|u|one|people|somebody|someone) spell {_WORD}",
    rf"\b(?:can|could|will|would) (?:you|one of you|somebody|someone) (?:please )?spell {_WORD}",
    rf"^(?:(?:hey |ok |okay )?{_TOY} )?(?:please )?spell {_WORD}",
    rf"\bhow (?:is|s) {_WORD} spell(?:ed|t)",
    rf"\b(?:what is|what s|whats|tell me|know) the spelling (?:of|for) {_WORD}",
    rf"\bhow to spell {_WORD}",
)]
# "spell it", "spell my name", "spell a hard word": no word was given, the model answers
_NOT_A_WORD = set("it that this these those them my your his her our a an the some any one something anything everything words word "
                  "things stuff me you us him names name letters well good better right wrong correctly properly out backwards with for".split())
_words: set | None = None


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", (text or "").lower().replace("'", " ")).split())


def known(word: str) -> bool:
    """The word is in the system word list. With no list on this machine every word counts."""
    global _words
    if _words is None:
        try:
            with open(config.SPELL_WORDS, encoding="utf-8", errors="ignore") as fh:
                _words = {w.strip().lower() for w in fh if w.strip().isalpha()}
        except OSError:
            _words = set()
    return not _words or word in _words


def asked(text: str) -> str | None:
    """The word the child asks a toy to spell ("How do you spell cat?", "Sage, spell because."), or None."""
    t = _norm(text)
    if "spell" not in t or len(t.split()) > 12:
        return None
    for pat in _ASK:
        m = pat.search(t)
        if m:
            w = m.group(1)
            return w if w not in _NOT_A_WORD and len(w) <= 20 and known(w) else None
    return None


def line(word: str) -> str:
    """Cat. C-A-T. Cat."""
    w = word.capitalize()
    return f"{w}. {'-'.join(word.upper())}. {w}."
