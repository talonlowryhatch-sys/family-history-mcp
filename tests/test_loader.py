import codecs

import pytest

from family_history_mcp.loader import load_gedcom
from family_history_mcp.tree import Tree
from family_history_mcp.config import Config

from conftest import SAMPLES


def rec(result, xref):
    return next(r for r in result.records if r.xref == xref)


def test_version_and_parser_selection():
    r5 = load_gedcom(SAMPLES["5.5.1"])
    r7 = load_gedcom(SAMPLES["7.0"])
    assert r5.version == "5.5.1" and "5.x" in r5.parser
    assert r7.version == "7.0" and r7.parser.startswith("gedcom7")
    assert r5.encoding == r7.encoding == "utf-8"


@pytest.mark.parametrize("version", list(SAMPLES))
def test_utf8_text_preserved(version):
    r = load_gedcom(SAMPLES[version])
    assert rec(r, "@I8@").first("BIRT").text("PLAC") == "Kraków, Poland"


def test_551_conc_and_cont_joined():
    r = load_gedcom(SAMPLES["5.5.1"])
    note = rec(r, "@I2@").first("NOTE").value
    assert note == "Bridget emigrated with her son after Patrick's death.\nSecond line of the note."


@pytest.mark.parametrize("version", list(SAMPLES))
def test_at_sign_escaping(version):
    r = load_gedcom(SAMPLES[version])
    notes = [n.value for n in rec(r, "@I3@").all("NOTE") if n.value]
    assert "Contact: m.brennan@example.com" in notes


def test_shared_note_resolved_in_both_versions():
    for path in SAMPLES.values():
        t = Tree(load_gedcom(path), Config(gedcom_path=path, reference_year=2026))
        assert "Michael worked on the Liverpool docks before sailing to Boston." in t.persons["@I3@"].notes


def test_void_pointer_ignored():
    r = load_gedcom(SAMPLES["7.0"])
    t = Tree(r, Config(gedcom_path=SAMPLES["7.0"], reference_year=2026))
    assert t.persons["@I22@"].famc == []


def test_ansel_encoded_551(tmp_path):
    # ANSEL puts combining diacritics before the base letter: 0xE2 = acute accent.
    data = b"0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR ANSEL\n0 @I1@ INDI\n1 NAME Jos\xe2e /Garc\xe2ia/\n0 TRLR\n"
    p = tmp_path / "ansel.ged"
    p.write_bytes(data)
    r = load_gedcom(p)
    import unicodedata
    assert unicodedata.normalize("NFC", rec(r, "@I1@").first("NAME").value) == "José /García/"


def test_bom_utf8(tmp_path):
    p = tmp_path / "bom.ged"
    p.write_bytes(codecs.BOM_UTF8 + "0 HEAD\n1 GEDC\n2 VERS 7.0\n0 @I1@ INDI\n1 NAME Zoë /Ö/\n0 TRLR\n".encode())
    r = load_gedcom(p)
    assert rec(r, "@I1@").first("NAME").value == "Zoë /Ö/"


def test_551_without_char_read_as_utf8(tmp_path):
    p = tmp_path / "nochar.ged"
    p.write_bytes("0 HEAD\n1 GEDC\n2 VERS 5.5.1\n0 @I1@ INDI\n1 NAME Zoë /X/\n0 TRLR\n".encode())
    r = load_gedcom(p)
    assert r.encoding == "utf-8"
    assert rec(r, "@I1@").first("NAME").value == "Zoë /X/"
    assert any("no CHAR" in w for w in r.warnings)


def test_noncompliant_gedcom7_falls_back_with_warning(tmp_path):
    p = tmp_path / "bad7.ged"
    # Level jump from 1 to 3 is not legal; gedcom7 rejects the file.
    p.write_text("0 HEAD\n1 GEDC\n2 VERS 7.0\n0 @I1@ INDI\n1 NAME A /B/\n1 BIRT\n3 DATE 1850\n0 TRLR\n")
    r = load_gedcom(p)
    assert r.parser.startswith("lenient")
    assert any("not strictly compliant" in w for w in r.warnings)
    assert rec(r, "@I1@").first("NAME").value == "A /B/"


def test_conc_in_gedcom7_is_joined_not_dropped(tmp_path):
    p = tmp_path / "conc7.ged"
    p.write_text("0 HEAD\n1 GEDC\n2 VERS 7.0\n0 @I1@ INDI\n1 NOTE abc\n2 CONC def\n0 TRLR\n")
    r = load_gedcom(p)
    assert rec(r, "@I1@").first("NOTE").value == "abcdef"
    assert any("CONC" in w for w in r.warnings)


def test_bad_lines_reported(tmp_path):
    p = tmp_path / "junk.ged"
    p.write_text("0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\nthis is not gedcom\n0 TRLR\n")
    r = load_gedcom(p)
    assert any("not valid GEDCOM syntax" in w for w in r.warnings)
