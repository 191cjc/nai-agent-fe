"""All backend tests must stay offline, including tests added later."""

import os
import shutil
import tempfile
from pathlib import Path

import httpx
import pytest

# Disk-store tests exercise the real 3 GiB free-space reserve, which a small /tmp tmpfs
# fails. Unless the caller chose TMPDIR, run every test in a private, disposable
# directory on the /var/tmp disk and remove it afterwards (operator rule).
DISK_TMP_ROOT = Path("/var/tmp")
_owned_tmp: str | None = None


def pytest_configure(config: pytest.Config) -> None:
    global _owned_tmp
    if os.environ.get("TMPDIR") or not DISK_TMP_ROOT.is_dir():
        return
    _owned_tmp = tempfile.mkdtemp(prefix="novelai-api-tests-", dir=DISK_TMP_ROOT)
    os.environ["TMPDIR"] = _owned_tmp
    tempfile.tempdir = _owned_tmp


def pytest_unconfigure(config: pytest.Config) -> None:
    global _owned_tmp
    if _owned_tmp is not None:
        shutil.rmtree(_owned_tmp, ignore_errors=True)
        os.environ.pop("TMPDIR", None)
        tempfile.tempdir = None
        _owned_tmp = None


@pytest.fixture(autouse=True)
def no_live_http(monkeypatch: pytest.MonkeyPatch) -> None:
    def reject(*_args, **_kwargs):
        raise AssertionError("Live HTTP requests are forbidden in automated tests")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reject)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reject)
