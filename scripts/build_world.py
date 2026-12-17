"""Build src/family_history_mcp/web/static/world.json from Natural Earth (public domain).

Inputs (Natural Earth 110m GeoJSON, from github.com/nvkelso/natural-earth-vector,
commit ca96624a56bd078437bca8184e78163e5039ad19):
  ne_110m_admin_0_map_units.geojson        countries, with England/Scotland/Wales/N. Ireland split
  ne_110m_admin_1_states_provinces.geojson US states

Usage: python scripts/build_world.py <dir with the two files>

Output: outlines rounded to 0.01 degrees, one label point per area (centroid of
its largest polygon), and the names Natural Earth gives each area (English and
the other languages it carries), used to match place text in the GEDCOM file.
"""

import json
import sys
from pathlib import Path

NAME_FIELDS_EN = ("NAME", "NAME_LONG", "ADMIN", "GEOUNIT", "SUBUNIT", "BRK_NAME", "FORMAL_EN", "NAME_EN", "NAME_SORT")
NAME_FIELDS_OTHER = ("NAME_DE", "NAME_FR", "NAME_ES", "NAME_IT", "NAME_NL", "NAME_PT", "NAME_SV", "NAME_PL",
                     "NAME_HU", "NAME_RU", "NAME_EL", "NAME_TR", "NAME_ZH", "NAME_JA", "NAME_KO", "NAME_AR",
                     "NAME_HE", "NAME_HI", "NAME_ID", "NAME_VI", "NAME_BN", "NAME_FA", "NAME_UK", "NAME_UR",
                     "NAME_ZHT")


def rings(geom):
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    return []


def area_centroid(ring):
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        f = x1 * y2 - x2 * y1
        a += f
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    if a == 0:
        return 0.0, ring[0][0], ring[0][1]
    return abs(a / 2), cx / (3 * a), cy / (3 * a)


def label_point(polys):
    best = max((area_centroid(p[0]) for p in polys), key=lambda t: t[0])
    return round(best[1], 2), round(best[2], 2)


def simplify(polys):
    out = []
    for poly in polys:
        out.append([[[round(x, 2), round(y, 2)] for x, y in ring] for ring in poly])
    return out


def names(props, fields):
    seen = []
    for f in fields:
        v = props.get(f) or props.get(f.lower())
        if isinstance(v, str) and v.strip() and v.strip() not in seen:
            seen.append(v.strip())
    return seen


def main(src: Path) -> None:
    units = json.loads((src / "ne_110m_admin_0_map_units.geojson").read_text(encoding="utf-8"))
    states = json.loads((src / "ne_110m_admin_1_states_provinces.geojson").read_text(encoding="utf-8"))
    out = {"source": "Natural Earth 110m (public domain), naturalearthdata.com, via "
                      "github.com/nvkelso/natural-earth-vector@ca96624a",
           "units": [], "states": []}
    for f in units["features"]:
        p = f["properties"]
        polys = rings(f["geometry"])
        if not polys:
            continue
        lon, lat = label_point(polys)
        out["units"].append({
            "id": p["GU_A3"] if p.get("GU_A3") not in (None, "-99") else p["ADM0_A3"],
            "name": p["NAME"], "admin": p["ADMIN"],
            "names_en": names(p, NAME_FIELDS_EN), "names_other": names(p, NAME_FIELDS_OTHER),
            "lon": lon, "lat": lat, "polys": simplify(polys),
        })
    for f in states["features"]:
        p = f["properties"]
        polys = rings(f["geometry"])
        lon, lat = label_point(polys)
        out["states"].append({
            "id": "US-" + p["postal"], "name": p["name"], "postal": p["postal"],
            "lon": lon, "lat": lat, "polys": simplify(polys),
        })
    dest = Path(__file__).resolve().parents[1] / "src/family_history_mcp/web/static/world.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {dest} ({dest.stat().st_size:,} bytes): {len(out['units'])} units, {len(out['states'])} states")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
