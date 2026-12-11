"""GEDCOM date parsing for both GEDCOM 5.5.1 and GEDCOM 7 date syntax.

The parser never guesses. A date that does not follow the GEDCOM grammar is
returned with ``kind="unparsed"`` and its raw text, so callers can flag it
instead of silently reinterpreting it.

Supported grammar (both versions unless noted):
  * simple date:   [calendar] [[day] month] year [epoch]
  * approximate:   ABT | CAL | EST  <date>
  * range:         BEF <date> | AFT <date> | BET <date> AND <date>
  * period:        FROM <date> [TO <date>] | TO <date>
  * 5.5.1 only:    INT <date> (<phrase>),  (<phrase>),  dual years "1750/51",
                   calendar escapes like "@#DJULIAN@", epoch "B.C."
  * 7 only:        calendar keywords GREGORIAN, JULIAN, FRENCH_R, HEBREW, epoch "BC"
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Approximate dates ("ABT 1900") are widened by this many years on each side
# whenever they are used for comparisons (quality checks, living test). This
# avoids false "impossible" findings caused by a researcher's estimate.
APPROX_MARGIN_YEARS = 5

GREG_MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
FRENCH_MONTHS = ["VEND", "BRUM", "FRIM", "NIVO", "PLUV", "VENT", "GERM", "FLOR", "PRAI", "MESS", "THER", "FRUC", "COMP"]
HEBREW_MONTHS = ["TSH", "CSH", "KSL", "TVT", "SHV", "ADR", "ADS", "NSN", "IYR", "SVN", "TMZ", "AAV", "ELL"]

_CAL_ESCAPES = {
    "@#DGREGORIAN@": "GREGORIAN",
    "@#DJULIAN@": "JULIAN",
    "@#DHEBREW@": "HEBREW",
    "@#DFRENCH R@": "FRENCH_R",
    "@#DROMAN@": "ROMAN",
    "@#DUNKNOWN@": "UNKNOWN",
}
_CAL_KEYWORDS = {"GREGORIAN", "JULIAN", "HEBREW", "FRENCH_R"}
# Calendars whose year numbers line up with Gregorian years closely enough for
# year-level comparisons. Hebrew and French Republican years do not.
_COMPARABLE_CALENDARS = {"GREGORIAN", "JULIAN"}
_DAYS_IN_MONTH = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


@dataclass(frozen=True)
class SimpleDate:
    calendar: str
    year: int
    month: int | None = None  # 1-based index into the calendar's month list
    day: int | None = None
    dual_year: int | None = None  # 5.5.1 "1750/51" -> 1751

    @property
    def comparable(self) -> bool:
        return self.calendar in _COMPARABLE_CALENDARS

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"calendar": self.calendar, "year": self.year}
        if self.month is not None:
            d["month"] = self.month
        if self.day is not None:
            d["day"] = self.day
        if self.dual_year is not None:
            d["dual_year"] = self.dual_year
        return d


@dataclass(frozen=True)
class GedDate:
    raw: str
    kind: str  # exact|approximate|before|after|between|period|interpreted|phrase|unparsed|empty
    start: SimpleDate | None = None
    end: SimpleDate | None = None
    qualifier: str | None = None
    phrase: str | None = None
    problem: str | None = None  # why it is unparsed
    extras: dict[str, Any] = field(default_factory=dict)

    # ---- comparison helpers -------------------------------------------------
    @property
    def comparable(self) -> bool:
        parts = [p for p in (self.start, self.end) if p is not None]
        return bool(parts) and all(p.comparable for p in parts)

    def year_bounds(self, widen_approx: bool = True) -> tuple[int | None, int | None]:
        """Earliest and latest possible year. ``None`` means unbounded/unknown.

        Returns (None, None) for phrases, unparsed dates, and calendars whose
        years cannot be compared with Gregorian years.
        """
        if not self.comparable:
            return (None, None)
        s, e = self.start, self.end
        assert s is not None
        lo_s, hi_s = s.year, (s.dual_year or s.year)
        if self.kind in ("exact", "interpreted"):
            return (lo_s, hi_s)
        if self.kind == "approximate":
            m = APPROX_MARGIN_YEARS if widen_approx else 0
            return (lo_s - m, hi_s + m)
        if self.kind == "before":
            return (None, hi_s)
        if self.kind == "after":
            return (lo_s, None)
        if self.kind == "between":
            assert e is not None
            return (lo_s, e.dual_year or e.year)
        if self.kind == "period":
            # FROM x TO y / FROM x / TO y. For "TO y" alone start is y.
            if self.qualifier == "TO":
                return (None, hi_s)
            if e is None:
                return (lo_s, None)
            return (lo_s, e.dual_year or e.year)
        return (None, None)

    @property
    def is_day_precise(self) -> bool:
        return (
            self.kind in ("exact", "approximate", "interpreted")
            and self.start is not None
            and self.start.day is not None
            and self.start.month is not None
        )

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"raw": self.raw, "kind": self.kind}
        if self.qualifier:
            d["qualifier"] = self.qualifier
        if self.start:
            d["start"] = self.start.as_dict()
        if self.end:
            d["end"] = self.end.as_dict()
        if self.phrase:
            d["phrase"] = self.phrase
        if self.problem:
            d["problem"] = self.problem
        lo, hi = self.year_bounds(widen_approx=False)
        if lo is not None or hi is not None:
            d["year_range"] = [lo, hi]
        return d


class _Unparsed(Exception):
    pass


def _months_for(calendar: str) -> list[str]:
    if calendar == "FRENCH_R":
        return FRENCH_MONTHS
    if calendar == "HEBREW":
        return HEBREW_MONTHS
    return GREG_MONTHS


def _parse_simple(tokens: list[str]) -> SimpleDate:
    if not tokens:
        raise _Unparsed("missing date")
    calendar = "GREGORIAN"
    explicit_calendar = False
    t = list(tokens)
    if t[0] in _CAL_ESCAPES:
        calendar = _CAL_ESCAPES[t.pop(0)]
        explicit_calendar = True
    elif t[0] in _CAL_KEYWORDS:
        calendar = t.pop(0)
        explicit_calendar = True
    elif t[0].startswith("_"):
        calendar = t.pop(0)  # extension calendar, kept but not comparable
        explicit_calendar = True
    if calendar in ("ROMAN", "UNKNOWN") or (explicit_calendar and calendar.startswith("_")):
        raise _Unparsed(f"calendar {calendar} not supported for interpretation")

    epoch_bc = False
    if t and t[-1] in ("BC", "B.C.", "BCE"):
        epoch_bc = True
        t.pop()
    if not t:
        raise _Unparsed("missing year")

    year_tok = t.pop()
    m = re.fullmatch(r"(\d{1,4})(?:/(\d{2}))?", year_tok)
    if not m:
        raise _Unparsed(f"invalid year '{year_tok}'")
    year = int(m.group(1))
    dual = None
    if m.group(2):
        # "1750/51": the alternate year shares the leading digits.
        dual = int(str(year)[:-2] + m.group(2)) if len(m.group(1)) >= 2 else None
    if epoch_bc:
        year = -year

    month = day = None
    months = _months_for(calendar)
    if t:
        mon_tok = t.pop()
        if mon_tok not in months:
            raise _Unparsed(f"invalid month '{mon_tok}' for {calendar} calendar")
        month = months.index(mon_tok) + 1
    if t:
        day_tok = t.pop()
        if not day_tok.isdigit():
            raise _Unparsed(f"invalid day '{day_tok}'")
        day = int(day_tok)
        max_day = _DAYS_IN_MONTH[month - 1] if months is GREG_MONTHS else 30
        if not 1 <= day <= max_day:
            raise _Unparsed(f"day {day} out of range for month")
    if t:
        raise _Unparsed(f"unexpected tokens {' '.join(t)}")
    return SimpleDate(calendar=calendar, year=year, month=month, day=day, dual_year=dual)


def _tokenize(s: str) -> list[str]:
    # Keep "@#DFRENCH R@" together as one token.
    s = s.replace("@#DFRENCH R@", "@#DFRENCH_R_ESC@")
    toks = s.split()
    return ["@#DFRENCH R@" if x == "@#DFRENCH_R_ESC@" else x for x in toks]


def parse_date(raw: str | None, phrase: str | None = None) -> GedDate:
    """Parse a GEDCOM DATE payload. ``phrase`` is a GEDCOM 7 DATE.PHRASE."""
    if raw is None or not raw.strip():
        if phrase:
            return GedDate(raw="", kind="phrase", phrase=phrase)
        return GedDate(raw=raw or "", kind="empty")
    original = raw
    s = " ".join(raw.strip().split())

    # 5.5.1 trailing "(phrase)" used by INT and pure phrases.
    paren_phrase = None
    pm = re.search(r"\((.*)\)\s*$", s)
    if pm:
        paren_phrase = pm.group(1).strip()
        s = s[: pm.start()].strip()
        if not s:
            return GedDate(raw=original, kind="phrase", phrase=paren_phrase)

    up = s.upper()
    toks = _tokenize(up)
    # Accept a trailing period on qualifiers ("ABT.") which some programs emit.
    if toks and toks[0].endswith(".") and toks[0][:-1] in {"ABT", "CAL", "EST", "BEF", "AFT", "BET", "INT"}:
        toks[0] = toks[0][:-1]
    ph = phrase or paren_phrase
    try:
        head = toks[0]
        if head in ("ABT", "CAL", "EST"):
            return GedDate(original, "approximate", _parse_simple(toks[1:]), qualifier=head, phrase=ph)
        if head == "BEF":
            return GedDate(original, "before", _parse_simple(toks[1:]), qualifier=head, phrase=ph)
        if head == "AFT":
            return GedDate(original, "after", _parse_simple(toks[1:]), qualifier=head, phrase=ph)
        if head == "INT":
            return GedDate(original, "interpreted", _parse_simple(toks[1:]), qualifier=head, phrase=ph)
        if head == "BET":
            if "AND" not in toks:
                raise _Unparsed("BET without AND")
            i = toks.index("AND")
            a, b = _parse_simple(toks[1:i]), _parse_simple(toks[i + 1 :])
            return GedDate(original, "between", a, b, qualifier="BET", phrase=ph)
        if head == "FROM":
            if "TO" in toks:
                i = toks.index("TO")
                a, b = _parse_simple(toks[1:i]), _parse_simple(toks[i + 1 :])
                return GedDate(original, "period", a, b, qualifier="FROM", phrase=ph)
            return GedDate(original, "period", _parse_simple(toks[1:]), qualifier="FROM", phrase=ph)
        if head == "TO":
            return GedDate(original, "period", _parse_simple(toks[1:]), qualifier="TO", phrase=ph)
        return GedDate(original, "exact", _parse_simple(toks), phrase=ph)
    except _Unparsed as exc:
        return GedDate(raw=original, kind="unparsed", phrase=ph, problem=str(exc))
