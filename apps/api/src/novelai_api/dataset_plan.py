"""Dataset runs: one frozen prompt, derived seed and optional style/reference per ordinal."""

import json
import secrets
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator

from .dataset_recipe_snapshots import (
    MAX_RECIPE_SNAPSHOTS,
    DatasetRecipeSnapshot,
    frozen_snapshots,
)
from .generations import (
    DatasetItem,
    ExperimentContext,
    ExperimentName,
    GenerationRequest,
    ReferenceImageUse,
    ReferenceUse,
    StudioRandomItem,
)
from .prompt_comments import compile_prompt_comments, prompt_lines
from .recipe_engine import MAX_ITEMS, resolve_style

MAX_SEED = 4294967295
# Validation-only stand-in so model/mode rules run before owner references are resolved.
_PLACEHOLDER_IMAGE = ReferenceImageUse(id="00000000-0000-0000-0000-000000000000", sha256="0" * 64)


def random_item_seeds(count: int) -> list[int]:
    """One independent random provider seed per item (1..MAX_SEED)."""
    return [secrets.randbelow(MAX_SEED) + 1 for _ in range(count)]

def item_seed(base: int, ordinal: int) -> int:
    """Vary seeds per item for training diversity while staying reproducible."""
    return (base - 1 + ordinal - 1) % MAX_SEED + 1


def has_comment_line(text: str) -> bool:
    return any(hidden for _start, _end, hidden in prompt_lines(text))


class CharacterRequest(BaseModel):
    traits: str = Field(min_length=1, max_length=1000)
    mode: Literal["vibe", "img2img", "gpt", "precise", "gemini"]
    reference_ids: list[UUID] = Field(min_length=1, max_length=4)
    strength: float | None = Field(default=None, ge=0.01, le=0.99, allow_inf_nan=False)
    noise: float | None = Field(default=None, ge=0, le=0.99, allow_inf_nan=False)
    # Vibe only: encode_vibe identity strength (upstream default 1.0 when absent).
    information_extracted: float | None = Field(
        default=None, ge=0.01, le=1.0, allow_inf_nan=False,
    )
    # Vibe only: generation-time vibe influence (upstream default 1.0 when absent).
    reference_strength: float | None = Field(
        default=None, ge=0.01, le=1.0, allow_inf_nan=False,
    )
    gpt_quality: Literal["low", "medium", "high"] | None = None
    # Precise Reference only; absent values take NovelAI's defaults (character, 1, 1).
    precise_type: Literal["character", "style", "character&style"] | None = None
    precise_strength: float | None = Field(default=None, ge=0.01, le=1.0, allow_inf_nan=False)
    precise_fidelity: float | None = Field(default=None, ge=0, le=1.0, allow_inf_nan=False)
    # GPT/Gemini only: identity tags the instruction must stress, and tags it must not draw.
    key_traits: str | None = Field(default=None, min_length=1, max_length=300)
    avoid_traits: str | None = Field(default=None, min_length=1, max_length=500)

    @field_validator("traits")
    @classmethod
    def nonblank_traits(cls, value: str) -> str:
        if not value.strip() or has_comment_line(value):
            raise ValueError("Character traits must be visible, non-blank tags")
        return value

    @field_validator("key_traits", "avoid_traits")
    @classmethod
    def visible_tags(cls, value: str | None) -> str | None:
        if value is not None and (not value.strip() or has_comment_line(value)):
            raise ValueError("Key and avoided traits must be visible, non-blank tags")
        return value

    @model_validator(mode="after")
    def valid_mode(self) -> Self:
        if len(set(self.reference_ids)) != len(self.reference_ids):
            raise ValueError("Duplicate reference image")
        if self.mode == "img2img" and (self.strength is None or self.noise is None):
            raise ValueError("Image-to-image requires strength and noise")
        external = self.mode in ("gpt", "gemini")
        if (self.mode == "vibe" or external) and (
            self.strength is not None or self.noise is not None
        ):
            raise ValueError("Only image-to-image has strength and noise")
        if external and (
            self.information_extracted is not None or self.reference_strength is not None
        ):
            raise ValueError("GPT and Gemini image modes have no vibe settings")
        if self.mode != "gpt" and self.gpt_quality is not None:
            raise ValueError("Only GPT image mode has gpt_quality")
        if self.mode in ("img2img", "precise") and (
            self.information_extracted is not None or self.reference_strength is not None
        ):
            raise ValueError("Only vibe transfer has information_extracted or reference_strength")
        if self.mode == "precise" and (self.strength is not None or self.noise is not None):
            raise ValueError("Only image-to-image has strength and noise")
        if self.mode != "precise" and any(value is not None for value in (
            self.precise_type, self.precise_strength, self.precise_fidelity,
        )):
            raise ValueError("Only Precise Reference has precise settings")
        if not external and (self.key_traits is not None or self.avoid_traits is not None):
            raise ValueError("Only GPT or Gemini image mode has key or avoided traits")
        return self


class CharacterPlan(BaseModel):
    """Frozen character block: reference ids are pinned to their digests at creation."""

    traits: str
    mode: Literal["vibe", "img2img", "gpt", "precise", "gemini"]
    references: list[ReferenceImageUse] = Field(min_length=1, max_length=4)
    strength: float | None = None
    noise: float | None = None
    information_extracted: float | None = None
    reference_strength: float | None = None
    gpt_quality: Literal["low", "medium", "high"] | None = None
    precise_type: Literal["character", "style", "character&style"] | None = None
    precise_strength: float | None = None
    precise_fidelity: float | None = None
    key_traits: str | None = None
    avoid_traits: str | None = None

    def use(self, ordinal: int) -> ReferenceUse:
        if self.mode == "gpt":
            # Every GPT item sees all references, like vibe transfer.
            return ReferenceUse(
                mode="gpt", images=self.references, gpt_quality=self.gpt_quality,
                key_traits=self.key_traits, avoid_traits=self.avoid_traits,
            )
        if self.mode == "gemini":
            # Gemini sees all references too; it has no quality setting.
            return ReferenceUse(
                mode="gemini", images=self.references,
                key_traits=self.key_traits, avoid_traits=self.avoid_traits,
            )
        if self.mode == "vibe":
            return ReferenceUse(
                mode="vibe", images=self.references,
                information_extracted=self.information_extracted,
                reference_strength=self.reference_strength,
            )
        image = self.references[(ordinal - 1) % len(self.references)]
        if self.mode == "precise":
            # One image per call, rotated across items like image-to-image.
            return ReferenceUse(
                mode="precise", images=[image],
                precise_type=self.precise_type or "character",
                precise_strength=1.0 if self.precise_strength is None else self.precise_strength,
                precise_fidelity=1.0 if self.precise_fidelity is None else self.precise_fidelity,
            )
        return ReferenceUse(
            mode="img2img", images=[image], strength=self.strength, noise=self.noise,
        )


def dataset_parameters(
    parameters: GenerationRequest, item: DatasetItem, *, seed: int | None,
    context: ExperimentContext | None = None, ordinal: int = 1,
    styles: list[str] | None = None, character: CharacterPlan | None = None,
) -> GenerationRequest:
    update: dict = {"positive_prompt": item.prompt, "seed": seed, "experiment": context}
    if item.width is not None:
        update["width"], update["height"] = item.width, item.height
    if item.characters:
        # Explicit per-person positions; the request validator rejects non-native models
        # and reference (character-run) groups for items that carry characters.
        update["character_prompts"] = [character.model_dump() for character in item.characters]
        update["auto_character_position"] = False
    if styles:
        update["style_prompt"] = styles[(ordinal - 1) % len(styles)]
    if item.style_edits is not None:
        base = update.get("style_prompt", parameters.style_prompt)
        update["style_prompt"] = resolve_style(base, item.style_edits.model_dump())
    if item.negative_edits is not None:
        update["negative_prompt"] = resolve_style(
            parameters.negative_prompt, item.negative_edits.model_dump(),
        )
    if character is not None:
        update["positive_prompt"] = f"{character.traits.strip()}, {item.prompt.strip()}"
        update["reference"] = character.use(ordinal)
    return GenerationRequest.model_validate({**parameters.model_dump(mode="json"), **update})


class DatasetRunCreate(BaseModel):
    id: UUID
    parameters: GenerationRequest
    items: list[DatasetItem] = Field(min_length=1, max_length=MAX_ITEMS)
    recipe_snapshots: list[DatasetRecipeSnapshot] = Field(
        default_factory=list, max_length=MAX_RECIPE_SNAPSHOTS,
        exclude_if=lambda value: not value,
    )
    # Optional rotation pool; absent keeps the single frozen style (stored runs unchanged).
    styles: list[str] | None = Field(default=None, min_length=1, max_length=12)
    character: CharacterRequest | None = None
    # Display name only; never part of the frozen definition or its retry comparison.
    name: ExperimentName = Field(default=None, max_length=400)
    # GPT/Gemini image runs only: groups in flight at once (absent = server maximum). Mutable
    # while the run is unfinished, so it is stored beside, not inside, the definition.
    gpt_concurrency: int | None = Field(default=None, ge=1, le=16)
    # Server-only (a private attribute, so request bodies cannot set it): one random seed per
    # item, chosen once at creation. Continuations carry the stopped run's remaining seeds so
    # each item renders exactly as before. None on runs created before per-item seeds.
    _item_seeds: list[int] | None = PrivateAttr(default=None)

    @property
    def item_seeds(self) -> list[int] | None:
        return self._item_seeds

    def with_item_seeds(self, seeds: list[int]) -> "DatasetRunCreate":
        if len(seeds) != len(self.items):
            raise ValueError("One seed per item is required")
        copy = self.model_copy()
        copy._item_seeds = list(seeds)
        return copy

    @model_validator(mode="after")
    def valid_plan(self) -> Self:
        self._validate_recipe_snapshots()
        parameters = self.parameters
        if (parameters.experiment is not None or parameters.reference is not None
                or parameters.preparation is not None):
            raise ValueError("Run parameters must not inherit experiment or reference identity")
        if (
            parameters.positive_prompt or parameters.character_prompts
            or parameters.prompt_sections is not None
        ):
            raise ValueError("Dataset run content comes only from its items")
        if not parameters.effective_style_prompt.strip():
            raise ValueError("Dataset runs require a style prompt")
        styles = self.styles or [parameters.style_prompt]
        if self.styles is not None:
            if parameters.style_prompt != self.styles[0]:
                raise ValueError("The first pooled style must equal the frozen style prompt")
            for style in self.styles:
                effective = compile_prompt_comments(style) if parameters.prompt_comments else style
                if len(style) > 3000 or not effective.strip():
                    raise ValueError("Each pooled style must be a non-blank prompt")
        if len({item.id for item in self.items}) != len(self.items):
            raise ValueError("Duplicate dataset item id")
        if self.character is not None and self.character.mode == "img2img" and any(
            item.width is not None for item in self.items
        ):
            # The source image is sent at the run size; per-item canvases would distort it.
            raise ValueError("Image-to-image runs keep one size for every item")
        if self.gpt_concurrency is not None and (
            self.character is None or self.character.mode not in ("gpt", "gemini")
        ):
            raise ValueError("Only GPT or Gemini image character runs have gpt_concurrency")
        character = None
        if self.character is not None:
            character = CharacterPlan(
                traits=self.character.traits, mode=self.character.mode,
                references=[_PLACEHOLDER_IMAGE] * len(self.character.reference_ids),
                strength=self.character.strength, noise=self.character.noise,
                information_extracted=self.character.information_extracted,
                reference_strength=self.character.reference_strength,
                gpt_quality=self.character.gpt_quality,
                precise_type=self.character.precise_type,
                precise_strength=self.character.precise_strength,
                precise_fidelity=self.character.precise_fidelity,
                key_traits=self.character.key_traits,
                avoid_traits=self.character.avoid_traits,
            )
        # The longest effective style bounds every rotated style/item combination.
        longest = max(
            range(len(styles)),
            key=lambda index: len(
                (compile_prompt_comments(styles[index]) if parameters.prompt_comments
                 else styles[index]).strip(),
            ),
        )
        if character is not None and any(item.style_edits for item in self.items):
            raise ValueError("Style edits are only for style dataset runs")
        if character is not None and any(item.negative_edits is not None for item in self.items):
            raise ValueError("Negative edits are only for style dataset runs")
        for index, item in enumerate(self.items):
            if item.style_edits is not None:
                # Every ordinal can rotate to any pool style: none may resolve to blank.
                for style in styles:
                    edited = resolve_style(style, item.style_edits.model_dump())
                    effective = (compile_prompt_comments(edited) if parameters.prompt_comments
                                 else edited)
                    if not effective.strip():
                        raise ValueError(f"Item {index + 1}: style edits leave a blank style")
                    dataset_parameters(
                        parameters, item, seed=parameters.seed,
                        styles=[style], character=character,
                    )
            # A comment line would silently drop content the caption still claims.
            if parameters.prompt_comments and any(
                has_comment_line(text)
                for text in (item.prompt, *(character.prompt for character in item.characters))
            ):
                raise ValueError("Dataset prompts cannot contain comment lines")
            dataset_parameters(
                parameters, item, seed=parameters.seed, ordinal=longest + 1,
                styles=self.styles, character=character,
            )
        return self

    def _validate_recipe_snapshots(self) -> None:
        snapshots = {item.id: item for item in self.recipe_snapshots}
        if len(snapshots) != len(self.recipe_snapshots):
            raise ValueError("Duplicate recipe snapshot id")
        frozen_snapshots(self.recipe_snapshots)
        partitions = {
            key: {part.id: {option.id for option in part.options}
                  for part in snapshot.recipe.partitions}
            for key, snapshot in snapshots.items()
        }
        slots = {
            key: {slot.id: {value.id for value in slot.values} for slot in snapshot.recipe.slots}
            for key, snapshot in snapshots.items()
        }
        rules = {key: {rule.id for rule in snapshot.recipe.rules}
                 for key, snapshot in snapshots.items()}
        used: set[str] = set()
        for item in self.items:
            reference = item.recipe
            if reference is None or reference.snapshot_id is None:
                continue
            snapshot_id = reference.snapshot_id
            snapshot = snapshots.get(snapshot_id)
            if snapshot is None or snapshot.recipe_id != reference.id:
                raise ValueError("Dataset item references an unknown or mismatched recipe snapshot")
            used.add(snapshot_id)
            for draw in item.draws:
                if draw.partition == "-rule":
                    if draw.option not in rules[snapshot_id]:
                        raise ValueError("Draw rule does not exist in its recipe snapshot")
                elif draw.partition not in ("-style", "-meta"):
                    options = partitions[snapshot_id].get(draw.partition)
                    if options is None or (
                        draw.option not in ("-skip", "-removed") and draw.option not in options
                    ):
                        raise ValueError("Draw option does not exist in its recipe snapshot")
                for slot_id, value_id in (draw.values or {}).items():
                    if value_id not in slots[snapshot_id].get(slot_id, set()):
                        raise ValueError("Draw value does not exist in its recipe snapshot")
        if used != set(snapshots):
            raise ValueError("Recipe snapshots must be referenced by selected dataset items")

    def definition(
        self, references: list[ReferenceImageUse] | None = None,
    ) -> tuple[str, str]:
        definition: dict = {
            "kind": "dataset",
            "parameters": self.parameters.model_dump(mode="json"),
            "items": [item.model_dump() for item in self.items],
        }
        if self.recipe_snapshots:
            definition["recipe_snapshots"] = frozen_snapshots(self.recipe_snapshots)
        if self.item_seeds is not None:
            definition["seeds"] = self.item_seeds
        if self.styles is not None:
            definition["styles"] = self.styles
        if self.character is not None:
            if references is None or len(references) != len(self.character.reference_ids):
                raise ValueError("Character references must be resolved for the owner")
            definition["character"] = CharacterPlan(
                traits=self.character.traits, mode=self.character.mode, references=references,
                strength=self.character.strength, noise=self.character.noise,
                information_extracted=self.character.information_extracted,
                reference_strength=self.character.reference_strength,
                gpt_quality=self.character.gpt_quality,
                precise_type=self.character.precise_type,
                precise_strength=self.character.precise_strength,
                precise_fidelity=self.character.precise_fidelity,
                key_traits=self.character.key_traits,
                avoid_traits=self.character.avoid_traits,
            ).model_dump(mode="json", exclude_none=True)
        return json.dumps(definition, sort_keys=True, separators=(",", ":")), str(len(self.items))


MAX_STUDIO_RANDOM_ITEMS = 200


def _validate_recipe_snapshots_for_items(
    recipe_snapshots: list[DatasetRecipeSnapshot],
    items: list[DatasetItem] | list[StudioRandomItem],
) -> None:
    snapshots = {item.id: item for item in recipe_snapshots}
    if len(snapshots) != len(recipe_snapshots):
        raise ValueError("Duplicate recipe snapshot id")
    frozen_snapshots(recipe_snapshots)
    partitions = {
        key: {part.id: {option.id for option in part.options}
              for part in snapshot.recipe.partitions}
        for key, snapshot in snapshots.items()
    }
    slots = {
        key: {slot.id: {value.id for value in slot.values} for slot in snapshot.recipe.slots}
        for key, snapshot in snapshots.items()
    }
    rules = {key: {rule.id for rule in snapshot.recipe.rules}
             for key, snapshot in snapshots.items()}
    used: set[str] = set()
    for item in items:
        reference = item.recipe
        if reference is None or reference.snapshot_id is None:
            continue
        snapshot_id = reference.snapshot_id
        snapshot = snapshots.get(snapshot_id)
        if snapshot is None or snapshot.recipe_id != reference.id:
            raise ValueError("Item references an unknown or mismatched recipe snapshot")
        used.add(snapshot_id)
        for draw in item.draws:
            if draw.partition == "-rule":
                if draw.option not in rules[snapshot_id]:
                    raise ValueError("Draw rule does not exist in its recipe snapshot")
            elif draw.partition not in ("-style", "-meta"):
                options = partitions[snapshot_id].get(draw.partition)
                if options is None or (
                    draw.option not in ("-skip", "-removed") and draw.option not in options
                ):
                    raise ValueError("Draw option does not exist in its recipe snapshot")
            for slot_id, value_id in (draw.values or {}).items():
                if value_id not in slots[snapshot_id].get(slot_id, set()):
                    raise ValueError("Draw value does not exist in its recipe snapshot")
    if used != set(snapshots):
        raise ValueError("Recipe snapshots must be referenced by selected items")


def studio_random_parameters(
    parameters: GenerationRequest, item: StudioRandomItem, *, seed: int | None,
    context: ExperimentContext | None = None,
) -> GenerationRequest:
    """Build one NovelAI GenerationRequest from a studio random batch item."""
    update: dict = {
        "positive_prompt": item.prompt,
        "character_prompts": [character.model_dump() for character in item.characters],
        "prompt_sections": (
            item.prompt_sections.model_dump(mode="json")
            if item.prompt_sections is not None else None
        ),
        "seed": seed,
        "experiment": context,
    }
    if item.width is not None:
        update["width"], update["height"] = item.width, item.height
    if item.style_edits is not None and parameters.style_prompt.strip():
        update["style_prompt"] = resolve_style(
            parameters.style_prompt, item.style_edits.model_dump(),
        )
    elif item.style_edits is not None and item.style_edits.add:
        update["style_prompt"] = resolve_style("", item.style_edits.model_dump())
    if item.negative_edits is not None:
        update["negative_prompt"] = resolve_style(
            parameters.negative_prompt, item.negative_edits.model_dump(),
        )
    return GenerationRequest.model_validate({**parameters.model_dump(mode="json"), **update})


class StudioRandomRunCreate(BaseModel):
    """Queued random-recipe batch for normal NovelAI drawing (distinct from training sets)."""

    id: UUID
    parameters: GenerationRequest
    items: list[StudioRandomItem] = Field(min_length=1, max_length=MAX_STUDIO_RANDOM_ITEMS)
    recipe_snapshots: list[DatasetRecipeSnapshot] = Field(
        default_factory=list, max_length=MAX_RECIPE_SNAPSHOTS,
        exclude_if=lambda value: not value,
    )
    name: ExperimentName = Field(default=None, max_length=400)
    _item_seeds: list[int] | None = PrivateAttr(default=None)

    @property
    def item_seeds(self) -> list[int] | None:
        return self._item_seeds

    def with_item_seeds(self, seeds: list[int]) -> "StudioRandomRunCreate":
        if len(seeds) != len(self.items):
            raise ValueError("One seed per item is required")
        copy = self.model_copy()
        copy._item_seeds = list(seeds)
        return copy

    @model_validator(mode="after")
    def valid_plan(self) -> Self:
        _validate_recipe_snapshots_for_items(self.recipe_snapshots, self.items)
        parameters = self.parameters
        if (parameters.experiment is not None or parameters.reference is not None
                or parameters.preparation is not None):
            raise ValueError("Run parameters must not inherit experiment or reference identity")
        if len({item.id for item in self.items}) != len(self.items):
            raise ValueError("Duplicate studio random item id")
        for item in self.items:
            studio_random_parameters(parameters, item, seed=parameters.seed)
        return self

    def definition(self) -> tuple[str, str]:
        definition: dict = {
            "kind": "studio_random",
            "parameters": self.parameters.model_dump(mode="json"),
            "items": [item.model_dump() for item in self.items],
        }
        if self.recipe_snapshots:
            definition["recipe_snapshots"] = frozen_snapshots(self.recipe_snapshots)
        if self.item_seeds is not None:
            definition["seeds"] = self.item_seeds
        return json.dumps(definition, sort_keys=True, separators=(",", ":")), str(len(self.items))
