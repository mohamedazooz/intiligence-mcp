"""MCP server exposing bounded research acquisition tools."""

import sys
from typing import BinaryIO

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from intiligence_mcp.acquisition.captcha.detector import detect_challenge
from intiligence_mcp.acquisition.captcha.escalation import escalate_challenge
from intiligence_mcp.acquisition.http import fetch_url
from intiligence_mcp.config import settings
from intiligence_mcp.extraction.trafilatura_adapter import extract_main_text
from intiligence_mcp.policy.robots import robots_policy
from intiligence_mcp.research.github import GitHubResearchError, inspect_public_repository
from intiligence_mcp.security.url_policy import validate_url
from intiligence_mcp.storage.claims import ClaimLedger
from intiligence_mcp.storage.evidence import EvidenceStore
from intiligence_mcp.storage.indicators import IndicatorStore, extract_indicators
from intiligence_mcp.storage.source_registry import SourceRegistry

_source_registry = SourceRegistry(settings.source_registry_path)
_evidence_store = EvidenceStore(settings.source_registry_path)
_claim_ledger = ClaimLedger(settings.source_registry_path)
_indicator_store = IndicatorStore(settings.source_registry_path)

mcp = FastMCP(
    "Intiligence MCP",
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[
            "intiligence-mcp:8000",
            "mpa-intiligence-mcp:8000",
            "localhost:8000",
            "127.0.0.1:8000",
        ],
        allowed_origins=[
            "http://intiligence-mcp:8000",
            "http://mpa-intiligence-mcp:8000",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ],
    ),
)


@mcp.tool()
async def research_fetch(url: str) -> dict:
    """Fetch a public HTTP(S) page under SSRF, redirect, and response-size controls."""
    validate_url(
        url,
        allow_private=settings.allow_private_networks,
        allowlist=settings.domains(settings.domain_allowlist),
        denylist=settings.domains(settings.domain_denylist),
        allow_temporary_dns_failure=(
            settings.require_egress_proxy and bool(settings.egress_proxy_url.strip())
        ),
    )
    if not await robots_policy.can_fetch(url):
        return {"url": url, "status": "blocked_by_robots_txt"}
    html, final_url = await fetch_url(url)
    challenge = detect_challenge(html)
    if challenge.detected:
        escalation = escalate_challenge(challenge.category)
        return {
            "url": final_url,
            "status": escalation.status,
            "challenge": challenge.category,
            "evidence": list(challenge.evidence),
        }
    text = extract_main_text(html, final_url)
    source = _source_registry.add(final_url)
    evidence = _evidence_store.save(source.source_id, text)
    return {
        "url": final_url,
        "status": "ok",
        "text": text,
        "source_id": source.source_id,
        "evidence_id": evidence.evidence_id,
        "content_sha256": evidence.content_sha256,
        "captured_at": evidence.captured_at,
    }


@mcp.tool()
async def research_check_robots(url: str) -> dict:
    """Check whether robots.txt permits fetching a public HTTP(S) URL."""
    validate_url(
        url,
        allow_private=settings.allow_private_networks,
        allowlist=settings.domains(settings.domain_allowlist),
        denylist=settings.domains(settings.domain_denylist),
        allow_temporary_dns_failure=(
            settings.require_egress_proxy and bool(settings.egress_proxy_url.strip())
        ),
    )
    allowed = await robots_policy.can_fetch(url)
    return {"url": url, "allowed": allowed, "policy": "robots.txt"}


@mcp.tool()
async def research_register_source(url: str, title: str | None = None) -> dict:
    """Register a public source URL with a stable ID and first-seen timestamp."""
    validate_url(
        url,
        allow_private=settings.allow_private_networks,
        allowlist=settings.domains(settings.domain_allowlist),
        denylist=settings.domains(settings.domain_denylist),
        allow_temporary_dns_failure=(
            settings.require_egress_proxy and bool(settings.egress_proxy_url.strip())
        ),
    )
    record = _source_registry.add(url, title)
    return {
        "source_id": record.source_id,
        "url": record.url,
        "host": record.host,
        "title": record.title,
        "first_seen_at": record.first_seen_at,
    }


@mcp.tool()
async def research_get_evidence(evidence_id: str) -> dict:
    """Retrieve a previously captured evidence record by its stable ID."""
    record = _evidence_store.get(evidence_id)
    if record is None:
        return {"status": "not_found", "evidence_id": evidence_id}
    return {
        "status": "ok",
        "evidence_id": record.evidence_id,
        "source_id": record.source_id,
        "content_sha256": record.content_sha256,
        "captured_at": record.captured_at,
        "content": record.content,
    }


@mcp.tool()
async def research_extract_indicators(evidence_id: str) -> dict:
    """Extract passive IOCs from existing evidence and preserve the evidence links."""
    evidence = _evidence_store.get(evidence_id)
    if evidence is None:
        return {"status": "not_found", "evidence_id": evidence_id}
    values = extract_indicators(evidence.content)
    records = _indicator_store.add_many(evidence_id, values)
    return {
        "status": "ok",
        "evidence_id": evidence_id,
        "indicator_count": len(records),
        "indicators": [
            {
                "indicator_id": item.indicator_id,
                "kind": item.kind,
                "value": item.value,
            }
            for item in records
        ],
    }


@mcp.tool()
async def research_find_indicator(value: str, kind: str | None = None) -> dict:
    """Find an indexed IOC and the evidence records that support its occurrence."""
    matches = _indicator_store.find(value, kind)
    return {
        "status": "ok" if matches else "not_found",
        "query": value,
        "kind": kind,
        "matches": matches,
    }


@mcp.tool()
async def research_inspect_github_repository(repo_or_url: str) -> dict:
    """Inventory a public GitHub repository's metadata, MCP manifests, skills, hooks, and build files."""
    try:
        return await inspect_public_repository(
            repo_or_url,
            _source_registry,
            _evidence_store,
        )
    except GitHubResearchError as exc:
        return {"status": "rejected", "reason": str(exc)}


@mcp.tool()
async def research_create_claim(statement: str, evidence_ids: list[str]) -> dict:
    """Create a normalized research claim linked to existing evidence records."""
    record = _claim_ledger.create(statement, tuple(evidence_ids))
    return {
        "claim_id": record.claim_id,
        "statement": record.statement,
        "status": record.status,
        "evidence_ids": list(record.evidence_ids),
        "created_at": record.created_at,
    }


@mcp.tool()
async def research_review_claim(claim_id: str, status: str) -> dict:
    """Set a claim review state: supported, contradicted, inconclusive, or rejected."""
    record = _claim_ledger.set_status(claim_id, status)
    if record is None:
        return {"status": "not_found", "claim_id": claim_id}
    return {
        "claim_id": record.claim_id,
        "statement": record.statement,
        "review_status": record.status,
        "evidence_ids": list(record.evidence_ids),
    }


def _strip_initial_utf8_bom(stream: BinaryIO) -> None:
    """Ignore a UTF-8 BOM some Windows stdio launchers prepend to the first JSON-RPC frame."""
    peek = getattr(stream, "peek", None)
    if callable(peek) and peek(3)[:3] == b"\xef\xbb\xbf":
        stream.read(3)


def main() -> None:
    stdin_buffer = getattr(sys.stdin, "buffer", None)
    if stdin_buffer is not None:
        _strip_initial_utf8_bom(stdin_buffer)
    mcp.run()


if __name__ == "__main__":
    main()
