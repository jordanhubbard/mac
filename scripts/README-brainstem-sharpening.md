# Brainstem sharpening script

The live cron pre-script is maintained in this repository and installed to `~/.hermes/scripts/sharpen_brainstem.py`.

It produces a bounded report for the daily brainstem improvement run. External efficacy comes from `mac task throughput --project mac`; the script projects only the decision-relevant 24-hour metrics instead of injecting the full, context-hostile throughput payload.

Install:

```bash
cp -f scripts/sharpen_brainstem.py ~/.hermes/scripts/sharpen_brainstem.py
cp -f scripts/test_sharpen_brainstem.py ~/.hermes/scripts/test_sharpen_brainstem.py
```

Verify:

```bash
uv run --with pytest pytest -q scripts/test_sharpen_brainstem.py
python3 scripts/sharpen_brainstem.py
```
