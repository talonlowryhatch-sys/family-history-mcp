"""Tool implementations. Pure Python, no MCP dependency, so they are easy to test."""

from __future__ import annotations

import threading
from collections import deque
from pathlib import Path
from typing import Any

from .config import Config
from .dates import GREG_MONTHS, GedDate
from .loader import load_gedcom
from .quality import birth_date, death_date, duplicate_name_groups, person_issues
from .tree import SENSITIVE_TAGS, Event, Person, Tree, normalize_text

MAX_GENERATIONS = 25
LIVING_LABEL = "Living person (details hidden)"
PRIVACY_NOTE = (
    "People who may be living (no death date and possibly born within the last {years} years) "
    "are {mode}."
)
FACTS_NOTE = "All values are copied from the GEDCOM file. Nothing is inferred or filled in."


class NotFound(Exception):
    pass


def _norm_id(pid: str) -> str:
    pid = pid.strip()
    return pid if pid.startswith("@") else f"@{pid}@"


def _sort_key(e: Event) -> tuple:
    lo, hi = e.date.year_bounds(widen_approx=False)
    y = lo if lo is not None else hi
    s = e.date.start
    return (y is None, y or 0, (s.month or 0) if s else 0, (s.day or 0) if s else 0)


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
        return {
            "privacy": PRIVACY_NOTE.format(years=self.config.living_years, mode=mode),
            "provenance": FACTS_NOTE,
            "gedcom_version": t.version,
        }

    # ------------------------------------------------------------ helpers
    def _person(self, pid: str) -> Person:
        p = self.tree.persons.get(_norm_id(pid))
        if p is None:
            raise NotFound(f"No person with id {_norm_id(pid)} in the file"
                           + (" (or the person is excluded as possibly living)." if self.config.living_mode == "exclude" else "."))
        return p

    def ref(self, pid: str) -> dict[str, Any]:
        p = self.tree.persons.get(pid)
        if p is None:
            return {"id": pid, "missing": True}
        if p.possibly_living:
            return {"id": pid, "name": LIVING_LABEL, "possibly_living": True}
        b, d = birth_date(p), death_date(p)
        return {"id": pid, "name": p.display_name,
                "birth": b.raw if b else None, "death": d.raw if d else None}

    def _events(self, events: list[Event]) -> list[dict[str, Any]]:
        out = []
        for e in sorted(events, key=_sort_key):
            d = e.as_dict()
            if e.tag in SENSITIVE_TAGS:
                d["value"] = "(withheld: identification number)"
            out.append(d)
        return out

    # ------------------------------------------------------------ tools
    def find_person(self, name: str, birth_year_from: int | None = None,
                    birth_year_to: int | None = None, limit: int = 50) -> dict[str, Any]:
        tokens = normalize_text(name).split()
        if not tokens:
            raise ValueError("name must contain at least one letter or digit")
        limit = max(1, min(limit, self.config.max_results))
        use_range = birth_year_from is not None or birth_year_to is not None
        matches, unknown = [], []
        for p in self.tree.persons.values():
            if p.possibly_living:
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
        res: dict[str, Any] = {
            "query": {"name": name, "birth_year_from": birth_year_from, "birth_year_to": birth_year_to},
            "count": len(matches), "results": matches[:limit],
            "truncated": len(matches) > limit,
        }
        if use_range:
            res["birth_year_unknown"] = unknown[:limit]
            res["birth_year_unknown_note"] = ("These people match the name but have no usable birth date, "
                                              "so they could not be checked against the year range.")
        res.update(self._meta())
        return res

    def get_person(self, person_id: str) -> dict[str, Any]:
        p = self._person(person_id)
        t = self.tree
        if p.possibly_living:
            return {"id": p.id, "possibly_living": True,
                    "message": "This record may describe a living person, so its details are hidden. "
                               f"Reason: {p.living_reason}.", **self._meta()}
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
            families.append(entry)
        flags = person_issues(t, p)
        return {
            "id": p.id,
            "names": [{"full": n.display, "given": n.given, "surname": n.surname, "type": n.type, "raw": n.raw} for n in p.names],
            "sex": p.sexes[0] if len(p.sexes) == 1 else (p.sexes or None),
            "events": self._events(p.events),
            "parents": parents,
            "spouses_and_children": families,
            "notes": p.notes,
            "sources": [s.as_dict() for s in p.sources],
            "flags": flags,
            **self._meta(),
        }

    def _walk(self, person_id: str, generations: int, up: bool) -> dict[str, Any]:
        root = self._person(person_id)
        generations = max(1, min(int(generations), MAX_GENERATIONS))
        t = self.tree
        seen: dict[str, int] = {root.id: 0}
        repeated: list[dict[str, Any]] = []
        levels: list[list[dict[str, Any]]] = []
        frontier = deque([root.id])
        for gen in range(1, generations + 1):
            nxt: list[str] = []
            level: list[dict[str, Any]] = []
            for pid in frontier:
                links = ([(x, role, pedi) for x, role, pedi, _ in t.parents_of(pid)] if up
                         else [(c, "child", None) for c, _ in t.children_of(pid)])
                for other, role, pedi in links:
                    entry = self.ref(other)
                    entry["relation"] = f"{role} of {pid}"
                    if pedi:
                        entry["pedigree"] = pedi
                    if other in seen:
                        repeated.append({"id": other, "first_seen_generation": seen[other], "again_at_generation": gen,
                                         "via": pid})
                        continue
                    seen[other] = gen
                    level.append(entry)
                    nxt.append(other)
            if not level:
                break
            levels.append(level)
            frontier = deque(nxt)
        key = "ancestors" if up else "descendants"
        res = {
            "root": self.ref(root.id),
            "generations_requested": generations,
            "generations_found": len(levels),
            key: [{"generation": i + 1, "people": lv} for i, lv in enumerate(levels)],
            "total": sum(len(lv) for lv in levels),
        }
        if repeated:
            res["repeated_people"] = repeated
            res["repeated_note"] = ("These people appear through more than one line (pedigree collapse or a "
                                    "data loop). They are listed once, at their first generation.")
        res.update(self._meta())
        return res

    def get_ancestors(self, person_id: str, generations: int = 4) -> dict[str, Any]:
        return self._walk(person_id, generations, up=True)

    def get_descendants(self, person_id: str, generations: int = 4) -> dict[str, Any]:
        return self._walk(person_id, generations, up=False)

    def on_this_day(self, month: int | str, day: int) -> dict[str, Any]:
        m = _parse_month(month)
        day = int(day)
        if not 1 <= day <= 31:
            raise ValueError("day must be 1-31")
        t = self.tree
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
            if p.possibly_living:
                continue
            for e in p.events:
                if e.tag in ("BIRT", "DEAT") and matches(e.date):
                    out["births" if e.tag == "BIRT" else "deaths"].append({"person": self.ref(p.id), **item(e.date, e)})
        for f in t.families.values():
            if f.id in t.families_with_living_partner:
                continue
            for e in f.events:
                if e.tag == "MARR" and matches(e.date):
                    out["marriages"].append({"family_id": f.id, "partners": [self.ref(x) for x in f.partners],
                                             **item(e.date, e)})
        for k in out:
            out[k].sort(key=lambda x: x["year"] or 0)
        return {"month": GREG_MONTHS[m - 1], "day": day, **out,
                "note": "Only dates recorded to the exact day are included; ranges, year-only and "
                        "month-only dates cannot match a specific day.",
                **self._meta()}

    def people_by_place(self, place: str, limit: int = 100) -> dict[str, Any]:
        q = normalize_text(place)
        if not q:
            raise ValueError("place must contain at least one letter or digit")
        limit = max(1, min(limit, self.config.max_results))
        t = self.tree
        by_person: dict[str, list[dict[str, Any]]] = {}
        places: dict[str, int] = {}

        def consider(pid: str, e: Event) -> None:
            if e.place and q in normalize_text(e.place):
                by_person.setdefault(pid, []).append(
                    {"event": e.label, "date": e.date.raw or None, "place": e.place})
                places[e.place] = places.get(e.place, 0) + 1

        for p in t.persons.values():
            if p.possibly_living:
                continue
            for e in p.events:
                consider(p.id, e)
        for f in t.families.values():
            if f.id in t.families_with_living_partner:
                continue
            for e in f.events:
                for pid in f.partners:
                    if t.is_visible(pid):
                        consider(pid, e)
        people = [{"person": self.ref(pid), "events": evs} for pid, evs in by_person.items()]
        people.sort(key=lambda x: x["person"].get("name") or "")
        return {
            "query": place, "count": len(people), "results": people[:limit], "truncated": len(people) > limit,
            "matched_place_strings": dict(sorted(places.items(), key=lambda kv: -kv[1])),
            "note": "Matching is a case- and accent-insensitive text search of place names as written "
                    "in the file. Places are not geocoded, so spelling variants are not merged.",
            **self._meta(),
        }

    def migration_timeline(self, person_id: str, generations: int = 3) -> dict[str, Any]:
        root = self._person(person_id)
        generations = max(0, min(int(generations), MAX_GENERATIONS))
        t = self.tree
        people: list[tuple[str, int]] = [(root.id, 0)]
        seen = {root.id}
        frontier = [root.id]
        for g in range(1, generations + 1):
            nxt = []
            for pid in frontier:
                for par, _, _, _ in t.parents_of(pid):
                    if par not in seen:
                        seen.add(par)
                        people.append((par, g))
                        nxt.append(par)
            frontier = nxt

        timeline, undated, per_person = [], [], []
        hidden = 0
        for pid, g in people:
            p = t.persons[pid]
            if p.possibly_living:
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
            for e in dated:
                timeline.append({"date": e.date.raw, "generation": g, "person": self.ref(pid),
                                 "event": e.label, "place": e.place})
            for e in located:
                if e not in dated:
                    undated.append({"generation": g, "person": self.ref(pid), "event": e.label, "place": e.place,
                                    "date": e.date.raw or None})
            per_person.append({"generation": g, "person": self.ref(pid),
                               "places_in_order": [e.place for e in dated], "moves": moves})
        timeline.sort(key=lambda x: _year_of(x["date"]))

        lineage = []
        for pid, g in people:
            if t.persons[pid].possibly_living:
                continue
            cb = _birth_place(t.persons[pid])
            for par, role, _, _ in t.parents_of(pid):
                if not t.is_visible(par) or (par, g + 1) not in people:
                    continue
                pb = _birth_place(t.persons[par])
                if cb and pb:
                    lineage.append({"parent": self.ref(par), "role": role, "parent_birth_place": pb,
                                    "child": self.ref(pid), "child_birth_place": cb,
                                    "same_place_text": normalize_text(pb) == normalize_text(cb)})
        return {
            "root": self.ref(root.id),
            "generations": generations,
            "timeline": timeline,
            "by_person": per_person,
            "birthplace_changes_between_generations": lineage,
            "located_but_undated_events": undated,
            "hidden_possibly_living": hidden,
            "note": "A 'move' is two consecutive dated events with different place text. Place strings are "
                    "compared as written, not geocoded. Undated events are listed separately because "
                    "their order cannot be known from the file.",
            **self._meta(),
        }

    def data_quality_report(self, limit_per_section: int = 100) -> dict[str, Any]:
        t = self.tree
        limit = max(1, min(limit_per_section, 1000))
        sections: dict[str, list[dict[str, Any]]] = {}
        for p in t.persons.values():
            if p.possibly_living:
                continue
            for issue in person_issues(t, p):
                issue = {"person": self.ref(p.id), **issue}
                sections.setdefault(issue["severity"], []).append(issue)
        dups = duplicate_name_groups(t)
        living = [p for p in t.persons.values() if p.possibly_living]
        no_dates = sum(1 for p in living if p.living_reason.startswith("no death date and no dated"))
        counts = {k: len(v) for k, v in sections.items()}
        report: dict[str, Any] = {
            "file": {"path": t.load.path, "gedcom_version": t.version, "parser": t.load.parser,
                     "encoding": t.load.encoding},
            "summary": {
                "people_checked": len(t.persons) - len(living),
                "families": len(t.families),
                "possibly_living_hidden": len(living) if self.config.living_mode == "mask" else t.excluded_living_count,
                "hidden_only_because_no_dates": no_dates,
                "issue_counts": counts,
                "duplicate_name_groups": len(dups),
                "structural_issues": len(t.structural_issues),
                "parser_warnings": len(t.load.warnings),
            },
        }
        for sev in ("impossible", "implausible", "conflict", "missing", "format"):
            items = sections.get(sev, [])
            report[sev] = items[:limit]
            if len(items) > limit:
                report[f"{sev}_truncated"] = len(items) - limit
        report["duplicate_names"] = dups[:limit]
        report["structural_issues"] = t.structural_issues[:limit]
        report["parser_warnings"] = t.load.warnings[:limit]
        report["notes"] = [
            "Checks compare the earliest and latest possible years of each date, so a vague date only "
            "triggers a finding when it cannot be reconciled.",
            f"Approximate dates (ABT/CAL/EST) are widened by +/- 5 years for these checks.",
            "'hidden_only_because_no_dates' counts records hidden as possibly living purely because no "
            "dated record shows when they were born. Adding a date to them makes them visible.",
            "Thresholds (max lifespan, parent ages) are set in the config [quality] section.",
        ]
        report.update(self._meta())
        return report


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
