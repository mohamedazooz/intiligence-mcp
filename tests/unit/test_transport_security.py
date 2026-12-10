"""Regression tests for the MCP HTTP Host/Origin allowlist."""

from intiligence_mcp.server import mcp


def test_streamable_http_keeps_dns_rebinding_protection_and_allows_compose_hosts() -> None:
    security = mcp.settings.transport_security

    assert security is not None
    assert security.enable_dns_rebinding_protection is True
    assert "intiligence-mcp:8000" in security.allowed_hosts
    assert "mpa-intiligence-mcp:8000" in security.allowed_hosts
    assert "http://intiligence-mcp:8000" in security.allowed_origins
    assert "http://mpa-intiligence-mcp:8000" in security.allowed_origins
    assert "*" not in security.allowed_hosts
    assert "*" not in security.allowed_origins
