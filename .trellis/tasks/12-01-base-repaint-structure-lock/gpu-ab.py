"""A/B kit for the structure lock and the hand detailer (Step 3 of implement.md).

Compiles one NovelAI-base scene into several variants with the project's own compiler
(`compile_scene`), submits them to a ComfyUI reachable over an SSH tunnel, downloads the final
images and records the wall-clock time per variant. It prints only variant names, node info
and timings — never prompts or image content.

Run from `apps/api` with its venv, a tunnel open (`ssh -N -L 8188:127.0.0.1:8188 ...`) and a
disposable output directory under /var/tmp:

    uv run --offline python -I ../../.trellis/tasks/12-01-base-repaint-structure-lock/gpu-ab.py \
        --kit kit.json --base base.png --out /var/tmp/ab1201/out [--no-style] [--dry-run]

`kit.json` = {"scene": <ComfyScene with base set>, "presets": {id: CharacterPreset fields},
"seed"?: int}.
`--example kit.json` writes a synthetic duo kit using the built-in seed characters. The base
PNG must have the scene canvas size; the operator picks it (a reviewed NovelAI base). Use
`--no-style` only for the assistant's own preview (no-style images may be viewed).
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import sys
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from PIL import Image

from novelai_api.comfy.presets import SEED_CHARACTERS
from novelai_api.comfy.scene import (SAVE, CharacterPreset, ComfyScene, ComfySceneBase,
                                     compile_scene)

OFF = {"enabled": False}
LOCK045 = {"enabled": True, "strength": 0.45, "end": 0.6}
LOCK035 = {"enabled": True, "strength": 0.35, "end": 0.6}
# name -> settings on top of the scene: lock = structure update, hands = hand detailer,
# up = upscale_denoise increase, model = 4x-AnimeSharp upscale, target = upscale factor
# (None = the scene's own), dn = first-pass denoise change, nochar = no character LoRAs,
# nostyle = no style LoRA, noface = face detailer off.
VARIANTS: dict[str, dict] = {
    "a-off": {"lock": OFF},
    "b-lock035": {"lock": LOCK035},
    "c-lock045": {"lock": LOCK045},
    "d-lock060": {"lock": {"enabled": True, "strength": 0.6, "end": 0.6}},
    "e-lock045-hands": {"lock": LOCK045, "hands": True},
    # Sharpness follow-up: more redraw after the upscale (+0.1 on the scene's own value).
    "f-off-up01": {"lock": OFF, "up": 0.1},
    "g-lock045-up01": {"lock": LOCK045, "up": 0.1},
    "h-lock045-end04-up01": {"lock": {**LOCK045, "end": 0.4}, "up": 0.1},
    # Hires follow-up: model upscale instead of the plain ImageScaleBy.
    "i-lock045-up01-anime15": {"lock": LOCK045, "up": 0.1, "model": True},
    "j-lock045-up01-anime20": {"lock": LOCK045, "up": 0.1, "model": True, "target": 2.0},
    # 12-01 evening batch: without character LoRAs / style LoRA, more hires variants.
    "k-nochar-off": {"lock": OFF, "nochar": True},
    "l-nochar-lock045-up01": {"lock": LOCK045, "up": 0.1, "nochar": True},
    "m-nochar-lock045-up01-anime15": {"lock": LOCK045, "up": 0.1, "model": True,
                                      "nochar": True},
    "n-lock045-up02-anime15": {"lock": LOCK045, "up": 0.2, "model": True},
    "o-lock045-up01-anime15-hands": {"lock": LOCK045, "up": 0.1, "model": True,
                                     "hands": True},
    "p-dn01-lock045-up01-anime15": {"lock": LOCK045, "up": 0.1, "model": True, "dn": -0.1},
    "q-nostyle-lock045-up01-anime15": {"lock": LOCK045, "up": 0.1, "model": True,
                                       "nostyle": True},
    "r-lock035-up01-anime15": {"lock": LOCK035, "up": 0.1, "model": True},
    # 12-01 night: operator liked p (16) and r (18) -> lower first pass + lighter lock + AI upscale.
    "s-dn01-lock035-up01-anime15": {"lock": LOCK035, "up": 0.1, "model": True, "dn": -0.1},
    "t-dn015-lock035-up01-anime15": {"lock": LOCK035, "up": 0.1, "model": True, "dn": -0.15},
    "u-dn01-lock025-up01-anime15": {"lock": {**LOCK035, "strength": 0.25}, "up": 0.1,
                                    "model": True, "dn": -0.1},
    "v-dn01-lock035-up015-anime15": {"lock": LOCK035, "up": 0.15, "model": True, "dn": -0.1},
    "w-dn01-lock035-up01-anime15-hands": {"lock": LOCK035, "up": 0.1, "model": True,
                                          "dn": -0.1, "hands": True},
    "x-dn01-lock035-up01-anime20": {"lock": LOCK035, "up": 0.1, "model": True, "dn": -0.1,
                                    "target": 2.0},
    # 12-01 late: operator liked u (21) -> lighter lock / shorter lock around it.
    "y-dn01-lock020-up01-anime15": {"lock": {**LOCK035, "strength": 0.2}, "up": 0.1,
                                    "model": True, "dn": -0.1},
    "z-dn01-lock025-end05-up01-anime15": {"lock": {**LOCK035, "strength": 0.25, "end": 0.5},
                                          "up": 0.1, "model": True, "dn": -0.1},
    # 12-02: feature bleeding (eye colour / forehead mark) and 4-person diagnosis around u.
    "u1-noface-dn01-lock025-up01-anime15": {"lock": {**LOCK035, "strength": 0.25}, "up": 0.1,
                                            "model": True, "dn": -0.1, "noface": True},
    "u2-dn0-lock025-up01-anime15": {"lock": {**LOCK035, "strength": 0.25}, "up": 0.1,
                                    "model": True},
    "u3-dn01-lock025-up01-anime20": {"lock": {**LOCK035, "strength": 0.25}, "up": 0.1,
                                     "model": True, "dn": -0.1, "target": 2.0},
    # u with faces paired to figures by region overlap (needs the 12-02 scene.py).
    "u4-regionface-dn01-lock025-up01-anime15": {"lock": {**LOCK035, "strength": 0.25},
                                                "up": 0.1, "model": True, "dn": -0.1},
}
UPSCALE_MODEL = "4x-AnimeSharp.safetensors"
# 12-02+ scene.py compiles the model upscale itself (ComfySceneBase.upscale_model).
NATIVE_UPSCALE = "upscale_model" in ComfySceneBase.model_fields


def model_upscale(graph: dict) -> None:
    """Replace ImageScaleBy "82" (decoded first pass) by model 4x + scale down to the target."""
    node = graph["82"]["inputs"]
    graph["84"] = {"class_type": "UpscaleModelLoader", "inputs": {"model_name": UPSCALE_MODEL}}
    graph["85"] = {"class_type": "ImageUpscaleWithModel",
                   "inputs": {"upscale_model": ["84", 0], "image": node["image"]}}
    node["image"] = ["85", 0]
    node["scale_by"] = round(node["scale_by"] / 4, 6)


def example(path: Path) -> None:
    ids = [str(uuid.uuid4()) for _ in range(2)]
    presets = {preset_id: {"id": preset_id, **seed.model_dump()}
               for preset_id, seed in zip(ids, SEED_CHARACTERS[:2], strict=True)}
    scene = ComfyScene.model_validate({
        "canvas": {"w": 1216, "h": 832}, "base_prompt": "2girls, simple background",
        "base": {"generation_id": str(uuid.uuid4())}, "face_detail": {"enabled": True},
        "figures": [{"joints": [None] * 18, "character_preset": preset_id, "prompt": "1girl",
                     "region": {"x": 0.5 * i, "y": 0, "w": 0.5, "h": 1}}
                    for i, preset_id in enumerate(ids)]})
    path.write_text(json.dumps({"scene": scene.model_dump(mode="json"), "presets": presets},
                               indent=2))
    print(f"wrote synthetic kit {path}")


def request(url: str, path: str, *, data: bytes | None = None,
            headers: dict[str, str] | None = None) -> bytes:
    req = urllib.request.Request(url + path, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=60) as response:
        return response.read()


def upload(url: str, name: str, content: bytes) -> None:
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; "
            f"filename=\"{name}\"\r\nContent-Type: image/png\r\n\r\n").encode() + content
    body += f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\n" \
            f"true\r\n--{boundary}--\r\n".encode()
    request(url, "/upload/image", data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})


def run(url: str, graph: dict, out: Path, timeout: float) -> float:
    started = time.monotonic()
    answer = json.loads(request(url, "/prompt", data=json.dumps(
        {"prompt": graph, "client_id": "gpu-ab"}).encode(),
        headers={"Content-Type": "application/json"}))
    prompt_id = answer["prompt_id"]
    while time.monotonic() - started < timeout:
        time.sleep(2)
        history = json.loads(request(url, f"/history/{prompt_id}")).get(prompt_id)
        if not history:
            continue
        status = history.get("status", {})
        if status.get("status_str") == "error":
            raise RuntimeError(f"ComfyUI error in {out.name}")
        images = history.get("outputs", {}).get(SAVE, {}).get("images", [])
        if images:
            image = images[0]
            query = urllib.parse.urlencode({"filename": image["filename"],
                                            "subfolder": image["subfolder"],
                                            "type": image["type"]})
            out.write_bytes(request(url, f"/view?{query}"))
            return time.monotonic() - started
    raise TimeoutError(f"{out.name} did not finish in {timeout:.0f} s")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--example", type=Path)
    parser.add_argument("--kit", type=Path)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:8188")
    parser.add_argument("--seed", type=int, help="default: the kit's seed, else 1201")
    parser.add_argument("--only", nargs="*", choices=sorted(VARIANTS))
    parser.add_argument("--seed-offset", type=int, default=0,
                        help="added to the seed (another row of the same task)")
    parser.add_argument("--no-style", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--timeout", type=float, default=900)
    args = parser.parse_args()
    if args.example:
        example(args.example)
        return 0
    if not (args.kit and args.out and (args.base or args.dry_run)):
        parser.error("--kit and --out are required (and --base unless --dry-run)")
    kit = json.loads(args.kit.read_text())
    scene = ComfyScene.model_validate(kit["scene"])
    if scene.base is None:
        parser.error("the kit scene must have base set")
    presets = {key: CharacterPreset(**value) for key, value in kit["presets"].items()}
    seed = (args.seed if args.seed is not None else int(kit.get("seed", 1201))) \
        + args.seed_offset
    if args.no_style:
        scene = scene.model_copy(update={"style": scene.style.model_copy(
            update={"lora": None, "trigger": ""})})
    base_png = args.base.read_bytes() if args.base else b"dry-run"
    if args.base:
        with Image.open(args.base) as image:
            if image.size != (scene.canvas.w, scene.canvas.h):
                parser.error(f"base is {image.size}, scene canvas is "
                             f"{(scene.canvas.w, scene.canvas.h)}")
    sha = hashlib.sha256(base_png).hexdigest()
    args.out.mkdir(parents=True, exist_ok=True)
    if not args.dry_run:
        info = json.loads(request(args.url, "/object_info/Canny")).get("Canny", {})
        print("Canny inputs:", json.dumps(info.get("input", {}).get("required", {})))
        upload(args.url, f"base-{sha}.png", base_png)
    timings: dict[str, float] = {}
    for name, spec in VARIANTS.items():
        if args.only and name not in args.only:
            continue
        base = scene.base
        variant = scene.model_copy(update={
            "structure": scene.structure.model_copy(update=spec.get("lock", {})),
            "hand_detail": scene.hand_detail.model_copy(
                update={"enabled": spec.get("hands", False)}),
            "face_detail": scene.face_detail.model_copy(update={"enabled": False})
            if spec.get("noface") else scene.face_detail,
            "base": base.model_copy(update={
                "upscale": spec.get("target") or base.upscale,
                "denoise": max(0.05, round(base.denoise + spec.get("dn", 0), 2)),
                "upscale_denoise": min(1.0, round(base.upscale_denoise + spec.get("up", 0), 2)),
                **({"upscale_model": UPSCALE_MODEL if spec.get("model") else ""}
                   if NATIVE_UPSCALE else {}),
            })})
        if spec.get("nostyle"):
            variant = variant.model_copy(update={"style": variant.style.model_copy(
                update={"lora": None, "trigger": ""})})
        variant_presets = {key: dataclasses.replace(value, lora_name=None)
                           for key, value in presets.items()} if spec.get("nochar") else presets
        compiled = compile_scene(ComfyScene.model_validate(variant.model_dump()),
                                 variant_presets, seed, sha)
        by_model = spec.get("model", False) and not NATIVE_UPSCALE
        if by_model:
            if "82" not in compiled.graph:
                parser.error(f"{name}: the scene has no upscale pass")
            model_upscale(compiled.graph)
        (args.out / f"{name}.graph.json").write_text(json.dumps(compiled.graph, indent=1))
        if args.dry_run:
            classes = sorted({node["class_type"] for node in compiled.graph.values()})
            print(f"{name}: {len(compiled.graph)} nodes, {', '.join(classes)}")
            continue
        for mask_name, png in compiled.masks.items():
            upload(args.url, mask_name, png)
        timings[name] = round(run(args.url, compiled.graph, args.out / f"{name}.png",
                                  args.timeout), 1)
        print(f"{name}: {timings[name]} s")
        (args.out / "timings.json").write_text(json.dumps(timings, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
