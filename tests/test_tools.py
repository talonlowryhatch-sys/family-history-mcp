"""Tool behaviour. The `svc` fixture runs each test on both GEDCOM 5.5.1 and 7."""
import pytest

from family_history_mcp.service import NotFound


def ids(results):
    return [r["id"] for r in results]


def test_find_person_by_name(svc):
    r = svc.find_person("brennan")
    assert set(ids(r["results"])) == {"@I23@", "@I1@", "@I3@", "@I5@", "@I6@", "@I7@", "@I9@"}
    assert svc.find_person("MICH bren")["results"][0]["id"] == "@I3@"


def test_find_person_accents_and_apostrophes(svc):
    assert ids(svc.find_person("o neil")["results"]) == ["@I4@"]


def test_find_person_birth_range(svc):
    r = svc.find_person("mary", 1876, 1878)
    assert ids(r["results"]) == ["@I6@"]
    r = svc.find_person("brennan", 1800, 1830)
    assert ids(r["results"]) == ["@I1@"]
    # Seamus has no birth date: reported separately, not silently dropped or included.
    assert ids(r["birth_year_unknown"]) == ["@I23@"]


def test_find_person_approximate_overlap(svc):
    r = svc.find_person("walsh", 1828, 1830)  # Bridget: ABT 1825
    assert ids(r["results"]) == ["@I2@"]
    assert "approximate" in r["results"][0]["note"]


def test_get_person(svc):
    r = svc.get_person("I3")  # @ signs optional
    assert r["names"][0]["full"] == "Michael Brennan"
    assert r["sex"] == "M"
    assert [e["tag"] for e in r["events"]] == ["BIRT", "RESI", "IMMI", "DEAT"]
    birth = r["events"][0]
    assert birth["date"]["raw"] == "3 JUN 1848"
    assert birth["place"] == "Cork, County Cork, Ireland"
    assert birth["sources"] == [{"id": "@S1@", "title": "Parish register of St. Finbarr, Cork",
                                 "page": "Baptisms 1848, folio 12"}]
    assert r["parents"][0]["father"][0]["id"] == "@I1@"
    assert r["parents"][0]["mother"][0]["id"] == "@I2@"
    fam = r["spouses_and_children"][0]
    assert fam["spouse"][0]["id"] == "@I4@"
    assert ids(fam["children"]) == ["@I5@", "@I6@", "@I7@"]
    assert fam["events"][0]["date"]["raw"] == "20 SEP 1872"
    assert r["flags"] == []


def test_get_person_missing_values_are_null_not_invented(svc):
    r = svc.get_person("@I23@")
    assert r["events"] == []
    assert any(f["check"] == "missing_birth_date" for f in r["flags"])
    r = svc.get_person("@I11@")
    assert r["events"][0]["place"] is None


def test_get_person_unknown(svc):
    with pytest.raises(NotFound):
        svc.get_person("@I999@")


def test_ancestors(svc):
    r = svc.get_ancestors("@I9@", 10)
    gens = [ids(g["people"]) for g in r["ancestors"]]
    assert gens == [["@I5@", "@I8@"], ["@I3@", "@I4@"], ["@I1@", "@I2@"], ["@I23@"]]
    assert r["generations_found"] == 4
    assert svc.get_ancestors("@I9@", 1)["total"] == 2


def test_descendants(svc):
    r = svc.get_descendants("@I1@", 2)
    assert [ids(g["people"]) for g in r["descendants"]] == [["@I3@"], ["@I5@", "@I6@", "@I7@"]]


def test_on_this_day(svc):
    r = svc.on_this_day(3, 12)
    assert [x["person"]["id"] for x in r["births"]] == ["@I1@"]
    assert [x["person"]["id"] for x in r["deaths"]] == ["@I3@"]
    assert [x["family_id"] for x in r["marriages"]] == ["@F1@", "@F4@"]


def test_on_this_day_julian_flagged(svc):
    r = svc.on_this_day(2, 3)
    assert r["births"][0]["person"]["id"] == "@I16@"
    assert "Julian" in r["births"][0]["date_note"]


def test_on_this_day_ignores_year_only(svc):
    assert svc.on_this_day(1, 1)["births"] == []


def test_people_by_place(svc):
    r = svc.people_by_place("krakow")  # accent-insensitive
    assert ids([x["person"] for x in r["results"]]) == ["@I8@"]
    r = svc.people_by_place("liverpool")
    found = {x["person"]["id"]: [e["event"] for e in x["events"]] for x in r["results"]}
    assert found == {"@I1@": ["Death"], "@I3@": ["Residence"]}


def test_migration_timeline(svc):
    r = svc.migration_timeline("@I3@", 1)
    me = r["by_person"][0]
    assert me["person"]["id"] == "@I3@"
    assert [(m["from"].split(",")[0], m["to"].split(",")[0]) for m in me["moves"]] == [
        ("Cork", "Liverpool"), ("Liverpool", "Boston"), ("Boston", "Columbus")]
    years = [x["date"] for x in r["timeline"]]
    assert years[0] == "12 MAR 1820" and years[-1] == "12 MAR 1910"


def test_migration_across_generations(svc):
    r = svc.migration_timeline("@I9@", 3)
    pairs = {(x["parent"]["id"], x["child"]["id"]): x["same_place_text"]
             for x in r["birthplace_changes_between_generations"]}
    assert pairs[("@I3@", "@I5@")] is False   # Cork -> Boston
    assert pairs[("@I8@", "@I9@")] is False   # Krakow -> Columbus
    assert pairs[("@I1@", "@I3@")] is True    # Cork -> Cork


def test_data_quality_report(svc):
    r = svc.data_quality_report()
    got = {(i["person"]["id"], i["check"]) for sev in ("impossible", "implausible", "conflict", "missing", "format")
           for i in r[sev]}
    expected = {
        ("@I13@", "death_before_birth"),
        ("@I19@", "child_born_after_parent_death"),
        ("@I16@", "age_over_max"),
        ("@I21@", "parent_too_young"),
        ("@I19@", "multiple_birt_dates"),
        ("@I23@", "missing_birth_date"),
        ("@I17@", "missing_sex"),
    }
    assert expected <= got
    # Agnes has conflicting births (1850, 1862). With 1862 she is 53 at her son's
    # birth, under the threshold, so "too old" must NOT be reported as fact.
    assert ("@I19@", "parent_too_old") not in got
    dups = {g["name"]: g["birth_dates_compatible"] for g in r["duplicate_names"]}
    assert dups == {"Walter Pike": True, "Mary Brennan": False}
    assert r["structural_issues"][0]["pointer"] == "@F99@"
    assert r["summary"]["possibly_living_hidden"] == 5
    assert r["summary"]["hidden_only_because_no_dates"] == 1


def test_nonstandard_date_flagged_551(svc551):
    r = svc551.data_quality_report()
    fmt = [(i["person"]["id"], i["check"]) for i in r["format"]]
    assert fmt == [("@I17@", "nonstandard_date")]
    # And the raw text is returned untouched rather than reinterpreted.
    events = svc551.get_person("@I17@")["events"]
    birth = next(e for e in events if e["tag"] == "BIRT")
    assert birth["date"]["raw"] == "March 3, 1890" and birth["date"]["kind"] == "unparsed"
    # Undatable events sort last because their order cannot be known.
    assert events[-1]["tag"] == "BIRT"


def test_file_reload_on_change(tmp_path):
    from conftest import make_service
    p = tmp_path / "t.ged"
    p.write_text("0 HEAD\n1 GEDC\n2 VERS 7.0\n0 @I1@ INDI\n1 NAME Ann /Old/\n1 DEAT\n2 DATE 1900\n0 TRLR\n")
    s = make_service(p)
    assert s.find_person("ann")["count"] == 1
    import os, time
    p.write_text("0 HEAD\n1 GEDC\n2 VERS 7.0\n0 @I1@ INDI\n1 NAME Bea /New/\n1 DEAT\n2 DATE 1900\n0 TRLR\n")
    os.utime(p, (time.time() + 5, time.time() + 5))
    assert s.find_person("bea")["count"] == 1
