"""In-memory family tree built from normalized GEDCOM records.

Everything here is a direct reading of the file. Nothing is inferred except
the "possibly living" status, which is a privacy safeguard (see
``Tree._compute_living``) and is never reported as a fact about a person.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from .config import Config
from .dates import GedDate, parse_date
from .loader import LoadResult, Node
from .relations import Kinship, Links
from .temples import TEMPLE_NAMES

INDI_EVENT_TAGS = {
    "BIRT": "Birth", "CHR": "Christening", "BAPM": "Baptism", "DEAT": "Death", "BURI": "Burial",
    "CREM": "Cremation", "ADOP": "Adoption", "BARM": "Bar mitzvah", "BASM": "Bat mitzvah",
    "BLES": "Blessing", "CHRA": "Adult christening", "CONF": "Confirmation", "FCOM": "First communion",
    "ORDN": "Ordination", "NATU": "Naturalization", "EMIG": "Emigration", "IMMI": "Immigration",
    "CENS": "Census", "PROB": "Probate", "WILL": "Will", "GRAD": "Graduation", "RETI": "Retirement",
    "EVEN": "Event", "RESI": "Residence", "OCCU": "Occupation", "EDUC": "Education", "RELI": "Religion",
    "TITL": "Title", "NATI": "Nationality", "PROP": "Property", "DSCR": "Physical description",
    "CAST": "Caste", "NCHI": "Number of children", "NMR": "Number of marriages", "FACT": "Fact",
    "IDNO": "Identification number", "SSN": "Social security number",
}
FAM_EVENT_TAGS = {
    "MARR": "Marriage", "MARB": "Marriage banns", "MARC": "Marriage contract", "MARL": "Marriage license",
    "MARS": "Marriage settlement", "ENGA": "Engagement", "DIV": "Divorce", "DIVF": "Divorce filed",
    "ANUL": "Annulment", "CENS": "Census", "EVEN": "Event", "RESI": "Residence", "NCHI": "Number of children",
}
# Latter-day Saint ordinances. WAC is the older tag RootsMagic and FamilySearch
# exports use; GEDCOM 7 calls the same ordinance INIL. Both map to one key.
ORDINANCE_TAGS = {
    "BAPL": ("baptism", "LDS baptism"),
    "CONL": ("confirmation", "LDS confirmation"),
    "WAC": ("initiatory", "LDS initiatory"),
    "INIL": ("initiatory", "LDS initiatory"),
    "ENDL": ("endowment", "LDS endowment"),
    "SLGC": ("sealing_to_parents", "LDS sealing to parents"),
}
FAM_ORDINANCE_TAGS = {"SLGS": ("sealing_to_spouse", "LDS sealing to spouse")}
ORDINANCE_KEYS = ("baptism", "confirmation", "initiatory", "endowment", "sealing_to_parents", "sealing_to_spouse")
# Identifiers that should not be exposed even for deceased people.
SENSITIVE_TAGS = {"SSN", "IDNO"}
BIRTH_LIKE = ("BIRT", "CHR", "BAPM")
DEATH_LIKE = ("DEAT", "BURI", "CREM")


def normalize_text(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^\w\s]", " ", s.lower())
    return " ".join(s.split())


@dataclass
class Source:
    id: str | None
    title: str | None
    page: str | None = None
    text: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in {"id": self.id, "title": self.title, "page": self.page, "text": self.text}.items() if v}


@dataclass
class Event:
    tag: str
    label: str
    date: GedDate
    place: str | None = None
    coordinates: dict[str, str] | None = None
    value: str | None = None
    type: str | None = None
    age: str | None = None
    cause: str | None = None
    address: str | None = None
    notes: list[str] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)
    family_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"tag": self.tag, "label": self.label}
        if self.type:
            d["type"] = self.type
        if self.value and self.value != "Y":
            d["value"] = self.value
        if self.date.kind != "empty":
            d["date"] = self.date.as_dict()
        else:
            d["date"] = None
        d["place"] = self.place
        if self.coordinates:
            d["coordinates"] = self.coordinates
        for k in ("age", "cause", "address"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        if self.family_id:
            d["family_id"] = self.family_id
        if self.notes:
            d["notes"] = self.notes
        if self.sources:
            d["sources"] = [s.as_dict() for s in self.sources]
        return d


@dataclass
class Ordinance:
    tag: str
    key: str
    label: str
    date: GedDate
    temple_code: str | None = None
    place: str | None = None
    status: str | None = None
    status_date: str | None = None
    family_id: str | None = None          # SLGS: the couple's family
    parent_family_id: str | None = None   # SLGC: the parents' family, when recorded
    notes: list[str] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)

    @property
    def temple_name(self) -> str | None:
        return TEMPLE_NAMES.get(self.temple_code.upper()) if self.temple_code else None

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"ordinance": self.key, "label": self.label, "tag": self.tag,
                             "date": self.date.as_dict() if self.date.kind != "empty" else None}
        if self.temple_code:
            d["temple_code"] = self.temple_code
            d["temple_name"] = self.temple_name
            if self.temple_name is None:
                d["temple_note"] = "code not in the bundled temple list; shown as written"
        for k in ("place", "status", "status_date", "family_id", "parent_family_id"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        if self.notes:
            d["notes"] = self.notes
        if self.sources:
            d["sources"] = [s.as_dict() for s in self.sources]
        return d


@dataclass
class Name:
    raw: str
    display: str
    given: str | None
    surname: str | None
    type: str | None


@dataclass
class Person:
    id: str
    names: list[Name] = field(default_factory=list)
    sexes: list[str] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    famc: list[tuple[str, str | None]] = field(default_factory=list)  # (family id, pedigree)
    fams: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)
    ordinances: list[Ordinance] = field(default_factory=list)
    familysearch_id: str | None = None
    possibly_living: bool = False
    living_reason: str = ""

    @property
    def display_name(self) -> str:
        return self.names[0].display if self.names else "(no name recorded)"

    def events_of(self, *tags: str) -> list[Event]:
        return [e for e in self.events if e.tag in tags]

    def first_date(self, *tags: str) -> GedDate | None:
        for t in tags:
            for e in self.events_of(t):
                if e.date.kind not in ("empty",):
                    return e.date
        return None


@dataclass
class Family:
    id: str
    husbands: list[str] = field(default_factory=list)
    wives: list[str] = field(default_factory=list)
    children: list[str] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    ordinances: list[Ordinance] = field(default_factory=list)

    @property
    def partners(self) -> list[str]:
        return self.husbands + self.wives


def parse_name(node: Node) -> Name:
    raw = node.value or ""
    given = node.text("GIVN")
    surname = node.text("SURN")
    if raw:
        m = re.search(r"/([^/]*)/?", raw)
        if surname is None and m:
            surname = m.group(1).strip() or None
        if given is None:
            g = raw[: m.start()].strip() if m else raw.strip()
            given = g or None
        display = " ".join(raw.replace("/", " ").split())
    else:
        parts = [node.text("NPFX"), given, node.text("SPFX"), surname, node.text("NSFX")]
        display = " ".join(p for p in parts if p)
    return Name(raw=raw, display=display or "(empty name)", given=given, surname=surname, type=node.text("TYPE"))


class Tree:
    def __init__(self, load: LoadResult, config: Config):
        self.load = load
        self.config = config
        self.version = load.version
        self.persons: dict[str, Person] = {}
        self.families: dict[str, Family] = {}
        self.source_records: dict[str, Node] = {}
        self.note_records: dict[str, Node] = {}
        self.structural_issues: list[dict[str, Any]] = []
        self.excluded_living_count = 0
        self._build()
        self._compute_living()
        # Snapshot links before privacy filtering so relationships stay correct.
        self.kinship = Kinship(Links.from_tree(self), config.home_person)
        if config.living_mode == "exclude":
            self._exclude_living()

    # ---------------------------------------------------------------- building
    def _build(self) -> None:
        recs = self.load.records
        for r in recs:
            if r.tag == "SOUR" and r.xref:
                self.source_records[r.xref] = r
            elif r.tag in ("NOTE", "SNOTE") and r.xref:
                self.note_records[r.xref] = r
        for r in recs:
            if r.tag == "INDI" and r.xref:
                self.persons[r.xref] = self._person(r)
            elif r.tag == "FAM" and r.xref:
                self.families[r.xref] = self._family(r)
        self._check_links()
        self._index()

    def _index(self) -> None:
        self._child_fams: dict[str, list[Family]] = {}
        self._partner_fams: dict[str, list[Family]] = {}
        for f in self.families.values():
            for c in f.children:
                self._child_fams.setdefault(c, []).append(f)
            for x in f.partners:
                self._partner_fams.setdefault(x, []).append(f)

    def _notes(self, node: Node) -> list[str]:
        out = []
        for n in node.children:
            if n.tag not in ("NOTE", "SNOTE"):
                continue
            if n.pointer:
                if n.pointer == "@VOID@":
                    continue
                target = self.note_records.get(n.pointer)
                if target is None:
                    self.structural_issues.append({"issue": "dangling_note_pointer", "pointer": n.pointer})
                elif target.value:
                    out.append(target.value)
            elif n.value:
                out.append(n.value)
        return out

    def _sources(self, node: Node) -> list[Source]:
        out = []
        for s in node.all("SOUR"):
            page = s.text("PAGE")
            if s.pointer and s.pointer != "@VOID@":
                rec = self.source_records.get(s.pointer)
                if rec is None:
                    self.structural_issues.append({"issue": "dangling_source_pointer", "pointer": s.pointer})
                out.append(Source(id=s.pointer, title=rec.text("TITL") if rec else None, page=page))
            elif s.value:
                out.append(Source(id=None, title=None, page=page, text=s.value))
        return out

    def _event(self, n: Node, labels: dict[str, str], family_id: str | None = None) -> Event:
        date_node = n.first("DATE")
        phrase = date_node.text("PHRASE") if date_node else None
        date = parse_date(date_node.value if date_node else None, phrase)
        plac = n.first("PLAC")
        coords = None
        if plac is not None:
            mp = plac.first("MAP")
            if mp is not None:
                coords = {k: v for k, v in {"lat": mp.text("LATI"), "long": mp.text("LONG")}.items() if v}
        addr = n.first("ADDR")
        return Event(
            tag=n.tag,
            label=labels.get(n.tag, n.tag),
            date=date,
            place=plac.value if plac is not None and plac.value else None,
            coordinates=coords or None,
            value=n.value,
            type=n.text("TYPE"),
            age=n.text("AGE"),
            cause=n.text("CAUS"),
            address=addr.value if addr is not None else None,
            notes=self._notes(n),
            sources=self._sources(n),
            family_id=family_id,
        )

    def _ordinance(self, n: Node, labels: dict[str, tuple[str, str]], family_id: str | None = None) -> Ordinance:
        date_node = n.first("DATE")
        phrase = date_node.text("PHRASE") if date_node else None
        stat = n.first("STAT")
        famc = n.first("FAMC")
        key, label = labels[n.tag]
        return Ordinance(
            tag=n.tag, key=key, label=label,
            date=parse_date(date_node.value if date_node else None, phrase),
            temple_code=n.text("TEMP"),
            place=n.text("PLAC"),
            status=stat.value if stat is not None and stat.value else None,
            status_date=stat.text("DATE") if stat is not None else None,
            family_id=family_id,
            parent_family_id=famc.pointer if famc is not None and famc.pointer != "@VOID@" else None,
            notes=self._notes(n),
            sources=self._sources(n),
        )

    def _person(self, r: Node) -> Person:
        p = Person(id=r.xref or "")
        for c in r.children:
            if c.tag == "NAME":
                p.names.append(parse_name(c))
            elif c.tag == "SEX" and c.value:
                p.sexes.append(c.value)
            elif c.tag == "FAMC" and c.pointer and c.pointer != "@VOID@":
                p.famc.append((c.pointer, c.text("PEDI")))
            elif c.tag == "FAMS" and c.pointer and c.pointer != "@VOID@":
                p.fams.append(c.pointer)
            elif c.tag in INDI_EVENT_TAGS:
                p.events.append(self._event(c, INDI_EVENT_TAGS))
            elif c.tag in ORDINANCE_TAGS:
                p.ordinances.append(self._ordinance(c, ORDINANCE_TAGS))
            elif c.tag == "_FSFTID" and c.value and p.familysearch_id is None:
                p.familysearch_id = c.value.strip()
        p.notes = self._notes(r)
        p.sources = self._sources(r)
        return p

    def _family(self, r: Node) -> Family:
        f = Family(id=r.xref or "")
        for c in r.children:
            ptr = c.pointer if c.pointer and c.pointer != "@VOID@" else None
            if c.tag == "HUSB" and ptr:
                f.husbands.append(ptr)
            elif c.tag == "WIFE" and ptr:
                f.wives.append(ptr)
            elif c.tag == "CHIL" and ptr:
                f.children.append(ptr)
            elif c.tag in FAM_EVENT_TAGS:
                f.events.append(self._event(c, FAM_EVENT_TAGS, family_id=f.id))
            elif c.tag in FAM_ORDINANCE_TAGS:
                f.ordinances.append(self._ordinance(c, FAM_ORDINANCE_TAGS, family_id=f.id))
        return f

    def _check_links(self) -> None:
        si = self.structural_issues
        for p in self.persons.values():
            for fid, _ in p.famc:
                fam = self.families.get(fid)
                if fam is None:
                    si.append({"issue": "dangling_family_pointer", "person": p.id, "pointer": fid, "tag": "FAMC"})
                elif p.id not in fam.children:
                    si.append({"issue": "one_way_link", "person": p.id, "family": fid,
                               "detail": "person lists FAMC but family has no matching CHIL"})
            for fid in p.fams:
                fam = self.families.get(fid)
                if fam is None:
                    si.append({"issue": "dangling_family_pointer", "person": p.id, "pointer": fid, "tag": "FAMS"})
                elif p.id not in fam.partners:
                    si.append({"issue": "one_way_link", "person": p.id, "family": fid,
                               "detail": "person lists FAMS but family has no matching HUSB/WIFE"})
        for f in self.families.values():
            for role, ids in (("HUSB", f.husbands), ("WIFE", f.wives), ("CHIL", f.children)):
                for pid in ids:
                    if pid not in self.persons:
                        si.append({"issue": "dangling_person_pointer", "family": f.id, "pointer": pid, "tag": role})
            if len(f.husbands) > 1 or len(f.wives) > 1:
                si.append({"issue": "multiple_husb_or_wife", "family": f.id})

    # ------------------------------------------------------------- relations
    # These use the raw links in the FAM records (the GEDCOM 7 spec makes FAM
    # the authoritative side). Missing persons are skipped.
    def parents_of(self, pid: str) -> list[tuple[str, str, str | None, str]]:
        """Return (parent id, role, pedigree, family id)."""
        out = []
        p = self.persons.get(pid)
        pedi = {fid: ped for fid, ped in (p.famc if p else [])}
        for f in self._child_fams.get(pid, []):
            for h in f.husbands:
                if h in self.persons:
                    out.append((h, "father", pedi.get(f.id), f.id))
            for w in f.wives:
                if w in self.persons:
                    out.append((w, "mother", pedi.get(f.id), f.id))
        return out

    def families_as_partner(self, pid: str) -> list[Family]:
        return list(self._partner_fams.get(pid, []))

    def children_of(self, pid: str) -> list[tuple[str, str]]:
        out = []
        for f in self.families_as_partner(pid):
            for c in f.children:
                if c in self.persons:
                    out.append((c, f.id))
        return out

    # ---------------------------------------------------------------- living
    def _compute_living(self) -> None:
        """Mark people as possibly living.

        Rule from the project brief: a person is treated as possibly living
        when they have no death date AND were born within the last
        ``living_years`` years. When the birth date is missing we cannot show
        that, so we treat the person as possibly living unless a dated record
        proves they were born before the cutoff year:
          * any of their own dated events (birth, christening, marriage, ...)
          * the birth/christening of one of their children
          * a parent's death (mother: same year; father: year + 1)
          * a dated temple ordinance for them or their couple (nobody receives
            one before birth, so the date is an upper bound on birth). No
            ordinance is ever taken as evidence of death.
        Approximate dates are widened by APPROX_MARGIN_YEARS for safety.
        """
        cutoff = self.config.current_year - self.config.living_years
        for p in self.persons.values():
            has_death_date = any(e.date.kind != "empty" for e in p.events_of("DEAT"))
            if has_death_date:
                continue
            uppers: list[int] = []

            def add(d: GedDate, extra: int = 0) -> None:
                _, hi = d.year_bounds(widen_approx=True)
                if hi is not None:
                    uppers.append(hi + extra)

            for e in p.events:
                add(e.date)
            for o in p.ordinances:
                add(o.date)
            for f in self.families_as_partner(p.id):
                for e in f.events:
                    add(e.date)
                for o in f.ordinances:
                    add(o.date)
            for cid, _ in self.children_of(p.id):
                for e in self.persons[cid].events_of(*BIRTH_LIKE):
                    add(e.date)
            for parent_id, role, _, _ in self.parents_of(p.id):
                for e in self.persons[parent_id].events_of("DEAT"):
                    add(e.date, extra=1 if role == "father" else 0)

            latest_birth = min(uppers) if uppers else None
            if latest_birth is None:
                p.possibly_living, p.living_reason = True, "no death date and no dated record that places birth before the cutoff"
            elif latest_birth >= cutoff:
                p.possibly_living, p.living_reason = True, f"no death date and birth could be in or after {cutoff}"
        # Family events (marriage, divorce, ...) are facts about both partners,
        # so they are hidden when either partner is possibly living.
        self.families_with_living_partner = {
            f.id for f in self.families.values()
            if any(self.persons.get(x) and self.persons[x].possibly_living for x in f.partners)
        }

    def _exclude_living(self) -> None:
        living = {pid for pid, p in self.persons.items() if p.possibly_living}
        self.excluded_living_count = len(living)
        for pid in living:
            del self.persons[pid]
        for f in self.families.values():
            f.husbands = [x for x in f.husbands if x not in living]
            f.wives = [x for x in f.wives if x not in living]
            f.children = [x for x in f.children if x not in living]
        self._index()

    def is_visible(self, pid: str) -> bool:
        p = self.persons.get(pid)
        return p is not None and not p.possibly_living
