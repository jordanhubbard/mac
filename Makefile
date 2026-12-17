# Common contributor commands. Specialist recipes live in make/developer.mk;
# existing target spellings remain available for scripts and focused workflows.
.DEFAULT_GOAL := help

include make/config.mk

.PHONY: help help-dev install uninstall build package run-gui test lint clean distclean docs

help: ## Show the common commands.
	@printf '%s\n' \
		'MAC local development and client commands' \
		'Install prerequisites: Python $(PYTHON_VERSION), git, gh, and npm.' \
		'Install, build and test targets require uv.' \
		''
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_.-]+:.*## / {printf "  make %-12s %s\n", $$1, $$2}' Makefile

help-dev: ## List specialist commands and compatibility entry points.
	@printf '%s\n' 'Specialist commands (run from the repository root):' ''
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_.-]+:.*## / {printf "  make %-22s %s\n", $$1, $$2}' make/developer.mk

install: install-cli install-gui ## Install the CLI and build the hub UI from this checkout.
	@printf '%s\n' \
		'Installed MAC CLI + hub UI.' \
		'  CLI:  mac --help' \
		'  GUI:  open <hub>/ui, or run it locally with: make run-gui'

uninstall: uninstall-cli clean-gui ## Remove checkout-linked CLI commands and generated GUI files.

build: build-cli build-gui ## Build both the CLI wheel and the hub UI bundle.
	@echo "built CLI wheel + hub UI bundle"

package: package-cli package-gui ## Produce verified CLI and hub UI distribution artifacts.
	@echo "packaged CLI wheel + hub UI web bundle"

test: ## Run the mandatory hermetic contract test suite.
	scripts/run-contract-tests.sh

lint: ## Diagnose: Ruff lint + format check (same tools lint-fix applies).
	@scripts/run-lint.sh

clean: clean-cli clean-gui ## Remove generated artifacts while preserving installed dependencies.
	@rmdir dist 2>/dev/null || true
	@echo "removed generated build artifacts"

distclean: clean uninstall-cli ## Remove generated artifacts and all locally installed dependencies.
	rm -rf "$(VENV)" "$(IDE_DIR)/node_modules" "$(OBSERVE_DIR)/node_modules" desktop/node_modules
	@echo "removed local Python and JavaScript dependency environments"

docs: docs-check ## Build and verify the complete production documentation book.

run-gui: observe-run ## Run the hub UI: the observability console the hub serves at /ui.

include make/developer.mk
