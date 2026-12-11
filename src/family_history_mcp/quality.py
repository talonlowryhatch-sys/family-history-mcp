"""Data-quality checks.

Every check compares *ranges* of possible years (see ``GedDate.year_bounds``)
and only fires when the ranges prove the problem. For example "death before
birth" is reported only when the latest possible death year is earlier than
the earliest possible birth year. Approximate dates are widened by
``APPROX_MARGIN_YEARS``. This keeps vague dates from producing false alarms.

Severities:
  impossible   the recorded dates contradict each other
  implausible  possible but outside configured thresholds (see config [quality])
  conflict     the file records the same fact more than once with different values
  missing      an expected fact is absent
  format       a value does not follow the GEDCOM grammar
"""

from __future__ import annotations

from typing import Any

from .dates import GedDate
from .tree import BIRTH_LIKE, Person, Tree


def _issue(check: str, severity: str, message: str, **evidence: Any) -> dict[str, Any]:
    return {"check": check, "severity": severity, "message": message, "evidence": evidence}


def _bounds(d: GedDate | None) -> tuple[int | None, int | None]:
    return d.year_bounds(widen_approx=True) if d else (None, None)


def _overlap(a: tuple[int | None, int | None], b: tuple[int | None, int | None]) -> bool:
    lo = max(x for x in (a[0], b[0]) if x is not None) if (a[0] is not None or b[0] is not None) else None
    hi = min(x for x in (a[1], b[1]) if x is not None) if (a[1] is not None or b[1] is not None) else None
    return lo is None or hi is None or lo <= hi


def _union(dates: list[GedDate]) -> tuple[int | None, int | None] | None:
    """Widest year range covering every recorded value; None if nothing usable.

    When a fact is recorded more than once with different values, checks use
    this union so they only report what every recorded value supports.
    """
    bs = [_bounds(d) for d in dates if d.comparable]
    if not bs:
        return None
    lo = None if any(b[0] is None for b in bs) else min(b[0] for b in bs)  # type: ignore[type-var]
    hi = None if any(b[1] is None for b in bs) else max(b[1] for b in bs)  # type: ignore[type-var]
    return (lo, hi)


def _raws(dates: list[GedDate]) -> str:
    return " / ".join(d.raw for d in dates)


def birth_date(p: Person) -> GedDate | None:
    return p.first_date("BIRT")


def death_date(p: Person) -> GedDate | None:
    return p.first_date("DEAT")


def _dated(p: Person, tag: str) -> list[GedDate]:
    return [e.date for e in p.events_of(tag) if e.date.kind != "empty"]


def person_issues(tree: Tree, p: Person) -> list[dict[str, Any]]:
    cfg = tree.config
    out: list[dict[str, Any]] = []

    # --- missing ------------------------------------------------------------
    if not p.names:
        out.append(_issue("missing_name", "missing", "No NAME record."))
    if not p.sexes:
        out.append(_issue("missing_sex", "missing", "No SEX record."))
    births = _dated(p, "BIRT")
    if not births:
        chr_ = p.first_date("CHR", "BAPM")
        msg = "No birth date recorded."
        if chr_:
            msg += f" A christening/baptism date is recorded ({chr_.raw}), which is not the same fact."
        out.append(_issue("missing_birth_date", "missing", msg))
    deaths = _dated(p, "DEAT")
    if p.events_of("DEAT") and not deaths:
        out.append(_issue("death_without_date", "missing", "A death is recorded but without a date."))
    if not p.events_of("DEAT"):
        bl, bh = _bounds(births[0]) if births else (None, None)
        if bh is not None and cfg.current_year - bh > cfg.max_lifespan:
            out.append(_issue("missing_death_record", "missing",
                              f"Born {births[0].raw} but no death record, so the file implies an age over {cfg.max_lifespan}."))

    # --- conflicts ------------------------------------------------------------
    if len(set(s.upper() for s in p.sexes)) > 1:
        out.append(_issue("conflicting_sex", "conflict", "More than one different SEX value.", values=p.sexes))
    for tag, dates in (("BIRT", births), ("DEAT", deaths)):
        raws = sorted({d.raw for d in dates})
        if len(raws) > 1:
            disjoint = any(not _overlap(_bounds(a), _bounds(b)) for a in dates for b in dates)
            out.append(_issue(f"multiple_{tag.lower()}_dates", "conflict",
                              f"{len(raws)} different {tag} dates recorded"
                              + (" and they cannot all be true." if disjoint else "; they may be compatible."),
                              values=raws))

    # --- format -------------------------------------------------------------
    for e in p.events:
        if e.date.kind == "unparsed":
            out.append(_issue("nonstandard_date", "format",
                              f"{e.label} date '{e.date.raw}' does not follow GEDCOM date syntax ({e.date.problem}).",
                              event=e.tag))

    # --- impossible / implausible within the person ---------------------------
    bb = _union(births)
    db = _union(deaths)
    braw, draw = _raws(births), _raws(deaths)
    if bb and db:
        if db[1] is not None and bb[0] is not None and db[1] < bb[0]:
            out.append(_issue("death_before_birth", "impossible",
                              f"Death ({draw}) is before birth ({braw}).", birth=braw, death=draw))
        if db[0] is not None and bb[1] is not None and db[0] - bb[1] > cfg.max_lifespan:
            out.append(_issue("age_over_max", "implausible",
                              f"Age at death is at least {db[0] - bb[1]} years (threshold {cfg.max_lifespan}).",
                              birth=braw, death=draw))
    if bb and bb[0] is not None:
        for e in p.events:
            # Birth and death are covered above.
            if e.tag in ("BIRT", "DEAT") or e.date.kind == "empty":
                continue
            _, eh = _bounds(e.date)
            if eh is not None and eh < bb[0]:
                out.append(_issue("event_before_birth", "impossible",
                                  f"{e.label} ({e.date.raw}) is before birth ({braw}).", event=e.tag))
    if db and db[1] is not None:
        for e in p.events_of("CHR", "BAPM"):
            el, _ = _bounds(e.date)
            if el is not None and el > db[1]:
                out.append(_issue("event_after_death", "impossible",
                                  f"{e.label} ({e.date.raw}) is after death ({draw}).", event=e.tag))

    # --- family-based checks --------------------------------------------------
    for f in tree.families_as_partner(p.id):
        if f.id in tree.families_with_living_partner:
            continue
        for e in f.events:
            if e.tag != "MARR" or e.date.kind == "empty":
                continue
            ml, mh = _bounds(e.date)
            if bb:
                if mh is not None and bb[0] is not None and mh < bb[0]:
                    out.append(_issue("marriage_before_birth", "impossible",
                                      f"Marriage ({e.date.raw}) is before birth ({braw}).", family=f.id))
                elif ml is not None and bb[1] is not None and ml - bb[1] < cfg.min_parent_age:
                    out.append(_issue("young_at_marriage", "implausible",
                                      f"Could be at most {ml - bb[1]} at marriage ({e.date.raw}).", family=f.id))
            if db and ml is not None and db[1] is not None and ml > db[1]:
                out.append(_issue("marriage_after_death", "impossible",
                                  f"Marriage ({e.date.raw}) is after death ({draw}).", family=f.id))

    # Parent-age checks are reported on the parent.
    for cid, fid in tree.children_of(p.id):
        child = tree.persons[cid]
        if child.possibly_living:
            continue
        cbirths = _dated(child, "BIRT")
        cb = _union(cbirths)
        if not cb:
            continue
        cl, ch = cb
        craw = _raws(cbirths)
        role = "mother" if p.id in tree.families[fid].wives else "father"
        if bb:
            if ch is not None and bb[0] is not None and ch < bb[0]:
                out.append(_issue("child_born_before_parent", "impossible",
                                  f"Child {cid} born {craw}, before this {role} ({braw}).", child=cid))
            else:
                if ch is not None and bb[0] is not None and ch - bb[0] < cfg.min_parent_age:
                    out.append(_issue("parent_too_young", "implausible",
                                      f"Was at most {ch - bb[0]} at the birth of {cid} ({craw}).", child=cid))
                max_age = cfg.max_mother_age if role == "mother" else cfg.max_father_age
                if cl is not None and bb[1] is not None and cl - bb[1] > max_age:
                    out.append(_issue("parent_too_old", "implausible",
                                      f"Was at least {cl - bb[1]} at the birth of {cid} ({craw}); "
                                      f"threshold for a {role} is {max_age}.", child=cid))
        if db and db[1] is not None:
            slack = 0 if role == "mother" else 1  # a father can die before a birth
            if cl is not None and cl > db[1] + slack:
                out.append(_issue("child_born_after_parent_death", "impossible",
                                  f"Child {cid} born {craw}, after this {role}'s death ({draw})"
                                  + ("" if role == "mother" else " by more than a year") + ".", child=cid))
    return out


def duplicate_name_groups(tree: Tree) -> list[dict[str, Any]]:
    from .tree import normalize_text

    groups: dict[str, list[Person]] = {}
    for p in tree.persons.values():
        if p.possibly_living or not p.names:
            continue
        key = normalize_text(p.names[0].display)
        if key:
            groups.setdefault(key, []).append(p)
    out = []
    for key, people in groups.items():
        if len(people) < 2:
            continue
        bs = [_bounds(birth_date(x)) for x in people]
        overlapping = any(_overlap(bs[i], bs[j]) for i in range(len(bs)) for j in range(i + 1, len(bs)))
        out.append({
            "name": people[0].display_name,
            "people": [{"id": x.id, "birth": (birth_date(x).raw if birth_date(x) else None),
                        "death": (death_date(x).raw if death_date(x) else None)} for x in people],
            "birth_dates_compatible": overlapping,
            "note": ("Birth dates overlap or are missing: possibly the same person recorded twice."
                     if overlapping else
                     "Same name but birth dates rule out one person; likely different people (for example a child named after a sibling who died)."),
        })
    out.sort(key=lambda g: (not g["birth_dates_compatible"], g["name"]))
    return out
