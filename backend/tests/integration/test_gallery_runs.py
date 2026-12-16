"""Gallery workflows run for real against the lab, through Hatchet.

The shipped graph is used as it is. ``helpers/gallery.py`` only rewrites the references that
exist on the author's system (credential, Nautobot source, saved inventory, git repository).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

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
            credentials={"cisco - noc": ssh_credential},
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


def _lab_workflow(session, admin_user, name, *, ssh_credential, nautobot_source, **extra):
    return gallery.instantiate(
        session,
        creator_id=admin_user.id,
        name=name,
        credentials={"cisco - noc": ssh_credential},
        nautobot_source_id=nautobot_source,
        device_filter=LAB_FILTER,
        **extra,
    )


@pytest.mark.usefixtures("require_nautobot")
def test_simple_run_command_on_device(session, admin_user, ssh_credential, nautobot_source) -> None:
    """Two deviations from the shipped graph: its only command step is disabled by the author
    (switched on here), and it parses with TTP, a separate container the lab lacks (TextFSM)."""
    wf = _lab_workflow(
        session,
        admin_user,
        "simple-run-command-on-device",
        ssh_credential=ssh_credential,
        nautobot_source=nautobot_source,
        overrides={"run-command-3": {"parser": "textfsm", "ttp_source_id": ""}},
        enable=frozenset({"run-command-3"}),
    )

    finished = run_and_wait(session, wf.id, admin_user.id)

    assert finished.run.status == "success"
    assert set(finished.statuses().values()) == {"success"}
    assert {g.status for g in finished.groups} == {"success"}
    assert finished.devices("run-command-3", "success") == LAB_NAMES
    devices = (finished.steps["run-command-3"].output or {})["outcomes"]["success"]["devices"]
    for device in devices.values():
        (row,) = device["parsed"]["parsed"]["show version"]["parsed"]
        assert row["version"] and row["hostname"], f"{device['name']}: show version was not parsed"


@pytest.mark.usefixtures("require_nautobot")
def test_get_device_and_update_attributes(
    session, admin_user, ssh_credential, nautobot_source
) -> None:
    """As shipped: Update Attribute is disabled in the file, so only the routing is exercised."""
    wf = _lab_workflow(
        session,
        admin_user,
        "get-device-and-update-atributes",
        ssh_credential=ssh_credential,
        nautobot_source=nautobot_source,
    )

    finished = run_and_wait(session, wf.id, admin_user.id)

    assert finished.run.status == "success"
    # CityA sits under State A in the lab, so every device takes the "State A" route.
    assert finished.devices("route-on-attribute-4", "State A") == LAB_NAMES
    assert finished.devices("route-on-attribute-4", "unmatched") == set()
    assert "update-attribute-3" not in finished.steps, "a disabled step does not run"


def _routes(finished) -> dict[str, set[str]]:
    """Which devices the age check sent down each route."""
    return {
        handle: finished.devices("route-on-attribute-4", handle)
        for handle in ("no_marker", "too_old", "unmatched")
    }


def _check_posts(mattermost_session, since_ms: int) -> list[str]:
    """Posts of the check-backup-age workflow (the channel is shared with other messages)."""
    return [
        m
        for m in mattermost_session.posts_since(since_ms)
        if m.startswith("The backup of ")
    ]


@pytest.mark.usefixtures("require_nautobot")
def test_check_backup_age(
    session,
    admin_user,
    ssh_credential,
    nautobot_source,
    git_repository,
    mattermost_source,
    mattermost_session,
) -> None:
    """Backups first, then the age check on the same repository; then without any marker."""
    mattermost = (mattermost_source, mattermost_session.team, mattermost_session.channel)
    with scratch_repository(session, git_repository) as scratch:
        common = {
            "ssh_credential": ssh_credential,
            "nautobot_source": nautobot_source,
            "git_repository_id": scratch["id"],
            "mattermost": mattermost,
        }
        backups = _lab_workflow(session, admin_user, "get-backups", **common)
        assert run_and_wait(session, backups.id, admin_user.id).run.status == "success"

        started_ms = now_ms()
        check = _lab_workflow(session, admin_user, "check-backup-age", **common)
        fresh = run_and_wait(session, check.id, admin_user.id)

        assert fresh.run.status == "success"
        assert _routes(fresh) == {"no_marker": set(), "too_old": set(), "unmatched": LAB_NAMES}
        assert _check_posts(mattermost_session, started_ms) == []

        # An old marker: three days ago is "too old" (the route is `> 1` day).
        session.query(DeviceDataRecord).update(
            {DeviceDataRecord.updated_at: datetime.now(UTC) - timedelta(days=3)}
        )
        session.commit()
        started_ms = now_ms()
        old = run_and_wait(session, check.id, admin_user.id)
        assert old.run.status == "success"
        assert _routes(old) == {"no_marker": set(), "too_old": LAB_NAMES, "unmatched": set()}
        assert sorted(_check_posts(mattermost_session, started_ms)) == sorted(
            f"The backup of {name} is 3 days old!" for name in LAB_NAMES
        )

        # No marker at all: "could not be checked", one post per device.
        session.query(DeviceDataRecord).delete()
        session.commit()
        started_ms = now_ms()
        unmarked = run_and_wait(session, check.id, admin_user.id)
        assert unmarked.run.status == "success"
        assert _routes(unmarked) == {"no_marker": LAB_NAMES, "too_old": set(), "unmatched": set()}
        posts = _check_posts(mattermost_session, started_ms)
        assert sorted(posts) == sorted(
            f"The backup of {name} could not be checked: no backup file, no commit or no "
            "backup-check marker was found. See the run."
            for name in LAB_NAMES
        )
