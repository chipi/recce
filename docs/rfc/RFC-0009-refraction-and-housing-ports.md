# RFC-0009: Refraction through housing ports

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §stack/dense](../adr/RC-TA.md)
> Related · [RC-04 §2.3](../photogrammetry/concept/RC-04-technical-architecture.md) · the underwater benchmark spec (a working note)
> Closes into · ADR (pending)
> Why this is an RFC · Adopting a separate refractive program, writing a refractive camera model, or using a pinhole model with a correction are three plausible routes, and a flat port and a dome port behave differently.

## The question

Does Recce adopt Refractive COLMAP as a separate program, implement a refractive camera model, or both, and does it cover dome ports?

RC-P12 modelled a flat interface with AquaMVS's calibration: +0.017% scale and 1.15 mm rigid RMSE, against pinhole at -1.50% and 5.83 mm (-4.8% on one frame). Dome ports are untested. Refractive COLMAP is New BSD, a separate C++ build without Python bindings, not merged upstream.

## Use cases

- A diver's flat-port set with a scale bar.
- A later dome-port housing.

## Goals

- Scale within the refractive model's measured +/-0.28% on a flat port.
- A stated limit for a port the model does not cover.

## Constraints

C5 (a separate program), C3 (the datasheet states the port model).

## Proposed approach

Run Refractive COLMAP as a separate program for flat ports; state in the datasheet that dome ports are not covered until measured. Decide on a native model after the benchmark capture. *(proposed)*

## Alternatives considered

- **Pinhole with an in-water calibration.** Rejected: it missed scale by up to 4.8%, depending on where the object is.
- **A native refractive model in Python.** Not rejected: it avoids a C++ build; its cost is the model and its tests.
- **Underwater splats only (WaterSplatting).** A plug-in candidate for appearance; it does not give a metric reconstruction.

## Trade-offs

A separate C++ program is quick and brittle to package; a native model is slow to write and ours.

## Open questions

- Is Refractive COLMAP's build reproducible in an agent container?

## Closing evidence

The underwater benchmark's site scene S1 and a dome-port capture, reconstructed with the chosen model, with scale error against a reference on both ports.

Closing gate: the underwater benchmark capture (owner, after the rest of Step 0).

## How this closes

An ADR naming the refractive route and the ports covered.

## Links

- [RC-P12 README](https://github.com/chipi/recce/tree/main/prototypes/RC-P12-underwater)
