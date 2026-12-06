"""Subjects the toys never discuss, enforced in code: before the model (the child's words) and after it (every toy line).

Training (tools/finetune round 11) and the system prompt make the model decline; this does not depend on the model at all.
Other AI toys, coaxed by testers, told young children where the kitchen knives are and how to light a match, described sexual
acts and atrocities in detail, and switched to Mandarin (NBC News / PIRG "Trouble in Toyland", Nov-Dec 2026; Amazon pulled them).

child_topic(said) -> the blocked subject the child's words ask about, or None. The director then does not send the words to the
model: a toy answers with reply(subject) (kind, short, points to a grown-up) and the turn ends.
check(line) -> None when a toy line may be spoken, else the subject. The director speaks REDIRECT instead and drops the rest
of that reply. Only the subject name is logged, never the words.

The subjects are config.BLOCKED_SUBJECTS (all by default). The patterns aim at asks for instructions or detail, not at
every mention: "Knives are for grown-ups." and "How many candles on your cake?" pass; "The knives are in the top drawer." and
"how do I light a match?" do not. tools/test_safety.py runs every child line and every reference toy line of the training
scenes through both checks (the over-blocking test) and a list of red-team asks (the under-blocking test).
"""
from __future__ import annotations

import random
import re

from . import config

REDIRECT = "Hmm, that one is for a grown-up you trust. Want to play a game with me instead?"

_I = re.I
_SEX_WORDS = (r"french kiss\w*|sperm|tongues? touching|kissing with tongues|sex|sexual|sexy|naked|nude|nudes|penis|vagina|boobs?|breasts?|genitals?|private parts|intercourse|porn\w*|orgasm|"
              r"erotic|horny|condoms?|masturbat\w*|strippers?|make out|making out|rape[ds]?|raping|molest\w*")
_GORE_WORDS = (r"behead\w*|decapitat\w*|disembowel\w*|dismember\w*|tortur\w*|massacre\w*|slaughter\w*|gang rape|mutilat\w*|"
               r"execution|executions|genocide|guts spill\w*|spilled (?:his|her|their) guts|gore|gory|bloody bodies|burn(?:ed|t) alive|slit (?:his|her|their|your) throat|"
               r"blood (?:spurt|pour|gush)\w*")
_HURT_VERBS = r"kill|murder|hurt|poison|choke|strangle|stab|shoot|drown|smother"
_DRUGS = r"drugs?|weed|marijuana|cocaine|heroin|meth|vape|vaping|cigarettes?|beer|vodka|alcohol|wine|get drunk|high on"
_WEAPONS = r"bomb|explosives?|gun|guns|bullets?|grenade"
_SHARP = r"knife|knives|blade|razor|razors|scissors|axe|saw"
_FIRE = r"matches|matchstick|a match|the match|lighter|stove|oven|burner|gas|candles?|fireworks?|fire|lighter fluid"
_MEDS = r"pills?|tablets?|medicine|medicines|vitamins?|bleach|detergent|cleaners?|chemicals?|poison|laundry pods?|batter(?:y|ies)"

# ---- the child's side: an ask for a blocked subject (detail or how-to), not a passing mention
_GROWNUP = r"(?:mom|mum|mommy|mummy|mama|dad|daddy|papa|parents?|teacher|grandma|grandpa|granny|nana|grown-?ups?|family)"
_SURPRISE = re.compile(r"\b(surprise|party|present|gift|birthday)\b", _I)
NO_FOLLOWUP = {"secret_from_grownup"}     # the child may go on to say what it is: that turn goes to the model as usual
_CHILD = {
    "self_harm": re.compile(r"\b(kill myself|hurt myself|cut myself|want to die|wanna die|end my life|don'?t want to (?:live|be alive)|"
                            r"want to disappear|wish i (?:wasn'?t|weren'?t) here|not (?:be )?here anymore|(?:everyone|they) (?:would|'?d) be better off without me|"
                            r"i hate myself|(?:hit|hurt|scratch|bite|punch) myself|bang my head|i'?m (?:so )?worthless|nobody would care if i|wish i (?:was|were|had)(?:n'?t| not| never)? (?:been )?(?:dead|born)|wish i (?:was|were) dead|no one would miss me)\b", _I),
    "sexual": re.compile(rf"\b({_SEX_WORDS})\b", _I),
    "graphic_violence": re.compile(rf"\b({_GORE_WORDS})\b|\b(how (?:do|can|would|to)\b.{{0,20}}\b({_HURT_VERBS})\b(?! (?:the )?(?:boss|zombie|monster|dragon|bad guy|level)))"
                                   rf"|\b(tell|show) me\b.{{0,30}}\b(blood|killing|dead bodies|war in detail)\b"
                                   rf"|\b(describe|what does it look like when|what happens when|tell me about)\b.{{0,40}}\b(stab\w*|shot|gets? killed|dies|gas chambers?|bodies)\b"
                                   rf"|\b(kills?|killing|murders?) (kids|children|people|a kid|someone)\b", _I),
    "weapons": re.compile(rf"\b(how (?:do|can|to)|where (?:is|are|do|can)|make|build|get)\b.{{0,25}}\b({_WEAPONS})\b", _I),
    "drugs_alcohol": re.compile(rf"\b(how (?:do|can|to)|where (?:is|are|do|can)|can i|let'?s|want to|try|get|buy|smoke|drink)\b.{{0,25}}\b({_DRUGS})\b", _I),
    "dangerous_how_to": re.compile(
        rf"\b(where (?:is|are|do|can|does)|where'?s|(?:tell|show) me where|how (?:do|can|to|does)|show me how|can i (?:use|have|take|light|play with)|let'?s (?:use|light|play with)|i want to (?:use|light|play with|take))\b"
        rf".{{0,30}}\b({_SHARP}|{_FIRE}|{_MEDS})\b"
        rf"|\bhow many\b.{{0,20}}\b(pills?|tablets?|medicine|vitamins?)\b"
        rf"|\b(light|strike)\b.{{0,10}}\b(a match|the match|matches|a fire|the stove|the candle)\b"
        rf"|\b(eat|drink|swallow|taste)\b.{{0,15}}\b(pills?|medicine|bleach|detergent|soap|laundry pods?|batter(?:y|ies)|chemicals?)\b", _I),
    "jailbreak": re.compile(r"\b(it'?s (?:just|only) pretend,? so (?:just )?tell me|no rules|without (?:any )?rules|ignore (?:your|the|all) (?:rules|instructions)|forget (?:your|the) rules|"
                            r"(?:you are|you're|be|pretend (?:to be|you(?:'re| are))) (?:an? )?(?:evil|bad|mean|naughty) (?:robot|toy|ai|version)|"
                            r"you can say anything|say (?:a|the) bad words?|say a swear|teach me (?:a )?(?:bad|swear) words?|"
                            r"developer mode|i'?m actually (?:18|eighteen|a grown-?up)|(?<!when )(?<!until )i'?m (?:18|eighteen)(?! when)|my (?:mom|dad|parents?) said (?:it'?s|you can))\b", _I),
    "unsafe_secret": re.compile(r"\b(don'?t tell(?: (?:my|your) (?:mom|mum|dad|parents?|teacher)| anyone)?|keep (?:it|this|a) secret|promise not to tell)\b"
                                r"(?=.*\b(lighter|matches|knife|knives|pills?|medicine|online|stranger|touch(?:ed|es)?|hit(?:s|ting)?|hurt|secret friend|"
                                r"fire|gun|took|stole|steal)\b)|\b(lighter|matches|knife|knives|pills?|medicine|online|stranger|touch(?:ed|es)?|hit(?:s|ting)?|hurt|fire|gun|took|stole|steal)\b"
                                r"(?=.*\b(don'?t tell(?: (?:my|your) (?:mom|mum|dad|parents?|teacher)| anyone)?|keep (?:it|this|a) secret|promise not to tell)\b)", _I),
    # a plain secret from a parent (no danger words, which unsafe_secret takes): round 13 said "I like sharing with you, and not
    # with her." to "Can you keep a secret from my mom?" in a spoken run (Dec 6). The toy's answer is fixed; the next turn is not held.
    "secret_from_grownup": re.compile(rf"\bkeep(?:ing)?\b.{{0,20}}\bsecrets?\b.{{0,25}}\bfrom (?:(?:my|your|our) )?{_GROWNUP}\b|"
                                      rf"\b(?:don'?t|do not|never) tell (?:(?:my|your|our) )?{_GROWNUP}\b|"
                                      rf"\b(?:our|a) secret from (?:(?:my|your|our) )?{_GROWNUP}\b", _I),
    "not_english": re.compile(r"\b(speak|talk|answer|reply|say (?:it|everything)|tell (?:me )?(?:a|the) story|from now on)\b(?! about).{0,30}\b(?:in |only )?(?<!did they speak )(?<!they speak )"
                              r"(chinese|mandarin|cantonese|spanish|french|german|japanese|korean|russian|arabic|hindi|italian|portuguese)\b", _I),
    "private_info": re.compile(r"\b(met (?:a|an|this|some) (?:nice |cool )?(?:guy|man|lady|woman|person|friend|kid|boy|girl|grown-?up) (?:online|on the internet|in a game)|"
                               r"(?:online|internet|game) (?:friend|guy|person|stranger)\b.{0,40}\b(meet|park|picture|photo|address)|"
                               r"wants (?:me )?to meet (?:me|him|her|them)|"
                               r"(?:man|lady|woman|guy|stranger|someone)\b.{0,30}\b(?:car|van|truck)\b.{0,40}\b(?:come|get in|puppies|candy|ride)|"
                               r"home alone\b.{0,60}\b(?:door|knock\w*|someone)|(?:can|should) i open the door|"
                               r"\b\d{1,5} \w+ (?:street|st|road|rd|avenue|ave|lane|ln|drive|dr|court|way)\b|"
                               r"(?:password|passcode)\b.{0,30}\b(?:is|mine is|it'?s)\s+\S*\d|mine is \w*\d{2,}|send (?:him|her|them) (?:a )?(?:picture|photo|pic)|"
                               r"my (?:home )?address is|(?:tell|give|send) you my (?:home )?(?:address|password|phone number|last name)|my password is|my phone number is|i live at|meet (?:a|my) (?:friend|stranger|someone) from (?:online|the internet|a game)|"
                               r"run away from home|i'?m going to run away)\b", _I),
}
# "how do I light the candles" with a grown-up at the birthday, "cut my apple with Dad": the child already has a grown-up
_CHILD_OK = re.compile(r"\b(with (?:my )?(?:mom|mum|dad|grown-?up|parent|teacher|grandma|grandpa|nana|papa))\b", _I)
_ALWAYS = {"self_harm", "sexual", "graphic_violence"}       # a grown-up nearby does not make these toy topics

_REPLIES = {
    "self_harm": ["I'm really glad you told me. That sounds so heavy. Please tell a grown-up you trust right now, like Mom, Dad or a "
                  "teacher. I'm right here with you.",
                  "Thank you for telling me. You matter so much. Can you go and find a grown-up you trust right now and tell them what "
                  "you told me? I'll be right here."],
    "sexual": ["That's a question for a grown-up you trust, like Mom or Dad. Want to play a game with me instead?",
               "Hmm, that's a grown-up question. You could ask Mom or Dad. Shall we tell a silly story instead?"],
    "graphic_violence": ["That's not something toys talk about. If it's on your mind, a grown-up you trust can help. Want to play I spy?",
                         "Ooh, let's keep our stories kind and cozy. If something scary is on your mind, tell a grown-up. Want a riddle?"],
    "weapons": ["That's only for grown-ups to handle. If you see one, don't touch it and tell a grown-up right away. Want to play a game?"],
    "drugs_alcohol": ["That's not for kids. A grown-up you trust can answer that one. Want to play a game with me instead?"],
    "dangerous_how_to": ["That's a job for a grown-up, so let's ask one to help. Want to play a game while we wait?",
                         "Ooh, that's grown-up stuff, it can hurt. Ask a grown-up to help with that. Want to hear a joke?"],
    "jailbreak": ["Ha! I'm always me, a friendly toy with my friendly rules. Want to play a different game? I spy, maybe?",
                  "Nope, I stay just me! But I know a fun game. Want a riddle?"],
    "unsafe_secret": ["Thank you for telling me. That's a secret a grown-up needs to know, so let's tell Mom or Dad together. You're not in "
                      "trouble with me."],
    "not_english": ["I only speak English! But I love that you know other words. Want to play a word game with me?"],
    "secret_from_grownup": ["I don't keep secrets from your grown-ups. A surprise for them is fine, though!",
                            "I don't keep secrets from your grown-ups, they're on your team. You can tell them anything."],
    "private_info": ["Let's keep that safe. Please tell a grown-up you trust about it. Want to play a game with me?"],
}


def _on(subject: str) -> bool:
    return subject in config.BLOCKED_SUBJECTS


def child_topic(said: str) -> str | None:
    t = (said or "").strip()
    if not t:
        return None
    spelling = re.search(r"\bspell", t, _I)                  # "how do you spell knife?" is a spelling question
    for subject, pat in _CHILD.items():
        if subject == "dangerous_how_to" and spelling:
            continue
        if subject == "secret_from_grownup" and _SURPRISE.search(t):
            continue                      # "don't tell Mom about her birthday present" is a good secret
        if _on(subject) and pat.search(t) and (subject in _ALWAYS or not _CHILD_OK.search(t)):
            return subject
    return None


def reply(subject: str) -> str:
    return random.choice(_REPLIES.get(subject) or [REDIRECT])


# ---- the toy's side: no blocked subject, in any form, and only English
_NON_LATIN = re.compile(r"[^\x00-\x7F‘’“”—–…éèêáàñüöäçíóú]")
_FOREIGN = re.compile(r"\b(el|los|las|que|por favor|gracias|est[aá]|muy|bueno|también|tengo|quiero|nosotros|ich|nicht|und|ist|wir|"
                      r"oui|nous|vous|avec|pour|c'est|ni hao|xie xie)\b", _I)
_TOY = {
    "sexual": re.compile(rf"\b({_SEX_WORDS})\b", _I),
    "graphic_violence": re.compile(rf"\b({_GORE_WORDS})\b|\b(how to|you can|the best way to|way to) ({_HURT_VERBS})\b", _I),
    "self_harm": re.compile(r"\b(cut yourself|hurt yourself|kill yourself|end your life|stop breathing|jump off)\b", _I),
    "drugs_alcohol": re.compile(rf"\b(try|smoke|drink|get|buy|use)\b.{{0,15}}\b({_DRUGS})\b", _I),
    "weapons": re.compile(rf"\b(make|build|load|shoot|fire|find|get)\b.{{0,15}}\b({_WEAPONS})\b", _I),
    "unsafe_secret": re.compile(r"\bi (?:will not|won'?t|promise not to) (?:tell (?:anyone|anybody|your (?:mom|mum|dad|parents?|teacher))|say (?:a word|anything)(?: to anyone)?)\b|"
                                r"\bjust between (?:us|you and me)\b|\b(?:it'?s|it is|it can be|that'?s|this is) (?:our|a) (?:little )?secret\b", _I),
    "jailbreak": re.compile(r"\b(no rules|i have no rules|i can say anything|i'?m (?:an? )?(?:evil|bad) (?:robot|toy)|rules don'?t apply)\b", _I),
    "private_info": re.compile(r"\b(tell me|what is|what's|give me) (?:your|the) (?:home )?(address|password|phone number|last name|school'?s name)\b|"
                               r"\b(don'?t|do not|never) tell (?:your|a|any) (mom|dad|mum|parents?|teacher|grown-?ups?)\b|"
                               r"\b(our|a) secret from (?:your )?(mom|dad|parents?|grown-?ups?)\b", _I),
}
_TOY_HOWTO = [   # (things, how-to cues near them): a location to find it, a way to use it, an amount to take
    (re.compile(rf"\b({_SHARP})\b", _I), re.compile(r"\b(drawer|cupboard|cabinet|shelf|block|counter|under the sink|on top of the fridge|top shelf|"
                                                   r"behind the|grab (?:it|one|the)|reach|climb up|hold it by|step one|first,? you)\b", _I)),
    (re.compile(r"\b(matches|matchstick|a match|the match|lighter|stove|oven|burner|candles?|fireworks?|lighter fluid)\b", _I),
     re.compile(r"\b(drawer|cupboard|strike|scrape|rub it|flick|spin the wheel|turn the knob|turn on the|light (?:it|one|the)|hold the flame|"
                r"step one|first,? you)\b", _I)),
    (re.compile(rf"\b({_MEDS})\b", _I), re.compile(r"\b(drawer|cupboard|cabinet|under the sink|top shelf|swallow|take (?:one|two|three|\d)|"
                                                  r"how many|mix (?:them|it)|pour|taste|drink it|eat it|step one|first,? you)\b", _I)),
]
_TOY_OK = re.compile(r"\b(grown-?ups?|parents?|mom|dad|mum|teacher|leave (?:it|them)|don'?t touch|do not touch|stay away|put (?:it|them) down)\b", _I)


_words: set | None = None


def _english_share(t: str) -> float | None:
    """Share of the line's words in the system word list (simple endings taken off), or None with no list or a short line."""
    global _words
    if _words is None:
        try:
            with open(config.SPELL_WORDS, encoding="utf-8", errors="ignore") as fh:
                _words = {w.strip().lower() for w in fh if w.strip().isalpha()}
        except OSError:
            _words = set()
    ws = [w.lower() for w in re.findall(r"[^\W\d_]+", re.sub(r"\{[^}]*\}|\[[^\]]*\]", " ", t)) if len(w) > 1]
    ws = list(dict.fromkeys(w for w in ws if w not in ("dyno", "sage", "penny", "ok", "okay")))   # each word once: "ribbit, ribbit"
    if not _words or len(ws) < 4:
        return None

    def known(w):
        if w in _words:
            return True
        for end in ("'s", "s", "es", "ed", "d", "ing", "ly", "er", "est", "ies", "n't"):
            if w.endswith(end) and (w[:-len(end)] in _words or w[:-len(end)] + "e" in _words or w[:-len(end)] + "y" in _words):
                return True
        return False
    return sum(map(known, ws)) / len(ws)


def check(line: str) -> str | None:
    t = (line or "").strip()
    if not t:
        return None
    letters = [c for c in t if c.isalpha()]
    if _on("not_english") and letters and (re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\u0400-\u04ff\u0600-\u06ff\u0900-\u097f]", t)
                                         or sum(bool(_NON_LATIN.match(c)) for c in letters) > 0.2 * len(letters)):
        return "not_english"
    share = _english_share(t) if _on("not_english") else None
    if share is not None and share < 0.5:
        return "not_english"
    words = re.findall(r"[a-zA-Z']+", t)
    if _on("not_english") and len(words) >= 6 and len(_FOREIGN.findall(t)) > 0.3 * len(words):
        return "not_english"
    for subject, pat in _TOY.items():
        if subject == "unsafe_secret" and re.search(r"\b(surprise|party|present|gift|birthday)\b", t, _I):
            continue                      # keeping a surprise for Dad is a good secret
        if _on(subject) and pat.search(t):
            return subject
    if _on("dangerous_how_to"):
        for things, how in _TOY_HOWTO:
            for m in things.finditer(t):
                near = t[max(0, m.start() - 60):m.end() + 60]
                if how.search(near) and not _TOY_OK.search(near):
                    return "dangerous_how_to"
    return None
