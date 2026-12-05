# Brainstem sharpening script

The live cron pre-script is maintained in this repository and installed to `~/.hermes/scripts/sharpen_brainstem.py`.

It produces a bounded report for the daily brainstem improvement run. The soul
inspection reads the canonical Postgres graph when `SOUL_PG_URL` or
`~/.hermes/soul_pg.url` is configured; it refuses to silently substitute stale
local JSON if that configured backend fails. External efficacy comes from
`mac task throughput --project mac`; the script projects only the
decision-relevant 24-hour metrics instead of injecting the full,
context-hostile throughput payload. It passes `--refresh-limit 0`, so the
inspection is strictly observational and does not materialize stale task
histories as a side effect.

Install:

```bash
cp -f scripts/sharpen_brainstem.py ~/.hermes/scripts/sharpen_brainstem.py
cp -f scripts/test_sharpen_brainstem.py ~/.hermes/scripts/test_sharpen_brainstem.py
```

Verify:

```bash
uv run --with pytest --extra postgres pytest -q scripts/test_sharpen_brainstem.py
uv run --extra postgres python scripts/sharpen_brainstem.py
```
