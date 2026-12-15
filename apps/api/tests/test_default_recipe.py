"""Approved default recipe contracts, using only repository-owned synthetic vocabulary."""

from collections import Counter

import pytest

from novelai_api.generations import DatasetItem
from novelai_api.prompt_weights import strip_prompt_weights
from novelai_api.recipe_engine import MAX_DRAW_RECORDS, resolve_style, sample, tag_key
from novelai_api.recipe_templates import (
    BANGS,
    BODY_TAGS,
    COLORS,
    COSTUME_HEADWEAR,
    EAR_TAGS,
    EYE_TAGS,
    FOOTWEAR_TAGS,
    FOREHEAD_TAGS,
    GAZE_TAGS,
    HAIR_COLORS,
    HAIR_TAGS,
    HORN_TAGS,
    SHOE_TAGS,
    SOCK_TAGS,
    basic_template,
)

pytestmark = [pytest.mark.unit, pytest.mark.slow]


@pytest.fixture(scope="module")
def recipe():
    return basic_template()


@pytest.fixture(scope="module")
def batch(recipe):
    return sample(recipe, 400, 123)


def choices(item):
    return {draw["partition"]: draw["option"] for draw in item.draws
            if not draw["option"].startswith("-")}


def counts(batch, partition):
    return Counter(selected[partition] for item in batch.items
                   if partition in (selected := choices(item)))


def plain_tags(text):
    return {tag_key(tag) for tag in strip_prompt_weights(text).split(",") if tag.strip()}


def test_default_exact_action_hair_skin_and_fantasy_quotas(batch):
    assert counts(batch, "subject") == {"woman": 400}
    assert counts(batch, "pose-group") == {
        "yoga": 175, "combat": 105, "ordinary": 50, "lying": 20, "fold": 30, "ground": 20,
    }
    assert counts(batch, "fantasy") == {"none": 320, "long-ears": 40, "demon-horns": 40}
    assert counts(batch, "skin") == {"none": 360, "dark": 40}
    hair = counts(batch, "hair-color")
    assert len(hair) == 8 and max(hair.values()) - min(hair.values()) <= 1
    covered = sum(choices(item).get("costume-headwear") == "nun-veil" for item in batch.items)
    assert sum(hair.values()) == 400 - covered
    styles = counts(batch, "hairstyle")
    assert len(styles) == 15 and max(styles.values()) - min(styles.values()) == 1
    bangs = counts(batch, "bangs")
    assert len(bangs) == 10 and max(bangs.values()) - min(bangs.values()) <= 1


def test_default_emphasis_is_independent_from_sampling_probability(batch):
    focused = 0
    for item in batch.items:
        selected = choices(item)
        hair = selected.get("hair-color")
        if hair is None:
            assert selected["costume-headwear"] == "nun-veil"
            assert not plain_tags(item.prompt) & set(HAIR_TAGS)
        elif hair in {"white", "black"}:
            assert f"{hair} hair" in item.prompt
            assert f"3::{hair} hair::" not in item.prompt
        else:
            color = {"dark-blue": "dark blue", "light-blue": "light blue",
                     "blonde": "blonde"}.get(hair, hair)
            assert f"3::{color} hair::" in item.prompt
        if "bangs" in selected:
            bang = next(tag for id, _label, tag in BANGS if id == selected["bangs"])
            assert f"6::{bang}::" in item.prompt
        for tag in item.prompt.split(","):
            key = tag_key(tag)
            if "focus" in key.split():
                assert tag.strip() == f"3::{key}::"
                focused += 1
        assert "1boy" not in plain_tags(item.prompt)
        assert "no humans" not in plain_tags(item.prompt)
    assert focused


def test_default_barefoot_shoeless_and_shod_quotas_except_locked_costume_footwear(batch):
    status = counts(batch, "footwear-status")
    unlocked = status["barefoot"] + status["no-shoes"] + status["none"]
    for choice, probability in [("barefoot", 0.56), ("no-shoes", 0.14), ("none", 0.3)]:
        assert abs(status[choice] - unlocked * probability) < 1
    assert sum(status.values()) < 400  # cropped ordinary views are excluded
    for item in batch.items:
        selected = choices(item)
        tags = plain_tags(item.prompt)
        if "footwear-status" not in selected:
            assert not {"footwear-status", "shoes", "legwear"} & selected.keys()
            assert "barefoot" not in tags
        elif selected["footwear-status"] == "barefoot":
            assert "barefoot" in tags
            assert "shoes" not in selected and "legwear" not in selected
        elif selected["footwear-status"] == "no-shoes":
            assert "no shoes" in tags and "barefoot" not in tags
            assert "shoes" not in selected
        else:
            assert "barefoot" not in tags and "shoes" in selected
        if selected.get("outfit-family") == "bunny-girl" and "footwear-status" in selected:
            assert selected["footwear-status"] == "bunny-heels"
            assert selected["shoes"] == "high-heels"


def test_default_clothing_and_color_relationships(batch):
    for item in batch.items:
        selected = choices(item)
        family = selected.get("outfit-family")
        if selected.get("outfit") == "china-dress":
            outfit = next(d for d in item.draws if d["partition"] == "outfit")
            assert outfit["values"]["color"] != "green"
        if "bottom" in selected:
            if family in {"school", "cheer"}:
                assert selected["bottom"] == "pleated-skirt"
            elif family == "arabian":
                assert selected["bottom"] in {"pelvic-curtain", "harem-pants"}
            elif family == "business-suit":
                assert selected["bottom"] in {"pencil-skirt", "trousers"}
            else:
                assert selected["bottom"] == {
                    "miko": "red-hakama", "bikini": "bikini-bottom", "tracksuit": "track-pants",
                    "nurse": "nurse-pants", "knight": "armored-skirt",
                }[family]
            top = next(d for d in item.draws if d["partition"] == "outfit")
            bottom = next(d for d in item.draws if d["partition"] == "bottom")
            if family in {"school", "cheer", "arabian", "business-suit"}:
                assert top["values"]["color"] != bottom["values"]["color"]
            elif family in {"bikini", "tracksuit", "nurse"}:
                assert top["values"]["color"] == bottom["values"]["color"]
        if family == "kimono":
            assert "bottom" not in selected
            if "shoes" in selected:
                assert selected["shoes"] in {"geta", "zori"}
        if selected.get("fantasy") == "demon-horns":
            assert selected.get("accessory") != "beret"


def test_default_closed_eyes_remove_weighted_eye_details_but_keep_visible_face(batch):
    eye_style = ", ".join(f"3::{tag}::" for tag in [*EYE_TAGS, *GAZE_TAGS])
    style = f"artist:synthetic, {eye_style}, eyelashes, eyebrows, glasses"
    closed = [item for item in batch.items
              if choices(item).get("expression") == "closed-eyes"]
    assert closed
    for item in closed:
        selected = choices(item)
        assert "eye-color" not in selected and "gaze" not in selected
        assert "closed eyes" in plain_tags(item.prompt)
        assert not plain_tags(item.prompt) & set(EYE_TAGS + GAZE_TAGS)
        result = plain_tags(resolve_style(style, item.style_edits))
        assert not result & set(EYE_TAGS + GAZE_TAGS)
        assert {"artist:synthetic", "eyelashes", "eyebrows", "glasses"} <= result
        assert "closed eyes" not in item.style_edits["remove"]
        if selected.get("costume-headwear") != "nun-veil":
            assert "hair between eyes" not in item.style_edits["remove"]


def test_default_back_views_keep_fantasy_and_hair_but_remove_face_details(batch):
    back_traits = Counter()
    for item in batch.items:
        selected = choices(item)
        if not selected["direction"].startswith("back"):
            continue
        tags = plain_tags(item.prompt)
        assert not {"bangs", "expression", "eye-color", "gaze"} & selected.keys()
        assert "face focus" not in tags
        if selected.get("costume-headwear") == "nun-veil":
            assert not {"hairstyle", "hair-color"} & selected.keys()
        else:
            assert "hairstyle" in selected and "hair-color" in selected
        if selected["fantasy"] == "long-ears" and selected.get("costume-headwear") != "nun-veil":
            assert {"pointy ears", "long ears"} <= tags
            back_traits["ears"] += 1
        if selected["fantasy"] == "demon-horns":
            assert "demon horns" in tags
            back_traits["horns"] += 1
    assert back_traits["ears"] and back_traits["horns"]


def test_default_complex_poses_and_scene_conditions(batch):
    for item in batch.items:
        selected = choices(item)
        tags = plain_tags(item.prompt)
        if selected["pose-group"] != "ordinary":
            assert selected["framing"] == "full-body"
            assert {"full body", "hands and feet in frame"} <= tags
            assert "hands" not in selected
        if selected["pose-group"] in {"lying", "fold", "ground"}:
            assert item.shape == "landscape"
        if selected.get("expression") not in {None, "laughing", "surprised"}:
            assert "closed mouth" in tags and "open mouth" not in tags
            assert "open mouth" in item.style_edits["remove"]
        if selected.get("time") == "night":
            assert "sunlight" in item.style_edits["remove"]
        if selected["scene"] == "simple":
            assert "time" not in selected and "weather" not in selected
        if selected["scene"] in {"classroom", "library", "cafe", "studio"}:
            assert "weather" not in selected


def test_default_items_fit_run_and_editor_limits(batch):
    assert len(batch.items) == 400
    assert batch.stats.overflow == batch.stats.stale_dependency == 0
    assert batch.stats.warnings == []
    assert all(part.quota_misses == 0 for part in batch.stats.partitions)
    for item in batch.items:
        DatasetItem(id=item.id, prompt=item.prompt, draws=item.draws, style_edits=item.style_edits)
        assert len(item.prompt) <= 1000
        assert len(item.draws) <= MAX_DRAW_RECORDS
        assert len(item.style_edits["remove"]) <= 192


def test_default_small_batches_are_deterministic_and_valid(recipe):
    for n in (1, 7, 31):
        first = sample(recipe, n, 987)
        assert first == sample(recipe, n, 987)
        assert len(first.items) == n
        for item in first.items:
            DatasetItem(id=item.id, prompt=item.prompt, draws=item.draws,
                        style_edits=item.style_edits)


def test_default_footwear_cleanup_covers_colored_weighted_style_tags(batch):
    style = "artist:synthetic, " + ", ".join(f"3::{tag}::" for tag in SHOE_TAGS)
    for item in batch.items:
        selected = choices(item)
        if selected.get("footwear-status") == "barefoot":
            assert not plain_tags(resolve_style(style, item.style_edits)) & set(SHOE_TAGS)
        if "footwear-status" not in selected:
            result = plain_tags(resolve_style(style + ", barefoot, toes", item.style_edits))
            assert not result & {*SHOE_TAGS, "barefoot", "toes"}


def test_default_fantasy_quota_cannot_be_overridden_by_baseline_style(batch):
    style = "artist:synthetic, " + ", ".join([*EAR_TAGS, *HORN_TAGS])
    ordinary = ears = horns = 0
    for item in batch.items:
        selected = choices(item)
        tags = plain_tags(resolve_style(style, item.style_edits))
        if selected["fantasy"] == "none":
            assert not tags & set(EAR_TAGS + HORN_TAGS)
            ordinary += 1
        elif selected["fantasy"] == "long-ears":
            assert not tags & set(HORN_TAGS)
            if selected.get("costume-headwear") == "nun-veil":
                assert not tags & set(EAR_TAGS)
            else:
                assert set(EAR_TAGS) <= tags
            ears += 1
        else:
            assert not tags & set(EAR_TAGS)
            assert set(HORN_TAGS) <= tags
            horns += 1
    assert (ordinary, ears, horns) == (320, 40, 40)


def test_default_skin_and_hair_choices_override_conflicting_baseline_style(batch):
    style = "artist:synthetic, dark skin, dark-skinned female, " + ", ".join(
        f"3::{tag}::" for _id, tag, _label in HAIR_COLORS
    )
    hair_tags = {tag for _id, tag, _label in HAIR_COLORS}
    for item in batch.items:
        selected = choices(item)
        result = plain_tags(resolve_style(style, item.style_edits))
        if "hair-color" in selected:
            hair = next(tag for id, tag, _label in HAIR_COLORS if id == selected["hair-color"])
            assert result & hair_tags == {hair}
        else:
            assert selected["costume-headwear"] == "nun-veil"
            assert not result & hair_tags
        if selected["skin"] == "none":
            assert not result & {"dark skin", "dark-skinned female"}
        else:
            assert {"dark skin", "dark-skinned female"} <= result


def test_default_new_pose_bundles_preserve_support_and_group_distribution(batch):
    expected = {
        "child-pose": ("yoga", {"kneeling", "forehead on floor", "arms extended forward"}),
        "extended-puppy": ("yoga", {"knees under hips", "chest lowered", "palms on floor"}),
        "dolphin": ("yoga", {"forearms on floor", "hips raised", "feet grounded"}),
        "one-legged-downward-dog": (
            "yoga", {"one foot grounded", "other leg extended upward", "palms on floor"},
        ),
        "cat": ("yoga", {"all fours", "back rounded upward", "chin tucked"}),
        "cow": ("yoga", {"all fours", "back arched downward", "head raised"}),
        "reverse-plank": ("ground", {"heels grounded", "arms straight", "hips raised"}),
        "dancer-two-hands": ("yoga", {
            "one foot grounded", "other knee bent", "raised foot behind back",
            "both hands holding the same raised foot", "chest lifted", "backbend", "balancing",
        }),
    }
    seen = set()
    group_poses = {}
    for item in batch.items:
        selected = choices(item)
        group_poses.setdefault(selected["pose-group"], Counter())[selected["pose"]] += 1
        if selected["pose"] not in expected:
            continue
        seen.add(selected["pose"])
        group, support = expected[selected["pose"]]
        assert selected["pose-group"] == group
        assert support | {"full body", "hands and feet in frame"} <= plain_tags(item.prompt)
        assert "hands" not in selected
        if selected["pose"] == "child-pose":
            assert not {
                "bangs", "expression", "eye-color", "gaze", "forehead-mark",
            } & selected.keys()
    assert seen == expected.keys()
    assert len(group_poses["yoga"]) == 16 and sum(group_poses["yoga"].values()) == 175
    assert len(group_poses["ground"]) == 6 and sum(group_poses["ground"].values()) == 20
    for group in ("yoga", "ground"):
        values = group_poses[group].values()
        assert max(values) - min(values) <= 1


def test_default_downward_dog_uses_the_complete_operator_action_bundle(batch):
    matching = [item for item in batch.items if choices(item)["pose"] == "downward-dog"]
    assert matching
    required = {
        "downward-facing dog pose", "hips raised", "hands and feet grounded", "palms spread",
        "spine lengthened", "legs straight", "full body", "hands and feet in frame",
    }
    for item in matching:
        assert required <= plain_tags(item.prompt)


def test_default_adult_body_type_is_conditional_and_cleans_conflicting_style(recipe, batch):
    expected = {
        "large-breasts": ("large breasts", 80),
        "medium-breasts": ("medium breasts", 10),
        "small-breasts": ("small breasts", 10),
    }
    assert {option.id: option.weight for option in recipe.partition("body-type").options} == {
        id: weight for id, (_tag, weight) in expected.items()
    }
    body = counts(batch, "body-type")
    assert body.keys() == expected.keys()
    for id, (_tag, weight) in expected.items():
        assert abs(body[id] - sum(body.values()) * weight / 100) < 1
    assert sum(body.values()) < 400
    style = "artist:synthetic, " + ", ".join(f"3::{tag}::" for tag in BODY_TAGS)
    cropped = set()
    for item in batch.items:
        selected = choices(item)
        tags = plain_tags(item.prompt)
        resolved = plain_tags(resolve_style(style, item.style_edits))
        assert "adult woman" in tags
        if "body-type" not in selected:
            assert not tags & set(BODY_TAGS)
            assert not resolved & set(BODY_TAGS)
            cropped.add(selected["framing"])
        else:
            tag = expected[selected["body-type"]][0]
            assert tags & set(BODY_TAGS) == {tag}
            assert resolved & set(BODY_TAGS) == {tag}
    assert "close-up" in cropped
    unspecified = recipe.model_copy(deep=True)
    unspecified.partition("subject").options[0].effects.set["age"] = "unspecified"
    assert all("body-type" not in choices(item) for item in sample(unspecified, 20, 10).items)


def test_default_forehead_marks_require_visible_uncovered_forehead(batch):
    marks = counts(batch, "forehead-mark")
    assert abs(marks["red-mark"] - sum(marks.values()) * 0.1) <= 0.5
    style = "artist:synthetic, " + ", ".join(f"3::{tag}::" for tag in FOREHEAD_TAGS)
    hidden_reasons = set()
    for item in batch.items:
        selected = choices(item)
        tags = plain_tags(item.prompt)
        resolved = plain_tags(resolve_style(style, item.style_edits))
        mark = selected.get("forehead-mark")
        if mark is not None:
            assert selected["bangs"] in {"parted", "double-parted"}
            assert selected.get("accessory") != "beret"
        if mark == "red-mark":
            assert {"forehead mark", "red forehead markings"} <= tags
        else:
            assert not (tags | resolved) & set(FOREHEAD_TAGS)
            if selected.get("accessory") == "beret":
                hidden_reasons.add("hat")
            if selected.get("bangs") not in {None, "parted", "double-parted"}:
                hidden_reasons.add("bangs")
            if selected["direction"].startswith("back"):
                hidden_reasons.add("back")
            if selected["pose"] == "child-pose":
                hidden_reasons.add("face-down")
    assert hidden_reasons == {"hat", "bangs", "back", "face-down"}


def test_default_relaxed_expression_and_short_wavy_hair_keep_separate_weights(batch):
    relaxed = short_wavy = 0
    for item in batch.items:
        selected = choices(item)
        tags = plain_tags(item.prompt)
        if selected.get("expression") == "relaxed":
            relaxed += 1
            assert {"relaxed expression", "closed mouth"} <= tags
            if selected["framing"] != "wide-shot":
                assert "eye-color" in selected
            assert "open mouth" in item.style_edits["remove"]
        if selected.get("hairstyle") == "short-wavy":
            short_wavy += 1
            assert {"short hair", "wavy hair"} <= tags
            assert "6::short hair" not in item.prompt and "6::wavy hair" not in item.prompt
    assert relaxed and short_wavy
    direction_counts = counts(batch, "direction")
    assert len(direction_counts) == 8 and set(direction_counts.values()) == {50}
    for item in batch.items:
        if choices(item)["direction"] in {"back-left", "back-right"}:
            assert "rear three-quarter view" in plain_tags(item.prompt)


def test_default_profile_views_clean_both_eye_details_even_with_uncovered_bangs(batch):
    profiles = 0
    for item in batch.items:
        selected = choices(item)
        resolved = plain_tags(resolve_style(
            "artist:synthetic, 3::heterochromia::, relaxed expression", item.style_edits,
        ))
        if selected["direction"] in {"left", "right"}:
            profiles += 1
            assert "heterochromia" not in plain_tags(item.prompt) | resolved
        if selected["direction"].startswith("back") or selected["pose"] == "child-pose":
            assert "relaxed expression" not in resolved
    assert profiles == 100


def test_default_new_clothing_families_share_balanced_quotas(batch):
    families = counts(batch, "outfit-family")
    assert families.keys() == {
        "kimono", "chinese", "dress", "arabian", "school", "cheer",
        "bikini", "slingshot-swimsuit", "bunny-girl", "maid", "miko", "gothic-lolita",
        "business-suit", "tracksuit", "witch", "knight", "nurse", "nun",
    }
    assert max(families.values()) - min(families.values()) <= 1
    for item in batch.items:
        selected = choices(item)
        if selected.get("outfit-family") in {"bikini", "slingshot-swimsuit", "bunny-girl"}:
            assert selected["outfit"] == selected["outfit-family"]
            assert "legwear" not in selected
            if selected["outfit-family"] != "bikini":
                assert "bottom" not in selected
            assert "adult woman" in plain_tags(item.prompt)


@pytest.mark.parametrize("family", ["bikini", "slingshot-swimsuit"])
def test_default_swimwear_has_only_bare_feet_or_sandals_and_no_layered_legwear(batch, family):
    matching = [item for item in batch.items if choices(item).get("outfit-family") == family]
    assert matching
    seen = set()
    conflicts = {"pleated skirt", "harem pants", "pelvic curtain", "socks", "white socks",
                 "black socks", "pantyhose", "black pantyhose", "garter belt"}
    style = "artist:synthetic, " + ", ".join(f"3::{tag}::" for tag in conflicts)
    for item in matching:
        selected = choices(item)
        assert "bunny-accessories" not in selected
        assert not plain_tags(item.prompt) & (conflicts | {"pleated skirt", "harem pants"})
        assert not plain_tags(resolve_style(style, item.style_edits)) & conflicts
        if "footwear-status" in selected:
            seen.add(selected["footwear-status"])
            if selected["footwear-status"] == "none":
                assert selected["shoes"] == "sandals"
            else:
                assert selected["footwear-status"] in {"barefoot", "no-shoes"}
                assert "shoes" not in selected
    assert seen == {"none", "barefoot", "no-shoes"}


def select_template_options(recipe, **selections):
    selected = recipe.model_copy(deep=True)
    for partition, option_id in selections.items():
        for option in selected.partition(partition.replace("_", "-")).options:
            if option_id == "none":
                # A none-only eligible set deliberately means conflict. Preserve a
                # real choice while quota allocation assigns every item to none.
                option.weight = 1_000_000 if option.none else 0.000001
            else:
                option.disabled = option.id != option_id
    return selected


@pytest.mark.parametrize(("framing", "direction"), [
    ("full-body", "front"), ("full-body", "back"), ("cowboy-shot", "front"),
    ("upper-body", "front"), ("portrait", "front"), ("close-up", "front"),
])
def test_default_bunny_kit_locks_headwear_and_shoes_and_respects_visible_parts(
    recipe, framing, direction,
):
    selected_recipe = select_template_options(
        recipe, pose_group="ordinary", framing=framing, direction=direction,
        outfit_family="bunny-girl",
    )
    result = sample(selected_recipe, 24, 81)
    assert len(result.items) == 24 and not result.stats.stale_dependency
    kit = {"rabbit ears", "fake animal ears", "detached collar", "bowtie", "wrist cuffs",
           "rabbit tail", "black pantyhose", "high heels"}
    conflicts = {"barefoot", "toes", "beret", "hair ribbon", "white socks", "black socks",
                 "bikini", "swimsuit", "slingshot swimsuit"}
    style = "artist:synthetic, " + ", ".join(f"3::{tag}::" for tag in kit | conflicts)
    for item in result.items:
        selected = choices(item)
        tags = plain_tags(item.prompt)
        if framing == "close-up":
            assert "outfit-family" not in selected and "bunny-accessories" not in selected
            assert not tags & kit
            continue
        expected = {"detached collar"}
        if selected["fantasy"] != "demon-horns":
            expected |= {"rabbit ears", "fake animal ears"}
        else:
            assert selected["bunny-accessories"] == "horn-compatible"
            assert "demon horns" in tags
        if direction != "back":
            expected.add("bowtie")
        if framing != "portrait":
            expected.add("wrist cuffs")
        if framing in {"full-body", "cowboy-shot"}:
            expected.add("black pantyhose")
            if direction == "back":
                expected.add("rabbit tail")
        if framing == "full-body":
            expected.add("high heels")
            assert selected["footwear-status"] == "bunny-heels"
            assert selected["shoes"] == "high-heels"
        else:
            assert "footwear-status" not in selected and "shoes" not in selected
        assert tags & kit == expected
        assert "playboy bunny" in tags
        assert selected.get("accessory") not in {"ribbon", "beret"}
        resolved = plain_tags(resolve_style(style, item.style_edits))
        assert not resolved & (kit - expected | conflicts)


@pytest.mark.parametrize(("family", "framing"), [
    ("bikini", "portrait"), ("slingshot-swimsuit", "upper-body"),
    ("bunny-girl", "cowboy-shot"), ("bunny-girl", "portrait"),
])
def test_default_new_outfits_fit_item_limits_in_cropped_back_night_views(recipe, family, framing):
    selected_recipe = select_template_options(
        recipe, pose_group="ordinary", framing=framing, direction="back",
        outfit_family=family, scene="forest", time="night", skin="none",
    )
    result = sample(selected_recipe, 32, 52)
    assert result.stats.produced == 32 and result.stats.overflow == 0
    assert result.stats.stale_dependency == 0
    for item in result.items:
        DatasetItem(id=item.id, prompt=item.prompt, draws=item.draws, style_edits=item.style_edits)


@pytest.mark.parametrize("family", [
    "maid", "miko", "gothic-lolita", "business-suit", "tracksuit", "witch", "knight",
    "nurse", "nun",
])
@pytest.mark.parametrize("fantasy", ["none", "demon-horns"])
def test_default_added_costumes_lock_compatible_parts_and_preserve_fantasy(recipe, family, fantasy):
    forced = select_template_options(
        recipe, pose_group="ordinary", framing="full-body", direction="front",
        outfit_family=family, fantasy=fantasy,
    )
    result = sample(forced, 36, 519)
    assert result.stats.produced == 36 and not result.stats.overflow
    assert not result.stats.stale_dependency and not result.stats.warnings
    assert all("conflict" not in stat.skips and not stat.quota_misses
               for stat in result.stats.partitions)
    for item in result.items:
        selected, tags = choices(item), plain_tags(item.prompt)
        assert selected["outfit-family"] == family
        if family == "business-suit":
            assert selected["bottom"] in {"pencil-skirt", "trousers"}
        elif family in {"miko", "tracksuit", "knight"}:
            assert selected["bottom"] == {
                "miko": "red-hakama", "tracksuit": "track-pants", "knight": "armored-skirt",
            }[family]
        elif family == "nurse" and selected["outfit"] == "nurse-separates":
            assert selected["bottom"] == "nurse-pants"
        else:
            assert "bottom" not in selected
        if family in {"maid", "gothic-lolita", "witch", "nurse", "nun"}:
            assert selected.get("accessory") not in {"beret", "ribbon"}
        if fantasy == "demon-horns":
            assert "demon horns" in tags and "costume-headwear" not in selected
            assert not tags & set(COSTUME_HEADWEAR)
        if family == "miko":
            assert {"white kosode", "red hakama"} <= tags
            assert selected.get("shoes") in {None, "geta", "zori"}
            assert selected.get("legwear") in {None, "none", "tabi"}
        elif family == "knight":
            assert {"breastplate", "pauldrons", "gauntlets", "greaves", "armored boots"} <= tags
            assert selected["footwear-status"] == "armor-boots"
            assert selected["shoes"] == "armored-boots"
            assert "barefoot" not in tags and "legwear" not in selected
        elif family == "tracksuit":
            assert selected.get("shoes") in {None, "sneakers"}
        elif family == "nurse":
            assert selected.get("shoes") in {None, "flats", "low-heels"}
        DatasetItem(id=item.id, prompt=item.prompt, draws=item.draws, style_edits=item.style_edits)


@pytest.mark.parametrize("family", [
    "maid", "miko", "gothic-lolita", "business-suit", "tracksuit", "witch", "knight",
    "nurse", "nun",
])
@pytest.mark.parametrize("framing", ["portrait", "upper-body", "cowboy-shot"])
def test_default_added_costume_crops_fit_limits_and_remove_invisible_equipment(
    recipe, family, framing,
):
    forced = select_template_options(
        recipe, pose_group="ordinary", framing=framing, direction="back",
        outfit_family=family, fantasy="none", scene="forest", time="night", skin="none",
    )
    result = sample(forced, 16, 633)
    for item in result.items:
        selected, tags = choices(item), plain_tags(item.prompt)
        assert "shoes" not in selected and "footwear-status" not in selected
        assert not tags & {"armored boots", "high heels", "low heels"}
        if framing in {"portrait", "upper-body"}:
            assert not any("skirt" in tag or "pants" in tag or "hakama" in tag for tag in tags)
            assert "greaves" not in tags and "petticoat" not in tags
        if framing == "portrait":
            assert "gauntlets" not in tags
        DatasetItem(id=item.id, prompt=item.prompt, draws=item.draws, style_edits=item.style_edits)
    assert result.stats.produced == 16 and not result.stats.overflow
    assert not result.stats.stale_dependency


def test_default_nun_veil_suppresses_all_hidden_hair_details_in_content_and_style(recipe):
    forced = select_template_options(
        recipe, pose_group="ordinary", framing="portrait", direction="back",
        outfit_family="nun", fantasy="long-ears", scene="forest", time="night", skin="none",
    )
    style = "artist:synthetic, " + ", ".join(f"3::{tag}::" for tag in HAIR_TAGS)
    for item in sample(forced, 24, 52).items:
        selected = choices(item)
        assert {"nun veil", "wimple", "hair covered"} <= plain_tags(item.prompt)
        assert not {"hairstyle", "bangs", "hair-color", "forehead-mark"} & selected.keys()
        assert selected.get("accessory") != "earrings"
        resolved = plain_tags(resolve_style(style, item.style_edits))
        assert not (plain_tags(item.prompt) | resolved) & (set(HAIR_TAGS) | set(EAR_TAGS))
        assert len(item.style_edits["remove"]) <= 192


@pytest.mark.parametrize("socks", ["white-socks", "black-socks", "tabi"])
def test_default_kimono_allows_socks_with_or_without_shoes_but_never_when_barefoot(recipe, socks):
    forced = select_template_options(
        recipe, pose_group="ordinary", framing="full-body", outfit_family="kimono", legwear=socks,
    )
    result = sample(forced, 40, 516)
    shod = barefoot = shoeless = 0
    for item in result.items:
        selected = choices(item)
        if selected["footwear-status"] == "barefoot":
            barefoot += 1
            assert "legwear" not in selected
        elif selected["footwear-status"] == "no-shoes":
            shoeless += 1
            assert selected["legwear"] == socks and "shoes" not in selected
        else:
            shod += 1
            assert selected["legwear"] == socks and selected["shoes"] in {"geta", "zori"}
    assert (barefoot, shoeless, shod) == (22, 6, 12)


@pytest.mark.parametrize("pose", ["standing-prayer", "kneeling-prayer", "palms-together-prayer"])
@pytest.mark.parametrize("family", ["nun", "school", "knight"])
def test_default_prayer_is_universal_and_occupies_both_visible_hands(recipe, pose, family):
    forced = select_template_options(
        recipe, pose_group="ordinary", framing="full-body", pose=pose, outfit_family=family,
    )
    result = sample(forced, 12, 681)
    for item in result.items:
        selected, tags = choices(item), plain_tags(item.prompt)
        assert selected["pose"] == pose and selected["outfit-family"] == family
        assert {"praying", "hands in frame"} <= tags
        assert "hands" not in selected
        assert not tags & {"holding cup", "waving", "hands on own hips"}
    assert all("conflict" not in stat.skips for stat in result.stats.partitions)


@pytest.mark.parametrize("framing", ["close-up", "portrait"])
def test_default_prayer_requires_hands_in_the_frame(recipe, framing):
    forced = select_template_options(recipe, pose_group="ordinary", framing=framing)
    assert all("praying" not in plain_tags(item.prompt) for item in sample(forced, 40, 23).items)


def test_default_color_attributes_keep_prompts_clean_and_coordinate_matching_clothes(recipe):
    assert all("{color}" not in option.tags + option.label
               for part in recipe.partitions for option in part.options)
    for family, outfit, targets in [
        ("bikini", "bikini", ["bikini top", "bikini bottom"]),
        ("tracksuit", "tracksuit", ["tracksuit jacket", "track pants"]),
        ("nurse", "nurse-separates", ["nurse shirt", "nurse pants"]),
    ]:
        forced = select_template_options(
            recipe, pose_group="ordinary", framing="full-body", outfit_family=family, outfit=outfit,
        )
        for item in sample(forced, 16, 852).items:
            draw = next(draw for draw in item.draws if draw["partition"] == "outfit")
            bottom = next(draw for draw in item.draws if draw["partition"] == "bottom")
            assert bottom["values"]["color"] == draw["values"]["color"]
            color = next(tag for id, tag, _label in COLORS if id == draw["values"]["color"])
            assert {f"{color} {target}" for target in targets} <= plain_tags(item.prompt)


@pytest.mark.parametrize(("family", "outfit", "bottom", "lower_tags"), [
    ("miko", "miko", "red-hakama", ["red hakama"]),
    ("bikini", "bikini", "bikini-bottom",
     ["bikini bottom", *(f"{color} bikini bottom" for _id, color, _label in COLORS)]),
    ("tracksuit", "tracksuit", "track-pants",
     ["track pants", *(f"{color} track pants" for _id, color, _label in COLORS)]),
    ("nurse", "nurse-separates", "nurse-pants",
     ["nurse pants", *(f"{color} nurse pants" for _id, color, _label in COLORS)]),
    ("knight", "knight", "armored-skirt", ["armored skirt", "greaves"]),
])
@pytest.mark.parametrize("framing", ["full-body", "upper-body", "portrait"])
def test_default_split_bottoms_follow_lower_visibility_in_content_and_style(
    recipe, family, outfit, bottom, lower_tags, framing,
):
    forced = select_template_options(
        recipe, pose_group="ordinary", framing=framing, outfit_family=family, outfit=outfit,
        direction="back", scene="forest", time="night", skin="none",
    )
    baseline = "artist:synthetic, " + ", ".join(f"3::{tag}::" for tag in lower_tags)
    result = sample(forced, 8, 621)
    for item in result.items:
        selected = choices(item)
        if framing == "full-body":
            assert selected["bottom"] == bottom
            assert plain_tags(item.prompt) & set(lower_tags)
        else:
            assert "bottom" not in selected
            assert not plain_tags(item.prompt) & set(lower_tags)
            assert not plain_tags(resolve_style(baseline, item.style_edits)) & set(lower_tags)
        DatasetItem(id=item.id, prompt=item.prompt, draws=item.draws, style_edits=item.style_edits)
    assert not result.stats.stale_dependency and not result.stats.overflow


@pytest.mark.parametrize("seed", [0, 911, 4242])
def test_default_close_up_removes_unselected_clothing_parts_from_baseline_style(recipe, seed):
    forced = select_template_options(
        recipe, pose_group="ordinary", framing="close-up", direction="back",
        scene="forest", time="night", skin="none",
    )
    parts = {"red hakama", "armored skirt", "greaves", "petticoat"} | {
        f"{color + ' ' if color else ''}{part}"
        for color in ["", *(color for _id, color, _label in COLORS)]
        for part in ["bikini top", "bikini bottom", "track pants", "nurse pants"]
    }
    baseline = "artist:synthetic, " + ", ".join(f"3::{tag}::" for tag in sorted(parts))
    for item in sample(forced, 8, seed).items:
        assert "outfit-family" not in choices(item)
        assert not plain_tags(item.prompt) & parts
        assert not plain_tags(resolve_style(baseline, item.style_edits)) & parts
        assert len(item.style_edits["remove"]) <= 192
        DatasetItem(id=item.id, prompt=item.prompt, draws=item.draws, style_edits=item.style_edits)


@pytest.mark.parametrize(("family", "outfit", "bottom"), [
    ("chinese", "hanfu", None), ("dress", "long-dress", None),
    ("witch", "witch-robe", None), ("nun", "nun", None),
    ("nurse", "nurse-separates", "nurse-pants"),
    ("arabian", "arabian", "harem-pants"),
    ("business-suit", "business-suit", "trousers"),
])
def test_default_long_clothing_allows_socked_feet_without_shoes(recipe, family, outfit, bottom):
    selections = {
        "pose_group": "ordinary", "framing": "full-body", "outfit_family": family,
        "outfit": outfit, "footwear_status": "no-shoes", "legwear": "white-socks",
    }
    if bottom is not None:
        selections["bottom"] = bottom
    forced = select_template_options(recipe, **selections)
    baseline = "artist:synthetic, white socks, " + ", ".join(
        f"3::{tag}::" for tag in [*FOOTWEAR_TAGS, "barefoot", "toes", "toenail polish"]
    )
    for item in sample(forced, 8, 923).items:
        selected = choices(item)
        assert selected["footwear-status"] == "no-shoes"
        assert selected["legwear"] == "white-socks" and "shoes" not in selected
        assert "white socks" in plain_tags(item.prompt)
        resolved = plain_tags(resolve_style(baseline, item.style_edits))
        assert "white socks" in resolved
        assert not resolved & {*FOOTWEAR_TAGS, "barefoot", "toes", "toenail polish"}
        assert not set(SOCK_TAGS) & set(item.style_edits["remove"])
