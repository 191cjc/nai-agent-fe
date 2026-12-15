"""Anima single-figure 3D VRM pose control: renders, presets, compiler, routes & runs."""

from __future__ import annotations

import hashlib
import io
import stat
import uuid
from pathlib import Path

import pytest
from PIL import Image
from support.core import login
from test_comfy_runs import ORIGIN, make_client, wait_run
from test_comfy_scene_runs import IMPACT, SceneComfy, SceneConnector, ready_server  # noqa: F401

from novelai_api.comfy.pose3d_presets import (
    ComfyPose3DPresetCreate,
    Pose3DPresetStore,
    builtin_poses3d,
)
from novelai_api.comfy.pose_renders import PoseRenderStore, normalise_pose_render
from novelai_api.comfy.profiles import ANIMA_3DPOSE_0PX, ANIMA_3DPOSE_OUTLINE, ANIMA_MODELS
from novelai_api.comfy.runs import POSE_FILE
from novelai_api.comfy.scene import (
    ANIMA_3DPOSE_OUTLINE as SCENE_POSE3D_OUTLINE,
)
from novelai_api.comfy.scene import (
    ANIMA_CHECKPOINT,
    ANIMA_QUALITY,
    ANIMA_STYLE_LORA,
    CN_APPLY,
    FIRST_SAMPLER,
    POSE_IMAGE,
    REPAINT_SAMPLER_BASE,
    CharacterPreset,
    ComfyScene,
    ComfyScenePose3D,
    ComfyScenePose3DState,
    SceneError,
    compile_scene,
)
from novelai_api.comfy.servers import ComfyFailure
from novelai_api.comfy.templates import requirements


def synthetic_pose_png(w: int = 832, h: int = 1216, *, mode: str = "RGB",
                       color: tuple[int, ...] = (0, 0, 0)) -> bytes:
    image = Image.new(mode, (w, h), color)
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def anima_single_scene(*, render_id: str | None = None, enabled: bool = True,
                       w: int = 832, h: int = 1216, upscale: bool = False) -> dict:
    return {
        "canvas": {"w": w, "h": h},
        "quality": ANIMA_QUALITY,
        "style": {"lora": ANIMA_STYLE_LORA, "strength": 1.0, "trigger": "aoqistyle"},
        "base_prompt": "1girl, studio lighting",
        "sampler": {
            "checkpoint": ANIMA_CHECKPOINT,
            "steps": 32,
            "cfg": 4.5,
            "name": "er_sde",
            "scheduler": "simple",
        },
        "figures": [{"joints": [None] * 18, "prompt": "standing, looking at viewer"}],
        "repaint": {"mode": "t4" if upscale else "off", "scale": 1.5, "passes": [0.35]},
        "face_detail": {"enabled": False},
        "hand_detail": {"enabled": False},
        "pose3d": {
            "enabled": enabled,
            "model": SCENE_POSE3D_OUTLINE,
            "strength": 1.0,
            "start": 0.0,
            "end": 0.9,
            "render_id": render_id,
            "state": {
                "bones": {"leftUpperArm": [0.0, 0.0, 1.2], "rightUpperArm": [0.0, 0.0, -1.2]},
                "preset_key": "standing_relaxed",
            },
        },
        "seeds": {"mode": "fixed", "value": 42},
        "count": 1,
    }


def test_normalise_pose_render_alpha_composites_on_black_and_validates_bounds() -> None:
    rgba = Image.new("RGBA", (512, 768), (20, 40, 60, 0))
    rgba.putpixel((10, 10), (100, 150, 200, 255))
    buf = io.BytesIO()
    rgba.save(buf, format="PNG")
    png, w, h = normalise_pose_render(buf.getvalue())
    assert (w, h) == (512, 768)
    decoded = Image.open(io.BytesIO(png))
    assert decoded.mode == "RGB"
    assert decoded.getpixel((0, 0)) == (0, 0, 0)
    assert decoded.getpixel((10, 10)) == (100, 150, 200)

    with pytest.raises(ComfyFailure) as bad_mod:
        normalise_pose_render(synthetic_pose_png(510, 512))
    assert bad_mod.value.code == "comfy_pose_render_invalid"

    with pytest.raises(ComfyFailure) as bad_small:
        normalise_pose_render(synthetic_pose_png(128, 256))
    assert bad_small.value.code == "comfy_pose_render_invalid"


def test_pose_render_store_dedup_owner_isolation_and_permissions(tmp_path: Path) -> None:
    store = PoseRenderStore(tmp_path / "renders", free_reserve_bytes=0)
    u1, u2 = str(uuid.uuid4()), str(uuid.uuid4())
    png = synthetic_pose_png(512, 512, color=(5, 10, 15))

    first = store.add(u1, png)
    again = store.add(u1, png)
    assert again.id == first.id
    assert first.sha256 == hashlib.sha256(store.read(u1, first.id) or b"").hexdigest()
    assert store.read(u2, first.id) is None

    # Private 0700 dir / 0600 files
    assert stat.S_IMODE((tmp_path / "renders" / u1).stat().st_mode) == 0o700
    assert stat.S_IMODE((tmp_path / "renders" / u1 / f"{first.id}.png").stat().st_mode) == 0o600


def test_pose3d_presets_builtins_and_user_crud(tmp_path: Path) -> None:
    builtins = builtin_poses3d()
    assert len(builtins) >= 8
    assert all(item.builtin and item.key for item in builtins)

    store = Pose3DPresetStore(tmp_path / "presets3d")
    u1, u2 = str(uuid.uuid4()), str(uuid.uuid4())
    payload = ComfyPose3DPresetCreate(
        name="自定义站姿",
        aspect_w=832,
        aspect_h=1216,
        action="standing",
        state=ComfyScenePose3DState(bones={"leftUpperArm": (0.0, 0.0, 1.15)}),
    )
    created = store.create(u1, payload)
    assert not created.builtin
    assert any(item.id == created.id for item in store.list(u1))
    assert all(item.id != created.id for item in store.list(u2))

    # Duplicate name rejected
    with pytest.raises(ComfyFailure) as dup:
        store.create(u1, payload)
    assert dup.value.code == "comfy_pose3d_name_taken"

    # Built-in read-only
    with pytest.raises(ComfyFailure) as ro:
        store.delete(u1, builtins[0].id)
    assert ro.value.code == "comfy_pose3d_builtin"

    updated = store.update(u1, created.id, payload.model_copy(update={"name": "新名字"}))
    assert updated.name == "新名字"
    store.delete(u1, created.id)
    assert all(item.id != created.id for item in store.list(u1))


def test_compile_anima_scene_with_pose3d_wires_first_pass_only_and_guards() -> None:
    sha = "a" * 64
    scene = ComfyScene.model_validate(anima_single_scene(render_id=str(uuid.uuid4()), upscale=True))
    presets = {
        "c1": CharacterPreset(
            id="c1", name="Hero", lora_name=None, trigger="hero_trig", strength=1.0,
            positive="blue hair", negative="", anima_lora_name="hero_anima.safetensors",
            anima_strength=1.0,
        )
    }
    scene.figures[0].character_preset = "c1"
    compiled = compile_scene(scene, presets, seed=42, pose3d_sha256=sha)

    assert compiled.pose_sha256 == sha
    assert compiled.pose_image_name == f"{sha}.png"
    assert compiled.graph[POSE_IMAGE]["class_type"] == "LoadImage"
    assert compiled.graph[POSE_IMAGE]["inputs"]["image"] == f"{sha}.png"
    apply_node = compiled.graph[CN_APPLY]
    assert apply_node["class_type"] == "AnimaLLLiteApply_sdscripts"
    assert apply_node["inputs"]["lllite_name"] == SCENE_POSE3D_OUTLINE
    assert apply_node["inputs"]["strength"] == 1.0
    assert apply_node["inputs"]["start_percent"] == 0.0
    assert apply_node["inputs"]["end_percent"] == 0.9
    assert apply_node["inputs"]["preserve_wrapper"] is True
    # First sampler gets 3D pose model; upscale sampler stays on unpatched character model
    assert compiled.graph[FIRST_SAMPLER]["inputs"]["model"] == [CN_APPLY, 0]
    assert compiled.graph[str(REPAINT_SAMPLER_BASE)]["inputs"]["model"] != [CN_APPLY, 0]

    classes, models = requirements(compiled.graph)
    assert "AnimaLLLiteApply_sdscripts" in classes
    assert ("controlnet", SCENE_POSE3D_OUTLINE) in models
    assert ANIMA_3DPOSE_OUTLINE in ANIMA_MODELS
    assert ANIMA_3DPOSE_0PX in ANIMA_MODELS

    # Disabled pose3d produces unchanged graph with no 3D pose nodes
    scene_off = ComfyScene.model_validate(anima_single_scene(enabled=False))
    off_compiled = compile_scene(scene_off, {}, seed=42)
    assert POSE_IMAGE not in off_compiled.graph
    assert CN_APPLY not in off_compiled.graph
    assert off_compiled.pose_sha256 is None

    # Guards: missing sha, multi-figure, non-anima, and base image
    with pytest.raises(SceneError) as e_missing:
        compile_scene(scene, presets, seed=42, pose3d_sha256=None)
    assert e_missing.value.code == "comfy_scene_pose3d_unavailable"

    duo = ComfyScene.model_validate(anima_single_scene(render_id=str(uuid.uuid4())))
    duo.figures.append(duo.figures[0].model_copy())
    with pytest.raises(SceneError) as e_multi:
        compile_scene(duo, {}, seed=42, pose3d_sha256=sha)
    assert e_multi.value.code == "comfy_scene_pose3d_single_only"

    sdxl = ComfyScene.model_validate({
        "figures": [{"joints": [None] * 18}],
        "pose3d": ComfyScenePose3D(enabled=True).model_dump(mode="json"),
    })
    with pytest.raises(SceneError) as e_arch:
        compile_scene(sdxl, {}, seed=42, pose3d_sha256=sha)
    assert e_arch.value.code == "comfy_scene_pose3d_anima_only"


class AnimaPose3DComfy(SceneComfy):
    def __init__(self) -> None:
        super().__init__()
        self.models["loras"].append(ANIMA_STYLE_LORA)
        self.models["controlnet"].append(SCENE_POSE3D_OUTLINE)

    def object_info(self, class_type):
        if class_type == "UNETLoader":
            return {class_type: {"input": {"required": {"unet_name": [[ANIMA_CHECKPOINT]]}}}}
        if class_type == "CLIPLoader":
            return {class_type: {"input": {"required": {
                "clip_name": [["qwen_3_06b_base.safetensors"]],
            }}}}
        if class_type == "VAELoader":
            return {class_type: {"input": {"required": {
                "vae_name": [["qwen_image_vae.safetensors"]],
            }}}}
        if class_type == "AnimaLLLiteApply_sdscripts":
            return {class_type: {"input": {"required": {
                "lllite_name": [list(self.models["controlnet"])],
            }}}}
        return super().object_info(class_type)


def test_pose3d_routes_and_end_to_end_scene_run(
    tmp_path: Path, database, private_key,
) -> None:
    comfy = AnimaPose3DComfy()
    connector = SceneConnector(comfy)
    with make_client(database, connector) as client:
        login(client, database, "alice")
        headers = dict(ORIGIN)
        server_id = ready_server(client, database, connector, private_key)

        # 1. Preset routes: built-in list + create/update/delete
        r_list = client.get("/api/comfy/pose3d-presets", headers=headers)
        assert r_list.status_code == 200
        assert len(r_list.json()["items"]) >= 8

        r_create = client.post(
            "/api/comfy/pose3d-presets",
            headers=headers,
            json={
                "name": "测试3D姿势",
                "aspect_w": 832,
                "aspect_h": 1216,
                "action": "standing",
                "state": {"bones": {"head": [0.0, 0.2, 0.0]}},
            },
        )
        assert r_create.status_code == 201
        preset_id = r_create.json()["id"]
        r_del = client.delete(f"/api/comfy/pose3d-presets/{preset_id}", headers=headers)
        assert r_del.status_code == 204

        # 2. Check server BEFORE uploading a render_id still checks 3D node & model
        r_check = client.post(
            f"/api/comfy/servers/{server_id}/check-scene",
            headers=headers,
            json={"scene": anima_single_scene(render_id=None, enabled=True)},
        )
        assert r_check.status_code == 200
        assert r_check.json()["ready"] is True

        # 3. Upload rendered 3D pose PNG
        raw_png = synthetic_pose_png(832, 1216, color=(10, 20, 30))
        r_up = client.post(
            "/api/comfy/pose-renders",
            headers={**headers, "Content-Type": "image/png"},
            content=raw_png,
        )
        assert r_up.status_code == 201
        render = r_up.json()
        assert render["width"] == 832 and render["height"] == 1216
        assert client.get(f"/api/comfy/pose-renders/{render["id"]}/image",
                          headers=headers).status_code == 200

        # 4. Size mismatch rejected
        r_bad = client.post(
            "/api/comfy/scenes/compile",
            headers=headers,
            json={"scene": anima_single_scene(render_id=render["id"], w=1024, h=1024)},
        )
        assert r_bad.status_code == 422
        assert r_bad.json()["code"] == "comfy_scene_pose3d_size"

        # 5. Submit scene run, verify frozen .pose.png & upload to remote ComfyUI
        run_id = str(uuid.uuid4())
        r_run = client.post(
            "/api/comfy/scene-runs",
            headers=headers,
            json={
                "id": run_id,
                "server_id": server_id,
                "name": "3D单人测试",
                "scene": anima_single_scene(render_id=render["id"]),
            },
        )
        assert r_run.status_code == 202
        done = wait_run(client, run_id)
        assert done["status"] == "completed"
        assert any(name == f"{render['sha256']}.png" for name, *_ in comfy.uploads)
        # Frozen copy lives inside run image directory
        frozen = database.path.parent / "comfy-images" / run_id / POSE_FILE
        assert frozen.is_file()
        assert hashlib.sha256(frozen.read_bytes()).hexdigest() == render["sha256"]


def test_character_preset_pose3d_body_persistence(tmp_path: Path, database) -> None:
    from novelai_api.comfy.presets import CharacterPresetStore, ComfyCharacterPresetCreate
    from novelai_api.comfy.scene import ComfyScenePose3DBody

    with database.connect(write=True) as conn:
        conn.execute("INSERT INTO users (id, label, created_at) VALUES ('u1', 'a', 1)")
        conn.execute("INSERT INTO users (id, label, created_at) VALUES ('u2', 'b', 1)")
    store = CharacterPresetStore(database)
    petite = ComfyScenePose3DBody(preset="petite", scale=0.92, head_scale=1.04, bust=-0.008)
    tall = ComfyScenePose3DBody(preset="tall", scale=1.03, head_scale=0.94, bust=0.044)

    created = store.create("u1", ComfyCharacterPresetCreate(name="无序", pose3d_body=petite))
    assert created.pose3d_body == petite
    assert store.get("u1", created.id).pose3d_body == petite
    assert any(item.id == created.id and item.pose3d_body == petite for item in store.list("u1"))
    assert all(item.id != created.id for item in store.list("u2"))

    # Legacy update omitting pose3d_body preserves the bound body
    kept = store.update("u1", created.id, ComfyCharacterPresetCreate(name="无序", positive="blue"))
    assert kept.pose3d_body == petite

    # Explicit update replaces body; explicit None clears it
    updated = store.update("u1", created.id, ComfyCharacterPresetCreate(
        name="无序", pose3d_body=tall,
    ))
    assert updated.pose3d_body == tall

    cleared = store.update("u1", created.id, ComfyCharacterPresetCreate(
        name="无序", pose3d_body=None,
    ))
    assert cleared.pose3d_body is None
    assert store.get("u1", created.id).pose3d_body is None

    # Re-bind then delete removes sidecar entry cleanly
    store.update("u1", created.id, ComfyCharacterPresetCreate(name="无序", pose3d_body=petite))
    store.delete("u1", created.id)
    body_dir = database.path.parent / "comfy-character-bodies"
    assert stat.S_IMODE(body_dir.stat().st_mode) == 0o700
    assert created.id not in (next(body_dir.iterdir()).read_text())


def test_evicted_uploaded_pose3d_falls_back_to_source_run_pose(
    tmp_path: Path, database, private_key,
) -> None:
    comfy = AnimaPose3DComfy()
    connector = SceneConnector(comfy)
    with make_client(database, connector) as client:
        login(client, database, "alice")
        headers = dict(ORIGIN)
        server_id = ready_server(client, database, connector, private_key)

        raw_png = synthetic_pose_png(832, 1216, color=(15, 25, 35))
        render = client.post(
            "/api/comfy/pose-renders",
            headers={**headers, "Content-Type": "image/png"},
            content=raw_png,
        ).json()

        first_scene = anima_single_scene(render_id=render["id"])
        first_scene["pose3d"]["state"]["source"] = "upload"
        run1 = str(uuid.uuid4())
        assert client.post(
            "/api/comfy/scene-runs",
            headers=headers,
            json={"id": run1, "server_id": server_id, "scene": first_scene},
        ).status_code == 202
        assert wait_run(client, run1)["status"] == "completed"

        # Evict temporary pose render cache completely
        renders_dir = database.path.parent / "comfy-pose-renders"
        for child in renders_dir.rglob("*"):
            if child.is_file():
                child.unlink()
        assert client.get(f"/api/comfy/pose-renders/{render['id']}/image",
                          headers=headers).status_code == 404

        # Owner can still preview frozen run pose image
        r_pose = client.get(f"/api/comfy/runs/{run1}/pose-image", headers=headers)
        assert r_pose.status_code == 200
        assert hashlib.sha256(r_pose.content).hexdigest() == render["sha256"]

        # Re-submitting with source_run_id succeeds even with evicted render_id
        second_scene = anima_single_scene(render_id=render["id"])
        second_scene["pose3d"]["state"]["source"] = "upload"
        second_scene["pose3d"]["source_run_id"] = run1
        run2 = str(uuid.uuid4())
        r_run2 = client.post(
            "/api/comfy/scene-runs",
            headers=headers,
            json={"id": run2, "server_id": server_id, "scene": second_scene},
        )
        assert r_run2.status_code == 202
        assert wait_run(client, run2)["status"] == "completed"
        frozen2 = database.path.parent / "comfy-images" / run2 / POSE_FILE
        assert hashlib.sha256(frozen2.read_bytes()).hexdigest() == render["sha256"]


def test_admin_backup_sidecars_archives_only_regular_json_privately(
    tmp_path: Path, monkeypatch, capsys,
) -> None:
    import json
    import os
    import stat
    import sys
    import tarfile

    from novelai_api import admin
    from novelai_api.comfy.pose3d_presets import POSE3D_PRESET_DIRECTORY
    from novelai_api.comfy.presets import CHARACTER_BODY_DIRECTORY

    state = tmp_path / "state"
    bodies = state / CHARACTER_BODY_DIRECTORY
    presets = state / POSE3D_PRESET_DIRECTORY
    bodies.mkdir(parents=True)
    presets.mkdir(parents=True)
    (bodies / "abc.json").write_text('{"synthetic": true}', encoding="utf-8")
    (presets / "u1.json").write_text('[]', encoding="utf-8")
    outside = tmp_path / "outside.json"
    outside.write_text('{"secret": "never"}', encoding="utf-8")
    (bodies / "link.json").symlink_to(outside)
    (state / "comfy-pose-renders").mkdir()
    (state / "comfy-pose-renders" / "skip.json").write_text('{}', encoding="utf-8")

    out = tmp_path / "sidecars.tar.gz"
    monkeypatch.setattr(
        sys, "argv", ["novelai-admin", "backup-sidecars", str(out), "--state-dir", str(state)],
    )
    admin.main()
    printed = capsys.readouterr().out
    assert "synthetic" not in printed
    assert json.loads(printed)["files"] == 2
    if os.name == "posix":
        assert stat.S_IMODE(out.stat().st_mode) == 0o600
    with tarfile.open(out, "r:gz") as archive:
        assert sorted(archive.getnames()) == [
            f"{CHARACTER_BODY_DIRECTORY}/abc.json",
            f"{POSE3D_PRESET_DIRECTORY}/u1.json",
        ]
    with pytest.raises(FileExistsError):
        admin.main()
