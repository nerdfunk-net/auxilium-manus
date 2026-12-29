"""Default configuration for the set-default-attributes step."""


def get_config() -> dict:
    return {
        "mode": "manual",
        "overwrite": False,
        # Used by the editor only, to list tags and custom fields; the executor never reads it.
        "nautobot_source_id": "",
        "attributes": {
            "role": {"enabled": False, "value": ""},
            "status": {"enabled": False, "value": ""},
            "location": {"enabled": False, "value": ""},
            "platform": {"enabled": False, "value": ""},
            "secrets_group": {"enabled": False, "value": ""},
            "tenant": {"enabled": False, "value": ""},
            "software_version": {"enabled": False, "value": ""},
            "serial": {"enabled": False, "value": ""},
            "asset_tag": {"enabled": False, "value": ""},
            "tags": {"enabled": False, "value": []},
            "device_type": {"enabled": False, "model": "", "manufacturer": ""},
            "rack": {"enabled": False, "value": ""},
            "face": {"enabled": False, "value": ""},
            "position": {"enabled": False, "value": ""},
            "interface_type": {"enabled": False, "value": ""},
            "custom_fields": {},
            "interfaces": [],
        },
        "git": {
            "git_repository_id": None,
            "filename_pattern": "*.yaml",
            "directory": "",
        },
    }
