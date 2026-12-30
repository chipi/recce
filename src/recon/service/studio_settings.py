"""`studio_settings.json` in the Studio's home: what is set for the Studio as a whole, the same in
every browser that opens it."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, StrictBool, model_validator

from recon.project.store import atomic_write

FILE = "studio_settings.json"


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # A setting that is not sent stays as it is.
    rented_nodes: StrictBool | None = None
    phones_run_passes: StrictBool | None = None

    @model_validator(mode="after")
    def something(self) -> SettingsBody:
        if self.rented_nodes is None and self.phones_run_passes is None:
            raise ValueError("name a setting")
        return self


def read(home: Path) -> dict:
    """A file that is missing or cannot be read leaves every setting at its default, off."""
    try:
        found = json.loads((home / FILE).read_text())
    except (OSError, ValueError):
        found = None
    held = found if isinstance(found, dict) else {}
    return {key: held.get(key) is True for key in ("rented_nodes", "phones_run_passes")}


def add_routes(api: APIRouter, home: Path, owner: list) -> None:
    @api.get("/studio-settings")
    def settings() -> dict:
        return read(home)

    @api.put("/studio-settings", dependencies=owner)
    def save(body: SettingsBody) -> dict:
        said = read(home) | body.model_dump(exclude_none=True)
        atomic_write(home / FILE, json.dumps(said).encode())
        return read(home)
