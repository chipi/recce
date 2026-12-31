"""This computer's own server and node (recon.local), for the UI: their state, which `GET /nodes`
carries too as `this_computer`, and the two things asked of them."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException

from recon import local


def add_routes(api: APIRouter, home: Path, owner: list) -> None:
    def compute():
        if (found := local.active(home)) is None:
            raise HTTPException(409, "this Studio runs no server and node of its own")
        return found

    @api.get("/this-computer", dependencies=owner)
    def state() -> dict:
        return local.status(home)

    @api.post("/this-computer/retry", dependencies=owner)
    def retry() -> dict:
        compute().retry()
        return local.status(home)

    @api.post("/this-computer/enable", dependencies=owner)
    def enable() -> dict:
        compute().enable()
        return local.status(home)
