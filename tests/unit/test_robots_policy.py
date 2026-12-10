from urllib.robotparser import RobotFileParser

from intiligence_mcp.policy.robots import RobotsPolicy


def test_robots_parser_respects_disallow_rules():
    # RobotsPolicy applies RFC 9309 longest-match on top of the stdlib
    # parser; raw RobotFileParser.can_fetch returns the first matching rule.
    policy = RobotsPolicy()
    parser = RobotFileParser()
    parser.parse(["User-agent: *", "Disallow: /private", "Allow: /private/public"])
    assert not policy._allowed("https://example.org/private/data", parser, False)
    assert policy._allowed("https://example.org/private/public/page", parser, False)


def test_robots_cache_returns_cached_allow_all(tmp_path):
    policy = RobotsPolicy()
    policy._cache["https://example.org"] = (10**20, None, True)
    import asyncio
    assert asyncio.run(policy.can_fetch("https://example.org/a"))
