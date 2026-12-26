# ADR-0012: A project's name is sent only to a server the Studio owns

**Status:** Accepted.
**Date:** 2026-12-26
**TA anchor:** [RC-TA §contracts/server-api](RC-TA.md#contractsserver-api)

## Context

[ADR-0011](ADR-0011-the-owner-manages-nodes-and-data-from-the-studio.md) has every job carry its
project's id and name, and the server store them. A Studio also sends jobs to servers it joined as
a member ([RFC-0021](../rfc/RFC-0021-shared-render-capacity.md)), where whoever can read the
server's disk reads those names. This record supersedes that one point of ADR-0011; the rest of it
stands.

## Decision

- **A project's name is sent only to a server the Studio owns.** A server the Studio joined is
  sent the project's id, which is random and says nothing of the name, and an empty name.
- **The server says which it is.** The Studio asks `GET /members/me` with the token the job is
  sent with, and sends the name only when the answer's `role` is `owner`. A server that does not
  say, or does not answer, is sent no name.
- **The server stores no empty name.** What it holds then names no project; the Studio names it
  from its catalog, and for a project no catalog has, by the id, the photograph count, the state,
  when the job ended and its size
  ([what a server holds](RC-TA.md#what-a-server-holds-and-how-it-is-removed)).

## Alternatives considered

- **Names to every server, as ADR-0011 has it.** Superseded: a member's project names are readable
  by another person, who needs none of them.
- **Ids only, everywhere.** Rejected: on one's own server, the jobs of a project that is gone would
  be hard to recognise, and the names reach nobody else.
- **Decide by the role the Studio stored for the link.** Rejected: it is what was last heard, and
  for a server from before members it is a default.

## Consequences

- A full pass asks one more request of its server.
- On one's own server a job sent while `members/me` did not answer has no name.
- A name already stored on a joined server stays until the member deletes the job; copies of the
  server's database made before then keep it.
