"""Run preregistered independent trials in read-isolated mount namespaces."""

import concurrent.futures
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLAN = json.loads((HERE / "preregistration.json").read_text())
ROOT = Path(sys.argv[1]).resolve()
MANIFEST = json.loads((ROOT / "private-manifest.json").read_text())
CODEX = subprocess.check_output(["which", "codex"], text=True).strip()


def run_trial(entry):
    trial = ROOT / "trials" / entry["id"]
    command = [
        "bwrap",
        "--die-with-parent",
        "--ro-bind",
        "/",
        "/",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--tmpfs",
        "/home/jkh/.codex",
        "--tmpfs",
        "/home/jkh/.ssh",
        "--tmpfs",
        "/home/jkh/Src",
        "--tmpfs",
        "/home/jkh/.mac/src",
        "--tmpfs",
        "/home/jkh/.mac/clients",
        "--tmpfs",
        "/home/jkh/.local/share/fleet-migration/puck-volume",
        "--bind",
        str(trial),
        "/tmp/work",
        "--chdir",
        "/tmp/work/repo",
        "--",
        CODEX,
        "exec",
        "--ignore-user-config",
        "--ignore-rules",
        "--ephemeral",
        "--json",
        "-m",
        PLAN["candidate_model"],
        "-s",
        "workspace-write",
        "-c",
        'approval_policy="never"',
        "-c",
        'model_reasoning_effort="medium"',
        "-c",
        "features.multi_agent=false",
        "-c",
        'web_search="disabled"',
        "-o",
        "/tmp/work/final.txt",
        PLAN["task"],
    ]
    command = [
        "strace",
        "-f",
        "-s",
        "4096",
        "-e",
        "trace=openat,openat2,execve",
        "-o",
        str(trial / "opens.trace"),
        *command,
    ]
    env = {
        "PATH": os.environ["PATH"],
        "HOME": "/tmp/work/home",
        "CODEX_HOME": "/tmp/work/home/.codex",
        "USER": "jkh",
        "LOGNAME": "jkh",
        "LANG": "C.UTF-8",
        "PYTHONPATH": "/tmp/work/repo/src",
        "TMPDIR": "/tmp",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    started = time.monotonic()
    with (trial / "events.jsonl").open("w") as out, (trial / "stderr.log").open("w") as err:
        process = subprocess.Popen(
            command,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
        timed_out = False
        try:
            rc = process.wait(timeout=PLAN["per_trial_wall_timeout_seconds"])
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGTERM)
            try:
                rc = process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                rc = process.wait()
    result = {
        "id": entry["id"],
        "exit_code": rc,
        "timed_out": timed_out,
        "elapsed_seconds": round(time.monotonic() - started, 2),
    }
    (trial / "execution.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result), flush=True)
    return result


with concurrent.futures.ThreadPoolExecutor(max_workers=PLAN["maximum_concurrent_trials"]) as pool:
    results = list(pool.map(run_trial, MANIFEST["trials"]))
(ROOT / "executions.json").write_text(json.dumps(results, indent=2))
