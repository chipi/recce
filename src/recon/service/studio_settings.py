"""`studio_settings.json` in the Studio's home: what is set for the Studio as a whole, the same in
every browser that opens it."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, StrictBool

from recon.project.store import atomic_write

FILE = "studio_settings.json"


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rented_nodes: StrictBool


def read(home: Path) -> dict:
    """A file that is missing or cannot be read leaves every setting at its default, off."""
    try:
        found = json.loads((home / FILE).read_text())
    except (OSError, ValueError):
        found = None
    held = found if isinstance(found, dict) else {}
    return {"rented_nodes": held.get("rented_nodes") is True}


def add_routes(api: APIRouter, home: Path, owner: list) -> None:
    @api.get("/studio-settings")
    def settings() -> dict:
        return read(home)

    @api.put("/studio-settings", dependencies=owner)
    def save(body: SettingsBody) -> dict:
        atomic_write(home / FILE, json.dumps(body.model_dump()).encode())
        return read(home)
