def get_config() -> dict:
    return {
        "reference": "previous",
        "checks": ["routes", "bgp", "ospf", "interfaces", "acl", "reachability"],
        "output_key": "batfish_diff",
        "batfish_source_id": "",
        "network": "",
        "network_source": "fixed",
        "network_param": "",
        "snapshot": "",
    }
