"""More shipped workflows on the lab: ``check-vty``, ``get-backup-of-single-device``,
``set-snmp-config-cf`` (same loader and rules as ``test_gallery_runs.py``).
"""

from __future__ import annotations

import pytest

import core.database as db_mod
from core.models.device_data_records import DeviceDataRecord
from tests.integration.helpers import env as env_helpers
from tests.integration.helpers import gallery
from tests.integration.helpers.devices import running_config_lines
from tests.integration.helpers.git_scratch import fresh_clone, push_files, scratch_repository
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

SECURED = """hostname secured
!
ip access-list standard MGMT-ACL
 permit 10.0.0.0 0.255.255.255
!
line vty 0 4
 access-class MGMT-ACL in
 transport input ssh
"""
OPEN = """hostname open
!
line vty 0 4
 transport input ssh
"""
UNKNOWN_ACL = """hostname unknown-acl
!
line vty 0 4
 access-class NO-SUCH-ACL in
 transport input ssh
"""


@pytest.fixture
def session(hatchet_worker):
    s = db_mod.SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _mattermost(source, mattermost_session) -> tuple[str, str, str]:
    return (source, mattermost_session.team, mattermost_session.channel)


def test_check_vty_reports_the_devices_whose_vty_lines_are_not_secured(
    session,
    admin_user,
    ssh_credential,
    nautobot_source,
    git_repository,
    mattermost_source,
    mattermost_session,
    tmp_path,
) -> None:
    """Three backed-up configs: one secured, one without an access-class, one that names a list
    that does not exist. The last two are reported, the first is not."""
    started_ms = now_ms()
    with scratch_repository(session, git_repository) as scratch:
        push_files(
            scratch["repository"],
            tmp_path / "configs",
            {
                "configs/CityA/LAB.local.zz.running.cfg": SECURED,
                "configs/CityA/lab-2.local.zz.running.cfg": OPEN,
                "configs/CityA/switch.lab.zz.running.cfg": UNKNOWN_ACL,
            },
            "itest vty configs",
        )
        wf = gallery.instantiate(
            session,
            creator_id=admin_user.id,
            name="check-vty",
            credentials={"cisco - noc": ssh_credential},
            nautobot_source_id=nautobot_source,
            git_repository_id=scratch["id"],
            device_filter=LAB_FILTER,
            mattermost=_mattermost(mattermost_source, mattermost_session),
        )

        finished = run_and_wait(session, wf.id, admin_user.id)

    assert finished.run.status == "success"
    assert {g.status for g in finished.groups} == {"success"}
    assert {name for g in finished.groups for name in g.device_names} == LAB_NAMES
    posts = [m for m in mattermost_session.posts_since(started_ms) if m.startswith("VTY of device")]
    assert sorted(posts) == [
        "VTY of device lab-2.local.zz is not secured.",
        "VTY of device switch.lab.zz is not secured.",
    ], "the secured device LAB is not reported"


@pytest.fixture(scope="module")
def single_backup(
    hatchet_worker,
    admin_user,
    ssh_credential,
    nautobot_source,
    git_repository,
    mattermost_source,
    mattermost_session,
    tmp_path_factory,
) -> dict:
    """One run of ``get-backup-of-single-device`` for a real device and one that Nautobot does not
    know; the facts both tests below check (the run is slow, so it is made once)."""
    tmp_path = tmp_path_factory.mktemp("single-backup")
    started_ms = now_ms()
    with db_mod.SessionLocal() as db, scratch_repository(db, git_repository) as scratch:
        wf = gallery.instantiate(
            db,
            creator_id=admin_user.id,
            name="get-backup-of-single-device",
            credentials={"cisco - noc": ssh_credential},
            nautobot_source_id=nautobot_source,
            git_repository_id=scratch["id"],
            mattermost=_mattermost(mattermost_source, mattermost_session),
        )
        target = (
            f"LAB.local.zz,{env_helpers.cisco().host},cisco_ios\nitest-ghost,192.0.2.99,cisco_ios"
        )
        finished = run_and_wait(db, wf.id, admin_user.id, run_inputs={"target_devices": target})

        remote, path = fresh_clone(scratch["repository"], tmp_path / "verify")
        base = git_repository["repository"]["branch"]
        revisions = f"origin/{base}..origin/{scratch['branch']}"
        summary = {
            "status": finished.run.status,
            "steps": finished.statuses(),
            "files": sorted(
                str(p.relative_to(path)) for p in (path / "configs").rglob("*") if p.is_file()
            ),
            "commits": [c.message.strip() for c in remote.iter_commits(revisions)],
            "markers": sorted(
                r.device_name
                for r in db.query(DeviceDataRecord).filter_by(storage_key="backup_checked")
            ),
            "posts": [
                m
                for m in mattermost_session.posts_since(started_ms)
                if m.startswith(("Backup of", "Failed to get"))
            ],
        }
    return summary


def test_get_backup_of_single_device_backs_up_the_one_it_can_and_reports_the_other(
    single_backup,
) -> None:
    assert single_backup["status"] == "success"
    steps = single_backup["steps"]
    assert steps["get-nautobot-attributes-2"] == "partial", "the ghost fails here, the real one not"
    assert steps["get-device-configs-3"] == "success"
    assert single_backup["files"] == [
        "configs/CityA/LAB.local.zz.running.cfg",
        "configs/CityA/LAB.local.zz.startup.cfg",
    ]
    assert len(single_backup["commits"]) == 1
    assert single_backup["commits"][0].startswith("Backup of ")
    assert single_backup["markers"] == ["LAB.local.zz"]
    assert "Backup of 1 devices finished" in single_backup["posts"]
    assert any(m.startswith("Failed to get configs from") for m in single_backup["posts"])


@pytest.mark.xfail(
    strict=True,
    reason="IT-05: the failure post uses {device_name}, which notify-mattermost does not know "
    "({devices} and {device.name} are the placeholders); it renders as nothing",
)
def test_the_failure_post_names_the_device_that_failed(single_backup) -> None:
    assert "Failed to get configs from itest-ghost" in single_backup["posts"]


SNMP_YAML = """snmp-id-1:
  user: itestmonitor
  group: NETOPS
  auth_protocol: sha
  auth_password: itest-auth-password-1
  priv_protocol: aes 128
  priv_password: itest-priv-password-1
  access: ""
"""
ADD_USER = (
    "snmp-server user itestmonitor NETOPS v3 auth sha itest-auth-password-1 "
    "priv aes 128 itest-priv-password-1"
)


def _dry_runs(finished) -> dict[str, dict]:
    """What the deploy step would send, by device name (``host`` and ``commands``)."""
    node_id = "deploy-rendered-template-7"
    devices = (finished.steps[node_id].output or {})["outcomes"]["success"]["devices"].values()
    return {d["name"]: d["dry_run_results"][node_id] for d in devices}


def test_set_snmp_config_cf_dry_run(
    session,
    admin_user,
    ssh_credential,
    nautobot_source,
    git_repository,
    mattermost_source,
    mattermost_session,
    tmp_path,
) -> None:
    before = running_config_lines("^snmp-server")
    with scratch_repository(session, git_repository) as scratch:
        push_files(scratch["repository"], tmp_path / "yaml1", {"data/snmp-config.yaml": SNMP_YAML})
        wf = gallery.instantiate(
            session,
            creator_id=admin_user.id,
            name="set-snmp-config-cf",
            credentials={"cisco - noc": ssh_credential},
            nautobot_source_id=nautobot_source,
            git_repository_id=scratch["id"],
            device_filter=LAB_FILTER,
            mattermost=_mattermost(mattermost_source, mattermost_session),
        )
        finished = run_and_wait(session, wf.id, admin_user.id)
        assert finished.run.status == "success"
        with_entry = _dry_runs(finished)
        assert set(with_entry) == LAB_NAMES
        has_community = {
            name: "snmp-server community snmpcommunity RO" in before[dry["host"]]
            for name, dry in with_entry.items()
        }
        for name, dry in with_entry.items():
            commands = dry["commands"]
            assert commands[-1] == ADD_USER, f"{name}: the new user comes last"
            assert ("no snmp-server community snmpcommunity" in commands) is has_community[name]

        # Without an entry for the device's key nothing is reconciled for SNMPv3: the existing
        # users stay, only the SNMPv1 communities are removed.
        push_files(
            scratch["repository"],
            tmp_path / "yaml2",
            {"data/snmp-config.yaml": SNMP_YAML.replace("snmp-id-1", "snmp-id-other")},
        )
        again = run_and_wait(session, wf.id, admin_user.id)

        assert again.run.status == "success"
        without_entry = {n: d["commands"] for n, d in _dry_runs(again).items()}
        assert all("snmp-server user" not in c for cmds in without_entry.values() for c in cmds)
        assert set(without_entry) == {n for n, has in has_community.items() if has}
        removal = ["no snmp-server community snmpcommunity"]
        assert all(cmds == removal for cmds in without_entry.values())

    assert running_config_lines("^snmp-server") == before, "a dry run must not change a device"
