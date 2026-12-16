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
- Person ids look like @I12@; get them from find_person first. Tools that take person_id default to the home person.
- Whole-tree tools default to scope='direct' (the home person's direct ancestors). Widen with scope='blood' or 'all'
  only when the user asks about relatives beyond the direct line.
- An ordinance with no record in the file is "not recorded", never "not done": say so when reporting gaps.
- Many results are capped; check the '*_omitted' counts and say so when results were cut.
"""

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


ScopeArg = Annotated[str | None, Field(
    description="Who to include: 'direct' = home person and direct ancestors (default), "
                "'blood' = all blood relatives of the home person, 'all' = everyone in the file.")]
OptionalPerson = Annotated[str | None, Field(
    description="Person id such as @I12@ (the @ signs are optional). Omit to use the home person.")]


def build_server(config: Config | None = None, config_path: str | None = None,
                 gedcom_path: str | None = None, home_person: str | None = None) -> MCPServer:
    mcp = MCPServer("family-history", instructions=INSTRUCTIONS)
    state: dict[str, FamilyHistory] = {}

    def service() -> FamilyHistory:
        if "svc" not in state:
            try:
                cfg = config or load_config(config_path, gedcom_path, home_person)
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
        scope: Annotated[str, Field(description="'all' (default), 'blood' or 'direct'.")] = "all",
    ) -> dict[str, Any]:
        """Search people by name, optionally within a birth-year range. Closest relatives of the home person come first. Returns ids for the other tools."""
        return service().find_person(name, birth_year_from, birth_year_to, limit, scope)

    @tool
    def get_person(person_id: OptionalPerson = None) -> dict[str, Any]:
        """Facts, events, temple ordinances, FamilySearch ID, places, parents, spouses, children, notes, sources, data-quality flags and relationship to the home person."""
        return service().get_person(person_id)

    @tool
    def relationship(
        person_id: Annotated[str, Field(description="Person id such as @I12@.")],
        other_person_id: Annotated[str | None, Field(description="Second person. Omit to compare person_id with the home person.")] = None,
    ) -> dict[str, Any]:
        """How two people are related (e.g. '2nd cousin once removed'), with their closest common ancestors."""
        return service().relationship(person_id, other_person_id)

    @tool
    def get_ancestors(
        person_id: OptionalPerson = None,
        generations: Annotated[int, Field(description="How many generations up (1 = parents).", ge=1, le=40)] = 4,
        limit: Annotated[int, Field(description="Maximum people listed.", ge=1, le=5000)] = 500,
    ) -> dict[str, Any]:
        """Ancestors grouped by generation, with relationship labels."""
        return service().get_ancestors(person_id, generations, limit)

    @tool
    def get_descendants(
        person_id: OptionalPerson = None,
        generations: Annotated[int, Field(description="How many generations down (1 = children).", ge=1, le=40)] = 4,
        limit: Annotated[int, Field(description="Maximum people listed.", ge=1, le=5000)] = 500,
    ) -> dict[str, Any]:
        """Descendants grouped by generation."""
        return service().get_descendants(person_id, generations, limit)

    @tool
    def on_this_day(
        month: Annotated[int, Field(description="Month number 1-12.", ge=1, le=12)],
        day: Annotated[int, Field(description="Day of month 1-31.", ge=1, le=31)],
        scope: ScopeArg = None,
        limit: Annotated[int, Field(description="Maximum entries per category.", ge=1, le=200)] = 50,
    ) -> dict[str, Any]:
        """Births, marriages and deaths recorded on this month and day in any year. Defaults to direct ancestors."""
        return service().on_this_day(month, day, scope, limit)

    @tool
    def people_by_place(
        place: Annotated[str, Field(description="Place text to search for, e.g. 'Cork' or 'Ohio'.")],
        scope: ScopeArg = None,
        limit: Annotated[int, Field(description="Maximum people returned.", ge=1, le=200)] = 100,
    ) -> dict[str, Any]:
        """People with any event (birth, residence, marriage, death, ...) at a place matching the text. Defaults to direct ancestors."""
        return service().people_by_place(place, scope, limit)

    @tool
    def migration_timeline(
        person_id: OptionalPerson = None,
        generations: Annotated[int, Field(description="Ancestor generations to include (0 = only this person).", ge=0, le=40)] = 3,
        limit: Annotated[int, Field(description="Maximum entries per list.", ge=1, le=5000)] = 500,
    ) -> dict[str, Any]:
        """Chronological places for a person and their ancestors, with moves and birthplace changes between generations."""
        return service().migration_timeline(person_id, generations, limit)

    @tool
    def ancestor_origins(
        person_id: OptionalPerson = None,
        generations: Annotated[int | None, Field(description="Generations to include. Omit for all.", ge=1, le=40)] = None,
        limit: Annotated[int, Field(description="Maximum map points.", ge=1, le=5000)] = 500,
    ) -> dict[str, Any]:
        """Where direct ancestors were born: counts by country and region per generation, plus map points from coordinates stored in the file."""
        return service().ancestor_origins(person_id, generations, limit)

    @tool
    def data_quality_report(
        scope: ScopeArg = None,
        limit_per_section: Annotated[int, Field(description="Maximum items per section.", ge=1, le=1000)] = 100,
    ) -> dict[str, Any]:
        """Missing dates, impossible or implausible ages, conflicting facts, nonstandard dates, duplicate names and broken links, closest relatives first. Defaults to direct ancestors."""
        return service().data_quality_report(scope, limit_per_section)

    @tool
    def temple_ordinances(
        scope: ScopeArg = None,
        ordinance: Annotated[str | None, Field(
            description="One of baptism, confirmation, initiatory, endowment, sealing_to_parents, sealing_to_spouse. "
                        "With it (or with temple) the people who match are listed.")] = None,
        temple: Annotated[str | None, Field(
            description="Temple code as written in the file (e.g. SLAKE) or part of a temple name (e.g. 'Logan').")] = None,
        missing: Annotated[bool, Field(
            description="List people with NO record of the given ordinance in this file, instead of those with one.")] = False,
        limit: Annotated[int, Field(description="Maximum people listed.", ge=1, le=200)] = 100,
    ) -> dict[str, Any]:
        """Latter-day Saint temple ordinances (baptism, confirmation, initiatory, endowment, sealings): counts per ordinance and temple, and people who have, or have no record of, an ordinance. Defaults to direct ancestors."""
        return service().temple_ordinances(scope, ordinance, temple, missing, limit)

    return mcp


def main() -> None:
    ap = argparse.ArgumentParser(description="Family history MCP server (GEDCOM 5.5.1 and 7).")
    ap.add_argument("--config", help="Path to config.toml")
    ap.add_argument("--gedcom", help="Path to the GEDCOM file (overrides config)")
    ap.add_argument("--home", help="Home person id, e.g. @I1@ (overrides config)")
    args = ap.parse_args()
    build_server(config_path=args.config, gedcom_path=args.gedcom, home_person=args.home).run("stdio")


if __name__ == "__main__":
    main()
