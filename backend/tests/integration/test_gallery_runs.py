"""Gallery workflows run for real against the lab, through Hatchet.

The shipped graph is used as it is. ``helpers/gallery.py`` only rewrites the references that
exist on the author's system (credential, Nautobot source, saved inventory, git repository).
"""

from __future__ import annotations

import pytest

import core.database as db_mod
from core.models.device_data_records import DeviceDataRecord
from tests.integration.helpers import gallery
from tests.integration.helpers.git_scratch import fresh_clone, scratch_repository
from tests.integration.helpers.hatchet_runs import run_and_wait
from tests.integration.helpers.mattermost import now_ms

pytestmark = [
    pytest.mark.integration,
    pytest.mark.hatchet,
    pytest.mark.mutations,
    pytest.mark.usefixtures(
        "require_postgres",
        "require_cisco_device",
        "require_gitea",
        "require_nautobot",
        "require_mattermost",
        "clean_tables",
    ),
]

LAB_NAMES = frozenset({"LAB.local.zz", "lab-2.local.zz", "switch.lab.zz"})
LAB_FILTER = {
    "logic": "AND",
    "negate": False,
    "id": "root",
    "items": [{"field": "tag", "operator": "equals", "value": "lab"}],
}


@pytest.fixture
def session(hatchet_worker):
    s = db_mod.SessionLocal()
    try:
        yield s
    finally:
        s.close()


def test_get_backups(
    session,
    admin_user,
    ssh_credential,
    nautobot_source,
    git_repository,
    mattermost_source,
    mattermost_session,
    tmp_path,
) -> None:
    started_ms = now_ms()
    with scratch_repository(session, git_repository) as scratch:
        wf = gallery.instantiate(
            session,
            creator_id=admin_user.id,
            name="get-backups",
            credential=ssh_credential,
            nautobot_source_id=nautobot_source,
            git_repository_id=scratch["id"],
            device_filter=LAB_FILTER,
            mattermost=(mattermost_source, mattermost_session.team, mattermost_session.channel),
        )

        finished = run_and_wait(session, wf.id, admin_user.id)

        assert finished.run.status == "success"
        assert set(finished.statuses().values()) == {"success"}, finished.statuses()
        assert {g.status for g in finished.groups} == {"success"}
        assert {name for g in finished.groups for name in g.device_names} == LAB_NAMES

        remote, path = fresh_clone(scratch["repository"], tmp_path)
        expected = {
            f"configs/CityA/{name}.{kind}.cfg"
            for name in LAB_NAMES
            for kind in ("running", "startup")
        }
        written = {str(p.relative_to(path)) for p in (path / "configs").rglob("*") if p.is_file()}
        assert written == expected
        assert all((path / rel).read_text().strip() for rel in expected), "a backup is empty"

        commits = list(remote.iter_commits(f"origin/main..origin/{scratch['branch']}"))
        assert len(commits) == 1, "one commit per run, as the workflow notes promise"
        assert commits[0].message.startswith("Backup of ")

        # Store in DB marks every backed-up device (a later run reads it back as "backup age").
        marked = {
            r.device_name
            for r in session.query(DeviceDataRecord).filter_by(storage_key="backup_checked")
        }
        assert marked == LAB_NAMES

        # The closing notification really arrived in the channel (read back with another request).
        assert "Backup of 3 devices finished" in mattermost_session.posts_since(started_ms)
