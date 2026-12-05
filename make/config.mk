# Shared toolchain and component configuration. See make help-dev.

PYTHON_VERSION := $(shell cat .python-version)
PYTHON ?= $(shell for candidate in "$(VENV)/bin/python" python3.14 python3 python "$$($(UV) python find --no-project $(PYTHON_VERSION) 2>/dev/null)"; do if "$$candidate" -c 'import platform,sys; raise SystemExit(platform.python_version() != sys.argv[1])' "$(PYTHON_VERSION)" >/dev/null 2>&1; then command -v "$$candidate" || printf '%s\n' "$$candidate"; break; fi; done)
ARGS ?=
HUB ?=
VENV ?= .venv
LOCAL_BIN ?= $(HOME)/.local/bin
NPM ?= npm
UV ?= uv
LOCAL_CONSOLE_TESTS ?= tests/test_local_console.py tests/cli/test_cli_login.py tests/test_client_login_remote_command_shape.py tests/test_mac_cli_skill.py tests/test_env_config.py
IDE_DIR ?= ide
IDE_API_URL ?=
IDE_AUTH ?= auto
IDE_HANDOFF_FILE ?=
IDE_PROFILE ?=
IDE_FLEET ?=
IDE_HOST ?= 127.0.0.1
IDE_OPEN ?= 0
IDE_PORT ?= 5273
IDE_PACKAGE ?= dist/mac-ide-web.tar.gz
IDE_NODE_MODULES_STAMP := $(IDE_DIR)/node_modules/.package-lock.json
# The hub UI. `observe/` is the source, $(OBSERVE_BUNDLE) is the built tree the
# hub serves at /ui, and every gui target below drives exactly this pair --
# see docs/adr/0025-the-hub-ui-is-the-observability-console.md.
OBSERVE_DIR ?= observe
# Vite writes the console bundle straight into the Python package, so the
# hub's existing /ui/assets StaticFiles mount serves it with no api.py change.
OBSERVE_BUNDLE := src/mac/ui/console
OBSERVE_HOST ?= 127.0.0.1
OBSERVE_PORT ?= 5274
OBSERVE_NODE_MODULES_STAMP := $(OBSERVE_DIR)/node_modules/.package-lock.json
GUI_PACKAGE ?= dist/mac-hub-ui.tar.gz
DESKTOP_NODE_MODULES_STAMP := desktop/node_modules/.package-lock.json

# Console scripts declared in pyproject.toml [project.scripts]; keep in sync.
CONSOLE_SCRIPTS = mac mac-hermes mac-agent mac-firecrawl-gateway mac-webdav-server mac-evidence mac-openshell-supervisor mac-openshell-collector mac-git-askpass mac-router mac-pg-backup mac-schema-migrate
