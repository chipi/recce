# Product plane

Product documents answer what changes for the person. The reference is [RC-PA](RC-PA.md):
audiences, promises and principles. A PRD is a short argument for one experience; each carries a
"Why this is a PRD" sentence, anchors to RC-PA, and ends with its sharpest threat.

## PRDs

| PRD | Status |
| --- | --- |
| [PRD-0001 Large sets](PRD-0001-large-sets.md) | Draft |
| [PRD-0002 The phone in the field](PRD-0002-the-phone-in-the-field.md) | Draft |
| [PRD-0003 From photographs to a finished result](PRD-0003-from-photographs-to-a-finished-result.md) | Draft, nothing built |
| [PRD-0004 True measures](PRD-0004-true-measures.md) | Draft |

The surfaces below need one each; the order follows the first build's path.

| Surface | What a person does there | Built in E2E-1 | Anchors in RC-PA |
|---|---|---|---|
| Library | Finds, creates and opens a project | Yes (`/`) | §audiences/enthusiast, §promises/under-your-control |
| Pairing | Connects the phone to the Studio | Yes, with a typed address and a code (`/pairing`) | §principles/laptop-alone |
| Live view | Watches the preview grow and reads the gap list while the place is in reach | Yes (`/projects/{id}`) | §promises/no-return-trip, §promises/preview-keeps-up |
| Report | Reads what the reconstruction knows and does not, with each claim's evidence | Yes, partial (`/projects/{id}/report`) | §promises/honest-datasheet, §principles/say-what-is-unknown |
| Jobs | Sends a full pass out, sees its stages and cost | Yes, no cost shown (`/projects/{id}/jobs`) | §promises/borrowed-power |
| Shares | Publishes a link, protects it, revokes it | Yes: anonymous or password-protected, with expiry and view counts (`/projects/{id}/shares`) | §audiences/viewer, §promises/under-your-control |
| Import | Brings photographs from a folder, a camera or a card into a run | Yes: a folder, a card or a volume, split into runs by capture time (`/projects/{id}/import`) | §audiences/diver, §audiences/drone-crew |
| Settings | Sets the theme, motion, the Studio token and the server address | Yes (`/settings`) | §principles/laptop-alone |
| The phone app | Captures with pose and depth, sends each photograph | Yes (`apps/ios/`) | §audiences/enthusiast, §audiences/agent-seller |

Not surfaces, so not PRDs: the coordinator, the blob store, the agent protocol, the preview's
workers, ingest and the develop module. They are RFCs ([the map](../adr/RC-TA.md#map)).

## Rules

- A PRD anchors to RC-PA by section (`PA §audiences/enthusiast`) and links, never copies.
- No numbered functional requirements, no personas, no success metrics: audiences are in RC-PA, a
  threshold is an RFC's.
- A new audience, promise or principle goes into RC-PA in the same commit as the PRD that needs it.
