"""Gallery workflows that deploy configuration to the lab devices.

Both shipped graphs end in ``deploy-rendered-template`` with ``dry_run: true``. They get their
desired state from a config context, which each test creates for the three devices and deletes
afterwards (``helpers/nautobot_context.py``).

What is run for real is limited to what the test can take back: see ``doc/INTEGRATION_TESTS.md``
("Device writes"). The SNMP workflow is only run as a dry run, because its template removes SNMPv3
users and SNMPv1 communities the app cannot recreate (it does not know their passwords).
"""

from __future__ import annotations

import json
import re
import uuid

import pytest

import core.database as db_mod
from core.passphrase_cipher import encrypt_with_passphrase
from tests.integration.helpers import faults, gallery
from tests.integration.helpers.hatchet_runs import run_and_wait
from tests.integration.helpers.mattermost import now_ms
from tests.integration.helpers.nautobot_context import config_context
from tests.integration.helpers.seed import seed_shared_secret

pytestmark = [
    pytest.mark.integration,
    pytest.mark.hatchet,
    pytest.mark.mutations,
    pytest.mark.usefixtures(
        "require_postgres",
        "require_cisco_device",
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
SHARED_SECRET = "itest-shared-secret-passphrase"


@pytest.fixture
def session(hatchet_worker):
    s = db_mod.SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _device_lines(pattern: str) -> dict[str, str]:
    """``show running-config | include <pattern>`` of every lab device (passwords hidden)."""
    from services.network.netmiko.connection import NetmikoDeviceSession
    from tests.integration.helpers import env as env_helpers

    cisco = env_helpers.cisco()
    state = {}
    for host in faults.healthy_hosts():
        session = NetmikoDeviceSession(
            host=host,
            device_type="cisco_ios",
            username=cisco.username,
            password=cisco.password,
            timeout=15,
        )
        session.connect()
        try:
            output = session._connection.send_command(f"show running-config | include {pattern}")
        finally:
            session.disconnect()
        state[host] = re.sub(r"(secret|password)\s+\d\s+\S+", r"\1 <hidden>", output).strip()
    return state


def test_set_snmp_config_dry_run_changes_nothing(
    session, admin_user, ssh_credential, nautobot_source, mattermost_source, mattermost_session
) -> None:
    desired = [
        {
            "user": "itestmonitor",
            "group": "NETOPS",
            "auth_protocol": "sha",
            "auth_password": "itest-auth-password-1",
            "priv_protocol": "aes 128",
            "priv_password": "itest-priv-password-1",
            "access": "",
        }
    ]
    before = _device_lines("^snmp-server")
    started_ms = now_ms()
    with config_context(LAB_NAMES, {"snmp": desired}):
        wf = gallery.instantiate(
            session,
            creator_id=admin_user.id,
            name="set-snmp-config-cc",
            credentials={"cisco - noc": ssh_credential},
            nautobot_source_id=nautobot_source,
            device_filter=LAB_FILTER,
            mattermost=(mattermost_source, mattermost_session.team, mattermost_session.channel),
        )
        finished = run_and_wait(session, wf.id, admin_user.id)

    assert finished.run.status == "success"
    assert set(finished.statuses().values()) == {"success"}
    assert finished.devices("deploy-rendered-template-7", "success") == LAB_NAMES

    add_user = (
        "snmp-server user itestmonitor NETOPS v3 auth sha itest-auth-password-1 "
        "priv aes 128 itest-priv-password-1"
    )
    for name, device in _devices(finished, "deploy-rendered-template-7").items():
        dry = device["dry_run_results"]["deploy-rendered-template-7"]
        assert dry["would_deploy"] is True
        commands = dry["commands"]
        assert commands[-1] == add_user, f"{name}: the new user comes last"
        has_community = "snmp-server community snmpcommunity RO" in before[dry["host"]]
        assert ("no snmp-server community snmpcommunity" in commands) is has_community

    assert _device_lines("^snmp-server") == before, "a dry run must not change a device"
    posts = [m for m in mattermost_session.posts_since(started_ms) if m.startswith("Configured ")]
    assert sorted(posts) == sorted(f"Configured 1 devices {{{n}}}" for n in LAB_NAMES)


def _devices(finished, node_id: str) -> dict[str, dict]:
    outcome = (finished.steps[node_id].output or {})["outcomes"]["success"]["devices"]
    return {d["name"]: d for d in outcome.values()}


def _credentials_context(username: str, password: str, *, remove_others: str) -> dict:
    return {
        "credentials": {
            "settings": {"remove_other_users": remove_others},
            "users": [
                {
                    "username": username,
                    "password": encrypt_with_passphrase(password, SHARED_SECRET),
                    "privilege": 15,
                    "level": "",
                }
            ],
        }
    }


def _credentials_workflow(
    session, admin_user, ssh_credential, nautobot_source, mattermost, *, dry_run: bool
):
    shared = seed_shared_secret(session, name="itest-shared-secret", passphrase=SHARED_SECRET)
    return gallery.instantiate(
        session,
        creator_id=admin_user.id,
        name="set-credentials",
        credentials={"cisco - noc": ssh_credential, "shared-secret": shared},
        nautobot_source_id=nautobot_source,
        device_filter=LAB_FILTER,
        mattermost=mattermost,
        overrides={"deploy-rendered-template-6": {"dry_run": dry_run}},
    )


def test_set_credentials_dry_run_shows_what_remove_other_users_would_do(
    session, admin_user, ssh_credential, nautobot_source, mattermost_source, mattermost_session
) -> None:
    username, password = "itestuser1", "itest-Passw0rd-1"
    before = _device_lines("^username")
    mattermost = (mattermost_source, mattermost_session.team, mattermost_session.channel)
    with config_context(LAB_NAMES, _credentials_context(username, password, remove_others="true")):
        wf = _credentials_workflow(
            session, admin_user, ssh_credential, nautobot_source, mattermost, dry_run=True
        )
        finished = run_and_wait(session, wf.id, admin_user.id)

    assert finished.run.status == "success"
    assert finished.devices("deploy-rendered-template-6", "success") == LAB_NAMES
    for name, device in _devices(finished, "deploy-rendered-template-6").items():
        dry = device["dry_run_results"]["deploy-rendered-template-6"]
        commands = dry["commands"]
        assert commands[0] == f"username {username} privilege 15 secret ***REDACTED***"
        # remove_other_users removes every other local user, the one the app logs in with included.
        # This is why this workflow is never run for real with that setting in the lab.
        existing = {line.split()[1] for line in before[dry["host"]].splitlines() if line}
        assert {c.removeprefix("no username ") for c in commands[1:]} == existing, name

    assert _device_lines("^username") == before, "a dry run must not change a device"
    stored = json.dumps({k: v.output for k, v in finished.steps.items()}, default=str)
    assert password not in stored, "the decrypted password must not be stored in a step result"


def _in_config_mode(host: str, commands: list[str]) -> None:
    from services.network.netmiko.connection import NetmikoDeviceSession
    from tests.integration.helpers import env as env_helpers

    cisco = env_helpers.cisco()
    session = NetmikoDeviceSession(
        host=host,
        device_type="cisco_ios",
        username=cisco.username,
        password=cisco.password,
        timeout=15,
    )
    session.connect()
    try:
        # The echo check is off: on the "switch" device Netmiko times out reading the echo back
        # although the command was applied.
        session._connection.send_config_set(commands, cmd_verify=False, read_timeout=30)
    finally:
        session.disconnect()


def _hosts_with_user(username: str) -> set[str]:
    return {host for host, lines in _device_lines(f"^username {username}").items() if lines}


def _real_credentials_run(
    session,
    admin_user,
    ssh_credential,
    nautobot_source,
    mattermost_source,
    mattermost_session,
    *,
    password: str,
):
    """Set-credentials for real with one new user; the user is removed again in ``finally``.

    Returns ``(finished run, hosts that have the user right after the run)``.
    """
    username = f"itest{uuid.uuid4().hex[:8]}"
    mattermost = (mattermost_source, mattermost_session.team, mattermost_session.channel)
    try:
        with config_context(
            LAB_NAMES, _credentials_context(username, password, remove_others="false")
        ):
            wf = _credentials_workflow(
                session, admin_user, ssh_credential, nautobot_source, mattermost, dry_run=False
            )
            finished = run_and_wait(session, wf.id, admin_user.id)
        stored = json.dumps({k: v.output for k, v in finished.steps.items()}, default=str)
        assert password not in stored, "the decrypted password must not be stored in a step result"
        return finished, _hosts_with_user(username)
    finally:
        for host in faults.healthy_hosts():
            _in_config_mode(host, [f"no username {username}"])


def _host_of(finished, node_id: str, handle: str) -> set[str]:
    outcome = (finished.steps[node_id].output or {})["outcomes"].get(handle) or {}
    return {d["primary_ip4"] for d in outcome.get("devices", {}).values()}


def test_set_credentials_adds_a_user_and_leaves_the_others(
    session, admin_user, ssh_credential, nautobot_source, mattermost_source, mattermost_session
) -> None:
    """The real write: one new local user on every device, removed again in ``finally``."""
    before = _device_lines("^username")

    finished, hosts = _real_credentials_run(
        session,
        admin_user,
        ssh_credential,
        nautobot_source,
        mattermost_source,
        mattermost_session,
        password=f"itest-{uuid.uuid4().hex[:8]}",
    )

    assert finished.run.status == "success"
    assert finished.devices("deploy-rendered-template-6", "success") == LAB_NAMES
    assert hosts == set(faults.healthy_hosts()), "every device has the new user"
    assert _device_lines("^username") == before, "the test user was not removed again"


@pytest.mark.xfail(
    strict=True,
    reason="IT-01: a device that refuses the line ('% Invalid Password length - must contain 1 to "
    "25 characters') is still reported as success; the CLI refusal marker list does not know it",
)
def test_set_credentials_does_not_report_success_for_a_refusing_device(
    session, admin_user, ssh_credential, nautobot_source, mattermost_source, mattermost_session
) -> None:
    """A 38-character password: IOS refuses it (the L2 image takes it). Only the devices that
    really got the user may leave the deploy step through ``success``."""
    finished, hosts = _real_credentials_run(
        session,
        admin_user,
        ssh_credential,
        nautobot_source,
        mattermost_source,
        mattermost_session,
        password=f"itest-{uuid.uuid4().hex}",
    )

    assert _host_of(finished, "deploy-rendered-template-6", "success") == hosts
