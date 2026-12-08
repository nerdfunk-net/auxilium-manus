"""The custom TextFSM templates of the ``templates`` git repository."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import ntc_templates
import pytest

from services.parsing import templates_repository as repo
from services.parsing import textfsm_templates as tt
from tests.unit._textfsm_helpers import FILES, SHOW_VERSION

# The autouse fixture in conftest replaces find_repository; keep the real one for its own tests.
_REAL_FIND_REPOSITORY = repo.find_repository
TEMPLATES = tt.CustomTemplates(repository="mine", files=FILES)


def _write(root: Path, files: dict[str, str], prefix: str = "") -> Path:
    for name, text in files.items():
        path = root / prefix / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def _checkout(monkeypatch, root: Path) -> list[str]:
    syncs: list[str] = []

    @contextmanager
    def work_tree(repository, *, sync):
        syncs.append(sync)
        yield SimpleNamespace(path=root)

    monkeypatch.setattr(repo, "git_work_tree", work_tree)
    monkeypatch.setattr(repo, "find_repository", lambda: {"id": 1, "name": "mine"})
    return syncs


def test_no_repository_means_no_templates() -> None:
    assert tt.load_custom_templates() is None


@pytest.mark.parametrize("prefix", ["", "templates"])
def test_reads_the_index_and_its_files_without_pulling(monkeypatch, tmp_path, prefix) -> None:
    syncs = _checkout(monkeypatch, _write(tmp_path, {**FILES, "README.md": "x"}, prefix))

    loaded = tt.load_custom_templates()

    assert loaded is not None and dict(loaded.files) == FILES
    assert syncs == ["never"]


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({}, "no 'index'"),
        ({"index": "Nothing, here\n"}, "'Template' column"),
        ({"index": "Template, Command\nmissing.textfsm, show x\n"}, "missing.textfsm"),
        ({"index": "Template, Command\n../secret, show x\n"}, "beside it"),
        ({"index": "Template, Command\n/etc/passwd, show x\n"}, "beside it"),
        ({"index": "Template, Command\nonly-one-column\n"}, "column count"),
        (
            {"index": "Template, Hostname, Platform, Command\na, ^r1$, cisco_ios, show x\n"},
            "Hostname",
        ),
    ],
)
def test_an_unusable_repository_fails_loudly(monkeypatch, tmp_path, files, message) -> None:
    _checkout(monkeypatch, _write(tmp_path, files))

    with pytest.raises(tt.CustomTemplatesError, match=message):
        tt.load_custom_templates()


def test_a_symlinked_template_is_refused(monkeypatch, tmp_path) -> None:
    outside = tmp_path / "outside"
    outside.write_text("secret")
    root = tmp_path / "repo"
    _write(root, {"index": "Template, Command\nlink.textfsm, show x\n"})
    (root / "link.textfsm").symlink_to(outside)
    _checkout(monkeypatch, root)

    with pytest.raises(tt.CustomTemplatesError, match="symlink"):
        tt.load_custom_templates()


def test_a_checkout_problem_gives_no_internal_text(monkeypatch) -> None:
    @contextmanager
    def broken(repository, *, sync):
        raise RuntimeError("fatal: https://token@host/secret")
        yield

    monkeypatch.setattr(repo, "git_work_tree", broken)
    monkeypatch.setattr(repo, "find_repository", lambda: {"id": 1, "name": "mine"})

    with pytest.raises(tt.CustomTemplatesError) as caught:
        tt.load_custom_templates()

    assert "token" not in str(caught.value) and "mine" in str(caught.value)


@pytest.mark.parametrize(("rows", "expected"), [([], None), ([{"name": "a"}], {"name": "a"})])
def test_find_repository_takes_the_one_active_templates_repository(
    monkeypatch, rows, expected
) -> None:
    asked: list[tuple[str, bool]] = []

    class Service:
        def __init__(self, db) -> None: ...

        def get_repositories(self, category, active_only):
            asked.append((category, active_only))
            return rows

    monkeypatch.setattr(repo, "GitRepositoryService", Service)
    monkeypatch.setattr(repo, "get_db_session", lambda: SimpleNamespace(close=lambda: None))

    assert _REAL_FIND_REPOSITORY() == expected
    assert asked == [("templates", True)]


def test_two_active_repositories_are_refused(monkeypatch) -> None:
    class Service:
        def __init__(self, db) -> None: ...

        def get_repositories(self, category, active_only):
            return [{}, {}]

    monkeypatch.setattr(repo, "GitRepositoryService", Service)
    monkeypatch.setattr(repo, "get_db_session", lambda: SimpleNamespace(close=lambda: None))

    with pytest.raises(tt.CustomTemplatesError, match="More than one"):
        _REAL_FIND_REPOSITORY()


def test_custom_templates_first_then_ntc() -> None:
    results = asyncio.run(
        tt.parse_cli_outputs(
            TEMPLATES,
            "cisco_ios",
            [
                ("show widget", "widget abc"),
                ("show ip arp", "Internet 10.0.0.1 - aaaa.bbbb.cccc ARPA Vlan1"),
                ("show version", "nothing"),
                ("show nonsense", "x"),
            ],
        )
    )

    widget, arp, version, nonsense = results
    assert widget.rows == [{"widget": "abc"}] and widget.error is None
    assert arp.rows[0]["ip_address"] == "10.0.0.1"
    # authoritative: ntc has a "show version" template, and it is not used
    assert version.rows is None and "custom TextFSM template" in version.error
    assert nonsense.error == tt.NO_NTC_MATCH


def test_an_override_replaces_the_ntc_columns() -> None:
    [item] = asyncio.run(
        tt.parse_cli_outputs(TEMPLATES, "cisco_ios", [("show version", SHOW_VERSION)])
    )

    assert item.rows == [{"custom_host": "router1"}]


def test_no_items_starts_no_child(monkeypatch) -> None:
    monkeypatch.setattr(tt, "parse_overrides", None)

    assert asyncio.run(tt.parse_cli_outputs(TEMPLATES, "cisco_ios", [])) == []


def test_a_template_that_gets_its_child_killed_loses_its_own_command_only(monkeypatch) -> None:
    monkeypatch.setattr(
        tt.textfsm_isolated,
        "STEP_LIMITS",
        tt.textfsm_isolated.TextfsmLimits(
            item_seconds=30, cpu_seconds=2, timeout_seconds=3, max_response_bytes=1_000_000
        ),
    )
    files = {
        **FILES,
        "index": FILES["index"] + "slow.textfsm, .*, cisco_ios, show slow\n",
        "slow.textfsm": "Value X (x)\n\nStart\n  ^(a+)+${X}$$ -> Record\n",
    }

    widget, slow, version = asyncio.run(
        tt.parse_cli_outputs(
            tt.CustomTemplates(repository="mine", files=files),
            "cisco_ios",
            [
                ("show widget", "widget abc"),
                ("show slow", "a" * 60 + "!"),
                ("show version", SHOW_VERSION),
            ],
        )
    )

    assert widget.rows == [{"widget": "abc"}] and version.rows == [{"custom_host": "router1"}]
    assert slow.rows is None and slow.error and slow.custom


def test_a_copy_of_the_whole_ntc_templates_set_loads_and_parses() -> None:
    """Users start from the stock directory: no cap or index rule may refuse it."""
    stock = Path(ntc_templates.__file__).parent / "templates"

    files = tt.read_templates(stock)
    [item] = asyncio.run(
        tt.parse_cli_outputs(
            tt.CustomTemplates(repository="stock", files=files),
            "cisco_ios",
            [("show version", SHOW_VERSION)],
        )
    )

    assert len(files) > 900
    assert item.custom and item.rows[0]["hostname"] == "router1"


def test_a_repository_with_only_ttp_templates_has_no_textfsm_ones(monkeypatch, tmp_path) -> None:
    _checkout(monkeypatch, _write(tmp_path, {"ttp/a.ttp": "x"}))

    assert tt.load_custom_templates() is None


@pytest.mark.parametrize(
    "files",
    [
        {"templates/a.textfsm": "x", "ttp/a.ttp": "x"},  # the index was not pushed
        {"a.textfsm": "x", "ttp/a.ttp": "x"},
        {"README.md": "x"},  # neither kind
    ],
)
def test_textfsm_templates_without_an_index_still_fail_beside_ttp(
    monkeypatch, tmp_path, files
) -> None:
    _checkout(monkeypatch, _write(tmp_path, files))

    with pytest.raises(tt.CustomTemplatesError, match="no 'index'"):
        tt.load_custom_templates()


def test_a_symlinked_ttp_folder_does_not_excuse_a_missing_index(monkeypatch, tmp_path) -> None:
    (tmp_path / "elsewhere").mkdir()
    root = tmp_path / "repo"
    root.mkdir()
    (root / "ttp").symlink_to(tmp_path / "elsewhere")
    _checkout(monkeypatch, root)

    with pytest.raises(tt.CustomTemplatesError, match="no 'index'"):
        tt.load_custom_templates()
