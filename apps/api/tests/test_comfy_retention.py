"""New-run retention with synthetic weights, a fake rclone transport and no GPU."""

import asyncio
import hashlib
import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest

from novelai_api.comfy import retention_drive, scripts
from novelai_api.comfy.loras import ComfyLoraLabels, LoraLibrary
from novelai_api.comfy.retention import ExternalRetention, LoraRetention
from novelai_api.comfy.retention_drive import DRIVE, RcloneDrive, RetentionError, Weight
from novelai_api.comfy.retention_manifest import Journal, Manifest
from novelai_api.comfy.retention_website import WEIGHT_PROOF

pytestmark = pytest.mark.unit


class FakeDrive(RcloneDrive):
    def __init__(self):
        self.files = {}
        self.commands = []
        self.fail = None

    async def _run(self, command, source, *args, limit=0, consume=None):
        self.commands.append((command, source, *args))
        if command == self.fail:
            raise RetentionError()
        if command == "lsjson":
            name = args[1].removeprefix("/")
            data = self.files.get(f"{source}/{name}")
            entries = [] if data is None else [dict(Name=name, Size=len(data), IsDir=False,
                                                    ID="synthetic", Hashes={"md5": "same"})]
            consume(json.dumps(entries).encode())
        elif command == "cat":
            assert args == ("--count", str(limit + 1))
            consume(self.files[source])
        else:
            assert command in ("copyto", "moveto") and args[1:] == ("--ignore-existing",)
            data = self.files[source] if source.startswith(DRIVE) else Path(source).read_bytes()
            if args[0] not in self.files:
                self.files[args[0]] = data
                if command == "moveto":
                    del self.files[source]


def weight(data: bytes, epoch: int = 0) -> Weight:
    stem = f"sample-{epoch:06}" if epoch else "sample"
    return Weight(file_name=f"{stem}.safetensors", size=len(data),
                  sha256=hashlib.sha256(data).hexdigest())


FIRST = weight(b"first", 2)
NEXT = weight(b"later", 4)
FINAL = weight(b"final")


def controller(tmp_path, *, kind="style", presets=None, drive=None):
    library = LoraLibrary(tmp_path / "comfy-loras")
    drive = drive or FakeDrive()
    adapter = ExternalRetention(
        LoraRetention(library, drive=drive), run_id=str(uuid.uuid4()), operation_sha256="a" * 64,
        training_root="train-synthetic", output_name="sample",
        labels=ComfyLoraLabels(display_name="Training", kind=kind, arch="anima"),
        preset=lambda name: presets.append(name) or "preset-id",
    )
    asyncio.run(adapter.enroll())
    for record, data in [(FIRST, b"first"), (NEXT, b"later"), (FINAL, b"final")]:
        drive.files[adapter.run.cloud(record)] = data
    return adapter


def directory(adapter) -> Path:
    return adapter.retention.root / adapter.run.scope


def manifest(adapter) -> Manifest:
    data = (directory(adapter) / "manifest.json").read_bytes()
    return Manifest.model_validate_json(data.rpartition(b"\n")[0])


def artifact(adapter, record) -> Path:
    return directory(adapter) / manifest(adapter).artifacts[record.file_name].name


def complete(adapter, *, released=True, verified=True, final=FINAL, exit_code=0):
    asyncio.run(adapter.complete(exit_code=exit_code, final=final, verified=verified,
                                 released=released))


@pytest.mark.parametrize("fault", ["short", "corrupt", "disconnected", "delayed"])
def test_rotation_verifies_before_pointer_replacement(tmp_path, fault):
    adapter = controller(tmp_path)
    drive = adapter.retention.drive
    asyncio.run(adapter.saved(FIRST, complete=True))
    previous = artifact(adapter, FIRST)
    if fault == "short":
        drive.files[adapter.run.cloud(NEXT)] = b"shorter"
    elif fault == "corrupt":
        drive.files[adapter.run.cloud(NEXT)] = b"wrong"
    elif fault == "disconnected":
        drive.fail = "cat"
    with pytest.raises(RetentionError):
        asyncio.run(adapter.saved(NEXT, complete=fault != "delayed"))
    assert previous.read_bytes() == b"first" and manifest(adapter).recovery == FIRST.file_name
    drive.fail = None
    drive.files[adapter.run.cloud(NEXT)] = b"later"
    asyncio.run(adapter.saved(NEXT, complete=True))
    with pytest.raises(RetentionError):
        asyncio.run(adapter.saved(FIRST, complete=True))
    assert manifest(adapter).recovery == NEXT.file_name and not previous.exists()
    assert [artifact(adapter, NEXT)] == list(directory(adapter).glob("*.part"))
    assert not adapter.retention.library.list()
    assert not any("/loras/" in name for name in drive.files)


def test_recovery_crash_between_commit_and_retirement(tmp_path, monkeypatch):
    adapter = controller(tmp_path)
    asyncio.run(adapter.saved(FIRST, complete=True))
    previous = artifact(adapter, FIRST)

    def interrupt(journal, item):
        assert manifest(adapter).recovery == NEXT.file_name
        assert artifact(adapter, NEXT).read_bytes() == b"later"
        raise OSError()

    with monkeypatch.context() as patch:
        patch.setattr(Journal, "_unlink", interrupt)
        with pytest.raises(RetentionError):
            asyncio.run(adapter.saved(NEXT, complete=True))
    assert previous.exists()
    asyncio.run(adapter.saved(NEXT, complete=True))
    assert not previous.exists() and artifact(adapter, NEXT).exists()


def test_retention_rejects_stale_or_foreign_run(tmp_path):
    adapter = controller(tmp_path)
    asyncio.run(adapter.saved(FIRST, complete=True))
    with pytest.raises(RetentionError):
        asyncio.run(adapter.enroll())
    other = controller(tmp_path)
    path = directory(other) / "manifest.json"
    path.write_bytes((directory(adapter) / "manifest.json").read_bytes())
    with pytest.raises(RetentionError):
        complete(other)
    path = directory(adapter) / "manifest.json"
    path.write_bytes(path.read_bytes().replace(b'"pinned":[]', b'"pinned":["x"]'))
    with pytest.raises(RetentionError):
        complete(adapter)
    assert len(list(directory(adapter).glob("*.part"))) == 1


@pytest.mark.parametrize("fault", ["link", "hardlink", "modified", "missing", "other-run"])
def test_retention_rejects_changed_cleanup_candidate(tmp_path, fault):
    adapter = controller(tmp_path)
    asyncio.run(adapter.saved(FIRST, complete=True))
    recovery = artifact(adapter, FIRST)
    other = tmp_path / "shared.safetensors"
    other.write_bytes(b"first")
    if fault == "modified":
        recovery.write_bytes(b"wrong")
    elif fault == "other-run":
        foreign = controller(tmp_path)
        asyncio.run(foreign.saved(FIRST, complete=True))
        artifact(foreign, FIRST).replace(recovery)
    else:
        recovery.unlink()
        if fault == "link":
            recovery.symlink_to(other)
        elif fault == "hardlink":
            recovery.hardlink_to(other)
    with pytest.raises(RetentionError):
        complete(adapter)
    assert not manifest(adapter).cleaned and other.read_bytes() == b"first"
    assert recovery.exists() == (fault != "missing")


def test_retention_cleanup_retry_skips_already_deleted_and_protected(tmp_path, monkeypatch):
    adapter = controller(tmp_path)
    asyncio.run(adapter.saved(FIRST, complete=True, retain=True))
    asyncio.run(adapter.saved(NEXT, complete=True))
    pinned, recovery = artifact(adapter, FIRST), artifact(adapter, NEXT)
    foreign = directory(adapter) / "not-owned.part"
    foreign.write_bytes(b"other")
    complete(adapter, released=False)
    assert pinned.exists() and recovery.exists() and not manifest(adapter).cleaned
    original = Journal._unlink

    def interrupt(journal, item):
        assert journal.state.preview == [FINAL.file_name, NEXT.file_name]
        original(journal, item)
        raise OSError()

    with monkeypatch.context() as patch:
        patch.setattr(Journal, "_unlink", interrupt)
        with pytest.raises(RetentionError):
            complete(adapter)
    assert not artifact(adapter, FINAL).exists() and recovery.exists()
    asyncio.run(adapter.retry())
    asyncio.run(adapter.retry())
    assert manifest(adapter).cleaned and not recovery.exists()
    assert pinned.read_bytes() == b"first" and foreign.read_bytes() == b"other"
    assert all(adapter.run.cloud(record) in adapter.retention.drive.files
               for record in (FIRST, NEXT, FINAL))


def test_retention_failed_or_unverified_exit_never_releases(tmp_path):
    adapter = controller(tmp_path)
    asyncio.run(adapter.saved(FIRST, complete=True))
    for values in [dict(final=FIRST), dict(final=None), dict(exit_code=None)]:
        with pytest.raises(RetentionError):
            complete(adapter, **values)
    complete(adapter, exit_code=1)
    with pytest.raises(RetentionError):
        complete(adapter)
    with pytest.raises(RetentionError):
        asyncio.run(adapter.retry())
    assert artifact(adapter, FIRST).exists() and not adapter.retention.library.list()


def test_retention_unverified_trainer_exit_is_distinct_from_publication(tmp_path):
    adapter = controller(tmp_path)
    asyncio.run(adapter.saved(FIRST, complete=True))
    with pytest.raises(RetentionError):
        complete(adapter, verified=False)
    assert manifest(adapter).outcome == "succeeded" and not manifest(adapter).released
    with pytest.raises(RetentionError):
        asyncio.run(adapter.retry())
    assert artifact(adapter, FIRST).exists() and not adapter.retention.library.list()
    complete(adapter)
    assert manifest(adapter).cleaned


@pytest.mark.parametrize("fault", ["local", "mirror", "missing", "md5-only"])
def test_retention_rechecks_both_destinations_after_controller_release(tmp_path, fault):
    adapter = controller(tmp_path)
    asyncio.run(adapter.saved(FIRST, complete=True))
    complete(adapter, released=False)
    drive, library = adapter.retention.drive, adapter.retention.library
    if fault == "local":
        library.path(FINAL.sha256).write_bytes(b"wrong")
    elif fault == "mirror":
        drive.files[FINAL.mirror] = b"wrong"
    elif fault == "missing":
        del drive.files[FINAL.mirror]
    else:
        drive.fail = "cat"
    with pytest.raises(RetentionError):
        complete(adapter)
    assert artifact(adapter, FIRST).exists() and not manifest(adapter).cleaned


def test_retention_deduplication_preserves_labels_and_canonical_preset(tmp_path):
    presets = []
    adapter = controller(tmp_path, kind="character", presets=presets)
    library, drive = adapter.retention.library, adapter.retention.drive
    original = tmp_path / "canonical.safetensors"
    original.write_bytes(b"final")
    info = library.import_file(original, labels=ComfyLoraLabels(display_name="Original"))
    drive.files[FINAL.mirror] = b"wrong"
    with pytest.raises(RetentionError):
        complete(adapter)
    assert drive.files[FINAL.mirror] == b"wrong"
    drive.files[FINAL.mirror] = b"final"
    asyncio.run(adapter.retry())
    assert library.list() == [info] and presets == [original.name]
    assert not any(cmd[0] == "copyto" for cmd in drive.commands)


def test_retention_rclone_uses_only_service_environment(tmp_path, monkeypatch):
    proxy = tmp_path / "api_socks"
    proxy.write_text("127.0.0.1:8123\n")
    monkeypatch.setattr(retention_drive, "_PROXY", proxy)
    for key in ("RCLONE_CONFIG", "RCLONE_CONFIG_GDRIVE_TOKEN", "NAI_SECRET", "HTTPS_PROXY"):
        monkeypatch.setenv(key, "synthetic-secret")
    calls = []

    async def spawn(*args, **kwargs):
        calls.append(args)
        assert args[0] == "/usr/local/bin/rclone"
        assert args[-2:] == ("--config", "/var/lib/novelai/.config/rclone/rclone.conf")
        assert kwargs["env"]["HTTPS_PROXY"] == "socks5h://127.0.0.1:8123"
        assert kwargs["env"]["HOME"] == "/var/lib/novelai"
        assert "synthetic-secret" not in repr(kwargs)
        assert not any(key.startswith("RCLONE_") for key in kwargs["env"])
        assert kwargs["stderr"] == asyncio.subprocess.DEVNULL
        raise TimeoutError("synthetic-secret")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(RetentionError) as failed:
        asyncio.run(RcloneDrive().verify(FINAL.mirror, FINAL))
    assert "synthetic-secret" not in str(failed.value)
    proxy.write_text("example.test:8123")
    with pytest.raises(RetentionError):
        asyncio.run(RcloneDrive().verify(FINAL.mirror, FINAL))
    assert len(calls) == 1


@pytest.mark.parametrize("fault", ["malformed", "timeout", "failed"])
def test_retention_uncertain_publication_preserves_recovery(tmp_path, fault):
    class BrokenDrive(FakeDrive):
        async def _run(self, command, source, *args, **kwargs):
            if command == "lsjson" and source.endswith("/loras") and fault == "malformed":
                kwargs["consume"](b"not-json")
                return
            if command == "moveto":
                if fault == "timeout":
                    raise TimeoutError()
                raise RetentionError()
            await super()._run(command, source, *args, **kwargs)

    adapter = controller(tmp_path, drive=BrokenDrive())
    asyncio.run(adapter.saved(FIRST, complete=True))
    with pytest.raises(RetentionError):
        complete(adapter)
    assert manifest(adapter).recovery == FIRST.file_name and not manifest(adapter).cleaned
    assert artifact(adapter, FIRST).read_bytes() == b"first"


@pytest.mark.parametrize("data", [b"final", b"other"])
def test_unowned_library_file_blocks_publication_without_losing_recovery(tmp_path, data):
    adapter = controller(tmp_path)
    asyncio.run(adapter.saved(FIRST, complete=True))
    library = adapter.retention.library
    library.root.mkdir(mode=0o700)
    orphan = library.root / f"{FINAL.sha256}.safetensors"
    orphan.write_bytes(data)
    with pytest.raises(RetentionError):
        complete(adapter)
    with pytest.raises(RetentionError):
        asyncio.run(adapter.retry())
    assert orphan.read_bytes() == data and not library.list()
    assert artifact(adapter, FIRST).read_bytes() == b"first"
    assert FINAL.mirror not in adapter.retention.drive.files
    assert not manifest(adapter).cleaned


def test_retention_name_conflict_does_not_replace_or_relabel(tmp_path):
    adapter = controller(tmp_path)
    library = adapter.retention.library
    other = tmp_path / FINAL.file_name
    other.write_bytes(b"other")
    info = library.import_file(other)
    with pytest.raises(RetentionError):
        complete(adapter)
    assert library.list() == [info] and FINAL.mirror not in adapter.retention.drive.files


@pytest.mark.parametrize("kind", ["character", "style"])
@pytest.mark.allow_subprocess
def test_retention_cloud_first_native_round_trip(tmp_path, kind):
    presets = []
    adapter = controller(tmp_path, kind=kind, presets=presets)
    drive = adapter.retention.drive
    asyncio.run(adapter.saved(FIRST, complete=True))
    complete(adapter)
    assert [cmd[1] for cmd in drive.commands if cmd[0] == "copyto"] == [adapter.run.cloud(FINAL)]
    assert presets == ([FINAL.file_name] if kind == "character" else [])
    assert manifest(adapter).cleaned and not list(directory(adapter).glob("*.part"))
    assert [name for name in drive.files if "/loras/" in name] == [FINAL.mirror]
    info, = adapter.retention.library.list()
    assert info.kind == kind and info.arch == "anima"
    mount = tmp_path / "fake-drive"
    mirror = mount / "MyDrive" / "nai-colab" / "loras"
    mirror.mkdir(parents=True)
    (mirror / f"{info.sha256}.safetensors").write_bytes(drive.files[FINAL.mirror])
    args = [str(tmp_path), info.file_name, info.sha256, str(info.bytes), "native", "a" * 32, "10"]

    def native(script):
        shim = script.replace("/content/drive", str(mount)).replace("mountpoint -q", "test -d")
        return subprocess.run(["bash", "-s", "--", *args], input=shim, text=True,
                              env={"PATH": "/usr/bin:/bin"}).returncode

    assert native(scripts.LORA_CHECK) == 10
    assert native(scripts.LORA_FETCH_NATIVE) == 0
    assert native(scripts.LORA_FINALIZE) == 0
    assert native(scripts.LORA_CHECK) == 0
    assert (tmp_path / "ComfyUI/models/loras" / FINAL.file_name).read_bytes() == b"final"


@pytest.mark.allow_subprocess
def test_retention_remote_proof_requires_clean_exit_and_plain_weight(tmp_path):
    (tmp_path / "out").mkdir()
    remote = tmp_path / "out" / FINAL.file_name
    remote.write_bytes(b"final")

    def inspect():
        return subprocess.run(["python3", "-I", "-", str(tmp_path), FINAL.file_name, "5", "1"],
                              input=WEIGHT_PROOF, text=True, capture_output=True,
                              env={"PATH": "/usr/bin:/bin"})

    (tmp_path / "exit_code").write_bytes(b"0x\n")
    assert inspect().returncode != 0
    (tmp_path / "exit_code").write_bytes(b"0\n")
    assert inspect().stdout.strip() == FINAL.sha256
    shared = tmp_path / "shared"
    os.link(remote, shared)
    assert inspect().returncode != 0
    remote.unlink()
    remote.symlink_to(shared)
    assert inspect().returncode != 0
