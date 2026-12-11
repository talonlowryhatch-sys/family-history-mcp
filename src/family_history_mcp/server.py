"""MCP server entry point (stdio transport)."""

from __future__ import annotations

import argparse
import functools
from typing import Annotated, Any, Callable

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from .config import Config, ConfigError, load_config
from .service import FamilyHistory, NotFound

INSTRUCTIONS = """\
Read-only access to the user's family tree (one GEDCOM file).
Rules for using these tools:
- Report only what the tools return. Do not fill gaps with likely dates, places or relationships.
- When a field is null or a 'flags'/'note' entry mentions missing or conflicting data, tell the user.
- People who may be living are hidden; do not speculate about who they are.
- Person ids look like @I12@; get them from find_person first.
"""

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def build_server(config: Config | None = None, config_path: str | None = None,
                 gedcom_path: str | None = None) -> MCPServer:
    mcp = MCPServer("family-history", instructions=INSTRUCTIONS)
    state: dict[str, FamilyHistory] = {}

    def service() -> FamilyHistory:
        if "svc" not in state:
            try:
                cfg = config or load_config(config_path, gedcom_path)
            except ConfigError as exc:
                raise ToolError(f"Configuration problem: {exc}") from exc
            state["svc"] = FamilyHistory(cfg)
        return state["svc"]

    def tool(fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
            try:
                return fn(*args, **kwargs)
            except ToolError:
                raise
            except (NotFound, ValueError, FileNotFoundError) as exc:
                raise ToolError(str(exc)) from exc
        return mcp.tool(annotations=READ_ONLY)(wrapper)

    @tool
    def find_person(
        name: Annotated[str, Field(description="Full or partial name, e.g. 'mary smith' or 'smi'. Case and accents are ignored.")],
        birth_year_from: Annotated[int | None, Field(description="Earliest birth year (inclusive).")] = None,
        birth_year_to: Annotated[int | None, Field(description="Latest birth year (inclusive).")] = None,
        limit: Annotated[int, Field(description="Maximum results.", ge=1, le=200)] = 50,
    ) -> dict[str, Any]:
        """Search people by name, optionally within a birth-year range. Returns ids for the other tools."""
        return service().find_person(name, birth_year_from, birth_year_to, limit)

    @tool
    def get_person(
        person_id: Annotated[str, Field(description="Person id such as @I12@ (the @ signs are optional).")],
    ) -> dict[str, Any]:
        """Facts, events, places, parents, spouses, children, notes, sources and data-quality flags for one person."""
        return service().get_person(person_id)

    @tool
    def get_ancestors(
        person_id: Annotated[str, Field(description="Person id such as @I12@.")],
        generations: Annotated[int, Field(description="How many generations up (1 = parents).", ge=1, le=25)] = 4,
    ) -> dict[str, Any]:
        """Ancestors grouped by generation."""
        return service().get_ancestors(person_id, generations)

    @tool
    def get_descendants(
        person_id: Annotated[str, Field(description="Person id such as @I12@.")],
        generations: Annotated[int, Field(description="How many generations down (1 = children).", ge=1, le=25)] = 4,
    ) -> dict[str, Any]:
        """Descendants grouped by generation."""
        return service().get_descendants(person_id, generations)

    @tool
    def on_this_day(
        month: Annotated[int, Field(description="Month number 1-12.", ge=1, le=12)],
        day: Annotated[int, Field(description="Day of month 1-31.", ge=1, le=31)],
    ) -> dict[str, Any]:
        """Births, marriages and deaths recorded on this month and day in any year."""
        return service().on_this_day(month, day)

    @tool
    def people_by_place(
        place: Annotated[str, Field(description="Place text to search for, e.g. 'Cork' or 'Ohio'.")],
        limit: Annotated[int, Field(description="Maximum people returned.", ge=1, le=200)] = 100,
    ) -> dict[str, Any]:
        """People with any event (birth, residence, marriage, death, ...) at a place matching the text."""
        return service().people_by_place(place, limit)

    @tool
    def migration_timeline(
        person_id: Annotated[str, Field(description="Person id such as @I12@.")],
        generations: Annotated[int, Field(description="Ancestor generations to include (0 = only this person).", ge=0, le=25)] = 3,
    ) -> dict[str, Any]:
        """Chronological places for a person and their ancestors, with moves and birthplace changes between generations."""
        return service().migration_timeline(person_id, generations)

    @tool
    def data_quality_report(
        limit_per_section: Annotated[int, Field(description="Maximum items per section.", ge=1, le=1000)] = 100,
    ) -> dict[str, Any]:
        """Missing dates, impossible or implausible ages, conflicting facts, nonstandard dates, duplicate names and broken links."""
        return service().data_quality_report(limit_per_section)

    return mcp


def main() -> None:
    ap = argparse.ArgumentParser(description="Family history MCP server (GEDCOM 5.5.1 and 7).")
    ap.add_argument("--config", help="Path to config.toml")
    ap.add_argument("--gedcom", help="Path to the GEDCOM file (overrides config)")
    args = ap.parse_args()
    build_server(config_path=args.config, gedcom_path=args.gedcom).run("stdio")


if __name__ == "__main__":
    main()
