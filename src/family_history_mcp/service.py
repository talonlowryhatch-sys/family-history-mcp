"""Tool implementations. Pure Python, no MCP dependency, so they are easy to test."""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

from .config import SCOPES, Config, normalize_id
from .dates import GREG_MONTHS, GedDate
from .loader import load_gedcom
from .quality import birth_date, death_date, duplicate_name_groups, person_issues
from .temples import TEMPLE_NAMES
from .tree import (FAM_ORDINANCE_TAGS, ORDINANCE_KEYS, ORDINANCE_TAGS, SENSITIVE_TAGS, Event,
                   Ordinance, Person, Tree, normalize_text)

MAX_GENERATIONS = 40
DEFAULT_LIST_LIMIT = 500
LIVING_LABEL = "Living person (details hidden)"
PRIVACY_NOTE = (
    "People who may be living (no death date and possibly born within the last {years} years) "
    "are {mode}."
)
FACTS_NOTE = "All values are copied from the GEDCOM file. Nothing is inferred or filled in."
SCOPE_HELP = {
    "direct": "the home person and their direct ancestors",
    "blood": "everyone related to the home person by blood, according to the file's links",
    "all": "everyone in the file",
}


class NotFound(Exception):
    pass


def _sort_key(e: Event) -> tuple:
    lo, hi = e.date.year_bounds(widen_approx=False)
    y = lo if lo is not None else hi
    s = e.date.start
    return (y is None, y or 0, (s.month or 0) if s else 0, (s.day or 0) if s else 0)


def _ord_key(o: Ordinance) -> tuple:
    lo, hi = o.date.year_bounds(widen_approx=False)
    y = lo if lo is not None else hi
    s = o.date.start
    return (ORDINANCE_KEYS.index(o.key), y is None, y or 0, (s.month or 0) if s else 0, (s.day or 0) if s else 0)


ORDINANCE_LABELS = {k: lbl for k, lbl in list(ORDINANCE_TAGS.values()) + list(FAM_ORDINANCE_TAGS.values())}


def _cap(items: list, limit: int) -> tuple[list, int]:
    return items[:limit], max(0, len(items) - limit)


class FamilyHistory:
    def __init__(self, config: Config):
        self.config = config
        self._tree: Tree | None = None
        self._mtime: float | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------ loading
    @property
    def tree(self) -> Tree:
        """Load the file, and reload it automatically if it changed on disk."""
        path = Path(self.config.gedcom_path)
        if not path.exists():
            raise FileNotFoundError(f"GEDCOM file not found: {path}")
        mtime = path.stat().st_mtime
        with self._lock:
            if self._tree is None or mtime != self._mtime:
                self._tree = Tree(load_gedcom(path), self.config)
                self._mtime = mtime
            return self._tree

    def _meta(self) -> dict[str, Any]:
        t = self.tree
        mode = "masked" if self.config.living_mode == "mask" else "excluded"
        meta: dict[str, Any] = {
            "privacy": PRIVACY_NOTE.format(years=self.config.living_years, mode=mode),
            "provenance": FACTS_NOTE,
            "gedcom_version": t.version,
        }
        k = t.kinship
        if k.home_configured and not k.home:
            meta["home_person_warning"] = f"home_person {k.home_configured} is not in the file."
        elif not k.home_configured:
            meta["home_person_warning"] = ("No home_person is set, so relationships and the 'direct'/'blood' "
                                           "scopes are unavailable. Set [tree] home_person in the config.")
        return meta

    # ------------------------------------------------------------ helpers
    def _person(self, pid: str) -> Person:
        p = self.tree.persons.get(normalize_id(pid) or "")
        if p is None:
            raise NotFound(f"No person with id {normalize_id(pid)} in the file"
                           + (" (or the person is excluded as possibly living)." if self.config.living_mode == "exclude" else "."))
        return p

    def _root(self, person_id: str | None) -> str:
        """Resolve a person id, defaulting to the home person. May be a hidden person."""
        k = self.tree.kinship
        if person_id:
            pid = normalize_id(person_id) or ""
            if pid in k.links.sex:
                return pid
            raise NotFound(f"No person with id {pid} in the file.")
        if k.home:
            return k.home
        raise ValueError("No person_id given and no home_person is set in the config.")

    def _scope(self, scope: str | None) -> tuple[str, list[str]]:
        s = (scope or self.config.default_scope or "direct").lower()
        if s not in SCOPES:
            raise ValueError(f"scope must be one of {', '.join(SCOPES)}")
        notes: list[str] = []
        if s != "all" and not self.tree.kinship.home:
            notes.append(f"scope '{s}' needs a home_person; showing everyone instead.")
            s = "all"
        return s, notes

    def _scope_info(self, scope: str, notes: list[str]) -> dict[str, Any]:
        d: dict[str, Any] = {"scope": scope, "scope_means": SCOPE_HELP[scope]}
        if notes:
            d["scope_notes"] = notes
        if scope != "all":
            d["scope_tip"] = "Pass scope='blood' or scope='all' to widen the search."
        return d

    def _visible(self, pid: str) -> bool:
        return self.tree.is_visible(pid)

    def ref(self, pid: str) -> dict[str, Any]:
        t = self.tree
        p = t.persons.get(pid)
        if p is None:
            return {"id": pid, "missing": True}
        rel = t.kinship.label(pid)
        if p.possibly_living:
            d: dict[str, Any] = {"id": pid, "name": LIVING_LABEL, "possibly_living": True}
        else:
            b, dd = birth_date(p), death_date(p)
            d = {"id": pid, "name": p.display_name, "birth": b.raw if b else None, "death": dd.raw if dd else None}
        if rel:
            d["relationship"] = rel
        return d

    def _close(self, pid: str) -> tuple[int, int, int]:
        return self.tree.kinship.closeness(pid)

    def _events(self, events: list[Event]) -> list[dict[str, Any]]:
        out = []
        for e in sorted(events, key=_sort_key):
            d = e.as_dict()
            if e.tag in SENSITIVE_TAGS:
                d["value"] = "(withheld: identification number)"
            out.append(d)
        return out

    def _parent_links(self, pid: str) -> list[tuple[str, str, str | None]]:
        """(parent, role, pedigree) from the unfiltered link snapshot."""
        k = self.tree.kinship
        out = []
        for par in k.links.parents.get(pid, []):
            sex = (k.links.sex.get(par) or "").upper()
            role = "father" if sex == "M" else "mother" if sex == "F" else "parent"
            out.append((par, role, k.links.pedigree.get((pid, par))))
        return out

    # ------------------------------------------------------------ tools
    def find_person(self, name: str, birth_year_from: int | None = None, birth_year_to: int | None = None,
                    limit: int = 50, scope: str = "all") -> dict[str, Any]:
        tokens = normalize_text(name).split()
        if not tokens:
            raise ValueError("name must contain at least one letter or digit")
        sc, notes = self._scope(scope)
        k = self.tree.kinship
        limit = max(1, min(limit, self.config.max_results))
        use_range = birth_year_from is not None or birth_year_to is not None
        matches, unknown = [], []
        for p in self.tree.persons.values():
            if p.possibly_living or not k.in_scope(p.id, sc):
                continue
            hit = None
            for n in p.names:
                words = normalize_text(f"{n.display} {n.given or ''} {n.surname or ''}").split()
                if all(any(w.startswith(t) for w in words) for t in tokens):
                    hit = n
                    break
            if hit is None:
                continue
            entry = self.ref(p.id)
            if hit is not p.names[0]:
                entry["matched_name"] = {"name": hit.display, "type": hit.type}
            if use_range:
                b = birth_date(p)
                lo, hi = b.year_bounds(widen_approx=True) if b else (None, None)
                if b is None or (lo is None and hi is None):
                    chr_ = p.first_date("CHR", "BAPM")
                    entry["note"] = "birth year not recorded" + (f"; christening/baptism recorded as {chr_.raw}" if chr_ else "")
                    unknown.append(entry)
                    continue
                qlo = birth_year_from if birth_year_from is not None else -10**6
                qhi = birth_year_to if birth_year_to is not None else 10**6
                if (hi is not None and hi < qlo) or (lo is not None and lo > qhi):
                    continue
                if b.kind != "exact":
                    entry["note"] = f"birth date is {b.kind} ({b.raw}); included because the range overlaps"
            matches.append(entry)
        matches.sort(key=lambda e: (self._close(e["id"]), e["name"]))
        unknown.sort(key=lambda e: (self._close(e["id"]), e["name"]))
        shown, omitted = _cap(matches, limit)
        res: dict[str, Any] = {
            "query": {"name": name, "birth_year_from": birth_year_from, "birth_year_to": birth_year_to},
            "count": len(matches), "results": shown, "omitted": omitted,
            "order": "closest relatives of the home person first" if k.home else "file order",
            **self._scope_info(sc, notes),
        }
        if use_range:
            res["birth_year_unknown"] = unknown[:limit]
            res["birth_year_unknown_note"] = ("These people match the name but have no usable birth date, "
                                              "so they could not be checked against the year range.")
        res.update(self._meta())
        return res

    def get_person(self, person_id: str | None = None) -> dict[str, Any]:
        p = self._person(self._root(person_id))
        t = self.tree
        rel = t.kinship.label(p.id)
        if p.possibly_living:
            out = {"id": p.id, "possibly_living": True,
                   "message": "This record may describe a living person, so its details are hidden. "
                              f"Reason: {p.living_reason}.", **self._meta()}
            if rel:
                out["relationship_to_home"] = rel
            return out
        parents = []
        for fid, pedi in p.famc or [(f.id, None) for f in t._child_fams.get(p.id, [])]:
            fam = t.families.get(fid)
            if fam is None:
                parents.append({"family_id": fid, "error": "family record missing from file"})
                continue
            parents.append({
                "family_id": fid, "pedigree": pedi,
                "father": [self.ref(x) for x in fam.husbands] or None,
                "mother": [self.ref(x) for x in fam.wives] or None,
            })
        families = []
        for fam in t.families_as_partner(p.id):
            partners = [self.ref(x) for x in fam.partners if x != p.id]
            entry: dict[str, Any] = {"family_id": fam.id, "spouse": partners or None,
                                     "children": [self.ref(c) for c in fam.children]}
            if fam.id in t.families_with_living_partner:
                entry["events"] = "hidden: a partner may be living"
            else:
                entry["events"] = self._events(fam.events)
                if fam.ordinances:
                    entry["ordinances"] = [o.as_dict() for o in sorted(fam.ordinances, key=_ord_key)]
            families.append(entry)
        return {
            "id": p.id,
            "relationship_to_home": rel,
            "names": [{"full": n.display, "given": n.given, "surname": n.surname, "type": n.type, "raw": n.raw} for n in p.names],
            "sex": p.sexes[0] if len(p.sexes) == 1 else (p.sexes or None),
            "familysearch_id": p.familysearch_id,
            "events": self._events(p.events),
            "ordinances": [o.as_dict() for o in sorted(p.ordinances, key=_ord_key)],
            "parents": parents,
            "spouses_and_children": families,
            "notes": p.notes,
            "sources": [s.as_dict() for s in p.sources],
            "flags": person_issues(t, p),
            **self._meta(),
        }

    def _walk(self, person_id: str | None, generations: int, up: bool, limit: int) -> dict[str, Any]:
        root = self._root(person_id)
        generations = max(1, min(int(generations), MAX_GENERATIONS))
        limit = max(1, min(int(limit), 5000))
        t, k = self.tree, self.tree.kinship
        seen: dict[str, int] = {root: 0}
        repeated: list[dict[str, Any]] = []
        levels: list[dict[str, Any]] = []
        shown = total = 0
        frontier = [root]
        for gen in range(1, generations + 1):
            nxt: list[str] = []
            people: list[dict[str, Any]] = []
            for pid in frontier:
                links = (self._parent_links(pid) if up
                         else [(c, "child", None) for c in k.links.children.get(pid, [])])
                for other, role, pedi in links:
                    if other in seen:
                        repeated.append({"id": other, "first_seen_generation": seen[other],
                                         "again_at_generation": gen, "via": pid})
                        continue
                    seen[other] = gen
                    nxt.append(other)  # keep walking through hidden people
                    if other not in t.persons:
                        continue  # excluded (exclude mode): never listed
                    total += 1
                    if shown >= limit:
                        continue
                    entry = self.ref(other)
                    entry["relation"] = f"{role} of {pid}"
                    if pedi:
                        entry["pedigree"] = pedi
                    people.append(entry)
                    shown += 1
            if not nxt:
                break
            levels.append({"generation": gen, "people": people})
            frontier = nxt
        key = "ancestors" if up else "descendants"
        res: dict[str, Any] = {
            "root": self.ref(root) if root in t.persons else {"id": root, "name": LIVING_LABEL},
            "generations_requested": generations,
            "generations_found": len(levels),
            key: levels,
            "total": total,
            "omitted": total - shown,
        }
        if total > shown:
            res["omitted_note"] = (f"Only the first {shown} people are listed, nearest generations first. "
                                   "Raise 'limit' or lower 'generations' to see the rest.")
        if repeated:
            res["repeated_people"] = repeated[:200]
            res["repeated_note"] = ("These people appear through more than one line (pedigree collapse or a "
                                    "data loop). They are listed once, at their first generation.")
        res.update(self._meta())
        return res

    def get_ancestors(self, person_id: str | None = None, generations: int = 4,
                      limit: int = DEFAULT_LIST_LIMIT) -> dict[str, Any]:
        return self._walk(person_id, generations, True, limit)

    def get_descendants(self, person_id: str | None = None, generations: int = 4,
                        limit: int = DEFAULT_LIST_LIMIT) -> dict[str, Any]:
        return self._walk(person_id, generations, False, limit)

    def relationship(self, person_id: str, other_person_id: str | None = None) -> dict[str, Any]:
        """How other_person_id is related to person_id. With one id: how that person is related to home."""
        k = self.tree.kinship
        if other_person_id is None:
            if not k.home:
                raise ValueError("Give two person ids, or set home_person in the config.")
            a, b = k.home, self._root(person_id)
        else:
            a, b = self._root(person_id), self._root(other_person_id)
        for x in (a, b):
            if x not in self.tree.persons:
                raise NotFound(f"No person with id {x} in the file"
                               + (" (or the person is excluded as possibly living)." if self.config.living_mode == "exclude" else "."))
        ra, rb = self.ref(a), self.ref(b)
        r = k.relationship(a, b)
        out: dict[str, Any] = {"person": ra, "other_person": rb}
        if r["related_by_blood"]:
            out.update({
                "related_by_blood": True,
                "relationship": r["label"],
                "sentence": f"{rb.get('name')} is the {r['label']} of {ra.get('name')}.",
                "generations_to_common_ancestor": {"person": r["generations_up"][0], "other_person": r["generations_up"][1]},
                "closest_common_ancestors": [self.ref(x) for x in r.get("closest_common_ancestors", [])],
            })
            if r.get("half"):
                out["half_note"] = ("Only one shared ancestor is recorded at that level, so this is labelled a "
                                    "half-relationship. If the other parent is simply missing from the file, "
                                    "they may be full relatives.")
        else:
            out["related_by_blood"] = False
            links = k.links
            if b in links.partners.get(a, []):
                out["relationship"] = "spouse"
            else:
                for x in links.partners.get(b, []):
                    rx = k.relationship(a, x)
                    if rx["related_by_blood"]:
                        out["relationship"] = f"spouse of the {rx['label']}"
                        out["via_spouse"] = self.ref(x)
                        break
            if "relationship" not in out:
                out["relationship"] = None
                out["note"] = "No blood or marriage link between these two people was found in the file."
        out["method"] = ("Computed only from parent and child links in the file. A missing or wrong link in the "
                         "file changes the answer.")
        out.update(self._meta())
        return out

    def on_this_day(self, month: int | str, day: int, scope: str | None = None, limit: int = 50) -> dict[str, Any]:
        m = _parse_month(month)
        day = int(day)
        if not 1 <= day <= 31:
            raise ValueError("day must be 1-31")
        sc, notes = self._scope(scope)
        limit = max(1, min(limit, self.config.max_results))
        t, k = self.tree, self.tree.kinship
        out: dict[str, list[dict[str, Any]]] = {"births": [], "marriages": [], "deaths": []}

        def matches(d: GedDate) -> bool:
            s = d.start
            return (d.is_day_precise and s is not None and s.calendar in ("GREGORIAN", "JULIAN")
                    and s.month == m and s.day == day)

        def item(d: GedDate, e: Event) -> dict[str, Any]:
            x: dict[str, Any] = {"date": d.raw, "year": d.start.year if d.start else None, "place": e.place}
            if d.kind != "exact":
                x["date_note"] = f"date is {d.kind}"
            if d.start and d.start.calendar == "JULIAN":
                x["date_note"] = "date is in the Julian calendar; the Gregorian day differs"
            return x

        for p in t.persons.values():
            if p.possibly_living or not k.in_scope(p.id, sc):
                continue
            for e in p.events:
                if e.tag in ("BIRT", "DEAT") and matches(e.date):
                    out["births" if e.tag == "BIRT" else "deaths"].append(
                        {"person": self.ref(p.id), "_k": self._close(p.id), **item(e.date, e)})
        for f in t.families.values():
            if f.id in t.families_with_living_partner or not any(k.in_scope(x, sc) for x in f.partners):
                continue
            for e in f.events:
                if e.tag == "MARR" and matches(e.date):
                    close = min((self._close(x) for x in f.partners), default=(2, 0, 0))
                    out["marriages"].append({"family_id": f.id, "partners": [self.ref(x) for x in f.partners],
                                             "_k": close, **item(e.date, e)})
        res: dict[str, Any] = {"month": GREG_MONTHS[m - 1], "day": day}
        for key, items in out.items():
            items.sort(key=lambda x: (x["_k"], x["year"] or 0))
            for x in items:
                x.pop("_k")
            res[key], res[f"{key}_omitted"] = _cap(items, limit)
        res["order"] = "closest relatives first, then by year" if k.home else "by year"
        res["note"] = ("Only dates recorded to the exact day are included; ranges, year-only and "
                       "month-only dates cannot match a specific day.")
        res.update(self._scope_info(sc, notes))
        res.update(self._meta())
        return res

    def people_by_place(self, place: str, scope: str | None = None, limit: int = 100) -> dict[str, Any]:
        q = normalize_text(place)
        if not q:
            raise ValueError("place must contain at least one letter or digit")
        sc, notes = self._scope(scope)
        limit = max(1, min(limit, self.config.max_results))
        t, k = self.tree, self.tree.kinship
        by_person: dict[str, list[dict[str, Any]]] = {}
        places: dict[str, int] = {}

        def consider(pid: str, e: Event) -> None:
            if e.place and q in normalize_text(e.place):
                by_person.setdefault(pid, []).append(
                    {"event": e.label, "date": e.date.raw or None, "place": e.place})
                places[e.place] = places.get(e.place, 0) + 1

        for p in t.persons.values():
            if p.possibly_living or not k.in_scope(p.id, sc):
                continue
            for e in p.events:
                consider(p.id, e)
        for f in t.families.values():
            if f.id in t.families_with_living_partner:
                continue
            for e in f.events:
                for pid in f.partners:
                    if self._visible(pid) and k.in_scope(pid, sc):
                        consider(pid, e)
        people = [{"person": self.ref(pid), "events": evs} for pid, evs in by_person.items()]
        people.sort(key=lambda x: (self._close(x["person"]["id"]), x["person"].get("name") or ""))
        shown, omitted = _cap(people, limit)
        ranked = sorted(places.items(), key=lambda kv: -kv[1])
        res = {
            "query": place, "count": len(people), "results": shown, "omitted": omitted,
            "order": "closest relatives first" if k.home else "by name",
            "matched_place_strings": dict(ranked[:50]),
            "other_matched_place_strings": max(0, len(ranked) - 50),
            "note": "Matching is a case- and accent-insensitive text search of place names as written "
                    "in the file. Places are not geocoded, so spelling variants are not merged.",
            **self._scope_info(sc, notes),
        }
        res.update(self._meta())
        return res

    def _ancestor_list(self, root: str, generations: int | None) -> list[tuple[str, int]]:
        k = self.tree.kinship
        gens = k.anc_gen if root == k.home else k.links.ancestors(root)
        limit = MAX_GENERATIONS if generations is None else max(0, min(int(generations), MAX_GENERATIONS))
        return sorted(((pid, g) for pid, g in gens.items() if g <= limit), key=lambda x: (x[1], x[0]))

    def migration_timeline(self, person_id: str | None = None, generations: int = 3,
                           limit: int = DEFAULT_LIST_LIMIT) -> dict[str, Any]:
        root = self._root(person_id)
        t = self.tree
        limit = max(1, min(int(limit), 5000))
        people = self._ancestor_list(root, generations)
        in_set = {pid: g for pid, g in people}

        timeline, undated, per_person = [], [], []
        hidden = 0
        for pid, g in people:
            p = t.persons.get(pid)
            if p is None or p.possibly_living:
                hidden += 1
                continue
            evs = list(p.events)
            for f in t.families_as_partner(pid):
                if f.id not in t.families_with_living_partner:
                    evs.extend(f.events)
            located = [e for e in evs if e.place]
            dated = sorted([e for e in located if e.date.year_bounds(False) != (None, None)], key=_sort_key)
            moves = []
            for a, b in zip(dated, dated[1:]):
                if normalize_text(a.place or "") != normalize_text(b.place or ""):
                    moves.append({"from": a.place, "from_event": f"{a.label} {a.date.raw}",
                                  "to": b.place, "to_event": f"{b.label} {b.date.raw}"})
            r = self.ref(pid)
            for e in dated:
                timeline.append({"date": e.date.raw, "generation": g, "person": r, "event": e.label, "place": e.place})
            for e in located:
                if e not in dated:
                    undated.append({"generation": g, "person": r, "event": e.label, "place": e.place,
                                    "date": e.date.raw or None})
            per_person.append({"generation": g, "person": r, "places_in_order": [e.place for e in dated], "moves": moves})
        timeline.sort(key=lambda x: _year_of(x["date"]))

        lineage = []
        for pid, g in people:
            if not self._visible(pid):
                continue
            cb = _birth_place(t.persons[pid])
            for par, role, _ in self._parent_links(pid):
                if not self._visible(par) or in_set.get(par) != g + 1:
                    continue
                pb = _birth_place(t.persons[par])
                if cb and pb:
                    lineage.append({"parent": self.ref(par), "role": role, "parent_birth_place": pb,
                                    "child": self.ref(pid), "child_birth_place": cb,
                                    "same_place_text": normalize_text(pb) == normalize_text(cb)})
        tl, tl_om = _cap(timeline, limit)
        pp, pp_om = _cap(per_person, limit)
        ln, ln_om = _cap(lineage, limit)
        ud, ud_om = _cap(undated, limit)
        return {
            "root": self.ref(root) if root in t.persons else {"id": root, "name": LIVING_LABEL},
            "generations": generations,
            "timeline": tl, "timeline_omitted": tl_om,
            "by_person": pp, "by_person_omitted": pp_om,
            "birthplace_changes_between_generations": ln, "birthplace_changes_omitted": ln_om,
            "located_but_undated_events": ud, "located_but_undated_omitted": ud_om,
            "hidden_possibly_living": hidden,
            "note": "A 'move' is two consecutive dated events with different place text. Place strings are "
                    "compared as written, not geocoded. Undated events are listed separately because "
                    "their order cannot be known from the file.",
            **self._meta(),
        }

    def birthplace_rows(self, root: str, generations: int | None) -> tuple[list[tuple], dict[str, int]]:
        """(person id, generation, event, place parts, year) for each visible direct ancestor with a birthplace.

        Uses the birth place, or the christening/baptism place when no birth place is recorded.
        """
        t = self.tree
        rows: list[tuple] = []
        counts = {"hidden": 0, "no_place": 0, "used_christening": 0}
        for pid, g in self._ancestor_list(root, generations):
            if g < 1:
                continue
            p = t.persons.get(pid)
            if p is None or p.possibly_living:
                counts["hidden"] += 1
                continue
            ev = next((e for e in p.events_of("BIRT") if e.place), None)
            if ev is None:
                ev = next((e for e in p.events_of("CHR", "BAPM") if e.place), None)
                if ev is not None:
                    counts["used_christening"] += 1
            parts = [x.strip() for x in (ev.place or "").split(",") if x.strip()] if ev else []
            if not parts:
                counts["no_place"] += 1
                continue
            lo, hi = ev.date.year_bounds(widen_approx=False)
            rows.append((pid, g, ev, parts, lo if lo is not None else hi))
        return rows, counts

    def pedigree(self, person_id: str | None = None, generations: int = 5) -> dict[str, Any]:
        """Ancestors numbered by position (Ahnentafel): 1 = the person, 2n = father of n, 2n+1 = mother of n."""
        root = self._root(person_id)
        generations = max(1, min(int(generations), 9))
        k = self.tree.kinship
        nodes: dict[int, dict[str, Any]] = {}
        seen: dict[str, int] = {}
        frontier = [(1, root)]
        for _ in range(generations + 1):
            nxt = []
            for num, pid in frontier:
                d = self.ref(pid)
                d["position"] = num
                if pid in seen:
                    d["repeat_of"] = seen[pid]
                else:
                    seen[pid] = num
                nodes[num] = d
                if "repeat_of" in d:
                    continue  # pedigree collapse: the line above is already drawn once
                father = mother = None
                for par, role, pedi in self._parent_links(pid):
                    if pedi and pedi.lower() not in ("birth",):
                        continue
                    if role == "father" and father is None:
                        father = par
                    elif role == "mother" and mother is None:
                        mother = par
                if father:
                    nxt.append((2 * num, father))
                if mother:
                    nxt.append((2 * num + 1, mother))
            frontier = nxt
        nodes = {n: d for n, d in nodes.items() if n < 2 ** (generations + 1)}
        return {"root": root, "generations": generations, "nodes": nodes,
                "note": "Only birth (or unspecified) parent links are drawn. A person reached through more than "
                        "one line appears each time, with repeat_of pointing to the first position; their own "
                        "ancestors are drawn only once.", **self._meta()}

    def ancestor_origins(self, person_id: str | None = None, generations: int | None = None,
                         limit: int = DEFAULT_LIST_LIMIT) -> dict[str, Any]:
        """Where direct ancestors were born, grouped by country and region, plus map points."""
        root = self._root(person_id)
        t = self.tree
        limit = max(1, min(int(limit), 5000))
        ancestors = [(pid, g) for pid, g in self._ancestor_list(root, generations) if g >= 1]
        countries: dict[str, dict[str, Any]] = {}
        regions: dict[str, dict[str, Any]] = {}
        by_gen: dict[int, dict[str, int]] = {}
        points, no_coords = [], {}

        def bump(table: dict, key_text: str, g: int, year: int | None) -> None:
            key = normalize_text(key_text)
            row = table.setdefault(key, {"place": key_text, "count": 0, "generations": {}, "years": [None, None],
                                         "_spellings": {}})
            row["count"] += 1
            row["generations"][g] = row["generations"].get(g, 0) + 1
            row["_spellings"][key_text] = row["_spellings"].get(key_text, 0) + 1
            if year is not None:
                lo, hi = row["years"]
                row["years"] = [year if lo is None else min(lo, year), year if hi is None else max(hi, year)]

        rows, counts = self.birthplace_rows(root, generations)
        hidden, no_place, used_christening = counts["hidden"], counts["no_place"], counts["used_christening"]
        for pid, g, ev, parts, year in rows:
            bump(countries, parts[-1], g, year)
            bump(regions, ", ".join(parts[-2:]), g, year)
            by_gen.setdefault(g, {})
            by_gen[g][parts[-1]] = by_gen[g].get(parts[-1], 0) + 1
            lat, lon = _coords(ev.coordinates)
            if lat is not None and lon is not None:
                points.append({"person": self.ref(pid), "generation": g, "event": ev.label, "place": ev.place,
                               "year": year, "lat": lat, "long": lon})
            else:
                no_coords[ev.place] = no_coords.get(ev.place, 0) + 1

        def finish(table: dict) -> list[dict[str, Any]]:
            rows = []
            for row in table.values():
                sp = row.pop("_spellings")
                row["place"] = max(sp.items(), key=lambda kv: kv[1])[0]
                if len(sp) > 1:
                    row["spellings"] = sorted(sp)
                row["earliest_birth_year"], row["latest_birth_year"] = row.pop("years")
                row["generations"] = dict(sorted(row["generations"].items()))
                rows.append(row)
            return sorted(rows, key=lambda r: -r["count"])

        pts, pts_om = _cap(points, limit)
        nc = sorted(no_coords.items(), key=lambda kv: -kv[1])
        return {
            "root": self.ref(root) if root in t.persons else {"id": root, "name": LIVING_LABEL},
            "generations": generations if generations is not None else f"all (up to {MAX_GENERATIONS})",
            "ancestors_found": len(ancestors),
            "with_birthplace": len(ancestors) - hidden - no_place,
            "without_birthplace": no_place,
            "hidden_possibly_living": hidden,
            "used_christening_place_instead_of_birth": used_christening,
            "by_country": finish(countries),
            "by_region": finish(regions)[:100],
            "by_generation": {g: dict(sorted(v.items(), key=lambda kv: -kv[1])) for g, v in sorted(by_gen.items())},
            "map_points": pts, "map_points_omitted": pts_om,
            "places_without_coordinates": dict(nc[:100]),
            "places_without_coordinates_total": len(nc),
            "note": ("'Country' is the last comma-separated part of the place as written in the file and "
                     "'region' the last two parts; nothing is looked up, so spelling variants stay separate "
                     "(variants that differ only in case or accents are merged and listed under 'spellings'). "
                     "Each ancestor is counted once, at their closest generation. Map points come only from "
                     "coordinates stored in the file (PLAC.MAP); no geocoding service is used."),
            **self._meta(),
        }

    def data_quality_report(self, scope: str | None = None, limit_per_section: int = 100) -> dict[str, Any]:
        t, k = self.tree, self.tree.kinship
        sc, notes = self._scope(scope)
        limit = max(1, min(limit_per_section, 1000))
        sections: dict[str, list[dict[str, Any]]] = {}
        checked = 0
        for p in t.persons.values():
            if p.possibly_living or not k.in_scope(p.id, sc):
                continue
            checked += 1
            for issue in person_issues(t, p):
                issue = {"person": self.ref(p.id), **issue}
                sections.setdefault(issue["severity"], []).append(issue)
        for items in sections.values():
            items.sort(key=lambda i: self._close(i["person"]["id"]))
        dups = [g for g in duplicate_name_groups(t) if any(k.in_scope(x["id"], sc) for x in g["people"])]
        living = [p for p in t.persons.values() if p.possibly_living]
        no_dates = sum(1 for p in living if p.living_reason.startswith("no death date and no dated"))
        report: dict[str, Any] = {
            "file": {"path": t.load.path, "gedcom_version": t.version, "parser": t.load.parser,
                     "encoding": t.load.encoding},
            **self._scope_info(sc, notes),
            "summary": {
                "people_in_file": len(t.persons) + t.excluded_living_count,
                "families_in_file": len(t.families),
                "people_checked": checked,
                "possibly_living_hidden": len(living) if self.config.living_mode == "mask" else t.excluded_living_count,
                "hidden_only_because_no_dates": no_dates,
                "issue_counts": {kk: len(v) for kk, v in sections.items()},
                "duplicate_name_groups": len(dups),
                "structural_issues": len(t.structural_issues),
                "parser_warnings": len(t.load.warnings),
            },
        }
        for sev in ("impossible", "implausible", "conflict", "missing", "format"):
            report[sev], om = _cap(sections.get(sev, []), limit)
            if om:
                report[f"{sev}_omitted"] = om
        report["duplicate_names"] = dups[:limit]
        report["structural_issues"] = t.structural_issues[:limit]
        report["parser_warnings"] = t.load.warnings[:limit]
        report["notes"] = [
            "Findings are sorted closest relatives first when a home_person is set.",
            "Checks compare the earliest and latest possible years of each date, so a vague date only "
            "triggers a finding when it cannot be reconciled.",
            "Approximate dates (ABT/CAL/EST) are widened by +/- 5 years for these checks.",
            "'hidden_only_because_no_dates' counts records hidden as possibly living purely because no "
            "dated record shows when they were born. Adding a date to them makes them visible.",
            "Structural issues and parser warnings cover the whole file, whatever the scope.",
        ]
        report.update(self._meta())
        return report


    def _ordinances_of(self, p: Person) -> tuple[list[Ordinance], bool]:
        """A person's own ordinances plus their visible couple sealings, and whether they have a partner family."""
        t = self.tree
        out = list(p.ordinances)
        fams = t.families_as_partner(p.id)
        for f in fams:
            if f.id not in t.families_with_living_partner:
                out.extend(f.ordinances)
        return out, bool(fams)

    def temple_ordinances(self, scope: str | None = None, ordinance: str | None = None, temple: str | None = None,
                          missing: bool = False, limit: int = 100) -> dict[str, Any]:
        t, k = self.tree, self.tree.kinship
        sc, notes = self._scope(scope)
        limit = max(1, min(limit, self.config.max_results))
        key = ordinance.strip().lower().replace(" ", "_") if ordinance else None
        if key is not None and key not in ORDINANCE_KEYS:
            raise ValueError(f"ordinance must be one of {', '.join(ORDINANCE_KEYS)}")
        if missing and key is None:
            raise ValueError("missing=True needs an ordinance, e.g. ordinance='endowment'")
        if missing and temple:
            raise ValueError("temple cannot be combined with missing=True")
        tq = temple.strip() if temple else None
        tq_norm = normalize_text(tq) if tq else None

        def temple_match(o: Ordinance) -> bool:
            if tq is None:
                return True
            if not o.temple_code:
                return False
            if o.temple_code.upper() == tq.upper():
                return True
            return bool(tq_norm) and o.temple_name is not None and tq_norm in normalize_text(o.temple_name)

        stats = {kk: {"label": ORDINANCE_LABELS[kk], "recorded": 0, "not_recorded": 0,
                      "earliest_year": None, "latest_year": None} for kk in ORDINANCE_KEYS}
        stats["sealing_to_spouse"]["no_spouse_family_in_file"] = 0
        temples: dict[str, int] = {}
        statuses: dict[str, int] = {}
        no_temple = 0
        people_in_scope = 0
        matches: list[dict[str, Any]] = []
        for p in t.persons.values():
            if p.possibly_living or not k.in_scope(p.id, sc):
                continue
            people_in_scope += 1
            ords, has_fam = self._ordinances_of(p)
            have = {o.key for o in ords}
            for kk, st in stats.items():
                if kk == "sealing_to_spouse" and not has_fam:
                    st["no_spouse_family_in_file"] += 1
                elif kk in have:
                    st["recorded"] += 1
                else:
                    st["not_recorded"] += 1
            for o in ords:
                if o.temple_code:
                    code = o.temple_code.upper()
                    temples[code] = temples.get(code, 0) + 1
                else:
                    no_temple += 1
                if o.status:
                    statuses[o.status] = statuses.get(o.status, 0) + 1
                lo, hi = o.date.year_bounds(widen_approx=False)
                st = stats[o.key]
                if lo is not None:
                    st["earliest_year"] = lo if st["earliest_year"] is None else min(st["earliest_year"], lo)
                if hi is not None:
                    st["latest_year"] = hi if st["latest_year"] is None else max(st["latest_year"], hi)
            if key is None and tq is None:
                continue
            if missing:
                if key in have or (key == "sealing_to_spouse" and not has_fam):
                    continue
                matches.append({"person": self.ref(p.id),
                                "ordinances_recorded": sorted(have, key=ORDINANCE_KEYS.index)})
            else:
                hit = [o for o in ords if (key is None or o.key == key) and temple_match(o)]
                if hit:
                    matches.append({"person": self.ref(p.id),
                                    "ordinances": [o.as_dict() for o in sorted(hit, key=_ord_key)]})
        by_temple = sorted(({"temple_code": c, "temple_name": TEMPLE_NAMES.get(c), "ordinances": n}
                            for c, n in temples.items()), key=lambda r: (-r["ordinances"], r["temple_code"]))
        shown_t, om_t = _cap(by_temple, 50)
        res: dict[str, Any] = {
            "query": {"ordinance": key, "temple": tq, "missing": missing},
            **self._scope_info(sc, notes),
            "people_in_scope": people_in_scope,
            "by_ordinance": stats,
            "by_temple": shown_t,
            "by_temple_omitted": om_t,
            "ordinances_without_temple": no_temple,
            "unnamed_temple_codes": sum(1 for r in by_temple if r["temple_name"] is None),
        }
        if statuses:
            res["by_status"] = statuses
        if key is not None or tq is not None:
            matches.sort(key=lambda m: (self._close(m["person"]["id"]), m["person"]["name"]))
            res["count"] = len(matches)
            res["people"], res["omitted"] = _cap(matches, limit)
        res["notes"] = [
            "'not_recorded' means this file has no record of that ordinance. It does not show the ordinance "
            "was never done: exports can leave data behind. Check FamilySearch before acting on it.",
            "Couple sealings (sealing_to_spouse) are counted for each partner. People with no spouse family in "
            "the file are counted separately, not as missing.",
            "Temple names come from a bundled code list (from the Gramps project). Codes not in that list are "
            "shown as written with temple_name null; the name is never guessed.",
            "Ordinances of people who may be living, and couple sealings where either partner may be living, "
            "are not shown or counted.",
        ]
        res.update(self._meta())
        return res


def _parse_month(month: int | str) -> int:
    if isinstance(month, int) or (isinstance(month, str) and month.strip().isdigit()):
        m = int(month)
    else:
        key = month.strip().upper()[:3]
        if key not in GREG_MONTHS:
            raise ValueError(f"unknown month {month!r}")
        m = GREG_MONTHS.index(key) + 1
    if not 1 <= m <= 12:
        raise ValueError("month must be 1-12")
    return m


def _year_of(raw: str) -> tuple:
    """Sort key (year, month, day) for a raw date; unknown parts sort first within a year."""
    from .dates import parse_date
    d = parse_date(raw)
    lo, hi = d.year_bounds(widen_approx=False)
    y = lo if lo is not None else (hi if hi is not None else 0)
    s = d.start
    return (y, (s.month or 0) if s else 0, (s.day or 0) if s else 0)


def _birth_place(p: Person) -> str | None:
    for e in p.events_of("BIRT"):
        if e.place:
            return e.place
    return None


_COORD_RE = re.compile(r"^\s*([NSEW])?\s*(-?\d+(?:\.\d+)?)\s*$", re.I)


def _coords(c: dict[str, str] | None) -> tuple[float | None, float | None]:
    """GEDCOM MAP coordinates ("N42.36", "W71.06") to signed decimals; None when absent or malformed."""
    if not c:
        return None, None

    def one(v: str | None, pos: str, neg: str, lim: float) -> float | None:
        if not v:
            return None
        m = _COORD_RE.match(v)
        if not m:
            return None
        x = float(m.group(2))
        h = (m.group(1) or "").upper()
        if h == neg:
            x = -abs(x)
        elif h and h != pos:
            return None
        return x if -lim <= x <= lim else None

    return one(c.get("lat"), "N", "S", 90), one(c.get("long"), "E", "W", 180)
