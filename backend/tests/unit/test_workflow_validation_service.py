"""Tests for services/workflow/workflow_validation_service.py — Tiers 1-3, see
doc/ai_collaboration/VALIDATION_PLAN.md. Tier 2's external resolvers
(CredentialManager, load_git_repository) are mocked at the module boundary —
they have their own test coverage elsewhere; this file only tests that this
service calls them correctly and turns a failure into a finding."""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import MagicMock, patch

from models.plugins import (
    PluginDefinition,
    PluginIOField,
    PluginMetadata,
    PluginRegistry,
    PluginStepOutcome,
)
from services.workflow.workflow_validation_service import WorkflowValidationService


def _registry(*plugins: PluginDefinition) -> PluginRegistry:
    return PluginRegistry(schema_version=1, plugins=list(plugins))


def _plugin(
    plugin_id: str,
    *,
    required_fields: list[str] | None = None,
    optional_fields: list[str] | None = None,
    field_defaults: dict[str, Any] | None = None,
    artifact_type: str = "generic",
    requires: list[str] | None = None,
    produces: list[str] | None = None,
    consumes: list[str] | None = None,
    requires_parsed: list[str] | None = None,
    produces_parsed: list[str] | None = None,
    outcomes: list[str] | None = None,
) -> PluginDefinition:
    defaults = field_defaults or {}
    fields = [
        PluginIOField(
            name=name,
            description=name,
            data_type="string",
            required=True,
            default=defaults.get(name),
        )
        for name in required_fields or []
    ] + [
        PluginIOField(
            name=name,
            description=name,
            data_type="string",
            required=False,
            default=defaults.get(name),
        )
        for name in optional_fields or []
    ]
    return PluginDefinition(
        id=plugin_id,
        name=plugin_id,
        overview="test",
        description="test",
        artifact_type=artifact_type,
        directory=plugin_id,
        requires=requires or [],
        produces=produces or [],
        consumes=consumes or [],
        requires_parsed=requires_parsed or [],
        produces_parsed=produces_parsed or [],
        outcomes=[PluginStepOutcome(name=name) for name in outcomes or []],
        metadata=PluginMetadata(configuration_input=fields),
    )


def _node(node_id: str, kind: str, plugin_config: dict | None = None) -> dict:
    return {"id": node_id, "data": {"kind": kind, "pluginConfig": plugin_config or {}}}


_FILTER_WITH_CONDITION = {
    "id": "root",
    "logic": "AND",
    "negate": False,
    "items": [{"id": "1", "field": "name", "operator": "contains", "value": "lab"}],
}
_EMPTY_FILTER = {"id": "root", "logic": "AND", "negate": False, "items": []}


def _edge(source: str, target: str, source_handle: str = "success") -> dict:
    return {
        "id": f"{source}->{target}",
        "source": source,
        "target": target,
        "sourceHandle": source_handle,
        "targetHandle": "input",
    }


class _FakePluginRegistryService:
    """Duck-types the two PluginRegistryService methods WorkflowValidationService
    actually calls — no PluginRepository/on-disk registry.yaml needed for tests."""

    def __init__(
        self, registry: PluginRegistry, config_by_plugin_id: dict[str, dict[str, Any]] | None = None
    ) -> None:
        self._registry = registry
        self._config_by_plugin_id = config_by_plugin_id or {}

    def get_registry(self) -> PluginRegistry:
        return self._registry

    def get_plugin_config(self, plugin_id: str) -> dict[str, Any]:
        return self._config_by_plugin_id.get(plugin_id, {})


def _service(
    registry: PluginRegistry, config_by_plugin_id: dict[str, dict[str, Any]] | None = None
) -> WorkflowValidationService:
    svc = WorkflowValidationService(
        MagicMock(), _FakePluginRegistryService(registry, config_by_plugin_id)
    )
    svc._settings_repo = MagicMock()
    return svc


class Tier1SchemaTests(unittest.TestCase):
    def test_unknown_step_kind_is_an_error(self) -> None:
        svc = _service(_registry())
        result = svc.validate([_node("n1", "not-a-real-step", {})], acting_user_id=None)

        self.assertTrue(result.has_errors)
        self.assertEqual(result.findings[0].code, "unknown_step_kind")

    def test_missing_required_field_is_an_error(self) -> None:
        registry = _registry(_plugin("run-command", required_fields=["command"]))
        svc = _service(registry)

        result = svc.validate([_node("n1", "run-command", {})], acting_user_id=None)

        self.assertTrue(result.has_errors)
        self.assertEqual(result.findings[0].code, "missing_required_field")
        self.assertEqual(result.findings[0].tier, 1)

    def test_blank_string_required_field_is_an_error(self) -> None:
        registry = _registry(_plugin("run-command", required_fields=["command"]))
        svc = _service(registry)

        result = svc.validate([_node("n1", "run-command", {"command": "   "})], acting_user_id=None)

        self.assertTrue(result.has_errors)

    def test_present_required_field_produces_no_findings(self) -> None:
        registry = _registry(_plugin("run-command", required_fields=["command"]))
        svc = _service(registry)

        result = svc.validate(
            [_node("n1", "run-command", {"command": "show version"})], acting_user_id=None
        )

        self.assertEqual(result.findings, [])
        self.assertFalse(result.has_errors)

    def test_missing_optional_field_produces_no_findings(self) -> None:
        registry = _registry(
            _plugin("run-command", required_fields=[], optional_fields=["timeout"])
        )
        svc = _service(registry)

        result = svc.validate([_node("n1", "run-command", {})], acting_user_id=None)

        self.assertEqual(result.findings, [])

    def test_required_field_with_registry_default_is_not_an_error(self) -> None:
        """A required field the registry itself declares a non-blank
        `default:` for is never 'missing' — the step falls back to it."""
        registry = _registry(
            _plugin(
                "parse-cisco-config",
                required_fields=["output_key"],
                field_defaults={"output_key": "cisco_config"},
            )
        )
        svc = _service(registry)

        result = svc.validate([_node("n1", "parse-cisco-config", {})], acting_user_id=None)

        self.assertEqual(result.findings, [])

    def test_required_field_with_config_py_default_is_not_an_error(self) -> None:
        """Same as above, but the default lives in the step's config.py
        get_config() rather than registry.yaml's `default:` — this is how
        most steps' defaults are actually declared today."""
        registry = _registry(_plugin("parse-cisco-config", required_fields=["output_key"]))
        svc = _service(registry, {"parse-cisco-config": {"output_key": "cisco_config"}})

        result = svc.validate([_node("n1", "parse-cisco-config", {})], acting_user_id=None)

        self.assertEqual(result.findings, [])

    def test_required_field_with_blank_config_py_default_is_still_an_error(self) -> None:
        """A config.py default of "" or None doesn't actually provide a
        fallback value — the field is genuinely still missing."""
        registry = _registry(_plugin("run-command", required_fields=["command"]))
        svc = _service(registry, {"run-command": {"command": ""}})

        result = svc.validate([_node("n1", "run-command", {})], acting_user_id=None)

        self.assertTrue(result.has_errors)
        self.assertEqual(result.findings[0].code, "missing_required_field")

    def test_config_py_default_lookup_is_memoized_per_plugin_id(self) -> None:
        """get_plugin_config dynamically imports a config.py module — don't
        pay that cost once per node for a workflow with many nodes of the
        same kind."""
        registry = _registry(_plugin("run-command", required_fields=["command"]))
        get_plugin_config = MagicMock(return_value={"command": "show version"})
        svc = _service(registry)
        svc._plugin_registry_service.get_plugin_config = get_plugin_config

        svc.validate(
            [_node("n1", "run-command", {}), _node("n2", "run-command", {})],
            acting_user_id=None,
        )

        get_plugin_config.assert_called_once_with("run-command")


def _credential(name: str, cred_type: str, *, visibility: str = "global", status: str = "active"):
    return {"name": name, "type": cred_type, "visibility": visibility, "status": status}


def _gnode(node_id: str, kind: str = "step", **extra: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"kind": kind, "pluginConfig": extra.pop("config", {})}
    data.update(extra)
    return {"id": node_id, "data": data}


def _gedge(source: str, target: str) -> dict[str, Any]:
    return {"source": source, "target": target}


class GraphTopologyFindingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = _service(_registry(_plugin("step"), _plugin("fan-in")))

    def test_validate_reports_fan_out_topology_as_error(self) -> None:
        fan = {"fan_out": {"enabled": True, "mode": "per_device"}}
        nodes = [
            _gnode("A", config=fan),
            _gnode("X"),
            _gnode("B"),
            _gnode("B2"),
        ]
        edges = [_gedge("A", "X"), _gedge("B", "B2")]
        result = self.svc.validate(nodes, edges, acting_user_id=None)
        codes = [(f.code, f.node_id, f.severity) for f in result.findings]
        self.assertIn(("fan_out_topology_r1", "B2", "error"), codes)
        self.assertTrue(result.has_errors)

    def test_disabled_root_step_warns(self) -> None:
        nodes = [_gnode("A", disabled=True), _gnode("B")]
        result = self.svc.validate(nodes, [_gedge("A", "B")], acting_user_id=None)
        warnings = [f for f in result.findings if f.code == "disabled_root_step"]
        self.assertEqual([(f.node_id, f.severity) for f in warnings], [("A", "warning")])
        self.assertFalse(result.has_errors)

    def test_stop_here_diamond_warns(self) -> None:
        nodes = [_gnode("A"), _gnode("B"), _gnode("stop", "stop-here"), _gnode("C")]
        edges = [_gedge("A", "B"), _gedge("B", "C"), _gedge("A", "stop"), _gedge("stop", "C")]
        result = self.svc.validate(nodes, edges, acting_user_id=None)
        warned = [f.node_id for f in result.findings if f.code == "stop_here_cuts_shared_node"]
        self.assertEqual(warned, ["C"])


class DuplicateRenderKeyTests(unittest.TestCase):
    """W3a-15: two render steps on one path with the same output_key overwrite each other."""

    def setUp(self) -> None:
        self.svc = _service(
            _registry(
                _plugin("step"), _plugin("render-jinja-template", optional_fields=["output_key"])
            ),
            {"render-jinja-template": {"output_key": "device_config"}},
        )

    def _warned(self, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]):
        result = self.svc.validate(nodes, edges, acting_user_id=None)
        return [
            (f.node_id, f.severity, f.tier)
            for f in result.findings
            if f.code == "duplicate_render_output_key"
        ], result

    def _render(self, node_id: str, key: str | None = None, **extra: Any) -> dict[str, Any]:
        config = {"output_key": key} if key is not None else {}
        return _gnode(node_id, "render-jinja-template", config=config, **extra)

    def test_default_key_twice_on_one_path_warns_on_the_later_node(self) -> None:
        warned, result = self._warned(
            [self._render("R1"), self._render("R2")], [_gedge("R1", "R2")]
        )

        self.assertEqual(warned, [("R2", "warning", 1)])
        self.assertFalse(result.has_errors)

    def test_an_explicit_key_equal_to_the_default_counts_as_the_same_key(self) -> None:
        warned, _ = self._warned(
            [self._render("R1"), self._render("R2", "device_config")], [_gedge("R1", "R2")]
        )

        self.assertEqual([w[0] for w in warned], ["R2"])

    def test_a_key_with_surrounding_blanks_counts_as_the_same_key(self) -> None:
        warned, _ = self._warned(
            [self._render("R1", "k"), self._render("R2", " k ")], [_gedge("R1", "R2")]
        )

        self.assertEqual([w[0] for w in warned], ["R2"])

    def test_different_keys_do_not_warn(self) -> None:
        warned, _ = self._warned(
            [self._render("R1"), self._render("R2", "other")], [_gedge("R1", "R2")]
        )

        self.assertEqual(warned, [])

    def test_the_same_key_on_parallel_branches_does_not_warn(self) -> None:
        nodes = [_gnode("A"), self._render("R1"), self._render("R2")]
        warned, _ = self._warned(nodes, [_gedge("A", "R1"), _gedge("A", "R2")])

        self.assertEqual(warned, [])

    def test_the_warning_reaches_a_node_further_down_the_path(self) -> None:
        nodes = [self._render("R1"), _gnode("X"), self._render("R2")]
        warned, _ = self._warned(nodes, [_gedge("R1", "X"), _gedge("X", "R2")])

        self.assertEqual([w[0] for w in warned], ["R2"])

    def test_a_disabled_render_step_does_not_warn(self) -> None:
        warned, _ = self._warned(
            [self._render("R1", disabled=True), self._render("R2")], [_gedge("R1", "R2")]
        )

        self.assertEqual(warned, [])


class SharedSecretCredentialTests(unittest.TestCase):
    def _svc(self) -> WorkflowValidationService:
        return _service(
            _registry(
                _plugin("encrypt-attribute", optional_fields=["credential_reference", "algorithm"])
            )
        )

    def test_aes_without_credential_is_an_error(self) -> None:
        result = self._svc().validate([_node("n1", "encrypt-attribute", {})], acting_user_id=None)
        self.assertEqual([f.code for f in result.findings], ["missing_required_field"])

    def test_cisco_algorithm_needs_no_credential(self) -> None:
        for algo in ("cisco-type7", "cisco-type8", "cisco-type9"):
            result = self._svc().validate(
                [_node("n1", "encrypt-attribute", {"algorithm": algo})], acting_user_id=None
            )
            self.assertEqual(result.findings, [])


class ExpressionOnlySecretFieldTests(unittest.TestCase):
    _KINDS = ("add-to-ise", "update-ise-tacacs-key")

    def _validate(self, kind: str, new_key: str):
        svc = _service(_registry(_plugin(kind, required_fields=["new_key"])))
        return svc.validate([_node("n1", kind, {"new_key": new_key})], acting_user_id=None)

    def test_literal_new_key_is_a_tier1_error(self) -> None:
        for kind in self._KINDS:
            with self.subTest(kind=kind):
                result = self._validate(kind, "s3cr3t")
                self.assertEqual([f.code for f in result.findings], ["literal_secret_not_allowed"])
                self.assertEqual(result.findings[0].tier, 1)
                self.assertEqual(result.findings[0].severity, "error")
                self.assertNotIn("s3cr3t", result.findings[0].message)

    def test_default_fallback_is_a_tier1_error(self) -> None:
        for kind in self._KINDS:
            with self.subTest(kind=kind):
                result = self._validate(kind, "{tacacs.new_key | default('x')}")
                self.assertEqual([f.code for f in result.findings], ["literal_secret_not_allowed"])

    def test_expression_new_key_is_clean(self) -> None:
        for kind in self._KINDS:
            with self.subTest(kind=kind):
                self.assertEqual(self._validate(kind, "{tacacs.new_key}").findings, [])

    def test_blank_new_key_only_reports_missing_required_field(self) -> None:
        result = self._validate("add-to-ise", "")
        self.assertEqual([f.code for f in result.findings], ["missing_required_field"])

    def test_other_steps_are_not_affected(self) -> None:
        svc = _service(_registry(_plugin("run-command", required_fields=["new_key"])))
        result = svc.validate(
            [_node("n1", "run-command", {"new_key": "literal"})], acting_user_id=None
        )
        self.assertEqual(result.findings, [])


class Tier2ReferenceTests(unittest.TestCase):
    def test_credential_reference_not_found_is_an_error(self) -> None:
        registry = _registry(_plugin("run-command", required_fields=[]))
        svc = _service(registry)

        with patch(
            "services.workflow.workflow_validation_service.CredentialsService"
        ) as mock_service_cls:
            mock_service_cls.return_value.list_credentials.return_value = []
            result = svc.validate(
                [_node("n1", "run-command", {"credential_reference": "missing"})],
                acting_user_id=7,
            )

        self.assertTrue(result.has_errors)
        self.assertEqual(result.findings[0].code, "credential_reference_not_found")
        self.assertEqual(result.findings[0].tier, 2)

    def test_credential_reference_found_produces_no_findings(self) -> None:
        registry = _registry(_plugin("run-command", required_fields=[]))
        svc = _service(registry)

        with patch(
            "services.workflow.workflow_validation_service.CredentialsService"
        ) as mock_service_cls:
            mock_service_cls.return_value.list_credentials.return_value = [
                _credential("cisco - noc", "ssh")
            ]
            result = svc.validate(
                [_node("n1", "run-command", {"credential_reference": "cisco - noc"})],
                acting_user_id=7,
            )

        self.assertEqual(result.findings, [])

    def test_credential_wrong_type_is_an_error(self) -> None:
        registry = _registry(_plugin("run-command", required_fields=[]))
        svc = _service(registry)

        with patch(
            "services.workflow.workflow_validation_service.CredentialsService"
        ) as mock_service_cls:
            mock_service_cls.return_value.list_credentials.return_value = [
                _credential("token-cred", "generic")
            ]
            result = svc.validate(
                [_node("n1", "run-command", {"credential_reference": "token-cred"})],
                acting_user_id=7,
            )

        self.assertTrue(result.has_errors)
        self.assertEqual(result.findings[0].code, "credential_reference_wrong_type")

    def test_send_mail_accepts_generic_credential(self) -> None:
        # send-mail resolves via CredentialManager.generic_only(), so a Basic Auth
        # ("generic") credential must validate, not fall back to the ssh-only default.
        registry = _registry(_plugin("send-mail", required_fields=[]))
        svc = _service(registry)

        with patch(
            "services.workflow.workflow_validation_service.CredentialsService"
        ) as mock_service_cls:
            mock_service_cls.return_value.list_credentials.return_value = [
                _credential("mail", "generic")
            ]
            result = svc.validate(
                [_node("n1", "send-mail", {"credential_reference": "mail"})],
                acting_user_id=7,
            )

        self.assertFalse(result.has_errors)

    def _webhook_findings(self, config: dict, credentials: list) -> list[str]:
        svc = _service(_registry(_plugin("send-webhook", required_fields=[])))
        with patch(
            "services.workflow.workflow_validation_service.CredentialsService"
        ) as mock_service_cls:
            mock_service_cls.return_value.list_credentials.return_value = credentials
            result = svc.validate([_node("n1", "send-webhook", config)], acting_user_id=7)
        return [finding.code for finding in result.findings]

    def test_send_webhook_credential_type_follows_auth_type(self) -> None:
        cases = [
            ("basic", "generic", []),
            ("basic", "ssh", ["credential_reference_wrong_type"]),
            ("basic", "token", ["credential_reference_wrong_type"]),
            ("bearer", "token", []),
            ("bearer", "ssh", ["credential_reference_wrong_type"]),
            ("bearer", "generic", ["credential_reference_wrong_type"]),
            ("header", "token", []),
            ("header", "ssh", ["credential_reference_wrong_type"]),
        ]
        for auth_type, cred_type, expected in cases:
            with self.subTest(auth_type=auth_type, cred_type=cred_type):
                found = self._webhook_findings(
                    {"auth_type": auth_type, "credential_reference": "c"},
                    [_credential("c", cred_type)],
                )
                self.assertEqual(found, expected)

    def test_send_webhook_without_auth_ignores_a_left_over_credential_reference(self) -> None:
        for config in (
            {"credential_reference": "gone"},
            {"auth_type": "none", "credential_reference": "gone"},
        ):
            with self.subTest(config=config):
                self.assertEqual(self._webhook_findings(config, []), [])

    def test_send_webhook_missing_credential_is_still_reported(self) -> None:
        found = self._webhook_findings({"auth_type": "bearer", "credential_reference": "x"}, [])
        self.assertEqual(found, ["credential_reference_not_found"])

    def test_send_mail_ignores_a_legacy_credential_reference(self) -> None:
        registry = _registry(_plugin("send-mail", required_fields=[]))
        svc = _service(registry)

        with patch(
            "services.workflow.workflow_validation_service.CredentialsService"
        ) as mock_service_cls:
            mock_service_cls.return_value.list_credentials.return_value = [
                _credential("mail", "ssh")
            ]
            result = svc.validate(
                [_node("n1", "send-mail", {"credential_reference": "mail"})],
                acting_user_id=7,
            )

        self.assertFalse(result.has_errors)

    def test_legacy_send_mail_node_with_credential_and_security_none_is_valid(self) -> None:
        registry = _registry(_plugin("send-mail", required_fields=[]))
        svc = _service(registry)

        with patch(
            "services.workflow.workflow_validation_service.CredentialsService"
        ) as mock_service_cls:
            mock_service_cls.return_value.list_credentials.return_value = [
                _credential("mail", "generic")
            ]
            result = svc.validate(
                [
                    _node(
                        "n1",
                        "send-mail",
                        {"credential_reference": "mail", "security": "none"},
                    )
                ],
                acting_user_id=7,
            )

        # The step ignores both settings now (mail goes through Settings -> Mail).
        self.assertEqual(result.findings, [])

    def test_expired_credential_is_an_error(self) -> None:
        registry = _registry(_plugin("run-command", required_fields=[]))
        svc = _service(registry)

        with patch(
            "services.workflow.workflow_validation_service.CredentialsService"
        ) as mock_service_cls:
            mock_service_cls.return_value.list_credentials.return_value = [
                _credential("cisco - noc", "ssh", status="expired")
            ]
            result = svc.validate(
                [_node("n1", "run-command", {"credential_reference": "cisco - noc"})],
                acting_user_id=7,
            )

        self.assertTrue(result.has_errors)
        self.assertEqual(result.findings[0].code, "credential_reference_expired")

    def test_private_credential_preferred_over_global_of_same_name(self) -> None:
        registry = _registry(_plugin("run-command", required_fields=[]))
        svc = _service(registry)

        with patch(
            "services.workflow.workflow_validation_service.CredentialsService"
        ) as mock_service_cls:
            mock_service_cls.return_value.list_credentials.return_value = [
                _credential("shared", "generic", visibility="global"),
                _credential("shared", "ssh", visibility="private"),
            ]
            result = svc.validate(
                [_node("n1", "run-command", {"credential_reference": "shared"})],
                acting_user_id=7,
            )

        # If the global (wrong-type) match won instead of the private one,
        # this would be a wrong_type finding.
        self.assertEqual(result.findings, [])

    def test_shared_secret_step_kind_requires_shared_secret_type(self) -> None:
        registry = _registry(_plugin("encrypt-attribute", required_fields=[]))
        svc = _service(registry)

        with patch(
            "services.workflow.workflow_validation_service.CredentialsService"
        ) as mock_service_cls:
            mock_service_cls.return_value.list_credentials.return_value = [
                _credential("shared-secret", "shared_secret")
            ]
            result = svc.validate(
                [_node("n1", "encrypt-attribute", {"credential_reference": "shared-secret"})],
                acting_user_id=7,
            )

        self.assertEqual(result.findings, [])

    def test_validation_module_never_imports_credential_manager(self) -> None:
        # Tier 2 must be a metadata-only existence check — CredentialManager
        # decrypts the secret as a side effect of resolving it, which a
        # workflows:read-gated endpoint must never trigger. Regression guard
        # against re-introducing that import.
        import services.workflow.workflow_validation_service as mod

        self.assertFalse(hasattr(mod, "CredentialManager"))

    def test_git_repository_not_found_is_an_error(self) -> None:
        registry = _registry(_plugin("git-clone", required_fields=[]))
        svc = _service(registry)

        with patch(
            "services.workflow.workflow_validation_service.GitRepositoryService"
        ) as mock_service_cls:
            mock_service_cls.return_value.get_repository.return_value = None
            result = svc.validate(
                [_node("n1", "git-clone", {"git_repository_id": 999})], acting_user_id=None
            )

        self.assertTrue(result.has_errors)
        self.assertEqual(result.findings[0].code, "git_repository_not_found")

    def test_git_repository_inactive_is_an_error(self) -> None:
        registry = _registry(_plugin("git-clone", required_fields=[]))
        svc = _service(registry)

        with patch(
            "services.workflow.workflow_validation_service.GitRepositoryService"
        ) as mock_service_cls:
            mock_service_cls.return_value.get_repository.return_value = {
                "id": 4,
                "name": "device-configs",
                "is_active": False,
                "url": "https://example.com/repo.git",
            }
            result = svc.validate(
                [_node("n1", "git-clone", {"git_repository_id": 4})], acting_user_id=None
            )

        self.assertTrue(result.has_errors)
        self.assertEqual(result.findings[0].code, "git_repository_not_found")

    def test_git_repository_found_produces_no_findings(self) -> None:
        registry = _registry(_plugin("git-clone", required_fields=[]))
        svc = _service(registry)

        with patch(
            "services.workflow.workflow_validation_service.GitRepositoryService"
        ) as mock_service_cls:
            mock_service_cls.return_value.get_repository.return_value = {
                "id": 4,
                "name": "device-configs",
                "is_active": True,
                "url": "https://example.com/repo.git",
            }
            result = svc.validate(
                [_node("n1", "git-clone", {"git_repository_id": 4})], acting_user_id=None
            )

        self.assertEqual(result.findings, [])

    def test_source_id_not_found_is_an_error(self) -> None:
        registry = _registry(_plugin("get-nautobot-devices", required_fields=[]))
        svc = _service(registry)
        svc._settings_repo.get_by_key.return_value = None

        result = svc.validate(
            [_node("n1", "get-nautobot-devices", {"nautobot_source_id": "missing"})],
            acting_user_id=None,
        )

        self.assertTrue(result.has_errors)
        self.assertEqual(result.findings[0].code, "source_not_found")
        svc._settings_repo.get_by_key.assert_called_once_with("sources.nautobot.missing")

    def _source_findings(self, plugin_config: dict) -> list:
        registry = _registry(_plugin("run-command", required_fields=[]))
        svc = _service(registry)
        svc._settings_repo.get_by_key.return_value = None
        result = svc.validate([_node("n1", "run-command", plugin_config)], acting_user_id=None)
        return [f.code for f in result.findings]

    def test_unused_ttp_source_id_is_ignored_for_another_parser(self) -> None:
        for parser in ("textfsm", "none", "genie"):
            with self.subTest(parser=parser):
                config = {"parser": parser, "ttp_source_id": "ttp"}
                self.assertNotIn("source_not_found", self._source_findings(config))

    def test_ttp_source_id_is_checked_when_the_parser_is_ttp(self) -> None:
        config = {"parser": "TTP", "ttp_source_id": "ttp"}
        self.assertEqual(self._source_findings(config), ["source_not_found"])

    def test_pyats_source_id_is_checked_only_for_genie(self) -> None:
        self.assertEqual(
            self._source_findings({"parser": "genie", "pyats_source_id": "p"}),
            ["source_not_found"],
        )
        self.assertEqual(self._source_findings({"parser": "textfsm", "pyats_source_id": "p"}), [])

    def test_pyats_source_id_without_a_parser_field_is_still_checked(self) -> None:
        self.assertEqual(self._source_findings({"pyats_source_id": "p"}), ["source_not_found"])

    def test_source_id_found_produces_no_findings(self) -> None:
        registry = _registry(_plugin("get-nautobot-devices", required_fields=[]))
        svc = _service(registry)
        svc._settings_repo.get_by_key.return_value = MagicMock()

        result = svc.validate(
            [
                _node(
                    "n1",
                    "get-nautobot-devices",
                    {"nautobot_source_id": "nautobot", "device_filter": _FILTER_WITH_CONDITION},
                )
            ],
            acting_user_id=None,
        )

        self.assertEqual(result.findings, [])


class Tier2InventoryReferenceTests(unittest.TestCase):
    """A get-nautobot-devices step that links a saved inventory (`inventory_id`)
    resolves it live on every run, so a deleted / inactive / inaccessible
    inventory must be reported up front instead of failing mid-run."""

    def setUp(self) -> None:
        patches = {
            "service": patch("services.sources.nautobot.persistence_service.InventoryService"),
            "repo": patch("repositories.inventory_repository.InventoryRepository"),
            "users": patch("services.workflow.saved_inventory.UserRepository"),
        }
        started = {name: p.start() for name, p in patches.items()}
        for p in patches.values():
            self.addCleanup(p.stop)
        self.inventories = started["service"].return_value
        started["users"].return_value.get_by_id.return_value = MagicMock(username="alice")
        self.svc = _service(_registry(_plugin("get-nautobot-devices", required_fields=[])))

    def _validate(self, config: dict, *, user: int | None = 1, node_id: str = "n1"):
        return self.svc.validate(
            [_node(node_id, "get-nautobot-devices", config)], acting_user_id=user
        )

    def test_missing_inventory_is_an_error_naming_it(self) -> None:
        self.inventories.get_inventory_as.return_value = None

        result = self._validate({"inventory_id": 2, "inventory_name": "Full lab env"})

        self.assertTrue(result.has_errors)
        (finding,) = result.findings
        self.assertEqual(finding.code, "inventory_not_found")
        self.assertEqual((finding.tier, finding.severity, finding.node_id), (2, "error", "n1"))
        self.assertIn("2", finding.message)
        self.assertIn("Full lab env", finding.message)
        self.assertIn("does not exist", finding.message)
        self.assertIn("Select an inventory again", finding.message)

    def test_existing_accessible_inventory_produces_no_findings(self) -> None:
        self.inventories.get_inventory_as.return_value = {"id": 1, "is_active": True}

        result = self._validate({"inventory_id": 1, "inventory_name": "LAB"})

        self.assertEqual(result.findings, [])
        self.assertFalse(result.has_errors)
        self.inventories.get_inventory_as.assert_called_once_with(1, "alice")

    def test_a_numeric_string_id_is_accepted(self) -> None:
        self.inventories.get_inventory_as.return_value = {"id": 5, "is_active": True}

        self.assertEqual(self._validate({"inventory_id": "5"}).findings, [])
        self.inventories.get_inventory_as.assert_called_once_with(5, "alice")

    def test_private_inventory_of_another_user_is_an_error(self) -> None:
        self.inventories.get_inventory_as.side_effect = PermissionError("denied")

        (finding,) = self._validate({"inventory_id": 3}).findings

        self.assertEqual(finding.code, "inventory_not_accessible")
        self.assertIn("private", finding.message)

    def test_inactive_inventory_is_an_error(self) -> None:
        self.inventories.get_inventory_as.return_value = {"id": 3, "is_active": False}

        (finding,) = self._validate({"inventory_id": 3}).findings

        self.assertEqual(finding.code, "inventory_inactive")

    def test_a_non_numeric_id_is_an_error(self) -> None:
        (finding,) = self._validate({"inventory_id": "abc"}).findings

        self.assertEqual(finding.code, "inventory_id_invalid")
        self.inventories.get_inventory_as.assert_not_called()

    def test_static_inventories_are_checked_too(self) -> None:
        self.inventories.get_inventory_as.return_value = None

        result = self._validate({"inventory_id": 9, "inventory_type": "static"})

        self.assertEqual([f.code for f in result.findings], ["inventory_not_found"])

    def test_run_parameter_mode_ignores_a_stale_literal_id(self) -> None:
        # In run_param mode the literal id is unused; the run parameter is what counts.
        self.inventories.get_inventory_as.return_value = None

        result = self._validate(
            {"inventory_source": "run_param", "inventory_param": "target", "inventory_id": 2}
        )

        self.assertEqual(result.findings, [])
        self.inventories.get_inventory_as.assert_not_called()

    def test_a_step_without_an_inventory_is_not_checked(self) -> None:
        for empty in (None, "", 0):
            with self.subTest(inventory_id=empty):
                self.inventories.get_inventory_as.reset_mock()

                result = self._validate(
                    {"inventory_id": empty, "device_filter": _FILTER_WITH_CONDITION}
                )

                self.assertEqual(result.findings, [])
                self.inventories.get_inventory_as.assert_not_called()
        no_config = self.svc.validate(
            [_node("n1", "get-nautobot-devices", {"device_filter": _FILTER_WITH_CONDITION})],
            acting_user_id=1,
        )
        self.assertEqual(no_config.findings, [])

    def test_every_broken_step_is_reported_against_its_own_node(self) -> None:
        self.inventories.get_inventory_as.return_value = None

        result = self.svc.validate(
            [
                _node("a", "get-nautobot-devices", {"inventory_id": 1}),
                _node("b", "get-nautobot-devices", {"inventory_id": 2}),
            ],
            acting_user_id=1,
        )

        self.assertEqual(sorted(f.node_id for f in result.findings), ["a", "b"])

    def test_a_system_run_without_a_user_still_checks_existence(self) -> None:
        self.inventories.get_inventory_as.return_value = None

        (finding,) = self._validate({"inventory_id": 2}, user=None).findings

        self.assertEqual(finding.code, "inventory_not_found")
        self.inventories.get_inventory_as.assert_called_once_with(2, None)


class Tier2NoInventorySelectedTests(unittest.TestCase):
    """A get-nautobot-devices step with no inventory and no filter condition would select every
    device in Nautobot. The executor refuses it; the validator reports it before the run."""

    def setUp(self) -> None:
        self.svc = _service(_registry(_plugin("get-nautobot-devices", required_fields=[])))

    def _validate(self, config: dict, *, kind: str = "get-nautobot-devices"):
        return self.svc.validate([_node("n1", kind, config)], acting_user_id=1)

    def test_no_inventory_and_an_empty_filter_is_an_error_on_the_node(self) -> None:
        for name, config in (
            ("no config", {}),
            ("empty group", {"device_filter": _EMPTY_FILTER}),
            ("none", {"device_filter": None}),
            ("blank id", {"inventory_id": "", "device_filter": _EMPTY_FILTER}),
            ("zero id", {"inventory_id": 0, "device_filter": _EMPTY_FILTER}),
            (
                "nested empty group",
                {"device_filter": {**_EMPTY_FILTER, "items": [dict(_EMPTY_FILTER)]}},
            ),
        ):
            with self.subTest(config=name):
                result = self._validate(config)

                self.assertTrue(result.has_errors)
                (finding,) = result.findings
                self.assertEqual(finding.code, "no_inventory_selected")
                self.assertEqual(
                    (finding.tier, finding.severity, finding.node_id), (2, "error", "n1")
                )
                self.assertIn("Select an inventory", finding.message)

    def test_a_selected_inventory_a_condition_or_a_run_parameter_is_fine(self) -> None:
        inventories = patch("services.sources.nautobot.persistence_service.InventoryService")
        users = patch("services.workflow.saved_inventory.UserRepository")
        with (
            patch("repositories.inventory_repository.InventoryRepository"),
            inventories as service,
            users as user_repo,
        ):
            user_repo.return_value.get_by_id.return_value = MagicMock(username="alice")
            service.return_value.get_inventory_as.return_value = {"id": 3, "is_active": True}
            for name, config in (
                ("saved inventory", {"inventory_id": 3, "device_filter": _EMPTY_FILTER}),
                ("condition", {"device_filter": _FILTER_WITH_CONDITION}),
                ("run parameter", {"inventory_source": "run_param", "inventory_param": "inv"}),
                ("empty static list", {"inventory_type": "static", "device_ids": []}),
            ):
                with self.subTest(config=name):
                    codes = [f.code for f in self._validate(config).findings]
                    self.assertNotIn("no_inventory_selected", codes)

    def test_other_steps_are_not_checked(self) -> None:
        svc = _service(_registry(_plugin("run-command", required_fields=[])))

        result = svc.validate([_node("n1", "run-command", {})], acting_user_id=1)

        self.assertEqual(result.findings, [])


class Tier3CapabilityFlowTests(unittest.TestCase):
    def test_missing_capability_with_no_upstream_is_an_error(self) -> None:
        registry = _registry(_plugin("run-command", requires=["identity"], outcomes=["success"]))
        svc = _service(registry)

        result = svc.validate([_node("n1", "run-command")], acting_user_id=None)

        tier3 = [f for f in result.findings if f.tier == 3]
        self.assertEqual(len(tier3), 1)
        self.assertEqual(tier3[0].code, "missing_capability")
        self.assertEqual(tier3[0].node_id, "n1")

    def test_capability_satisfied_by_upstream_inventory_step_produces_no_findings(self) -> None:
        registry = _registry(
            _plugin(
                "get-nautobot-devices",
                artifact_type="inventory_selector",
                produces=["identity"],
                outcomes=["success", "failure"],
            ),
            _plugin("run-command", requires=["identity"], outcomes=["success"]),
        )
        svc = _service(registry)

        result = svc.validate(
            [_node("inv", "get-nautobot-devices"), _node("cmd", "run-command")],
            [_edge("inv", "cmd")],
            acting_user_id=None,
        )

        self.assertEqual([f for f in result.findings if f.tier == 3], [])

    def test_capability_only_on_one_branch_of_a_join_is_still_missing(self) -> None:
        """A join needs EVERY incoming branch to guarantee a capability — one
        branch producing it is not enough, since a device could have arrived
        via the other (VALIDATION_PLAN.md's intersection-at-joins rule)."""
        registry = _registry(
            _plugin(
                "inv",
                artifact_type="inventory_selector",
                produces=["identity"],
                outcomes=["success"],
            ),
            _plugin("adds-attributes", produces=["attributes"], outcomes=["success"]),
            _plugin("passthrough", outcomes=["success"]),
            _plugin("needs-attributes", requires=["attributes"], outcomes=["success"]),
        )
        svc = _service(registry)

        nodes = [
            _node("inv", "inv"),
            _node("a", "adds-attributes"),
            _node("b", "passthrough"),
            _node("join", "needs-attributes"),
        ]
        edges = [
            _edge("inv", "a"),
            _edge("inv", "b"),
            _edge("a", "join"),
            _edge("b", "join"),
        ]

        result = svc.validate(nodes, edges, acting_user_id=None)

        tier3 = [f for f in result.findings if f.tier == 3]
        self.assertEqual(len(tier3), 1)
        self.assertEqual(tier3[0].node_id, "join")
        self.assertEqual(tier3[0].code, "missing_capability")

    def test_capability_on_every_branch_of_a_join_produces_no_findings(self) -> None:
        registry = _registry(
            _plugin(
                "inv",
                artifact_type="inventory_selector",
                produces=["identity"],
                outcomes=["success"],
            ),
            _plugin("adds-attributes-1", produces=["attributes"], outcomes=["success"]),
            _plugin("adds-attributes-2", produces=["attributes"], outcomes=["success"]),
            _plugin("needs-attributes", requires=["attributes"], outcomes=["success"]),
        )
        svc = _service(registry)

        nodes = [
            _node("inv", "inv"),
            _node("a", "adds-attributes-1"),
            _node("b", "adds-attributes-2"),
            _node("join", "needs-attributes"),
        ]
        edges = [
            _edge("inv", "a"),
            _edge("inv", "b"),
            _edge("a", "join"),
            _edge("b", "join"),
        ]

        result = svc.validate(nodes, edges, acting_user_id=None)

        self.assertEqual([f for f in result.findings if f.tier == 3], [])

    def test_failure_outcome_does_not_carry_success_only_capability(self) -> None:
        """A step's `produces` is only guaranteed on its success outcome — a
        step wired off the failure branch must not inherit it."""
        registry = _registry(
            _plugin(
                "inv",
                artifact_type="inventory_selector",
                produces=["identity"],
                outcomes=["success", "failure"],
            ),
            _plugin("adds-attributes", produces=["attributes"], outcomes=["success", "failure"]),
            _plugin("needs-attributes", requires=["attributes"], outcomes=["success"]),
        )
        svc = _service(registry)

        nodes = [
            _node("inv", "inv"),
            _node("a", "adds-attributes"),
            _node("next", "needs-attributes"),
        ]
        edges = [
            _edge("inv", "a"),
            _edge("a", "next", source_handle="failure"),
        ]

        result = svc.validate(nodes, edges, acting_user_id=None)

        tier3 = [f for f in result.findings if f.tier == 3]
        self.assertEqual(len(tier3), 1)
        self.assertEqual(tier3[0].node_id, "next")

    def test_consumed_capability_is_no_longer_available_downstream(self) -> None:
        registry = _registry(
            _plugin(
                "inv",
                artifact_type="inventory_selector",
                produces=["identity", "attributes"],
                outcomes=["success"],
            ),
            _plugin("consumes-attributes", consumes=["attributes"], outcomes=["success"]),
            _plugin("needs-attributes", requires=["attributes"], outcomes=["success"]),
        )
        svc = _service(registry)

        nodes = [
            _node("inv", "inv"),
            _node("consumer", "consumes-attributes"),
            _node("next", "needs-attributes"),
        ]
        edges = [_edge("inv", "consumer"), _edge("consumer", "next")]

        result = svc.validate(nodes, edges, acting_user_id=None)

        tier3 = [f for f in result.findings if f.tier == 3]
        self.assertEqual(len(tier3), 1)
        self.assertEqual(tier3[0].node_id, "next")

    def test_effective_produces_is_config_aware_for_get_device_configs(self) -> None:
        """effective_produces (guards.py) is reused, not node.data.produces —
        get-device-configs only guarantees startup_config when config_format
        is 'startup', regardless of what the registry's static produces list
        says."""
        registry = _registry(
            _plugin(
                "inv",
                artifact_type="inventory_selector",
                produces=["identity"],
                outcomes=["success"],
            ),
            _plugin(
                "get-device-configs",
                produces=["running_config", "startup_config"],
                outcomes=["success"],
            ),
            _plugin("needs-running", requires=["running_config"], outcomes=["success"]),
        )
        svc = _service(registry)

        nodes = [
            _node("inv", "inv"),
            _node("configs", "get-device-configs", {"config_format": "startup"}),
            _node("next", "needs-running"),
        ]
        edges = [_edge("inv", "configs"), _edge("configs", "next")]

        result = svc.validate(nodes, edges, acting_user_id=None)

        tier3 = [f for f in result.findings if f.tier == 3]
        self.assertEqual(len(tier3), 1)
        self.assertEqual(tier3[0].node_id, "next")

    def test_missing_parsed_key_is_an_error(self) -> None:
        registry = _registry(
            _plugin(
                "inv",
                artifact_type="inventory_selector",
                produces=["identity"],
                outcomes=["success"],
            ),
            _plugin("run-command", outcomes=["success"]),
            _plugin("needs-parsed", requires_parsed=["interfaces"], outcomes=["success"]),
        )
        svc = _service(registry)

        nodes = [
            _node("inv", "inv"),
            _node("cmd", "run-command"),
            _node("next", "needs-parsed"),
        ]
        edges = [_edge("inv", "cmd"), _edge("cmd", "next")]

        result = svc.validate(nodes, edges, acting_user_id=None)

        tier3 = [f for f in result.findings if f.tier == 3]
        self.assertEqual(len(tier3), 1)
        self.assertEqual(tier3[0].code, "missing_parsed_key")

    def test_produces_parsed_satisfies_downstream_requires_parsed(self) -> None:
        registry = _registry(
            _plugin(
                "inv",
                artifact_type="inventory_selector",
                produces=["identity"],
                outcomes=["success"],
            ),
            _plugin(
                "run-command",
                produces_parsed=["interfaces"],
                outcomes=["success"],
            ),
            _plugin("needs-parsed", requires_parsed=["interfaces"], outcomes=["success"]),
        )
        svc = _service(registry)

        nodes = [
            _node("inv", "inv"),
            _node("cmd", "run-command"),
            _node("next", "needs-parsed"),
        ]
        edges = [_edge("inv", "cmd"), _edge("cmd", "next")]

        result = svc.validate(nodes, edges, acting_user_id=None)

        self.assertEqual([f for f in result.findings if f.tier == 3], [])

    def test_disabled_step_is_spliced_out_of_the_walk(self) -> None:
        registry = _registry(
            _plugin(
                "inv",
                artifact_type="inventory_selector",
                produces=["identity", "attributes"],
                outcomes=["success"],
            ),
            _plugin("adds-attributes", produces=["attributes"], outcomes=["success"]),
            _plugin("needs-attributes", requires=["attributes"], outcomes=["success"]),
        )
        svc = _service(registry)

        disabled_node = _node("a", "adds-attributes")
        disabled_node["data"]["disabled"] = True
        nodes = [_node("inv", "inv"), disabled_node, _node("next", "needs-attributes")]
        edges = [_edge("inv", "a"), _edge("a", "next")]

        result = svc.validate(nodes, edges, acting_user_id=None)

        # Still satisfied: inv already produces "attributes" directly, and the
        # disabled step being spliced out (rather than crashing the walk) is
        # exactly the point of this test.
        self.assertEqual([f for f in result.findings if f.tier == 3], [])

    def test_cycle_is_reported_as_a_single_finding_not_an_exception(self) -> None:
        registry = _registry(_plugin("run-command", outcomes=["success"]))
        svc = _service(registry)

        nodes = [_node("a", "run-command"), _node("b", "run-command")]
        edges = [_edge("a", "b"), _edge("b", "a")]

        result = svc.validate(nodes, edges, acting_user_id=None)

        tier3 = [f for f in result.findings if f.tier == 3]
        self.assertEqual(len(tier3), 1)
        self.assertEqual(tier3[0].code, "graph_cycle")

    def test_canvas_decoration_nodes_are_excluded_from_the_walk(self) -> None:
        registry = _registry(
            _plugin(
                "inv",
                artifact_type="inventory_selector",
                produces=["identity"],
                outcomes=["success"],
            ),
            _plugin("label", artifact_type="canvas_decoration", outcomes=[]),
        )
        # PluginDefinition has no `executable` override helper above; set it
        # directly since canvas decorations are marked non-executable.
        registry.plugins[1] = registry.plugins[1].model_copy(update={"executable": False})
        svc = _service(registry)

        nodes = [_node("inv", "inv"), _node("lbl", "label")]
        edges = [_edge("inv", "lbl")]

        result = svc.validate(nodes, edges, acting_user_id=None)

        self.assertEqual([f for f in result.findings if f.tier == 3], [])


class RouteExpressionValidationTests(unittest.TestCase):
    def _findings(self, values) -> list:
        registry = _registry(_plugin("route-on-attribute", outcomes=["success"]))
        node = _node(
            "route",
            "route-on-attribute",
            {"attribute_path": "device.name", "routes": [{"outcome": "a", "values": values}]},
        )
        result = _service(registry).validate([node], [], acting_user_id=None)
        return [f for f in result.findings if f.code == "invalid_route_expression"]

    def test_valid_expressions_and_literals_produce_no_finding(self) -> None:
        self.assertEqual(self._findings(["ios", "{custom.v:gt(10)}", "{:isEmpty()}"]), [])
        self.assertEqual(self._findings("a, {:in('x','y')}"), [])

    def test_unknown_function_is_an_error_on_the_node(self) -> None:
        findings = self._findings(["{:bogus()}"])
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].severity, "error")
        self.assertEqual(findings[0].node_id, "route")
        self.assertIn("bogus", findings[0].message)

    def test_old_token_syntax_is_an_error_with_the_replacement(self) -> None:
        findings = self._findings(["{exists}"])
        self.assertEqual(len(findings), 1)
        self.assertIn("{:exists()}", findings[0].message)


class RouteOutcomeValidationTests(unittest.TestCase):
    def _findings(self, outcomes: list[str]) -> list:
        registry = _registry(_plugin("route-on-attribute", outcomes=["success"]))
        node = _node(
            "route",
            "route-on-attribute",
            {
                "attribute_path": "device.name",
                "routes": [{"outcome": name, "values": ["x"]} for name in outcomes],
            },
        )
        result = _service(registry).validate([node], [], acting_user_id=None)
        return [f for f in result.findings if f.code == "invalid_route_outcome"]

    def test_good_outcomes_produce_no_finding(self) -> None:
        self.assertEqual(self._findings(["ios", "nxos"]), [])

    def test_blank_outcome_is_an_error(self) -> None:
        findings = self._findings(["ios", "  "])
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].severity, "error")
        self.assertEqual(findings[0].node_id, "route")
        self.assertIn("Route 2", findings[0].message)

    def test_reserved_outcome_is_an_error(self) -> None:
        self.assertEqual(len(self._findings(["failure"])), 1)
        self.assertEqual(len(self._findings(["success"])), 1)

    def test_duplicate_outcome_is_an_error_on_the_second_occurrence(self) -> None:
        findings = self._findings(["ios", "ios"])
        self.assertEqual(len(findings), 1)
        self.assertIn("Route 2", findings[0].message)


class Tier4AttributePathWiringTests(unittest.TestCase):
    def test_reference_to_upstream_node_scoped_step_produces_no_findings(self) -> None:
        registry = _registry(
            _plugin("list-contains", outcomes=["success", "failure"]),
            _plugin("route-on-attribute", outcomes=["success"]),
        )
        svc = _service(registry)

        nodes = [
            _node("check", "list-contains"),
            _node("route", "route-on-attribute", {"attribute_path": "parsed.check.contains"}),
        ]
        edges = [_edge("check", "route")]

        result = svc.validate(nodes, edges, acting_user_id=None)

        self.assertEqual([f for f in result.findings if f.tier == 4], [])

    def test_reference_to_non_ancestor_node_scoped_step_is_a_warning(self) -> None:
        """The exact class of bug the device.parsed flat-key nesting fix was
        about: a plausible-looking reference that silently resolves to
        nothing because the referenced node isn't actually upstream."""
        registry = _registry(
            _plugin("list-contains", outcomes=["success"]),
            _plugin("route-on-attribute", outcomes=["success"]),
        )
        svc = _service(registry)

        # "check" and "route" are siblings off a common root — "check" is not
        # an ancestor of "route".
        nodes = [
            _node("root", "route-on-attribute"),
            _node("check", "list-contains"),
            _node("route", "route-on-attribute", {"attribute_path": "parsed.check.contains"}),
        ]
        edges = [_edge("root", "check"), _edge("root", "route")]

        result = svc.validate(nodes, edges, acting_user_id=None)

        tier4 = [f for f in result.findings if f.tier == 4]
        self.assertEqual(len(tier4), 1)
        self.assertEqual(tier4[0].severity, "warning")
        self.assertEqual(tier4[0].code, "stale_node_output_reference")
        self.assertEqual(tier4[0].node_id, "route")

    def test_self_reference_produces_no_findings(self) -> None:
        registry = _registry(_plugin("list-contains", outcomes=["success"]))
        svc = _service(registry)

        result = svc.validate(
            [_node("check", "list-contains", {"note": "parsed.check.contains"})],
            [],
            acting_user_id=None,
        )

        self.assertEqual([f for f in result.findings if f.tier == 4], [])

    def test_candidate_matching_a_non_node_scoped_step_is_never_guessed(self) -> None:
        """A candidate matching a real node id whose step kind does NOT use
        node_result.py (e.g. run-command) is ambiguous — never flagged."""
        registry = _registry(
            _plugin("run-command", outcomes=["success"]),
            _plugin("route-on-attribute", outcomes=["success"]),
        )
        svc = _service(registry)

        nodes = [
            _node("cmd", "run-command"),
            _node("route", "route-on-attribute", {"attribute_path": "parsed.cmd.output"}),
        ]
        edges = [_edge("cmd", "route")]

        result = svc.validate(nodes, edges, acting_user_id=None)

        self.assertEqual([f for f in result.findings if f.tier == 4], [])

    def test_ordinary_output_key_namespace_is_never_flagged(self) -> None:
        """A candidate not matching any node id at all is an ordinary
        parsed.<output_key> namespace (e.g. parse-cisco-config) — not a
        node-id reference, so there is nothing to check."""
        registry = _registry(_plugin("route-on-attribute", outcomes=["success"]))
        svc = _service(registry)

        result = svc.validate(
            [
                _node(
                    "route",
                    "route-on-attribute",
                    {"attribute_path": "parsed.cisco_config.running.hostname"},
                )
            ],
            [],
            acting_user_id=None,
        )

        self.assertEqual([f for f in result.findings if f.tier == 4], [])

    def test_reference_nested_inside_a_list_of_dicts_is_found(self) -> None:
        """update-attribute's `attributes: [{...}, {...}]` shape — string
        scanning must recurse into nested lists/dicts, not just top-level
        config values."""
        registry = _registry(
            _plugin("list-contains", outcomes=["success"]),
            _plugin("update-attribute", outcomes=["success"]),
        )
        svc = _service(registry)

        nodes = [
            _node("root", "update-attribute"),
            _node("check", "list-contains"),
            _node(
                "upd",
                "update-attribute",
                {"attributes": [{"mode": "regex", "source_path": "parsed.check.contains"}]},
            ),
        ]
        edges = [_edge("root", "check"), _edge("root", "upd")]

        result = svc.validate(nodes, edges, acting_user_id=None)

        tier4 = [f for f in result.findings if f.tier == 4]
        self.assertEqual(len(tier4), 1)
        self.assertEqual(tier4[0].node_id, "upd")

    def test_reference_inside_a_jinja_placeholder_is_found(self) -> None:
        registry = _registry(
            _plugin("list-contains", outcomes=["success"]),
            _plugin("render-jinja-template", outcomes=["success"]),
        )
        svc = _service(registry)

        nodes = [
            _node("root", "render-jinja-template"),
            _node("check", "list-contains"),
            _node(
                "tmpl",
                "render-jinja-template",
                {"template": "Result: {{ parsed.check.contains }}"},
            ),
        ]
        edges = [_edge("root", "check"), _edge("root", "tmpl")]

        result = svc.validate(nodes, edges, acting_user_id=None)

        tier4 = [f for f in result.findings if f.tier == 4]
        self.assertEqual(len(tier4), 1)
        self.assertEqual(tier4[0].node_id, "tmpl")


class RealRegistryDefaultRegressionTests(unittest.TestCase):
    """Regression tests against the real registry.yaml + config.py for two
    reported false positives — see the "default keys" discussion in
    doc/ai_collaboration/VALIDATION_PLAN.md. Uses the real PluginRegistryService
    (unlike every other test class here, which builds an in-memory fake
    registry), so a real registry.yaml/config.py edit that reintroduces
    either bug fails this test, not just a hand-built fixture."""

    def setUp(self) -> None:
        from pathlib import Path

        from repositories.plugin_repository import PluginRepository
        from services.plugin_registry.plugin_registry_service import PluginRegistryService

        registry_path = Path(__file__).resolve().parents[2] / "workflow_steps" / "registry.yaml"
        self.service = PluginRegistryService(PluginRepository(registry_path))

    def _service(self) -> WorkflowValidationService:
        svc = WorkflowValidationService(MagicMock(), self.service)
        svc._settings_repo = MagicMock()
        return svc

    def test_get_nautobot_attributes_with_no_optional_groups_is_valid(self) -> None:
        svc = self._service()

        result = svc.validate(
            [
                _node(
                    "n1",
                    "get-nautobot-attributes",
                    {"nautobot_source_id": "prod-lab", "list_of_attributes": []},
                )
            ],
            acting_user_id=None,
        )

        self.assertEqual([f for f in result.findings if f.tier == 1], [])

    def test_get_nautobot_attributes_with_missing_list_key_is_valid(self) -> None:
        """The exact shape of the originally reported bug: an older-saved
        node where list_of_attributes is entirely absent from pluginConfig,
        not merely an empty list."""
        svc = self._service()

        result = svc.validate(
            [_node("n1", "get-nautobot-attributes", {"nautobot_source_id": "prod-lab"})],
            acting_user_id=None,
        )

        self.assertEqual([f for f in result.findings if f.tier == 1], [])

    def test_parse_cisco_config_with_missing_output_key_is_valid(self) -> None:
        svc = self._service()

        result = svc.validate(
            [_node("n1", "parse-cisco-config", {"config_source": "both"})],
            acting_user_id=None,
        )

        self.assertEqual([f for f in result.findings if f.tier == 1], [])

    def test_parse_cisco_config_with_missing_config_source_is_also_valid(self) -> None:
        svc = self._service()

        result = svc.validate(
            [_node("n1", "parse-cisco-config", {"output_key": "cisco_config"})],
            acting_user_id=None,
        )

        self.assertEqual([f for f in result.findings if f.tier == 1], [])


if __name__ == "__main__":
    unittest.main()


class DanglingStepReferenceTests(unittest.TestCase):
    """A ``source_step_node_id`` that names no step on the canvas (the step it pointed at was
    deleted or replaced) is an error: the step would fail at run time with nothing to read."""

    def _validate(self, nodes: list[dict], edges: list[dict] | None = None):
        registry = _registry(
            _plugin("render", produces=["parsed"]),
            _plugin("deploy", optional_fields=["source_step_node_id"]),
            _plugin("other", optional_fields=["name"]),
        )
        return _service(registry).validate(nodes, edges or [], acting_user_id=1)

    @staticmethod
    def _dangling(result) -> list:
        return [f for f in result.findings if f.code == "dangling_step_reference"]

    def test_a_reference_to_a_deleted_step_is_an_error_on_the_referencing_node(self) -> None:
        result = self._validate(
            [
                _node("render-2", "render"),
                _node("deploy-1", "deploy", {"source_step_node_id": "render-1"}),
            ]
        )
        (finding,) = self._dangling(result)
        self.assertEqual(finding.node_id, "deploy-1")
        self.assertEqual(finding.severity, "error")
        self.assertEqual(finding.tier, 2)
        self.assertIn("render-1", finding.message)
        self.assertTrue(result.has_errors)

    def test_a_reference_to_an_existing_step_is_fine(self) -> None:
        result = self._validate(
            [
                _node("render-1", "render"),
                _node("deploy-1", "deploy", {"source_step_node_id": "render-1"}),
            ]
        )
        self.assertEqual(self._dangling(result), [])

    def test_a_blank_reference_is_not_a_dangling_one(self) -> None:
        result = self._validate([_node("deploy-1", "deploy", {"source_step_node_id": "  "})])
        self.assertEqual(self._dangling(result), [])

    def test_the_reference_is_whitespace_trimmed_like_the_executor_does(self) -> None:
        result = self._validate(
            [
                _node("render-1", "render"),
                _node("deploy-1", "deploy", {"source_step_node_id": " render-1 "}),
            ]
        )
        self.assertEqual(self._dangling(result), [])

    def test_a_step_that_does_not_declare_the_field_is_left_alone(self) -> None:
        result = self._validate([_node("o1", "other", {"source_step_node_id": "gone"})])
        self.assertEqual(self._dangling(result), [])

    def test_every_referencing_node_is_reported(self) -> None:
        result = self._validate(
            [
                _node("d1", "deploy", {"source_step_node_id": "gone"}),
                _node("d2", "deploy", {"source_step_node_id": "gone"}),
            ]
        )
        self.assertEqual([f.node_id for f in self._dangling(result)], ["d1", "d2"])


class NestedDanglingStepReferenceTests(unittest.TestCase):
    """``update-content`` keeps the render step it reads in each rendered-template rule."""

    @staticmethod
    def _validate(nodes: list[dict]):
        registry = _registry(
            _plugin("render", produces=["parsed"]),
            _plugin("update-content", optional_fields=["replace_rules"]),
        )
        return _service(registry).validate(nodes, [], acting_user_id=1)

    @staticmethod
    def _dangling(result) -> list:
        return [f for f in result.findings if f.code == "dangling_step_reference"]

    @staticmethod
    def _rule(source: str, mode: str = "rendered_template") -> dict:
        return {"pattern": "x", "replacement_mode": mode, "source_step_node_id": source}

    def test_a_rule_pointing_at_a_deleted_step_is_an_error(self) -> None:
        result = self._validate(
            [
                _node("render-2", "render"),
                _node("uc-1", "update-content", {"replace_rules": [self._rule("render-1")]}),
            ]
        )
        (finding,) = self._dangling(result)
        self.assertEqual(finding.node_id, "uc-1")
        self.assertIn("render-1", finding.message)
        self.assertIn("replace_rules[0]", finding.message)

    def test_a_rule_pointing_at_an_existing_step_is_fine(self) -> None:
        result = self._validate(
            [
                _node("render-1", "render"),
                _node("uc-1", "update-content", {"replace_rules": [self._rule("render-1")]}),
            ]
        )
        self.assertEqual(self._dangling(result), [])

    def test_a_text_rule_with_a_leftover_source_is_not_checked(self) -> None:
        result = self._validate(
            [_node("uc-1", "update-content", {"replace_rules": [self._rule("gone", "text")]})]
        )
        self.assertEqual(self._dangling(result), [])

    def test_every_dangling_rule_is_reported_and_junk_rules_are_skipped(self) -> None:
        rules = [self._rule("gone"), "junk", self._rule("render-1"), self._rule("gone-2")]
        result = self._validate(
            [
                _node("render-1", "render"),
                _node("uc-1", "update-content", {"replace_rules": rules}),
            ]
        )
        self.assertEqual(len(self._dangling(result)), 2)
