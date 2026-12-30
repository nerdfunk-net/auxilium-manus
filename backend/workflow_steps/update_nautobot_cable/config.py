from __future__ import annotations


def get_config() -> dict:
    return {
        "nautobot_source_id": "",
        # Parsed "show cdp neighbors detail" rows on the device, e.g.
        # parsed.<run-command node>.<command>.parsed
        "neighbors_path": "",
        # add_only | replace | sync
        "mode": "add_only",
        # sync only: run_devices (both ends in this run) | all_cables
        "sync_scope": "run_devices",
        "cable_status": "Connected",
        "dry_run": True,
    }
