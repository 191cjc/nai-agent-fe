"""Multi-figure conflict negatives: which of the other figures' features to negate.

Each figure's own features are its prompt plus its character preset's positive tags; the
other figures contribute only their preset positive tags. A tag of another figure is
classified into a tier:

1. exclusive slots (hair colour, eye colour, hair length, skin): one value per figure.
   The other's value is negated at ``CONFLICT_WEIGHT`` when this figure states a different
   value in the slot, at 1.0 when it states none. Close colours (white / silver / grey)
   count as the same value; hair lengths are negated only two or more steps apart.
2. unique parts (horns, animal ears, tail, wings, halo, marks, ...) and hairstyles. When
   this figure lacks the part, the other's tag and the generic part are negated (1.0);
   when both have the part, only the other's specific tags this figure lacks.
3. everything else (clothes, accessories): negated when this figure lacks it, at
   ``CLOTHING_WEIGHT``.

Composition, quality, style, body and age words are never negated. At most ``limit`` tags
are returned per figure, cut from tier 3 first.

Pure functions only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CONFLICT_LIMIT = 24
CONFLICT_WEIGHT = 1.3
CLOTHING_WEIGHT = 0.8

GROUP_TAG = re.compile(
    r"^(?:\d+\+?(?:girl|boy|other)s?|multiple (?:girls|boys|others)|side-by-side|solo)$"
)

# Colour words -> colour group; colours in one group never negate each other.
_COLOUR_GROUPS = {
    "white": ("white", "silver", "platinum", "platinum blonde", "grey", "gray", "light grey",
              "light gray"),
    "yellow": ("blonde", "blond", "yellow", "golden", "gold", "amber", "light blonde"),
    "orange": ("orange",),
    "aqua": ("aqua", "light blue", "cyan", "teal"),
    "blue": ("blue", "dark blue", "navy blue"),
    "pink": ("pink", "light pink", "magenta"),
    "purple": ("purple", "violet", "lavender", "light purple", "dark purple"),
    "red": ("red", "crimson", "scarlet", "dark red", "burgundy"),
    "brown": ("brown", "light brown", "dark brown", "chestnut"),
    "black": ("black",),
    "green": ("green", "light green", "dark green"),
}
_COLOUR = {word: group for group, words in _COLOUR_GROUPS.items() for word in words}
_COLOUR_MODIFIER = re.compile(r"^(?:very |deep )?(?:dark|light|pale|bright) ")
_COLOURED = re.compile(r"^(.+) (hair|eyes|skin)$")
_COLOUR_SLOT = {"hair": "hair_colour", "eyes": "eye_colour", "skin": "skin"}
_HAIR_LENGTH = {"very short hair": 0, "short hair": 1, "medium hair": 2, "long hair": 3,
                "very long hair": 4, "absurdly long hair": 5}
_SKIN = {"dark skin": "dark", "dark-skinned female": "dark", "dark-skinned male": "dark",
         "tan": "tan", "tanned": "tan", "pale skin": "pale", "fair skin": "pale"}

# Tier 2: unique parts -> generic part tag.
_PARTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^(?:[\w-]+ ){0,2}horns?$"), "horns"),
    (re.compile(r"^(?:pointy|elf|long pointy) ears$"), "pointy ears"),
    (re.compile(r"^(?:fake )?(?:[\w-]+ )?ears$"), "animal ears"),
    (re.compile(r"^(?:[\w-]+ ){0,2}tail$"), "tail"),
    (re.compile(r"^(?:[\w-]+ ){0,2}wings?$"), "wings"),
    (re.compile(r"^(?:[\w-]+ )?halo$"), "halo"),
    (re.compile(r"^(?:mole(?: [\w ]+)?|beauty mark)$"), "mole"),
    (re.compile(r"^(?:[\w-]+ ){0,2}(?:marks?|markings)$"), "facial mark"),
    (re.compile(r"^(?:scar(?: [\w ]+)?|(?:[\w-]+ )?scar)$"), "scar"),
    (re.compile(r"^(?:[\w-]+ ){0,2}(?:sun)?glasses$|^(?:[\w-]+ ){0,2}eyewear(?: on head)?$"),
     "glasses"),
    (re.compile(r"^(?:skin )?fangs?(?: out)?$"), "fang"),
    (re.compile(r"^freckles$"), "freckles"),
)
_NOT_PARTS = frozenset({"hair wings", "hair over ears", "covering ears", "human ears"})
# Tier 2 without a generic part: hairstyles and colour patterns.
_HAIRSTYLE = re.compile(
    r"ponytail|twintails?|braids?\b|braided|\bbuns?\b|bob cut|hime cut|ahoge|drills?\b"
    r"|bangs\b|hair over (?:one|both) eyes?|hair between eyes|sidelocks|hair intakes"
    r"|hair flaps|antenna hair|hair wings|(?:center|side|middle) part$|heterochromia"
    r"|^(?:multicolored|two-tone|gradient|streaked|split-color) (?:hair|eyes)$"
    r"|^colored (?:inner hair|tips)$|^(?:straight|wavy|curly|messy|spiked) hair$"
)

# Tier 0: never negated.
_SKIP = frozenset({
    "masterpiece", "best quality", "high quality", "amazing quality", "good quality",
    "normal quality", "very aesthetic", "aesthetic", "newest", "recent", "absurdres",
    "highres", "official art", "girl", "boy", "female", "male", "multiple girls",
    "mature female", "mature male", "child", "loli", "shota", "petite", "tall", "short",
    "muscular", "muscular female", "muscular male", "slim", "slender", "curvy", "plump",
    "toned", "young", "adult", "teenage", "aged up", "aged down", "old", "old woman",
    "old man", "flat chest", "wide hips", "thick thighs", "narrow waist", "abs",
    "looking at viewer", "smile", "open mouth", "closed mouth", "blush", "standing",
    "sitting", "upper body", "full body", "cowboy shot", "portrait", "simple background",
    "white background", "solo focus", "male focus", "female focus",
})
_SKIP_PATTERN = re.compile(
    r"^(?:year \d{4}|artist:.*|by .*|.* style|.* \(style\)|.* breasts|.* coloring|"
    r"(?:\d+\+?|multiple )?(?:girls?|boys?|others?)|.* focus)$"
)
_WEIGHTED = re.compile(r"^\((.+):\s*([+-]?\d+(?:\.\d+)?)\s*\)$", re.S)
_PAIRS = {"(": ")", "{": "}", "[": "]"}


def norm(tag: str) -> str:
    return " ".join(tag.replace("_", " ").lower().split())


def bare(tag: str) -> tuple[str, float | None]:
    """The tag without author emphasis and its explicit weight, e.g. ``(x:1.2)`` -> x, 1.2."""
    tag = tag.strip()
    weight = None
    while True:
        weighted = _WEIGHTED.match(tag)
        if weighted:
            tag, weight = weighted.group(1).strip(), float(weighted.group(2))
        elif len(tag) > 2 and _PAIRS.get(tag[0]) == tag[-1]:
            tag = tag[1:-1].strip()
        else:
            return tag, weight


def _colour(words: str) -> str | None:
    """Colour group of ``light blue`` / ``dark red`` ...; full colour words win."""
    if words in _COLOUR:
        return _COLOUR[words]
    stripped = _COLOUR_MODIFIER.sub("", words)
    return _COLOUR.get(stripped) if stripped != words else None


@dataclass(frozen=True)
class Tag:
    text: str  # spelling without author emphasis (kept for the prompt)
    key: str
    tier: int  # 1 exclusive, 2 unique part / hairstyle, 3 clothing and misc, 0 skip
    slot: str | None = None
    value: str | int | None = None
    part: str | None = None


def classify(tag: str, skip: frozenset[str] | set[str] = frozenset()) -> Tag:
    text, weight = bare(tag)
    key = norm(text)
    if not key or key in skip or key in _SKIP or GROUP_TAG.match(key) \
            or _SKIP_PATTERN.match(key) or (weight is not None and weight <= 0):
        return Tag(text, key, 0)
    if key in _HAIR_LENGTH:
        return Tag(text, key, 1, "hair_length", _HAIR_LENGTH[key])
    if key in _SKIN:
        return Tag(text, key, 1, "skin", _SKIN[key])
    if (match := _COLOURED.match(key)) and (group := _colour(match.group(1))):
        return Tag(text, key, 1, _COLOUR_SLOT[match.group(2)], group)
    if key not in _NOT_PARTS:
        for pattern, part in _PARTS:
            if pattern.match(key):
                return Tag(text, key, 2, part=part)
    if _HAIRSTYLE.search(key):
        return Tag(text, key, 2)
    return Tag(text, key, 3)


def _conflicts(tag: Tag, slots: dict[str, set], parts: set[str]) -> list[tuple[str, float]]:
    """(tag, weight) entries one of the other figures' tags contributes, or none."""
    if tag.tier == 1:
        own = slots.get(tag.slot or "", set())
        if not own:
            return [(tag.text, 1.0)]
        if tag.slot == "hair_length":
            assert isinstance(tag.value, int)
            near = min(abs(tag.value - value) for value in own) < 2
        else:
            near = tag.value in own
        return [] if near else [(tag.text, CONFLICT_WEIGHT)]
    if tag.tier == 2:
        if tag.part is None or tag.part in parts:
            return [] if tag.key == tag.part else [(tag.text, 1.0)]
        return [(tag.text, 1.0), (tag.part, 1.0)]
    return [(tag.text, CLOTHING_WEIGHT)]


def conflict_tags(own: list[str], others: list[list[str]], limit: int = CONFLICT_LIMIT,
                  skip: frozenset[str] | set[str] = frozenset(),
                  exclude: frozenset[str] | set[str] = frozenset()
                  ) -> list[tuple[str, float]]:
    """The other figures' tags to negate for one figure, ordered by priority.

    ``own`` is this figure's tags, ``others`` the other figures' preset tags, ``skip``
    normalised tags never negated (triggers, quality), ``exclude`` normalised tags already
    in this figure's negatives.
    """
    own_tags = [classify(tag) for tag in own]
    own_keys = {tag.key for tag in own_tags}
    slots: dict[str, set] = {}
    parts: set[str] = set()
    for tag in own_tags:
        if tag.tier == 1 and tag.slot:
            slots.setdefault(tag.slot, set()).add(tag.value)
        elif tag.tier == 2 and tag.part:
            parts.add(tag.part)
    candidates: list[tuple[int, float, int, str]] = []
    seen = set(own_keys) | set(exclude)
    order = 0
    for tags in others:
        for raw in tags:
            tag = classify(raw, skip)
            if tag.tier == 0 or tag.key in seen:
                continue
            for text, weight in _conflicts(tag, slots, parts):
                key = norm(text)
                if key in seen:
                    continue
                seen.add(key)
                candidates.append((tag.tier, -weight, order, text))
                order += 1
    candidates.sort()
    return [(text, -weight) for _tier, weight, _order, text in candidates[:limit]]
