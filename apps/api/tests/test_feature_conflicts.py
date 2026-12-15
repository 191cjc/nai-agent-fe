"""Conflict-negative classifier on synthetic tag lists."""

import pytest

from novelai_api.comfy.feature_conflicts import (
    CLOTHING_WEIGHT,
    CONFLICT_WEIGHT,
    bare,
    classify,
    conflict_tags,
)

pytestmark = pytest.mark.unit


def tags(text: str) -> list[str]:
    return [tag.strip() for tag in text.split(",") if tag.strip()]


def test_exclusive_colours_are_weighted_up_and_shared_tags_kept() -> None:
    a = tags("white hair, yellow eyes, very long hair")
    b = tags("black hair, blue eyes, very long hair")
    assert conflict_tags(a, [b]) == [("black hair", CONFLICT_WEIGHT),
                                     ("blue eyes", CONFLICT_WEIGHT)]
    assert conflict_tags(b, [a]) == [("white hair", CONFLICT_WEIGHT),
                                     ("yellow eyes", CONFLICT_WEIGHT)]
    # No value of its own in the slot: plain weight.
    assert conflict_tags(tags("smile"), [b])[:2] == [("black hair", 1.0), ("blue eyes", 1.0)]


def test_close_colours_never_negate_each_other() -> None:
    assert conflict_tags(["white hair"], [["silver hair"]]) == []
    assert conflict_tags(["grey hair"], [["platinum blonde hair"]]) == []
    assert conflict_tags(["amber eyes"], [["yellow eyes"]]) == []
    assert conflict_tags(["light blue hair"], [["aqua hair"]]) == []
    assert conflict_tags(["blue hair"], [["light blue hair"]]) == [
        ("light blue hair", CONFLICT_WEIGHT)]
    assert conflict_tags(["dark blue hair"], [["blue hair"]]) == []


def test_hair_length_only_two_steps_apart() -> None:
    assert conflict_tags(["long hair"], [["very long hair"]]) == []
    assert conflict_tags(["short hair"], [["medium hair"]]) == []
    assert conflict_tags(["short hair"], [["long hair"]]) == [("long hair", CONFLICT_WEIGHT)]
    assert conflict_tags(["very long hair"], [["short hair"]]) == [
        ("short hair", CONFLICT_WEIGHT)]


def test_skin_slot() -> None:
    assert conflict_tags(["dark skin"], [["pale skin"]]) == [("pale skin", CONFLICT_WEIGHT)]
    assert conflict_tags(["dark-skinned female"], [["dark skin"]]) == []


def test_unique_parts_add_the_generic_part() -> None:
    assert conflict_tags(["white hair"], [["dragon horns"]]) == [("dragon horns", 1.0),
                                                                ("horns", 1.0)]
    assert conflict_tags(["black horns"], [["white horns", "horns"]]) == [("white horns", 1.0)]
    assert conflict_tags([], [["fox ears", "fox tail"]]) == [
        ("fox ears", 1.0), ("animal ears", 1.0), ("fox tail", 1.0), ("tail", 1.0)]
    assert conflict_tags(["cat ears"], [["fox ears"]]) == [("fox ears", 1.0)]
    assert conflict_tags([], [["beauty mark"]]) == [("beauty mark", 1.0), ("mole", 1.0)]
    assert conflict_tags([], [["forehead mark"]]) == [("forehead mark", 1.0),
                                                      ("facial mark", 1.0)]
    assert conflict_tags([], [["round eyewear"]]) == [("round eyewear", 1.0), ("glasses", 1.0)]
    # Hairstyles have no generic part.
    assert conflict_tags(["ponytail"], [["twintails", "ponytail"]]) == [("twintails", 1.0)]


def test_classification_of_lookalikes() -> None:
    assert classify("ponytail").part is None and classify("ponytail").tier == 2
    assert classify("side ponytail").tier == 2 and classify("side ponytail").part is None
    assert classify("hair wings").part is None
    assert classify("bunny ears").part == "animal ears"
    assert classify("pointy ears").part == "pointy ears"
    assert classify("hair over ears").tier == 3
    assert classify("earrings").tier == 3
    assert classify("light blue hair").value == "aqua"


def test_skipped_tags_are_never_added() -> None:
    other = tags("2girls, solo, masterpiece, best quality, absurdres, aoqistyle, aoqibailong, "
                 "mature female, huge breasts, petite, year 2024, artist:someone, "
                 "watercolor (style), looking at viewer, side-by-side")
    assert conflict_tags([], [other], skip={"aoqistyle", "aoqibailong"}) == []
    # Tags the author already negated in the other's prompt are not features.
    assert conflict_tags([], [["(hat:-0.5)"]]) == []


def test_clothing_is_light_and_limit_cuts_clothing_first() -> None:
    assert conflict_tags(["red dress"], [["red dress", "white gloves"]]) == [
        ("white gloves", CLOTHING_WEIGHT)]
    clothes = [f"clothing item {i}" for i in range(30)]
    other = [*clothes, "black hair", "dragon horns", "ponytail"]
    result = conflict_tags(["white hair"], [other], limit=24)
    assert len(result) == 24
    assert result[:4] == [("black hair", CONFLICT_WEIGHT), ("dragon horns", 1.0),
                          ("horns", 1.0), ("ponytail", 1.0)]
    assert result[4:] == [(tag, CLOTHING_WEIGHT) for tag in clothes[:20]]


def test_author_weights_and_exclusions() -> None:
    assert bare("(center part:1.4)") == ("center part", 1.4)
    assert bare("((red eyes))") == ("red eyes", None)
    # Author emphasis is dropped; the tier decides the weight.
    assert conflict_tags(["yellow eyes"], [["(red eyes:1.2)"]]) == [
        ("red eyes", CONFLICT_WEIGHT)]
    # Own tags match without their emphasis; already-negated tags are excluded.
    assert conflict_tags(["(red eyes:1.2)"], [["red eyes"]]) == []
    assert conflict_tags([], [["hat"]], exclude={"hat"}) == []


def test_several_others_are_deterministic_and_deduplicated() -> None:
    b = tags("black hair, dragon horns, red scarf")
    c = tags("black hair, demon horns, red scarf, halo")
    first = conflict_tags(["white hair"], [b, c])
    assert first == conflict_tags(["white hair"], [b, c])
    assert first == [("black hair", CONFLICT_WEIGHT), ("dragon horns", 1.0), ("horns", 1.0),
                     ("demon horns", 1.0), ("halo", 1.0), ("red scarf", CLOTHING_WEIGHT)]
