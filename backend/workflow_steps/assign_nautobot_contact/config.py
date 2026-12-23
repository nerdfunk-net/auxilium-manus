"""Default configuration for the assign-nautobot-contact step."""


def get_config() -> dict:
    return {
        "nautobot_source_id": "",
        # add: keep the existing associations. replace: the device ends up with exactly these.
        "mode": "add",
        # {kind: contact|team, id, role_id, status_id}; name / role_name / status_name are labels.
        "assignments": [],
        "dry_run": False,
    }
