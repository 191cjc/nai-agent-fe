"""Operator-only token administration; never exposes these routes over HTTP."""

import argparse
import json
import uuid
from pathlib import Path

from .auth import (
    create_token,
    issue_token_for_user,
    list_tokens,
    resolve_user_id,
    revoke_token,
    rotate_token,
)
from .config import Settings
from .dataset_recipes import RecipeStore
from .db import Database


def main() -> None:
    parser = argparse.ArgumentParser(prog="novelai-admin")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="Create/upgrade local SQLite schema")
    backup = commands.add_parser("backup", help="Create a consistent SQLite backup")
    backup.add_argument("output", type=Path)
    sidecars = commands.add_parser(
        "backup-sidecars",
        help="Create a mode-0600 tar.gz of durable 3D pose sidecar JSON directories",
    )
    sidecars.add_argument("output", type=Path)
    sidecars.add_argument("--state-dir", type=Path, default=None)
    create = commands.add_parser("create", help="Create a new user and issue an access token")
    create.add_argument("--label", required=True)
    add_token = commands.add_parser(
        "add-token", help="Issue an additional token for an existing user (defaults to sole user)"
    )
    add_token.add_argument("--user", default=None, help="User id or unique label")
    rotate = commands.add_parser(
        "rotate-token", help="Revoke a token and issue a replacement on the same user"
    )
    rotate.add_argument("token_id")
    commands.add_parser("list", help="List token metadata without secrets")
    revoke = commands.add_parser("revoke", help="Invalidate an issued token and its sessions")
    revoke.add_argument("token_id")
    proceed = commands.add_parser(
        "continue-run", help="Create the continuation of a stopped dataset run (ids only)",
    )
    proceed.add_argument("run_id")
    clear_recipes = commands.add_parser(
        "clear-dataset-recipes", help="Delete saved random recipes and print only their count",
    )
    clear_recipes.add_argument(
        "--all-users", action="store_true", required=True,
        help="Explicitly delete every user's saved recipes; retain generated datasets",
    )
    import_key = commands.add_parser(
        "comfy-import-key", help="Import an SSH private key for remote ComfyUI hosts",
    )
    import_key.add_argument("path", type=Path)
    import_key.add_argument("--name")
    import_key.add_argument("--state-dir", type=Path,
                            help="API state directory (default: parent of NAI_SQLITE_PATH)")
    list_keys = commands.add_parser("comfy-list-keys", help="List imported key fingerprints")
    list_keys.add_argument("--state-dir", type=Path)
    remove_key = commands.add_parser("comfy-remove-key", help="Delete an imported key")
    remove_key.add_argument("key_id")
    remove_key.add_argument("--state-dir", type=Path)
    import_lora = commands.add_parser(
        "comfy-import-lora", help="Copy a .safetensors LoRA into the project LoRA library",
    )
    import_lora.add_argument("path", type=Path)
    import_lora.add_argument("--name", help="File name used in ComfyUI (*.safetensors)")
    import_lora.add_argument("--arch", choices=("sdxl", "anima", "other"),
                             help="Target model architecture (default: infer anima or sdxl)")
    import_lora.add_argument("--state-dir", type=Path)
    slice_lora = commands.add_parser(
        "comfy-slice-lora",
        help="Create an offline sliced Anima LoRA (combobody / nostyleleak)",
    )
    slice_lora.add_argument("path", type=Path)
    slice_lora.add_argument("--recipe", choices=("combobody", "nostyleleak"),
                            default="combobody")
    slice_lora.add_argument("--output", type=Path,
                            help="Output path (default: <stem>_<recipe>.safetensors)")
    slice_lora.add_argument("--import-to-library", action="store_true",
                            help="Also import the sliced file into the project LoRA library")
    slice_lora.add_argument("--state-dir", type=Path)
    list_loras = commands.add_parser("comfy-list-loras", help="List library LoRAs (metadata)")
    list_loras.add_argument("--state-dir", type=Path)
    remove_lora = commands.add_parser("comfy-remove-lora", help="Delete a library LoRA")
    remove_lora.add_argument("sha256")
    remove_lora.add_argument("--state-dir", type=Path)
    import_images = commands.add_parser(
        "comfy-import-images",
        help="Import externally generated images as one completed ComfyUI run (ids only)",
    )
    import_images.add_argument("manifest", type=Path,
                               help='JSON: {"name", "workflow"?, "images": [{"path", "seed"?}]}')
    import_images.add_argument(
        "--user", default=None, help="User id or unique label (defaults to sole user)"
    )
    arguments = parser.parse_args()
    if arguments.command == "backup-sidecars":
        _backup_sidecars(arguments)
        return
    if arguments.command == "comfy-import-images":
        _comfy_import_images(parser, arguments)
        return
    if arguments.command.endswith("-lora") or arguments.command == "comfy-list-loras":
        _comfy_loras(parser, arguments)
        return
    if arguments.command.startswith("comfy-"):
        _comfy_keys(parser, arguments)
        return
    database = Database(Settings.from_env().sqlite_path)

    if arguments.command == "migrate":
        database.migrate()
        print("SQLite schema ready")
    elif arguments.command == "backup":
        database.backup(arguments.output)
        print("SQLite backup verified")
    elif arguments.command == "create":
        token_id, token = create_token(database, arguments.label)
        print(f"Token ID: {token_id}\nAccess token (shown once): {token}")
    elif arguments.command == "add-token":
        try:
            user_id = resolve_user_id(database, arguments.user)
            token_id, token = issue_token_for_user(database, user_id)
        except ValueError as exception:
            parser.error(str(exception))
        print(f"User ID: {user_id}\nToken ID: {token_id}\nAccess token (shown once): {token}")
    elif arguments.command == "rotate-token":
        rotated = rotate_token(database, arguments.token_id)
        if rotated is None:
            parser.error("Token not found or already revoked")
        user_id, token_id, token = rotated
        print(
            f"User ID: {user_id}\nNew token ID: {token_id}\n"
            f"Access token (shown once): {token}"
        )
    elif arguments.command == "list":
        print(json.dumps(list_tokens(database), ensure_ascii=False))
    elif arguments.command == "clear-dataset-recipes":
        print(json.dumps({"deleted_recipes": RecipeStore(database).clear_all()}))
    elif arguments.command == "continue-run":
        # Copies the stored definition server-side; prints only ids and counts.
        from .reference_images import ReferenceImageStore
        from .style_experiments import ContinuationRefused, RunStore

        settings = Settings.from_env()
        with database.connect() as connection:
            row = connection.execute(
                "SELECT user_id FROM style_experiment_runs WHERE id = ?", (arguments.run_id,),
            ).fetchone()
        if row is None:
            parser.error("Run not found")
        images = ReferenceImageStore(database)

        def digest(user_id: str, reference_id: str) -> str | None:
            item = images.get(user_id, reference_id)
            return item.sha256 if item is not None else None

        try:
            created = RunStore(database).continue_run(
                row["user_id"], arguments.run_id, uuid.uuid4(), digest,
                gpt_model=settings.gpt_image_model, gemini_model=settings.gemini_image_model,
            )
        except ContinuationRefused as exception:
            parser.error(f"Cannot continue: {exception.code}")
        print(json.dumps({
            "id": created.id, "lane": created.lane, "total": created.total,
            "queue_position": created.queue_position,
        }))
    elif arguments.command == "revoke":
        if not revoke_token(database, arguments.token_id):
            parser.error("Token not found or already revoked")
        print("Token revoked")


def _comfy_keys(parser: argparse.ArgumentParser, arguments: argparse.Namespace) -> None:
    from .comfy.keys import KEY_DIRECTORY, KeyImportError, KeyStore, key_root

    if arguments.state_dir is not None:
        state = arguments.state_dir.expanduser().resolve()
        if not state.is_dir():
            parser.error("State directory does not exist")
        keys = KeyStore(state / KEY_DIRECTORY)
    else:
        keys = KeyStore(key_root(Settings.from_env().sqlite_path))
    if arguments.command == "comfy-import-key":
        try:
            info = keys.import_key(arguments.path, arguments.name)
        except (KeyImportError, OSError) as exception:
            parser.error(f"Cannot import key: {exception}")
        print(json.dumps({"id": info.id, "name": info.name, "fingerprint": info.fingerprint}))
    elif arguments.command == "comfy-list-keys":
        print(json.dumps([{"id": k.id, "name": k.name, "fingerprint": k.fingerprint}
                          for k in keys.list()], ensure_ascii=False))
    elif not keys.remove(arguments.key_id):
        parser.error("Key not found")
    else:
        print("Key removed")


def _comfy_loras(parser: argparse.ArgumentParser, arguments: argparse.Namespace) -> None:
    from .comfy.loras import LORA_DIRECTORY, LoraImportError, LoraLibrary, lora_root

    if arguments.state_dir is not None:
        state = arguments.state_dir.expanduser().resolve()
        if not state.is_dir():
            parser.error("State directory does not exist")
        library = LoraLibrary(state / LORA_DIRECTORY)
    else:
        library = LoraLibrary(lora_root(Settings.from_env().sqlite_path))
    if arguments.command == "comfy-import-lora":
        try:
            item = library.import_file(arguments.path, arguments.name, arch=arguments.arch)
        except (LoraImportError, OSError) as exception:
            parser.error(f"Cannot import LoRA: {exception}")
        print(json.dumps(vars(item)))
    elif arguments.command == "comfy-slice-lora":
        from .comfy.lora_slice import slice_safetensors

        src = arguments.path.expanduser().resolve()
        dst = (arguments.output.expanduser().resolve() if arguments.output
               else src.with_name(f"{src.stem}_{arguments.recipe}{src.suffix}"))
        try:
            stats = slice_safetensors(src, dst, arguments.recipe)
        except (OSError, ValueError) as exception:
            parser.error(f"Cannot slice LoRA: {exception}")
        out = {"output": str(dst), **vars(stats)}
        if arguments.import_to_library:
            try:
                item = library.import_file(dst, dst.name, arch="anima")
            except (LoraImportError, OSError) as exception:
                parser.error(f"Sliced file created but import failed: {exception}")
            out["imported"] = vars(item)
        print(json.dumps(out))
    elif arguments.command == "comfy-list-loras":
        print(json.dumps([vars(item) for item in library.list()]))
    elif not library.remove(arguments.sha256):
        parser.error("LoRA not found")
    else:
        print("LoRA removed")


if __name__ == "__main__":
    main()


def _comfy_import_images(parser: argparse.ArgumentParser, arguments: argparse.Namespace) -> None:
    from .comfy.images import IMAGE_DIRECTORY, ComfyImageStore, StorageUnavailable
    from .comfy.importer import ImportRefused, import_images, load_manifest, resolve_user

    database = Database(Settings.from_env().sqlite_path)
    try:
        user_id = resolve_user(database, arguments.user)
        name, workflow, entries = load_manifest(arguments.manifest)
        result = import_images(database, ComfyImageStore(database.path.parent / IMAGE_DIRECTORY),
                               user_id, name, workflow, entries)
    except (ImportRefused, StorageUnavailable, OSError, ValueError) as exception:
        parser.error(f"Cannot import images: {exception}")
    print(json.dumps(result))


def _backup_sidecars(arguments: argparse.Namespace) -> None:
    """Archive durable owner-scoped 3D pose JSON sidecars without reading private text."""
    import os
    import stat
    import tarfile

    from .comfy.pose3d_presets import POSE3D_PRESET_DIRECTORY
    from .comfy.presets import CHARACTER_BODY_DIRECTORY
    from .preferences import PREFERENCES_DIRECTORY

    state = (
        arguments.state_dir.expanduser().resolve()
        if arguments.state_dir is not None
        else Settings.from_env().sqlite_path.expanduser().resolve().parent
    )
    destination = arguments.output.expanduser().absolute()
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    count = 0
    try:
        with os.fdopen(descriptor, "wb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as archive:
            for dirname in (
                CHARACTER_BODY_DIRECTORY,
                POSE3D_PRESET_DIRECTORY,
                PREFERENCES_DIRECTORY,
            ):
                folder = state / dirname
                if not folder.exists() and not folder.is_symlink():
                    continue
                fst = folder.lstat()
                if stat.S_ISLNK(fst.st_mode) or not stat.S_ISDIR(fst.st_mode):
                    continue
                for entry in sorted(folder.iterdir()):
                    if entry.suffix != ".json":
                        continue
                    est = entry.lstat()
                    if stat.S_ISLNK(est.st_mode) or not stat.S_ISREG(est.st_mode):
                        continue
                    archive.add(entry, arcname=f"{dirname}/{entry.name}", recursive=False)
                    count += 1
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    print(json.dumps({"files": count, "output": str(destination)}))
