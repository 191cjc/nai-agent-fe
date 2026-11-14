"""Bounded immutable recipe versions retained once per dataset run."""

import json
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .recipe_engine import DatasetRecipe

CANONICAL_UUID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
SnapshotId = Annotated[str, Field(pattern=CANONICAL_UUID)]
MAX_RECIPE_SNAPSHOTS = 16
MAX_RECIPE_CHARACTERS = 1_048_576
MAX_SNAPSHOT_BYTES = 4 * 1024 * 1024


def snapshot_json(value: object) -> str:
    """One canonical budget/identity representation; never log private contents."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class DatasetRecipeSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: SnapshotId
    recipe_id: SnapshotId
    name: str = Field(min_length=1, max_length=100)
    recipe: DatasetRecipe

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Recipe snapshot name cannot be blank")
        return value

    @model_validator(mode="after")
    def bounded_recipe(self) -> Self:
        if len(snapshot_json(self.recipe.model_dump(mode="json"))) > MAX_RECIPE_CHARACTERS:
            raise ValueError("Recipe snapshot exceeds the recipe size limit")
        return self


def frozen_snapshots(snapshots: list[DatasetRecipeSnapshot]) -> list[dict]:
    """Canonical list order makes retries independent of draft traversal order."""
    result = [item.model_dump(mode="json") for item in sorted(snapshots, key=lambda item: item.id)]
    if len(snapshot_json(result).encode("utf-8")) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Recipe snapshots exceed the combined size limit")
    return result
