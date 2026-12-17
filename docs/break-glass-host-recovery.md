# Sandbox-only host recovery

MAC task execution is sandbox-only. The task break-glass authorization route is
retired and refuses new host execution authorizations. Existing records remain
listable and revocable so historical audit data can be inspected and cleaned up;
they do not permit a task to run outside OpenShell.

## Supported recovery path

When the sandbox cannot repair its own launcher, routing, or credential
projection, use an approved local operator maintenance path rather than a task
executor. Record the maintenance in a staged ledger task so the action and its
evidence remain durable without entering the dispatch pool:

```console
mac task create "Record OpenShell launcher maintenance" --project=mac --no-dispatch
```

Keep the task under `metadata.no_dispatch=true`, attach the observed commands,
checks, and outcome as evidence, and close it through the ordinary audited
operator workflow. Do not clear fleet holds, fabricate task runtime metadata,
or start a host-side task worker. Repository changes still go through the normal
sandbox executor, test, review, and publication gates.

## Legacy records

The following commands exist only for historical records and cleanup:

```console
mac task break-glass-list <task_id>
mac task break-glass-revoke <authorization_id> --reason="Recovery no longer required"
```

`mac task break-glass` always refuses because the fleet has no host task lane.
Ordinary task metadata cannot select or restore host execution.
