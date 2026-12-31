# Contributing

Recce has one contributor, who maintains it. Issues and pull requests are welcome, and they may
wait. Before a large change, open an issue and ask. Report a vulnerability as
[SECURITY.md](SECURITY.md) says, not in an issue.

## Set up

You need `git`, `make`, [`uv`](https://docs.astral.sh/uv/) and Node.js
22.17 or newer. On Ubuntu, also `libegl1`, `libgl1` and `libgomp1`.

```sh
make setup
npm --prefix apps/desktop ci    # for the desktop app's tests
```

## Before a pull request

Run what your change needs. The full run is CI's.

| You changed | Run |
| --- | --- |
| Python | The tests that cover it (`uv run pytest tests/<file>`) and `make lint` |
| The Studio or the desktop app | `make ui` |
| Documentation | `make docs` and `make docs-check` |

Engine code (`src/recon`) needs tests. CI skips the tests that need a dataset, a GPU or OpenMVS;
if your change touches what they cover, run them, or say in the pull request that you could not.

## Open the pull request

Fork the repository and open the pull request against `main`. `next` is the maintainer's working
branch; leave it alone. CI runs lint, every test, the Studio and desktop app tests, the docs
build and the docs checks on the pull request. On your first one, the run waits for the
maintainer's approval. `main` takes nothing that did not pass, and the branch has to be up to
date with `main`.

## Rules

- **Licence.** Your contribution is MIT. The source stays MIT; the packaged desktop app is
  passed on under the GPL because of one part it carries
  ([Licensing](docs/LICENSING.md),
  [ADR-0047](docs/adr/ADR-0047-the-app-is-passed-on-under-the-gpl.md)).
- **Copyleft tools** run only as separate programs: never imported, never vendored. Restricted
  model weights are never shipped.
- **No dataset or photograph** is committed, and no secret (`.env`, keys, tokens).
- **A new dependency** needs the maintainer's agreement first.
- **A commit that changes a document** has a "Cross-doc check:" section in its body that lists
  the dependent documents you checked.
- **Documentation voice:** present tense, declarative, specific, no emoji.

[AGENTS.md](AGENTS.md) holds the full rules for a change, for people and coding agents alike,
with the repository layout and every `make` target.
