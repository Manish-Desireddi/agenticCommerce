import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ingest_real_catalog_10k.py"


@pytest.fixture(scope="module")
def ingest():
    spec = importlib.util.spec_from_file_location("ingest_real_catalog_10k", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def catalog(ingest):
    return ingest.build_unique_catalog()


def test_generated_catalog_passes_validation(ingest, catalog):
    ingest.validate_catalog(catalog)


def test_wearable_titles_have_no_generic_spec_tail(ingest, catalog):
    offenders = [p["title"] for p in catalog if ingest._SPEC_IN_TITLE.search(p["title"])]
    assert offenders == []


def test_validation_rejects_spec_suffix(ingest, catalog):
    bad = {"category": "Wearables", "title": "Neckband - Red (1.96-inch AMOLED 60Hz 600 Nits)"}
    with pytest.raises(ValueError, match="generic spec suffix"):
        ingest.validate_catalog(catalog + [bad])


def test_validation_rejects_collapsed_catalog(ingest, catalog):
    with pytest.raises(ValueError, match="requires"):
        ingest.validate_catalog(catalog[:100])
