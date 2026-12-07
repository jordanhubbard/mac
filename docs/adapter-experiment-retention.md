# Adapter experiment evidence retention

Serving rollback and experimental evidence have separate lifecycles. The ordinary adapter version-count policy may reclaim old versions, but it must preserve both the active serving adapter and any adapter carrying an active experiment hold.

## Hold contract

Place `adapter-experiment-hold.json` in the adapter directory:

```json
{
  "schema": "mac.adapter_experiment_hold.v1",
  "experiment_id": "voice-attribution-v310",
  "preregistration_ref": "soul:experiment-v310",
  "state": "sealed",
  "artifacts_archived": false
}
```

`state` is `sealed` while the packet is sealed, `unscored` after collection but before scoring, and `archived` only after the preregistration, blind packet, scores, and analysis artifacts have been copied to durable archival storage. Malformed or contradictory markers fail closed: retention planning aborts rather than deleting the adapter.

## Releasing a hold

After durable archival, change both fields together:

```json
{
  "schema": "mac.adapter_experiment_hold.v1",
  "experiment_id": "voice-attribution-v310",
  "preregistration_ref": "soul:experiment-v310",
  "state": "archived",
  "artifacts_archived": true
}
```

The adapter then returns to ordinary serving/version-count retention. Keeping the marker provides provenance for why the hold was released.
