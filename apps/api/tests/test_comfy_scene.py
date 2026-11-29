"""Scene compiler parity with the verified ComfyUI graphs, pose rendering and prompt rules.

Fixtures in ``fixtures/comfy_scene`` are the real API graphs of the accepted 11-19/11-20
test pages (assistant-authored prompts, no private data). Pose parity is checked against
a port of the reference pose script; all images are synthetic skeletons.
"""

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
    SceneError,
    auto_region,
    base_text,
    compile_scene,
    figure_negatives,
    render_pose,
    repaint_seed,
)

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
    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG])
    compiled = compile_scene(scene, PRESETS, SEED)
    expected = fixture("verified_duo_t4.json", SEED)
    assert canonical(compiled.graph) == canonical(expected)
    texts = {n["inputs"]["text"] for n in compiled.graph.values() if "text" in n["inputs"]}
    assert texts == {n["inputs"]["text"] for n in expected.values() if "text" in n["inputs"]}
    assert compiled.outputs == {"9": "final"} and compiled.seed_node == "3"
    assert compiled.graph["141"]["inputs"]["image"] == f"{compiled.pose_sha256}.png"
    assert compiled.pose_sha256 == hashlib.sha256(compiled.pose_png).hexdigest()
    assert compiled.loras == ["aoqistyle.safetensors", "aoqiheilong_v2.safetensors",
                              "aoqibailong_v2.safetensors"]


def test_duo_regional_repaint_matches_verified_graph() -> None:
    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG],
                            repaint={"mode": "regional"})
    compiled = compile_scene(scene, PRESETS, SEED)
    # The verified job also carried the unused T4 prompt nodes 61/62; ComfyUI only runs
    # nodes reachable from outputs, which is what the canonical form compares.
    expected = fixture("verified_duo_regional_repaint.json", SEED)
    assert canonical(compiled.graph) == canonical(expected)
    loras = [n["inputs"]["strength_model"] for n in compiled.graph.values()
             if n["class_type"] == "LoraLoaderModelOnly"]
    assert sorted(loras) == [0.35, 0.35, 0.7, 0.7]


def test_trio_t4_matches_verified_graph() -> None:
    scene = scene_from_pose("close-trio", [HEILONG, MIYA, BAILONG])
    expected = fixture("verified_trio_t4.json", SEED)
    # Known slip in the verified job: its repaint negative still said "3girls" while the
    # first pass said "4girls". The compiler uses one scene negative for both.
    assert expected["62"]["inputs"]["text"] == expected["7"]["inputs"]["text"].replace(
        "4girls", "3girls")
    expected["62"]["inputs"]["text"] = expected["7"]["inputs"]["text"]
    compiled = compile_scene(scene, PRESETS, SEED)
    assert canonical(compiled.graph) == canonical(expected)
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


def test_cross_negatives_exclude_shared_tags_and_follow_toggle() -> None:
    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG], cross_negatives=True)
    negatives = figure_negatives(scene, PRESETS, 0)
    assert "brown hair" in negatives and "white gloves" in negatives
    shared = {"very long hair", "dragon horns", "huge breasts", "frilled leotard", "leg ribbon",
              "single thighhigh"}
    assert shared.isdisjoint(negatives)
    assert len(negatives) == len(set(negatives))
    assert negatives[:12] == [tag.strip() for tag in PRESETS[HEILONG].negative.split(",")]
    off = scene_from_pose("close-duo-stand", [HEILONG, BAILONG])
    assert "white gloves" not in figure_negatives(off, PRESETS, 0)
    extra = off.model_copy(update={"figures": [
        off.figures[0].model_copy(update={"extra_negative": "hat, (cat ears:-0.5), white hair"}),
        off.figures[1]]})
    tags = figure_negatives(extra, PRESETS, 0)
    assert "hat" in tags and "(cat ears:-0.5)" in tags and "white hair" not in tags
    text = compile_scene(extra, PRESETS, 1).graph["1101"]["inputs"]["text"]
    assert "(hat:-1.0)" in text and "(cat ears:-0.5)" in text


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
    assert graph["3"]["class_type"] == "KSampler" and graph["3"]["inputs"]["denoise"] == 0.65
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


def test_face_detail_pairs_faces_left_to_right_with_figure_loras() -> None:
    from novelai_api.comfy.scene import face_seed, reseed_repaint

    compiled = compile_scene(_base_duo(denoise=0.35, threshold=0.5), PRESETS, 5, "ab" * 32)
    graph = compiled.graph
    assert graph["300"]["inputs"]["model_name"] == "bbox/face_yolov8m.pt"
    assert graph["301"]["inputs"]["image"] == ["8", 0]
    assert graph["301"]["inputs"]["threshold"] == 0.5
    # Figure 2 owns the left half, so it takes the leftmost face (rank 0).
    left, right = graph["3004"]["inputs"], graph["3014"]["inputs"]
    assert graph["3001"]["inputs"]["take_start"] == 0
    assert graph["3011"]["inputs"]["take_start"] == 1
    assert left["model"] == ["1002", 0] and right["model"] == ["1001", 0]
    assert PRESETS[BAILONG].trigger in graph["3002"]["inputs"]["text"]
    assert "wink" in graph["3002"]["inputs"]["text"]
    assert PRESETS[HEILONG].trigger in graph["3012"]["inputs"]["text"]
    assert left["image"] == ["8", 0] and right["image"] == ["3004", 0]
    assert graph["9"]["inputs"]["images"] == ["3014", 0]
    assert left["denoise"] == 0.35 and left["seed"] == face_seed(5, 0)
    reseed_repaint(graph, 77)
    assert graph["3004"]["inputs"]["seed"] == face_seed(77, 0)
    assert graph["3014"]["inputs"]["seed"] == face_seed(77, 1)
    assert graph["88"]["inputs"]["seed"] == repaint_seed(77, 0)


def test_face_detail_on_skeleton_scenes_uses_each_figure_lora() -> None:
    scene = scene_from_pose("close-duo-stand", [HEILONG, BAILONG],
                            face_detail={"enabled": True})
    graph = compile_scene(scene, PRESETS, SEED).graph
    order = sorted(range(2), key=lambda i: scene.figures[i].region.x)
    for rank, index in enumerate(order):
        detailer = graph[str(3004 + 10 * rank)]["inputs"]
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


def test_face_regions_split_between_faces_and_fall_back() -> None:
    from novelai_api.comfy.scene import face_regions

    scene = _base_duo()  # figure 1 owns the right half, figure 2 the left half
    split, note = face_regions(scene, [(100, 0, 200, 50), (500, 0, 600, 60)])
    assert note == "按检测到的 2 张脸划分重绘区域（分界 29%）"
    # Faces centred at 150 and 550 px of 1216 -> split at 350 / 1216 = 0.2878.
    assert (split.figures[1].region.x, split.figures[1].region.w) == (0.0, 0.2878)
    assert (split.figures[0].region.x, split.figures[0].region.w) == (0.2878, 0.7122)
    same, why = face_regions(scene, None)
    assert same is scene and why.startswith("人脸检测不可用")
    same, why = face_regions(scene, [(100, 0, 200, 50)])
    assert same is scene and "数量不符" in why
    kept = scene.model_copy(update={"base": scene.base.model_copy(update={"regions": "position"})})
    assert face_regions(kept, [(1, 1, 2, 2)]) == (kept, None)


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
    assert "1001" not in graph and graph["3"]["inputs"]["model"] == ["1002", 0]
    assert graph["4000"]["inputs"] == {"value": 0.0, "width": 1216, "height": 832}
    assert graph["4010"]["inputs"] == {"value": 1.0, "width": 608, "height": 416}
    # The box touches the left border: no feather there.
    feather = round(0.03 * 832)
    assert graph["4011"]["inputs"] == {"mask": ["4010", 0], "left": 0, "top": feather,
                                       "right": feather, "bottom": feather}
    assert graph["4012"]["inputs"]["x"] == 0 and graph["4012"]["inputs"]["y"] == 208
    paste = graph["4013"]["inputs"]
    # Face detail ran on every face with figure 2's LoRA, before the paste.
    assert paste["source"] == ["3004", 0] and paste["destination"] == ["20", 0]
    assert graph["3004"]["inputs"]["segs"] == ["301", 0]
    assert graph["3004"]["inputs"]["model"] == ["1002", 0]
    assert "3001" not in graph and "3014" not in graph
    assert graph["9"]["inputs"]["images"] == ["4013", 0]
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
    for base in ({}, {"generation_id": "00000000-0000-4000-8000-0000000000aa",
                      "comfy_image_id": "00000000-0000-4000-8000-0000000000bb"}):
        with pytest.raises(ValidationError):
            ComfyScene.model_validate({"base": base})
