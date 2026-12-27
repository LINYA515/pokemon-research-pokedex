from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def rag_banks(tmp_path_factory):
    """Rebuild both drafts in isolation, without touching local review records."""
    from research.rag.benchmark import COMMIT
    from scripts.build_rag_benchmark import prepare

    directory = tmp_path_factory.mktemp("rag-banks")
    prepare(directory, Path(__file__).resolve().parents[1] / "data/raw" / COMMIT)
    return directory
