# UX plane

UX documents answer what a surface looks like. The reference is [RC-IA](RC-IA.md): surfaces,
navigation, URLs, the persistent frame and the shared tokens. A UXS specifies one surface's static
visual contract: tokens, layout, component states, accessibility. It never specifies behaviour.

## UX specs

| UXS | Status |
| --- | --- |
| [UXS-0001 Compare two passes](UXS-0001-compare-two-passes.md) | Draft |
| [UXS-0002 The plan before the next pass](UXS-0002-the-plan-before-the-next-pass.md) | Draft |

Each carries a "Visual fidelity" field (drafted from textual descriptions, or verified
against the prototype) and a "Boundary note" that sends behaviour to an RFC. The surfaces that need
one, in the order of the first build's path:

| Surface | IA anchor | Visual ground truth |
|---|---|---|
| Projects | §surfaces/projects | The running Studio; RC-05 §8 |
| Pairing | §surfaces/pairing | The running Studio |
| Live view | §surfaces/live | RC-M1, the running Studio |
| Report | §surfaces/report | RC-M3, the running Studio |
| Jobs | §surfaces/jobs | The running Studio |
| Shares | §surfaces/shares | The running Studio; RC-M6 for the viewer |
| Import | §surfaces/import | The running Studio |
| Library | §surfaces/library | The running Studio: a project's photographs, culling, the trash |
| Develop | §surfaces/develop | The running Studio |
| Settings | §surfaces/settings | The running Studio |
| The phone app | §surfaces/phone-capture | `apps/ios/` on a device; RC-05 §9 |

## Rules

- A UXS anchors to RC-IA by section and inherits shared tokens by name; a per-surface token is
  defined in the UXS.
- Behaviour, such as an animation's timing or a keyboard sequence, goes to an RFC.
- A UXS drafted before its surface runs says so in "Visual fidelity", and is realigned when it runs.
