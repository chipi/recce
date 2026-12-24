"""Server settings, resolved from the environment when not given."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def default_data_dir() -> Path:
    return Path(os.environ.get("RECCE_DATA_DIR", "~/.cache/recce")).expanduser()


def default_server_dir() -> Path:
    env = os.environ.get("RECCE_SERVER_DIR")
    return Path(env).expanduser() if env else default_data_dir() / "server"


@dataclass
class ServerConfig:
    root: Path = field(default_factory=default_server_dir)
    bundles_dir: Path | None = None
    share_base_url: str = "http://127.0.0.1:8712"
    server_name: str = "recce-server"
    lease_s: int = 60
    max_attempts: int = 3
    pairing_ttl_s: int = 300
    max_bundle_bytes: int = 200 * 1024 * 1024
    # The agent build to hand to nodes (make dist); None: dist/agent beside the code.
    agent_dist: Path | None = None

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        if self.bundles_dir is None:
            self.bundles_dir = self.root / "bundles"
        self.bundles_dir = Path(self.bundles_dir)
