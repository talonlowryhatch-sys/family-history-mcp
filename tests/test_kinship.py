"""Home person, relationship labels, scopes, closeness ordering, caps and ancestor origins.

Home person in these tests is David (@I12@), who is possibly living (born 1960),
so this also checks that relationships work through hidden people.
"""
import json

import pytest

from family_history_mcp.relations import kin_label
from family_history_mcp.service import NotFound

from conftest import SAMPLES, make_service

HOME = "@I12@"


@pytest.fixture(params=list(SAMPLES), ids=lambda v: f"gedcom{v}")
def home(request):
    return make_service(SAMPLES[request.param], home_person=HOME)


@pytest.mark.parametrize("ga,gb,sex,expected", [
    (1, 0, "M", "father"), (1, 0, "F", "mother"), (1, 0, None, "parent"),
    (2, 0, "M", "grandfather"), (3, 0, "F", "great-grandmother"),
    (4, 0, "M", "2nd great-grandfather"),
    (12, 0, "M", "10th great-grandfather"),       # RootsMagic: "Tenth great-grandfather"
    (13, 0, "M", "11th great-grandfather"), (23, 0, "M", "21st great-grandfather"),
    (0, 1, "F", "daughter"), (0, 3, "M", "great-grandson"),
    (1, 1, "F", "sister"), (2, 1, "M", "uncle"), (3, 1, "F", "grandaunt"),
    (5, 1, "F", "2nd great-grandaunt"),            # RootsMagic: "Second great-grandaunt"
    (1, 2, "M", "nephew"), (1, 3, "F", "grandniece"), (1, 4, "M", "great-grandnephew"),
    (2, 2, None, "1st cousin"), (3, 3, None, "2nd cousin"),
    (2, 3, None, "1st cousin once removed"), (4, 2, None, "1st cousin twice removed"),
    (6, 3, None, "2nd cousin 3 times removed"),
])
def test_labels(ga, gb, sex, expected):
    assert kin_label(ga, gb, sex) == expected


def test_half_sibling_label():
    assert kin_label(1, 1, "M", half=True) == "half-brother"


def test_labels_through_living_people(home):
    rel = {pid: home.ref(pid).get("relationship") for pid in
           ["@I9@", "@I11@", "@I5@", "@I3@", "@I1@", "@I23@", "@I10@", "@I6@", "@I15@", "@I14@"]}
    assert rel == {
        "@I9@": "father", "@I11@": "mother", "@I5@": "grandfather", "@I3@": "great-grandfather",
        "@I1@": "2nd great-grandfather", "@I23@": "3rd great-grandfather", "@I10@": "aunt",
        "@I6@": "grandaunt", "@I15@": "daughter", "@I14@": "wife",
    }
    assert "relationship" not in home.ref("@I13@")  # unconnected


def test_get_person_defaults_to_home_and_stays_masked(home):
    r = home.get_person()
    assert r["id"] == HOME and r["possibly_living"] and "David" not in json.dumps(r)
    assert home.get_person("@I3@")["relationship_to_home"] == "great-grandfather"


def test_relationship_tool(home):
    r = home.relationship("@I3@")  # vs home
    assert r["relationship"] == "great-grandfather" and r["related_by_blood"]
    r = home.relationship("@I9@", "@I10@")
    assert r["relationship"] == "sister"
    assert {x["id"] for x in r["closest_common_ancestors"]} == {"@I5@", "@I8@"}
    assert "half_note" not in r
    r = home.relationship("@I4@", "@I8@")  # Catherine and her son's wife
    assert r["related_by_blood"] is False and r["relationship"] == "spouse of the son"
    r = home.relationship("@I12@", "@I13@")
    assert r["relationship"] is None


def test_half_sibling_detected(tmp_path):
    p = tmp_path / "half.ged"
    p.write_text(
        "0 HEAD\n1 GEDC\n2 VERS 7.0\n"
        "0 @A@ INDI\n1 NAME Dad /X/\n1 SEX M\n1 DEAT\n2 DATE 1900\n"
        "0 @M1@ INDI\n1 NAME Mom /One/\n1 SEX F\n1 DEAT\n2 DATE 1900\n"
        "0 @M2@ INDI\n1 NAME Mom /Two/\n1 SEX F\n1 DEAT\n2 DATE 1900\n"
        "0 @K1@ INDI\n1 NAME Kid /One/\n1 SEX M\n1 DEAT\n2 DATE 1950\n"
        "0 @K2@ INDI\n1 NAME Kid /Two/\n1 SEX M\n1 DEAT\n2 DATE 1950\n"
        "0 @F1@ FAM\n1 HUSB @A@\n1 WIFE @M1@\n1 CHIL @K1@\n"
        "0 @F2@ FAM\n1 HUSB @A@\n1 WIFE @M2@\n1 CHIL @K2@\n0 TRLR\n")
    r = make_service(p).relationship("@K1@", "@K2@")
    assert r["relationship"] == "half-brother" and "half_note" in r


def test_default_scope_is_direct(home):
    r = home.people_by_place("boston")
    assert r["scope"] == "direct"
    assert {x["person"]["id"] for x in r["results"]} == {"@I2@", "@I3@", "@I4@", "@I5@"}
    r = home.people_by_place("boston", scope="blood")
    assert {"@I6@", "@I7@"} <= {x["person"]["id"] for x in r["results"]}


def test_direct_ancestors_sorted_first(home):
    r = home.find_person("brennan")
    order = [x["id"] for x in r["results"]]
    assert order[:5] == ["@I9@", "@I5@", "@I3@", "@I1@", "@I23@"]  # by generation
    assert order[5:] == ["@I6@", "@I7@"]                            # grandaunts after the direct line


def test_on_this_day_scope(home):
    r = home.on_this_day(2, 3)  # Methuselah is not related
    assert r["births"] == []
    assert home.on_this_day(2, 3, scope="all")["births"][0]["person"]["id"] == "@I16@"
    r = home.on_this_day(3, 12)
    assert [x["person"]["relationship"] for x in r["births"]] == ["2nd great-grandfather"]


def test_quality_report_scoped(home):
    r = home.data_quality_report()
    assert r["summary"]["people_checked"] == 9
    got = {(i["person"]["id"], i["check"]) for s in ("impossible", "implausible", "conflict", "missing", "format")
           for i in r[s]}
    assert got == {("@I23@", "missing_birth_date")}
    assert r["duplicate_names"] == []
    assert home.data_quality_report(scope="all")["summary"]["people_checked"] == 18


def test_caps_report_omitted(home):
    r = home.get_descendants("@I23@", 10, limit=3)
    shown = sum(len(g["people"]) for g in r["descendants"])
    assert shown == 3 and r["total"] > 3 and r["omitted"] == r["total"] - 3
    r = home.find_person("brennan", limit=2)
    assert len(r["results"]) == 2 and r["omitted"] == 5


def test_ancestors_default_root_walks_through_living(home):
    r = home.get_ancestors(generations=2)
    assert r["root"]["possibly_living"]
    gen1 = {x["id"]: x["relationship"] for x in r["ancestors"][0]["people"]}
    assert gen1 == {"@I9@": "father", "@I11@": "mother"}


def test_ancestor_origins(home):
    r = home.ancestor_origins()
    countries = {c["place"]: c["count"] for c in r["by_country"]}
    assert countries == {"Ireland": 3, "USA": 3, "Poland": 1}
    assert r["without_birthplace"] == 2  # Ruth (no place) and Seamus (no birth)
    assert r["ancestors_found"] == 9
    ire = next(c for c in r["by_country"] if c["place"] == "Ireland")
    assert ire["earliest_birth_year"] == 1820 and ire["latest_birth_year"] == 1848
    assert len(r["map_points"]) == 1
    pt = r["map_points"][0]
    assert pt["person"]["id"] == "@I1@" and pt["lat"] == 51.8985 and pt["long"] == -8.4756
    assert r["places_without_coordinates_total"] > 0


def test_origins_generation_limit(home):
    r = home.ancestor_origins(generations=2)
    assert r["ancestors_found"] == 4


def test_exclude_mode_keeps_relationships():
    s = make_service(SAMPLES["7.0"], home_person=HOME, living_mode="exclude")
    r = s.get_ancestors(generations=1)
    assert {x["id"]: x["relationship"] for x in r["ancestors"][0]["people"]} == {"@I9@": "father", "@I11@": "mother"}
    assert s.ref("@I3@")["relationship"] == "great-grandfather"
    d = s.get_descendants("@I9@", 2)
    assert d["total"] == 0  # David and Emily are excluded, never listed
    with pytest.raises(NotFound):
        s.relationship(HOME)


def test_no_home_falls_back_to_all():
    s = make_service(SAMPLES["5.5.1"])
    r = s.people_by_place("boston", scope="direct")
    assert r["scope"] == "all" and r["scope_notes"]
    assert "home_person_warning" in r
    with pytest.raises(ValueError):
        s.get_ancestors()


def test_unknown_home_warned():
    s = make_service(SAMPLES["5.5.1"], home_person="@I999@")
    assert "not in the file" in s.find_person("brennan")["home_person_warning"]


def test_deep_pedigree_reaches_40_generations(tmp_path):
    # A single line 30 generations deep: every ancestor must be reachable.
    lines = ["0 HEAD", "1 GEDC", "2 VERS 7.0"]
    for i in range(31):
        lines += [f"0 @I{i}@ INDI", f"1 NAME P{i} /Line/", "1 SEX M", "1 DEAT", f"2 DATE {1900 - 30 * i}"]
    for i in range(30):
        lines += [f"0 @F{i}@ FAM", f"1 HUSB @I{i+1}@", f"1 CHIL @I{i}@"]
    lines.append("0 TRLR")
    p = tmp_path / "deep.ged"
    p.write_text("\n".join(lines) + "\n")
    s = make_service(p, home_person="@I0@")
    assert s.get_ancestors(generations=40)["generations_found"] == 30
    assert s.ancestor_origins()["ancestors_found"] == 30
    assert s.ref("@I26@")["relationship"] == "24th great-grandfather"
