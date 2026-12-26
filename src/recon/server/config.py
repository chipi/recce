"""Server settings, resolved from the environment when not given."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .. import limits


def default_data_dir() -> Path:
    return Path(os.environ.get("RECCE_DATA_DIR", "~/.cache/recce")).expanduser()


def default_server_dir() -> Path:
    env = os.environ.get("RECCE_SERVER_DIR")
    return Path(env).expanduser() if env else default_data_dir() / "server"


@dataclass
class ServerConfig:
    root: Path = field(default_factory=default_server_dir)
    bundles_dir: Path | None = None
    # The base of share links where no public address is stored; None: the address the server was
    # asked at, which serves them itself.
    share_base_url: str | None = None
    # `recon server --public-url`: wins over what is stored.
    public_url: str | None = None
    server_name: str = "recce-server"
    lease_s: int = 60
    max_attempts: int = 3
    # False: every task goes to the node that asks first, whatever is stored (ADR-0008).
    score_nodes: bool = True
    # How long an sfm task waits, with no node for guided matching reachable, before it is made
    # without.
    guided_wait_s: float = 300.0
    pairing_ttl_s: int = 300
    max_bundle_bytes: int = 200 * 1024 * 1024
    # One blob (RFC-0022 section 7). A photograph or a depth map, whoever sends it; anything else
    # a Studio sends (bundles, the JSON documents); and what a node sends: the model's tar holds
    # every photograph twice, a splat or a dense mesh runs to hundreds of megabytes.
    max_image_bytes: int = field(default_factory=lambda: limits.PHOTOGRAPH_BYTES)
    max_studio_blob_bytes: int = 512 * 1024 * 1024
    max_output_bytes: int = 16 * 1024**3
    max_json_bytes: int = field(default_factory=lambda: limits.JSON_BODY_BYTES)
    # A job lists each photograph up to four times, with its items: 50,000 are about 70 MB.
    max_job_bytes: int = 96 * 1024 * 1024
    max_photos: int = field(default_factory=lambda: limits.PHOTOGRAPHS)
    # The agent build to hand to nodes (make dist); None: dist/agent beside the code.
    agent_dist: Path | None = None
    # The server's certificate and key (PEM): `recon server` sets the ones in `<root>/tls`. An
    # invitation pins the key, so a server without them invites nobody.
    tls_cert: Path | None = None
    tls_key: Path | None = None

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        if self.bundles_dir is None:
            self.bundles_dir = self.root / "bundles"
        self.bundles_dir = Path(self.bundles_dir)
