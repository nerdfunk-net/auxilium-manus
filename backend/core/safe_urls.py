"""Outbound URL policy for admin-configured HTTP integrations (ISE, Nautobot, Git)."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from urllib.parse import urlparse

from core.config import settings

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_BLOCKED_HOSTNAMES = frozenset({"metadata.google.internal"})

_ALLOWED_GIT_SCHEMES = frozenset({"https", "ssh", "git+ssh"})
_SCP_LIKE_PATTERN = re.compile(r"^(?:[A-Za-z0-9_.-]+@)?[A-Za-z0-9_.-]+:(?!//)\S+$")


class UnsafeURLError(ValueError):
    """Raised when a source URL violates the outbound HTTP policy."""


def validate_outbound_http_url(url: str, *, resolve_dns: bool = True) -> str:
    """Return a normalized URL or raise ``UnsafeURLError``.

    Allows RFC1918 / normal corporate hosts. Blocks non-http(s) schemes,
    URL userinfo, link-local / metadata targets, and (by default) loopback.
    When ``resolve_dns`` is True, every resolved A/AAAA address is checked
    (mitigates simple DNS rebinding between configure and request).
    """
    raw = (url or "").strip()
    if not raw:
        raise UnsafeURLError("URL is required")

    parsed = urlparse(raw)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        raise UnsafeURLError(f"URL scheme must be http or https, got {parsed.scheme!r}")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeURLError("URL must not contain embedded credentials")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise UnsafeURLError("URL host is required")
    if host in _BLOCKED_HOSTNAMES:
        raise UnsafeURLError(f"URL host is not allowed: {host}")

    # Literal IP in the URL
    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None
    if literal_ip is not None:
        _assert_ip_allowed(literal_ip)

    if resolve_dns:
        _assert_resolved_hosts_allowed(host)

    return raw.rstrip("/")


async def validate_outbound_http_url_async(url: str) -> str:
    """``validate_outbound_http_url(url, resolve_dns=True)`` off the event loop.

    ``_assert_resolved_hosts_allowed`` calls the blocking ``socket.getaddrinfo``.
    Callers that run inside ``async def`` (the external-API clients) must not stall
    the event loop on DNS, so the whole validation is pushed to a worker thread.
    Synchronous callers reached only from the threadpool keep using
    ``validate_outbound_http_url`` directly.
    """
    return await asyncio.to_thread(validate_outbound_http_url, url, resolve_dns=True)


def validate_source_transport(url: str, *, verify_ssl: bool, resolve_dns: bool = True) -> str:
    """``validate_outbound_http_url`` plus the transport rules for credential-bearing sources.

    Outside ``ENV=development`` the URL must be ``https`` and ``verify_ssl`` must be ``True``:
    a source sends its credential (HTTP Basic / bearer token) on every request, so a downgraded
    transport hands it to anybody on the path. Mirrors ``core.production_guards`` (vault, V1) and
    ``services.secret_manager.transport_policy`` (SM2), per source row instead of per env var.
    """
    safe_url = validate_outbound_http_url(url, resolve_dns=resolve_dns)
    if settings.environment == "development":
        return safe_url
    if urlparse(safe_url).scheme.lower() != "https":
        raise UnsafeURLError("Source URL must use https outside development")
    if not verify_ssl:
        raise UnsafeURLError(
            "verify_ssl=false is not allowed outside development; install the CA certificate "
            "(INSTALL_CERTIFICATE_FILES) or use the development environment"
        )
    return safe_url


async def validate_source_transport_async(url: str, *, verify_ssl: bool) -> str:
    """``validate_source_transport`` with DNS resolution, off the event loop."""
    return await asyncio.to_thread(
        validate_source_transport, url, verify_ssl=verify_ssl, resolve_dns=True
    )


def validate_git_remote_url(url: str, *, resolve_dns: bool = True, verify_ssl: bool = True) -> str:
    """Return a normalized git remote or raise ``UnsafeURLError``.

    Allows https (via ``validate_outbound_http_url``), ssh, git+ssh, and
    scp-like ``git@host:path``. Rejects ``file://`` and bare filesystem paths.
    ``http://`` is rejected everywhere except when ``ENV=development`` (the
    default) — production deployments must set ``ENV=production`` to enforce
    https/ssh only, matching ``core.production_guards``.
    """
    raw = (url or "").strip()
    if not raw:
        raise UnsafeURLError("URL is required")
    if raw.startswith("-"):
        raise UnsafeURLError("Git remote URL must not start with '-'")

    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()

    if scheme == "https":
        safe = validate_outbound_http_url(raw, resolve_dns=resolve_dns)
        if settings.environment != "development" and not verify_ssl:
            raise UnsafeURLError(
                "verify_ssl=false is not allowed outside development; install the CA certificate "
                "(INSTALL_CERTIFICATE_FILES) or use the development environment"
            )
        return safe

    if scheme in ("ssh", "git+ssh"):
        host = (parsed.hostname or "").strip()
        _assert_git_host_allowed(host, resolve_dns=resolve_dns)
        return raw

    if scheme == "http" and settings.environment == "development":
        host = (parsed.hostname or "").strip()
        _assert_git_host_allowed(host, resolve_dns=resolve_dns)
        return raw.rstrip("/")

    if scheme:
        raise UnsafeURLError(f"Git remote URL must use https or ssh, got {scheme!r}")

    if not raw.startswith(("/", "\\")) and _SCP_LIKE_PATTERN.match(raw):
        host_part = raw.split(":", 1)[0]
        host = host_part.split("@", 1)[-1] if "@" in host_part else host_part
        _assert_git_host_allowed(host, resolve_dns=resolve_dns)
        return raw

    raise UnsafeURLError("Git remote URL must use https or ssh, not a filesystem path")


def _assert_git_host_allowed(host: str, *, resolve_dns: bool) -> None:
    normalized = (host or "").strip().lower()
    if not normalized:
        raise UnsafeURLError("URL host is required")
    if normalized in _BLOCKED_HOSTNAMES:
        raise UnsafeURLError(f"URL host is not allowed: {normalized}")
    try:
        literal_ip = ipaddress.ip_address(normalized)
    except ValueError:
        literal_ip = None
    if literal_ip is not None:
        _assert_ip_allowed(literal_ip)
    if resolve_dns:
        _assert_resolved_hosts_allowed(normalized)


def _assert_resolved_hosts_allowed(host: str) -> None:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"URL host could not be resolved: {host}") from exc
    if not infos:
        raise UnsafeURLError(f"URL host could not be resolved: {host}")
    for info in infos:
        sockaddr = info[4]
        _assert_ip_allowed(ipaddress.ip_address(sockaddr[0]))


def assert_address_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
    """Refuse a connect target the outbound policy never allows (loopback, link-local, ...).

    An IPv4-mapped IPv6 address (``::ffff:127.0.0.1``) is judged as the IPv4 address it wraps.
    """
    mapped = getattr(ip, "ipv4_mapped", None)
    _assert_ip_allowed(mapped if mapped is not None else ip)


def _assert_ip_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
    if ip.is_unspecified or ip.is_multicast:
        raise UnsafeURLError(f"URL resolves to a disallowed address: {ip}")
    if ip.is_loopback:
        if not getattr(settings, "allow_loopback_source_urls", False):
            raise UnsafeURLError(f"URL resolves to loopback address: {ip}")
        return
    if ip.is_link_local:
        raise UnsafeURLError(f"URL resolves to link-local address: {ip}")
    # Intentionally allow is_private (RFC1918) for on-prem ISE/Nautobot.
