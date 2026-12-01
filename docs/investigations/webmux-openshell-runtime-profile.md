# WebMux OpenShell runtime profile boundary

WebMux must source-own a `.mac/project.yaml` that declares a deployment-admitted
`runtime_profile` by name, immutable `mac-openshell-runtime@sha256` image, and
provenance file. Admission binds those fields to the source project and canonical
repository; source cannot approve its own image or replace the fleet-wide runtime.

The qualified image provenance must checksum-lock Node 24.22.3, npm 11.19.1,
Go 1.27.4, Chromium, tmux, gcc/race, and required shared libraries. Immutable
binaries remain in the image while `/sandbox` and `/tmp` are writable. npm, Go,
and Playwright caches must remain repository-local and contain no host profiles,
credentials, login state, or shared caches. Nested package.json and go.mod floors
are discovered before bootstrap. The source contract must declare matching
minimums, but actual version checks occur inside the selected sandbox rather than
against the worker host.

## Activation gate

No image or registry entry is activated by this change. The unchanged
`chromiumSandbox: true` launch still fails with `No usable sandbox`, ptrace
denial, and cleanup kill denial while confinement requires NoNewPrivs, zero
capabilities, active seccomp, and rejected generic user namespace creation. A
reviewed runtime change must satisfy both constraints without weakened
confinement, browser bypass flags, or host fallback. Browser companion, PTY,
native/race, full application, lockfile/module, and live confinement gates must
all pass before activation.
