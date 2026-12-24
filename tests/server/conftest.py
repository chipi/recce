import hashlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "server"))

from recon.server import ServerConfig, create_app


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def data_dir_under_tmp(tmp_path, monkeypatch) -> None:
    """No test here needs a dataset, and an agent built without a cache must not work in the
    real one."""
    monkeypatch.setenv("RECCE_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def server(tmp_path, clock):
    cfg = ServerConfig(root=tmp_path / "server", bundles_dir=tmp_path / "bundles")
    app = create_app(cfg, clock)
    client = TestClient(app, base_url="http://testserver")
    bearer = "a-token-from-before-roles"
    app.state.coordinator.add_token(hashlib.sha256(bearer.encode()).hexdigest(), "t")
    client.headers["Authorization"] = f"Bearer {bearer}"
    return client
