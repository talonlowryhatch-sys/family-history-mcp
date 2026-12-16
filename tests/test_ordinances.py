"""Latter-day Saint temple ordinances and FamilySearch IDs.

Fixture data (fictional): Patrick @I1@ has baptism, confirmation (with a
status), initiatory (WAC in 5.5.1, INIL in 7.0, at code POCAT which is not in
the temple list), endowment and sealing to parents; his couple @F1@ has a
sealing to spouse. Living David @I12@ and his couple @F5@ also have ordinances,
which must never be shown or counted.
"""

import pytest

from conftest import SAMPLES, make_service

HOME = "@I12@"


@pytest.fixture(params=list(SAMPLES), ids=lambda v: f"gedcom{v}")
def home(request):
    return make_service(SAMPLES[request.param], home_person=HOME)


def test_get_person_ordinances(svc):
    p = svc.get_person("@I1@")
    assert p["familysearch_id"] == "ABCD-123"
    ords = {o["ordinance"]: o for o in p["ordinances"]}
    assert list(ords) == ["baptism", "confirmation", "initiatory", "endowment", "sealing_to_parents"]
    assert ords["baptism"]["date"]["raw"] == "5 JUN 1930"
    assert ords["baptism"]["temple_code"] == "SLAKE"
    assert ords["baptism"]["temple_name"] == "Salt Lake City, Utah"
    assert ords["confirmation"]["status"] == "COMPLETED"
    assert ords["confirmation"]["status_date"] == "1 JAN 2000"
    assert ords["sealing_to_parents"]["parent_family_id"] == "@F0@"
    assert ords["sealing_to_parents"]["temple_name"] == "Logan, Utah"


def test_unknown_temple_code_is_not_guessed(svc):
    ini = next(o for o in svc.get_person("@I1@")["ordinances"] if o["ordinance"] == "initiatory")
    assert ini["temple_code"] == "POCAT"
    assert ini["temple_name"] is None
    assert "not in the bundled temple list" in ini["temple_note"]


def test_couple_sealing_on_family(svc):
    fam = next(f for f in svc.get_person("@I1@")["spouses_and_children"] if f["family_id"] == "@F1@")
    assert [o["ordinance"] for o in fam["ordinances"]] == ["sealing_to_spouse"]
    assert fam["ordinances"][0]["date"]["raw"] == "9 SEP 1933"


def test_ordinances_do_not_leak_into_events(svc):
    tags = {e["tag"] for e in svc.get_person("@I1@")["events"]}
    assert not tags & {"BAPL", "CONL", "WAC", "INIL", "ENDL", "SLGC"}
    # 12 MAR 1985 is the living couple's sealing date: on_this_day must not list it.
    r = svc.on_this_day(3, 12, scope="all")
    assert all(m.get("family_id") != "@F5@" for m in r["marriages"])


def test_living_person_ordinances_and_fsid_hidden(svc):
    p = svc.get_person("@I12@")
    assert "ordinances" not in p and "familysearch_id" not in p
    r = svc.temple_ordinances(scope="all", ordinance="baptism")
    assert [m["person"]["id"] for m in r["people"]] == ["@I1@"]
    assert r["by_ordinance"]["baptism"]["recorded"] == 1
    # LOGAN appears once for Patrick's sealing to parents; David's LOGAN baptism
    # and the living couple's LOGAN sealing are not counted.
    assert {t["temple_code"]: t["ordinances"] for t in r["by_temple"]}["LOGAN"] == 1


def test_living_couple_sealing_hidden(svc):
    # Patrick's son Michael is visible; David's family F5 is reached via his parents.
    r = svc.temple_ordinances(scope="all", ordinance="sealing_to_spouse")
    ids = [m["person"]["id"] for m in r["people"]]
    assert sorted(ids) == ["@I1@", "@I2@"]  # both partners of F1, nobody from F5


def test_report_counts_and_temple_filter(home):
    r = home.temple_ordinances()  # direct ancestors of David
    assert r["scope"] == "direct"
    assert r["people_in_scope"] == 9  # David himself is hidden
    assert r["by_ordinance"]["endowment"] == {
        "label": "LDS endowment", "recorded": 1, "not_recorded": 8, "earliest_year": 1931, "latest_year": 1931}
    assert r["by_status"] == {"COMPLETED": 1}
    assert r["unnamed_temple_codes"] == 1
    assert "people" not in r  # summary only without a filter
    by_name = home.temple_ordinances(temple="salt lake")
    assert by_name["count"] == 2  # Patrick (own ordinances) and Bridget (couple sealing)
    by_code = home.temple_ordinances(temple="pocat")
    assert [m["person"]["id"] for m in by_code["people"]] == ["@I1@"]
    assert [o["ordinance"] for o in by_code["people"][0]["ordinances"]] == ["initiatory"]


def test_missing_lists_not_recorded_with_caveat(home):
    r = home.temple_ordinances(ordinance="endowment", missing=True)
    ids = [m["person"]["id"] for m in r["people"]]
    assert "@I1@" not in ids and len(ids) == 8
    assert ids[0] == "@I9@"  # closest ancestor first
    assert any("does not show the ordinance was never done" in n for n in r["notes"])


def test_missing_spouse_sealing_skips_people_without_spouse_family(home):
    r = home.temple_ordinances(ordinance="sealing_to_spouse", missing=True)
    st = r["by_ordinance"]["sealing_to_spouse"]
    assert st["recorded"] + st["not_recorded"] + st["no_spouse_family_in_file"] == r["people_in_scope"]
    assert r["count"] == st["not_recorded"]


def test_bad_arguments(svc):
    with pytest.raises(ValueError):
        svc.temple_ordinances(ordinance="christening")
    with pytest.raises(ValueError):
        svc.temple_ordinances(missing=True)
    with pytest.raises(ValueError):
        svc.temple_ordinances(ordinance="endowment", missing=True, temple="SLAKE")


def test_dated_ordinance_proves_birth_before_cutoff(tmp_path):
    """@I22@ is hidden only for lack of dates. An 1890 endowment shows birth before 1916."""
    for version, path in SAMPLES.items():
        text = path.read_text(encoding="utf-8")
        start = text.index("0 @I22@ INDI\n")
        end = text.index("\n0 ", start) + 1
        rec = text[start:end] + "1 ENDL\n2 DATE 1 MAY 1890\n2 TEMP SLAKE\n"
        f = tmp_path / f"v{version}.ged"
        f.write_text(text[:start] + rec + text[end:], encoding="utf-8")
        s = make_service(f)
        assert not s.tree.persons["@I22@"].possibly_living, version
        assert s.get_person("@I22@")["ordinances"][0]["date"]["raw"] == "1 MAY 1890"
