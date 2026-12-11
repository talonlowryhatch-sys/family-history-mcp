import pytest

from family_history_mcp.dates import parse_date


@pytest.mark.parametrize("raw,kind,bounds", [
    ("12 MAR 1850", "exact", (1850, 1850)),
    ("MAR 1850", "exact", (1850, 1850)),
    ("1850", "exact", (1850, 1850)),
    ("abt 1850", "approximate", (1850, 1850)),
    ("ABT. 1850", "approximate", (1850, 1850)),
    ("CAL 1850", "approximate", (1850, 1850)),
    ("BEF 1850", "before", (None, 1850)),
    ("AFT 1850", "after", (1850, None)),
    ("BET 1760 AND 1765", "between", (1760, 1765)),
    ("FROM 1900 TO 1910", "period", (1900, 1910)),
    ("FROM 1900", "period", (1900, None)),
    ("TO 1910", "period", (None, 1910)),
    ("INT 1850 (about the time of the famine)", "interpreted", (1850, 1850)),
    ("11 FEB 1750/51", "exact", (1750, 1751)),
    ("@#DJULIAN@ 3 FEB 1700", "exact", (1700, 1700)),
    ("JULIAN 3 FEB 1700", "exact", (1700, 1700)),
    ("44 BC", "exact", (-44, -44)),
])
def test_valid_dates(raw, kind, bounds):
    d = parse_date(raw)
    assert d.kind == kind
    assert d.raw == raw
    assert d.year_bounds(widen_approx=False) == bounds


def test_approximate_is_widened_for_comparisons():
    assert parse_date("ABT 1850").year_bounds(widen_approx=True) == (1845, 1855)


@pytest.mark.parametrize("raw", ["March 3, 1890", "1890-03-03", "31 FEB 1900", "BET 1900", "sometime"])
def test_nonstandard_dates_are_not_guessed(raw):
    d = parse_date(raw)
    assert d.kind == "unparsed"
    assert d.year_bounds() == (None, None)
    assert d.problem


def test_phrases():
    assert parse_date("(in the spring)").kind == "phrase"
    d = parse_date("", phrase="sometime early 1760s")
    assert d.kind == "phrase" and d.phrase == "sometime early 1760s"


def test_non_gregorian_years_are_not_compared():
    d = parse_date("HEBREW 1 TSH 5600")
    assert d.start.calendar == "HEBREW" and d.start.month == 1
    assert d.year_bounds() == (None, None)


def test_day_precision():
    assert parse_date("12 MAR 1850").is_day_precise
    assert not parse_date("MAR 1850").is_day_precise
    assert not parse_date("BET 1 MAR 1850 AND 5 MAR 1850").is_day_precise
