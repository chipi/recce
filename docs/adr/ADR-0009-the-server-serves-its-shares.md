# ADR-0009: The server serves its share links itself, and keeps everything until deleted

**Status:** Accepted.
**Date:** 2026-12-26
**TA anchor:** [RC-TA §contracts/share-gateway](RC-TA.md#contractsshare-gateway)

## Context

The first closing review found that a share published through an installed server is a link to
`127.0.0.1`: the installer starts no share gateway and cannot set a public address. It also found
that the server's disk only grows.

## Decision

- `recon server` mounts the share gateway at `/s/` on its own port and certificate. `recon share`
  stays for a gateway run elsewhere (`--share-base-url`).
- A link starts with the server's public address (`--public-url`, or `PUT /settings/public-url`),
  else with the address the server was asked at. With neither, the share is refused.
- Each link says who can open it: this computer, the local network or tailnet, or anyone who
  reaches the server.
- A job's owner, or the server's owner, deletes it. Its blobs that nothing else names are released,
  and unnamed blobs older than an hour are collected. Nothing else is deleted on a timer.

## Alternatives considered

- **A second service for the gateway.** Rejected: a second unit, port and certificate for the
  installer and `recon server update` to keep in step.
- **Require a public address before any share.** Rejected: a link for the local network or a
  tailnet is useful and needs no setting.
- **Drop intermediate products after some days.** Rejected for now: nothing says which results a
  person still wants.

## Consequences

- A browser warns about the server's own certificate on a share link.
- The share pages and the API share an origin. The API takes bearer tokens, not cookies.
- The disk is freed only when someone deletes.
