"""Web app API, run against the fictional sample in both GEDCOM versions."""

import pytest
from starlette.testclient import TestClient

from conftest import SAMPLES, make_service
from family_history_mcp.web.app import create_app
from family_history_mcp.web.geo import gazetteer


@pytest.fixture(params=list(SAMPLES), ids=lambda v: f"gedcom{v}")
def client(request):
    return TestClient(create_app(make_service(SAMPLES[request.param], home_person="@I9@")))


def test_index_and_static(client):
    r = client.get("/")
    assert r.status_code == 200 and "Family History" in r.text
    assert client.get("/static/app.js").status_code == 200
    w = client.get("/static/world.json").json()
    assert len(w["units"]) > 150 and len(w["states"]) == 51


def test_foreign_host_rejected(client):
    assert client.get("/api/overview", headers={"host": "evil.example"}).status_code == 400


def test_overview(client):
    d = client.get("/api/overview?month=3&day=12").json()
    assert d["home"]["id"] == "@I9@"
    assert d["counts"]["people_in_file"] == 23
    assert d["counts"]["direct_ancestors"] == 7  # home person not counted
    assert d["counts"]["deepest_generation"] == 4
    assert [b["person"]["id"] for b in d["on_this_day"]["births"]] == ["@I1@"]
    assert d["ordinances"]["endowment"]["recorded"] == 1


def test_pedigree_positions(client):
    n = client.get("/api/pedigree/@I9@?generations=3").json()["nodes"]
    assert n["1"]["id"] == "@I9@" and n["2"]["id"] == "@I5@" and n["3"]["id"] == "@I8@"
    assert n["8"]["id"] == "@I1@"
    assert all(int(k) < 16 for k in n)


def test_pedigree_hides_living(client):
    n = client.get("/api/pedigree/@I15@?generations=2").json()["nodes"]
    assert n["1"]["possibly_living"] is True and "birth" not in n["1"]
    assert n["2"]["possibly_living"] is True  # David


def test_person_and_errors(client):
    assert client.get("/api/person/I1").json()["familysearch_id"] == "ABCD-123"
    assert client.get("/api/person/@I12@").json()["possibly_living"] is True
    assert client.get("/api/person/@NOPE@").status_code == 404
    assert client.get("/api/pedigree/@I9@?generations=abc").status_code == 400
    assert client.get("/api/search").status_code == 400


def test_origins_matches_places(client):
    o = client.get("/api/origins").json()
    areas = {a["name"]: a for a in o["areas"]}
    assert areas["Ireland"]["count"] == 3
    assert areas["Ireland"]["generations"] == {"2": 1, "3": 2}  # Michael; Patrick and Bridget
    assert areas["Massachusetts"]["kind"] == "us_state"
    assert areas["Massachusetts"]["spellings"] == {"Massachusetts, USA": 2}
    assert o["matched"] == o["with_birthplace"] == 6  # the home person is not an ancestor
    ppl = client.get("/api/origins/people?area=IRL&gmin=3&gmax=3").json()
    assert {p["person"]["id"] for p in ppl["people"]} == {"@I1@", "@I2@"}


def test_ordinance_and_quality_endpoints(client):
    r = client.get("/api/ordinances?ordinance=endowment&missing=1").json()
    assert r["count"] == 7  # 8 ancestors + home person, minus Patrick who has one
    assert client.get("/api/quality?scope=all").json()["summary"]["people_checked"] == 18
    assert client.get("/api/search?q=brennan").json()["count"] >= 5


GEO = gazetteer({"Prussia": "Germany", "Bad Alias": "Atlantis"})


@pytest.mark.parametrize("place,expect,reason", [
    (["Cork", "Ireland"], "Ireland", "country name"),
    (["Hanover", "Deutschland"], "Germany", "country name"),          # Natural Earth's German name
    (["Leeds", "Yorkshire", "England"], "England", "country name"),
    (["Glasgow", "United Kingdom"], "United Kingdom", "country name"),
    (["Provo", "Utah", "United States"], "Utah", "US state"),
    (["Salt Lake City", "Utah"], "Utah", "US state name with no country after it"),
    (["Berlin", "Prussia"], "Germany", "your alias"),
    (["Boston", "British Colonial America"], None, "not a current country name on the map"),
    (["Atlanta", "Georgia"], None, None),                             # country and US state share the name
    (["X", "Bad Alias"], None, None),
])
def test_place_matching_never_guesses(place, expect, reason):
    m = GEO.match(place)
    assert (m.area.name if m.area else None) == expect
    if reason:
        assert m.reason == reason
