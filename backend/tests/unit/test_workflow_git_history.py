"""Characterisation of ``WorkflowGitService.get_history`` against a real throwaway git repo.

Pins the JSON the workflow history dialog receives (``GET /workflows/{id}/version-control/history``)
so the history can move to ``file_browser_service`` without a contract change that matters.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from _git_repo_builder import git, make_working_repo
from git import Repo

from core.domain_exceptions import NotFoundError
from models.workflows import WorkflowGitHistoryResponse
from services.workflow.workflow_git_service import WorkflowGitService

_UUID = "11111111-1111-1111-1111-111111111111"
_PATH = f"workflows/{_UUID}.json"


class WorkflowGitHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo_dir = make_working_repo(Path(tmp.name))
        (self.repo_dir / "workflows").mkdir()
        for n, message in enumerate(["add workflow", "edit workflow", "edit again"]):
            (self.repo_dir / _PATH).write_text(f'{{"v": {n}}}\n')
            git("add", "-A", cwd=self.repo_dir)
            git("commit", "-m", f"{message}\n\nlong body line", cwd=self.repo_dir)
        self.repo = Repo(self.repo_dir)
        self.addCleanup(self.repo.close)

        factory = patch.multiple(
            "service_factory",
            build_git_service=MagicMock(return_value=MagicMock()),
            build_git_version_control_service=MagicMock(return_value=MagicMock()),
        )
        factory.start()
        self.addCleanup(factory.stop)
        opener = patch(
            "services.workflow.workflow_git_service.get_git_repo_by_id", return_value=self.repo
        )
        opener.start()
        self.addCleanup(opener.stop)

        self.service = WorkflowGitService(MagicMock())
        self.repository = {"id": 7, "name": "workflows-repo", "category": "workflows"}
        self.service._require_repository = MagicMock(return_value=self.repository)  # type: ignore[method-assign]
        self.workflow = MagicMock()
        self.workflow.uuid = _UUID

    def test_history_shape_order_and_fields(self) -> None:
        out = self.service.get_history(self.workflow)
        response = WorkflowGitHistoryResponse(
            commits=out["commits"], repository_name=out["repository_name"]
        )
        self.assertEqual(response.repository_name, "workflows-repo")
        self.assertEqual(len(response.commits), 3)  # newest first
        self.assertEqual(
            [c.message.splitlines()[0] for c in response.commits],
            ["edit again", "edit workflow", "add workflow"],
        )
        newest = response.commits[0]
        self.assertEqual(newest.hash, self.repo.head.commit.hexsha)
        self.assertEqual(newest.short_hash, newest.hash[:8])
        self.assertEqual(newest.author, {"name": "Test Author"})
        self.assertEqual([c.change_type for c in response.commits], ["edit", "edit", "new"])
        self.assertTrue(newest.date.startswith("20"))

    def test_unknown_workflow_file_is_not_found(self) -> None:
        self.workflow.uuid = "22222222-2222-2222-2222-222222222222"
        with pytest.raises(NotFoundError):
            self.service.get_history(self.workflow)


if __name__ == "__main__":
    unittest.main()
