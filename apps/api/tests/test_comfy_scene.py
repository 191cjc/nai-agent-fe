"""Scene compiler parity with the verified ComfyUI graphs, pose rendering and prompt rules.

Fixtures in ``fixtures/comfy_scene`` are the real API graphs of the accepted 11-19/11-20
test pages (assistant-authored prompts, no private data). Pose parity is checked against
a port of the reference pose script; all images are synthetic skeletons.
"""

import dataclasses
import hashlib
import io
import json
import math
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw
from pydantic import ValidationError

from novelai_api.comfy.presets import SEED_CHARACTERS, builtin_poses
from novelai_api.comfy.scene import (
    COLORS,
    LIMBS,
    CharacterPreset,
    ComfyScene,
    ComfySceneCanvas,
    ComfySceneFigure,
    SceneError,
    auto_region,
    base_text,
    compile_scene,
    figure_detail_texts,
    figure_negatives,
    figure_text,
    render_pose,
    rendered_conflicts,
    repaint_seed,
)

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).parent / "fixtures" / "comfy_scene"
HEILONG, BAILONG, MIYA = (f"00000000-0000-4000-8000-00000000000{i}" for i in (1, 2, 3))
PRESETS = {preset_id: CharacterPreset(id=preset_id, **seed.model_dump())
           for preset_id, seed in zip((HEILONG, BAILONG, MIYA), SEED_CHARACTERS, strict=True)}
NEGATIVE = (
    "worst quality, old, early, low quality, lowres, signature, username, bad id, bad hands, "
    "mutated hands, extra arms, extra legs, fused bodies, multiple views, {n}girls, 1boy, "
    "male focus, multicolored hair, two-tone hair, heterochromia, solo"
)
SEED = 759611912105699
POSES = {pose.key: pose for pose in builtin_poses()}


def _is_link(value) -> bool:
    return isinstance(value, list) and len(value) == 2 and isinstance(value[0], str) \
        and isinstance(value[1], int)


def canonical(graph: dict) -> list[str]:
    """Node multiset reachable from SaveImage, with links replaced by upstream signatures.

    Node ids, titles, SaveImage prefixes and the pose file name are not semantic.
    """
    memo: dict[str, str] = {}

    def signature(node_id: str) -> str:
        if node_id not in memo:
            node = graph[node_id]
            inputs = {}
            for name, value in node["inputs"].items():
                inputs[name] = ["link", signature(value[0]), value[1]] if _is_link(value) \
                    else value
            if node["class_type"] == "SaveImage":
                inputs.pop("filename_prefix", None)
            if node["class_type"] == "LoadImage":
                inputs["image"] = "<pose>"
            text = json.dumps([node["class_type"], inputs], sort_keys=True, ensure_ascii=False)
            memo[node_id] = node["class_type"] + ":" + hashlib.sha256(text.encode()).hexdigest()
        return memo[node_id]

    live: set[str] = set()
    pending = [node_id for node_id, node in graph.items() if node["class_type"] == "SaveImage"]
    while pending:
        node_id = pending.pop()
        if node_id not in live:
            live.add(node_id)
            pending.extend(v[0] for v in graph[node_id]["inputs"].values() if _is_link(v))
    return sorted(signature(node_id) for node_id in live)


def strip_te(graph: dict) -> dict:
    """The graph without the figure text-encoder LoRAs (``{n}c`` LoraLoader with model
    strength 0, ``{n}n`` CLIPNegPip on it), their prompts re-linked to the shared clip.

    The verified jobs predate them (character LoRAs were model-only until 12-08)."""
    te = {node_id for node_id, node in graph.items()
          if node["class_type"] == "LoraLoader" and node_id.endswith("c")
          and node["inputs"]["strength_model"] == 0.0}
    shared = {json.dumps(node["inputs"]["clip"]): node_id for node_id, node in graph.items()
              if node["class_type"] == "CLIPNegPip" and node["inputs"]["clip"][0] not in te}
    links = {}
    for node_id in te:
        links[node_id] = graph[node_id]["inputs"]["clip"]
    for node_id, node in graph.items():
        if node["class_type"] == "CLIPNegPip" and node["inputs"]["clip"][0] in te:
            source = json.dumps(graph[node["inputs"]["clip"][0]]["inputs"]["clip"])
            links[node_id] = [shared[source], 1]
    plain = {}
    for node_id, node in graph.items():
        if node_id in links:
            continue
        inputs = {name: links[value[0]] if _is_link(value) and value[0] in links else value
                  for name, value in node["inputs"].items()}
        plain[node_id] = {**node, "inputs": inputs}
    return plain


def scene_from_pose(key: str, characters: list[str | None], **overrides) -> ComfyScene:
    pose = POSES[key]
    figures = []
    for figure, preset_id in zip(pose.figures, characters, strict=True):
        features = PRESETS[preset_id].positive + ", " if preset_id else ""
        figures.append({"joints": figure.joints, "region": figure.region.model_dump(),
                        "character_preset": preset_id,
                        "prompt": f"1girl, {features}{figure.action}"})
    body = {"canvas": {"w": pose.aspect_w, "h": pose.aspect_h, "line_width": pose.line_width},
            "base_prompt": pose.base_prompt, "figures": figures,
            "negative": NEGATIVE.format(n=len(figures) + 1), **overrides}
    return ComfyScene.model_validate(body)


def fixture(name: str, seed: int | None = None) -> dict:
    """A verified graph; with ``seed``, its repaint passes (verified with the old fixed
    seeds 1, 2, 3) take the per-image seeds the compiler now derives from ``seed``."""
    graph = json.loads((FIXTURES / name).read_text())
    if seed is not None:
        # Repaint passes are the partial-denoise samplers, numbered by their old seed.
        for node in graph.values():
            if node["class_type"] == "KSampler" and node["inputs"]["denoise"] < 1:
                number = node["inputs"]["seed"] - 1
                assert 0 <= number < 6
                node["inputs"]["seed"] = repaint_seed(seed, number)
    return graph


def test_duo_t4_matches_verified_graph() -> None:
    # The verified graphs predate conflict negatives.
    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG], conflict_negatives="off")
    compiled = compile_scene(scene, PRESETS, SEED)
    expected = fixture("verified_duo_t4.json", SEED)
    assert {"1001c", "1001n", "1002c", "1002n"} <= set(compiled.graph)
    assert canonical(strip_te(compiled.graph)) == canonical(expected)
    texts = {n["inputs"]["text"] for n in compiled.graph.values() if "text" in n["inputs"]}
    assert texts == {n["inputs"]["text"] for n in expected.values() if "text" in n["inputs"]}
    assert compiled.outputs == {"9": "final"} and compiled.seed_node == "3"
    assert compiled.graph["141"]["inputs"]["image"] == f"{compiled.pose_sha256}.png"
    assert compiled.pose_sha256 == hashlib.sha256(compiled.pose_png).hexdigest()
    assert compiled.loras == ["aoqistyle.safetensors", "aoqiheilong_v2.safetensors",
                              "aoqibailong_v2.safetensors"]


def test_duo_regional_repaint_matches_verified_graph() -> None:
    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG],
                            repaint={"mode": "regional"}, conflict_negatives="off")
    compiled = compile_scene(scene, PRESETS, SEED)
    # The verified job also carried the unused T4 prompt nodes 61/62; ComfyUI only runs
    # nodes reachable from outputs, which is what the canonical form compares.
    expected = fixture("verified_duo_regional_repaint.json", SEED)
    assert {"1301c", "1301n", "1302c", "1302n"} <= set(compiled.graph)
    assert canonical(strip_te(compiled.graph)) == canonical(expected)
    loras = [n["inputs"]["strength_model"] for n in compiled.graph.values()
             if n["class_type"] == "LoraLoaderModelOnly"]
    assert sorted(loras) == [0.35, 0.35, 0.7, 0.7]


def test_trio_t4_matches_verified_graph() -> None:
    scene = scene_from_pose("close-trio", [HEILONG, MIYA, BAILONG], conflict_negatives="off")
    expected = fixture("verified_trio_t4.json", SEED)
    # Known slip in the verified job: its repaint negative still said "3girls" while the
    # first pass said "4girls". The compiler uses one scene negative for both.
    assert expected["62"]["inputs"]["text"] == expected["7"]["inputs"]["text"].replace(
        "4girls", "3girls")
    expected["62"]["inputs"]["text"] = expected["7"]["inputs"]["text"]
    compiled = compile_scene(scene, PRESETS, SEED)
    assert canonical(strip_te(compiled.graph)) == canonical(expected)
    assert "blonde hair girl in middle" in compiled.graph["6"]["inputs"]["text"]


def test_single_figure_is_comparable_to_verified_single_t4() -> None:
    expected = fixture("verified_single_t4.json", 1083086788469425)
    miya = CharacterPreset(id=MIYA, name="Miya", lora_name="aoqimiya_v2.safetensors",
                           trigger="aoqimiya", strength=1.0, positive="", negative="")
    pose = POSES["single-stand"]
    scene = ComfyScene.model_validate({
        "canvas": {"w": 832, "h": 1216}, "base_prompt": "simple background",
        "negative": expected["7"]["inputs"]["text"],
        "figures": [{"joints": pose.figures[0].joints, "character_preset": MIYA,
                     "prompt": "1girl, solo, mature female, blonde hair, curly hair, "
                               "hair between eyes, green eyes, white sweater, white thighhighs, "
                               "upper body, looking at viewer, smile"}],
    })
    graph = compile_scene(scene, {MIYA: miya}, 1083086788469425).graph
    # Same prompts, negative, sampler and T4 chain as the verified single job ...
    assert graph["6"]["inputs"]["text"] == expected["6"]["inputs"]["text"]
    assert graph["61"]["inputs"]["text"] == expected["13"]["inputs"]["text"]
    assert graph["62"]["inputs"]["text"] == expected["14"]["inputs"]["text"]
    samplers = sorted((n["inputs"]["seed"], n["inputs"]["steps"], n["inputs"]["denoise"])
                      for n in graph.values() if n["class_type"] == "KSampler")
    assert samplers == sorted((n["inputs"]["seed"], n["inputs"]["steps"], n["inputs"]["denoise"])
                              for n in expected.values() if n["class_type"] == "KSampler")
    # ... but the character LoRA is model-only (consistent with multi-figure scenes), there is
    # no regional coupling, and the skeleton drives an OpenPose ControlNet.
    char = [n for n in graph.values() if n["class_type"] == "LoraLoaderModelOnly"]
    assert [(n["inputs"]["lora_name"], n["inputs"]["strength_model"]) for n in char] == [
        ("aoqimiya_v2.safetensors", 1.0)]
    classes = {n["class_type"] for n in graph.values()}
    assert "AttentionCouplePPM" not in classes and "ControlNetApplyAdvanced" in classes


def test_zero_figures_off_and_keep_first_pass_variants() -> None:
    plain = compile_scene(ComfyScene(base_prompt="scenery", repaint={"mode": "off"}), {}, 5)
    classes = sorted(n["class_type"] for n in plain.graph.values())
    assert classes == ["CLIPTextEncode", "CLIPTextEncode", "CheckpointLoaderSimple",
                       "EmptyLatentImage", "KSampler", "LoraLoader", "SaveImage", "VAEDecode"]
    assert plain.pose_png is None and plain.graph["3"]["inputs"]["seed"] == 5
    assert plain.graph["8"]["inputs"]["samples"] == ["3", 0]

    scene = scene_from_pose("close-duo-stand", [HEILONG, None], keep_first_pass=True,
                            style={"lora": None, "trigger": ""},
                            repaint={"passes": [0.5, 0.4], "scale": 1.25})
    compiled = compile_scene(scene, PRESETS, 1)
    graph = compiled.graph
    assert compiled.outputs == {"9": "final", "81": "first_pass"}
    assert graph["81"]["inputs"]["images"] == ["80", 0]
    assert graph["82"]["inputs"]["scale_by"] == 1.25
    assert [graph[k]["inputs"]["denoise"] for k in ("88", "89")] == [0.5, 0.4]
    assert graph["88"]["inputs"]["model"] == ["4", 0]  # no style LoRA: plain checkpoint
    loras = [n for n in graph.values() if n["class_type"] == "LoraLoaderModelOnly"]
    assert len(loras) == 1  # the second figure has no LoRA ...
    second = graph["1102"]["inputs"]["text"]
    assert second.startswith("masterpiece") and "aoqi" not in second  # ... and no trigger
    assert not graph["6"]["inputs"]["text"].startswith(",")


def test_many_figures_get_unique_nodes_and_warning() -> None:
    joints = POSES["single-stand"].figures[0].joints
    figures = []
    for index in range(5):
        shifted = [((j[0] - 0.5) / 3 + (index + 0.5) / 5, j[1]) if j else None for j in joints]
        figures.append({"joints": shifted, "character_preset": HEILONG, "prompt": "1girl"})
    compiled = compile_scene(ComfyScene(figures=figures, repaint={"mode": "regional"}),
                             PRESETS, 1)
    couple = compiled.graph["50"]["inputs"]
    assert [k for k in couple if k.startswith("cond_")] == [f"cond_{i}" for i in range(1, 6)]
    assert len(compiled.graph["114"]["inputs"]) == 3 + 10
    assert compiled.warnings and compiled.loras == ["aoqistyle.safetensors",
                                                    "aoqiheilong_v2.safetensors"]


def test_conflict_negatives_default_on_for_several_figures_and_follow_toggle() -> None:
    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG])
    assert scene.conflict_negatives == "auto"
    negatives = dict(figure_negatives(scene, PRESETS, 0))
    # Heilong vs Bailong: preset negatives stay as written (1.0), the other's horn colour
    # only (both have dragon horns), clothes lightly; shared tags and body words never.
    assert negatives["brown hair"] == 1.0 and negatives["purple eyes"] == 1.0
    assert negatives["white horns"] == 1.0 and "horns" not in negatives
    assert negatives["white gloves"] == 0.8 and negatives["double bun"] == 1.0
    shared = {"very long hair", "dragon horns", "huge breasts", "frilled leotard", "leg ribbon",
              "single thighhigh"}
    assert shared.isdisjoint(negatives)
    tags = [tag for tag, _weight in figure_negatives(scene, PRESETS, 0)]
    assert len(tags) == len({tag.lower() for tag in tags})
    manual = [tag.strip() for tag in PRESETS[HEILONG].negative.split(",")]
    assert tags[:len(manual)] == manual  # manual negatives first, unchanged
    text = compile_scene(scene, PRESETS, 1).graph["1101"]["inputs"]["text"]
    assert "(brown hair:-1.0)" in text and "(white gloves:-0.8)" in text
    assert "(white horns:-1.0)" in text and "(hat" not in text

    off = scene_from_pose("close-duo-stand", [HEILONG, BAILONG], conflict_negatives="off")
    assert dict(figure_negatives(off, PRESETS, 0)) == {tag: 1.0 for tag in manual}
    single = scene_from_pose("single-stand", [HEILONG])
    assert dict(figure_negatives(single, PRESETS, 0)) == {tag: 1.0 for tag in manual}

    extra = off.model_copy(update={"figures": [
        off.figures[0].model_copy(update={"extra_negative": "hat, (cat ears:-0.5), white hair"}),
        off.figures[1]]})
    tags = [tag for tag, _weight in figure_negatives(extra, PRESETS, 0)]
    assert "hat" in tags and "(cat ears:-0.5)" in tags and "white hair" not in tags
    text = compile_scene(extra, PRESETS, 1).graph["1101"]["inputs"]["text"]
    assert "(hat:-1.0)" in text and "(cat ears:-0.5)" in text


def test_conflict_negatives_legacy_cross_negatives() -> None:
    pose = POSES["close-duo-stand"]
    body = {"figures": [{"joints": figure.joints} for figure in pose.figures]}
    assert ComfyScene.model_validate(body).conflict_negatives == "auto"
    for legacy, mode in ((False, "off"), (True, "auto")):
        scene = ComfyScene.model_validate({**body, "cross_negatives": legacy})
        assert scene.conflict_negatives == mode
    # The new key wins over a stale legacy one.
    scene = ComfyScene.model_validate({**body, "cross_negatives": False,
                                       "conflict_negatives": "auto"})
    assert scene.conflict_negatives == "auto"


def test_conflict_negatives_without_presets_and_trio_limit() -> None:
    no_other = scene_from_pose("close-duo-stand", [HEILONG, None])
    assert [w for _tag, w in figure_negatives(no_other, PRESETS, 0)] == \
        [1.0] * len(PRESETS[HEILONG].negative.split(","))
    # A figure without a preset is still protected from the others' features.
    assert ("white hair", 1.0) in figure_negatives(no_other, PRESETS, 1)
    trio = scene_from_pose("close-trio", [HEILONG, MIYA, BAILONG])
    for index in range(3):
        automatic = [tag for tag, _weight in figure_negatives(trio, PRESETS, index)
                     if tag not in split_tags_of(trio, index)]
        assert len(automatic) <= 24
    miya = dict(figure_negatives(trio, PRESETS, 1))
    assert miya["horns"] == 1.0 and miya["dragon horns"] == 1.0 and miya["wings"] == 1.0
    assert "mature female" not in dict(figure_negatives(trio, PRESETS, 0))


def test_conflict_negatives_plain_form_for_base_and_face_detailer() -> None:
    # Presets without hand-written negatives: the conflicts carry the whole job.
    presets = {key: dataclasses.replace(preset, negative="") for key, preset in PRESETS.items()}
    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG])
    _positive, negative = figure_detail_texts(scene, presets, 0)
    assert negative.startswith(scene.negative)
    assert "(brown hair:1.3)" in negative and "(white gloves:0.8)" in negative
    assert ", white horns" in negative and "-1." not in negative
    skeleton = rendered_conflicts(scene, presets)
    assert "(brown hair:-1.3)" in skeleton[0] and "(white hair:-1.3)" in skeleton[1]
    based = ComfyScene.model_validate({**scene.model_dump(mode="json"), "base": {
        "generation_id": "00000000-0000-4000-8000-000000000009"}})
    assert "(brown hair:1.3)" in rendered_conflicts(based, presets)[0]
    off = scene.model_copy(update={"conflict_negatives": "off"})
    assert rendered_conflicts(off, presets) == [[], []]


def split_tags_of(scene: ComfyScene, index: int) -> set[str]:
    preset = PRESETS[str(scene.figures[index].character_preset)]
    return {tag.strip() for tag in preset.negative.split(",")}


def test_position_hints_placement_placeholder_and_vertical_skip() -> None:
    scene = scene_from_pose("close-duo-stand", [BAILONG, HEILONG])
    assert ("side-by-side, brown hair girl on left, white hair girl on right, standing"
            in base_text(scene, PRESETS))
    manual = scene.model_copy(update={"base_prompt": "{positions}, 2girls, park"})
    assert base_text(manual, PRESETS).endswith(
        "highres, brown hair girl on left, white hair girl on right, 2girls, park")
    assert "{positions}" not in base_text(manual.model_copy(update={"position_hints": False}),
                                          PRESETS)
    off = scene.model_copy(update={"position_hints": False})
    assert "on left" not in base_text(off, PRESETS)
    stacked = scene_from_pose("vertical-shoulder", [HEILONG, BAILONG])
    assert "on left" not in base_text(stacked, PRESETS)


def test_scene_validation_rejects_bad_input() -> None:
    joints = POSES["single-stand"].figures[0].joints
    bad = [
        {"canvas": {"w": 1001, "h": 832}},
        {"figures": [{"joints": joints[:17]}]},
        {"figures": [{"joints": [[float("nan"), 0.5]] + joints[1:]}]},
        {"figures": [{"joints": joints, "region": {"x": 0.8, "y": 0, "w": 0.5, "h": 1}}]},
        {"style": {"lora": "../x.safetensors"}},
        {"sampler": {"name": "euler; rm -rf"}},
        {"sampler": {"checkpoint": "../../etc/passwd"}},
        {"controlnet": {"start": 0.8, "end": 0.2}},
        {"repaint": {"passes": []}},
        {"base_prompt": "line\x00break"},
        {"unknown": True},
        {"count": 501},
    ]
    for body in bad:
        with pytest.raises(ValidationError):
            ComfyScene.model_validate(body)
    hidden = [None] * 18
    with pytest.raises(SceneError) as error:
        compile_scene(ComfyScene(figures=[{"joints": hidden}, {"joints": joints}]), {}, 1)
    assert error.value.code == "comfy_scene_region_missing"
    with pytest.raises(SceneError) as error:
        compile_scene(ComfyScene(figures=[{"joints": joints, "character_preset": HEILONG}]),
                      {}, 1)
    assert error.value.code == "comfy_scene_preset_missing"


def _reference_close(size, scale, figures) -> Image.Image:
    """Port of research/pose_close_reference.py (absolute coordinates, dict draw order)."""
    base = {0: (0, .085), 1: (0, .17), 2: (-.085, .18), 5: (.085, .18), 3: (-.11, .33),
            6: (.11, .33), 4: (-.12, .47), 7: (.12, .47), 8: (-.055, .50), 11: (.055, .50),
            9: (-.06, .71), 12: (.06, .71), 10: (-.06, .92), 13: (.06, .92),
            14: (-.018, .07), 15: (.018, .07), 16: (-.04, .08), 17: (.04, .08)}
    variants = {"base": base, "wave": {**base, 3: (-.15, .13), 4: (-.13, .01)},
                "hips": {**base, 3: (-.15, .33), 4: (-.07, .48), 6: (.15, .33), 7: (.07, .48)}}
    width, height = size
    image = Image.new("RGB", size)
    draw = ImageDraw.Draw(image)
    h, top = height * scale, height * .04
    for cx, variant in figures:
        points = {k: (cx * width + x * h, top + y * h) for k, (x, y) in variants[variant].items()}
        sw = max(4, int(h / 90))
        for i, (a, b) in enumerate(LIMBS):
            (x1, y1), (x2, y2) = points[a - 1], points[b - 1]
            length = math.hypot(x2 - x1, y2 - y1)
            angle = math.atan2(y2 - y1, x2 - x1)
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            polygon = [(mx + math.cos(angle) * length / 2 * math.cos(t)
                        - math.sin(angle) * sw * math.sin(t),
                        my + math.sin(angle) * length / 2 * math.cos(t)
                        + math.cos(angle) * sw * math.sin(t))
                       for t in [j * math.pi / 18 for j in range(36)]]
            draw.polygon(polygon, fill=tuple(int(c * .6) for c in COLORS[i]))
        for k, (x, y) in points.items():
            draw.ellipse([x - sw, y - sw, x + sw, y + sw], fill=COLORS[k])
    return image


@pytest.mark.parametrize(("key", "size", "scale", "figures"), [
    ("close-duo-stand", (1216, 832), 1.45, [(.34, "base"), (.66, "base")]),
    ("close-duo-wave-hips", (1216, 832), 1.45, [(.34, "wave"), (.66, "hips")]),
    ("close-trio", (1536, 768), 1.35, [(.24, "base"), (.5, "hips"), (.76, "wave")]),
])
def test_builtin_pose_renders_like_the_reference_script(key, size, scale, figures) -> None:
    pose = POSES[key]
    canvas = ComfySceneCanvas(w=pose.aspect_w, h=pose.aspect_h, line_width=pose.line_width)
    rendered = Image.open(io.BytesIO(render_pose(canvas, [f.joints for f in pose.figures])))
    reference = _reference_close(size, scale, figures)
    assert rendered.size == reference.size and rendered.mode == "RGB"
    assert ImageChops.difference(rendered, reference).getbbox() is None


def test_hidden_joints_skip_limbs_and_builtins_are_complete() -> None:
    assert len(POSES) == 16 and len({pose.id for pose in POSES.values()}) == 16
    for pose in POSES.values():
        assert all(figure.region is not None for figure in pose.figures)
    facehug = POSES["hug-facehug"]
    assert [sum(j is None for j in f.joints) for f in facehug.figures] == [2, 2]
    canvas = ComfySceneCanvas(w=512, h=512)
    only_neck = [None] * 18
    only_neck[1] = (0.5, 0.5)
    image = Image.open(io.BytesIO(render_pose(canvas, [only_neck])))
    assert image.getbbox() == (248, 248, 265, 265)  # one dot of radius 8, no limbs
    assert image.getpixel((256, 256)) == COLORS[1]
    assert render_pose(canvas, [only_neck]) == render_pose(canvas, [only_neck])  # deterministic


def test_auto_region_pads_body_joints_and_clamps() -> None:
    joints = POSES["single-stand"].figures[0].joints
    region = auto_region(joints)
    xs = [joints[k][0] for k in (0, 1, 2, 5, 8, 9, 11, 12, 14, 15, 16, 17)]
    ys = [joints[k][1] for k in (0, 1, 2, 5, 8, 9, 11, 12, 14, 15, 16, 17)]
    assert region.x == round(min(xs) - 0.07, 4) and region.y == round(min(ys) - 0.1, 4)
    assert region.y + region.h == pytest.approx(min(1.0, max(j[1] for j in (
        joints[k] for k in (0, 1, 2, 5, 8, 9, 11, 12, 14, 15, 16, 17))) + 0.08), abs=1e-3)
    assert auto_region([None] * 18) is None


def test_repaint_seeds_follow_the_image_seed() -> None:
    from novelai_api.comfy.scene import reseed_repaint

    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG])
    one = compile_scene(scene, PRESETS, 100).graph
    two = compile_scene(scene, PRESETS, 200).graph
    assert [one[k]["inputs"]["seed"] for k in ("88", "89", "90")] == [101, 102, 103]
    assert [two[k]["inputs"]["seed"] for k in ("88", "89", "90")] == [201, 202, 203]
    reseed_repaint(one, 2**64 - 1)  # wraps inside ComfyUI's seed range
    assert [one[k]["inputs"]["seed"] for k in ("88", "89", "90")] == [0, 1, 2]


def test_weighted_feature_tags_are_negated_not_kept() -> None:
    from novelai_api.comfy.scene import _negative_tag

    assert _negative_tag("(center part:1.4)") == "(center part:-1.0)"
    assert _negative_tag("(blunt bangs:-0.5)") == "(blunt bangs:-0.5)"
    assert _negative_tag("(forehead)") == "(forehead:-1.0)"
    assert _negative_tag("forehead") == "(forehead:-1.0)"


def _single_scene(**repaint) -> tuple[ComfyScene, dict]:
    miya = CharacterPreset(id=MIYA, name="Miya", lora_name="aoqimiya_v2.safetensors",
                           trigger="aoqimiya", strength=0.8, positive="", negative="")
    scene = ComfyScene.model_validate({
        "canvas": {"w": 832, "h": 1216}, "base_prompt": "simple background",
        "figures": [{"joints": POSES["single-stand"].figures[0].joints,
                     "character_preset": MIYA, "prompt": "1girl, blonde hair, smile"}],
        "repaint": repaint,
    })
    return scene, {MIYA: miya}


def test_t4_character_lora_scale_defaults_off_and_keeps_the_graph() -> None:
    scene, presets = _single_scene()
    assert scene.repaint.character_lora_scale == 0
    off = compile_scene(scene, presets, SEED).graph
    zero, _ = _single_scene(character_lora_scale=0)
    assert compile_scene(zero, presets, SEED).graph == off
    assert not any(node_id.startswith("16") for node_id in off)


def test_t4_character_lora_scale_adds_lora_and_trigger_to_the_repaint_chain() -> None:
    scene, presets = _single_scene(character_lora_scale=0.35)
    compiled = compile_scene(scene, presets, SEED)
    graph = compiled.graph
    lora = graph["1601"]
    assert lora["class_type"] == "LoraLoader"
    assert lora["inputs"] == {"lora_name": "aoqimiya_v2.safetensors", "strength_model": 0.28,
                              "strength_clip": 0.28, "model": ["60", 0], "clip": ["60", 1]}
    for number in range(3):
        assert graph[str(88 + number)]["inputs"]["model"] == ["1601", 0]
    assert graph["61"]["inputs"]["clip"] == ["1601", 1]
    assert graph["62"]["inputs"]["clip"] == ["1601", 1]
    assert graph["61"]["inputs"]["text"].startswith("aoqimiya, aoqistyle, ")
    # The first pass is untouched: same text and model-only LoRA as without the option.
    plain = compile_scene(_single_scene()[0], presets, SEED).graph
    assert graph["6"] == plain["6"] and graph["3"] == plain["3"]
    assert compiled.warnings == []


def test_t4_character_lora_scale_skips_figures_without_lora_and_warns_for_several() -> None:
    no_lora = scene_from_pose("single-stand", [None],
                              repaint={"character_lora_scale": 0.35})
    graph = compile_scene(no_lora, PRESETS, SEED).graph
    assert "1601" not in graph and graph["88"]["inputs"]["model"] == ["60", 0]

    duo = scene_from_pose("close-duo-stand", [HEILONG, BAILONG],
                          repaint={"character_lora_scale": 0.5})
    compiled = compile_scene(duo, PRESETS, SEED)
    assert compiled.graph["1602"]["inputs"]["model"] == ["1601", 0]
    assert compiled.graph["88"]["inputs"]["model"] == ["1602", 0]
    triggers = [PRESETS[HEILONG].trigger, PRESETS[BAILONG].trigger]
    assert compiled.graph["61"]["inputs"]["text"].startswith(", ".join(triggers) + ", ")
    assert any("区域重绘" in warning for warning in compiled.warnings)


def test_character_lora_scale_is_ignored_outside_t4_and_validated() -> None:
    regional = scene_from_pose("close-duo-stand", [HEILONG, BAILONG],
                               repaint={"mode": "regional", "character_lora_scale": 0.35})
    plain = scene_from_pose("close-duo-stand", [HEILONG, BAILONG], repaint={"mode": "regional"})
    assert compile_scene(regional, PRESETS, SEED).graph == compile_scene(plain, PRESETS, SEED).graph
    for bad in (-0.1, 1.5):
        with pytest.raises(ValidationError):
            _single_scene(character_lora_scale=bad)


def test_novelai_base_single_figure_uses_plain_img2img_and_requires_the_image() -> None:
    from novelai_api.comfy.scene import base_regions, reseed_repaint

    scene = ComfyScene.model_validate({
        "canvas": {"w": 832, "h": 1216}, "style": {"lora": "aoqistyle.safetensors"},
        "base": {"generation_id": "00000000-0000-4000-8000-0000000000aa", "upscale": 1},
        "figures": [{"joints": [None] * 18, "character_preset": MIYA,
                     "prompt": "1girl, smile"}]})
    with pytest.raises(SceneError) as error:
        compile_scene(scene, PRESETS, 5)
    assert error.value.code == "comfy_scene_base_unavailable"
    compiled = compile_scene(scene, PRESETS, 5, "ab" * 32)
    graph = compiled.graph
    assert compiled.base_image_name == f"base-{'ab' * 32}.png" and compiled.pose_png is None
    assert graph["3"]["class_type"] == "KSampler" and graph["3"]["inputs"]["denoise"] == 0.55
    assert graph["3"]["inputs"]["latent_image"] == ["21", 0]
    assert graph["3"]["inputs"]["model"] == ["1001", 0]
    assert graph["1001"]["inputs"]["model"] == ["11", 0]
    assert "88" not in graph and "82" not in graph  # upscale 1 = no second pass
    assert compiled.loras == ["aoqistyle.safetensors", PRESETS[MIYA].lora_name]
    # Equal strips unless a figure has its own box.
    figures = [scene.figures[0], scene.figures[0].model_copy(update={"region": None}),
               scene.figures[0]]
    assert [(round(r.x, 3), round(r.w, 3)) for r in base_regions(figures)] == [
        (0.0, 0.333), (0.333, 0.333), (0.667, 0.333)]
    regional = {"88": {"class_type": "RegionalSampler", "inputs": {"seed": 0}}}
    reseed_repaint(regional, 10)
    assert regional["88"]["inputs"]["seed"] == repaint_seed(10, 0)


def _base_duo(**face) -> ComfyScene:
    return ComfyScene.model_validate({
        "canvas": {"w": 1216, "h": 832}, "style": {"lora": "aoqistyle.safetensors"},
        "base": {"generation_id": "00000000-0000-4000-8000-0000000000aa"},
        "face_detail": {"enabled": True, **face},
        "figures": [
            {"joints": [None] * 18, "character_preset": HEILONG, "prompt": "1girl, smile",
             "region": {"x": 0.5, "y": 0, "w": 0.5, "h": 1}},
            {"joints": [None] * 18, "character_preset": BAILONG, "prompt": "1girl, wink",
             "region": {"x": 0, "y": 0, "w": 0.5, "h": 1}}]})


def test_face_detail_is_off_by_default_and_keeps_the_graph() -> None:
    scene = _base_duo()
    off = scene.model_copy(update={"face_detail": scene.face_detail.model_copy(
        update={"enabled": False})})
    graph = compile_scene(off, PRESETS, 5, "ab" * 32).graph
    assert "300" not in graph and graph["9"]["inputs"]["images"] == ["8", 0]
    assert ComfyScene().face_detail.enabled is False


def test_face_detail_pairs_faces_by_figure_region_not_by_order() -> None:
    from novelai_api.comfy.scene import face_seed, reseed_repaint

    compiled = compile_scene(_base_duo(denoise=0.35, threshold=0.5), PRESETS, 5, "ab" * 32)
    graph = compiled.graph
    assert graph["300"]["inputs"]["model_name"] == "bbox/face_yolov8m.pt"
    assert graph["301"]["inputs"]["image"] == ["8", 0]
    assert graph["301"]["inputs"]["threshold"] == 0.5
    assert graph["305"] == {"class_type": "GetImageSize", "inputs": {"image": ["8", 0]}}
    assert graph["306"]["inputs"] == {"value": 0.0, "width": 1216, "height": 832}
    # Figure 1 (Heilong) owns the right half, figure 2 (Bailong) the left half.
    for b, x0 in ((3000, 608), (3010, 0)):
        assert graph[f"{b}r1"]["inputs"] == {"value": 1.0, "width": 608, "height": 832}
        assert graph[f"{b}r2"]["inputs"] == {"destination": ["306", 0], "source": [f"{b}r1", 0],
                                             "x": x0, "y": 0, "operation": "add"}
        assert graph[f"{b}r4"]["inputs"]["width"] == ["305", 0]
        assert graph[f"{b}r4"]["inputs"]["height"] == ["305", 1]
        assert graph[f"{b}r6"]["inputs"] == {"mask": [f"{b}r5", 0]}
        assert graph[f"{b}r8"]["inputs"] == {"segs1": ["301", 0], "segs2": [f"{b}r7", 0],
                                             "ioa_threshold": 0.5}
        assert graph[str(b + 1)]["inputs"] == {
            "segs": [f"{b}r8", 0], "target": "area(=w*h)", "order": True, "take_start": 0,
            "take_count": 1}
        assert graph[str(b + 4)]["inputs"]["segs"] == [str(b + 1), 0]
    first, second = graph["3004"]["inputs"], graph["3014"]["inputs"]
    assert first["model"] == ["1001", 0] and second["model"] == ["1002", 0]
    assert PRESETS[HEILONG].trigger in graph["3002"]["inputs"]["text"]
    assert PRESETS[BAILONG].trigger in graph["3012"]["inputs"]["text"]
    assert "wink" in graph["3012"]["inputs"]["text"]
    assert first["image"] == ["8", 0] and second["image"] == ["3004", 0]
    assert graph["9"]["inputs"]["images"] == ["3014", 0]
    assert first["denoise"] == 0.35 and first["seed"] == face_seed(5, 0)
    reseed_repaint(graph, 77)
    assert graph["3004"]["inputs"]["seed"] == face_seed(77, 0)
    assert graph["3014"]["inputs"]["seed"] == face_seed(77, 1)
    assert graph["88"]["inputs"]["seed"] == repaint_seed(77, 0)


def test_face_detail_pairs_brushed_figures_by_their_masks() -> None:
    from novelai_api.comfy.scene import mask_grid

    scene = _base_duo()
    cols, rows = mask_grid(scene.canvas)
    figures = [scene.figures[0].model_copy(update={"mask": f"0,{cols * rows // 2},"
                                                           f"{cols * rows - cols * rows // 2}"}),
               scene.figures[1]]
    graph = compile_scene(scene.model_copy(update={"figures": figures}), PRESETS, 5,
                          "ab" * 32).graph
    assert "306" not in graph and "3000r1" not in graph
    for b, index in ((3000, 0), (3010, 1)):
        assert graph[f"{b}r3"]["inputs"] == {"mask": [str(2300 + index), 0]}


def test_face_detail_on_skeleton_scenes_uses_each_figure_lora() -> None:
    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG],
                            face_detail={"enabled": True})
    graph = compile_scene(scene, PRESETS, SEED).graph
    for index in range(2):
        detailer = graph[str(3004 + 10 * index)]["inputs"]
        lora = graph[str(3005 + 10 * index)]["inputs"]
        assert detailer["model"] == [str(3005 + 10 * index), 0]
        assert lora["model"] == ["11", 0]
        assert lora["lora_name"] == PRESETS[(HEILONG, BAILONG)[index]].lora_name
    assert graph["301"]["inputs"]["image"] == ["8", 0]
    assert graph["9"]["inputs"]["images"] == ["3014", 0]
    # A single figure re-draws every detected face without a filter.
    single = ComfyScene.model_validate({"figures": [{"joints": [None] * 18,
                                                     "character_preset": MIYA}],
                                        "face_detail": {"enabled": True}})
    single_graph = compile_scene(single, PRESETS, 1).graph
    assert "3001" not in single_graph
    assert single_graph["3004"]["inputs"]["segs"] == ["301", 0]


def _rle(cells: list[int]) -> str:
    runs, current, count = [], 0, 0
    for value in cells:
        if value == current:
            count += 1
        else:
            runs.append(count)
            current, count = value, 1
    runs.append(count)
    return ",".join(map(str, runs))


def test_brush_masks_drive_regions_and_face_pairing() -> None:
    import io

    from PIL import Image

    from novelai_api.comfy.scene import brush_masks, mask_grid

    scene = _base_duo()  # 1216x832: figure 1 box = right half, figure 2 box = left half
    cols, rows = mask_grid(scene.canvas)
    assert (cols, rows) == (152, 104)
    # Figure 2 (left box) paints the left 30 % plus a block reaching into the right half.
    cells = [1 if c < 46 or (76 <= c < 96 and 40 <= r < 60) else 0
             for r in range(rows) for c in range(cols)]
    figures = [scene.figures[0], scene.figures[1].model_copy(update={"mask": _rle(cells)})]
    painted = scene.model_copy(update={"figures": figures})
    pngs, boxes = brush_masks(painted, [f.region for f in figures])
    right = Image.open(io.BytesIO(pngs[0]))
    left = Image.open(io.BytesIO(pngs[1]))
    assert right.size == left.size == (1216, 832)
    assert left.getpixel((80 * 8, 50 * 8)) == 255 and right.getpixel((80 * 8, 50 * 8)) == 0
    assert right.getpixel((120 * 8, 10 * 8)) == 255 and left.getpixel((50 * 8, 10 * 8)) == 0
    assert round(boxes[1].x + boxes[1].w, 3) == round(96 / 152, 3)

    compiled = compile_scene(painted, PRESETS, 5, "ab" * 32)
    graph = compiled.graph
    assert len(compiled.masks) == 2
    assert graph["2300"]["class_type"] == "LoadImageMask"
    assert graph["2300"]["inputs"]["image"] in compiled.masks
    assert graph["2106"]["inputs"]["mask"] == ["2300", 0]
    assert graph["2106u"]["inputs"]["mask"] == ["2300", 0]
    assert "2105" not in graph
    # No brush: boxes as before; skeleton scenes ignore masks with a warning.
    assert compile_scene(scene, PRESETS, 5, "ab" * 32).masks == {}
    skeleton = scene_from_pose("close-duo-stand", [HEILONG, BAILONG])
    skeleton = skeleton.model_copy(update={"figures": [
        skeleton.figures[0].model_copy(update={"mask": _rle([1] * (152 * 104))}),
        skeleton.figures[1]]})
    assert any("画笔选区" in text for text in compile_scene(skeleton, PRESETS, 1).warnings)
    with pytest.raises(SceneError):
        compile_scene(painted.model_copy(update={"figures": [
            figures[0], figures[1].model_copy(update={"mask": "5,5"})]}), PRESETS, 5, "ab" * 32)


def _locked_off(scene: ComfyScene) -> ComfyScene:
    return scene.model_copy(update={"structure": scene.structure.model_copy(
        update={"enabled": False})})


def _unlock(graph: dict) -> dict:
    """Drop the structure-lock nodes and re-link their consumers to the plain texts."""
    applies = {node_id: node["inputs"] for node_id, node in graph.items()
               if node["class_type"] == "ControlNetApplyAdvanced"}
    plain = {}
    for node_id, node in graph.items():
        if node_id in applies or node_id in ("150", "151"):
            continue
        inputs = {}
        for name, value in node["inputs"].items():
            if isinstance(value, list) and len(value) == 2 and value[0] in applies:
                value = applies[value[0]]["positive" if value[1] == 0 else "negative"]
            inputs[name] = value
        plain[node_id] = {**node, "inputs": inputs}
    return plain


def test_structure_lock_is_on_by_default_for_a_single_figure_base() -> None:
    scene = ComfyScene.model_validate({
        "canvas": {"w": 832, "h": 1216},
        "base": {"generation_id": "00000000-0000-4000-8000-0000000000aa"},
        "figures": [{"joints": [None] * 18, "character_preset": MIYA, "prompt": "1girl"}]})
    assert scene.structure.enabled and scene.structure.strength == 0.25
    graph = compile_scene(scene, PRESETS, 5, "ab" * 32).graph
    assert graph["150"] == {"class_type": "ControlNetLoader", "_meta": {"title": "线稿 ControlNet"},
                            "inputs": {"control_net_name":
                                       "noob_sdxl_controlnet_canny.fp16.safetensors"}}
    assert graph["151"]["class_type"] == "Canny"
    assert graph["151"]["inputs"] == {"image": ["20", 0], "low_threshold": 0.4,
                                      "high_threshold": 0.8}
    for suffix, sampler in (("", "3"), ("u", "88")):
        apply = graph[f"1102{suffix}"]["inputs"]
        assert apply == {"positive": [f"1101{suffix}", 0], "negative": [f"1151{suffix}", 0],
                         "control_net": ["150", 0], "image": ["151", 0], "strength": 0.25,
                         "start_percent": 0.0, "end_percent": 0.6, "vae": ["4", 2]}
        assert graph[sampler]["inputs"]["positive"] == [f"1102{suffix}", 0]
        assert graph[sampler]["inputs"]["negative"] == [f"1102{suffix}", 1]
    off = compile_scene(_locked_off(scene), PRESETS, 5, "ab" * 32).graph
    assert _unlock(graph) == off
    assert not any(node["class_type"] in ("Canny", "ControlNetApplyAdvanced")
                   for node in off.values())


def test_structure_lock_wraps_base_and_every_figure_in_both_regional_passes() -> None:
    scene = _base_duo().model_copy(update={"face_detail": ComfyScene().face_detail})
    scene = scene.model_copy(update={"structure": scene.structure.model_copy(
        update={"strength": 0.6, "end": 0.5, "low": 0.2, "high": 0.5})})
    graph = compile_scene(scene, PRESETS, 5, "ab" * 32).graph
    assert graph["151"]["inputs"]["low_threshold"] == 0.2
    for suffix in ("", "u"):
        pipes = {"2002": "2000", "2107": "2103", "2117": "2113"}
        for apply_id, pipe_id in pipes.items():
            apply = graph[apply_id + suffix]["inputs"]
            assert apply["strength"] == 0.6 and apply["end_percent"] == 0.5
            assert apply["control_net"] == ["150", 0] and apply["image"] == ["151", 0]
            pipe = graph[pipe_id + suffix]["inputs"]
            assert pipe["positive"] == [apply_id + suffix, 0]
            assert pipe["negative"] == [apply_id + suffix, 1]
    assert graph["2002"]["inputs"]["positive"] == ["6", 0]
    assert graph["2107u"]["inputs"]["positive"] == ["2101u", 0]
    # Face detailers work on crops without the ControlNet.
    detailed = compile_scene(_base_duo(), PRESETS, 5, "ab" * 32).graph
    assert detailed["3004"]["inputs"]["positive"] == ["3002", 0]
    off = compile_scene(_locked_off(scene), PRESETS, 5, "ab" * 32).graph
    assert _unlock(graph) == off and "151" not in off


def test_structure_lock_on_the_upscale_pass_only_follows_the_first_pass() -> None:
    scene = _base_duo().model_copy(update={"face_detail": ComfyScene().face_detail})
    scene = scene.model_copy(update={"structure": scene.structure.model_copy(
        update={"passes": "upscale"})})
    compiled = compile_scene(scene, PRESETS, 5, "ab" * 32)
    graph = compiled.graph
    # First pass free: no ControlNet on the base pipe or the figures.
    assert not any(f"{node}" in graph for node in ("2002", "2107", "2117"))
    assert graph["2000"]["inputs"]["positive"] == ["6", 0]
    # Upscale pass locked to the lines of the upscaled first-pass result.
    assert graph["151"]["class_type"] == "Canny"
    assert graph["151"]["inputs"]["image"] == ["82", 0]
    for apply_id, pipe_id in {"2002": "2000", "2107": "2103", "2117": "2113"}.items():
        apply = graph[apply_id + "u"]["inputs"]
        assert apply["image"] == ["151", 0] and apply["strength"] == 0.25
        assert graph[pipe_id + "u"]["inputs"]["positive"] == [apply_id + "u", 0]
    assert not compiled.warnings or all("线稿" not in w for w in compiled.warnings)
    # Without an upscale pass nothing is locked, with a warning.
    flat = scene.model_copy(update={"base": scene.base.model_copy(update={"upscale": 1.0})})
    flat_compiled = compile_scene(flat, PRESETS, 5, "ab" * 32)
    assert not any(node["class_type"] in ("Canny", "ControlNetApplyAdvanced", "ControlNetLoader")
                   for node in flat_compiled.graph.values())
    assert any("不锁线稿" in warning for warning in flat_compiled.warnings)
    assert ComfyScene.model_validate({"figures": []}).structure.passes == "both"


def test_structure_settings_validate_and_default_for_old_scenes() -> None:
    from novelai_api.comfy.scene import ComfySceneStructure

    old = ComfyScene.model_validate({"figures": []})
    assert old.structure == ComfySceneStructure()
    for bad in ({"low": 0.6, "high": 0.5}, {"end": 1.2}, {"strength": -0.1},
                {"model": "../x.safetensors"}, {"low": 0}):
        with pytest.raises(ValidationError):
            ComfySceneStructure.model_validate(bad)
    # Skeleton scenes ignore it.
    skeleton = scene_from_pose("close-duo-stand", [HEILONG, BAILONG])
    assert compile_scene(skeleton, PRESETS, SEED).graph == \
        compile_scene(_locked_off(skeleton), PRESETS, SEED).graph
    assert "151" not in compile_scene(skeleton, PRESETS, SEED).graph


def test_hand_detail_is_off_by_default_and_redraws_all_hands_with_the_scene_prompt() -> None:
    from novelai_api.comfy.scene import hand_seed, reseed_repaint

    assert ComfyScene().hand_detail.enabled is False
    scene = _base_duo().model_copy(update={"base_prompt": "2girls, {positions}, park"})
    plain = compile_scene(scene, PRESETS, 5, "ab" * 32).graph
    assert "302" not in plain and plain["9"]["inputs"]["images"] == ["3014", 0]
    handed = scene.model_copy(update={"hand_detail": scene.hand_detail.model_copy(
        update={"enabled": True, "denoise": 0.3, "threshold": 0.5})})
    graph = compile_scene(handed, PRESETS, 5, "ab" * 32).graph
    assert graph["302"]["inputs"]["model_name"] == "bbox/hand_yolov8s.pt"
    assert graph["303"]["inputs"]["image"] == ["3014", 0]  # after the face detailers
    assert graph["303"]["inputs"]["threshold"] == 0.5
    detailer = graph["3504"]["inputs"]
    assert detailer["segs"] == ["303", 0] and detailer["image"] == ["3014", 0]
    assert detailer["model"] == ["11", 0]  # style model, no character LoRA
    assert detailer["denoise"] == 0.3 and detailer["seed"] == hand_seed(5)
    assert graph["3502"]["inputs"]["text"].startswith("aoqistyle, masterpiece")
    assert graph["3502"]["inputs"]["text"].endswith("hands, fingers, detailed hands")
    assert "2girls" not in graph["3502"]["inputs"]["text"]  # no extra people in hand crops
    assert PRESETS[HEILONG].trigger not in graph["3502"]["inputs"]["text"]
    assert graph["9"]["inputs"]["images"] == ["3504", 0]
    # Face detailers keep their nodes unchanged.
    assert {k: v for k, v in graph.items() if k not in ("302", "303", "3502", "3503", "3504",
                                                       "9")} == \
        {k: v for k, v in plain.items() if k != "9"}
    reseed_repaint(graph, 77)
    assert graph["3504"]["inputs"]["seed"] == hand_seed(77)
    for bad in ({"threshold": 0.01}, {"denoise": 0}, {"steps": 0}):
        with pytest.raises(ValidationError):
            ComfyScene.model_validate({"hand_detail": bad})


def test_hand_detail_on_skeleton_scenes_uses_the_style_model() -> None:
    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG],
                            hand_detail={"enabled": True})
    graph = compile_scene(scene, PRESETS, SEED).graph
    assert graph["3504"]["inputs"]["model"] == ["11", 0]
    assert graph["3504"]["inputs"]["clip"] == ["11", 1]
    assert graph["303"]["inputs"]["image"] == ["8", 0]
    assert graph["9"]["inputs"]["images"] == ["3504", 0]
    assert "300" not in graph


def test_base_upscale_uses_the_upscale_model_then_scales_down() -> None:
    scene = ComfyScene.model_validate({
        "canvas": {"w": 832, "h": 1216},
        "base": {"generation_id": "00000000-0000-4000-8000-0000000000aa"},
        "figures": [{"joints": [None] * 18, "character_preset": MIYA, "prompt": "1girl"}]})
    assert (scene.base.denoise, scene.base.upscale_denoise) == (0.55, 0.5)
    graph = compile_scene(scene, PRESETS, 5, "ab" * 32).graph
    assert graph["84"]["inputs"] == {"model_name": "4x-AnimeSharp.safetensors"}
    assert graph["85"]["inputs"] == {"upscale_model": ["84", 0], "image": ["80", 0]}
    assert graph["82"]["inputs"]["image"] == ["85", 0]
    assert graph["82"]["inputs"]["scale_by"] == 0.375  # 1.5x of the base after the model's 4x
    assert graph["88"]["inputs"]["denoise"] == 0.5
    plain = ComfyScene.model_validate({**scene.model_dump(mode="json"),
                                       "base": {**scene.base.model_dump(mode="json"),
                                                "upscale_model": " "}})
    assert plain.base.upscale_model == ""
    graph = compile_scene(plain, PRESETS, 5, "ab" * 32).graph
    assert "84" not in graph and "85" not in graph
    assert graph["82"]["inputs"]["image"] == ["80", 0]
    assert graph["82"]["inputs"]["scale_by"] == 1.5
    with pytest.raises(ValidationError):
        ComfyScene.model_validate({**scene.model_dump(mode="json"),
                                   "base": {**scene.base.model_dump(mode="json"),
                                            "upscale_model": "../x.pth"}})


# Figure-scoped character LoRA text encoder (12-08) -------------------------------------------
def _te_nodes(graph: dict) -> set[str]:
    return {node_id for node_id in graph if node_id[-1] in "cn" and node_id[:-1].isdigit()}


def _users(graph: dict, node_id: str) -> set[str]:
    return {user for user, node in graph.items()
            if any(_is_link(value) and value[0] == node_id for value in node["inputs"].values())}


def test_figure_te_lora_encodes_only_that_figures_prompts_on_skeleton_scenes() -> None:
    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG],
                            face_detail={"enabled": True})
    figures = [scene.figures[0], scene.figures[1].model_copy(update={"lora_strength": 0.6})]
    graph = compile_scene(scene.model_copy(update={"figures": figures}), PRESETS, SEED).graph
    assert graph["1001c"] == {
        "class_type": "LoraLoader", "_meta": {"title": "角色 LoRA 文本编码"},
        "inputs": {"lora_name": PRESETS[HEILONG].lora_name, "strength_model": 0.0,
                   "strength_clip": PRESETS[HEILONG].strength, "model": ["4", 0],
                   "clip": ["11", 1]}}
    assert graph["1002c"]["inputs"]["lora_name"] == PRESETS[BAILONG].lora_name
    assert graph["1002c"]["inputs"]["strength_clip"] == 0.6  # the figure's own strength
    for index in range(2):
        prefix = str(1001 + index)
        assert graph[prefix + "n"] == {"class_type": "CLIPNegPip", "inputs": {
            "model": ["4", 0], "clip": [prefix + "c", 1]}}
        # Regional prompt (NegPiP) and face-detailer positive; nothing else.
        assert graph[str(1101 + index)]["inputs"]["clip"] == [prefix + "n", 1]
        assert graph[str(3002 + 10 * index)]["inputs"]["clip"] == [prefix + "c", 1]
        assert _users(graph, prefix + "n") == {str(1101 + index)}
        assert _users(graph, prefix + "c") == {prefix + "n", str(3002 + 10 * index)}
        # Face negative and the detailer keep the style clip.
        assert graph[str(3003 + 10 * index)]["inputs"]["clip"] == ["11", 1]
        assert graph[str(3004 + 10 * index)]["inputs"]["clip"] == ["11", 1]
    # Scene prompt, negative and the whole-image T4 repaint never see a character TE.
    assert graph["6"]["inputs"]["clip"] == ["14", 1] and graph["7"]["inputs"]["clip"] == ["14", 1]
    assert graph["61"]["inputs"]["clip"] == ["60", 1]
    # Model side unchanged: model-only loaders chained before NegPiP.
    assert graph["1001"]["class_type"] == "LoraLoaderModelOnly"
    assert graph["14"]["inputs"]["model"] == ["1002", 0]


def test_figure_te_lora_skips_figures_without_lora_and_scenes_without_loras() -> None:
    mixed = compile_scene(scene_from_pose("close-duo-stand", [HEILONG, None]), PRESETS,
                          SEED).graph
    assert _te_nodes(mixed) == {"1001c", "1001n"}
    assert mixed["1102"]["inputs"]["clip"] == ["14", 1]
    plain = scene_from_pose("close-duo-stand", [None, None],
                            repaint={"mode": "regional"}, face_detail={"enabled": True})
    assert not _te_nodes(compile_scene(plain, PRESETS, SEED).graph)


def test_regional_repaint_uses_each_figures_prompt_with_its_own_te() -> None:
    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG],
                            repaint={"mode": "regional", "regional_lora_scale": 0.5})
    graph = compile_scene(scene, PRESETS, SEED).graph
    texts = [figure_text(scene, PRESETS, index) for index in range(2)]
    for index, preset_id in enumerate((HEILONG, BAILONG)):
        prefix = str(1301 + index)
        strength = PRESETS[preset_id].strength
        # Model half scaled by regional_lora_scale, text-encoder half at full strength.
        assert graph[prefix]["inputs"]["strength_model"] == round(strength * 0.5, 6)
        assert graph[prefix + "c"]["inputs"]["strength_clip"] == strength
        assert graph[prefix + "c"]["inputs"]["clip"] == ["60", 1]
        assert graph[prefix + "n"]["inputs"]["clip"] == [prefix + "c", 1]
        repaint = graph[str(1401 + index)]["inputs"]
        assert repaint["clip"] == [prefix + "n", 1] and repaint["text"] == texts[index]
        assert PRESETS[preset_id].trigger in repaint["text"]
        assert _users(graph, prefix + "n") == {str(1401 + index)}
    assert graph["111"]["inputs"]["clip"] == ["110", 1]  # scene prompt: shared repaint clip
    assert graph["112"]["inputs"]["clip"] == ["110", 1]
    assert graph["110"]["inputs"]["clip"] == ["60", 1]


def test_single_figure_merged_prompt_uses_its_te() -> None:
    scene, presets = _single_scene()
    graph = compile_scene(scene, presets, SEED).graph
    assert graph["6"]["inputs"]["clip"] == ["1001n", 1]
    assert graph["7"]["inputs"]["clip"] == ["14", 1]
    assert graph["1001c"]["inputs"]["strength_clip"] == 0.8
    regional, _ = _single_scene(mode="regional")
    regional_graph = compile_scene(regional, presets, SEED).graph
    assert regional_graph["111"]["inputs"]["clip"] == ["1301n", 1]
    assert regional_graph["112"]["inputs"]["clip"] == ["110", 1]


def test_base_scene_figures_use_their_te_in_both_passes_and_the_face_detailer() -> None:
    graph = compile_scene(_base_duo(), PRESETS, 5, "ab" * 32).graph
    assert _te_nodes(graph) == {"1001c", "1002c"}  # no NegPiP in base scenes
    for index, (preset_id, word) in enumerate(((HEILONG, "smile"), (BAILONG, "wink"))):
        prefix, b = str(1001 + index), 2100 + 10 * index
        assert graph[prefix + "c"]["inputs"]["clip"] == ["11", 1]
        assert graph[prefix + "c"]["inputs"]["strength_model"] == 0.0
        for suffix in ("", "u"):  # first pass and upscale repaint
            positive = graph[f"{b + 1}{suffix}"]["inputs"]
            assert positive["clip"] == [prefix + "c", 1]
            assert positive["text"].startswith(PRESETS[preset_id].trigger + ", ")
            assert word in positive["text"]
            assert graph[f"{b + 2}{suffix}"]["inputs"]["clip"] == ["11", 1]
            assert graph[f"{b + 3}{suffix}"]["inputs"]["model"] == [prefix, 0]
        assert graph[str(3002 + 10 * index)]["inputs"]["clip"] == [prefix + "c", 1]
        assert _users(graph, prefix + "c") == {f"{b + 1}", f"{b + 1}u",
                                                str(3002 + 10 * index)}
    for suffix in ("", "u"):
        assert graph[f"6{suffix}"]["inputs"]["clip"] == ["11", 1]
        assert graph[f"7{suffix}"]["inputs"]["clip"] == ["11", 1]
    single = ComfyScene.model_validate({
        "canvas": {"w": 832, "h": 1216},
        "base": {"generation_id": "00000000-0000-4000-8000-0000000000aa"},
        "figures": [{"joints": [None] * 18, "character_preset": MIYA, "prompt": "1girl"}]})
    single_graph = compile_scene(single, PRESETS, 5, "ab" * 32).graph
    for suffix in ("", "u"):
        assert single_graph[f"1101{suffix}"]["inputs"]["clip"] == ["1001c", 1]
        assert single_graph[f"1151{suffix}"]["inputs"]["clip"] == ["11", 1]
    assert single_graph["1001c"]["inputs"]["clip"] == ["11", 1]  # style clip (default style)


@pytest.mark.parametrize(("tag", "hair"), [
    ("white hair", "white hair"), ("white_hair", "white hair"),
    ("(white hair:1.2)", "white hair"), ("((white hair))", "white hair"),
    ("[white hair]", "white hair"), ("{White_Hair}", "white hair"),
    ("(dark blue hair:1.1)", "dark blue hair"), ("( light_pink_hair : 0.9 )", "light pink hair"),
    ("(dark blue hair flower:1.1)", None), ("hair flower", None), ("blue hair ornament", None),
    ("(white hair:-1)", None), ("hair between eyes", None),
])
def test_hair_hint_reads_weighted_tags(tag, hair) -> None:
    from novelai_api.comfy.scene import _hair

    figure = ComfySceneFigure(joints=[None] * 18, prompt=f"1girl, {tag}, smile")
    assert _hair(figure, None) == hair


def test_hair_hint_skips_hair_flower_and_finds_the_real_colour() -> None:
    from novelai_api.comfy.scene import _hair

    preset = CharacterPreset(id=MIYA, name="X", lora_name=None, trigger="", strength=1.0,
                             positive="(dark blue hair flower:1.1), hair flower, "
                                      "((white_hair)), blue eyes", negative="")
    figure = ComfySceneFigure(joints=[None] * 18, prompt="1girl, black hair")
    assert _hair(figure, preset) == "white hair"


def _inpaint_duo(**base) -> ComfyScene:
    from novelai_api.comfy.scene import ComfySceneRegion

    scene = _base_duo(enabled=True)
    figures = [scene.figures[0].model_copy(update={"repaint": False}),
               scene.figures[1].model_copy(update={"region": ComfySceneRegion(
                   x=0, y=0.25, w=0.5, h=0.5)})]
    return scene.model_copy(update={"figures": figures, "base": scene.base.model_copy(
        update={"inpaint": True, "upscale": 1, **base})})


def test_inpaint_repaints_only_ticked_figures_and_pastes_through_feathered_boxes() -> None:
    from novelai_api.comfy.scene import ComfySceneRegion, box_mask_pixels

    graph = compile_scene(_inpaint_duo(), PRESETS, 5, "ab" * 32).graph
    assert "1001" not in graph and "1001c" not in graph
    assert graph["3"]["inputs"]["model"] == ["1002", 0]
    assert graph["4000"]["inputs"] == {"value": 0.0, "width": 1216, "height": 832}
    assert graph["4010"]["inputs"] == {"value": 1.0, "width": 608, "height": 416}
    # The box touches the left border: no feather there.
    feather = round(0.03 * 832)
    assert graph["4011"]["inputs"] == {"mask": ["4010", 0], "left": 0, "top": feather,
                                       "right": feather, "bottom": feather}
    assert graph["4012"]["inputs"]["x"] == 0 and graph["4012"]["inputs"]["y"] == 208
    paste = graph["4013"]["inputs"]
    # Face detail ran on every face with figure 2's LoRA & text encoder, before the paste.
    assert paste["source"] == ["3004", 0] and paste["destination"] == ["20", 0]
    assert graph["3004"]["inputs"]["segs"] == ["301", 0]
    assert graph["3004"]["inputs"]["model"] == ["1002", 0]
    assert graph["3002"]["inputs"]["clip"] == ["1002c", 1]
    assert "3001" not in graph and "3014" not in graph
    assert graph["9"]["inputs"]["images"] == ["4013", 0]
    # Hand detail also runs before the paste so hands outside ticked boxes never change.
    duo = _inpaint_duo()
    with_hands = duo.model_copy(update={
        "hand_detail": duo.hand_detail.model_copy(update={"enabled": True})})
    hand_graph = compile_scene(with_hands, PRESETS, 5, "ab" * 32).graph
    assert hand_graph["3504"]["inputs"]["image"] == ["8", 0]
    assert hand_graph["3004"]["inputs"]["image"] == ["3504", 0]
    assert hand_graph["9"]["inputs"]["images"] == ["4013", 0]
    # Upscaled refines paste onto the base scaled the same way.
    scaled = compile_scene(_inpaint_duo(upscale=1.5), PRESETS, 5, "ab" * 32).graph
    assert scaled["4001"]["inputs"]["image"] == ["20", 0]
    assert scaled["4013"]["inputs"]["destination"] == ["4001", 0]
    full = ComfySceneCanvas(w=1216, h=832)
    assert box_mask_pixels(full, ComfySceneRegion(x=0, y=0, w=1, h=1), 0.05) == (
        0, 0, 1216, 832, (0, 0, 0, 0))


def test_inpaint_needs_a_ticked_figure_with_a_box_and_one_base_source() -> None:
    scene = _inpaint_duo()
    none = scene.model_copy(update={"figures": [figure.model_copy(update={"repaint": False})
                                                for figure in scene.figures]})
    with pytest.raises(SceneError) as error:
        compile_scene(none, PRESETS, 5, "ab" * 32)
    assert error.value.code == "comfy_scene_inpaint_figures"
    boxless = scene.model_copy(update={"figures": [
        scene.figures[0], scene.figures[1].model_copy(update={"region": None})]})
    with pytest.raises(SceneError) as error:
        compile_scene(boxless, PRESETS, 5, "ab" * 32)
    assert error.value.code == "comfy_scene_inpaint_region"
    # repaint=false is ignored without inpaint: every figure repaints as before.
    whole = scene.model_copy(update={"base": scene.base.model_copy(update={"inpaint": False})})
    assert "1001" in compile_scene(whole, PRESETS, 5, "ab" * 32).graph
    uid_a = "00000000-0000-4000-8000-0000000000aa"
    uid_b = "00000000-0000-4000-8000-0000000000bb"
    for base in ({}, {"generation_id": uid_a, "comfy_image_id": uid_b},
                 {"upload_id": uid_a, "comfy_image_id": uid_b},
                 {"generation_id": uid_a, "upload_id": uid_b}):
        with pytest.raises(ValidationError):
            ComfyScene.model_validate({"base": base})


@pytest.mark.contract
def test_scene_parity_fixture_matches_backend() -> None:
    from novelai_api.comfy.scene import auto_region, line_width_px

    fixture = (
        Path(__file__).resolve().parents[2]
        / "web" / "src" / "test-fixtures" / "scene-parity.json"
    )
    cases = json.loads(fixture.read_text(encoding="utf-8"))["cases"]
    assert len(cases) > 30
    for item in cases:
        joints = [tuple(pt) if pt is not None else None for pt in item["joints"]]
        region = auto_region(joints)
        actual_region = region.model_dump() if region is not None else None
        assert actual_region == item["region"], item["name"]
        canvas = ComfySceneCanvas(w=item["w"], h=item["h"], line_width=item["line_width"])
        assert line_width_px(canvas) == item["stroke"], item["name"]
