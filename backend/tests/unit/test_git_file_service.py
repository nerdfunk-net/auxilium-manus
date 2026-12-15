"""Tests for services/git/file_service.py against a real throwaway git repo."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from _git_repo_builder import make_working_repo

from core.domain_exceptions import (
    ValidationFailedError,
)
from services.git.file_service import (
    GitFileService,
)

_REPO_DICT = {"id": 1, "name": "work", "is_active": True, "branch": "main"}


class GitFileServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo_dir = make_working_repo(Path(self._tmp.name))

        self.repos = MagicMock()
        self.repos.get_repository.return_value = dict(_REPO_DICT)

        path_patch = patch(
            "services.git.file_service.git_repo_path", return_value=self.repo_dir
        )
        self.addCleanup(path_patch.stop)
        path_patch.start()

        self.service = GitFileService(self.repos)

    # -- get_file_content -------------------------------------------------
    # -- get_file_content_parsed ----------------------------------------
    def test_get_file_content_parsed_yaml(self) -> None:
        (self.repo_dir / "meta.yaml").write_text("key: value\nlist:\n  - a\n")
        out = self.service.get_file_content_parsed(1, "meta.yaml")
        self.assertEqual(out["parsed"], {"key": "value", "list": ["a"]})

    def test_get_file_content_parsed_invalid_yaml(self) -> None:
        (self.repo_dir / "bad.yaml").write_text("key: : :\n  - broken\n::")
        with self.assertRaises(ValidationFailedError):
            self.service.get_file_content_parsed(1, "bad.yaml")

    # -- get_directory_tree --------------------------------------------
if __name__ == "__main__":
    unittest.main()
