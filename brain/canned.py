"""Scripted toy conversation. Works with no LLM at all (pre-rendered voices)."""
import re

_MEET = [
    ("dyno", "Rawr! Hi! I'm Dyno the dinosaur! Welcome to our little learning party!"),
    ("penny", "I'm Penny the penguin! Imagine numbers wearing party hats. Even multiplication can have a giggle!"),
    ("sage", "I'm Sage. Let's try three groups of four. Four, eight, twelve!"),
    ("dyno", "So three times four is twelve. Rawr! A whole parade of numbers!"),
    ("penny", "Twelve! In my imagination, each number gets a tiny dancing hat."),
    ("sage", "Now a story puzzle for Dyno: which house stayed standing in the Three Little Pigs?"),
    ("dyno", "The brick house! The wolf couldn't blow it down."),
    ("penny", "I'd imagine a tiny library inside, with books small enough for piglet paws!"),
    ("sage", "What a lovely make-believe library. Let's spell the word book: B-O-O-K."),
    ("dyno", "B-O-O-K! Four letters, and two of them are O."),
    ("penny", "Those two O letters look like round little glasses. What a well-dressed word!"),
    ("sage", "Your turn, friend! Would you like a spelling game, a math puzzle, or a story?"),
]

_SPELLING = [
    ("sage", "Let's have a spelling bee! Penny, can you spell cat?"),
    ("penny", "C, A, T. Cat! Like a fluffy cloud with whiskers!"),
    ("dyno", "Rawr! My turn! Dog is spelled D, O, G!"),
    ("sage", "Wonderful! Now it's your turn, friend. Can you spell sun?"),
    ("penny", "I'll cheer for you! What letter does sun start with?"),
    ("dyno", "You're a super speller! Rawr!"),
]

_PLANETS = [
    ("dyno", "Rawr! Did you know Jupiter is the biggest planet?"),
    ("penny", "Jupiter is so big that more than a thousand Earths could fit inside!"),
    ("sage", "And Mercury is the planet closest to the Sun."),
    ("dyno", "Neptune is very far from the Sun, so it is super cold!"),
    ("penny", "Like a giant, faraway snow globe!"),
    ("sage", "Which planet would you like to visit, friend?"),
]

# Scripted scenes (dashboard buttons; long-press a toy plays the first). Each toy's lines are
# stored on that toy as clips, so a scene plays without speech synthesis or audio over Wi-Fi.
SCENES = {"Meet the toys": _MEET, "Spelling bee": _SPELLING, "Planets": _PLANETS}
SCENE = _MEET   # default scene

FILLERS = {
    # Words only (Nov 27): "Rawr!" and "Hee hee!" played a recorded roar or giggle before nearly every reply.
    "dyno": ["Good one!", "Let me think!"],
    "sage": ["Hmm, let me think about that.", "I hear you. Let me think."],   # longer and clearer: the short ones came out as "...think"
    "penny": ["Oh, nice!", "Let me see."],
}

# Openers (Dec 10): a short sound the toy makes from its own flash right after the child stops, in about one turn in three
# (config.OPENER_RATE), so the first sound comes ~0.6 s after the child instead of ~1.4 s; the answer follows straight on.
# Neutral only: "Ooh!" or "Yay" would be wrong before a sad answer. Half the time, when it fits, the toy instead repeats the
# child's last word as a question ("Max?"): echo_word below.
OPENERS = {   # each under ~0.9 s spoken (Dec 10 renders): the answer waits for the opener to end, so two-word ones cost time
    "dyno": ["Hmm,", "Well,", "So,", "Oh,", "Right,", "Huh,", "Ah,", "Hmm, hmm,"],
    "sage": ["Hmm.", "Well,", "So,", "Ah,", "Right,", "Oh,"],
    "penny": ["Um,", "Okay,", "Well,", "Oh,", "Hmm,", "So,", "Uh-huh,", "Ah,"],
}

# Last words not worth repeating back: small words, time words, and words that only make sense inside the sentence.
_NO_ECHO = set("""a an the and or but so to of in on at by for with from up down out off over into it its it's this that these
those there here then than me my mine you your yours he him his she her hers we us our they them their i i'm im is are was were be
been am do does did done have has had can could will would should may might must not no yes yeah yep nope okay ok please thanks
thank too very really just now today tonight tomorrow yesterday later soon again also still yet ever never always sometimes
much many more most some any all every one ones thing things stuff something nothing everything anything what who why how when
where which whose if because like as well um uh oh hmm hi hello hey bye goodbye goodnight night morning dyno dino sage penny
toys toy guys""".split())
# Words that mean the child may be upset or hurt: no echo then, the answer comes straight (a "Hurt?" would sound flippant).
_TENDER = re.compile(r"\b(sad|cry|cried|crying|hurt|hurts|scared|afraid|sick|died|dead|die|hit|hits|bleed|blood|alone|lonely|hate|"
                     r"kill|lost|angry|mad|nightmare|bully|bullied|ouch|pain|miss|missed|sorry|worried|upset|mean|fight|fought|"
                     r"broke|broken|fell|fall)\b", re.I)


# A request or a question without its "?" ("Let's count to five", "Can you sing"): the toy should just do it, not echo.
_ASKS = re.compile(r"^\W*(let's|lets|let us|tell|can|could|will|would|please|sing|show|play|count|do|does|give|say|read|guess|"
                   r"what|who|why|how|where|when|is|are)\b", re.I)


def echo_word(said: str) -> str | None:
    """The child's last word as a short question ("I have a dog named Max." -> "Max?"), or None when it would not fit: the child
    asked a question (repeating sounds like not understanding), the word is small or a time word, or the child may be upset."""
    s = (said or "").strip()
    if not s or s.endswith("?") or _TENDER.search(s) or _ASKS.match(s):
        return None
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", s)
    if len(words) < 2:
        return None
    w = words[-1].strip("'-")
    if len(w) < 3 or len(w) > 12 or w.lower() in _NO_ECHO or w.lower().endswith("ly"):
        return None
    return (w if w[0].isupper() else w.lower()).capitalize() + "?"


# Stored on each Atom as the "hello" clip: its button plays it when no brain is reachable.
GREETINGS = {
    "dyno": "Rawr! Hi, I'm Dyno! My brain is still waking up. Try again in a moment!",
    "sage": "Hello, I'm Sage. My brain is having a little rest. Let's talk again soon.",
    "penny": "Hi! I'm Penny the penguin! My brain is taking a quick nap.",
}

# The child said stop: one short line from the toy that heard them, then the toys listen (brain/director.py _quiet)
LISTENING = {"dyno": "Okay! I'm listening.", "sage": "Of course. I'm listening.", "penny": "Okay! I'm all ears."}
# the model wrote no line for the toy that should answer: it still says something (Dec 12: the child heard only "So,")
NO_LINE = {"dyno": "I'm right here! Tell me more!", "sage": "I'm here. Tell me more.", "penny": "I'm here! What's up?"}
STORY_START = {"dyno": "Ooh, a story! I'm listening.", "sage": "A story! I'm listening.", "penny": "Yay, a story! I'm all ears."}
# said at once at "the end" (no model call); the model's own line about the story follows a moment later
STORY_END = {"dyno": "The end! What a great story!", "sage": "The end. What a lovely story.", "penny": "Yay! I loved that story!"}
