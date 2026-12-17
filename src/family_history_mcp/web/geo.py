"""Match the place text in the GEDCOM file to areas on a bundled world map.

Nothing is looked up online. A place is matched only by its last comma-separated
part (the country, as written) against the names Natural Earth gives each
country, plus US states. Anything that does not match exactly is reported as
unmatched, never guessed. Users can add their own aliases in the config
(for example "British Colonial America" = "United States of America").
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..tree import normalize_text

WORLD_FILE = Path(__file__).parent / "static" / "world.json"
USA = "United States of America"


@dataclass
class Area:
    id: str
    name: str
    kind: str  # "country", "country_group" or "us_state"
    lon: float
    lat: float
    unit_ids: list[str] = field(default_factory=list)


@dataclass
class Match:
    area: Area | None
    reason: str  # how it matched, or why it did not


class Gazetteer:
    def __init__(self, world: dict[str, Any], aliases: dict[str, str] | None = None):
        self.areas: dict[str, Area] = {}
        primary: dict[str, set[str]] = {}
        other: dict[str, set[str]] = {}
        by_admin: dict[str, list[dict[str, Any]]] = {}
        for u in world["units"]:
            self.areas[u["id"]] = Area(u["id"], u["name"], "country", u["lon"], u["lat"], [u["id"]])
            by_admin.setdefault(u["admin"], []).append(u)
            for n in u["names_en"]:
                primary.setdefault(normalize_text(n), set()).add(u["id"])
            for n in u["names_other"]:
                other.setdefault(normalize_text(n), set()).add(u["id"])
        # Countries drawn as several map units (the UK as England, Scotland, ...)
        # get a group area so "United Kingdom" still lands somewhere sensible.
        for admin, units in by_admin.items():
            if len(units) < 2:
                continue
            gid = "G-" + units[0]["id"]
            main = max(units, key=lambda u: sum(len(r) for poly in u["polys"] for r in poly))
            self.areas[gid] = Area(gid, admin, "country_group", main["lon"], main["lat"], [u["id"] for u in units])
            primary.setdefault(normalize_text(admin), set()).add(gid)
        # The admin name of a split country points at its group, not at one unit.
        for key, ids in primary.items():
            groups = {i for i in ids if i.startswith("G-")}
            if groups:
                primary[key] = groups
        self.country_index: dict[str, str] = {}
        self.ambiguous: set[str] = set()
        for index in (primary, other):
            for key, ids in index.items():
                if not key or key in self.country_index:
                    continue
                if len(ids) == 1:
                    self.country_index[key] = next(iter(ids))
                else:
                    self.ambiguous.add(key)
        self.state_index: dict[str, str] = {}
        for s in world["states"]:
            a = Area(s["id"], s["name"], "us_state", s["lon"], s["lat"])
            self.areas[a.id] = a
            self.state_index[normalize_text(s["name"])] = a.id
            self.state_index[normalize_text(s["postal"])] = a.id
        self.usa_keys = {k for k, v in self.country_index.items() if v == "USA"}
        self.aliases = {normalize_text(k): v for k, v in (aliases or {}).items()}

    def _country(self, text: str) -> tuple[str | None, str]:
        key = normalize_text(text)
        if key in self.aliases:
            target = normalize_text(self.aliases[key])
            if target in self.country_index:
                return self.country_index[target], "your alias"
            return None, f"your alias points to '{self.aliases[key]}', which is not a map name"
        if key in self.country_index:
            return self.country_index[key], "country name"
        if key in self.ambiguous:
            return None, "name used by more than one country"
        return None, "not a current country name on the map"

    def match(self, parts: list[str]) -> Match:
        if not parts:
            return Match(None, "no place")
        last = parts[-1]
        cid, why = self._country(last)
        if cid == "USA" and len(parts) >= 2:
            sid = self.state_index.get(normalize_text(parts[-2]))
            if sid:
                return Match(self.areas[sid], "US state")
        if cid:
            if why != "your alias" and len(normalize_text(last)) > 2 and normalize_text(last) in self.state_index:
                # "Atlanta, Georgia": the country or the US state? Leave it to an alias.
                return Match(None, "US state and country share this name")
            return Match(self.areas[cid], why)
        # Some places stop at the state ("Salt Lake City, Utah"). Only accept that
        # when the name is not also a country (Georgia is both).
        sid = self.state_index.get(normalize_text(last))
        if sid and len(normalize_text(last)) > 2:
            if why == "not a current country name on the map":
                return Match(self.areas[sid], "US state name with no country after it")
            return Match(None, "US state and country share this name")
        return Match(None, why)


@lru_cache(maxsize=1)
def world_data() -> dict[str, Any]:
    return json.loads(WORLD_FILE.read_text(encoding="utf-8"))


def gazetteer(aliases: dict[str, str] | None = None) -> Gazetteer:
    return Gazetteer(world_data(), aliases)
