"""Kinship: how people are related to the home person (and to each other).

Everything is computed from the parent/child links in the GEDCOM file. A
relationship is described by two numbers:
  ga  generations from person A up to the closest common ancestor
  gb  generations from person B up to that same ancestor
and named with the conventions RootsMagic and FamilySearch use
("3rd great-grandfather", "2nd cousin once removed", "grandaunt").

The link snapshot is taken before privacy filtering, so relationships stay
correct when living people sit between the home person and their ancestors.
Callers decide what may be shown.
"""

from __future__ import annotations

import heapq
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .tree import Tree


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suf = "th"
    else:
        suf = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def _great(k: int) -> str:
    if k <= 0:
        return ""
    if k == 1:
        return "great-"
    return f"{ordinal(k)} great-"


def _word(sex: str | None, male: str, female: str, neutral: str) -> str:
    s = (sex or "").upper()
    return male if s == "M" else female if s == "F" else neutral


def kin_label(ga: int, gb: int, sex: str | None, half: bool = False) -> str:
    """Name what B is to A, given A is ga and B is gb generations below the common ancestor."""
    if ga == 0 and gb == 0:
        return "self"
    if gb == 0:  # B is A's ancestor
        if ga == 1:
            return _word(sex, "father", "mother", "parent")
        base = _word(sex, "grandfather", "grandmother", "grandparent")
        return _great(ga - 2) + base
    if ga == 0:  # B is A's descendant
        if gb == 1:
            return _word(sex, "son", "daughter", "child")
        base = _word(sex, "grandson", "granddaughter", "grandchild")
        return _great(gb - 2) + base
    h = "half-" if half else ""
    if ga == 1 and gb == 1:
        return h + _word(sex, "brother", "sister", "sibling")
    if ga == 1:  # B descends from A's parent: niece/nephew line
        base = _word(sex, "nephew", "niece", "niece/nephew")
        if gb == 2:
            return h + base
        return h + _great(gb - 3) + "grand" + base
    if gb == 1:  # B is a sibling of A's ancestor: aunt/uncle line
        base = _word(sex, "uncle", "aunt", "aunt/uncle")
        if ga == 2:
            return h + base
        return h + _great(ga - 3) + "grand" + base
    degree = min(ga, gb) - 1
    removed = abs(ga - gb)
    label = f"{h}{ordinal(degree)} cousin"
    if removed == 1:
        label += " once removed"
    elif removed == 2:
        label += " twice removed"
    elif removed > 2:
        label += f" {removed} times removed"
    return label


@dataclass
class Links:
    parents: dict[str, list[str]] = field(default_factory=dict)
    children: dict[str, list[str]] = field(default_factory=dict)
    partners: dict[str, list[str]] = field(default_factory=dict)
    sex: dict[str, str | None] = field(default_factory=dict)
    pedigree: dict[tuple[str, str], str] = field(default_factory=dict)  # (child, parent) -> PEDI value

    @classmethod
    def from_tree(cls, tree: "Tree") -> "Links":
        L = cls()
        persons = tree.persons
        for pid, p in persons.items():
            L.sex[pid] = p.sexes[0] if p.sexes else None
        for f in tree.families.values():
            parents = [x for x in f.partners if x in persons]
            kids = [c for c in f.children if c in persons]
            for c in kids:
                lst = L.parents.setdefault(c, [])
                lst.extend(x for x in parents if x not in lst)
                pedi = dict(persons[c].famc).get(f.id)
                if pedi:
                    for x in parents:
                        L.pedigree[(c, x)] = pedi
            for x in parents:
                lst = L.children.setdefault(x, [])
                lst.extend(c for c in kids if c not in lst)
                others = L.partners.setdefault(x, [])
                others.extend(y for y in parents if y != x and y not in others)
        return L

    def ancestors(self, start: str) -> dict[str, int]:
        """All ancestors of ``start`` (including itself at 0) with their closest generation."""
        gen = {start: 0}
        q = deque([start])
        while q:
            x = q.popleft()
            for p in self.parents.get(x, []):
                if p not in gen:
                    gen[p] = gen[x] + 1
                    q.append(p)
        return gen


class Kinship:
    def __init__(self, links: Links, home: str | None):
        self.links = links
        self.home = home if home in links.sex else None
        self.home_configured = home
        self.anc_gen: dict[str, int] = {}
        self.blood: dict[str, tuple[int, int]] = {}
        if self.home:
            self.anc_gen = links.ancestors(self.home)
            self.blood = self._blood_map()

    def _blood_map(self) -> dict[str, tuple[int, int]]:
        """(ga, gb) of the closest common ancestor for every blood relative of home.

        Dijkstra from all of home's ancestors (distance = their generation)
        down through children. Ties prefer the smaller of the two numbers.
        """
        best: dict[str, tuple[int, int]] = {}
        heap = [(g, g, 0, a) for a, g in self.anc_gen.items()]  # (sum, ga, gb, id)
        heapq.heapify(heap)
        while heap:
            total, ga, gb, x = heapq.heappop(heap)
            if x in best:
                continue
            best[x] = (ga, gb)
            for c in self.links.children.get(x, []):
                if c not in best:
                    heapq.heappush(heap, (ga + gb + 1, ga, gb + 1, c))
        return best

    # ------------------------------------------------------------ queries
    def in_scope(self, pid: str, scope: str) -> bool:
        if scope == "direct":
            return pid in self.anc_gen
        if scope == "blood":
            return pid in self.blood
        return True

    def closeness(self, pid: str) -> tuple[int, int, int]:
        """Sort key: direct ancestors by generation, then other blood relatives by distance, then everyone else."""
        if pid in self.blood:
            ga, gb = self.blood[pid]
            if gb == 0:
                return (0, ga, 0)
            return (1, ga + gb, max(ga, gb))
        return (2, 0, 0)

    def label(self, pid: str) -> str | None:
        """Relationship of pid to the home person, or None when there is no link in the file."""
        if not self.home:
            return None
        if pid in self.blood:
            ga, gb = self.blood[pid]
            lab = kin_label(ga, gb, self.links.sex.get(pid))
            return "home person" if lab == "self" else lab
        partners = self.links.partners.get(pid, [])
        if self.home in partners:
            return _word(self.links.sex.get(pid), "husband", "wife", "spouse")
        for x in partners:
            if x in self.blood:
                ga, gb = self.blood[x]
                lab = kin_label(ga, gb, self.links.sex.get(x))
                return f"spouse of {'home person' if lab == 'self' else 'your ' + lab}"
        return None

    def relationship(self, a: str, b: str) -> dict[str, Any]:
        """Detailed blood relationship between any two people."""
        if a == b:
            return {"related_by_blood": True, "label": "same person", "generations_up": [0, 0]}
        anc_a = self.anc_gen if a == self.home else self.links.ancestors(a)
        anc_b = self.links.ancestors(b)
        common = [(anc_a[x] + anc_b[x], max(anc_a[x], anc_b[x]), x) for x in anc_a.keys() & anc_b.keys()]
        if not common:
            return {"related_by_blood": False}
        common.sort()
        best_sum, best_max, _ = common[0]
        closest = [x for s, m, x in common if s == best_sum and m == best_max]
        ga, gb = anc_a[closest[0]], anc_b[closest[0]]
        # A couple is normally two common ancestors at the same level; one means half-relatives.
        half = len(closest) == 1 and ga > 0 and gb > 0
        return {
            "related_by_blood": True,
            "label": kin_label(ga, gb, self.links.sex.get(b), half),
            "generations_up": [ga, gb],
            "closest_common_ancestors": closest,
            "half": half,
        }
