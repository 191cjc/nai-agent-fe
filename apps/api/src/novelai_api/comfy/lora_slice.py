"""Offline block/module slicing for Anima DiT LoRA safetensors without torch/numpy.

Recipes verified in the 2026-12-10 GPT-style stripping experiments:
- ``combobody`` (best): drop blocks >= 18; scale ``cross_attn`` ``lora_up.weight`` by 0.3 on 0-17.
- ``nostyleleak`` (runner-up): scale every ``cross_attn`` ``lora_up.weight`` by 0.2.

Scaling ``lora_up.weight`` by factor ``w`` with ``alpha`` unchanged is mathematically
equivalent to per-layer LoRA weight ``w``, keeping full compatibility with stock
``LoraLoaderModelOnly``.
"""

from __future__ import annotations

import json
import os
import re
import struct
import uuid
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Literal

SliceRecipe = Literal["combobody", "nostyleleak"]
RECIPES: tuple[SliceRecipe, ...] = ("combobody", "nostyleleak")
_BLK_RE = re.compile(r"blocks_(\d+)_(self_attn|cross_attn|mlp)")
_MAX_HEADER = 64 * 1024 * 1024


class LoraSliceError(ValueError):
    """Static, content-free failure during offline safetensors slicing."""


@dataclass(frozen=True)
class SliceStats:
    recipe: SliceRecipe
    kept: int
    scaled: int
    dropped: int
    output_bytes: int


def weight_for(recipe: SliceRecipe, block: int, module: str) -> float:
    if recipe == "combobody":
        if block >= 18:
            return 0.0
        return 0.3 if module == "cross_attn" else 1.0
    if recipe == "nostyleleak":
        return 0.2 if module == "cross_attn" else 1.0
    raise LoraSliceError(f"Unknown slice recipe: {recipe}")


@cache
def _bf16_lut(factor: float) -> tuple[bytes, ...]:
    """65536-entry lookup table mapping little-endian BF16 u16 -> scaled BF16 bytes."""
    pack_i = struct.Struct("<I").pack
    unpack_f = struct.Struct("<f").unpack
    pack_f = struct.Struct("<f").pack
    table: list[bytes] = []
    for raw in range(65536):
        value = unpack_f(pack_i(raw << 16))[0]
        scaled = value * factor
        bits = struct.unpack("<I", pack_f(scaled))[0]
        # Round-to-nearest-even from FP32 to BF16 (keep NaN/Inf untouched).
        if (bits & 0x7F800000) == 0x7F800000:
            bf16 = bits >> 16
        else:
            rounding = 0x7FFF + ((bits >> 16) & 1)
            bf16 = (bits + rounding) >> 16
        table.append(struct.pack("<H", bf16 & 0xFFFF))
    return tuple(table)


@cache
def _f16_lut(factor: float) -> tuple[bytes, ...]:
    """65536-entry lookup table mapping little-endian FP16 u16 -> scaled FP16 bytes."""
    pack_h = struct.Struct("<H").pack
    unpack_e = struct.Struct("<e").unpack
    pack_e = struct.Struct("<e").pack
    table: list[bytes] = []
    for raw in range(65536):
        value = unpack_e(pack_h(raw))[0]
        try:
            out = pack_e(value * factor)
        except OverflowError:
            out = pack_e(float("inf") if value * factor > 0 else float("-inf"))
        table.append(out)
    return tuple(table)


def _scale_bytes(raw: bytes, dtype: str, factor: float) -> bytes:
    if dtype == "BF16":
        lut = _bf16_lut(factor)
        count = len(raw) // 2
        return b"".join(lut[v] for v in struct.unpack(f"<{count}H", raw))
    if dtype == "F16":
        lut = _f16_lut(factor)
        count = len(raw) // 2
        return b"".join(lut[v] for v in struct.unpack(f"<{count}H", raw))
    if dtype == "F32":
        count = len(raw) // 4
        return struct.pack(f"<{count}f", *(v * factor for v in struct.unpack(f"<{count}f", raw)))
    raise LoraSliceError(f"Unsupported safetensors dtype for scaling: {dtype}")


def slice_safetensors(source: Path, destination: Path, recipe: SliceRecipe) -> SliceStats:
    """Slice ``source`` according to ``recipe`` and write atomically to ``destination``."""
    if recipe not in RECIPES:
        raise LoraSliceError(f"Unsupported recipe: {recipe}")
    with source.open("rb") as fh:
        head_len_raw = fh.read(8)
        if len(head_len_raw) != 8:
            raise LoraSliceError("Invalid safetensors file (missing header length)")
        header_len = struct.unpack("<Q", head_len_raw)[0]
        if header_len == 0 or header_len > _MAX_HEADER:
            raise LoraSliceError("Invalid safetensors header length")
        header = json.loads(fh.read(header_len).decode("utf-8"))
        data_offset = 8 + header_len
        if not isinstance(header, dict):
            raise LoraSliceError("Invalid safetensors header")

        out_header: dict[str, object] = {}
        metadata = header.get("__metadata__")
        if isinstance(metadata, dict):
            out_meta = {str(k): str(v) for k, v in metadata.items()}
            out_meta["nai_slice_recipe"] = recipe
            out_header["__metadata__"] = out_meta
        else:
            out_header["__metadata__"] = {"nai_slice_recipe": recipe}

        kept = scaled = dropped = 0
        chunks: list[bytes] = []
        cursor = 0
        for key, entry in header.items():
            if key == "__metadata__":
                continue
            if not isinstance(entry, dict) or "data_offsets" not in entry or "dtype" not in entry:
                raise LoraSliceError(f"Malformed tensor header entry: {key}")
            start, end = entry["data_offsets"]
            match = _BLK_RE.search(key)
            factor = 1.0
            if match is not None:
                factor = weight_for(recipe, int(match.group(1)), match.group(2))
            if factor == 0.0:
                dropped += 1
                continue
            fh.seek(data_offset + start)
            raw = fh.read(end - start)
            if len(raw) != end - start:
                raise LoraSliceError(f"Truncated tensor payload: {key}")
            if factor != 1.0 and key.endswith(".lora_up.weight"):
                raw = _scale_bytes(raw, str(entry["dtype"]), factor)
                scaled += 1
            else:
                kept += 1
            out_header[key] = {
                "dtype": entry["dtype"],
                "shape": entry["shape"],
                "data_offsets": [cursor, cursor + len(raw)],
            }
            chunks.append(raw)
            cursor += len(raw)

    header_bytes = json.dumps(out_header, separators=(",", ":")).encode("utf-8")
    pad = (-len(header_bytes)) % 8
    if pad:
        header_bytes += b" " * pad
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.parent / f".slice-{uuid.uuid4()}.tmp"
    try:
        with tmp.open("wb") as out:
            out.write(struct.pack("<Q", len(header_bytes)))
            out.write(header_bytes)
            for chunk in chunks:
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, destination)
    finally:
        tmp.unlink(missing_ok=True)
    return SliceStats(recipe=recipe, kept=kept, scaled=scaled, dropped=dropped,
                      output_bytes=destination.stat().st_size)
