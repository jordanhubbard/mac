# OpenShell + NeMo Relay: container-contract verification

Status: **Container-contract harness** (skipped unless `TEST_CONTAINER_CONTRACT=1`)

This document describes the in-container contract harness for the
OpenShell sandbox + NeMo Relay observability integration. It complements the
architecture guide in `docs/openshell-nemo-relay-integration.md`.

Unit/integration coverage of the moving parts lives in the main suite —
`tests/test_openshell_sandbox.py` (the sandbox wrapper) and
`tests/test_relay_observability.py` (the OCSF translator). This harness builds
the executor image and calls those internals inside the real container. It is
not black-box E2E because it does not submit work through a public hub/worker
boundary. The mandatory black-box process seam is
`tests/test_worker_process_e2e.py`.

---

## Deliverables

| File | Purpose |
|---|---|
| `tests/e2e/test_openshell_nemo_relay.py` | In-container (`container_contract`) pytest suite |
| `tests/e2e/docker-compose.e2e.yaml` | Container topology for executor + relay collector |
| `tests/e2e/otelcol-config.yaml` | OpenTelemetry Collector config for relay export verification |
| `Dockerfile.e2e` | executor image with openshell + nemo-relay installed |
| `docs/openshell-nemo-relay-e2e.md` | This document |

---

## What is Verified (in-container)

### 1. OpenShell wrapper construction

The container tests inspect wrapper argv construction and enabled/disabled flag
state. They do not launch the agent to prove confinement or qualify missing-binary
fallback. Current refusal and supervisor-confinement behavior lives in
`src/mac/executor_sandbox.py`; executable contracts live in
`tests/test_executor_sandbox.py`.

### 2. OCSF translation

`tests/test_relay_observability.py` checks the translator's event fields and
severity handling against `src/mac/relay_observability.py`.

### 3. NeMo Relay scope lifecycle
```python
with relay_observability.create_agent_scope(session_id):
    ...  # executor runs the agent here
relay_observability.flush()
```
With `MAC_RELAY_OBSERVABILITY=1` and `nemo_relay` installed, this opens an Agent
scope and flushes async export buffers afterward; when relay is absent/disabled,
the body is a transparent no-op.

---

## Test Execution

The container tests are marked `container_contract` and **skipped automatically** unless
`TEST_CONTAINER_CONTRACT=1` is set and `docker compose` is available, so the normal
contract suite stays hermetic.

```console
# Build the executor image:
docker build -f Dockerfile.e2e -t mac-executor-e2e:latest .

# Run the container e2e suite:
TEST_CONTAINER_CONTRACT=1 pytest tests/e2e/test_openshell_nemo_relay.py -v -m container_contract

# Or bring up the full compose stack interactively:
docker compose -f tests/e2e/docker-compose.e2e.yaml up
```

For the non-Docker unit coverage (sandbox wrapper, OCSF translator), run the main
suite: `pytest tests/test_openshell_sandbox.py tests/test_relay_observability.py`.

---

## CI Integration

```yaml
# GitHub Actions example
- name: Build e2e image
  run: docker build -f Dockerfile.e2e -t mac-executor-e2e:latest .
- name: Run Docker e2e tests
  env:
    TEST_CONTAINER_CONTRACT: "1"
  run: pytest tests/e2e/test_openshell_nemo_relay.py -v -m container_contract
```

When Docker is unavailable, the `container_contract` tests skip automatically; the
behaviour they exercise is also covered (unit-level) by the main suite.

---

## Environment Variable Reference

| Variable | Default | Effect |
|---|---|---|
| `MAC_OPENSHELL_SANDBOX` | unset/0 | `1` = confined execution via the openshell binary |
| `MAC_OPENSHELL_POLICY` | auto-discover | Path to the YAML policy file for openshell |
| `MAC_RELAY_OBSERVABILITY` | unset/0 | `1` = NeMo Relay export active |
| `NEMO_RELAY_ENDPOINT` | (none) | OTLP endpoint for the relay exporter |
| `TEST_CONTAINER_CONTRACT` | unset | `1` = run the in-container contract tests |

---

## Known Constraints

1. **openshell / Python 3.14 import issue**: the openshell Python SDK has a
   protobuf circular-import bug on Python 3.14; the CLI binary works. `Dockerfile.e2e`
   uses `python:3.11-slim` to avoid it.
2. **Landlock kernel requirement**: full filesystem confinement needs Linux 5.13+
   with `CONFIG_SECURITY_LANDLOCK=y`. Validate the production path with Docker
   Engine/Moby on Linux; desktop runtimes are not production-equivalent. The
   compose file sets `security_opt: seccomp=unconfined` so Landlock syscalls are
   permitted where supported.
3. **No live hub in e2e containers**: `MAC_HUB_URL`/`MAC_HUB_TOKEN` are empty in
   the compose spec; OCSF events flow to a local observability service only. Real
   fleet deployments inject these via fleet operator secrets.
