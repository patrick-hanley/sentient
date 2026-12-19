"""Story mode: the child reads (or tells) a story aloud and the toys only add sounds.

"I'm going to read you a story" turns it on. While it is on, a toy never speaks over the reading: after each sentence the
brain plays the recorded sounds that fit the words ("the rain fell" -> rain), up to four, or nothing. "The end" turns it off and
a toy says one kind thing about the story; "stop" quiets the toys as always; a question to a toy by name gets one short answer.

The sound is chosen here, in code, from the child's words (the model only reports them). Nothing here is logged or stored.
"""
from __future__ import annotations

import re

# Measured on the real model (Nov 21): with this wording it writes the HEARD line and stops (1.4 s); "the child is reading a
# story ... do not answer" still got three toy lines after it (3-5 s, all thrown away).
LISTEN = "The child just spoke (audio attached). Reply with the HEARD line only. No toy speaks."
LISTEN_SOUNDS = (" If the words name something that makes one of the sound effects, add one more line with only that sound, "
                 'like "DYNO: {rain}". No other words.')


_TAIL = re.compile(r"(?:[\s,.;:!?-]+[A-Z]{3,})+[\s,.;:!?-]*$")     # "...through the window DYNO SAGE PENNY"
_LABEL = re.compile(r"^\s*[*#\-\s]*\[?[A-Z][A-Z ,]{2,30}\]?\s*[*]*\s*:")


def tidy(text: str) -> str:
    """The child's words as the model reported them, without the toy names it sometimes copies from the prompt onto the end
    of the line ("Then they burst through the window DYNO SAGE PENNY")."""
    t = (text or "").strip()
    m = _TAIL.search(t)
    if m and re.search(r"DYNO|SAGE|PENNY|AGE\b", m.group(0)) and m.start() > 0:
        t = t[:m.start()].rstrip(" ,;:-")
        if t and t[-1] not in ".!?":
            t += "."
    return t


def loose(raw: str) -> str:
    """The model forgot the HEARD: label and wrote only the words: the first line that is not a labelled line or a dash."""
    for line in (raw or "").splitlines():
        line = line.strip().strip('"')
        if len(line) > 2 and not _LABEL.match(line) and not line.startswith(("{", "[", "<")):
            return line
    return ""


def _norm(text: str) -> str:
    t = (text or "").lower().replace("’", "'").replace("'", "")
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", t).split())


_ASKS_TOYS = re.compile(r"\b(?:can|could|will|would|are|do) you\b|\b(?:read|tell) (?:me|us)\b|\byou (?:read|tell)\b")
_START = re.compile(r"\b(?:im going to|i am going to|im gonna|i will|ill|let me|i want to|can i|may i|i can) (?:read|tell)\b.{0,30}\b(?:story|book|you)\b"
                    r"|\bread(?:ing)? (?:to )?(?:you|yall|everyone|everybody|the toys)\b.{0,30}\b(?:story|book)\b"
                    r"|^(?:ok(?:ay)? |now |so )*read (?:the|a|my|this|our) (?:story|book)\b"
                    r"|\b(?:were|we are|im|i am|(?:daddy|dad|mommy|mom|mama|papa)(?:s| is)?) (?:still |just )?(?:reading|telling)\b.{0,30}\b(?:story|book)\b"
                    r"|\b(?:lets|let us) (?:read|tell)\b.{0,30}\b(?:story|book)\b"
                    r"|\b(?:going to|gonna|about to|time to) read\b.{0,20}\b(?:story|book)\b"
                    r"|\blisten to (?:my|this|a|the) (?:story|book)\b|\bhear (?:my|this) (?:story|book)\b"
                    r"|^(?:its |ok(?:ay)? |now )*story ?time\b")


_START_EARS = re.compile(r"\b(?:going to|gonna|want to|let me) read\b.{0,20}\b(?:story|book)\b")     # the first word may be lost


def ears_start(text: str) -> bool:
    """wants_story for the fast recogniser's words (no punctuation, the first word sometimes clipped)."""
    t = _norm(text)
    if not re.search(r"\b(?:story|book)\b|story ?time", t):      # "let me tell you something" is not a story yet
        return False
    return wants_story(text) or (len(t.split()) <= 12 and not _ASKS_TOYS.search(t) and bool(_START_EARS.search(t)))


def wants_story(text: str) -> bool:
    """The child is about to read or tell the toys a story (not asking the toys for one). Any one sentence will do: a long
    run-on turn ("I'm in the now, Daddy. We're gonna read a story. Okay...", live Dec 12) still starts it."""
    for part in re.split(r"(?<=[.!?])\s+", text or ""):
        t = _norm(part)
        if t and len(t.split()) <= 16 and not _ASKS_TOYS.search(t) and _START.search(t):
            return True
    return False


_END = re.compile(r"(?:^|[.!?,;]\s*)(?:and\s+)?(?:that'?s\s+|that is\s+)?the end[.!\s]*$|ever after[,.!]?\s+the end[.!\s]*$", re.I)
_END_N = re.compile(r"\b(?:story|book) is (?:over|done|finished)\b|\b(?:im|i am|were|we are) (?:all )?(?:done|finished)(?: reading| with (?:the|my|this) (?:story|book))?$"
                    r"|\b(?:done|finished) reading\b|\bfinished (?:the|my|this) (?:story|book)\b|\bthats the whole story$")   # not "that's it": said mid-story three times, live Dec 12


def ends(text: str) -> bool:
    """The story is over: "The end." as its own sentence, "I'm done reading", "the story is over"."""
    return bool(_END.search((text or "").replace("’", "'").strip())) or bool(_END_N.search(_norm(text)))


_END_FAST = re.compile(r"^(?:\w+ )?(?:and )?(?:thats )?the end$")


def fast_end(part: str) -> bool:
    """The fast recogniser's words since the last pause (no punctuation) are "the end" and nothing else. One leftover word in
    front is allowed (the last word before the pause is handed over again), but not "in the end", "at the end"."""
    t = _norm(part)
    return bool(_END_FAST.match(t)) and t.split()[0] not in ("in", "at", "to", "by", "near", "until", "till", "from", "before", "is", "was")


_REPORTED = re.compile(r"\b(?:said|says|cried|shouted|yelled|asked|whispered|replied|called|told|sang|growled|roared)\b")


def is_command(text: str) -> bool:
    """Short and not narration: "Stop!" is the child talking to the toys, '"Stop!" cried the wolf' is the story."""
    t = _norm(text)
    return bool(t) and len(t.split()) <= 4 and not _REPORTED.search(t)


def asks_toy(text: str, name_rx: str) -> bool:
    """The child stops reading to talk to a toy: its name comes first and they ask something or say "you". A character who
    shares a toy's name ("Penny the penguin waddled home") is just the story."""
    t = _norm(text)
    if not re.match(rf"(?:hey |ok(?:ay)? |so )?(?:{name_rx})\b", t) or _REPORTED.search(t):
        return False
    return "?" in text or bool(re.search(r"\b(?:you|your|youre)\b", t))


# sound -> (what the thing DOES, the thing itself). An action ("barked") beats a mention ("the dog").
CUES: dict[str, tuple[str, str]] = {
    "thunder": (r"thunder\w*|lightning", r""),
    "storm": (r"storm (?:raged|rages|raging|blew|came|broke|howled)|stormy", r"storms?"),
    "stream": (r"rush\w* (?:\w+ )?(?:water|stream|river)|babbl\w*|gurgl\w*|burbl\w*|(?:stream|river|brook|creek|water) "
               r"(?:rushed|flowed|ran|runs|flows|rushes|roared)", r"streams?|rivers?|brooks?|creeks?|waterfalls?|rapids"),
    "munch": (r"munch\w*|chew\w*|chomp\w*|nibbl\w*|crunch\w*|graz(?:e|ed|es|ing)|(?:eat|eats|ate|eating|eaten|nibbl\w*) "
              r"(?:\w+ ){0,4}(?:grass|hay|clover|carrots?|apples?|leaves|lettuce|cabbages?)", r""),
    "bridge_creak": (r"ricket\w*|wobbl\w*(?: \w+){0,2} bridge|bridge (?:wobbled|shook|swayed)", r""),
    "rain": (r"rain\w*|drizzl\w*|pouring", r"puddles?|umbrellas?"),
    "wind": (r"wind (?:blew|howled|whistled|blows)|windy|breeze|gust\w*", r"wind"),
    "knock": (r"knock\w*|rapped (?:on|at)|tapp(?:ed|ing) (?:on|at) the (?:door|window)", r""),
    "doorbell": (r"door ?bell|rang the bell|ding dong", r""),
    "gate_creak": (r"(?:opened|pushed|swung|unlatched) (?:\w+ ){0,3}gate|gate (?:\w+ )?(?:creak\w*|squeak\w*|opened|swung)", r""),
    "door_creak": (r"(?<!gate )creak\w*|door (?:slowly )?(?:opened|swung)|opened the (?:\w+ )?door", r""),
    "footsteps": (r"foot ?steps?|stomp\w*|tramp(?:ed|ing|led|ling)|(?:up|down) ?(?:the )?stairs", r""),
    "birds": (r"chirp\w*|tweet\w*|(?<!little )(?<!small )(?<!tiny )birds? (?:sang|sing|sings|singing)", r"(?<!little )(?<!small )(?<!tiny )birds?|robins?|sparrows?"),
    "little_bird": (r"chirp\w*|tweet\w*|twitter\w*|birds? (?:sang|sing|sings|singing)", r"(?:little|small|tiny) birds?|birdie"),      # after birds: a chirp is the little bird's when there is one
    "bird_wings": (r"flap\w* (?:\w+ ){0,2}wings?|wings? (?:\w+ )?(?:flap\w*|beat\w*)|flutter\w*|(?:bird|duck|owl|robin) (?:\w+ )?(?:flew|flies)", r""),
    "tiptoe": (r"tip ?toe\w*|crept|creep(?:s|ing)?|sneak(?:s|ed|ing)?|snuck", r""),
    "running": (r"running(?! water)|ran (?:away|off|after|for|as fast)|chas(?:ed|es|ing)|raced|dashed", r""),
    "grass_swish": (r"through the (?:\w+ ){0,2}(?:grass|meadow)|swish\w*", r"meadows?"),
    "key_lock": (r"lock(?:ed|s|ing)? (?:\w+ ){0,3}(?:gate|door)|(?:gate|door) (?:\w+ )?locked|turned the key|unlock\w*", r""),
    "gate_slam": (r"(?:slam\w*|bang\w*|shut) (?:\w+ ){0,2}(?:gate|door)|(?:gate|door) (?:\w+ )?(?:slammed|banged)", r""),
    "grumble": (r"grumbl\w*|grumpy|mutter\w*|scold\w*|grand(?:father|pa|dad) was (?:\w+ )?(?:angry|cross)", r""),
    "gulp": (r"gulp\w*|swallow(?:ed|ing)?|ate (?:her|him|them) (?:all )?(?:up|whole)", r""),
    "rope": (r"lasso\w*|(?:tied|pulled|tighten\w*|lowered|let down) (?:\w+ ){0,3}rope", r"ropes?"),
    "wolf_whimper": (r"whimper\w*|whin(?:ed|es|ing)", r""),
    "hooray": (r"hooray|hurrah|hurray|yay", r""),
    "marching_band": (r"marching band|band (?:marched|played)", r"parades?"),
    "marching": (r"march(?:ed|es|ing)", r""),
    "owl": (r"hoot\w*", r"owls?"),
    "dog": (r"bark\w*|woof|bow ?wow", r"dogs?|pupp(?:y|ies)|hounds?"),
    "donkey": (r"bray\w*|hee ?haw", r"donkeys?"),
    "glass": (r"glass (?:clattered|shattered|broke|smashed|crashed)|shatter\w*|smash\w*|broke the window|crash\w*", r""),
    "cat": (r"meow\w*|mew(?:ed|ing|s)?|purr\w*", r"cats?|kitt(?:en|ens|y|ies)"),
    "cow": (r"moo(?:ed|ing|s)?", r"cows?"),
    "pig": (r"oink\w*", r"pigs?|piglets?"),
    "sheep": (r"baa+(?:ed)?|bleat\w*", r"sheep|lambs?"),
    "duck": (r"quack\w*", r"ducks?|ducklings?|duck[iy]e?|\w+ dadd?les?"),
    "hen": (r"cluck\w*", r"hens?|henny|hen+[iy] ?pen+[iy]|honey ?penny|chickens?"),
    "goose": (r"honk\w*", r"goose|geese|goos[ei]y?|gander|\w+ poos\w*"),      # before penguin_honk: a honk is the goose's when both exist
    "turkey": (r"gobbl\w+(?! (?:\w+ ){0,3}up\b)", r"turkeys?|turkey ?lurk\w*|\w+ lurk(?:y|ey|ie)|t[eu]r[ck]\w*l\w* [ck]\w+"),   # "gobbled it all up" is eating
    "goat": (r"maa+(?:ed)?|bleat\w*", r"(?:billy |nanny )?goats?|billy (?:go|goff|gough|gruff)"),
    "hooves": (r"tr[ia]m?p\w* tr[ia]m?p\w*|clip ?clop\w*|cli(?:p|ck) ?clo(?:p|ck)\w*|clipp\w* clopp\w*|hoof ?beats?|hoo(?:fs|ves) (?:clattered|pounded|thundered)|gallop\w*|trott\w*", r""),
    "puff": (r"huff\w*|puff\w*|bl(?:ow|ew|own) (?:\w+ )?house (?:in|down)", r""),
    "slurp": (r"slurp\w*|lapp(?:ed|ing) (?:it )?up", r"porridge"),
    "sword": (r"clash\w*|clang\w*|drew (?:his|her|the|a) sword", r"swords?"),
    "drum_roll": (r"drum ?rolls?", r""),
    # the hunters' guns: the kettledrums, as in Prokofiev's orchestra
    "timpani": (r"kettle ?drums?|timpani|hunters? (?:\w+ ){0,3}(?:shot|shooting|fired|firing)|(?:shot|shooting|fired|firing) (?:\w+ ){0,3}guns?", r""),
    "drum": (r"drumm\w*|beat (?:\w+ )?drums?", r"(?<!kettle )drums?(?! ?rolls?)"),
    "hunting_horn": (r"blew (?:\w+ ){0,3}horns?|hunting horns?", r"hunters?|huntsm[ae]n"),
    "french_horn": (r"play\w* (?:\w+ )?(?:french )?horns?|horns? (?:play\w*|sounded)", r"french horns?"),
    "flute": (r"play\w* (?:\w+ )?flutes?|flutes? play\w*", r"flutes?"),
    "oboe": (r"play\w* (?:\w+ )?oboes?|oboes? play\w*", r"oboes?"),
    "clarinet": (r"play\w* (?:\w+ )?clarinets?|clarinets? play\w*", r"clarinets?"),
    "bassoon": (r"play\w* (?:\w+ )?bassoons?|bassoons? play\w*", r"bassoons?"),
    "strings": (r"(?:violins|strings|orchestra) (?:\w+ )?play\w*", r"violins|orchestra"),
    "bicycle_bell": (r"(?:bicycle|bike) bell|ding ding", r"bicycles?|bikes?"),
    "fiddle": (r"play\w* (?:the |a |an |her |his )?(?:\w+ )?(?:fiddle|violin)|fiddle (?:played|sang)", r"fiddles?|violin"),
    "piano": (r"play\w* (?:the |a |her |his )?piano", r"pianos?"),
    "rusty_squeak": (r"rusty|squeak\w* (?:hinges?|gate|door)", r""),
    "rocking_chair": (r"rock(?:ed|ing|s) (?:\w+ )?(?:back and forth|to and fro|chair)", r""),
    "rocket": (r"blast\w* off|lift ?off|rocket (?:launched|zoomed|flew|took off)", r"rockets?|spaceships?"),
    "cry": (r"sobb\w*|weeping|wept|crying|burst into tears", r""),       # not "cried": mostly someone speaking
    # these two before crack: "crackled", "the egg cracked"
    "fire_crackle": (r"crackl\w*", r"fireplace|bonfires?|campfires?"),
    "egg_crack": (r"hatch\w*|(?<=egg )(?:crack\w*|broke)|crack\w* (?:\w+ )?eggs?", r""),
    "crack": (r"crack\w*|(?:broke|broken) (?:\w+ ){0,2}(?:in|to|into) (?:two|half|pieces|bits)|snapped in (?:two|half)", r""),
    "snore_big": (r"snor\w*|fast asleep|sound asleep", r""),
    "trumpet": (r"trumpet\w*|fanfare|bugles?", r"procession"),
    "crowd": (r"murmur\w*|whisper\w* to (?:one )?another|all the people|the whole (?:town|city|crowd)", r"crowds?"),
    "rooster": (r"cock a doodle doo|crowed|crowing", r"roosters?|cocks?|cockerels?|cocky|\w+ky lock\w*|cock\w*lock\w*"),
    "frog": (r"ribbit\w*|croak\w*", r"frogs?|toads?"),
    "wolf": (r"howl\w*", r"wolf|wolves"),
    "wolf_growl": (r"growl\w*|snarl\w*", r"wolf|wolves"),      # a growl with a wolf in the sentence
    "bee": (r"buzz\w*", r"bees?"),
    # something big lands in the water (the troll tossed into the stream): before the small splash
    "big_splash": (r"ker ?splash\w*|(?:toss\w*|threw|thrown|throw\w*|fell|falls?|falling|fallen|crash\w*|plung\w*|plopp?\w*|dropp?\w*|"
                   r"knock\w*|butt\w*|flung|fling\w*|hurl\w*|landed|sank|sunk)(?: \w+){0,3} in(?:to)? the (?:\w+ )?(?:water|stream|"
                   r"river|lake|pond|sea|ocean)|(?:disappeared|vanished|sank|sunk|went) (?:down )?(?:under|beneath|into) the (?:\w+ )?water",
                   r""),
    "splash": (r"splash\w*|swim(?:s|ming)?|swam|(?:jumped|fell|dived|dove|leaped|hopped|tumbled|tossed|threw|thrown|pushed)(?: \w+){0,2} in(?:to)? the (?:water|pond|lake|river|stream|sea|ocean|pool|puddle|pot|well)", r""),
    "bubbles": (r"bubbl\w*", r""),
    "clock_chime": (r"clock (?:struck|strikes|chimed|chimes)|struck (?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|midnight)|stroke of midnight", r""),
    "clock": (r"tick\w* ?tock|ticking", r"(?<!clip )(?<!click )clocks?"),   # "clip clock" is clip-clop misheard (live Dec 12)
    "school_bell": (r"school bell|(?<!bicycle )(?<!bike )bell (?:rang|rings)", r""),
    "applause": (r"clapp\w*|applau\w*|cheered|cheering", r""),
    "yawn": (r"yawn\w*", r""),
    "giggle": (r"giggl\w*|laughed|laughing", r""),
    "sigh": (r"sigh\w*", r""),
    "witch_cackle": (r"cackl\w*", r"witch(?:es)?"),
    "ghost_boo": (r"boo", r"ghosts?"),
    "ghost_moan": (r"moan\w*", r""),      # not "groaned": bridges and chairs groan too
    "cauldron": (r"cauldron|potion", r""),
    "crow": (r"caw\w*", r"crows?|ravens?"),
    "bones": (r"rattl\w*", r"skeletons?|bones"),
    "cat_yowl": (r"yowl\w*|caterwaul\w*|cats? (?:\w+ )?(?:screeched|shrieked)", r""),
    "cat_hiss": (r"hiss\w*", r""),
    "spooky_organ": (r"organ", r"haunted"),
    "monster_laugh": (r"monster laughed|evil laugh", r"monsters?"),
    "bats": (r"bats (?:flew|flapped)", r"bats"),
    "dino_roar": (r"roar\w*", r"dinosaurs?|t ?rex|dragons?"),
    # after dino_roar: a roar with no troll in the sentence is Dyno's, unless the story has a troll (troll_story below)
    "troll": (r"roar\w*|boom\w*|bellow\w*|growl\w*|snarl\w*|loom\w*", r"trolls?|ogres?|giants?"),
    "dino_growl": (r"growl\w*|snarl\w*", r"bears?"),
    "penguin_honk": (r"honk\w*", r"penguins?"),
    "sparkle": (r"sparkl\w*|twinkl\w*|magic wand", r"magic\w*|fair(?:y|ies)"),
    "pumpkin_thump": (r"thump\w*|thud|whack\w*|bonk\w*", r""),
    "candle_flicker": (r"flicker\w*", r"candles?"),
}
_RX = {name: tuple(re.compile(rf"\b(?:{p})\b") if p else None for p in pair) for name, pair in CUES.items()}
_NOT = re.compile(r"\b(?:no|not|never|without|didnt|did not|wasnt|isnt|couldnt|wouldnt|stopped)(?: \w+)?$")
_LIKE = re.compile(r"\blike(?: \w+){0,2}$")     # "a face like three rainy days": a comparison, nothing is raining
# Dec 18, Patrick: "if there is a not, it shouldn't do it". A not-word silences what follows it to the end of its clause: a
# comma, a semicolon, or one of these words. ("stopped" stays in _NOT only: "the cart stopped by the river" is still a river.)
_NOT_CLAUSE = re.compile(r"\b(?:no|not|never|without|cannot|cant|wont|dont|(?:did|does|was|were|is|are|has|have|had|could|would|should)nt)\b")
_CLAUSE_WORD = re.compile(r"\b(?:and|but|so|then)\b")
_CLAUSE_MARK = re.compile(r"[,;]")


def _clauses(text: str) -> tuple[str, list[int]]:
    """(_norm(text), where each clause starts in it). The marks are found before _norm takes the punctuation away; a
    recogniser that writes no commas (the streaming one, a phone's) leaves only the words."""
    t, starts = "", [0]
    for piece in _CLAUSE_MARK.split(text or ""):
        piece = _norm(piece)
        if piece:
            t += (" " if t else "") + piece
            starts.append(len(t))
    starts += [m.end() for m in _CLAUSE_WORD.finditer(t)]
    return t, sorted(set(starts))


def _silenced(t: str, starts: list[int], at: int) -> bool:
    """A not-word stands between the start of this clause and the match at `at`."""
    return bool(_NOT_CLAUSE.search(t[max(s for s in starts if s <= at):at]))


def pick(text: str, available=None, skip=(), rest=()) -> str | None:
    """The one sound that fits these words, or None. An action beats a mention, then the longer match, then the later one.
    `available`: the recordings that exist (None = all); `skip`: sounds played a moment ago (no bark on every sentence);
    `rest`: sounds played lately that only their action word brings back (Dec 12: "Billy Goat" named in every other sentence
    bleated 12 times in one story)."""
    t = _norm(text)
    best = None
    for name, (act, thing) in _RX.items():
        if (available is not None and name not in available) or name in skip:
            continue
        negated = False
        for strength, rx in ((2, act), (1, thing)):
            if rx is None or negated or (strength == 1 and name in rest):
                continue
            for m in rx.finditer(t):
                if _LIKE.search(t[:m.start()].rstrip()):
                    continue
                if strength == 2 and _NOT.search(t[:m.start()].rstrip()):
                    negated = True       # "the dog did not bark": no bark, and no bark for the word "dog" either
                    break
                own = strength == 2 and thing is not None and bool(thing.search(t))   # "the penguin honked": the penguin's honk
                key = (strength, own, m.end() - m.start(), m.start())
                if best is None or key > best[0]:
                    best = (key, name)
        if negated and best and best[1] == name:
            best = None
    return best[1] if best else None


def pick_all(text: str, available=None, skip=(), most: int = 4, rest=()) -> list[str]:
    """Every sound the words call for, in the order they are read, `most` at the most: "the donkey brayed, the dog barked,
    the cat mewed and the rooster crowed" is four sounds, and so is a sentence that only names four things (Dec 18, Patrick:
    the gate and the swim of one Peter and the Wolf sentence). The same choice heard_so_far makes at a pause."""
    return heard_so_far(text, True, available, skip, rest)[:most]


def heard_so_far(text: str, final: bool, available=None, skip=(), rest=()) -> list[str]:
    """Words still arriving from the fast recogniser (brain/storyears.py): the sounds they call for so far, in order. A sound
    starts at its action word ("barked") or as soon as its animal or thing is named ("the donkey ..."): waiting for the verb or
    the pause cost a second, and the recogniser often gets the verb wrong ("mewed" came out as "hued", live Nov 21). The last
    word may be half of a longer one ("boo" of "book", "cat" of "cattle"), so until a pause (final) a name at the very end
    waits for the next word, and so does a short action word."""
    t, starts = _clauses(text)
    found, acts, things, named = {}, {}, {}, set()
    for name, (act, thing) in _RX.items():
        if (available is not None and name not in available) or name in skip:
            continue
        quiet = False
        for strong, rx in ((True, act), (False, thing)):
            if rx is None or quiet:
                continue
            for m in rx.finditer(t):
                before = t[:m.start()].rstrip()
                if _LIKE.search(before):
                    continue
                if _silenced(t, starts, m.start()) or (strong and _NOT.search(before)):
                    quiet = quiet or strong       # "the dog did not bark": no bark, and no bark for the word "dog" either
                    continue
                if not final and m.end() == len(t) and (not strong or m.end() - m.start() < 5):
                    continue
                if not strong and name in rest:     # only named, played lately: it still decides whose sound a word is
                    named.add(name)
                    break
                found[name] = min(found.get(name, m.start()), m.start())
                if strong:
                    acts.setdefault(m.start(), []).append(name)
                else:
                    named.add(name)
                    things.setdefault(m.end(), []).append((m.start(), name))
                break
    for same in acts.values():       # one word, one sound: "honked" is the penguin's if a penguin is in the sentence, else the
        keep = next((n for n in same if n in named), same[0])     # first in the table (the goose)
        for n in same:
            if n != keep:
                found.pop(n, None)
    did = {n for same in acts.values() for n in same if n in found}
    for same in things.values():     # one name, one sound: "the little bird" is not also any bird, "the wolf growled" does not also howl
        keep = next((n for _at, n in same if n in did), min(same, key=lambda s: s[0])[1])
        for _at, n in same:
            if n != keep and n not in did:
                found.pop(n, None)
    return sorted(found, key=found.get)


# One sound, several recordings that take turns: "owl", "owl2", "owl3" (tools/import_sounds.py numbers them). A sound can also
# borrow another's (Dec 12, Patrick: "for the troll sound, you can have multiple sounds including the dyno").
BORROWS = {"troll": ("dino_roar",)}


def variant(name: str, n: int, available=None) -> str:
    """The n-th recording of this sound that exists."""
    have = [v for root in (name, *BORROWS.get(name, ())) for v in sorted(available or (), key=lambda v: (len(v), v)) if re.fullmatch(root + r"\d*", v)] or [name]
    return have[n % len(have)]


_TROLL = re.compile(r"\b(?:trolls?|ogres?|giants?)\b")
_DINO = re.compile(r"\b(?:dinosaurs?|t ?rex|dragons?)\b")


def troll_story(names: list[str], story_so_far: str) -> list[str]:
    """In a story with a troll (or ogre, giant) and no dinosaur, "suddenly there was a huge roar" is the troll's."""
    t = _norm(story_so_far)
    if "dino_roar" in names and _TROLL.search(t) and not _DINO.search(t):
        return ["troll" if n == "dino_roar" else n for n in names]
    return names


def trim_lead(pcm: bytes, rate: int = 16000) -> bytes:
    """A recording that starts with quiet starts late: the rooster's crow only got loud 0.63 s in, the frog 0.4 s, the donkey
    0.2 s (Nov 21). Cut to just before the sound reaches a tenth of its peak."""
    import numpy as np
    x = np.frombuffer(pcm, "<i2")
    n = rate // 100
    if len(x) < 4 * n:
        return pcm
    e = np.sqrt((x[:len(x) // n * n].astype(np.float32).reshape(-1, n) ** 2).mean(1))
    first = int(np.argmax(e > 0.1 * e.max()))
    return x[max(0, first - 2) * n:].tobytes()


def model_sound(lines, available=None) -> str | None:
    """A sound the model proposed: a toy line that is ONLY one sound tag (anything with words is not played)."""
    for text in lines or ():
        m = re.fullmatch(r"\s*\{([a-z_]+)\}\s*", text)
        if m and (available is None or m.group(1) in available):
            return m.group(1)
    return None


def recall(told: list[str], head: int = 300, tail: int = 900) -> str:
    """The story for the toys to talk about: its start (who is in it) and its end (what happened), without repeats."""
    parts = []
    for x in told:        # a sentence often comes twice, cut and then whole, from two mics: keep the whole one
        k = _norm(x)
        if not k:
            continue
        if parts and _norm(parts[-1]) in k:
            parts[-1] = x.strip()
        elif not parts or k not in _norm(parts[-1]):
            parts.append(x.strip())
    t = " ".join(parts)
    return t if len(t) <= head + tail else t[:head].rsplit(" ", 1)[0] + " ... " + t[-tail:].split(" ", 1)[-1]


def end_prompt(told: str, who=()) -> str:
    """At "the end" the other toys talk about the story (Dec 12, Patrick: "the toys can comment on the story we just read"):
    each names a real part of it, reacting to the toy before, and the last asks the child about it."""
    who = [who] if isinstance(who, str) else list(who)
    order = ", ".join(w.upper() for w in who) if who else "SAGE, PENNY"
    return (f'The child just finished reading you a story. The story was: "{told}"\n'
            f"[ORDER] {order}. One short line each, under 15 words. Each toy talks about a real part of THIS story: a character, "
            "a funny, scary or exciting moment, or how it ended, and reacts to the toy before. Only the LAST toy asks the child a "
            "question: one about the story (a favourite part or character, or what they would have done). Never retell the whole "
            "story. Reply with the toy lines only: no HEARD line.")


def end_line(raw: str) -> str:
    """The model's line about the story, whatever name it put in front (it answered as SAGE when only DYNO and PENNY could
    speak, and the line was lost, live Nov 21)."""
    for ln in reversed((raw or "").splitlines()):
        m = re.match(r"\s*([A-Z]+):\s*(.+)", ln)
        if m and m.group(1) != "HEARD" and len(m.group(2).split()) >= 3:
            return m.group(2).strip()
    return ""


END_LINE = "What a lovely story! Thank you for reading it to me."   # said when the model gives no line at "the end"


def ask_prompt(said: str) -> str:
    return f'The child stopped reading for a moment and said: "{said}"\nAnswer in one short line. Then they will keep reading.'
