# OpenShell firewall recovery when a Docker bridge disappears

The generated boot-time firewall script previously ran a mandatory `ip link show`
before installing its dedicated INPUT chain. A removed Docker bridge therefore
made the oneshot fail while the gateway could remain listening without the
intended port boundary. A cached interface's existence was incorrectly made a
prerequisite for denying unrelated interfaces.

The script now treats interface absence as removal of bridge access. It still
installs and verifies loopback RETURN and final DROP for every available address
family and preserves the exact TCP-port INPUT jump. If the exact bridge exists,
its RETURN is included. No default-Docker, wildcard bridge or mesh allowance is
introduced. Normal bootstrap still resolves the exact dedicated network before
rendering the script and starting the gateway.

The operating repair restored the missing dedicated Docker network using the
normal bootstrap's network name and ownership labels, rendered the qualified
firewall script for its exact bridge, and restarted only the firewall oneshot.
The firewall unit is enabled/active; the worker, gateway and WebMux services
remained active. No Codex or gateway restart was performed.

Verification:

- The repository contract runner passed 70 focused tests across the new recovery
  suite, certifier tunnel suite and OpenShell bootstrap contract suite, using an
  isolated PostgreSQL fixture on a Linux worker. The temporary database container
  was removed after verification.
- New tests execute the actual generated shell template with stateful command
  fixtures. They verify both address families for an absent bridge, exact bridge
  access, idempotent jumps, disappearing bridge and bootstrap replacement bridge.
- Live kernel rules verified loopback/exact-bridge RETURN followed by DROP and
  their scoped INPUT jumps for IPv4 and IPv6. Loopback and a disposable container
  on the dedicated bridge connected. The same container through the unrelated
  default bridge timed out. External IPv4 and IPv6 probes timed out with matching
  DROP counters.
- Independent static security review, shell syntax and focused Python lint passed.

This is focused source and live-policy evidence, not a full repository test run
or a physical reboot test. The existing sequential chain-flush mechanism and
available-family policy were not redesigned. Fleet topology, credentials and raw
operational evidence are not committed here.
