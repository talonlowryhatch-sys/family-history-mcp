from pathlib import Path

import pytest

from family_history_mcp.config import Config
from family_history_mcp.service import FamilyHistory

DATA = Path(__file__).parent / "data"
SAMPLES = {"5.5.1": DATA / "sample_551.ged", "7.0": DATA / "sample_7.ged"}
# Fixed "today" so the 110-year living rule gives the same answer every year.
REFERENCE_YEAR = 2026


def make_service(path, **kw) -> FamilyHistory:
    return FamilyHistory(Config(gedcom_path=Path(path), reference_year=REFERENCE_YEAR, **kw))


@pytest.fixture(params=list(SAMPLES), ids=lambda v: f"gedcom{v}")
def svc(request) -> FamilyHistory:
    """Every tool test runs against both the GEDCOM 5.5.1 and GEDCOM 7 sample."""
    return make_service(SAMPLES[request.param])


@pytest.fixture
def svc551() -> FamilyHistory:
    return make_service(SAMPLES["5.5.1"])
