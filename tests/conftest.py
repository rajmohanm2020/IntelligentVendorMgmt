from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ivm.api import create_app
from ivm.config import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


@pytest.fixture
def client():
    if not _env("COSMOS_ENDPOINT") or not _env("COSMOS_KEY"):
        pytest.skip("Set COSMOS_ENDPOINT and COSMOS_KEY in .env for integration tests.")
    if not _env("BLOB_CONNECTION"):
        pytest.skip("Set BLOB_CONNECTION in .env for integration tests.")

    from tests.test_platform import make_settings

    app = create_app(make_settings())
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.state.repo.delete_database()
        app.state.blobs.delete_container()