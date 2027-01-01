"""Pairing codes and bearer tokens.

A code is six digits, single use, valid 300 s. A paired client gets a random bearer token; only
its SHA-256 is kept on disk, so a copied tokens file cannot be replayed.

`ROUTES` knows two kinds of token. The launch token is the Studio's own; a paired token is a
phone's. Every route declares its caller in `ROUTES` below: `public` (no token), `phone` (either
token) or `owner` (the Studio's own only). `recon.service.gate` enforces the list before a body
is read, and a route missing from it is the owner's. 401 is a token that is unknown or removed,
403 a phone at an owner's route.

A third kind is an agent's (`recon.service.agent_logins`). It is not a phone's and `ROUTES` gives
it nothing: it reaches only what `AGENT_ROUTES` lists, at the scope listed there, and `valid` and
`known` below never take it, so a handler admits it only when written to.
"""

import hashlib
import hmac
import json
import logging
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path

from recon.project.store import atomic_write
from recon.service import agent_logins

log = logging.getLogger("recon.service")

CODE_TTL_S = 300
MAX_OUTSTANDING_CODES = 5
# Wrong codes of one address lock that address out; those of all addresses slow everyone down.
# A code is one in 10**6: at 100 wrong per 600 s, the 300 s it lives gives a guesser 1 in 20,000.
MAX_FAILURES = 5
MAX_FAILURES_ALL = 100
FAILURE_WINDOW_S = 600
LOCKOUT_S = 60
# last_used_at is written to disk at most this often: every request passes through here.
LAST_USED_SAVE_S = 60

# Every route's declared caller.
ROUTES: dict[tuple[str, str], str] = {
    ("GET", "/api/v1/health"): "public",
    ("POST", "/api/v1/pair"): "public",
    ("GET", "/install/agent.sh"): "public",
    ("GET", "/install/agent/{name}"): "public",
    ("GET", "/install/server.sh"): "public",
    ("GET", "/install/server/{name}"): "public",
    ("GET", "/{path:path}"): "public",
    ("GET", "/openapi.json"): "public",
    ("GET", "/docs"): "public",
    ("GET", "/docs/oauth2-redirect"): "public",
    ("GET", "/redoc"): "public",
    ("GET", "/api/v1/projects"): "phone",
    ("GET", "/api/v1/projects/{project_id}"): "phone",
    ("POST", "/api/v1/projects"): "phone",
    ("POST", "/api/v1/projects/{project_id}/runs"): "phone",
    ("POST", "/api/v1/projects/{project_id}/runs/{run_id}/photos"): "phone",
    ("POST", "/api/v1/projects/{project_id}/runs/{run_id}/end"): "phone",
    ("POST", "/api/v1/projects/{project_id}/uploads"): "phone",
    ("POST", "/api/v1/projects/{project_id}/uploads/{upload_id}/files"): "phone",
    ("POST", "/api/v1/projects/{project_id}/uploads/{upload_id}/videos"): "phone",
    ("POST", "/api/v1/projects/{project_id}/uploads/{upload_id}/finish"): "phone",
    ("DELETE", "/api/v1/projects/{project_id}/uploads/{upload_id}"): "phone",
    ("GET", "/api/v1/projects/{project_id}/runs/{run_id}/inventory"): "phone",
    ("GET", "/api/v1/projects/{project_id}/jobs/{job_id}/inventory"): "phone",
    ("GET", "/api/v1/projects/{project_id}/preview"): "phone",
    ("GET", "/api/v1/projects/{project_id}/gaps"): "phone",
    ("GET", "/api/v1/projects/{project_id}/advice"): "phone",
    ("GET", "/api/v1/projects/{project_id}/datasheet"): "phone",
    ("GET", "/api/v1/projects/{project_id}/findings"): "owner",
    ("GET", "/api/v1/projects/{project_id}/next-pass"): "phone",
    ("GET", "/api/v1/projects/{project_id}/passes"): "owner",
    ("GET", "/api/v1/projects/{project_id}/passes/alignment"): "owner",
    ("GET", "/api/v1/projects/{project_id}/passes/{reconstruction}/picture"): "owner",
    ("GET", "/api/v1/projects/{project_id}/phone"): "phone",
    ("GET", "/api/v1/projects/{project_id}/phone/{product}"): "phone",
    # The owner's widening (ADR-0036): these take no free parameters, and the owner can switch
    # them off.
    ("POST", "/api/v1/projects/{project_id}/phone/start/{what}"): "phone",
    ("POST", "/api/v1/projects/{project_id}/phone/add/{step}"): "phone",
    ("POST", "/api/v1/projects/{project_id}/phone/stop/{job_id}"): "phone",
    ("GET", "/api/v1/projects/{project_id}/full-pass/cameras"): "phone",
    ("GET", "/api/v1/projects/{project_id}/thumbnail"): "phone",
    ("GET", "/api/v1/projects/{project_id}/photos"): "phone",
    ("GET", "/api/v1/projects/{project_id}/photos/{run_id}/{photo_id}"): "phone",
    ("GET", "/api/v1/projects/{project_id}/thumbs/{run_id}/{photo_id}"): "phone",
    ("GET", "/api/v1/projects/{project_id}/files/{path:path}"): "phone",
    ("GET", "/api/v1/projects/{project_id}/model-export"): "phone",
    ("GET", "/api/v1/projects/{project_id}/model-export/{key}"): "phone",
    ("POST", "/api/v1/downloads"): "phone",
    ("GET", "/api/v1/projects/{project_id}/jobs"): "phone",
    ("GET", "/api/v1/projects/{project_id}/jobs/{job_id}"): "phone",
    ("GET", "/api/v1/projects/{project_id}/shares"): "phone",
    ("GET", "/api/v1/projects/{project_id}/events"): "phone",
    ("GET", "/api/v1/events"): "phone",
    ("GET", "/api/v1/projects/{project_id}/develop"): "phone",
    ("POST", "/api/v1/projects/{project_id}/develop/{group_id}/white-balance"): "phone",
    ("POST", "/api/v1/projects/{project_id}/develop/{group_id}/pick-neutral"): "phone",
    ("POST", "/api/v1/projects/{project_id}/develop/{group_id}/preview"): "phone",
    ("GET", "/api/v1/projects/{project_id}/develop/{group_id}/photos/{photo_id}/info"): "phone",
    ("GET", "/api/v1/develop/presets"): "phone",
    ("GET", "/api/v1/projects/{project_id}/measurements"): "phone",
    # Figures and sentences only: no spot, no file (ADR-0054).
    ("GET", "/api/v1/projects/{project_id}/shapes"): "phone",
    ("GET", "/api/v1/projects/{project_id}/scale"): "phone",
    ("GET", "/api/v1/projects/{project_id}/scale-references"): "phone",
    ("GET", "/api/v1/projects/{project_id}/check-points"): "phone",
    ("GET", "/api/v1/projects/{project_id}/check-points/photographs"): "phone",
    ("GET", "/api/v1/projects/{project_id}/photos/{run_id}/{photo_id}/region"): "phone",
    ("GET", "/api/v1/projects/{project_id}/photos/{run_id}/{photo_id}/target-centre"): "owner",
    ("GET", "/api/v1/markers/sheet.pdf"): "phone",
    ("GET", "/api/v1/workflows"): "phone",
    ("GET", "/api/v1/workflows/{workflow_id}"): "phone",
    ("GET", "/api/v1/workflows/{workflow_id}/export"): "phone",
    ("GET", "/api/v1/catalogs"): "phone",
    ("GET", "/api/v1/storage"): "phone",
    ("GET", "/api/v1/server"): "phone",
    ("GET", "/api/v1/nodes"): "phone",
    ("GET", "/api/v1/studio-settings"): "phone",
    ("GET", "/api/v1/notifications"): "phone",
    ("GET", "/api/v1/agent-logins"): "owner",
    ("POST", "/api/v1/agent-logins"): "owner",
    ("DELETE", "/api/v1/agent-logins/{login_id}"): "owner",
    ("GET", "/api/v1/agent-view/projects"): "owner",
    ("GET", "/api/v1/agent-view/projects/{project_id}"): "owner",
    ("GET", "/api/v1/agent-view/projects/{project_id}/quality"): "owner",
    ("GET", "/api/v1/agent-view/projects/{project_id}/gaps"): "owner",
    ("GET", "/api/v1/agent-view/projects/{project_id}/advice"): "owner",
    ("GET", "/api/v1/agent-view/projects/{project_id}/coach"): "owner",
    ("GET", "/api/v1/agent-view/projects/{project_id}/photos"): "owner",
    ("GET", "/api/v1/agent-view/projects/{project_id}/photos/{run_id}/{photo_id}"): "owner",
    ("GET", "/api/v1/agent-view/projects/{project_id}/jobs/{job_id}"): "owner",
    ("GET", "/api/v1/agent-view/nodes"): "owner",
    ("POST", "/api/v1/pairing/start"): "owner",
    ("GET", "/api/v1/activity"): "owner",
    ("GET", "/api/v1/pairing/qr"): "owner",
    ("GET", "/api/v1/pairing/addresses"): "owner",
    ("GET", "/api/v1/pairings"): "owner",
    ("DELETE", "/api/v1/pairings/{pairing_id}"): "owner",
    ("PATCH", "/api/v1/projects/{project_id}"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/thumbnail"): "owner",
    ("PATCH", "/api/v1/projects/{project_id}/photos"): "owner",
    ("POST", "/api/v1/projects/{project_id}/photos/delete-rejected"): "owner",
    ("POST", "/api/v1/projects/{project_id}/photos/include"): "owner",
    ("GET", "/api/v1/projects/{project_id}/trash"): "owner",
    ("POST", "/api/v1/projects/{project_id}/trash/{batch}/restore"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/trash/{batch}"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/runs/{run_id}"): "phone",
    ("PUT", "/api/v1/projects/{project_id}/thumbnail"): "owner",
    ("PUT", "/api/v1/projects/{project_id}/passes/{reconstruction}/picture"): "owner",
    ("GET", "/api/v1/projects/{project_id}/export"): "owner",
    ("GET", "/api/v1/projects/{project_id}/export/{key}"): "owner",
    ("POST", "/api/v1/projects/import-archive"): "owner",
    ("GET", "/api/v1/catalogs/{catalog_id}/backup"): "owner",
    ("GET", "/api/v1/catalogs/{catalog_id}/backup/contents"): "owner",
    ("GET", "/api/v1/catalogs/{catalog_id}/backup/file"): "owner",
    ("POST", "/api/v1/catalogs/{catalog_id}/backup/import"): "owner",
    ("POST", "/api/v1/projects/{project_id}/import"): "owner",
    ("POST", "/api/v1/projects/{project_id}/import/cancel"): "owner",
    ("GET", "/api/v1/import/places"): "owner",
    ("GET", "/api/v1/import/browse"): "owner",
    ("GET", "/api/v1/import/thumbnail"): "owner",
    ("GET", "/api/v1/import/permissions"): "owner",
    ("POST", "/api/v1/import/permissions"): "owner",
    ("GET", "/api/v1/setup"): "owner",
    ("POST", "/api/v1/setup/reset"): "owner",
    ("POST", "/api/v1/setup/{step_id}"): "owner",
    ("GET", "/api/v1/setup/server-line"): "owner",
    ("POST", "/api/v1/projects/{project_id}/full-pass"): "owner",
    ("POST", "/api/v1/projects/{project_id}/verify"): "owner",
    ("POST", "/api/v1/projects/{project_id}/jobs/{job_id}/cancel"): "owner",
    ("POST", "/api/v1/projects/{project_id}/jobs/{job_id}/retry"): "owner",
    ("POST", "/api/v1/projects/{project_id}/jobs/{job_id}/automatic"): "owner",
    ("GET", "/api/v1/projects/{project_id}/runs-on"): "owner",
    ("POST", "/api/v1/projects/{project_id}/shares"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/shares/{share_id}"): "owner",
    ("POST", "/api/v1/projects/{project_id}/measurements"): "owner",
    ("PATCH", "/api/v1/projects/{project_id}/measurements/{mid}"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/measurements/{mid}"): "owner",
    ("PUT", "/api/v1/projects/{project_id}/scale"): "owner",
    ("POST", "/api/v1/projects/{project_id}/shapes"): "owner",
    ("PATCH", "/api/v1/projects/{project_id}/shapes/{sid}"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/shapes/{sid}"): "owner",
    ("POST", "/api/v1/projects/{project_id}/shapes/{sid}/cancel"): "owner",
    ("POST", "/api/v1/projects/{project_id}/shapes/{sid}/retry"): "owner",
    ("GET", "/api/v1/projects/{project_id}/shapes/{sid}/outline"): "owner",
    ("GET", "/api/v1/projects/{project_id}/measurements.csv"): "owner",
    ("PUT", "/api/v1/projects/{project_id}/scale-reference"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/scale-references/{rid}"): "owner",
    ("GET", "/api/v1/projects/{project_id}/known-lengths"): "owner",
    ("PUT", "/api/v1/projects/{project_id}/check-points"): "owner",
    ("PUT", "/api/v1/projects/{project_id}/check-points/roles"): "owner",
    ("GET", "/api/v1/projects/{project_id}/marker-sheet"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/check-points"): "owner",
    ("GET", "/api/v1/projects/{project_id}/check-points/marks"): "owner",
    ("GET", "/api/v1/projects/{project_id}/check-points/marks/point"): "owner",
    ("PUT", "/api/v1/projects/{project_id}/check-points/marks"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/check-points/marks"): "owner",
    ("GET", "/api/v1/projects/{project_id}/check-points/observations.csv"): "owner",
    ("GET", "/api/v1/projects/{project_id}/bars"): "owner",
    ("POST", "/api/v1/projects/{project_id}/bars"): "owner",
    ("PATCH", "/api/v1/projects/{project_id}/bars/{bar_id}"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/bars/{bar_id}"): "owner",
    ("GET", "/api/v1/projects/{project_id}/bars/{bar_id}/ends/{end}"): "owner",
    ("PUT", "/api/v1/projects/{project_id}/bars/{bar_id}/ends/{end}"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/bars/{bar_id}/ends/{end}"): "owner",
    ("POST", "/api/v1/develop/presets"): "owner",
    ("POST", "/api/v1/develop/presets/import"): "owner",
    ("DELETE", "/api/v1/develop/presets/{preset_id}"): "owner",
    ("PUT", "/api/v1/projects/{project_id}/develop/{group_id}"): "owner",
    ("POST", "/api/v1/projects/{project_id}/develop/{group_id}/reset"): "owner",
    ("POST", "/api/v1/workflows"): "owner",
    ("POST", "/api/v1/workflows/import"): "owner",
    ("PUT", "/api/v1/workflows/{workflow_id}"): "owner",
    ("DELETE", "/api/v1/workflows/{workflow_id}"): "owner",
    ("GET", "/api/v1/servers"): "owner",
    ("POST", "/api/v1/servers"): "owner",
    ("POST", "/api/v1/servers/pair"): "owner",
    ("POST", "/api/v1/servers/join"): "owner",
    ("PUT", "/api/v1/servers/default"): "owner",
    ("PATCH", "/api/v1/servers/{server_id}"): "owner",
    ("DELETE", "/api/v1/servers/{server_id}"): "owner",
    ("GET", "/api/v1/servers/{server_id}/addresses"): "owner",
    ("GET", "/api/v1/servers/{server_id}/invitations"): "owner",
    ("POST", "/api/v1/servers/{server_id}/invitations"): "owner",
    ("DELETE", "/api/v1/servers/{server_id}/invitations/{invitation_id}"): "owner",
    ("GET", "/api/v1/servers/{server_id}/members"): "owner",
    ("DELETE", "/api/v1/servers/{server_id}/members/{member_id}"): "owner",
    ("PATCH", "/api/v1/servers/{server_id}/members/{member_id}"): "owner",
    ("GET", "/api/v1/servers/{server_id}/usage"): "owner",
    ("GET", "/api/v1/servers/{server_id}/public-url"): "owner",
    ("PUT", "/api/v1/servers/{server_id}/public-url"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/jobs/{job_id}/server"): "owner",
    ("GET", "/api/v1/servers/{server_id}/queue"): "owner",
    ("PUT", "/api/v1/servers/{server_id}/queue"): "owner",
    ("GET", "/api/v1/servers/{server_id}/scores"): "owner",
    ("PUT", "/api/v1/servers/{server_id}/scores"): "owner",
    ("GET", "/api/v1/servers/{server_id}/late-results"): "owner",
    ("PUT", "/api/v1/servers/{server_id}/late-results"): "owner",
    ("GET", "/api/v1/servers/{server_id}/holdings"): "owner",
    ("POST", "/api/v1/servers/{server_id}/holdings/delete"): "owner",
    ("GET", "/api/v1/projects/{project_id}/holdings"): "owner",
    ("POST", "/api/v1/projects/{project_id}/holdings/delete"): "owner",
    ("GET", "/api/v1/servers/{server_id}/logins"): "owner",
    ("DELETE", "/api/v1/servers/{server_id}/logins/{login_id}"): "owner",
    ("GET", "/api/v1/servers/{server_id}/me"): "owner",
    ("PATCH", "/api/v1/servers/{server_id}/me"): "owner",
    ("POST", "/api/v1/server"): "owner",
    ("DELETE", "/api/v1/server"): "owner",
    ("POST", "/api/v1/nodes/pair-code"): "owner",
    ("GET", "/api/v1/about"): "owner",
    ("GET", "/api/v1/licences"): "owner",
    ("GET", "/api/v1/this-computer"): "owner",
    ("POST", "/api/v1/this-computer/retry"): "owner",
    ("POST", "/api/v1/this-computer/enable"): "owner",
    ("GET", "/api/v1/programs"): "owner",
    ("POST", "/api/v1/programs/{name}/download"): "owner",
    ("DELETE", "/api/v1/programs/{name}/download"): "owner",
    ("DELETE", "/api/v1/programs/{name}"): "owner",
    ("PUT", "/api/v1/studio-settings"): "owner",
    ("POST", "/api/v1/nodes/{node_id}/commands"): "owner",
    ("POST", "/api/v1/nodes/{node_id}/{action}"): "owner",
    ("DELETE", "/api/v1/nodes/{node_id}"): "owner",
    ("POST", "/api/v1/notifications/read"): "owner",
    ("POST", "/api/v1/catalogs"): "owner",
    ("POST", "/api/v1/catalogs/{catalog_id}/open"): "owner",
    ("PATCH", "/api/v1/catalogs/{catalog_id}"): "owner",
    ("DELETE", "/api/v1/catalogs/{catalog_id}"): "owner",
    ("PUT", "/api/v1/catalogs/{catalog_id}/locations/{kind}"): "owner",
    ("POST", "/api/v1/catalogs/{catalog_id}/locations/{kind}/adopt"): "owner",
    ("POST", "/api/v1/catalogs/{catalog_id}/locations/{kind}/forget"): "owner",
    ("POST", "/api/v1/catalogs/{catalog_id}/forgotten/{entry}/bring-back"): "owner",
    ("POST", "/api/v1/catalogs/{catalog_id}/forgotten/{entry}/leave"): "owner",
    ("GET", "/api/v1/catalogs/{catalog_id}/delete-preview"): "owner",
    ("GET", "/api/v1/moves/{move_id}"): "owner",
    ("POST", "/api/v1/moves/{move_id}/cancel"): "owner",
    ("POST", "/api/v1/moves/{move_id}/resume"): "owner",
    ("POST", "/api/v1/moves/{move_id}/discard"): "owner",
    ("POST", "/api/v1/moves/{move_id}/abandon"): "owner",
    ("GET", "/api/v1/catalogs/{catalog_id}/old-copies"): "owner",
    ("POST", "/api/v1/moves/{move_id}/old-copies/remove"): "owner",
    ("POST", "/api/v1/moves/{move_id}/old-copies/take-in"): "owner",
    ("POST", "/api/v1/moves/{move_id}/old-copies/keep"): "owner",
    ("POST", "/api/v1/catalogs/{catalog_id}/leftover"): "owner",
    ("POST", "/api/v1/storage/staging/clear"): "owner",
    ("POST", "/api/v1/storage/staging/finish"): "owner",
    ("POST", "/api/v1/storage/staging/put-aside"): "owner",
    ("GET", "/api/v1/projects/{project_id}/set-aside"): "owner",
    ("DELETE", "/api/v1/projects/{project_id}/set-aside/{item}"): "owner",
    ("POST", "/api/v1/projects/{project_id}/set-aside/{item}/retry"): "owner",
}


# What an agent login may call, and with which scope. A route that is not here refuses an agent,
# whatever `ROUTES` says of it. Nothing that deletes, rejects, shares, pairs, manages members or
# nodes, changes settings or reads a secret belongs here (RFC-0024 section C); an acting route
# ("act") has none yet and, when it has, admits an agent in its handler too.
AGENT_ROUTES: dict[tuple[str, str], str] = {
    ("GET", "/api/v1/agent-view/projects"): "read",
    ("GET", "/api/v1/agent-view/projects/{project_id}"): "read",
    ("GET", "/api/v1/agent-view/projects/{project_id}/quality"): "read",
    ("GET", "/api/v1/agent-view/projects/{project_id}/gaps"): "read",
    ("GET", "/api/v1/agent-view/projects/{project_id}/advice"): "read",
    ("GET", "/api/v1/agent-view/projects/{project_id}/coach"): "read",
    ("GET", "/api/v1/agent-view/projects/{project_id}/photos"): "read",
    ("GET", "/api/v1/agent-view/projects/{project_id}/photos/{run_id}/{photo_id}"): "read",
    ("GET", "/api/v1/agent-view/projects/{project_id}/jobs/{job_id}"): "read",
    ("GET", "/api/v1/agent-view/nodes"): "read",
}


# Public, and registered, only where the Studio is started with login links (`--login-links`):
# adding a public route to the table above is the owner's decision.
LOGIN_ROUTE = ("POST", "/api/v1/login")


class PairingLockedError(Exception):
    """Too many wrong codes; pairing refuses everything until the lockout ends."""


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Auth:
    def __init__(
        self,
        tokens_file: Path,
        launch_token: str | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._file = tokens_file
        self._clock = clock
        self._lock = threading.Lock()
        self._codes: dict[str, float] = {}
        self._failures: dict[str, list[float]] = {}  # by address: when, within the window
        self._locked_until: dict[str, float] = {}
        self.launch_token = launch_token
        self._tokens: dict[str, dict] = {}
        self._used_saved: dict[str, float] = {}
        # Apart from the pairings: an older Studio takes every entry of those for a phone.
        self.agents = agent_logins.AgentLogins(tokens_file.parent / agent_logins.FOLDER, clock)
        if tokens_file.is_file():
            self._tokens = self._read(tokens_file)
        # A pairing kept before they were listed has no id and no dates.
        for digest, entry in self._tokens.items():
            entry.setdefault("id", digest[:12])

    def start_pairing(self) -> str:
        with self._lock:
            now = self._clock()
            self._codes = {c: exp for c, exp in self._codes.items() if exp > now}
            while len(self._codes) >= MAX_OUTSTANDING_CODES:
                del self._codes[min(self._codes, key=self._codes.__getitem__)]
            while True:
                code = f"{secrets.randbelow(10**6):06d}"
                if code not in self._codes:
                    break
            self._codes[code] = now + CODE_TTL_S
            return code

    def current_code(self) -> str | None:
        """The newest live code, or None."""
        with self._lock:
            now = self._clock()
            live = {c: exp for c, exp in self._codes.items() if exp > now}
            return max(live, key=live.__getitem__) if live else None

    def pair(self, code: str, client_name: str, source: str = "") -> str | None:
        """Exchange a live code for a token; None for a wrong, expired or used code. `source` is
        the address asking: its wrong codes are its own, and never end another's code."""
        with self._lock:
            now = self._clock()
            since = now - FAILURE_WINDOW_S
            self._failures = {
                who: kept
                for who, times in self._failures.items()
                if (kept := [t for t in times if t > since])
            }
            everyone = sum(len(times) for times in self._failures.values())
            if now < self._locked_until.get(source, 0.0) or everyone >= MAX_FAILURES_ALL:
                raise PairingLockedError
            self._codes = {c: exp for c, exp in self._codes.items() if exp > now}
            match = next((c for c in self._codes if hmac.compare_digest(c, code)), None)
            if match is None:
                mine = self._failures.setdefault(source, [])
                mine.append(now)
                if len(mine) >= MAX_FAILURES:
                    self._locked_until[source] = now + LOCKOUT_S
                return None
            del self._codes[match]
            self._failures.pop(source, None)
            token = secrets.token_urlsafe(32)
            digest = _digest(token)
            self._tokens[digest] = {
                "id": digest[:12],
                "client_name": client_name[:100],
                "paired_at": now,
            }
            self._save()
            return token

    def valid(self, token: str | None) -> bool:
        """Whether a request may pass; a phone's use of its token is noted."""
        if not token:
            return False
        if self.is_launch(token):
            return True
        digest = _digest(token)
        with self._lock:
            entry = self._tokens.get(digest)
            if entry is None:
                return False
            now = self._clock()
            entry["last_used_at"] = now
            if now - self._used_saved.get(digest, 0.0) >= LAST_USED_SAVE_S:
                self._used_saved[digest] = now
                try:
                    self._save()
                except OSError:  # a full disk must not refuse the phone
                    log.warning("could not record when a phone was last seen", exc_info=True)
        return True

    def known(self, token: str | None) -> bool:
        """As `valid`, noting nothing: for a stream that is already open."""
        return bool(token) and (self.is_launch(token) or _digest(token) in self._tokens)

    def pairings(self) -> list[dict]:
        with self._lock:
            return [
                {
                    "id": e["id"],
                    "client_name": e["client_name"],
                    "paired_at": e.get("paired_at"),
                    "last_used_at": e.get("last_used_at"),
                }
                for e in self._tokens.values()
            ]

    def remove(self, pairing_id: str) -> bool:
        with self._lock:
            found = [d for d, e in self._tokens.items() if e["id"] == pairing_id]
            if not found:
                return False
            kept = {d: self._tokens.pop(d) for d in found}
            try:
                self._save()
            except OSError:
                # Not on disk means back after a restart: say so rather than claim it is gone.
                self._tokens.update(kept)
                raise
        return True

    def is_launch(self, token: str | None) -> bool:
        """The Studio's own token, not a paired phone's."""
        if not token or not self.launch_token:
            return False
        return hmac.compare_digest(token, self.launch_token)

    def _read(self, file: Path) -> dict[str, dict]:
        """The pairings; a file that is not one is kept aside, and the Studio starts without."""
        try:
            found = json.loads(file.read_bytes())
            if all(isinstance(e.get("client_name"), str) for e in found.values()):
                return found
        except (ValueError, AttributeError):
            pass
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        aside = file.with_name(f"{file.name}.damaged-{stamp}-{secrets.token_hex(2)}")
        file.replace(aside)
        log.warning("%s cannot be read: kept as %s, and no phone is paired", file, aside.name)
        return {}

    def _save(self) -> None:
        atomic_write(self._file, json.dumps(self._tokens).encode(), 0o600)
