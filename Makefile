# Run `make` or `make help` to list targets.
.PHONY: help setup lint format test test-groups test-fast test-deep ui docs docs-serve docs-check check clean dist apps

help:
	@echo "Recce development targets:"
	@echo ""
	@echo "  make setup        uv sync --all-groups (creates .venv); npm ci for the Studio UI"
	@echo "  make lint         ruff check + ruff format --check"
	@echo "  make format       ruff format + ruff check --fix"
	@echo "  make test         pytest, one test after another"
	@echo "  make test-groups  every test, in groups side by side (what make check runs)"
	@echo "  make test-fast    pytest without the long sweeps (CI's first job)"
	@echo "  make test-deep    the long sweeps of storage moves and intake recovery (CI's second job)"
	@echo "  make ui           Studio UI: svelte-check + node --test, and the desktop app's node --test"
	@echo "  make docs         mkdocs build --strict into site/"
	@echo "  make docs-serve   live-reload docs at http://127.0.0.1:8000"
	@echo "  make docs-check   scripts/check_docs.sh (links, voice, artifact rules, data leaks)"
	@echo "  make check        lint + test + ui + docs + docs-check (the full local gate)"
	@echo "  make dist         the agent and server builds a Studio serves: Python and wheels per platform"
	@echo "  make apps         fetch the desktop apps GitHub last built (Mac, Linux) into dist/apps/"
	@echo "  make clean        remove caches and build output"

setup:
	uv sync --all-groups
	npm --prefix apps/studio ci --no-audit --no-fund
	@echo "setup: PASS"

lint:
	uv run ruff check
	uv run ruff format --check
	@echo "lint: PASS"

format:
	uv run ruff format
	uv run ruff check --fix
	@echo "format: DONE"

test:
	uv run pytest
	@echo "test: PASS"

# Every test, in groups side by side: what `make check` runs.
test-groups:
	uv run python scripts/test_groups.py
	@echo "test-groups: PASS"

test-fast:
	uv run pytest -m "not deep"
	@echo "test-fast: PASS"

test-deep:
	uv run pytest -m deep
	@echo "test-deep: PASS"

ui:
	npm --prefix apps/studio run check
	npm --prefix apps/studio test
	npm --prefix apps/desktop test
	@echo "ui: PASS"

docs:
	uv run mkdocs build --strict
	@echo "docs: PASS"

docs-serve:
	uv run mkdocs serve

docs-check:
	./scripts/check_docs.sh
	@echo "docs-check: PASS"

# Each step runs even if an earlier one failed, so one run shows every red gate.
check:
	@fail=0; \
	for t in lint test-groups ui docs docs-check; do \
	  echo "==> make $$t"; \
	  $(MAKE) --no-print-directory $$t || { echo "==> $$t: FAIL"; fail=1; }; \
	done; \
	echo ""; \
	if [ $$fail -eq 0 ]; then echo "CHECK: PASS"; else echo "CHECK: FAIL"; exit 1; fi

# What a Studio ships to its render nodes (RFC-0020, install), so a node downloads nothing from
# outside: this Recce as a wheel, and per platform a standalone Python and every wheel it needs
# (scripts/dist_platforms.py; downloads kept in dist/.cache), with a manifest of every file's sha256.
# dist/server is the same for a Recce server on its own machine, without what renders.
dist:
	rm -rf dist/agent && mkdir -p dist/agent
	uv build --wheel --out-dir dist/agent
	uv run --with pip python scripts/dist_platforms.py dist/agent
	cp scripts/install-agent.sh dist/agent/agent.sh
	uv run python scripts/dist_manifest.py dist/agent
	rm -rf dist/server && mkdir -p dist/server
	cp dist/agent/recon-*.whl dist/server/
	uv run --with pip python scripts/dist_platforms.py dist/server --package server
	cp scripts/install-server.sh dist/server/server.sh
	uv run python scripts/dist_manifest.py dist/server
	@echo "dist: DONE"

# The packages of the newest green run of the packages workflow, to hand to someone: the Mac .dmg,
# the Linux .deb and .tar.gz. `RUN=<id>` takes another run. Needs `gh`, signed in.
apps:
	@run=$${RUN:-$$(gh run list --workflow packages --status success --limit 1 --json databaseId --jq '.[0].databaseId')}; \
	test -n "$$run" || { echo "apps: no green run of the packages workflow"; exit 1; }; \
	rm -rf dist/apps && mkdir -p dist/apps && gh run download "$$run" --dir dist/apps && \
	gh run view "$$run" --json headSha,headBranch,createdAt --jq '"apps: run '"$$run"' of \(.headBranch) at \(.headSha[0:12]), \(.createdAt)"' | tee dist/apps/BUILD.txt
	@ls -lh dist/apps/*/

clean:
	rm -rf site build dist .pytest_cache .pytest-tmp .ruff_cache .coverage htmlcov
	find . -name __pycache__ -type d -not -path './.venv/*' -prune -exec rm -rf {} +
	@echo "clean: DONE"
