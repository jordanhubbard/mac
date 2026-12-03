#!/usr/bin/env python3
"""Generate the durable MAC_* environment registry and operator reference.

The scanner only records literal MAC_* names in repository-owned runtime,
deployment, and automation sources.  It never reads environment values.  The
JSON output is the runtime source of truth consumed by ``mac.env_config``; the
Markdown output is an operator view generated from exactly the same records.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

# The fleet-scoped credential contract is authored in mac.fleet_env; import
# its data so this doc can never drift from the code.  Add ``src`` to the
# import path so the generator stays runnable from a bare checkout, and keep
# the import side-effect-free (fleet_env never reads the environment on
# import).
_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
from mac.fleet_env import FLEET_SCOPED_VARS, scoped_var  # noqa: E402
from mac.credential_aliases import CANONICAL_CREDENTIALS  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "src/mac/data/env_config_registry.json"
REFERENCE = ROOT / "docs/env-config-reference.md"
NAME_RE = re.compile(r"\bMAC_[A-Z][A-Z0-9_]*\b")
SOURCE_ROOTS = (ROOT / "src/mac", ROOT / "deploy", ROOT / "scripts")
SOURCE_SUFFIXES = {".py", ".sh", ".yaml", ".yml", ".toml", ".conf", ".service"}

FAMILIES = (
    ("MAC_SEMANTIC_RETRY_", "semantic-retry"),
    ("MAC_REPOSITORY_REF_RECONCILER_", "repository-lifecycle"),
    ("MAC_CODING_ROUTE_", "coding-route"),
    ("MAC_CODING_AGENT_", "coding-agent-auth"),
    ("MAC_CLIENT_PRINCIPALS_", "client-auth"),
    ("MAC_LOCAL_CONSOLE_", "client-auth"),
    ("MAC_DEPLOY_ROUTER_", "deploy-router"),
    ("MAC_DEPLOY_AGENT_GEN_", "deploy-agent-generation"),
    ("MAC_DEPLOY_", "deployment"),
    ("MAC_REVIEW_", "review"),
    ("MAC_NOTIFIER_", "notifier"),
    ("MAC_EVIDENCE_", "evidence"),
    ("MAC_OPENSHELL_", "openshell-sandbox"),
    ("MAC_SANDBOX_", "openshell-sandbox"),
    ("MAC_WORKER_", "worker"),
    ("MAC_TASK_REPO_", "task-repository"),
    ("MAC_TASK_", "task-execution"),
    ("MAC_ROUTER_", "router"),
    ("MAC_HERMES_", "hermes-runtime"),
    ("MAC_FIRECRAWL_", "firecrawl-gateway"),
    ("MAC_QDRANT_", "qdrant-memory"),
    ("MAC_TOKENHUB_", "tokenhub-legacy"),
    ("MAC_WEBDAV_", "webdav-publish"),
    ("MAC_PUBLISH_", "publication"),
    ("MAC_MEMORY_", "memory"),
    ("MAC_AGENT_", "agent"),
    ("MAC_HUB_", "hub"),
    ("MAC_API_", "api-auth"),
    ("MAC_GITHUB_", "github-ingest"),
)

BOOL_MARKERS = (
    "_ENABLED",
    "_REQUIRED",
    "_ALLOW_",
    "_AUTO_",
    "_DRY_RUN",
    "_KEEP",
    "_REBUILD_",
    "_VALIDATE_",
    "_VERBOSE_",
    "_ROTATE_",
    "_REQUIRE_",
    "_UPLOAD_",
    "_RECONCILE_",
    "_REJECT_",
    "_PREFER_",
)
BOOL_SUFFIXES = ("_OK", "_GC", "_INSTALL", "_MANAGE", "_TRUSTED", "_FATAL")
INT_SUFFIXES = (
    "_SECONDS",
    "_PORT",
    "_LIMIT",
    "_BYTES",
    "_DIM",
    "_ATTEMPTS",
    "_THRESHOLD",
    "_SIZE",
    "_MAX",
    "_TIMEOUT",
    "_INTERVAL",
    "_CONCURRENCY",
    "_TTL",
    "_FLOOR",
    "_AGE",
    "_COUNT",
    "_RETRIES",
)
RETIRED = {
    "MAC_BEADS_BRIDGE_HUB_AGENT",
    "MAC_WORKER_DEPLOY_GENERATION",
    "MAC_WORKER_DEPLOY_BARRIER_FILE",
    "MAC_WORKER_DEPLOY_BARRIER_MAX_AGE_SECONDS",
}
CONSUMER_DEFAULTS = {
    "MAC_SEMANTIC_RETRY_BASE_SECONDS": "15",
    "MAC_SEMANTIC_RETRY_CAP_SECONDS": "300",
    "MAC_HUB_VERIFY_PROFILE": "default",
    # The contract runner deliberately bounds its default. Operators may still
    # request ``auto`` or another explicit worker count for a qualified host.
    "MAC_TEST_JOBS": "2",
    "MAC_LANDING_MAX_ATTEMPTS": "8",
    "MAC_LANDING_DEADLINE_SECONDS": "86400",
    "MAC_CODING_MODELS": "gpt-5.6-sol",
    "MAC_CODING_DEFAULT_MODEL": "gpt-5.6-sol",
    "MAC_CODING_AGENTS": "opencode",
}
# Descriptions an operator cannot derive from the variable name. The generated
# sentence is fine for a setting whose name says what it does; an escape hatch
# needs its default, its blast radius, and the one case for turning it on.
CURATED_DESCRIPTIONS = {
    "MAC_ROUTER_RESPONSES_PROVIDER": (
        "Router setting: comma-separated, ordered names of the `MAC_ROUTER_PROVIDERS` entries "
        "that serve `POST /v1/responses` (Codex's OpenAI Responses API). Default: every enabled "
        "provider whose base URL is on `api.openai.com`, by priority. With none, the route is "
        "not mounted (404) and the executor's preflight moves on to the next coding CLI."
    ),
    "MAC_CODEX_MODEL": (
        "Core setting: the router model Codex runs on when a task does not pin one with "
        "`MAC_TASK_MODEL`. Defaults to the fleet's coding model."
    ),
    "MAC_CODING_AGENTS": (
        "Hub setting: the fleet's ordered list of coding CLIs (comma-separated; known: "
        "`opencode`, `claude`, `codex`; default `opencode`). The hub projects it into every assignment "
        "and returns it on every heartbeat, so workers inherit it. The executor runs the first "
        "CLI that works on that host and moves to the next only on a structured route failure "
        "(binary missing, no hub token, failed in-sandbox preflight, or an auth, rate-limit or "
        "upstream failure the hub router recorded for that CLI's route). On a worker it is read "
        "only when the hub has issued no list, and is reported as a local override."
    ),
    "MAC_TASK_CODING_AGENTS": (
        "Set by the worker for each task run, never by an operator: the hub's ordered "
        "coding-CLI list from the task's assignment."
    ),
    "MAC_HUB_CODING_AGENTS": (
        "Set by the worker from each heartbeat response, never by an operator: the hub's "
        "ordered coding-CLI list, used for the worker's own route probes and status report."
    ),
    "MAC_ACTIVE_CODING_AGENT": (
        "Set by the executor for one run, never by an operator: the coding CLI it chose "
        "from the list."
    ),
    "MAC_CODING_AGENT": (
        "Deprecated. `off` (or `none`, `0`) still disables the coding route so the executor "
        "fails closed. A CLI name is honoured only when no `MAC_CODING_AGENTS` list exists "
        "anywhere, and is reported as deprecated: set the ordered list on the hub instead."
    ),
    "MAC_CLAUDE_MODEL": (
        "Hub setting, inherited by workers with the coding-CLI list: the model Claude Code "
        "runs on through the hub's `/v1/messages` (default `claude-opus-4-8`). A task pin "
        "that names a Claude model wins."
    ),
    "MAC_JUDGE_MODEL": (
        "Hub setting, inherited by workers with the coding-CLI list: the model the "
        "independent judge uses through the hub router (default `claude-opus-4-8`). "
        "If it is unavailable, tasks proceed unjudged and one human report is filed per "
        "model and failure class."
    ),
    "MAC_CODING_MODELS": (
        "Comma-separated logical model names the generated opencode config declares under "
        "its one provider, `machub` (the hub router at `$MAC_HUB_URL/v1`). Each must be a "
        "model the hub's `MAC_ROUTER_PROVIDERS` aliases. The task's own model is always added."
    ),
    "MAC_CODING_DEFAULT_MODEL": (
        "Logical router model opencode runs on (`--model machub/<name>`) when the task does "
        "not pin one with `MAC_TASK_MODEL`."
    ),
    "MAC_INFERENCE_TOKEN": (
        "Set by the executor inside the task sandbox, never by an operator: a per-task "
        "token bound to the worker's agent that may call only POST /v1/chat/completions "
        "and /v1/embeddings. It expires after 6 hours and is revoked when the task ends. "
        "The worker token never enters the sandbox."
    ),
    "MAC_LANDING_MAX_ATTEMPTS": (
        "Landing attempts (publication retries, unavailable hub verifies) a task may spend "
        "between review and landing before it moves to BLOCKED with "
        "`landing_budget_exhausted`. Attempts back off from 5 to 60 minutes."
    ),
    "MAC_LANDING_DEADLINE_SECONDS": (
        "Wall-clock deadline, from the first landing attempt, for every review/landing wait "
        "(reviewer, hub verify, publication target/evidence, checks pending, release "
        "barrier). Past it the task moves to BLOCKED with `landing_budget_exhausted`."
    ),
    "MAC_HUB_VERIFY_VM_CONFIG": "Private controller configuration for explicitly allowlisted repositories verified in disposable dedicated KVM guests; other repositories retain OpenShell verification.",
    "MAC_HUB_VERIFY_PROFILE": (
        "Shared hub and Linux OpenShell worker verifier resource profile. Unset, empty or `default` preserves "
        "driver defaults. `bounded-tmpfs` requests 12 CPUs, 32 GiB memory, an 8 GiB "
        "sandbox-local Docker tmpfs for PostgreSQL and 8 MAC pytest workers. "
        "Repository fixture scratch uses a separate sandbox-local directory so fixture "
        "copies cannot fill the database mount. Requires a writable "
        "Linux tmpfs proof before repository code runs; unsupported profiles fail closed. "
        "Configure on each hub/worker process. Applies at sandbox create and fresh worker verification exec, "
        "including separate read-only verifiers; existing sandbox resources remain unchanged. "
        "Conflicting worker create resource overrides are rejected."
    ),
    "MAC_NETWORK_PROVIDER": (
        "Fleet overlay: `tailscale`, `headscale`, or `none`. When `tailscale` "
        "or `headscale`, the hub process refuses to listen on `0.0.0.0` / LAN / "
        "public addresses and binds loopback plus the Tailscale IPv4 instead. "
        "Not a host firewall by itself; it is the listen-address policy that "
        "makes the overlay the only worker path. Unset means no mesh bind "
        "policy (container/dev)."
    ),
    "MAC_MDNS_ADVERTISE": (
        "Publish `_mac._tcp` (PTR, SRV, and TXT only) so WebMux can find this hub. "
        "Unset is on for the production hub and off under pytest. `0`, `false`, `no`, "
        "or `off` disables publication. avahi or Bonjour keeps the hostname; this "
        "process does not answer A/AAAA."
    ),
    "MAC_MDNS_TLS": (
        "Set `1`, `true`, `yes`, or `on` when the hub port itself is TLS, so the "
        "`_mac._tcp` text record says `tls=1`. Unset means `tls=0` because the hub "
        "listener is plain HTTP."
    ),
}


def family_for(name: str) -> str:
    for prefix, family in FAMILIES:
        if name.startswith(prefix):
            return family
    return "core"


# Names whose on/off values are not visible in the usual suffixes.
EXPLICIT_TYPES = {
    "MAC_MDNS_ADVERTISE": "bool",
    "MAC_MDNS_TLS": "bool",
}


def type_for(name: str) -> str:
    explicit = EXPLICIT_TYPES.get(name)
    if explicit:
        return explicit
    if name.endswith(INT_SUFFIXES):
        return "int"
    if any(marker in name for marker in BOOL_MARKERS) or name.endswith(BOOL_SUFFIXES):
        return "bool"
    return "str"


def description_for(name: str, family: str, retired: bool) -> str:
    if retired:
        return "Retired beads bridge selector; ignored by current hub-agent resolution."
    curated = CURATED_DESCRIPTIONS.get(name)
    if curated:
        return curated
    words = name.removeprefix("MAC_").lower().replace("_", " ")
    return f"{family.replace('-', ' ').title()} setting: {words}."


def source_files() -> list[Path]:
    files: list[Path] = []
    for root in SOURCE_ROOTS:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in SOURCE_SUFFIXES:
                continue
            if path == Path(__file__) or "__pycache__" in path.parts:
                continue
            files.append(path)
    return sorted(files)


def build_records() -> list[dict[str, object]]:
    locations: dict[str, set[str]] = {}
    for path in source_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix == ".py":
            try:
                tree = ast.parse(text, filename=str(path))
                fragments = [
                    node.value
                    for node in ast.walk(tree)
                    if isinstance(node, ast.Constant) and isinstance(node.value, str)
                ]
            except SyntaxError:
                fragments = []
        else:
            fragments = [text]
        for name in {match for fragment in fragments for match in NAME_RE.findall(fragment)}:
            # Prefix fragments are template mechanics, not environment keys.
            if name.endswith("_"):
                continue
            locations.setdefault(name, set()).add(str(path.relative_to(ROOT)))
    records = []
    for name in sorted(locations):
        family = family_for(name)
        retired = name in RETIRED
        records.append(
            {
                "name": name,
                "type": type_for(name),
                "default": CONSUMER_DEFAULTS.get(name),
                "family": family,
                "description": description_for(name, family, retired),
                "retired": retired,
                "sources": sorted(locations[name]),
            }
        )
    return records


def fleet_scoped_precedence_lines() -> list[str]:
    """Render the fleet-scoped credential precedence section.

    Every fact here is sourced from :mod:`mac.fleet_env` (the base variable
    set and the scoped-name construction) so the operator doc can never drift
    from the resolver in ``src/mac/fleet_env.py``.
    """
    example_fleet = "example-fleet"
    lines = [
        "## Fleet-scoped credential precedence",
        "",
        "Credential-bearing variables that would otherwise collide when one "
        "workstation joins more than one fleet are resolved by "
        "`mac.fleet_env.resolve`, which understands a *scoped* form in addition "
        "to the legacy flat name.",
        "",
        "### Scoped naming rule",
        "",
        "Each fleet-scoped variable has the form `BASE_NAME__<FLEET>`, where "
        "`<FLEET>` is the active fleet name normalized to an env-var suffix: "
        "uppercased, with every run of non-alphanumeric characters replaced by "
        "a single `_` and leading/trailing `_` stripped. For example, fleet "
        "`%s` yields suffix `%s`, so `MAC_API_TOKEN` scopes to "
        "`%s`."
        % (
            example_fleet,
            scoped_var("X", example_fleet).split("__", 1)[1],
            scoped_var("MAC_API_TOKEN", example_fleet),
        ),
        "",
        "### Resolution order",
        "",
        "For a fleet-scoped base variable, `resolve` looks up values in this "
        "order and returns the first that is set:",
        "",
        "1. **Scoped form wins.** `BASE_NAME__<FLEET>`, where the fleet comes "
        "from the explicit `fleet` argument (e.g. CLI `--fleet`) or, when that "
        "is absent, the `MAC_FLEET` environment variable.",
        "2. **Legacy flat form.** `BASE_NAME`, used only when no scoped value is "
        "present (or no active fleet is known).",
        "",
        "When a fleet-scoped variable is read via its legacy flat name, "
        "`resolve` emits a one-time deprecation warning per `(variable, fleet)` "
        "and points operators at the scoped form. Run "
        "`mac admin config migrate-env-namespace` to append scoped variants of the "
        "flat credentials in your env file and retire the collision.",
        "",
        "### Fleet-scoped base variables",
        "",
        "| Base variable | Example scoped form |",
        "| --- | --- |",
    ]
    for name in sorted(FLEET_SCOPED_VARS):
        lines.append("| `%s` | `%s` |" % (name, scoped_var(name, example_fleet)))
    lines.append("")
    return lines


def canonical_credential_lines() -> list[str]:
    lines = [
        "## Canonical host credential variables",
        "",
        "Host services read only these canonical names after `python -m "
        "mac.credential_aliases --convert` rewrites `~/.mac/mac.env`. The converter "
        "backs up changed files, refuses conflicting values, and is idempotent.",
        "",
        "| Canonical variable | Credential |",
        "| --- | --- |",
    ]
    for name, purpose in CANONICAL_CREDENTIALS.items():
        lines.append("| `%s` | %s |" % (name, purpose))
    lines.extend(
        [
            "",
            "Fleet selection is separate: operator clients may select `--fleet` or "
            "`MAC_FLEET` and use `MAC_API_TOKEN__<FLEET>` alongside the corresponding "
            "entry in `~/.mac/fleets.yaml`. That multi-fleet client feature is not a "
            "host credential alias and is intentionally retained.",
            "",
        ]
    )
    return lines


def render_reference(records: list[dict[str, object]]) -> str:
    lines = [
        "# MAC environment configuration reference",
        "",
        "Generated by `scripts/generate-env-config-registry.py`. Do not edit by hand.",
        "Defaults shown as `consumer-defined` are intentionally owned by the calling subsystem; the registry does not invent a second default.",
        "",
        "| Variable | Type | Default | Family | Description |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in records:
        default = item["default"] if item["default"] is not None else "consumer-defined"
        lines.append(
            "| `{name}` | {type} | {default} | {family} | {description} |".format(
                name=item["name"],
                type=item["type"],
                default=default,
                family=item["family"],
                description=item["description"],
            )
        )
    lines.extend(
        [
            "",
            "## Environment variable precedence",
            "",
            "MAC resolves each `MAC_*` variable according to a three-level contract:",
            "",
            "1. **Process environment wins.** A variable already present in the invoking process environment (e.g. set by the supervisor unit, injected by a secret manager, or exported by the operator shell) is used as-is and is never overridden by the env file.",
            "2. **Env file supplies defaults.** A variable absent from the process environment receives its value from the operator env file (typically `~/.mac/.env` or the path given by `MAC_ENV_FILE`).",
            "3. **Env file is the operator default store.** Operators should record stable deployment values — tokens, URLs, feature flags — in the env file. Runtime overrides belong in the process environment and are not written back to the file.",
            "",
        ]
    )
    lines.extend(fleet_scoped_precedence_lines())
    lines.extend(canonical_credential_lines())
    lines.extend(
        [
            "## Precedence and retirement",
            "",
            "Fallback precedence is left-to-right in `resolve_env_chain`. Fleet-scoped credential keys are resolved before legacy flat keys by their owning subsystem. `MAC_BEADS_BRIDGE_HUB_AGENT` is retained only as a documented retired name and is never consulted by `resolve_hub_agent`.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="fail if generated files are stale")
    args = parser.parse_args()
    records = build_records()
    registry_text = json.dumps(records, indent=2, sort_keys=True) + "\n"
    reference_text = render_reference(records)
    if args.check:
        stale = []
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != registry_text:
            stale.append(str(OUTPUT.relative_to(ROOT)))
        if not REFERENCE.exists() or REFERENCE.read_text(encoding="utf-8") != reference_text:
            stale.append(str(REFERENCE.relative_to(ROOT)))
        if stale:
            raise SystemExit(
                "stale generated environment registry: %s; run %s"
                % (", ".join(stale), Path(__file__).relative_to(ROOT))
            )
        print(f"environment registry is current ({len(records)} variables)")
        return
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(registry_text, encoding="utf-8")
    REFERENCE.write_text(reference_text, encoding="utf-8")
    print(
        f"wrote {len(records)} variables to {OUTPUT.relative_to(ROOT)} and {REFERENCE.relative_to(ROOT)}"
    )


if __name__ == "__main__":
    main()
