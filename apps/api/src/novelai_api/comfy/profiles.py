"""Environment profiles: what a rented host needs (ComfyUI, custom nodes, models, mirrors)."""

from __future__ import annotations

import re
import time
import uuid
from typing import Literal
from urllib.parse import quote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..db import Database
from .servers import ComfyFailure

COMFY_REPO = "https://github.com/Comfy-Org/ComfyUI.git"
DEFAULT_TORCH_INDEX = "https://download.pytorch.org/whl/cu128"
DEFAULT_HF_ENDPOINT = "https://hf-mirror.com"
MODEL_FOLDERS = (
    "checkpoints", "loras", "vae", "embeddings", "upscale_models", "controlnet", "clip",
    "clip_vision", "unet", "diffusion_models", "text_encoders", "model_patches",
    "ultralytics/bbox",
)
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,199}$")
_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")
_HF_SOURCE = re.compile(
    r"^hf:(?P<repo>[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95})"
    r"/(?P<path>[A-Za-z0-9][A-Za-z0-9._/+-]{0,299})$"
)
_NAME = re.compile(r"^[^\x00-\x1f\x7f]{1,80}$")


def https_url(value: str, *, prefix: bool = False) -> str:
    value = value.strip()
    parts = urlsplit(value)
    if (
        parts.scheme != "https" or not parts.hostname or parts.username or parts.password
        or len(value) > 1000 or any(ord(char) <= 32 or ord(char) == 127 for char in value)
        or parts.fragment
    ):
        raise ValueError("Must be an https URL without credentials")
    if prefix and not value.endswith("/"):
        raise ValueError("Proxy prefix must end with /")
    return value


def _optional_url(value: str | None, *, prefix: bool = False) -> str | None:
    if value is None or not value.strip():
        return None
    return https_url(value, prefix=prefix)


class ComfyCustomNode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=200)
    git_url: str = Field(max_length=1000)
    ref: str | None = Field(None, max_length=100)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not _SAFE_NAME.match(value) or value.endswith(".partial"):
            raise ValueError("Node directory name must be a plain file name")
        return value

    @field_validator("git_url")
    @classmethod
    def _url(cls, value: str) -> str:
        return https_url(value)

    @field_validator("ref")
    @classmethod
    def _ref(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        if not _REF.match(value) or ".." in value:
            raise ValueError("Ref must be a branch or tag name")
        return value


class ComfyModelFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    folder: Literal[MODEL_FOLDERS]  # type: ignore[valid-type]
    file_name: str = Field(max_length=200)
    source: str = Field(max_length=1000, description="hf:<owner>/<repo>/<path> or https URL")
    sha256: str | None = Field(None, max_length=64)
    size: int | None = Field(None, ge=1, le=200 * 1024**3)

    @field_validator("file_name")
    @classmethod
    def _file(cls, value: str) -> str:
        if not _SAFE_NAME.match(value) or value.endswith(".part"):
            raise ValueError("Model file name must be a plain file name")
        return value

    @field_validator("source")
    @classmethod
    def _source(cls, value: str) -> str:
        value = value.strip()
        if value.startswith("hf:"):
            if not _HF_SOURCE.match(value) or ".." in value:
                raise ValueError("HuggingFace source must be hf:<owner>/<repo>/<path>")
            return value
        return https_url(value)

    @field_validator("sha256")
    @classmethod
    def _sha(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("sha256 must be 64 hex characters")
        return value


class ComfyProfileDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    comfyui_ref: str | None = Field(None, max_length=100)
    # None = the host's own pip config; rental images usually ship a nearby mirror.
    pip_index_url: str | None = Field(None, max_length=1000)
    torch_index_url: str = Field(DEFAULT_TORCH_INDEX, max_length=1000)
    github_proxy: str | None = Field(None, max_length=1000)
    hf_endpoint: str = Field(DEFAULT_HF_ENDPOINT, max_length=1000)
    custom_nodes: list[ComfyCustomNode] = Field(default_factory=list, max_length=50)
    models: list[ComfyModelFile] = Field(default_factory=list, max_length=100)
    # SHA-256 ids of project LoRA library entries uploaded during provisioning.
    library_loras: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("comfyui_ref")
    @classmethod
    def _ref(cls, value: str | None) -> str | None:
        return ComfyCustomNode._ref(value)

    @field_validator("pip_index_url")
    @classmethod
    def _pip(cls, value: str | None) -> str | None:
        return _optional_url(value)

    @field_validator("torch_index_url", "hf_endpoint")
    @classmethod
    def _required_url(cls, value: str) -> str:
        return https_url(value).rstrip("/")

    @field_validator("github_proxy")
    @classmethod
    def _proxy(cls, value: str | None) -> str | None:
        return _optional_url(value, prefix=True)

    @field_validator("library_loras")
    @classmethod
    def _library(cls, value: list[str]) -> list[str]:
        value = [item.strip().lower() for item in value]
        if any(not re.fullmatch(r"[0-9a-f]{64}", item) for item in value) \
                or len(set(value)) != len(value):
            raise ValueError("Library LoRAs must be unique SHA-256 ids")
        return value

    @model_validator(mode="after")
    def _unique(self) -> ComfyProfileDefinition:
        nodes = [node.name for node in self.custom_nodes]
        models = [(model.folder, model.file_name) for model in self.models]
        if len(set(nodes)) != len(nodes) or len(set(models)) != len(models):
            raise ValueError("Custom node names and model files must be unique")
        return self

    def github(self, url: str) -> str:
        if self.github_proxy and url.startswith("https://github.com/"):
            return self.github_proxy + url
        return url

    def node_archive(self, node: ComfyCustomNode) -> str | None:
        """Source tarball for a GitHub node at its ref (or default branch)."""
        match = re.fullmatch(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?",
                             node.git_url)
        if match is None:
            return None
        archive = f"https://codeload.github.com/{match[1]}/{match[2]}/tar.gz/{node.ref or 'HEAD'}"
        return (self.github_proxy + archive) if self.github_proxy else archive

    def model_url(self, model: ComfyModelFile) -> str:
        match = _HF_SOURCE.match(model.source)
        if match is None:
            return model.source
        return f"{self.hf_endpoint}/{match['repo']}/resolve/main/{quote(match['path'])}"


class ComfyProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=200)
    definition: ComfyProfileDefinition

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not _NAME.match(value):
            raise ValueError("Name must be 1-80 printable characters")
        return value


class ComfyProfileView(ComfyProfileCreate):
    id: str
    created_at: int
    updated_at: int


class ComfyProfileList(BaseModel):
    items: list[ComfyProfileView]


class ComfyProfilePreset(BaseModel):
    key: str
    name: str
    description: str
    definition: ComfyProfileDefinition


class ComfyPresetList(BaseModel):
    items: list[ComfyProfilePreset]


NOOBAI_EPS = ComfyModelFile(
    folder="checkpoints", file_name="NoobAI-XL-v1.1.safetensors",
    source="hf:Laxhar/noobai-XL-1.1/NoobAI-XL-v1.1.safetensors",
    sha256="6681e8e4b134c81f16533acedb0d406d7e5e366e1624b4105178c64d00b05d51",
    size=7105349958,
)
NOOBAI_VPRED = ComfyModelFile(
    folder="checkpoints", file_name="NoobAI-XL-Vpred-v1.0.safetensors",
    source="hf:Laxhar/noobai-XL-Vpred-1.0/NoobAI-XL-Vpred-v1.0.safetensors",
    sha256="ea349eeae87ca8d25ba902c93810f7ca83e5c82f920edf12f273af004ae02819",
    size=7105350110,
)
NOOB_OPENPOSE = ComfyModelFile(
    folder="controlnet", file_name="noob_openpose_pre.safetensors",
    source="https://hf-mirror.com/Laxhar/noob_openpose/resolve/"
           "bacf43af0132cd5ab9a74cbc95690b38a5c47b53/openpose_pre.safetensors",
    sha256="918cfc4d7def165ea7a06bee10841fe525332515f8a0486c5cb2a171ec40b873",
    size=2502140008,
)
NOOB_DEPTH = ComfyModelFile(
    folder="controlnet", file_name="noob_depth_midas_v1_1.fp16.safetensors",
    source="https://hf-mirror.com/Eugeoter/noob-sdxl-controlnet-depth_midas-v1-1/resolve/"
           "c1ad4b8ad17249210797bc2095c16ac29dcdb48f/diffusion_pytorch_model.fp16.safetensors",
    sha256="678b94ef3260744a1e9e50932ef8895e7f7fabf25eec7fd5cc96298f7220fe50",
    size=2502139136,
)
# Structure lock of NovelAI-base repaints (Canny lines; trained on NoobAI eps 1.0).
NOOB_CANNY = ComfyModelFile(
    folder="controlnet", file_name="noob_sdxl_controlnet_canny.fp16.safetensors",
    source="https://hf-mirror.com/Eugeoter/noob-sdxl-controlnet-canny/resolve/"
           "3c1b6e45cbd0df09368599c1d205be459a67c552/"
           "noob_sdxl_controlnet_canny.fp16.safetensors",
    sha256="e37bcdb2f4a6d1782daf6a943a326bee6e6d3027c34f6016460a2c937ba9fba0",
    size=2502139104,
)
PPM_NODE = ComfyCustomNode(
    name="ComfyUI-ppm", git_url="https://github.com/pamparamm/ComfyUI-ppm",
    ref="4826dfddfb75f8fe431a3627f407e9421418bcaf",
)
IMPACT_NODE = ComfyCustomNode(
    name="ComfyUI-Impact-Pack", git_url="https://github.com/ltdrdata/ComfyUI-Impact-Pack",
)
# UltralyticsDetectorProvider (face detailer) lives in the Subpack; needs ultralytics.
IMPACT_SUBPACK_NODE = ComfyCustomNode(
    name="ComfyUI-Impact-Subpack", git_url="https://github.com/ltdrdata/ComfyUI-Impact-Subpack",
)
FACE_YOLO = ComfyModelFile(
    folder="ultralytics/bbox", file_name="face_yolov8m.pt",
    source="hf:Bingsu/adetailer/face_yolov8m.pt",
    sha256="717923c19b3f4bbf5250b728f1fa6b2cb72a33aed1d236ea9caf0e21ad943e5f",
    size=52026019,
)
HAND_YOLO = ComfyModelFile(
    folder="ultralytics/bbox", file_name="hand_yolov8s.pt",
    source="https://hf-mirror.com/Bingsu/adetailer/resolve/"
           "53cc19de382014514d9d4038601d261a7faa9b7b/hand_yolov8s.pt",
    sha256="70b540063fbc385736d8258970744a4afbc4cbf7932134bae3b24cdadeadec06",
    size=22507643,
)
# Upscale pass of NovelAI-base repaints (CC BY-NC-SA 4.0; the site is non-commercial).
ANIME_SHARP = ComfyModelFile(
    folder="upscale_models", file_name="4x-AnimeSharp.safetensors",
    source="https://hf-mirror.com/Kim2091/AnimeSharp/resolve/"
           "7696d95ced82b0c1f2a41f6ac73336133f0a90e1/4x-AnimeSharp.safetensors",
    sha256="7fc60054d291579acac4fb537efd91c80611cbd281ef8b90f434048cc1313b39",
    size=33467822,
)
ANIMA_UNET = ComfyModelFile(
    folder="diffusion_models", file_name="anima-base-v1.0.safetensors",
    source="hf:circlestone-labs/Anima/split_files/diffusion_models/anima-base-v1.0.safetensors",
    size=4182218328,
)
ANIMA_CLIP = ComfyModelFile(
    folder="text_encoders", file_name="qwen_3_06b_base.safetensors",
    source="hf:circlestone-labs/Anima/split_files/text_encoders/qwen_3_06b_base.safetensors",
    size=1192135096,
)
ANIMA_VAE = ComfyModelFile(
    folder="vae", file_name="qwen_image_vae.safetensors",
    source="hf:circlestone-labs/Anima/split_files/vae/qwen_image_vae.safetensors",
    size=253806246,
)
ANIMA_LLLITE_ANY = ComfyModelFile(
    folder="model_patches", file_name="anima-lllite-any-test-like-v2.safetensors",
    source="hf:Comfy-Org/Anima-LLLite/model_patches/anima-lllite-any-test-like-v2.safetensors",
)
ANIMA_LLLITE_INPAINT = ComfyModelFile(
    folder="model_patches", file_name="anima-lllite-inpainting-v2.safetensors",
    source="hf:Comfy-Org/Anima-LLLite/model_patches/anima-lllite-inpainting-v2.safetensors",
)
ANIMA_3DPOSE_OUTLINE = ComfyModelFile(
    folder="controlnet", file_name="anima_3dpose_outline_7000.safetensors",
    source="hf:toyxyz/Anima_ControlNet-LLLite/anima_3dpose_outline_7000.safetensors",
    sha256="8e2c90505c4363f74ea2deef427dd3b3f8e91ec41c40ab1955f18040fc15b708",
    size=51133584,
)
ANIMA_3DPOSE_0PX = ComfyModelFile(
    folder="controlnet", file_name="anima_3dpose_6200.safetensors",
    source="hf:toyxyz/Anima_ControlNet-LLLite/anima_3dpose_6200.safetensors",
    sha256="97542346a658d23ca65368b568aa9aaf2486ccda8942612983aaffdc986cd495",
    size=51133576,
)
ANIMA_LLLITE_NODE = ComfyCustomNode(
    name="ComfyUI-Anima-LLLite",
    git_url="https://github.com/kohya-ss/ComfyUI-Anima-LLLite",
)
ANIMA_MODELS = [
    ANIMA_UNET, ANIMA_CLIP, ANIMA_VAE, ANIMA_LLLITE_ANY, ANIMA_LLLITE_INPAINT,
    ANIMA_3DPOSE_OUTLINE, ANIMA_3DPOSE_0PX,
    FACE_YOLO, HAND_YOLO, ANIME_SHARP,
]
ANIMA_NODES = [IMPACT_NODE, IMPACT_SUBPACK_NODE, ANIMA_LLLITE_NODE]
ANIMA_IMAGE = ComfyProfileDefinition(
    hf_endpoint="https://huggingface.co",
    models=ANIMA_MODELS,
    custom_nodes=ANIMA_NODES,
)
ANIMA_CN_IMAGE = ComfyProfileDefinition(
    hf_endpoint=DEFAULT_HF_ENDPOINT,
    models=ANIMA_MODELS,
    custom_nodes=ANIMA_NODES,
)
CUSTOM_IMAGE_DIR = "/root/comfyui-nai"
# The operator's rental image (ComfyUI under /root/comfyui-nai): every step only
# verifies what is already there and fills in anything missing.
CUSTOM_IMAGE = ComfyProfileDefinition(models=[NOOBAI_EPS, NOOB_OPENPOSE, NOOB_CANNY,
                                              FACE_YOLO, HAND_YOLO, ANIME_SHARP],
                                      custom_nodes=[PPM_NODE, IMPACT_NODE,
                                                    IMPACT_SUBPACK_NODE])
PRESETS = (
    ComfyProfilePreset(
        key="anima-colab", name="Anima v1.0（主力 / Colab 直连）",
        description=(
            "主力方案：Anima v1.0 底模 + Qwen3 文本编码器 + Qwen VAE + LLLite 轻线稿/局部重绘补丁 +"
            " Impact Pack/Subpack + 4x-AnimeSharp（直连 huggingface.co，适合 Colab / 海外卡）"
        ),
        definition=ANIMA_IMAGE,
    ),
    ComfyProfilePreset(
        key="anima-mirror", name="Anima v1.0（国内镜像）",
        description=(
            "同 Anima v1.0 主力配置，模型默认走 hf-mirror.com，适合国内租赁卡"
        ),
        definition=ANIMA_CN_IMAGE,
    ),
    ComfyProfilePreset(
        key="noobai-eps-1.1", name="NoobAI-XL eps v1.1",
        description="默认：与已训练 LoRA 相同的底模（约 7.1 GB，远端从 hf-mirror 下载）",
        definition=ComfyProfileDefinition(models=[NOOBAI_EPS]),
    ),
    ComfyProfilePreset(
        key="noobai-eps-vpred", name="NoobAI-XL eps v1.1 + V-pred 1.0",
        description=(
            "同时准备 V-pred 1.0（再多约 7.1 GB；工作流需 ModelSamplingDiscrete v_prediction）"
        ),
        definition=ComfyProfileDefinition(models=[NOOBAI_EPS, NOOBAI_VPRED]),
    ),
    ComfyProfilePreset(
        key="noobai-multi", name="NoobAI-XL eps v1.1 多人构图",
        description=(
            "eps v1.1 + Attention Couple（ComfyUI-ppm，固定版本）+ NoobAI openpose/depth "
            "ControlNet（各约 2.5 GB）"
        ),
        definition=ComfyProfileDefinition(models=[NOOBAI_EPS, NOOB_OPENPOSE, NOOB_DEPTH],
                                          custom_nodes=[PPM_NODE]),
    ),
    ComfyProfilePreset(
        key="custom-image", name="自定义镜像（场景编辑器）",
        description=(
            "一键连接使用：校验 /root/comfyui-nai 中的 NoobAI v1.1、openpose 与线稿 ControlNet、"
            "人脸与手部检测模型、4x-AnimeSharp 放大模型、ComfyUI-ppm 与 Impact Pack/Subpack，"
            "缺什么补什么，并上传角色预设引用的 LoRA"
        ),
        definition=CUSTOM_IMAGE,
    ),
)


class ProfileStore:
    def __init__(self, database: Database):
        self._database = database

    @staticmethod
    def _view(row) -> ComfyProfileView:
        return ComfyProfileView(
            id=row["id"], name=row["name"],
            definition=ComfyProfileDefinition.model_validate_json(row["definition_json"]),
            created_at=row["created_at"], updated_at=row["updated_at"],
        )

    def _row(self, connection, user_id: str, profile_id: str):
        row = connection.execute(
            "SELECT * FROM comfy_profiles WHERE id = ? AND user_id = ?", (profile_id, user_id),
        ).fetchone()
        if row is None:
            raise ComfyFailure(404, "comfy_profile_not_found", "Profile not found")
        return row

    def list(self, user_id: str) -> list[ComfyProfileView]:
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM comfy_profiles WHERE user_id = ? ORDER BY created_at, id",
                (user_id,),
            ).fetchall()
        return [self._view(row) for row in rows]

    def get(self, user_id: str, profile_id: str) -> ComfyProfileView:
        with self._database.connect() as connection:
            return self._view(self._row(connection, user_id, profile_id))

    def _name_taken(self, connection, user_id: str, name: str, exclude: str = "") -> None:
        if connection.execute(
            "SELECT 1 FROM comfy_profiles WHERE user_id = ? AND name = ? AND id != ?",
            (user_id, name, exclude),
        ).fetchone():
            raise ComfyFailure(409, "comfy_profile_name_taken", "Profile name already used")

    def create(self, user_id: str, payload: ComfyProfileCreate) -> ComfyProfileView:
        now = int(time.time())
        profile_id = str(uuid.uuid4())
        with self._database.connect(write=True) as connection:
            self._name_taken(connection, user_id, payload.name)
            connection.execute(
                "INSERT INTO comfy_profiles (id, user_id, name, definition_json, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (profile_id, user_id, payload.name, payload.definition.model_dump_json(),
                 now, now),
            )
            return self._view(self._row(connection, user_id, profile_id))

    def update(self, user_id: str, profile_id: str,
               payload: ComfyProfileCreate) -> ComfyProfileView:
        with self._database.connect(write=True) as connection:
            self._row(connection, user_id, profile_id)
            self._name_taken(connection, user_id, payload.name, profile_id)
            connection.execute(
                "UPDATE comfy_profiles SET name = ?, definition_json = ?, updated_at = ? "
                "WHERE id = ? AND user_id = ?",
                (payload.name, payload.definition.model_dump_json(), int(time.time()),
                 profile_id, user_id),
            )
            return self._view(self._row(connection, user_id, profile_id))

    def delete(self, user_id: str, profile_id: str) -> None:
        with self._database.connect(write=True) as connection:
            self._row(connection, user_id, profile_id)
            connection.execute(
                "DELETE FROM comfy_profiles WHERE id = ? AND user_id = ?", (profile_id, user_id),
            )
