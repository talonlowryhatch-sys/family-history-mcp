"""End-to-end through the real MCP protocol, using the SDK's in-process client."""
import asyncio
from pathlib import Path

from mcp import Client

from family_history_mcp.config import Config
from family_history_mcp.server import build_server

from conftest import REFERENCE_YEAR, SAMPLES

TOOLS = {"temple_ordinances", "find_person", "get_person", "get_ancestors", "get_descendants", "on_this_day",
         "people_by_place", "migration_timeline", "data_quality_report", "relationship", "ancestor_origins"}


def server():
    return build_server(Config(gedcom_path=Path(SAMPLES["7.0"]), reference_year=REFERENCE_YEAR))


def run(coro):
    return asyncio.run(coro)


def test_tools_listed_and_read_only():
    async def go():
        async with Client(server()) as c:
            return (await c.list_tools()).tools
    tools = run(go())
    assert {t.name for t in tools} == TOOLS
    assert all(t.annotations and t.annotations.read_only_hint for t in tools)


def test_call_tool_structured():
    async def go():
        async with Client(server()) as c:
            return await c.call_tool("find_person", {"name": "michael", "birth_year_from": 1840, "birth_year_to": 1850})
    r = run(go())
    assert not r.is_error
    assert r.structured_content["results"][0]["id"] == "@I3@"


def test_unknown_id_is_clear_error():
    async def go():
        async with Client(server()) as c:
            return await c.call_tool("get_person", {"person_id": "@I999@"})
    r = run(go())
    assert r.is_error
    assert "No person with id @I999@" in r.content[0].text


def test_missing_config_reported_to_model(tmp_path, monkeypatch):
    monkeypatch.delenv("FAMILY_HISTORY_GEDCOM", raising=False)
    monkeypatch.setenv("FAMILY_HISTORY_CONFIG", str(tmp_path / "missing.toml"))

    async def go():
        async with Client(build_server()) as c:
            return await c.call_tool("data_quality_report", {})
    r = run(go())
    assert r.is_error and "Configuration problem" in r.content[0].text
