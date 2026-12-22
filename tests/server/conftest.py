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


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def server(tmp_path, clock):
    cfg = ServerConfig(root=tmp_path / "server", bundles_dir=tmp_path / "bundles")
    app = create_app(cfg, clock)
    client = TestClient(app, base_url="http://testserver")
    code = client.post("/server/v1/pairing/start").json()["code"]
    token = client.post("/server/v1/pair", json={"code": code, "client_name": "t"}).json()["token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return client
