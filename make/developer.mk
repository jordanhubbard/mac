# Specialist recipes and compatibility entry points. Included by Makefile;
# run them from the repository root with make <target>.

.PHONY: require-python require-npm require-uv \
	install install-cli install-gui uninstall uninstall-cli \
	build build-cli build-gui package package-cli package-gui publish \
	clean clean-cli clean-gui distclean run-gui \
	install-hooks release test coverage test-api test-cli test-local-console test-systemd-local-console test-ui test-schema-migrations cli-coverage lint lint-fix lint-local-console format-local-console \
	test-portfolio impact-map fault-replay sanity-test compatibility-test postgres-schema \
	docs docs-install docs-serve docs-test docs-build docs-check docs-accessibility docs-graph docs-lab docs-reference env-reference \
	ide-install ide-run ide-dev ide-check ide-build ide-preview ide-package \
	observe-build observe-run \
	desktop-install desktop-check desktop-package desktop-dist link-cli

# PYTHON is recursively expanded, so after `uv python install` below every later
# use of $(PYTHON) re-resolves and finds the freshly installed interpreter.
require-python:
	@if [ -z "$(PYTHON)" ]; then \
		if command -v "$(UV)" >/dev/null 2>&1; then \
			echo "Python $(PYTHON_VERSION) not found; installing it with uv" >&2; \
			"$(UV)" python install "$(PYTHON_VERSION)" || exit 127; \
		else \
			echo "Python $(PYTHON_VERSION) is required and uv is not installed: https://docs.astral.sh/uv/" >&2; \
			exit 127; \
		fi; \
	fi
	@if [ -z "$(PYTHON)" ] || ! "$(PYTHON)" -c 'import platform,sys; raise SystemExit(platform.python_version() != sys.argv[1])' "$(PYTHON_VERSION)"; then \
		echo "Python $(PYTHON_VERSION) is required but could not be located or installed" >&2; \
		exit 127; \
	fi

require-npm:
	@command -v "$(NPM)" >/dev/null 2>&1 || { \
		echo "npm is required to build or run the browser surfaces" >&2; \
		exit 127; \
	}

require-uv:
	@command -v "$(UV)" >/dev/null 2>&1 || { \
		echo "uv is required to build the Python wheel: https://docs.astral.sh/uv/" >&2; \
		exit 127; \
	}

# ---------------------------------------------------------------------------
# Component helpers behind the common lifecycle commands.
# ---------------------------------------------------------------------------


install-cli: require-python link-cli ## Create the Python environment and link MAC commands into ~/.local/bin.
	@echo "CLI installed from $(abspath $(VENV))"

install-gui: build-gui ## Install locked GUI dependencies and build the hub UI bundle.
	@echo "hub UI built into $(OBSERVE_BUNDLE) (the hub serves it at /ui; run locally with: make run-gui)"


build-cli: require-python require-uv ## Build the Python wheel into dist/.
	@mkdir -p dist
	rm -f dist/mac-*.whl
	$(UV) build --wheel
	@ls -1 dist/mac-*.whl

# The GUI this builds is the one the hub serves. `observe/`'s vite.config.ts
# writes into $(OBSERVE_BUNDLE) and api.py serves $(OBSERVE_BUNDLE)/index.html
# at /ui; tests/ui/test_hub_ui_is_one_tree.py fails if that stops being true.
build-gui: require-npm $(OBSERVE_NODE_MODULES_STAMP) ## Type-check and build the hub UI bundle served at /ui.
	cd $(OBSERVE_DIR) && $(NPM) run build
	@echo "built $(OBSERVE_BUNDLE) -- it is a committed artifact, so commit the diff"


package-cli: build-cli ## Verify the wheel's console-script entry points.
	@whl=$$(ls dist/mac-*.whl); \
		echo "verifying entry points in $$whl ..."; \
		entries=$$("$(PYTHON)" -c 'import sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); print(z.read(next(n for n in z.namelist() if n.endswith(".dist-info/entry_points.txt"))).decode())' "$$whl") || exit 1; \
		for s in $(CONSOLE_SCRIPTS); do \
			if printf '%s\n' "$$entries" | grep -q "^$$s = "; then \
				echo "  ok: $$s console script present"; \
			else \
				echo "  ERROR: $$s console script missing" >&2; exit 1; \
			fi; \
		done; \
		echo "packaged $$whl"

package-gui: build-gui ## Package the hub UI static bundle into dist/.
	@mkdir -p "$$(dirname "$(GUI_PACKAGE)")"
	tar -czf "$(GUI_PACKAGE)" -C "$(OBSERVE_BUNDLE)" .
	@echo "packaged hub UI web bundle: $(GUI_PACKAGE)"

# Backward-compatible name. This target packages locally; it does not upload.
publish: package-cli ## Backward-compatible alias for package-cli (does not upload).

# run-gui runs the deployed UI's own source tree. It used to run ide/, which
# the hub has never mounted, so `make run-gui` showed an application no
# operator could reach on a real fleet.
observe-run: require-npm $(OBSERVE_NODE_MODULES_STAMP) ## Run the hub UI (observability console) against a hub.
	@if [ -f "$$HOME/.mac/.env" ]; then set -a; . "$$HOME/.mac/.env"; set +a; fi; \
	hub="$${MAC_API_URL:-$(HUB)}"; \
	hub="$${hub:-http://127.0.0.1:8789}"; \
	printf '%s\n' \
		"hub UI (observability console) on http://$(OBSERVE_HOST):$(OBSERVE_PORT)" \
		"reading hub $$hub" \
		"same source tree the hub serves at $$hub/ui, built into $(OBSERVE_BUNDLE)"; \
	cd $(OBSERVE_DIR) && \
		MAC_API_URL="$$hub" \
		MAC_UI_PROXY_TOKEN="$${MAC_UI_PROXY_TOKEN:-$${MAC_DEPLOY_HUB_TOKEN:-$${MAC_API_TOKEN:-}}}" \
		$(NPM) run dev -- --host $(OBSERVE_HOST) --port $(OBSERVE_PORT)


clean-cli: ## Remove Python build, test, and wheel artifacts.
	rm -rf build htmlcov .pytest_cache .ruff_cache
	rm -rf __pycache__
	rm -f .coverage .coverage.* dist/mac-*.whl
	@find src tests scripts plugin -type d -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
	@find src tests scripts plugin -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete 2>/dev/null || true

# NB: $(OBSERVE_BUNDLE) is deliberately NOT removed by clean-gui -- it is a
# committed, shipped artifact, not a scratch build directory.
clean-gui: ## Remove hub UI, prototype, and legacy GUI build artifacts, but keep node_modules.
	rm -rf $(IDE_DIR)/dist desktop/dist
	rm -f "$(IDE_PACKAGE)" "$(GUI_PACKAGE)"



uninstall-cli: ## Remove only ~/.local/bin links that point into this checkout's venv.
	@for s in $(CONSOLE_SCRIPTS); do \
		path="$(LOCAL_BIN)/$$s"; \
		if [ -L "$$path" ]; then \
			target=$$(readlink "$$path" 2>/dev/null || true); \
			case "$$target" in "$(abspath $(VENV))"/*) rm -f "$$path"; echo "  removed $$path";; esac; \
		fi; \
	done

# ---------------------------------------------------------------------------
# Tool/bootstrap helpers.
# ---------------------------------------------------------------------------

$(VENV)/bin/mac: pyproject.toml scripts/bootstrap-project.py
	MAC_VENV="$(abspath $(VENV))" $(PYTHON) scripts/bootstrap-project.py

$(IDE_NODE_MODULES_STAMP): $(IDE_DIR)/package-lock.json
	cd $(IDE_DIR) && $(NPM) ci

$(OBSERVE_NODE_MODULES_STAMP): $(OBSERVE_DIR)/package-lock.json
	cd $(OBSERVE_DIR) && $(NPM) ci --no-audit --no-fund

$(DESKTOP_NODE_MODULES_STAMP): desktop/package-lock.json
	cd desktop && $(NPM) ci

install-hooks: ## Install the repository pre-push test gate.
	@mkdir -p .git/hooks
	@if [ -f .git/hooks/pre-push ] && ! cmp -s scripts/pre-push .git/hooks/pre-push; then \
		if grep -q '^# Pre-push regression gate\. Install via: make install-hooks$$' .git/hooks/pre-push; then \
			echo "updating the existing MAC-managed pre-push hook"; \
		else \
			echo "refusing to overwrite an existing custom .git/hooks/pre-push" >&2; \
			echo "merge scripts/pre-push into it manually, or remove it and rerun make install-hooks" >&2; \
			exit 1; \
		fi; \
	fi
	cp -f scripts/pre-push .git/hooks/pre-push
	chmod +x .git/hooks/pre-push
	@echo "pre-push hook installed"

link-cli: $(VENV)/bin/mac ## Link this checkout's console scripts into ~/.local/bin.
	@mkdir -p "$(LOCAL_BIN)"
	@linked=0; for s in $(CONSOLE_SCRIPTS); do \
		if [ -x "$(VENV)/bin/$$s" ]; then \
			ln -sf "$(abspath $(VENV))/bin/$$s" "$(LOCAL_BIN)/$$s" && echo "  linked $(LOCAL_BIN)/$$s"; \
			linked=$$((linked+1)); \
		fi; \
	done; \
	if [ "$$linked" = 0 ]; then \
		echo "  no console scripts in $(VENV)/bin; run 'make install-cli'" >&2; exit 1; \
	fi
	@case ":$$PATH:" in *":$(LOCAL_BIN):"*) ;; *) echo "  NOTE: add $(LOCAL_BIN) to PATH (for example in ~/.bashrc)";; esac

release: ## Create a tagged GitHub release (RELEASE_DOCS=dir).
	@if [ -z "$(RELEASE_DOCS)" ]; then echo "usage: make release RELEASE_DOCS=docs/presentation/<release-dir> [BUMP=patch]"; exit 2; fi
	scripts/release.sh $(BUMP) --docs-dir "$(RELEASE_DOCS)"

# ---------------------------------------------------------------------------
# Tests and quality gates.
# ---------------------------------------------------------------------------


coverage: ## Run the canonical statement/branch/subprocess coverage gate.
	scripts/run-contract-tests.sh

# IMPACT_MAP_ARGS, not ARGS: sanity-test forwards ARGS to the runner (--base).
IMPACT_MAP_ARGS ?= --check

test-portfolio: ## Measure per-test contribution and rebuild the committed impact map.
	MAC_TEST_PORTFOLIO=1 MAC_TEST_REBUILD_MAP=1 scripts/run-contract-tests.sh

impact-map: require-uv ## Check the committed impact map (IMPACT_MAP_ARGS=--write to regenerate).
	$(UV) run --extra dev python scripts/build-test-impact-map.py $(IMPACT_MAP_ARGS)

fault-replay: ## Prove historical probes pass now and fail before their fixes.
	uv run --extra dev python scripts/fault-replay.py

sanity-test: impact-map ## Run affected tests + public/process canaries, fail closed to full.
	MAC_IMPACT_MAP_CHECKED=1 scripts/run-sanity-tests.sh $(ARGS)

compatibility-test: ## Run the secondary-version public/process compatibility slice.
	scripts/run-compatibility-tests.sh

test-api: ## Run API-marked tests.
	uv run --extra dev pytest -q -m api tests/

test-cli: ## Run CLI-marked tests.
	uv run --extra dev pytest -q -m cli tests/

test-local-console: ## Run local-console enrollment and SSH login regressions.
	@export MAC_TEST_PG_PORT="$${MAC_TEST_PG_PORT:-$$((56000 + $$$$ % 9000))}"; \
		export MAC_TEST_PG_CONTAINER="$${MAC_TEST_PG_CONTAINER:-mac-test-postgres-local-console-$$$$}"; \
		trap 'docker rm -f "$$MAC_TEST_PG_CONTAINER" >/dev/null 2>&1 || true' EXIT; \
		eval "$$(scripts/start-test-postgres.sh)" && \
		uv run --extra dev pytest -q $(LOCAL_CONSOLE_TESTS)

test-systemd-local-console: ## Run the packaged systemd local-console contract.
	@$(MAKE) test-local-console LOCAL_CONSOLE_TESTS='tests/test_local_console.py::test_systemd_unit_sets_safe_socket_default_before_operator_environment'

test-ui: require-npm $(IDE_NODE_MODULES_STAMP) ## Run API UI contracts, Fleet IDE browser tests and console unit tests.
	uv run --extra dev pytest -q -m ui tests/
	cd $(IDE_DIR) && $(NPM) run test:ui
	cd $(OBSERVE_DIR) && $(NPM) ci --no-audit --no-fund && $(NPM) run typecheck && $(NPM) test

SCHEMA_MIGRATION_TESTS ?= tests/test_schema_migrations.py \
	tests/test_schema_migrations_live.py tests/test_store_factory.py \
	tests/test_postgres_schema.py \
	tests/test_pg_backup.py

test-schema-migrations: postgres-schema ## Run focused live-Postgres schema migration authority tests.
	@export MAC_TEST_PG_PORT="$${MAC_TEST_PG_PORT:-$$((56000 + $$$$ % 9000))}"; \
		export MAC_TEST_PG_CONTAINER="$${MAC_TEST_PG_CONTAINER:-mac-test-postgres-schema-$$$$}"; \
		trap 'docker rm -f "$$MAC_TEST_PG_CONTAINER" >/dev/null 2>&1 || true' EXIT; \
		eval "$$(scripts/start-test-postgres.sh)" && \
		uv run --extra dev pytest -q $(SCHEMA_MIGRATION_TESTS)

postgres-schema: require-uv ## Check or regenerate schema.sql from ordered migrations.
	$(UV) run --extra postgres python scripts/generate-postgres-schema.py $(ARGS)

observe-build: require-npm ## Backward-compatible alias for build-gui (rebuild the hub UI bundle).
	cd $(OBSERVE_DIR) && $(NPM) ci --no-audit --no-fund && $(NPM) run build

cli-coverage: ## Print CLI subcommand coverage.
	@$(VENV)/bin/python scripts/cli-coverage.py


lint-fix: ## Apply the same Ruff lint autofixes and formatting that lint reports.
	@scripts/run-lint.sh --fix

lint-local-console: ## Check local-console Python changes and new-file formatting.
	@uv run --with ruff ruff check src/mac/local_console.py src/mac/client_login.py \
		src/mac/api.py src/mac/client_principals.py tests/test_local_console.py \
		tests/cli/test_cli_login.py scripts/generate-env-config-registry.py
	@uv run --with ruff ruff check --ignore F821 src/mac/cli.py
	@uv run --with ruff ruff format --check src/mac/local_console.py tests/test_local_console.py

format-local-console: ## Format newly added local-console Python files.
	@uv run --with ruff ruff format src/mac/local_console.py tests/test_local_console.py

# ---------------------------------------------------------------------------
# Production documentation book.
# ---------------------------------------------------------------------------


docs-install: require-python require-uv ## Install the locked documentation toolchain.
	$(UV) sync --extra docs --extra postgres

docs-serve: docs-install ## Preview the documentation site with live reload.
	$(UV) run --extra docs --extra postgres mkdocs serve --dev-addr 127.0.0.1:8000

docs-test: docs-install ## Execute every published shell example hermetically.
	@mkdir -p build
	$(UV) run --extra docs --extra postgres python scripts/test-docs.py --receipt build/docs-example-receipt.json

docs-reference: docs-install ## Regenerate CLI and OpenAPI reference pages.
	@eval "$$(scripts/start-test-postgres.sh)" && \
		$(UV) run --extra docs --extra postgres python scripts/generate-docs-reference.py --write

env-reference: require-uv ## Regenerate the environment registry and operator reference.
	$(UV) run python scripts/generate-env-config-registry.py $(ARGS)

docs-build: docs-install ## Build strict production HTML.
	@eval "$$(scripts/start-test-postgres.sh)" && \
		$(UV) run --extra docs --extra postgres python scripts/generate-docs-reference.py --check
	$(UV) run --extra docs --extra postgres mkdocs build --strict --site-dir build/docs-site

docs-accessibility: ## Validate documentation links, image alt text, and nav/redirect targets.
	$(UV) run --extra docs --extra postgres python scripts/check-docs-accessibility.py

docs-graph: ## Prove every current doc is reachable from README.md (no orphans, broken links, or inventory gaps).
	$(PYTHON) scripts/check-docs-graph.py

docs-check: docs-test docs-accessibility docs-graph docs-build ## Run executable examples, accessibility/link, docs-graph reachability, reference drift, and strict HTML gates.

docs-lab: docs-install ## Execute one chapter in the isolated docs lab (CHAPTER=1..18).
	@test -n "$(CHAPTER)" || { echo "usage: make docs-lab CHAPTER=1" >&2; exit 2; }
	$(UV) run --extra docs python scripts/test-docs.py --chapter "$(CHAPTER)" --verbose

# ---------------------------------------------------------------------------
# Fleet IDE prototype (ide/). NOT the hub UI: no hub mounts this bundle, and
# `make install`/`make build` do not produce it. These targets exist so the
# prototype stays runnable and type-checked locally; see ide/README.md and
# docs/adr/0025-the-hub-ui-is-the-observability-console.md.
# ---------------------------------------------------------------------------

ide-install: require-npm $(IDE_NODE_MODULES_STAMP) ## Install locked Fleet IDE prototype dependencies.

ide-run ide-dev: require-python require-npm $(IDE_NODE_MODULES_STAMP) ## Run the unshipped Fleet IDE prototype development server.
	@set -a; \
	if [ -f "$$HOME/.mac/.env" ]; then set -a; . "$$HOME/.mac/.env"; set +a; fi; \
	PYTHONPATH="$(abspath src)" \
	IDE_DIR="$(abspath $(IDE_DIR))" \
	IDE_API_URL="$(IDE_API_URL)" \
	IDE_AUTH="$(IDE_AUTH)" \
	IDE_HANDOFF_FILE="$(IDE_HANDOFF_FILE)" \
	IDE_PROFILE="$(IDE_PROFILE)" \
	IDE_FLEET="$(IDE_FLEET)" \
	IDE_HOST="$(IDE_HOST)" \
	IDE_OPEN="$(IDE_OPEN)" \
	IDE_PORT="$(IDE_PORT)" \
	NPM="$(NPM)" \
	"$(PYTHON)" -m mac.ide_launcher

ide-check: require-npm $(IDE_NODE_MODULES_STAMP) ## Type-check the Fleet IDE prototype.
	cd $(IDE_DIR) && $(NPM) run typecheck

ide-build: require-npm $(IDE_NODE_MODULES_STAMP) ## Build the Fleet IDE prototype bundle into ide/dist.
	cd $(IDE_DIR) && $(NPM) run build

ide-preview: ide-build ## Preview the Fleet IDE prototype bundle.
	cd $(IDE_DIR) && $(NPM) run preview -- --host $(IDE_HOST) --port $(IDE_PORT)

ide-package: ide-build ## Package the Fleet IDE prototype bundle into dist/ (no hub serves it).
	@mkdir -p "$$(dirname "$(IDE_PACKAGE)")"
	tar -czf "$(IDE_PACKAGE)" -C "$(IDE_DIR)/dist" .
	@echo "packaged Fleet IDE prototype bundle: $(IDE_PACKAGE)"

# Legacy Electron dashboard wrapper. It is not part of install/build, and
# neither is the ide/ prototype it renders. Keep these explicit until a
# decision is taken on the prototype itself.
desktop-install: require-npm $(DESKTOP_NODE_MODULES_STAMP) ## Install legacy desktop-wrapper dependencies.

desktop-check: require-npm $(DESKTOP_NODE_MODULES_STAMP) ## Syntax-check the legacy desktop wrapper.
	cd desktop && $(NPM) run check

desktop-package: require-npm $(DESKTOP_NODE_MODULES_STAMP) ## Build an unpacked legacy desktop wrapper.
	cd desktop && $(NPM) run package

desktop-dist: require-npm $(DESKTOP_NODE_MODULES_STAMP) ## Build legacy desktop installer artifacts.
	cd desktop && $(NPM) run dist
