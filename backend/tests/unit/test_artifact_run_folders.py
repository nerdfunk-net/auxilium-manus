"""Artifacts live in one folder per run, so deleting a run never reads other runs' files."""

from __future__ import annotations

import asyncio
import json
import time
from functools import wraps
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from routers.workflow_runs import get_run_artifact
from services.artifacts import ArtifactNotFoundError, FilesystemArtifactService
from services.artifacts.artifact_id import ARTIFACT_ID_PATTERN, new_artifact_id, run_folder_of

RUN = str(uuid4())
OTHER = str(uuid4())
LATER = 7200


def _sync(test):
    @wraps(test)
    def run(*args, **kwargs):
        asyncio.run(test(*args, **kwargs))

    return run


async def _store(service: FilesystemArtifactService, run_id: str = RUN, content: str = "cfg"):
    return await service.store(content=content, kind="running_config", device_id="d", run_id=run_id)


def _legacy(base: Path, run_id: str) -> str:
    artifact_id = str(uuid4())
    meta = {"artifact_id": artifact_id, "run_id": run_id, "kind": "running_config"}
    (base / "artifacts" / f"{artifact_id}.meta.json").write_text(json.dumps(meta))
    (base / "artifacts" / f"{artifact_id}.content").write_text("old")
    return artifact_id


@_sync
async def test_files_are_written_into_the_folder_of_the_run(tmp_path: Path) -> None:
    service = FilesystemArtifactService(tmp_path)
    ref = await _store(service)

    folder = tmp_path / "artifacts" / RUN
    assert sorted(p.name for p in folder.iterdir()) == [
        f"{ref.artifact_id}.content",
        f"{ref.artifact_id}.meta.json",
    ]
    assert await service.resolve(ref) == "cfg"
    assert service.get_for_run(run_uuid=RUN, artifact_id=ref.artifact_id)[1] == "cfg"


@_sync
async def test_id_fits_the_change_request_column_and_the_api_pattern(tmp_path: Path) -> None:
    ref = await _store(FilesystemArtifactService(tmp_path))

    assert len(ref.artifact_id) <= 64
    assert ARTIFACT_ID_PATTERN.fullmatch(ref.artifact_id)
    assert ARTIFACT_ID_PATTERN.fullmatch(str(uuid4()))
    assert not ARTIFACT_ID_PATTERN.fullmatch("../outside/x")


@_sync
async def test_a_stored_file_goes_into_the_run_folder(tmp_path: Path) -> None:
    service = FilesystemArtifactService(tmp_path)
    ref = await service.store_file(content=b"\x00pdf", kind="report", run_id=RUN)

    assert (tmp_path / "artifacts" / RUN / f"{ref.artifact_id}.content").is_file()
    assert await service.read_bytes(ref) == b"\x00pdf"


@_sync
async def test_an_old_flat_artifact_is_still_readable(tmp_path: Path) -> None:
    service = FilesystemArtifactService(tmp_path)
    artifact_id = _legacy(tmp_path, RUN)

    assert service.get_for_run(run_uuid=RUN, artifact_id=artifact_id)[1] == "old"


@_sync
async def test_deleting_a_run_reads_no_meta_and_leaves_other_runs(tmp_path: Path) -> None:
    service = FilesystemArtifactService(tmp_path)
    await _store(service)
    kept = await _store(service, OTHER)
    old = _legacy(tmp_path, RUN)

    with patch.object(service, "read_meta", side_effect=AssertionError("scanned")):
        assert service.delete_for_run(RUN) == 1

    assert not (tmp_path / "artifacts" / RUN).exists()
    assert await service.resolve(kept) == "cfg"
    # Old flat files are left to the retention sweep.
    assert service.read_meta(old) is not None


@pytest.mark.parametrize("run_id", ["", ".", "..", "../x", "a/b"])
@_sync
async def test_an_unsafe_run_id_is_never_a_folder(tmp_path: Path, run_id: str) -> None:
    service = FilesystemArtifactService(tmp_path)
    kept = await _store(service)

    with pytest.raises(ValueError):
        await _store(service, run_id)
    assert service.delete_for_run(run_id) == 0
    assert await service.resolve(kept) == "cfg"


@_sync
async def test_sweep_removes_orphan_folders_without_reading_them(tmp_path: Path) -> None:
    service = FilesystemArtifactService(tmp_path)
    live = await _store(service)
    await _store(service, OTHER)

    with patch.object(service, "read_meta", side_effect=AssertionError("scanned")):
        assert service.purge_orphaned({RUN}, now=time.time() + LATER) == 1

    assert not (tmp_path / "artifacts" / OTHER).exists()
    assert await service.resolve(live) == "cfg"


@_sync
async def test_sweep_keeps_a_young_folder_and_removes_old_flat_orphans(tmp_path: Path) -> None:
    service = FilesystemArtifactService(tmp_path)
    young = await _store(service)

    assert service.purge_orphaned(set()) == 0
    old = _legacy(tmp_path, OTHER)
    assert service.purge_orphaned({RUN}, now=time.time() + LATER) == 1
    assert service.read_meta(old) is None
    assert await service.resolve(young) == "cfg"


@_sync
async def test_a_symlinked_run_folder_is_not_followed(tmp_path: Path) -> None:
    service = FilesystemArtifactService(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    artifact_id = f"{RUN.replace('-', '')}.{'0' * 16}"
    (outside / f"{artifact_id}.content").write_text("secret")
    (tmp_path / "artifacts" / RUN).symlink_to(outside)

    with pytest.raises(ArtifactNotFoundError):
        service.read_content(artifact_id)
    assert service.delete_for_run(RUN) == 0
    assert service.purge_orphaned(set(), now=time.time() + LATER) == 0
    assert (outside / f"{artifact_id}.content").is_file()


@_sync
async def test_upper_case_ids_of_both_shapes_are_accepted(tmp_path: Path) -> None:
    ref = await _store(FilesystemArtifactService(tmp_path))

    assert ARTIFACT_ID_PATTERN.fullmatch(ref.artifact_id.upper())
    assert ARTIFACT_ID_PATTERN.fullmatch(str(uuid4()).upper())


@pytest.mark.parametrize(
    "run_id",
    [RUN, RUN.upper(), "run-a", "0123456789abcdef-0123456789abcdef"],
)
def test_an_id_always_leads_back_to_the_folder_of_its_run(run_id: str) -> None:
    assert run_folder_of(new_artifact_id(run_id)) == run_id


def test_a_run_id_that_would_name_another_folder_is_refused() -> None:
    with pytest.raises(ValueError):
        new_artifact_id(RUN.replace("-", ""))


@_sync
async def test_sweep_leaves_a_folder_that_is_not_named_like_a_run(tmp_path: Path) -> None:
    service = FilesystemArtifactService(tmp_path)
    backup = tmp_path / "artifacts" / "manual-backup"
    backup.mkdir()

    assert service.purge_orphaned(set(), now=time.time() + LATER) == 0
    assert backup.is_dir()


@_sync
async def test_nothing_is_written_through_a_symlinked_run_folder(tmp_path: Path) -> None:
    service = FilesystemArtifactService(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "artifacts" / RUN).symlink_to(outside)

    with pytest.raises(ArtifactNotFoundError):
        await _store(service)
    assert list(outside.iterdir()) == []


def test_the_route_looks_an_upper_case_id_up_in_lower_case() -> None:
    service = MagicMock()

    get_run_artifact(1, RUN.upper(), current_user=MagicMock(id=7), service=service)

    service.get_run_artifact.assert_called_once_with(run_id=1, artifact_id=RUN, user_id=7)
