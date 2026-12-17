"""Local web app: a JSON API over the same FamilyHistory service the MCP server uses,
plus a static single-page front end. Binds to 127.0.0.1 only.

Every value shown comes from the service, so the same rules apply as in the MCP
tools: facts only from the file, possibly-living people hidden.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import threading
import webbrowser
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from ..config import Config, ConfigError, load_config
from ..service import FamilyHistory, NotFound
from .geo import Gazetteer, gazetteer

STATIC = Path(__file__).parent / "static"
LOCAL_HOSTS = ["127.0.0.1", "localhost", "testserver"]


def _int(req: Request, name: str, default: int | None, lo: int, hi: int) -> int | None:
    raw = req.query_params.get(name)
    if raw in (None, ""):
        return default
    try:
        v = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a whole number") from exc
    if not lo <= v <= hi:
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return v


def _str(req: Request, name: str) -> str | None:
    v = req.query_params.get(name)
    return v.strip() if v and v.strip() else None


class Api:
    def __init__(self, svc: FamilyHistory):
        self.svc = svc
        self._geo: Gazetteer | None = None

    @property
    def geo(self) -> Gazetteer:
        if self._geo is None:
            self._geo = gazetteer(self.svc.config.map_aliases)
        return self._geo

    # ------------------------------------------------------------ handlers
    def overview(self, req: Request) -> dict[str, Any]:
        s, t = self.svc, self.svc.tree
        k = t.kinship
        today = _dt.date.today()
        month = _int(req, "month", today.month, 1, 12)
        day = _int(req, "day", today.day, 1, 31)
        direct = [p for p in k.anc_gen] if k.home else []
        visible_direct = sum(1 for pid in direct if t.is_visible(pid))
        deepest = max(k.anc_gen.values()) if k.home and k.anc_gen else None
        home = s.ref(k.home) if k.home else None
        out: dict[str, Any] = {
            "home": home,
            "counts": {
                "people_in_file": len(t.persons) + t.excluded_living_count,
                "families_in_file": len(t.families),
                "direct_ancestors": len(direct) - 1 if direct else None,
                "direct_ancestors_visible": visible_direct - (1 if home and t.is_visible(k.home) else 0) if direct else None,
                "deepest_generation": deepest,
                "possibly_living_hidden": sum(1 for p in t.persons.values() if p.possibly_living),
            },
            "on_this_day": s.on_this_day(month, day, limit=20),
            "ordinances": s.temple_ordinances()["by_ordinance"] if k.home else None,
            **s._meta(),
        }
        return out

    def search(self, req: Request) -> dict[str, Any]:
        q = _str(req, "q")
        if not q:
            raise ValueError("q is required")
        return self.svc.find_person(q, _int(req, "from", None, -5000, 3000), _int(req, "to", None, -5000, 3000),
                                    limit=_int(req, "limit", 50, 1, 200), scope=_str(req, "scope") or "all")

    def person(self, req: Request) -> dict[str, Any]:
        return self.svc.get_person(req.path_params["pid"])

    def pedigree(self, req: Request) -> dict[str, Any]:
        return self.svc.pedigree(req.path_params["pid"], _int(req, "generations", 5, 1, 9))

    def relationship(self, req: Request) -> dict[str, Any]:
        return self.svc.relationship(req.path_params["pid"], _str(req, "other"))

    def descendants(self, req: Request) -> dict[str, Any]:
        return self.svc.get_descendants(req.path_params["pid"], _int(req, "generations", 2, 1, 6), limit=300)

    def timeline(self, req: Request) -> dict[str, Any]:
        return self.svc.migration_timeline(req.path_params["pid"], _int(req, "generations", 0, 0, 10), limit=300)

    def on_this_day(self, req: Request) -> dict[str, Any]:
        return self.svc.on_this_day(_int(req, "month", None, 1, 12), _int(req, "day", None, 1, 31),
                                    _str(req, "scope"), limit=_int(req, "limit", 50, 1, 200))

    def places(self, req: Request) -> dict[str, Any]:
        q = _str(req, "q")
        if not q:
            raise ValueError("q is required")
        return self.svc.people_by_place(q, _str(req, "scope"), limit=_int(req, "limit", 100, 1, 200))

    def ordinances(self, req: Request) -> dict[str, Any]:
        return self.svc.temple_ordinances(_str(req, "scope"), _str(req, "ordinance"), _str(req, "temple"),
                                          req.query_params.get("missing") in ("1", "true", "yes"),
                                          limit=_int(req, "limit", 100, 1, 200))

    def quality(self, req: Request) -> dict[str, Any]:
        return self.svc.data_quality_report(_str(req, "scope"), limit_per_section=_int(req, "limit", 100, 1, 1000))

    def _origin_rows(self, req: Request) -> tuple[list[tuple], dict[str, int], str]:
        s = self.svc
        root = s._root(_str(req, "person"))
        rows, counts = s.birthplace_rows(root, None)
        return rows, counts, root

    def origins(self, req: Request) -> dict[str, Any]:
        """Birthplaces of direct ancestors, matched to map areas, with counts per generation."""
        rows, counts, root = self._origin_rows(req)
        geo = self.geo
        areas: dict[str, dict[str, Any]] = {}
        unmatched: dict[str, dict[str, Any]] = {}
        max_gen = 0
        for pid, g, ev, parts, year in rows:
            max_gen = max(max_gen, g)
            m = geo.match(parts)
            if m.area is None:
                u = unmatched.setdefault(parts[-1], {"text": parts[-1], "count": 0, "reason": m.reason,
                                                     "generations": {}})
                u["count"] += 1
                u["generations"][g] = u["generations"].get(g, 0) + 1
                continue
            a = areas.setdefault(m.area.id, {"id": m.area.id, "name": m.area.name, "kind": m.area.kind,
                                              "lon": m.area.lon, "lat": m.area.lat, "unit_ids": m.area.unit_ids,
                                              "count": 0, "generations": {}, "years": {}, "spellings": {}})
            a["count"] += 1
            a["generations"][g] = a["generations"].get(g, 0) + 1
            if year is not None:
                # earliest and latest birth year per generation, so the client can filter
                lo_hi = a["years"].setdefault(g, [year, year])
                lo_hi[0], lo_hi[1] = min(lo_hi[0], year), max(lo_hi[1], year)
            written = ", ".join(parts[-2:]) if m.area.kind == "us_state" else parts[-1]
            a["spellings"][written] = a["spellings"].get(written, 0) + 1
        area_list = sorted(areas.values(), key=lambda a: -a["count"])
        for a in area_list:
            a["spellings"] = dict(sorted(a["spellings"].items(), key=lambda kv: -kv[1])[:10])
        return {
            "root": self.svc.ref(root),
            "max_generation": max_gen,
            "with_birthplace": len(rows),
            "matched": sum(a["count"] for a in area_list),
            "areas": area_list,
            "unmatched": sorted(unmatched.values(), key=lambda u: -u["count"])[:200],
            "unmatched_total_names": len(unmatched),
            "counts": counts,
            "note": ("Each direct ancestor is placed by the last part of their birthplace as written in the file "
                     "(christening place when no birth place is recorded). Markers sit at a fixed point inside "
                     "each country or US state, not at the town. Names that are not current country names are "
                     "listed as not on the map; add [map.aliases] in the config to place them. Nothing is "
                     "looked up online."),
            **self.svc._meta(),
        }

    def origin_people(self, req: Request) -> dict[str, Any]:
        """Direct ancestors born in one map area (or with one unmatched country text)."""
        area = _str(req, "area")
        text = _str(req, "text")
        if not area and not text:
            raise ValueError("area or text is required")
        gmin = _int(req, "gmin", 1, 1, 100)
        gmax = _int(req, "gmax", 100, 1, 100)
        limit = _int(req, "limit", 100, 1, 500)
        rows, _, root = self._origin_rows(req)
        geo = self.geo
        people = []
        for pid, g, ev, parts, year in rows:
            if not gmin <= g <= gmax:
                continue
            if text is not None:
                if parts[-1] != text:
                    continue
            else:
                m = geo.match(parts)
                if m.area is None or m.area.id != area:
                    continue
            people.append({"person": self.svc.ref(pid), "generation": g, "place": ev.place,
                           "event": ev.label, "date": ev.date.raw or None})
        people.sort(key=lambda r: (r["generation"], r["person"].get("name") or ""))
        return {"area": area, "text": text, "count": len(people), "people": people[:limit],
                "omitted": max(0, len(people) - limit), **self.svc._meta()}


def create_app(svc: FamilyHistory) -> Starlette:
    api = Api(svc)

    def endpoint(fn):
        async def handler(req: Request) -> Response:
            try:
                # The tree work is CPU-bound and synchronous; keep it off the event loop.
                from starlette.concurrency import run_in_threadpool
                data = await run_in_threadpool(fn, req)
                return JSONResponse(data)
            except (NotFound, KeyError) as exc:
                return JSONResponse({"error": str(exc).strip("'")}, status_code=404)
            except (ValueError, ConfigError) as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            except FileNotFoundError as exc:
                return JSONResponse({"error": str(exc)}, status_code=500)
        return handler

    async def index(_: Request) -> Response:
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    routes = [
        Route("/", index),
        Route("/api/overview", endpoint(api.overview)),
        Route("/api/search", endpoint(api.search)),
        Route("/api/person/{pid}", endpoint(api.person)),
        Route("/api/pedigree/{pid}", endpoint(api.pedigree)),
        Route("/api/relationship/{pid}", endpoint(api.relationship)),
        Route("/api/descendants/{pid}", endpoint(api.descendants)),
        Route("/api/timeline/{pid}", endpoint(api.timeline)),
        Route("/api/on-this-day", endpoint(api.on_this_day)),
        Route("/api/places", endpoint(api.places)),
        Route("/api/ordinances", endpoint(api.ordinances)),
        Route("/api/quality", endpoint(api.quality)),
        Route("/api/origins", endpoint(api.origins)),
        Route("/api/origins/people", endpoint(api.origin_people)),
        Mount("/static", StaticFiles(directory=STATIC), name="static"),
    ]
    # Only answer requests addressed to this machine (blocks DNS-rebinding tricks
    # from web pages trying to read the API through another host name).
    return Starlette(routes=routes, middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)])


def main() -> None:
    ap = argparse.ArgumentParser(description="Family history web app (local only).")
    ap.add_argument("--config", help="Path to config.toml")
    ap.add_argument("--gedcom", help="Path to the GEDCOM file (overrides config)")
    ap.add_argument("--home", help="Home person id, e.g. @I1@ (overrides config)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="Do not open a browser window")
    args = ap.parse_args()
    try:
        cfg: Config = load_config(args.config, args.gedcom, args.home)
    except ConfigError as exc:
        raise SystemExit(f"Configuration problem: {exc}") from exc
    svc = FamilyHistory(cfg)
    print(f"Loading {cfg.gedcom_path} ... (a large file can take 30 to 60 seconds the first time)", flush=True)
    svc.tree  # load before serving so the first page is fast
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Ready: {url}  (press Ctrl+C to stop)", flush=True)
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    import uvicorn
    uvicorn.run(create_app(svc), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
