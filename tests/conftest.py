from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path):
    settings = Settings(fake_camera=True, data_dir=tmp_path / "data", max_fps=15)
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def auth_client(tmp_path):
    settings = Settings(fake_camera=True, data_dir=tmp_path / "data", token="s3cret")
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client
