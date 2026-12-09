"""Small CheckMK path and URL helpers."""

from __future__ import annotations

from urllib.parse import urlparse


def slash_to_tilde(path: str) -> str:
    """Convert a slash-delimited folder path to CheckMK tilde notation."""
    normalized = path.replace("//", "/") if path else "/"
    return normalized.replace("/", "~") if normalized else "~"


def parse_checkmk_url(url: str, site: str | None = None) -> tuple[str, str, str]:
    """Split a CheckMK server URL into (protocol, host[:port], site).

    Accepts ``http://host:8080``, ``http://host:8080/cmk`` and the longer
    ``.../cmk/check_mk/api/1.0`` forms.
    """
    raw = (url or "").strip().rstrip("/")
    if not raw:
        return "https", "", (site or "").strip()
    if raw.startswith(("http://", "https://")):
        parsed = urlparse(raw)
        protocol, host = parsed.scheme, parsed.netloc
        parts = [p for p in parsed.path.split("/") if p]
    else:
        protocol, host, parts = "https", raw.split("/", 1)[0], []
        if "/" in raw:
            parts = [p for p in raw.split("/", 1)[1].split("/") if p]
    while parts and parts[-1] in ("1.0", "api"):
        parts.pop()
    if parts and parts[-1] == "check_mk":
        parts.pop()
    return protocol, host, (parts[0] if parts else "") or (site or "").strip()
