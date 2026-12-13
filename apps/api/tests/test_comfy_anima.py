"""Tests for Anima v1.0 ComfyUI pipeline: compiler, slicer, LoRA arch, presets, connect."""

from __future__ import annotations

import asyncio
import json
import struct
import uuid
from pathlib import Path

import asyncssh
import pytest
from test_comfy_connect import FakeHost, FakeHostConnector, client_for, wait_job
from test_comfy_servers import host_key, private_key  # noqa: F401
from test_generations import login

from novelai_api.comfy.keys import KeyStore, key_root
from novelai_api.comfy.lora_slice import slice_safetensors
from novelai_api.comfy.loras import ComfyLoraLabels, LoraLibrary, lora_root
from novelai_api.comfy.presets import CharacterPresetStore, ComfyCharacterPresetCreate
from novelai_api.comfy.runs import check_requirements
from novelai_api.comfy.scene import (
    ANIMA_CHECKPOINT,
    ANIMA_CLIP,
    ANIMA_LLLITE_ANY,
    ANIMA_LLLITE_INPAINT,
    ANIMA_NEGATIVE,
    ANIMA_QUALITY,
    ANIMA_STYLE_LORA,
    ANIMA_VAE,
    CharacterPreset,
    ComfyScene,
    ComfySceneBase,
    ComfySceneFaceDetail,
    ComfySceneFigure,
    ComfySceneHandDetail,
    ComfySceneRegion,
    ComfySceneSampler,
    ComfySceneStructure,
    ComfySceneStyle,
    SceneError,
    compile_scene,
    is_anima_checkpoint,
    reseed_repaint,
)
from novelai_api.comfy.ssh import HttpResult
from novelai_api.comfy.templates import requirements
from novelai_api.db import SCHEMA_VERSION, Database

ORIGIN = {"Origin": "https://testserver"}
EMPTY_JOINTS = [None] * 18


def _preset(
    name: str = "黄金",
    anima_lora: str | None = "aoqihuangjingjingwu_anima_1210_combobody.safetensors",
    sdxl_lora: str | None = "aoqiheilong_v2.safetensors",
) -> CharacterPreset:
    return CharacterPreset(
        id=str(uuid.uuid4()), name=name, lora_name=sdxl_lora,
        anima_lora_name=anima_lora, trigger="aoqihuangjingjingwu",
        strength=0.7, anima_strength=1.0,
        positive="blonde hair, green eyes, feathered wings", negative="blue hair",
    )


def _anima_scene(**overrides) -> ComfyScene:
    defaults = dict(
        quality=ANIMA_QUALITY,
        negative=ANIMA_NEGATIVE,
        style=ComfySceneStyle(lora=ANIMA_STYLE_LORA, strength=1.0, trigger="aoqistyle"),
        sampler=ComfySceneSampler(
            checkpoint=ANIMA_CHECKPOINT, steps=32, cfg=4.5, name="er_sde", scheduler="simple",
        ),
        structure=ComfySceneStructure(
            enabled=True, passes="both", model=ANIMA_LLLITE_ANY,
            strength=0.28, end=0.45, upscale_strength=0.45, upscale_end=0.65,
            low=0.17, high=0.45,
        ),
        face_detail=ComfySceneFaceDetail(enabled=True, denoise=0.42, steps=20, threshold=0.4),
    )
    defaults.update(overrides)
    return ComfyScene(**defaults)


def _make_safetensors(path: Path, tensors: dict[str, tuple[str, list[int], bytes]]) -> None:
    header: dict[str, object] = {"__metadata__": {"format": "pt"}}
    cursor = 0
    blobs: list[bytes] = []
    for name, (dtype, shape, payload) in tensors.items():
        header[name] = {
            "dtype": dtype, "shape": shape, "data_offsets": [cursor, cursor + len(payload)],
        }
        blobs.append(payload)
        cursor += len(payload)
    hbytes = json.dumps(header, separators=(",", ":")).encode("utf-8")
    with path.open("wb") as fh:
        fh.write(struct.pack("<Q", len(hbytes)))
        fh.write(hbytes)
        for blob in blobs:
            fh.write(blob)


def _read_safetensors(path: Path) -> tuple[dict, dict[str, bytes]]:
    with path.open("rb") as fh:
        hlen = struct.unpack("<Q", fh.read(8))[0]
        header = json.loads(fh.read(hlen).decode("utf-8"))
        base = 8 + hlen
        data = {}
        for k, v in header.items():
            if k == "__metadata__":
                continue
            fh.seek(base + v["data_offsets"][0])
            data[k] = fh.read(v["data_offsets"][1] - v["data_offsets"][0])
    return header, data


def _f32_to_bf16_bytes(values: list[float]) -> bytes:
    out = bytearray()
    for val in values:
        bits = struct.unpack("<I", struct.pack("<f", val))[0]
        out.extend(struct.pack("<H", (bits >> 16) & 0xFFFF))
    return bytes(out)


def _bf16_bytes_to_f32(raw: bytes) -> list[float]:
    vals = []
    for (u16,) in struct.iter_unpack("<H", raw):
        vals.append(struct.unpack("<f", struct.pack("<I", u16 << 16))[0])
    return vals


def test_slice_safetensors_combobody_and_nostyleleak(tmp_path: Path) -> None:
    src = tmp_path / "char_anima.safetensors"
    _make_safetensors(src, {
        "lora_unet_blocks_5_cross_attn_q.lora_up.weight": (
            "BF16", [2], _f32_to_bf16_bytes([1.0, -2.0]),
        ),
        "lora_unet_blocks_5_cross_attn_q.lora_down.weight": (
            "BF16", [2], _f32_to_bf16_bytes([1.0, 2.0]),
        ),
        "lora_unet_blocks_5_self_attn_q.lora_up.weight": (
            "F16", [2], struct.pack("<2e", 1.5, -0.5),
        ),
        "lora_unet_blocks_10_cross_attn_v.lora_up.weight": (
            "F32", [2], struct.pack("<2f", 10.0, -5.0),
        ),
        "lora_unet_blocks_18_mlp_fc1.lora_up.weight": (
            "BF16", [2], _f32_to_bf16_bytes([3.0, 4.0]),
        ),
        "lora_unet_blocks_20_cross_attn_k.lora_up.weight": (
            "F16", [2], struct.pack("<2e", 2.0, -4.0),
        ),
    })

    combo_dst = tmp_path / "char_anima_combobody.safetensors"
    stats = slice_safetensors(src, combo_dst, "combobody")
    assert (stats.dropped, stats.scaled, stats.kept) == (2, 2, 2)
    header, data = _read_safetensors(combo_dst)
    assert "lora_unet_blocks_18_mlp_fc1.lora_up.weight" not in header
    assert "lora_unet_blocks_20_cross_attn_k.lora_up.weight" not in header
    assert header["__metadata__"]["nai_slice_recipe"] == "combobody"
    bf = _bf16_bytes_to_f32(data["lora_unet_blocks_5_cross_attn_q.lora_up.weight"])
    assert bf[0] == pytest.approx(0.3, abs=0.01) and bf[1] == pytest.approx(-0.6, abs=0.01)
    # lora_down stays unscaled
    down = _bf16_bytes_to_f32(data["lora_unet_blocks_5_cross_attn_q.lora_down.weight"])
    assert down == [1.0, 2.0]
    f32 = struct.unpack("<2f", data["lora_unet_blocks_10_cross_attn_v.lora_up.weight"])
    assert f32[0] == pytest.approx(3.0) and f32[1] == pytest.approx(-1.5)

    nsl_dst = tmp_path / "char_anima_nostyleleak.safetensors"
    stats2 = slice_safetensors(src, nsl_dst, "nostyleleak")
    assert (stats2.dropped, stats2.scaled, stats2.kept) == (0, 3, 3)
    header2, data2 = _read_safetensors(nsl_dst)
    f16 = struct.unpack("<2e", data2["lora_unet_blocks_20_cross_attn_k.lora_up.weight"])
    assert f16[0] == pytest.approx(0.4, abs=0.01) and f16[1] == pytest.approx(-0.8, abs=0.01)


def test_lora_library_arch_inference_and_legacy_sidecar(tmp_path: Path) -> None:
    lib = LoraLibrary(tmp_path / "loras", free_reserve_bytes=0)
    sdxl_src = tmp_path / "aoqiheilong_v2.safetensors"
    sdxl_src.write_bytes(b"sdxl-weights")
    anima_src = tmp_path / "aoqihuangjingjingwu_anima_1210_combobody.safetensors"
    anima_src.write_bytes(b"anima-weights")

    s_item = lib.import_file(sdxl_src)
    a_item = lib.import_file(anima_src)
    assert s_item.arch == "sdxl" and a_item.arch == "anima"

    # Legacy sidecar without arch defaults to sdxl
    sidecar = lib.root / f"{s_item.sha256}.json"
    raw = json.loads(sidecar.read_text())
    raw.pop("arch")
    sidecar.write_text(json.dumps(raw))
    assert lib.get(s_item.sha256).arch == "sdxl"  # type: ignore[union-attr]

    updated = lib.label(
        s_item.sha256,
        ComfyLoraLabels(display_name="黑龙", kind="character", arch="anima", note="test"),
    )
    assert updated is not None and updated.arch == "anima"


def test_character_preset_shared_features_dual_lora_and_schema32_migration(tmp_path: Path) -> None:
    db = Database(tmp_path / "novelai.sqlite3")
    db.migrate()
    assert SCHEMA_VERSION == 32
    with db.connect(write=True) as conn:
        conn.execute("INSERT INTO users (id, label, created_at) VALUES ('u1', 'alice', 1)")
    store = CharacterPresetStore(db)
    created = store.create("u1", ComfyCharacterPresetCreate(
        name="黄金", lora_name="old_sdxl.safetensors",
        anima_lora_name="aoqihuangjingjingwu_anima_1210_combobody.safetensors",
        trigger="aoqihuangjingjingwu", strength=0.7, anima_strength=1.0,
        positive="blonde hair, green eyes, feathered wings", negative="blue hair",
    ))
    assert created.anima_lora_name == "aoqihuangjingjingwu_anima_1210_combobody.safetensors"
    assert created.anima_strength == 1.0
    assert store.anima_lora_names("u1") == ["aoqihuangjingjingwu_anima_1210_combobody.safetensors"]
    resolved = store.resolve("u1", {created.id})[created.id]
    assert resolved.lora_for(True) == ("aoqihuangjingjingwu_anima_1210_combobody.safetensors", 1.0)
    assert resolved.lora_for(False) == ("old_sdxl.safetensors", 0.7)


def test_anima_single_txt2img_and_multi_requires_base() -> None:
    assert is_anima_checkpoint(ANIMA_CHECKPOINT)
    assert not is_anima_checkpoint("NoobAI-XL-v1.1.safetensors")

    p1 = _preset("黄金")
    scene = _anima_scene(
        figures=[ComfySceneFigure(joints=EMPTY_JOINTS, character_preset=uuid.UUID(p1.id),
                                  prompt="blonde hair, green eyes, feathered wings")],
    )
    compiled = compile_scene(scene, {p1.id: p1}, seed=42)
    classes = {node["class_type"] for node in compiled.graph.values()}
    assert {"UNETLoader", "CLIPLoader", "VAELoader", "LoraLoaderModelOnly", "KSampler",
            "ModelPatchLoader", "AnimaLLLiteApply", "Canny", "ImageInvert",
            "DetailerForEach"}.issubset(classes)
    assert "CheckpointLoaderSimple" not in classes
    assert "CLIPNegPip" not in classes
    assert "LoraLoader" not in classes
    assert compiled.graph["4"]["inputs"]["unet_name"] == ANIMA_CHECKPOINT
    assert compiled.graph["4c"]["inputs"] == {
        "clip_name": ANIMA_CLIP, "type": "qwen_image", "device": "default",
    }
    assert compiled.graph["4v"]["inputs"]["vae_name"] == ANIMA_VAE
    assert ANIMA_STYLE_LORA in compiled.loras and p1.anima_lora_name in compiled.loras

    # Multi-figure without base is refused on Anima
    p2 = _preset("次元", anima_lora="aoqiciyuan_anima_1208_combobody.safetensors")
    multi_no_base = _anima_scene(figures=[
        ComfySceneFigure(
            joints=EMPTY_JOINTS, character_preset=uuid.UUID(p1.id), prompt="blonde hair",
        ),
        ComfySceneFigure(
            joints=EMPTY_JOINTS, character_preset=uuid.UUID(p2.id), prompt="white hair",
        ),
    ])
    with pytest.raises(SceneError) as exc:
        compile_scene(multi_no_base, {p1.id: p1, p2.id: p2})
    assert exc.value.code == "comfy_scene_anima_base_required"


def test_anima_multi_regional_lightlock_with_negative_lora_and_requirements() -> None:
    p1 = _preset("黄金", anima_lora="aoqihuangjingjingwu_anima_1210_combobody.safetensors")
    p2 = _preset("次元", anima_lora="aoqiciyuan_anima_1208_combobody.safetensors")
    scene = _anima_scene(
        style=ComfySceneStyle(
            lora=ANIMA_STYLE_LORA, strength=1.0, trigger="aoqistyle",
            negative_lora="gpt_style_anima_1210.safetensors", negative_strength=-0.5,
        ),
        base=ComfySceneBase(
            upload_id=uuid.uuid4(), denoise=0.50, upscale=1.5, upscale_denoise=0.35,
            repaint_mode="regional",
        ),
        figures=[
            ComfySceneFigure(joints=EMPTY_JOINTS, region=ComfySceneRegion(x=0, y=0, w=0.5, h=1),
                             character_preset=uuid.UUID(p1.id), prompt="blonde hair, wings"),
            ComfySceneFigure(joints=EMPTY_JOINTS, region=ComfySceneRegion(x=0.5, y=0, w=0.5, h=1),
                             character_preset=uuid.UUID(p2.id), prompt="white hair, blue horns"),
        ],
    )
    compiled = compile_scene(scene, {p1.id: p1, p2.id: p2}, seed=101, base_sha256="a" * 64)
    g = compiled.graph
    assert g["3"]["class_type"] == "RegionalSampler"
    assert g["3"]["inputs"]["base_only_steps"] == 4
    assert g["88"]["class_type"] == "RegionalSampler"
    assert g["88"]["inputs"]["base_only_steps"] == 2
    assert g["150"]["class_type"] == "ModelPatchLoader"
    assert g["150"]["inputs"]["name"] == ANIMA_LLLITE_ANY
    assert g["151i"]["class_type"] == "ImageInvert"
    assert g["151ui"]["class_type"] == "ImageInvert"
    # Pass 1 light lock 0.28 / 0.45 and Pass 2 upscale lock 0.45 / 0.65
    assert g["2002"]["inputs"]["strength"] == 0.28 and g["2002"]["inputs"]["end_percent"] == 0.45
    assert g["2002u"]["inputs"]["strength"] == 0.45 and g["2002u"]["inputs"]["end_percent"] == 0.65
    assert "gpt_style_anima_1210.safetensors" in compiled.loras

    # requirements() & check_requirements() must catch missing ModelPatchLoader models
    _classes, models = requirements(g)
    assert ("model_patches", ANIMA_LLLITE_ANY) in models
    assert ("diffusion_models", ANIMA_CHECKPOINT) in models
    assert ("text_encoders", ANIMA_CLIP) in models
    assert ("vae", ANIMA_VAE) in models

    class _FakeSession:
        async def comfy_http(self, _method, path, **_kwargs):
            cls = path.split("/")[-1]
            if cls == "ModelPatchLoader":
                body = {cls: {"input": {"required": {"name": [["other-patch.safetensors"]]}}}}
            else:
                body = {cls: {"input": {"required": {}}}}
            return HttpResult(200, "application/json", json.dumps(body).encode())

    result = asyncio.run(check_requirements(_FakeSession(), g))
    assert not result.ready and f"模型 {ANIMA_LLLITE_ANY}" in result.missing_models


def test_anima_seq_inpaint_and_reseed() -> None:
    p1 = _preset("黄金", anima_lora="aoqihuangjingjingwu_anima_1210_combobody.safetensors")
    p2 = _preset("次元", anima_lora="aoqiciyuan_anima_1208_combobody.safetensors")
    scene = _anima_scene(
        base=ComfySceneBase(
            upload_id=uuid.uuid4(), denoise=0.58, upscale=1.5, upscale_denoise=0.35,
            repaint_mode="seq_inpaint",
        ),
        figures=[
            ComfySceneFigure(joints=EMPTY_JOINTS, region=ComfySceneRegion(x=0, y=0, w=0.5, h=1),
                             character_preset=uuid.UUID(p1.id), prompt="blonde hair"),
            ComfySceneFigure(joints=EMPTY_JOINTS, region=ComfySceneRegion(x=0.5, y=0, w=0.5, h=1),
                             character_preset=uuid.UUID(p2.id), prompt="white hair"),
        ],
    )
    compiled = compile_scene(scene, {p1.id: p1, p2.id: p2}, seed=100, base_sha256="b" * 64)
    g = compiled.graph
    assert g["152"]["class_type"] == "ModelPatchLoader"
    assert g["152"]["inputs"]["name"] == ANIMA_LLLITE_INPAINT
    assert g["4500"]["class_type"] == "KSampler" and g["4510"]["class_type"] == "KSampler"
    s0_before, s1_before = g["4500"]["inputs"]["seed"], g["4510"]["inputs"]["seed"]
    reseed_repaint(g, 200)
    assert g["4500"]["inputs"]["seed"] != s0_before
    assert g["4510"]["inputs"]["seed"] != s1_before


def test_connect_with_anima_profile_provisions_anima_models_and_loras(
    tmp_path: Path, private_key: Path,  # noqa: F811
) -> None:
    db = Database(tmp_path / "state" / "novelai.sqlite3")
    db.migrate()
    host = FakeHost()
    connector = FakeHostConnector(host)
    lib = LoraLibrary(lora_root(db.path), free_reserve_bytes=0)
    for name in (ANIMA_STYLE_LORA, "aoqihuangjingjingwu_anima_1210_combobody.safetensors"):
        src = db.path.parent / name
        src.write_bytes(f"synthetic {name}".encode())
        lib.import_file(src, arch="anima")
    with client_for(db, connector) as client:
        login(client, db, "alice")
        KeyStore(key_root(db.path)).import_key(private_key)
        # Create a character preset with Anima LoRA
        r = client.post("/api/comfy/character-presets", headers=ORIGIN, json={
            "name": "黄金", "lora_name": None,
            "anima_lora_name": "aoqihuangjingjingwu_anima_1210_combobody.safetensors",
            "trigger": "aoqihuangjingjingwu", "strength": 0.7, "anima_strength": 1.0,
            "positive": "blonde hair", "negative": "",
        })
        assert r.status_code == 201, r.text
        key_pub = host_key()
        host.host_keys[("127.0.0.1", 2301)] = key_pub
        fp = asyncssh.import_public_key(key_pub).get_fingerprint()
        res = client.post("/api/comfy/connect", headers=ORIGIN, json={
            "command": "ssh -p 2301 root@127.0.0.1",
            "confirm_fingerprint": fp,
            "profile": "anima",
            "style_lora": ANIMA_STYLE_LORA,
        })
        assert res.status_code == 200, res.text
        job = wait_job(client, res.json()["job"]["id"])
        assert job["status"] == "succeeded", job["log"]
        assert job["profile_name"] == "Anima v1.0（一键连接）"
        nodes = [args[1] for name, args in host.calls if name == "node"]
        assert nodes == ["ComfyUI-Impact-Pack", "ComfyUI-Impact-Subpack", "ComfyUI-Anima-LLLite"]
        model_folders = [args[1] for name, args in host.calls if name == "model"]
        assert "diffusion_models" in model_folders
        assert "text_encoders" in model_folders
        assert "vae" in model_folders
        assert "model_patches" in model_folders
        assert any(ANIMA_STYLE_LORA in u for u in host.uploads)
        assert any("aoqihuangjingjingwu_anima_1210_combobody.safetensors" in u
                   for u in host.uploads)


# Every node class emitted by Anima compilation MUST exist in ComfyUI core +
# ComfyUI-Impact-Pack + ComfyUI-Impact-Subpack + ComfyUI-Anima-LLLite (no ComfyUI-ppm).
ANIMA_ALLOWED_NODES = {
    # ComfyUI core
    "UNETLoader", "CLIPLoader", "VAELoader", "LoraLoaderModelOnly", "CLIPTextEncode",
    "EmptyLatentImage", "KSampler", "VAEDecode", "VAEEncode", "SaveImage", "LoadImage",
    "LoadImageMask", "Canny", "ImageInvert", "ModelPatchLoader", "UpscaleModelLoader",
    "ImageUpscaleWithModel", "ImageScaleBy", "ImageScale", "ImageCompositeMasked",
    "SetLatentNoiseMask", "SolidMask", "FeatherMask", "MaskComposite", "MaskToImage",
    "ImageToMask", "InvertMask", "GetImageSize",
    # ComfyUI-Anima-LLLite
    "AnimaLLLiteApply",
    # ComfyUI-Impact-Pack + Impact-Subpack
    "ToBasicPipe", "KSamplerAdvancedProvider", "RegionalPrompt", "CombineRegionalPrompts",
    "RegionalSampler", "UltralyticsDetectorProvider", "BboxDetectorSEGS", "MaskToSEGS",
    "ImpactSEGSIntersectionFilter", "ImpactSEGSOrderedFilter", "DetailerForEach",
}


def test_anima_all_modes_avoid_ppm_and_isolate_inpaint() -> None:
    p1 = _preset("黄金", anima_lora="aoqihuangjingjingwu_anima_1210_combobody.safetensors")
    p2 = _preset("次元", anima_lora="aoqiciyuan_anima_1208_combobody.safetensors")
    presets = {p1.id: p1, p2.id: p2}
    figs2 = [
        ComfySceneFigure(joints=EMPTY_JOINTS, region=ComfySceneRegion(x=0, y=0, w=0.5, h=1),
                         character_preset=uuid.UUID(p1.id), prompt="blonde hair"),
        ComfySceneFigure(joints=EMPTY_JOINTS, region=ComfySceneRegion(x=0.5, y=0, w=0.5, h=1),
                         character_preset=uuid.UUID(p2.id), prompt="white hair"),
    ]
    cases = [
        ("single_txt2img", _anima_scene(figures=[figs2[0]], keep_first_pass=True), None),
        ("multi_box_regional", _anima_scene(
            base=ComfySceneBase(upload_id=uuid.uuid4(), denoise=0.5, upscale=1.5,
                                upscale_denoise=0.35, repaint_mode="regional"),
            figures=figs2, keep_first_pass=True,
            hand_detail=ComfySceneHandDetail(enabled=True),
        ), "a" * 64),
        ("multi_seq_inpaint", _anima_scene(
            base=ComfySceneBase(upload_id=uuid.uuid4(), denoise=0.58, upscale=1.5,
                                upscale_denoise=0.35, repaint_mode="seq_inpaint"),
            figures=figs2, keep_first_pass=True,
        ), "b" * 64),
        ("single_ticked_inpaint_upscale", _anima_scene(
            base=ComfySceneBase(upload_id=uuid.uuid4(), denoise=0.45, upscale=1.5,
                                upscale_denoise=0.35, inpaint=True, feather=0.03),
            figures=[figs2[0], figs2[1].model_copy(update={"repaint": False})],
            hand_detail=ComfySceneHandDetail(enabled=True),
        ), "c" * 64),
    ]
    for label, sc, sha in cases:
        compiled = compile_scene(sc, presets, seed=7, base_sha256=sha)
        classes = {node["class_type"] for node in compiled.graph.values()}
        forbidden = classes - ANIMA_ALLOWED_NODES
        assert not forbidden, f"{label} emitted unexpected nodes: {forbidden}"
        if label in ("multi_box_regional", "multi_seq_inpaint"):
            assert compiled.outputs == {"9": "final", "81": "first_pass"}
        if label == "single_ticked_inpaint_upscale":
            # SaveImage must come from final ImageCompositeMasked (after detailers), with
            # resized soft mask and forced face region filter even for 1 ticked figure.
            save_src = compiled.graph["9"]["inputs"]["images"][0]
            assert compiled.graph[save_src]["class_type"] == "ImageCompositeMasked"
            assert compiled.graph["4002"]["class_type"] == "GetImageSize"
            assert any(n["class_type"] == "ImpactSEGSIntersectionFilter"
                       for n in compiled.graph.values())


def test_web_lora_slice_endpoint(tmp_path: Path, private_key: Path) -> None:  # noqa: F811
    db = Database(tmp_path / "state" / "novelai.sqlite3")
    db.migrate()
    lib = LoraLibrary(lora_root(db.path), free_reserve_bytes=0)
    src_anima = tmp_path / "hero_anima_1211.safetensors"
    _make_safetensors(src_anima, {
        "lora_unet_blocks_5_cross_attn_q.lora_up.weight": (
            "F32", [2], struct.pack("<2f", 1.0, 2.0)),
        "lora_unet_blocks_20_mlp_fc1.lora_up.weight": (
            "F32", [2], struct.pack("<2f", 3.0, 4.0)),
    })
    info = lib.import_file(src_anima, arch="anima")
    lib.label(info.sha256, ComfyLoraLabels(
        display_name="测试角色", kind="character", arch="anima", note="",
    ))
    src_sdxl = tmp_path / "legacy_sdxl.safetensors"
    src_sdxl.write_bytes(b"sdxl-bytes")
    sdxl_info = lib.import_file(src_sdxl, arch="sdxl")

    with client_for(db, FakeHostConnector(FakeHost())) as client:
        login(client, db, "alice")
        r = client.post(f"/api/comfy/loras/{info.sha256}/slice", headers=ORIGIN,
                        json={"recipe": "combobody"})
        assert r.status_code == 201, r.text
        sliced = r.json()
        assert sliced["file_name"] == "hero_anima_1211_combobody.safetensors"
        assert sliced["arch"] == "anima"
        assert sliced["kind"] == "character"
        assert "组合切片" in sliced["display_name"]
        # Duplicate filename -> 409
        dup = client.post(f"/api/comfy/loras/{info.sha256}/slice", headers=ORIGIN,
                          json={"recipe": "combobody"})
        assert dup.status_code == 409 and dup.json()["code"] == "comfy_lora_name_taken"
        # SDXL LoRA rejected -> 422
        bad = client.post(f"/api/comfy/loras/{sdxl_info.sha256}/slice", headers=ORIGIN,
                          json={"recipe": "combobody"})
        assert bad.status_code == 422 and bad.json()["code"] == "comfy_lora_slice_unsupported"
        # Missing sha -> 404
        miss = client.post(f"/api/comfy/loras/{'0' * 64}/slice", headers=ORIGIN,
                           json={"recipe": "combobody"})
        assert miss.status_code == 404


def test_server_check_scene_endpoint(tmp_path: Path, private_key: Path) -> None:  # noqa: F811
    from contextlib import asynccontextmanager

    db = Database(tmp_path / "state" / "novelai.sqlite3")
    db.migrate()
    host = FakeHost()

    class _CheckSession:
        async def comfy_http(self, method, path, **_kwargs):
            if path.startswith("/object_info/"):
                cls = path.split("/")[-1]
                if cls == "AnimaLLLiteApply":
                    return HttpResult(200, "application/json", b"{}")
                if cls == "ModelPatchLoader":
                    body = {cls: {"input": {"required": {"name": [["wrong.safetensors"]]}}}}
                else:
                    body = {cls: {"input": {"required": {}}}}
                return HttpResult(200, "application/json", json.dumps(body).encode())
            return HttpResult(404, "application/json", b"{}")

    class _CheckConnector(FakeHostConnector):
        @asynccontextmanager
        async def session(self, target):
            yield _CheckSession()

    with client_for(db, _CheckConnector(host)) as client:
        login(client, db, "alice")
        key_id = KeyStore(key_root(db.path)).import_key(private_key).id
        key_pub = host_key()
        host.host_keys[("gpu.example.org", 2302)] = key_pub
        fp = asyncssh.import_public_key(key_pub).get_fingerprint()
        srv = client.post("/api/comfy/servers", headers=ORIGIN, json={
            "name": "anima-box", "host": "gpu.example.org", "port": 2302, "username": "root",
            "key_id": key_id, "install_dir": None, "comfy_port": 8188,
        }).json()
        assert client.post(f"/api/comfy/servers/{srv['id']}/host-key/trust", headers=ORIGIN,
                           json={"fingerprint": fp}).status_code == 200
        sc = _anima_scene(figures=[ComfySceneFigure(joints=EMPTY_JOINTS, prompt="1girl")])
        res = client.post(f"/api/comfy/servers/{srv['id']}/check-scene", headers=ORIGIN,
                          json={"scene": sc.model_dump(mode="json")})
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["ready"] is False
        assert "节点 AnimaLLLiteApply" in data["missing_nodes"]
        assert f"模型 {ANIMA_LLLITE_ANY}" in data["missing_models"]


def test_anima_training_uses_anima_scripts_and_updates_existing_preset(
    tmp_path: Path, private_key: Path,  # noqa: F811
) -> None:
    import subprocess
    import time
    from contextlib import asynccontextmanager

    from test_comfy_provision import ready_server
    from test_comfy_training import PNG, generation
    from test_comfy_training import client_for as train_client_for
    from test_generations import FakeProvider

    from novelai_api.comfy import scripts
    from novelai_api.comfy.ssh import CommandResult
    from novelai_api.generations import GeneratedImage

    # Syntax-check the real bash scripts shipped for Anima training.
    for script in (scripts.TRAIN_ANIMA_PREPARE, scripts.TRAIN_ANIMA_LAUNCH):
        res = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True)
        assert res.returncode == 0, res.stderr

    db = Database(tmp_path / "state" / "novelai.sqlite3")
    db.migrate()
    calls: list[tuple[str, list[str]]] = []
    weights = {"huangjing_anima_v1.safetensors": b"anima-weights-bytes"}

    class _Session:
        async def run(self, argv, *, timeout, stdin=None):
            args = list(argv[3:])
            if stdin == scripts.PROBE:
                return CommandResult(0, "install_dir=/root/comfyui-nai\ncomfyui_running=0\n", "")
            if stdin == scripts.TRAIN_ANIMA_PREPARE:
                calls.append(("anima_prepare", args))
                return CommandResult(0, "\n".join([
                    "workdir=/tmp/nai-train/job",
                    "trainer=/root/sd-scripts",
                    "python=/root/venv/bin/python",
                    "unet=/root/m/anima-base-v1.0.safetensors",
                    "qwen3=/root/m/qwen_3_06b_base.safetensors",
                    "vae=/root/m/qwen_image_vae.safetensors",
                    "disk_free_kib=104857600",
                ]), "")
            if stdin == scripts.TRAIN_ANIMA_LAUNCH:
                calls.append(("anima_launch", args))
                return CommandResult(0, "[train] started Anima\n", "")
            if stdin == scripts.TRAIN_STATUS:
                calls.append(("status", args))
                size = len(weights["huangjing_anima_v1.safetensors"])
                return CommandResult(
                    0, f"state=exited\nexit_code=0\nfile={size} huangjing_anima_v1.safetensors\n",
                    "",
                )
            return CommandResult(0, "", "")

        async def put_file(self, local, remote):
            pass

        async def get_file(self, remote, local):
            Path(local).write_bytes(weights[remote.rsplit("/", 1)[1]])

    from test_comfy_servers import FakeConnector

    class _Connector(FakeConnector):
        @asynccontextmanager
        async def session(self, target):
            self.sessions.append(target)
            yield _Session()

    provider = FakeProvider([GeneratedImage(PNG, "image/png"), GeneratedImage(PNG, "image/png")])
    conn = _Connector()
    with train_client_for(db, conn, provider) as client:
        login(client, db, "alice")
        server_id = ready_server(client, db, conn, private_key)
        gen_id = generation(client)
        # Existing SDXL preset sharing the same trigger -> Anima training should update it in-place
        existing = client.post("/api/comfy/character-presets", headers=ORIGIN, json={
            "name": "黄金", "lora_name": "old_sdxl.safetensors", "trigger": "aoqihuangjing",
            "strength": 0.7, "positive": "blonde hair, green eyes", "negative": "blue hair",
        }).json()

        created = client.post("/api/comfy/trainings", headers=ORIGIN, json={
            "server_id": server_id, "arch": "anima", "kind": "character",
            "trigger": "aoqihuangjing", "output_name": "huangjing_anima_v1",
            "display_name": "黄金", "stop_comfyui": False,
            "params": {"epochs": 12, "network_dim": 32, "network_alpha": 16,
                       "unet_lr": 1e-4, "text_encoder_lr": 0, "batch_size": 4,
                       "resolution": 1024, "save_every": 2, "repeats": 3, "seed": 42},
            "items": [{"generation_id": gen_id, "image_index": 0, "caption": "blonde hair"}],
        })
        assert created.status_code == 202, created.text
        tid = created.json()["id"]
        assert created.json()["arch"] == "anima"
        deadline = time.monotonic() + 5
        while True:
            cur = client.get(f"/api/comfy/trainings/{tid}").json()
            if cur["status"] not in ("preparing", "uploading", "training", "importing"):
                break
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert cur["status"] == "succeeded", cur
        assert cur["preset_id"] == existing["id"]
        assert any(name == "anima_prepare" for name, _ in calls)
        assert any(name == "anima_launch" for name, _ in calls)
        loras_list = client.get("/api/comfy/loras").json()["items"]
        imported = next(item for item in loras_list if item["sha256"] == cur["lora_sha256"])
        assert imported["arch"] == "anima"
        presets_list = client.get("/api/comfy/character-presets").json()["items"]
        matched = [item for item in presets_list if item["trigger"] == "aoqihuangjing"]
        assert len(matched) == 1
        assert matched[0]["lora_name"] == "old_sdxl.safetensors"
        assert matched[0]["anima_lora_name"] == "huangjing_anima_v1.safetensors"
        assert matched[0]["anima_strength"] == 1.0
        assert matched[0]["positive"] == "blonde hair, green eyes"



def test_anima_mixed_gpt_gemini_negative_and_slice_overrides(tmp_path: Path) -> None:
    """Multi-figure Anima scene: Fig1 GPT preset, Fig2 Gemini preset, Fig3 sliced with neg off."""
    database = Database(tmp_path / "state" / "novelai.sqlite3")
    database.migrate()
    with database.connect(write=True) as conn:
        conn.execute(
            "INSERT INTO users (id, label, created_at) VALUES (?, ?, ?)", ("alice", "alice", 1),
        )
    store = CharacterPresetStore(database)
    p_gpt = store.create("alice", ComfyCharacterPresetCreate(
        name="CharGPT", anima_lora_name="chargpt_anima.safetensors", anima_strength=1.0,
        anima_negative_lora="gpt_style_anima.safetensors", anima_negative_strength=-1.0,
        trigger="chargpt", positive="white hair",
    ))
    p_gem = store.create("alice", ComfyCharacterPresetCreate(
        name="CharGemini", anima_lora_name="chargem_anima.safetensors", anima_strength=0.9,
        anima_negative_lora="gemini_style_anima.safetensors", anima_negative_strength=-0.8,
        trigger="chargem", positive="black hair",
    ))
    p_slice = store.create("alice", ComfyCharacterPresetCreate(
        name="CharSlice", anima_lora_name="charslice_anima.safetensors", anima_strength=1.0,
        anima_negative_lora="gpt_style_anima.safetensors", anima_negative_strength=-1.0,
        trigger="charslice", positive="blonde hair",
    ))

    anima_names = store.anima_lora_names("alice")
    assert set(anima_names) >= {
        "chargpt_anima.safetensors", "chargem_anima.safetensors",
        "charslice_anima.safetensors", "gpt_style_anima.safetensors",
        "gemini_style_anima.safetensors",
    }

    presets = store.resolve("alice", {p_gpt.id, p_gem.id, p_slice.id})
    scene = ComfyScene.model_validate({
        "canvas": {"w": 1216, "h": 832},
        "sampler": {"checkpoint": "anima-base-v1.0.safetensors", "steps": 32, "cfg": 4.5,
                    "name": "er_sde", "scheduler": "simple"},
        "style": {"lora": "aoqistyle_anima_1208.safetensors", "strength": 1.0,
                  "trigger": "aoqistyle", "negative_lora": "fallback_style.safetensors",
                  "negative_strength": -0.5},
        "base": {"upload_id": str(uuid.uuid4()), "denoise": 0.5, "upscale": 1.0,
                 "repaint_mode": "regional"},
        "figures": [
            {"joints": EMPTY_JOINTS, "region": {"x": 0.0, "y": 0.0, "w": 0.33, "h": 1.0},
             "character_preset": p_gpt.id, "prompt": "white hair"},
            {"joints": EMPTY_JOINTS, "region": {"x": 0.33, "y": 0.0, "w": 0.33, "h": 1.0},
             "character_preset": p_gem.id, "prompt": "black hair"},
            {"joints": EMPTY_JOINTS, "region": {"x": 0.66, "y": 0.0, "w": 0.34, "h": 1.0},
             "character_preset": p_slice.id,
             "lora_name": "charslice_anima_combobody.safetensors",
             "negative_lora": "", "prompt": "blonde hair"},
        ],
    })
    compiled = compile_scene(scene, presets, seed=42, base_sha256="a" * 64)
    g = compiled.graph
    assert g["1001"]["inputs"]["lora_name"] == "chargpt_anima.safetensors"
    assert g["1001g"]["inputs"]["lora_name"] == "gpt_style_anima.safetensors"
    assert g["1001g"]["inputs"]["strength_model"] == -1.0
    assert g["1002"]["inputs"]["lora_name"] == "chargem_anima.safetensors"
    assert g["1002g"]["inputs"]["lora_name"] == "gemini_style_anima.safetensors"
    assert g["1002g"]["inputs"]["strength_model"] == -0.8
    assert g["1003"]["inputs"]["lora_name"] == "charslice_anima_combobody.safetensors"
    assert "1003g" not in g
    assert "fallback_style.safetensors" not in compiled.loras
    assert set(compiled.loras) == {
        "aoqistyle_anima_1208.safetensors",
        "chargpt_anima.safetensors", "gpt_style_anima.safetensors",
        "chargem_anima.safetensors", "gemini_style_anima.safetensors",
        "charslice_anima_combobody.safetensors",
    }


def test_web_lora_upload_and_connect_sibling_sync(tmp_path: Path) -> None:
    """Browser streaming upload validates safetensors, sets labels, and connect syncs siblings."""
    from fastapi.testclient import TestClient

    from novelai_api.app import create_app
    from novelai_api.config import Settings

    database = Database(tmp_path / "state" / "novelai.sqlite3")
    database.migrate()
    app = create_app(Settings(database.path, "https://testserver"), database)
    tensors_base = {
        "lora_unet_blocks_0_cross_attn.lora_up.weight": (
            "BF16", [2], _f32_to_bf16_bytes([1.0, -1.0]),
        ),
        "lora_unet_blocks_20_mlp.lora_up.weight": (
            "BF16", [2], _f32_to_bf16_bytes([2.0, 2.0]),
        ),
    }
    full_path = tmp_path / "hero_anima.safetensors"
    _make_safetensors(full_path, tensors_base)
    gem_path = tmp_path / "gemini_style_anima.safetensors"
    _make_safetensors(gem_path, {
        **tensors_base,
        "lora_unet_blocks_1_self_attn.lora_up.weight": (
            "BF16", [2], _f32_to_bf16_bytes([0.5, 0.5]),
        ),
    })
    other_path = tmp_path / "other.safetensors"
    _make_safetensors(other_path, {
        "lora_unet_blocks_2_self_attn.lora_up.weight": (
            "BF16", [2], _f32_to_bf16_bytes([3.0, 4.0]),
        ),
    })

    with TestClient(app, base_url="https://testserver") as client:
        login(client, database, "alice")
        up = client.post(
            "/api/comfy/loras/upload",
            params={"name": "gemini_style_anima.safetensors", "arch": "anima",
                    "kind": "style", "display_name": "Gemini 去画风负权",
                    "note": "配合 Gemini 训练集角色用 -1.0"},
            headers={**ORIGIN, "Content-Type": "application/octet-stream"},
            content=gem_path.read_bytes(),
        )
        assert up.status_code == 201, up.text
        gem = up.json()
        assert gem["file_name"] == "gemini_style_anima.safetensors"
        assert gem["arch"] == "anima" and gem["kind"] == "style"
        assert gem["display_name"] == "Gemini 去画风负权"

        bad = client.post(
            "/api/comfy/loras/upload",
            params={"name": "not_st.safetensors"},
            headers={**ORIGIN, "Content-Type": "application/octet-stream"},
            content=b"PK\x03\x04this is a zip not safetensors",
        )
        assert bad.status_code == 422 and bad.json()["code"] == "comfy_lora_invalid"
        bad_ct = client.post(
            "/api/comfy/loras/upload",
            params={"name": "wrong_ct.safetensors"},
            headers={**ORIGIN, "Content-Type": "application/json"},
            content=gem_path.read_bytes(),
        )
        assert bad_ct.status_code == 415

        dup = client.post(
            "/api/comfy/loras/upload",
            params={"name": "gemini_style_anima.safetensors"},
            headers={**ORIGIN, "Content-Type": "application/octet-stream"},
            content=other_path.read_bytes(),
        )
        assert dup.status_code == 409 and dup.json()["code"] == "comfy_lora_name_taken"

        up_char = client.post(
            "/api/comfy/loras/upload",
            params={"name": "hero_anima.safetensors", "arch": "anima", "kind": "character"},
            headers={**ORIGIN, "Content-Type": "application/octet-stream"},
            content=full_path.read_bytes(),
        )
        assert up_char.status_code == 201, up_char.text
        sliced = client.post(
            f"/api/comfy/loras/{up_char.json()['sha256']}/slice",
            headers=ORIGIN, json={"recipe": "combobody"},
        )
        assert sliced.status_code == 201, sliced.text
        client.post("/api/comfy/character-presets", headers=ORIGIN, json={
            "name": "Hero", "anima_lora_name": "hero_anima.safetensors",
            "anima_negative_lora": "gemini_style_anima.safetensors",
            "anima_negative_strength": -1.0, "trigger": "hero", "positive": "red hair",
        })
        from types import SimpleNamespace

        from novelai_api.comfy.connect import ConnectService

        with database.connect() as conn:
            user = conn.execute("SELECT id FROM users WHERE label = 'alice'").fetchone()
        connect = ConnectService(
            SimpleNamespace(store=None), KeyStore(key_root(database.path)),
            None, CharacterPresetStore(database),
            LoraLibrary(lora_root(database.path)),
        )
        definition, _pname, _notes = connect._plan(
            user["id"], "anima", "aoqistyle_anima_1208.safetensors", None, [],
        )
        assert set(definition.library_loras) >= {
            up_char.json()["sha256"], sliced.json()["sha256"], gem["sha256"],
        }
