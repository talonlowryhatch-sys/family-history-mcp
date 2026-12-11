"""Possibly-living people must never leak names, dates or places."""
import json

from conftest import SAMPLES, make_service

LIVING = {"@I10@", "@I12@", "@I14@", "@I15@", "@I22@"}
LIVING_NAMES = ["Helen", "David", "Susan", "Emily", "Orphan"]


def test_living_set(svc):
    living = {p.id for p in svc.tree.persons.values() if p.possibly_living}
    assert living == LIVING


def test_death_flag_without_date_still_masked(svc):
    # Helen: born 1925, "DEAT Y" with no date. Brief: "no death date" -> treat as living.
    assert svc.tree.persons["@I10@"].possibly_living


def test_undated_ancestor_visible_when_child_proves_age(svc):
    # Seamus has no dates, but his son was born 1820, so he was born before the cutoff.
    assert not svc.tree.persons["@I23@"].possibly_living


def test_get_person_masked(svc):
    r = svc.get_person("@I12@")
    assert r["possibly_living"] is True
    blob = json.dumps(r)
    assert "David" not in blob and "1960" not in blob and "Cleveland" not in blob


def test_search_never_returns_living(svc):
    for name in LIVING_NAMES:
        assert svc.find_person(name)["count"] == 0


def test_relationships_show_masked_stub(svc):
    r = svc.get_person("@I9@")
    kids = r["spouses_and_children"][0]["children"]
    assert kids == [{"id": "@I12@", "name": "Living person (details hidden)", "possibly_living": True}]


def test_marriage_with_living_partner_hidden(svc):
    # F5 (David + Susan) married 12 MAR 1985; Susan born 12 MAR 1962.
    r = svc.on_this_day(3, 12)
    blob = json.dumps(r)
    assert "1985" not in blob and "1962" not in blob
    names = {x["person"]["name"] for x in svc.people_by_place("Cleveland")["results"]}
    assert names == {"Joseph Brennan", "Ruth Miller"}


def test_ancestor_walk_through_living_root(svc):
    r = svc.get_ancestors("@I15@", 2)
    assert r["root"]["possibly_living"] is True
    assert r["ancestors"][0]["people"][0]["name"] == "Living person (details hidden)"


def test_whole_outputs_have_no_living_details(svc):
    blobs = [
        svc.data_quality_report(), svc.on_this_day(3, 12), svc.people_by_place("Ohio"),
        svc.migration_timeline("@I12@", 5), svc.get_descendants("@I1@", 6),
    ]
    text = json.dumps(blobs)
    for name in LIVING_NAMES:
        assert name not in text


def test_exclude_mode():
    s = make_service(SAMPLES["7.0"], living_mode="exclude")
    assert "@I12@" not in s.tree.persons
    kids = s.get_person("@I9@")["spouses_and_children"][0]["children"]
    assert kids == []
    assert s.data_quality_report()["summary"]["possibly_living_hidden"] == 5


def test_living_years_configurable():
    s = make_service(SAMPLES["5.5.1"], living_years=50)
    assert not s.tree.persons["@I10@"].possibly_living  # born 1925, > 50 years ago
    assert s.tree.persons["@I15@"].possibly_living      # born 1990
