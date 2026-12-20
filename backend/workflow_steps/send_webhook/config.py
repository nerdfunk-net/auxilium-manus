def get_config() -> dict:
    # The credential is referenced by name (Settings -> Credentials); no secret is ever a step
    # setting. verify_ssl=false is accepted only in development (see request_builder).
    return {
        "url": "",
        "method": "POST",
        "auth_type": "none",
        "credential_reference": "",
        "auth_header_name": "X-API-Key",
        "headers": [],
        "body_type": "json",
        "body": "",
        "per_device": False,
        "timeout_seconds": 10,
        "verify_ssl": True,
    }
