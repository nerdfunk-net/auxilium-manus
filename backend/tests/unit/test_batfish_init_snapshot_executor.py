"""Tests for batfish-init-snapshot executor."""

from __future__ import annotations

import unittest
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from _git_helpers import acheckout_of

from models.workflow_context import DeviceContext, DeviceStatus, WorkflowContext
from services.artifacts import InMemoryArtifactService
from services.batfish.common.exceptions import BatfishAPIError
from services.batfish.credentials import BatfishConnection
from workflow_steps.batfish_init_snapshot.executor import execute

_CONFIG_SERVICE_TARGET = "workflow_steps.common.batfish_context.BatfishSourceConfigService"
_SERVICE_FACTORY_TARGET = "workflow_steps.batfish_init_snapshot.executor.service_factory"
_OBJECT_SESSION_TARGET = "workflow_steps.common.run_session.object_session"
_LOAD_GIT_REPOSITORY_TARGET = "workflow_steps.batfish_init_snapshot.executor.load_git_repository"
_CLONE_OR_PULL_TARGET = "workflow_steps.batfish_init_snapshot.executor.agit_checkout"
_COLLECT_GIT_SOURCE_FILES_TARGET = (
    "workflow_steps.batfish_init_snapshot.executor.collect_git_source_files"
)
_COPY_GIT_SOURCE_FILES_TARGET = (
    "workflow_steps.batfish_init_snapshot.executor.copy_git_source_files_into"
)


async def _device_with_running_config(
    artifact_service: InMemoryArtifactService,
    device_id: str = "device-1",
    text: str = "hostname R1\n",
) -> DeviceContext:
    ref = await artifact_service.store(
        content=text, kind="running_config", device_id=device_id, run_id="1"
    )
    return DeviceContext(
        id=device_id,
        name=device_id,
        hostname=device_id,
        running_config_ref=ref,
        status=DeviceStatus.OK,
    )


def _device_without_running_config(device_id: str = "device-2") -> DeviceContext:
    return DeviceContext(id=device_id, name=device_id, hostname=device_id, status=DeviceStatus.OK)


class BatfishInitSnapshotExecutorTests(unittest.IsolatedAsyncioTestCase):
    def _run_mock(self) -> MagicMock:
        run = MagicMock()
        run.id = 42
        return run

    async def test_happy_path_stores_snapshot_metadata(self) -> None:
        artifact_service = InMemoryArtifactService()
        device = await _device_with_running_config(artifact_service)
        run = self._run_mock()
        db = MagicMock()

        with (
            patch(_OBJECT_SESSION_TARGET, return_value=db),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET) as service_factory_mock,
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            batfish = MagicMock()
            batfish.init_snapshot = AsyncMock(return_value="run-42")
            batfish.list_snapshots_with_metadata = AsyncMock(return_value=[])
            service_factory_mock.get_batfish_app_service.return_value = batfish

            outcomes = await execute(
                config={"batfish_source_id": "lab-batfish", "retain_snapshots": 5},
                context=WorkflowContext(
                    run_id="run-uuid-1", workflow_id="7", devices={"device-1": device}
                ),
                run=run,
                artifact_service=artifact_service,
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0].name, "success")
        batfish.init_snapshot.assert_called_once()
        _, kwargs = batfish.init_snapshot.call_args
        self.assertEqual(kwargs["batfish_network"], "manus-workflow-7")
        self.assertEqual(kwargs["snapshot_name"], "run-42-node-1")

        stored = outcomes[0].context.metadata["batfish"]
        self.assertEqual(stored["network"], "manus-workflow-7")
        self.assertEqual(stored["snapshot"], "run-42-node-1")
        self.assertEqual(stored["host"], "batfish")
        self.assertEqual(stored["port"], 9996)

    async def _run_two_devices(self, config: dict):
        artifact_service = InMemoryArtifactService()
        good_device = await _device_with_running_config(artifact_service, device_id="device-1")
        bad_device = _device_without_running_config(device_id="device-2")
        run = self._run_mock()

        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET) as service_factory_mock,
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            batfish = MagicMock()
            batfish.init_snapshot = AsyncMock(return_value="run-42")
            batfish.list_snapshots_with_metadata = AsyncMock(return_value=[])
            service_factory_mock.get_batfish_app_service.return_value = batfish
            try:
                outcomes = await execute(
                    config=config,
                    context=WorkflowContext(
                        run_id="run-uuid-1",
                        workflow_id="7",
                        devices={"device-1": good_device, "device-2": bad_device},
                    ),
                    run=run,
                    artifact_service=artifact_service,
                    node_id="node-1",
                    device_sessions=MagicMock(),
                )
            except ValueError:
                return None, batfish
        return outcomes, batfish

    async def test_missing_running_config_fails_by_default(self) -> None:
        outcomes, batfish = await self._run_two_devices({"batfish_source_id": "lab-batfish"})
        self.assertIsNone(outcomes)  # ValueError: the snapshot would not describe the network
        batfish.init_snapshot.assert_not_called()

    async def test_allow_partial_snapshot_routes_skipped_devices_to_failure(self) -> None:
        outcomes, batfish = await self._run_two_devices(
            {"batfish_source_id": "lab-batfish", "allow_partial_snapshot": True}
        )
        by_name = {o.name: o for o in outcomes}
        self.assertEqual(list(by_name["success"].context.devices), ["device-1"])
        failed = by_name["failure"].context.devices["device-2"]
        self.assertEqual(failed.errors[-1].code, "running_config_missing")
        self.assertEqual(failed.errors[-1].failure.kind, "not_found")
        self.assertIn("1 skipped", by_name["success"].summary or "")
        batfish.init_snapshot.assert_awaited_once()

    async def test_all_devices_without_running_config_raises_runtime_error(self) -> None:
        run = self._run_mock()
        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET),
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            with self.assertRaises(RuntimeError):
                await execute(
                    config={"batfish_source_id": "lab-batfish"},
                    context=WorkflowContext(
                        run_id="run-uuid-1",
                        workflow_id="7",
                        devices={"device-2": _device_without_running_config()},
                    ),
                    run=run,
                    artifact_service=InMemoryArtifactService(),
                    node_id="node-1",
                    device_sessions=MagicMock(),
                )

    async def test_missing_batfish_source_id_raises_value_error(self) -> None:
        run = self._run_mock()
        artifact_service = InMemoryArtifactService()
        device = await _device_with_running_config(artifact_service)
        with self.assertRaises(ValueError):
            await execute(
                config={},
                context=WorkflowContext(
                    run_id="run-uuid-1", workflow_id="7", devices={"device-1": device}
                ),
                run=run,
                artifact_service=artifact_service,
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_retention_sweep_deletes_oldest_by_timestamp_not_name(self) -> None:
        artifact_service = InMemoryArtifactService()
        device = await _device_with_running_config(artifact_service)
        run = self._run_mock()

        # Deliberately out of lexical-name order: "run-9" is newer than "run-10"
        # by timestamp, so a name-sort would wrongly delete "run-10" instead.
        entries = [
            {"name": "run-10", "metadata": {"creationTimestamp": "2026-09-12T10:00:00.000Z"}},
            {"name": "run-9", "metadata": {"creationTimestamp": "2026-09-12T12:00:00.000Z"}},
            {"name": "run-42", "metadata": {"creationTimestamp": "2026-09-12T14:00:00.000Z"}},
        ]

        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET) as service_factory_mock,
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            batfish = MagicMock()
            batfish.init_snapshot = AsyncMock(return_value="run-42")
            batfish.list_snapshots_with_metadata = AsyncMock(return_value=entries)
            batfish.delete_snapshot = AsyncMock()
            service_factory_mock.get_batfish_app_service.return_value = batfish

            await execute(
                config={"batfish_source_id": "lab-batfish", "retain_snapshots": 2},
                context=WorkflowContext(
                    run_id="run-uuid-1", workflow_id="7", devices={"device-1": device}
                ),
                run=run,
                artifact_service=artifact_service,
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        batfish.delete_snapshot.assert_called_once()
        _, kwargs = batfish.delete_snapshot.call_args
        self.assertEqual(kwargs["snapshot_name"], "run-10")

    async def _execute_with_entries(
        self, entries: list[dict], *, active: set[int], node_id: str, retain: object = 1
    ):
        artifact_service = InMemoryArtifactService()
        device = await _device_with_running_config(artifact_service)
        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET) as service_factory_mock,
            patch("workflow_steps.batfish_init_snapshot.executor.RunRepository") as run_repo_cls,
        ):
            run_repo_cls.return_value.list_active_run_ids.return_value = active
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            batfish = MagicMock()
            batfish.init_snapshot = AsyncMock(return_value="x")
            batfish.list_snapshots_with_metadata = AsyncMock(return_value=entries)
            batfish.delete_snapshot = AsyncMock()
            service_factory_mock.get_batfish_app_service.return_value = batfish
            await execute(
                config={"batfish_source_id": "lab-batfish", "retain_snapshots": retain},
                context=WorkflowContext(
                    run_id="run-uuid-1", workflow_id="7", devices={"device-1": device}
                ),
                run=self._run_mock(),
                artifact_service=artifact_service,
                node_id=node_id,
                device_sessions=MagicMock(),
            )
        return batfish

    async def test_two_init_steps_in_one_run_keep_both_snapshots(self) -> None:
        first = await self._execute_with_entries([], active=set(), node_id="init-before")
        second = await self._execute_with_entries([], active=set(), node_id="init-after")
        self.assertEqual(
            first.init_snapshot.call_args.kwargs["snapshot_name"], "run-42-init-before"
        )
        self.assertEqual(
            second.init_snapshot.call_args.kwargs["snapshot_name"], "run-42-init-after"
        )

    async def test_a_blank_retain_snapshots_keeps_the_default_five(self) -> None:
        """W1-06: blank used to mean 0 (keep all); the panel shows 5 and get_config says 5."""
        entries = [
            {"name": f"run-{n}-n", "metadata": {"creationTimestamp": f"2026-09-12T1{n}:00:00.000Z"}}
            for n in range(7)
        ]
        batfish = await self._execute_with_entries(entries, active=set(), node_id="n", retain="")
        deleted = [c.kwargs["snapshot_name"] for c in batfish.delete_snapshot.await_args_list]
        self.assertEqual(deleted, ["run-0-n", "run-1-n"])

    async def test_sweep_never_deletes_the_baseline(self) -> None:
        entries = [
            {"name": name, "metadata": {"creationTimestamp": f"2026-09-12T1{i}:00:00Z"}}
            for i, name in enumerate(["run-1", "run-2", "run-3"])
        ]
        with patch(
            "workflow_steps.batfish_init_snapshot.executor.BatfishBaselineService"
        ) as baselines:
            baselines.return_value.protected_snapshots.return_value = {"run-1"}
            batfish = await self._execute_with_entries(entries, active=set(), node_id="n")
        deleted = [c.kwargs["snapshot_name"] for c in batfish.delete_snapshot.call_args_list]
        self.assertEqual(deleted, ["run-2"])

    async def test_sweep_never_deletes_snapshot_of_active_run(self) -> None:
        entries = [
            {"name": "run-7-n", "metadata": {"creationTimestamp": "2026-09-12T10:00:00.000Z"}},
            {"name": "run-8-n", "metadata": {"creationTimestamp": "2026-09-12T11:00:00.000Z"}},
            {"name": "run-42-n", "metadata": {"creationTimestamp": "2026-09-12T14:00:00.000Z"}},
        ]
        batfish = await self._execute_with_entries(entries, active={7, 42}, node_id="n")
        deleted = [c.kwargs["snapshot_name"] for c in batfish.delete_snapshot.await_args_list]
        self.assertEqual(deleted, ["run-8-n"])

    async def test_retention_sweep_failure_is_swallowed(self) -> None:
        artifact_service = InMemoryArtifactService()
        device = await _device_with_running_config(artifact_service)
        run = self._run_mock()

        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET) as service_factory_mock,
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            batfish = MagicMock()
            batfish.init_snapshot = AsyncMock(return_value="run-42")
            batfish.list_snapshots_with_metadata = AsyncMock(
                side_effect=BatfishAPIError("coordinator unreachable")
            )
            service_factory_mock.get_batfish_app_service.return_value = batfish

            outcomes = await execute(
                config={"batfish_source_id": "lab-batfish", "retain_snapshots": 2},
                context=WorkflowContext(
                    run_id="run-uuid-1", workflow_id="7", devices={"device-1": device}
                ),
                run=run,
                artifact_service=artifact_service,
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(outcomes[0].name, "success")


class BatfishInitSnapshotGitModeTests(unittest.IsolatedAsyncioTestCase):
    def _run_mock(self) -> MagicMock:
        run = MagicMock()
        run.id = 42
        return run

    @contextmanager
    def _patch_git_helpers(self, matched_files: list[Any]):
        with (
            patch(_LOAD_GIT_REPOSITORY_TARGET, return_value={"id": 3, "name": "configs"}),
            patch(_CLONE_OR_PULL_TARGET, return_value=acheckout_of(Path("/tmp/fake-repo"))),
            patch(_COLLECT_GIT_SOURCE_FILES_TARGET, return_value=matched_files),
            patch(_COPY_GIT_SOURCE_FILES_TARGET),
        ):
            yield

    async def test_git_mode_devices_empty_is_not_an_error(self) -> None:
        run = self._run_mock()
        matched = [Path("/tmp/fake-repo/r1.cfg"), Path("/tmp/fake-repo/r2.cfg")]

        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET) as service_factory_mock,
            self._patch_git_helpers(matched),
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            batfish = MagicMock()
            batfish.init_snapshot = AsyncMock(return_value="run-42")
            batfish.list_snapshots_with_metadata = AsyncMock(return_value=[])
            service_factory_mock.get_batfish_app_service.return_value = batfish

            outcomes = await execute(
                config={
                    "batfish_source_id": "prod-batfish",
                    "config_source": "git",
                    "git_repository_id": 3,
                    "glob_pattern": "**/*.running.cfg",
                },
                context=WorkflowContext(run_id="run-uuid-1", workflow_id="7"),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(outcomes[0].name, "success")
        self.assertIn("2 config file(s) from git", outcomes[0].summary or "")

    async def test_git_mode_ignores_populated_devices(self) -> None:
        run = self._run_mock()
        artifact_service = InMemoryArtifactService()
        device = await _device_with_running_config(artifact_service)
        matched = [Path("/tmp/fake-repo/r1.cfg")]

        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET) as service_factory_mock,
            self._patch_git_helpers(matched),
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            batfish = MagicMock()
            batfish.init_snapshot = AsyncMock(return_value="run-42")
            batfish.list_snapshots_with_metadata = AsyncMock(return_value=[])
            service_factory_mock.get_batfish_app_service.return_value = batfish

            outcomes = await execute(
                config={
                    "batfish_source_id": "prod-batfish",
                    "config_source": "git",
                    "git_repository_id": 3,
                    "glob_pattern": "**/*.running.cfg",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1", workflow_id="7", devices={"device-1": device}
                ),
                run=run,
                artifact_service=artifact_service,
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(outcomes[0].name, "success")
        self.assertIn("1 config file(s) from git", outcomes[0].summary or "")

    async def test_git_mode_happy_path_calls_init_snapshot_with_expected_kwargs(self) -> None:
        run = self._run_mock()
        matched = [Path("/tmp/fake-repo/r1.cfg")]

        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET) as service_factory_mock,
            self._patch_git_helpers(matched),
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            batfish = MagicMock()
            batfish.init_snapshot = AsyncMock(return_value="run-42")
            batfish.list_snapshots_with_metadata = AsyncMock(return_value=[])
            service_factory_mock.get_batfish_app_service.return_value = batfish

            await execute(
                config={
                    "batfish_source_id": "prod-batfish",
                    "config_source": "git",
                    "git_repository_id": 3,
                    "glob_pattern": "**/*.running.cfg",
                    "network_name": "manus-production",
                },
                context=WorkflowContext(run_id="run-uuid-1", workflow_id="7"),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        batfish.init_snapshot.assert_called_once()
        _, kwargs = batfish.init_snapshot.call_args
        self.assertEqual(kwargs["batfish_network"], "manus-production")
        self.assertEqual(kwargs["snapshot_name"], "run-42-node-1")

    async def test_git_mode_missing_git_repository_id_raises_value_error(self) -> None:
        run = self._run_mock()
        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET),
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            with self.assertRaises(ValueError):
                await execute(
                    config={
                        "batfish_source_id": "prod-batfish",
                        "config_source": "git",
                        "glob_pattern": "**/*.running.cfg",
                    },
                    context=WorkflowContext(run_id="run-uuid-1", workflow_id="7"),
                    run=run,
                    artifact_service=InMemoryArtifactService(),
                    node_id="node-1",
                    device_sessions=MagicMock(),
                )

    async def test_git_mode_missing_glob_pattern_raises_value_error(self) -> None:
        run = self._run_mock()
        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET),
            patch(_LOAD_GIT_REPOSITORY_TARGET, return_value={"id": 3}),
            patch(_CLONE_OR_PULL_TARGET, return_value=acheckout_of(Path("/tmp/fake-repo"))),
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            with self.assertRaises(ValueError):
                await execute(
                    config={
                        "batfish_source_id": "prod-batfish",
                        "config_source": "git",
                        "git_repository_id": 3,
                    },
                    context=WorkflowContext(run_id="run-uuid-1", workflow_id="7"),
                    run=run,
                    artifact_service=InMemoryArtifactService(),
                    node_id="node-1",
                    device_sessions=MagicMock(),
                )

    async def test_network_name_override_used_verbatim_in_live_mode(self) -> None:
        artifact_service = InMemoryArtifactService()
        device = await _device_with_running_config(artifact_service)
        run = self._run_mock()

        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET) as service_factory_mock,
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            batfish = MagicMock()
            batfish.init_snapshot = AsyncMock(return_value="run-42")
            batfish.list_snapshots_with_metadata = AsyncMock(return_value=[])
            service_factory_mock.get_batfish_app_service.return_value = batfish

            outcomes = await execute(
                config={"batfish_source_id": "lab-batfish", "network_name": "manus-production"},
                context=WorkflowContext(
                    run_id="run-uuid-1", workflow_id="7", devices={"device-1": device}
                ),
                run=run,
                artifact_service=artifact_service,
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        _, kwargs = batfish.init_snapshot.call_args
        self.assertEqual(kwargs["batfish_network"], "manus-production")
        self.assertEqual(outcomes[0].context.metadata["batfish"]["network"], "manus-production")

    async def _run_with_network(
        self, *, network_name: str | None, workflow_id: str = "7", device_id: str = "device-1"
    ):
        artifact_service = InMemoryArtifactService()
        device = await _device_with_running_config(artifact_service, device_id=device_id)
        config: dict[str, Any] = {"batfish_source_id": "lab-batfish"}
        if network_name is not None:
            config["network_name"] = network_name
        written: list[str] = []
        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET) as service_factory_mock,
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            batfish = MagicMock()

            async def _init(_connection, *, snapshot_dir, **_kw):
                written.extend(sorted(p.name for p in Path(snapshot_dir).rglob("*.cfg")))
                return "run-42"

            batfish.init_snapshot = AsyncMock(side_effect=_init)
            batfish.list_snapshots_with_metadata = AsyncMock(return_value=[])
            service_factory_mock.get_batfish_app_service.return_value = batfish
            outcomes = await execute(
                config=config,
                context=WorkflowContext(
                    run_id="run-uuid-1", workflow_id=workflow_id, devices={device_id: device}
                ),
                run=self._run_mock(),
                artifact_service=artifact_service,
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        return outcomes, batfish, written

    async def test_refuses_other_workflows_default_network(self) -> None:
        with self.assertRaisesRegex(ValueError, "default network of workflow 8"):
            await self._run_with_network(network_name="manus-workflow-8")

    async def test_allows_own_default_network_name(self) -> None:
        _, batfish, _ = await self._run_with_network(network_name="manus-workflow-7")
        self.assertEqual(
            batfish.init_snapshot.call_args.kwargs["batfish_network"], "manus-workflow-7"
        )

    async def test_allows_custom_shared_network(self) -> None:
        _, batfish, _ = await self._run_with_network(network_name="manus-workflow-staging")
        self.assertEqual(
            batfish.init_snapshot.call_args.kwargs["batfish_network"], "manus-workflow-staging"
        )

    async def test_device_id_with_slash_is_sanitised(self) -> None:
        _, _, written = await self._run_with_network(network_name=None, device_id="../evil/dev")
        self.assertEqual(len(written), 1)
        self.assertNotIn("/", written[0])
        self.assertNotIn("..", written[0])

    async def test_ids_that_sanitise_to_the_same_name_do_not_overwrite(self) -> None:
        artifact_service = InMemoryArtifactService()
        first = await _device_with_running_config(artifact_service, "a/b", "hostname ONE\n")
        second = await _device_with_running_config(artifact_service, "a_b", "hostname TWO\n")
        texts: list[str] = []
        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as config_service_cls,
            patch(_SERVICE_FACTORY_TARGET) as service_factory_mock,
        ):
            config_service_cls.return_value.resolve_connection.return_value = BatfishConnection(
                host="batfish", port=9996
            )
            batfish = MagicMock()

            async def _init(_connection, *, snapshot_dir, **_kw):
                texts.extend(p.read_text() for p in sorted(Path(snapshot_dir).rglob("*.cfg")))
                return "run-42"

            batfish.init_snapshot = AsyncMock(side_effect=_init)
            batfish.list_snapshots_with_metadata = AsyncMock(return_value=[])
            service_factory_mock.get_batfish_app_service.return_value = batfish
            await execute(
                config={"batfish_source_id": "lab-batfish"},
                context=WorkflowContext(
                    run_id="r", workflow_id="7", devices={"a/b": first, "a_b": second}
                ),
                run=self._run_mock(),
                artifact_service=artifact_service,
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        self.assertEqual(sorted(texts), ["hostname ONE\n", "hostname TWO\n"])

    async def test_leading_zero_default_name_is_treated_as_same_workflow_number(self) -> None:
        _, batfish, _ = await self._run_with_network(network_name="manus-workflow-07")
        self.assertEqual(
            batfish.init_snapshot.call_args.kwargs["batfish_network"], "manus-workflow-07"
        )

    async def test_invalid_config_source_raises_value_error(self) -> None:
        run = self._run_mock()
        with self.assertRaises(ValueError):
            await execute(
                config={"batfish_source_id": "lab-batfish", "config_source": "bogus"},
                context=WorkflowContext(run_id="run-uuid-1", workflow_id="7"),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )


if __name__ == "__main__":
    unittest.main()


class UnknownSourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_an_unknown_source_is_a_configuration_error(self) -> None:
        from services.batfish.source_config_service import BatfishSourceNotFoundError

        with (
            patch(_OBJECT_SESSION_TARGET, return_value=MagicMock()),
            patch(_CONFIG_SERVICE_TARGET) as service_cls,
        ):
            service_cls.return_value.resolve_connection.side_effect = BatfishSourceNotFoundError(
                "gone"
            )
            with self.assertRaises(ValueError) as caught:
                await execute(
                    config={"batfish_source_id": "lab", "snapshot_source": "device_configs"},
                    context=WorkflowContext(
                        run_id="r",
                        workflow_id="1",
                        devices={"d": DeviceContext(id="d", name="d", hostname="d")},
                    ),
                    run=MagicMock(id=1, run_inputs={}),
                    artifact_service=MagicMock(),
                    node_id="n",
                    device_sessions=MagicMock(),
                )
        self.assertIn("batfish-init-snapshot", str(caught.exception))
        self.assertIn("'lab'", str(caught.exception))
