from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def en_report() -> Path:
    return EXAMPLES / "search_terms_en.csv"


@pytest.fixture
def zh_report() -> Path:
    return EXAMPLES / "search_terms_zh_hant.csv"
