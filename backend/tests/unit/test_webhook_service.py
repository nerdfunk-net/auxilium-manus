"""GitWebhookService — inbound webhook → change-request advancement.

Git dispatch, Redis, and the rate limiter are faked; DB is in-memory SQLite.
See doc/CICD_PIPELINE.md §3.5.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import unittest
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.models.background_tier import WorkflowBackgroundTier
from core.models.change_requests import ChangeRequest
from core.models.git import GitRepository
from core.models.rbac import Permission, Role, RolePermission, UserPermission, UserRole
from core.models.runs import WorkflowRun, WorkflowStepResult
from core.models.users import User
from core.models.workflows import Workflow
from repositories.run_repository import RunRepository
from services.auth.rbac_seed import seed_rbac
from services.change_requests.change_request_service import ChangeRequestService
from services.change_requests.webhook_service import GitWebhookService
from services.git.repository_service import GitRepositoryService
from tests.unit._rbac_helpers import grant_role

SECRET = "hook-secret"
COMMIT = "deadbeefcafe"


class _FakeCache:
    def __init__(self) -> None:
        self.store: dict = {}
        self.ttls: dict = {}

    def get(self, key):  # noqa: ANN001
        return self.store.get(key)

    def set(self, key, data, ttl_seconds):  # noqa: ANN001
        self.store[key] = data
        self.ttls[key] = ttl_seconds

    def set_if_absent(self, key, data, ttl_seconds):  # noqa: ANN001
        if key in self.store:
            return False
        self.store[key] = data
        self.ttls[key] = ttl_seconds
        return True

    def delete(self, key):  # noqa: ANN001
        self.ttls.pop(key, None)
        return self.store.pop(key, None) is not None


class _FakeLimiter:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def check(self, key: str) -> None:
        self.calls.append(key)


def _github_headers(body: bytes, *, delivery: str = "d-1") -> dict[str, str]:
    sig = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": sig, "X-GitHub-Delivery": delivery}


class GitWebhookServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        Workflow.metadata.create_all(
            engine,
            tables=[
                User.__table__,
                Workflow.__table__,
                WorkflowRun.__table__,
                WorkflowStepResult.__table__,
                WorkflowBackgroundTier.__table__,
                GitRepository.__table__,
                ChangeRequest.__table__,
                Role.__table__,
                Permission.__table__,
                RolePermission.__table__,
                UserRole.__table__,
                UserPermission.__table__,
            ],
        )
        self.addCleanup(engine.dispose)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)

        self.admin = User(id=1, username="admin", password_hash="x")
        self.db.add(self.admin)
        self.db.commit()
        seed_rbac(self.db)
        grant_role(self.db, self.admin, "admin")  # the user who stages the change requests
        self.deploy_wf = Workflow(
            uuid="wf-d", name="Deploy", creator_id=1, visibility="public",
            canvas_nodes=[], canvas_edges=[],
        )
        self.db.add(self.deploy_wf)
        self.db.commit()

        self.repo_id = GitRepositoryService(self.db).create_repository(
            {
                "name": "configs",
                "category": "device_configs",
                "url": "https://example.com/x.git",
                "webhook_secret": SECRET,
            }
        )

        self.cache = _FakeCache()
        self.limiter = _FakeLimiter()
        fake_ref = MagicMock(workflow_run_id="h-1")
        for target, value in [
            ("service_factory.build_cache_service", self.cache),
            ("service_factory.build_webhook_rate_limiter", self.limiter),
        ]:
            p = patch(target, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        p = patch(
            "hatchet.workflows.workflow_run.workflow.run", return_value=fake_ref
        )
        self.mock_run_no_wait = p.start()
        self.addCleanup(p.stop)

    def _staged_cr(self, *, commit: str = COMMIT, staged_by: int | None = 1) -> ChangeRequest:
        """A staged change request; ``staged_by`` is the user of the run that opened it."""
        source_run_id = None
        if staged_by is not None:
            run = RunRepository(self.db).create_run(
                workflow_id=self.deploy_wf.id,
                triggered_by_id=staged_by,
                trigger_type="manual",
                device_ids=[],
            )
            source_run_id = run.id
        return ChangeRequestService(self.db).create_from_step(
            source_workflow_id=None,
            source_run_id=source_run_id,
            deploy_workflow_id=self.deploy_wf.id,
            git_repository_id=self.repo_id,
            base_branch="main",
            branch="manus/cr-1",
            commit_sha=commit,
            title="t",
            device_ids=["d1"],
            run_inputs={},
            diff_artifact_id="a1",
            diff_stats={},
            expires_after_hours=168,
        )

    def _set_auto_deploy(self, value: bool) -> None:
        GitRepositoryService(self.db).update_repository(
            self.repo_id, {"webhook_auto_deploy": value}
        )

    def _github_push_body(self, *, commit: str = COMMIT) -> bytes:
        return json.dumps(
            {"ref": "refs/heads/manus/cr-1", "after": commit, "commits": [{"id": commit}]}
        ).encode()

    def _process(self, body: bytes, headers: dict[str, str]):  # noqa: ANN201
        return GitWebhookService(self.db).process(
            git_repository_id=self.repo_id,
            raw_body=body,
            headers=headers,
            client_host="10.0.0.9",
        )

    def test_valid_webhook_marks_reviewed_when_not_auto_deploy(self) -> None:
        cr = self._staged_cr()
        body = self._github_push_body()

        status, payload = self._process(body, _github_headers(body))

        self.assertEqual(status, 202)
        self.assertEqual(payload, {"status": "reviewed", "change_request_id": cr.id})
        self.db.refresh(cr)
        self.assertEqual(cr.status, "approved")
        self.mock_run_no_wait.assert_not_called()

    def test_valid_webhook_auto_deploys(self) -> None:
        cr = self._staged_cr()
        self._set_auto_deploy(True)
        body = self._github_push_body()

        status, payload = self._process(body, _github_headers(body))

        self.assertEqual(status, 202)
        self.assertEqual(payload["status"], "approved")
        self.db.refresh(cr)
        self.assertEqual(cr.status, "deploying")
        self.mock_run_no_wait.assert_called_once()

    def test_bad_signature_rejected(self) -> None:
        self._staged_cr()
        body = self._github_push_body()
        headers = _github_headers(body)
        headers["X-Hub-Signature-256"] = "sha256=" + "0" * 64

        status, payload = self._process(body, headers)
        self.assertEqual(status, 401)
        self.assertEqual(payload, {"detail": "invalid signature"})

    def test_missing_signature_rejected(self) -> None:
        body = self._github_push_body()
        status, payload = self._process(body, {"X-GitHub-Delivery": "d-x"})
        self.assertEqual(status, 401)
        self.assertEqual(payload, {"detail": "missing signature"})

    def test_missing_secret_fails_closed(self) -> None:
        GitRepositoryService(self.db).update_repository(
            self.repo_id, {"webhook_secret": ""}
        )
        body = self._github_push_body()
        status, payload = self._process(body, _github_headers(body))
        self.assertEqual(status, 401)
        self.assertEqual(payload, {"detail": "webhook not configured"})

    def test_no_matching_change_request_is_ignored(self) -> None:
        self._staged_cr(commit="other-sha")
        body = self._github_push_body(commit=COMMIT)
        status, payload = self._process(body, _github_headers(body))
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"status": "ignored"})

    def test_replayed_delivery_is_deduped(self) -> None:
        self._staged_cr()
        body = self._github_push_body()
        headers = _github_headers(body, delivery="dup-1")

        first_status, _ = self._process(body, headers)
        self.assertEqual(first_status, 202)

        second_status, payload = self._process(body, headers)
        self.assertEqual(second_status, 200)
        self.assertEqual(payload, {"status": "duplicate"})

    def test_failed_delivery_can_be_redelivered(self) -> None:
        self._staged_cr()
        headers_bad = _github_headers(b"not json", delivery="re-1")
        status, _ = self._process(b"not json", headers_bad)
        self.assertEqual(status, 400)

        body = self._github_push_body()
        status, payload = self._process(body, _github_headers(body, delivery="re-1"))
        self.assertEqual(status, 202)
        self.assertNotEqual(payload, {"status": "duplicate"})

    def test_database_error_clears_the_delivery_key(self) -> None:
        self._staged_cr()
        body = self._github_push_body()
        headers = _github_headers(body, delivery="db-1")
        with patch.object(
            GitWebhookService, "_handle_payload", side_effect=RuntimeError("db down")
        ):
            with self.assertRaises(RuntimeError):
                self._process(body, headers)
        self.assertEqual(self.cache.store, {})

    def test_concurrent_deliveries_process_once(self) -> None:
        body = self._github_push_body()
        key = f"webhook-delivery:{self.repo_id}:cc-1"
        self.cache.store[key] = {"state": "processing"}
        status, payload = self._process(body, _github_headers(body, delivery="cc-1"))
        self.assertEqual((status, payload), (200, {"status": "duplicate"}))

    def test_successful_delivery_is_deduplicated_for_24h(self) -> None:
        self._staged_cr()
        body = self._github_push_body()
        status, _ = self._process(body, _github_headers(body, delivery="ok-1"))
        self.assertEqual(status, 202)
        key = f"webhook-delivery:{self.repo_id}:ok-1"
        self.assertEqual(self.cache.store[key], {"state": "done"})
        self.assertEqual(self.cache.ttls[key], 24 * 60 * 60)

    def test_gitlab_push_with_checkout_sha_matches(self) -> None:
        cr = self._staged_cr()
        body = json.dumps(
            {"object_kind": "push", "ref": "refs/heads/manus/cr-1", "checkout_sha": COMMIT}
        ).encode()
        headers = {"X-Gitlab-Token": SECRET, "X-Gitlab-Event-UUID": "g-1"}

        status, payload = self._process(body, headers)
        self.assertEqual(status, 202)
        self.assertEqual(payload["change_request_id"], cr.id)

    def test_auto_deploy_runs_as_the_user_who_staged_the_request(self) -> None:
        cr = self._staged_cr()
        self._set_auto_deploy(True)
        body = self._github_push_body()

        self._process(body, _github_headers(body))

        self.db.refresh(cr)
        run = RunRepository(self.db).get_run_by_id(cr.deploy_run_id)
        self.assertEqual(run[0].triggered_by_id, 1)

    def test_auto_deploy_is_refused_when_the_staging_user_lost_the_right_to_run(self) -> None:
        cr = self._staged_cr()
        self._set_auto_deploy(True)
        self.admin.is_active = False
        self.db.commit()
        body = self._github_push_body()

        status, payload = self._process(body, _github_headers(body))

        self.assertEqual(status, 403)
        self.assertEqual(payload, {"status": "not_deployed"})  # nothing about why goes to the host
        self.db.refresh(cr)
        self.assertEqual(cr.status, "staged")
        self.assertIn("no longer", cr.deploy_error or "")
        self.mock_run_no_wait.assert_not_called()

    def test_auto_deploy_is_refused_for_a_request_nobody_staged(self) -> None:
        cr = self._staged_cr(staged_by=None)
        self._set_auto_deploy(True)
        body = self._github_push_body()

        status, payload = self._process(body, _github_headers(body))

        self.assertEqual((status, payload), (403, {"status": "not_deployed"}))
        self.db.refresh(cr)
        self.assertEqual(cr.status, "staged")
        self.assertIn("no user", cr.deploy_error or "")
        self.mock_run_no_wait.assert_not_called()

    def test_a_validation_failure_of_the_deploy_is_a_refusal_not_a_server_error(self) -> None:
        """Whatever stops the deploy from starting is permanent: record it, do not make the host
        redeliver (a ValidationFailedError used to escape and clear the dedup key)."""
        from core.domain_exceptions import ValidationFailedError

        cr = self._staged_cr()
        self._set_auto_deploy(True)
        body = self._github_push_body()
        headers = _github_headers(body, delivery="d-7")

        with patch.object(
            ChangeRequestService,
            "auto_deploy",
            side_effect=ValidationFailedError("Cannot run: workflow has unresolved errors"),
        ):
            status, payload = self._process(body, headers)
            again = self._process(body, headers)

        self.assertEqual((status, payload), (403, {"status": "not_deployed"}))
        self.assertEqual(again, (200, {"status": "duplicate"}))  # not redelivered
        self.db.refresh(cr)
        self.assertEqual(cr.status, "staged")
        self.assertIn("unresolved errors", cr.deploy_error or "")

    def test_a_refused_delivery_is_not_retried_by_the_deduplication(self) -> None:
        self._staged_cr(staged_by=None)
        self._set_auto_deploy(True)
        body = self._github_push_body()
        headers = _github_headers(body, delivery="d-9")

        self.assertEqual(self._process(body, headers)[0], 403)
        self.assertEqual(self._process(body, headers), (200, {"status": "duplicate"}))

    def test_a_refusal_leaves_the_request_for_a_person_to_approve(self) -> None:
        cr = self._staged_cr(staged_by=None)
        self._set_auto_deploy(True)
        body = self._github_push_body()
        self._process(body, _github_headers(body))

        resp = ChangeRequestService(self.db).approve(cr.id, actor_user_id=1, via="ui")

        self.assertEqual(resp.status, "deploying")

    def test_already_actioned_change_request_is_ignored(self) -> None:
        cr = self._staged_cr()
        ChangeRequestService(self.db).reject(cr.id, actor_user_id=1, reason="x")
        body = self._github_push_body()

        status, payload = self._process(body, _github_headers(body, delivery="d-2"))
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"status": "ignored"})


if __name__ == "__main__":
    unittest.main()


def test_chunked_body_over_limit_is_413() -> None:
    """S4-11: a streamed body without Content-Length is bounded as it arrives."""
    from unittest.mock import patch

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from core.database import get_db
    from routers.webhooks import MAX_WEBHOOK_BODY_BYTES
    from routers.webhooks import router as webhook_router

    app = FastAPI()
    app.include_router(webhook_router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: None

    def chunks():
        for _ in range(0, MAX_WEBHOOK_BODY_BYTES + 64 * 1024, 16 * 1024):
            yield b"x" * 16 * 1024

    with patch("routers.webhooks.GitWebhookService") as service:
        response = TestClient(app).post("/api/webhooks/git/1", content=chunks())
    assert response.status_code == 413
    service.return_value.process.assert_not_called()
