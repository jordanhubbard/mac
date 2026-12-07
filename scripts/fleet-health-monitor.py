"""
Fleet Health Monitor + Repair — Natasha
Runs at :55 each hour (Natasha's cron slot).

Design: detect → attempt repair → alert only if repair failed or repair not possible.
Peers (Rocky, Bullwinkle) run equivalent scripts at their cron slots.
SSH+sudo access to peers is authorized for fleet self-rescue only.
Never used on behalf of third-party requests.

Thresholds:
  disk  > 90% = WARN,  > 95% = CRIT
  RAM   > 90% = WARN,  > 95% = CRIT
  swap  > 50% = WARN,  > 80% = CRIT
  cron  > 90min stale  = WARN
"""

import argparse, os, sys, shutil, json, time, subprocess, pathlib, datetime, socket

THIS_AGENT = "natasha"
PEERS = {
    "rocky": "jkh@100.72.16.110",
    "bullwinkle": "jkh@100.121.27.109",
}

DISK_WARN, DISK_CRIT = 90, 95
RAM_WARN, RAM_CRIT = 90, 95
SWAP_WARN, SWAP_CRIT = 50, 80
CRON_STALE_MIN = 90
SOUL_WRITE_STALE_MIN = 90
SOUL_AGENT = THIS_AGENT

SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=no"]


def load_soul_config(config_path):
    """Read just mcp_servers.soul without requiring PyYAML in cron Python."""
    helper = (
        "import json,yaml,sys; "
        "d=yaml.safe_load(open(sys.argv[1])) or {}; "
        "print(json.dumps(d.get('mcp_servers',{}).get('soul',{})))"
    )
    candidates = [
        str(pathlib.Path.home() / ".mac/venv/bin/python"),
        sys.executable,
    ]
    for python in candidates:
        if not pathlib.Path(python).exists():
            continue
        result = subprocess.run(
            [python, "-c", helper, str(config_path)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            return json.loads(result.stdout)
    raise RuntimeError("no Python with PyYAML could read Hermes config")


def classify_soul_health(
    probe_ok, probe_detail, last_write_age_min=None, stale_after_min=SOUL_WRITE_STALE_MIN
):
    """Classify demand-launched soul MCP health without treating idle as down.

    A recent fleet-PG write proves the configured sidecar worked recently, even
    when a bounded probe is unavailable during gateway churn. A failed probe
    plus stale or missing write evidence is genuinely actionable.
    """
    if probe_ok:
        return "OK", probe_detail
    if last_write_age_min is not None and last_write_age_min <= stale_after_min:
        return (
            "WARN",
            f"{probe_detail}; recent fleet-PG write {last_write_age_min:.1f}min ago",
        )
    write_detail = (
        "no fleet-PG write found"
        if last_write_age_min is None
        else f"last fleet-PG write {last_write_age_min:.1f}min ago"
    )
    return "CRIT", f"{probe_detail}; {write_detail}"


def configured_soul_pg_url(config_path=None):
    """Resolve the configured PG URL without logging its value."""
    config_path = pathlib.Path(config_path or pathlib.Path.home() / ".hermes/config.yaml")
    try:
        soul = load_soul_config(config_path)
        env = soul.get("env", {})
        if env.get("SOUL_PG_URL"):
            return str(env["SOUL_PG_URL"])
        args = [str(arg) for arg in soul.get("args", [])]
        for flag in ("--pg-url", "--pg-url-file"):
            if flag not in args:
                continue
            value = args[args.index(flag) + 1]
            if flag == "--pg-url-file":
                return pathlib.Path(value).expanduser().read_text().strip()
            return value
    except (OSError, ValueError, IndexError, RuntimeError, json.JSONDecodeError):
        return None
    return None


def latest_soul_write_age_minutes(agent=SOUL_AGENT, pg_url=None, now=None):
    """Return age of an agent's latest fleet soul write, or None."""
    pg_url = pg_url or os.environ.get("SOUL_PG_URL") or configured_soul_pg_url()
    if not pg_url:
        return None
    try:
        import psycopg

        with psycopg.connect(pg_url, connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT MAX(updated_at) FROM soul_nodes WHERE agent = %s",
                (agent,),
            )
            latest = cur.fetchone()[0]
        if latest is None:
            return None
        current = now or datetime.datetime.now(datetime.timezone.utc)
        if latest.tzinfo is None:
            latest = latest.replace(tzinfo=datetime.timezone.utc)
        return max(0.0, (current - latest).total_seconds() / 60)
    except Exception:
        helper = (
            "import datetime,psycopg,sys; "
            "c=psycopg.connect(sys.argv[1],connect_timeout=5); "
            "q=c.cursor(); q.execute('SELECT MAX(updated_at) FROM soul_nodes WHERE agent = %s',(sys.argv[2],)); "
            "v=q.fetchone()[0]; print(v.isoformat() if v else '')"
        )
        python = pathlib.Path.home() / ".mac/venv/bin/python"
        if not python.exists():
            return None
        try:
            result = subprocess.run(
                [str(python), "-c", helper, pg_url, agent],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode != 0 or not result.stdout.strip():
                return None
            latest = datetime.datetime.fromisoformat(result.stdout.strip())
            current = now or datetime.datetime.now(datetime.timezone.utc)
            if latest.tzinfo is None:
                latest = latest.replace(tzinfo=datetime.timezone.utc)
            return max(0.0, (current - latest).total_seconds() / 60)
        except Exception:
            return None


def probe_soul_mcp(config_path=None, timeout=20):
    """Actively call soul_summary on the configured stdio MCP server.

    Hermes MCP servers are demand-launched children, not daemons. Process
    absence is therefore healthy while idle and cannot be used as a liveness
    signal.
    """
    config_path = pathlib.Path(config_path or pathlib.Path.home() / ".hermes/config.yaml")
    try:
        soul = load_soul_config(config_path)
        if not soul.get("enabled", True):
            return False, "soul MCP is disabled in Hermes config"
        command = soul.get("command")
        args = soul.get("args", [])
        if not command:
            return False, "soul MCP command is missing from Hermes config"
        env = os.environ.copy()
        env.update({str(k): str(v) for k, v in soul.get("env", {}).items()})
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "fleet-health", "version": "1"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "soul_summary", "arguments": {}},
            },
        ]
        payload = "".join(json.dumps(request) + "\n" for request in requests)
        result = subprocess.run(
            [command, *args],
            input=payload,
            capture_output=True,
            text=True,
            env=env,
            timeout=timeout,
        )
        responses = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        summary = next((item for item in responses if item.get("id") == 2), None)
        if result.returncode == 0 and summary and "result" in summary:
            return True, "soul_summary probe succeeded"
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        return False, f"soul_summary probe failed: {detail[:300]}"
    except Exception as exc:
        return False, f"soul_summary probe failed: {type(exc).__name__}: {exc}"


# ── Local health checks ───────────────────────────────────────────────────────


def check_disk():
    usage = shutil.disk_usage("/")
    pct = round(usage.used / usage.total * 100, 1)
    free_gb = round(usage.free / 1e9, 1)
    level = "CRIT" if pct >= DISK_CRIT else "WARN" if pct >= DISK_WARN else "OK"
    return {
        "metric": "disk",
        "pct": pct,
        "free_gb": free_gb,
        "level": level,
        "detail": f"{pct}% used, {free_gb}G free on /",
    }


def check_memory():
    mem = {}
    for line in pathlib.Path("/proc/meminfo").read_text().splitlines():
        parts = line.split()
        if len(parts) >= 2:
            mem[parts[0].rstrip(":")] = int(parts[1])

    total_kb = mem.get("MemTotal", 1)
    avail_kb = mem.get("MemAvailable", 0)
    ram_pct = round((total_kb - avail_kb) / total_kb * 100, 1)

    swap_total = mem.get("SwapTotal", 1)
    swap_free = mem.get("SwapFree", swap_total)
    swap_pct = round((swap_total - swap_free) / max(swap_total, 1) * 100, 1)

    ram_level = "CRIT" if ram_pct >= RAM_CRIT else "WARN" if ram_pct >= RAM_WARN else "OK"
    swap_level = "CRIT" if swap_pct >= SWAP_CRIT else "WARN" if swap_pct >= SWAP_WARN else "OK"

    return [
        {
            "metric": "ram",
            "pct": ram_pct,
            "level": ram_level,
            "detail": f"{ram_pct}% used ({round((total_kb - avail_kb) / 1e6, 1)}G/{round(total_kb / 1e6, 1)}G)",
        },
        {
            "metric": "swap",
            "pct": swap_pct,
            "level": swap_level,
            "detail": f"{swap_pct}% used ({round((swap_total - swap_free) / 1e6, 1)}G/{round(swap_total / 1e6, 1)}G)",
        },
    ]


def check_critical_processes():
    ok, detail = probe_soul_mcp()
    level, detail = classify_soul_health(ok, detail, latest_soul_write_age_minutes())
    if level == "OK":
        return []
    return [{"metric": "process", "level": level, "detail": detail}]


def _parse_cron_time(value):
    if not value:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def cron_job_is_stale(job, now=None, grace_min=CRON_STALE_MIN):
    """Return staleness detail only after a scheduled run missed its grace window."""
    if not job.get("enabled", True) or job.get("state") in {"deleted", "disabled", "paused"}:
        return None
    current = now or datetime.datetime.now(datetime.timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=datetime.timezone.utc)
    last_run = _parse_cron_time(job.get("last_run_at"))
    next_run = _parse_cron_time(job.get("next_run_at"))
    if next_run is not None:
        overdue_min = (current - next_run).total_seconds() / 60
        if overdue_min <= grace_min:
            return None
        return f"missed expected run by {round(overdue_min)}min"
    schedule = job.get("schedule") or {}
    if schedule.get("kind") == "interval" and last_run is not None:
        interval_min = float(schedule.get("minutes") or 0)
        overdue_min = (current - last_run).total_seconds() / 60 - interval_min
        if overdue_min > grace_min:
            return f"interval run overdue by {round(overdue_min)}min"
    return None


def check_cron_staleness(jobs_path=None, now=None):
    jobs_path = pathlib.Path(jobs_path or pathlib.Path.home() / ".hermes/cron/jobs.json")
    try:
        jobs = (json.loads(jobs_path.read_text()) or {}).get("jobs", [])
    except (OSError, json.JSONDecodeError):
        return []
    alerts = []
    for job in jobs:
        detail = cron_job_is_stale(job, now=now)
        if detail:
            alerts.append(
                {
                    "metric": "cron",
                    "level": "WARN",
                    "detail": f"Cron '{job.get('name') or job.get('id', '?')}' {detail}",
                }
            )
    return alerts


# ── Local repairs ─────────────────────────────────────────────────────────────


def repair_disk(disk_check):
    """Attempt to free disk space. Returns (freed_gb, description) or None."""
    if disk_check["level"] == "OK":
        return None

    freed = 0.0
    actions = []

    # 1. Hermes web cache
    cache = pathlib.Path.home() / ".hermes/cache/web"
    if cache.exists():
        before = sum(f.stat().st_size for f in cache.rglob("*") if f.is_file())
        # Remove files older than 7 days
        cutoff = time.time() - 7 * 86400
        removed = 0
        for f in cache.rglob("*"):
            if f.is_file() and f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)
                removed += 1
        after = (
            sum(f.stat().st_size for f in cache.rglob("*") if f.is_file()) if cache.exists() else 0
        )
        delta = round((before - after) / 1e9, 2)
        if delta > 0:
            freed += delta
            actions.append(f"cleared {delta}G from Hermes web cache ({removed} files >7d old)")

    # 2. /tmp cleanup (our own files only — safe)
    tmp_freed = 0
    for f in pathlib.Path("/tmp").iterdir():
        try:
            if f.is_file() and f.stat().st_uid == os.getuid():
                age = time.time() - f.stat().st_mtime
                if age > 86400:  # > 1 day old
                    size = f.stat().st_size
                    f.unlink()
                    tmp_freed += size
        except (PermissionError, OSError):
            pass
    if tmp_freed > 0:
        delta = round(tmp_freed / 1e9, 2)
        freed += delta
        actions.append(f"cleared {delta}G from /tmp (own files >1d)")

    # 3. Python __pycache__ in .hermes
    pycache_freed = 0
    for pc in pathlib.Path.home().joinpath(".hermes").rglob("__pycache__"):
        for f in pc.rglob("*.pyc"):
            try:
                pycache_freed += f.stat().st_size
                f.unlink()
            except OSError:
                pass
    if pycache_freed > 1e6:
        delta = round(pycache_freed / 1e9, 3)
        freed += delta
        actions.append(f"cleared {delta}G from .hermes __pycache__")

    if freed > 0:
        return freed, "; ".join(actions)
    return 0.0, "no auto-cleanable space found"


# ── Peer health checks via SSH ────────────────────────────────────────────────

PEER_HEALTH_SCRIPT = """
import shutil, pathlib, subprocess, json, time, sys, platform, os

def load_soul_config():
    config = pathlib.Path.home() / '.hermes/config.yaml'
    helper = "import json,yaml,sys; d=yaml.safe_load(open(sys.argv[1])) or {}; print(json.dumps(d.get('mcp_servers',{}).get('soul',{})))"
    candidates = [str(pathlib.Path.home() / '.mac/venv/bin/python'), sys.executable]
    for python in candidates:
        if not pathlib.Path(python).exists():
            continue
        result = subprocess.run([python, '-c', helper, str(config)], capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            return json.loads(result.stdout)
    raise RuntimeError('no Python with PyYAML could read Hermes config')

def probe_soul():
    try:
        soul = load_soul_config()
        if not soul.get('enabled', True) or not soul.get('command'):
            return False, 'disabled or missing command'
        env = os.environ.copy()
        env.update({str(k): str(v) for k, v in soul.get('env', {}).items()})
        reqs = [
            {'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2024-11-05','capabilities':{},'clientInfo':{'name':'fleet-health','version':'1'}}},
            {'jsonrpc':'2.0','method':'notifications/initialized','params':{}},
            {'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'soul_summary','arguments':{}}},
        ]
        payload = ''.join(json.dumps(r) + '\\n' for r in reqs)
        result = subprocess.run([soul['command'], *soul.get('args', [])], input=payload,
            capture_output=True, text=True, env=env, timeout=20)
        responses = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        ok = result.returncode == 0 and any(r.get('id') == 2 and 'result' in r for r in responses)
        detail = 'soul_summary probe succeeded' if ok else (result.stderr.strip() or result.stdout.strip() or f'exit {result.returncode}')[:300]
        return ok, detail
    except Exception as exc:
        return False, f'{type(exc).__name__}: {exc}'

def run():
    usage = shutil.disk_usage("/")
    disk_pct = round(usage.used / usage.total * 100, 1)
    disk_free = round(usage.free / 1e9, 1)

    # RAM: cross-platform
    ram_pct, swap_pct = 0.0, 0.0
    if platform.system() == "Linux":
        mem = {}
        for line in pathlib.Path("/proc/meminfo").read_text().splitlines():
            p = line.split()
            if len(p) >= 2: mem[p[0].rstrip(":")] = int(p[1])
        total = mem.get("MemTotal", 1)
        avail = mem.get("MemAvailable", 0)
        ram_pct  = round((total - avail) / total * 100, 1)
        swap_total = mem.get("SwapTotal", 1)
        swap_free  = mem.get("SwapFree", swap_total)
        swap_pct   = round((swap_total - swap_free) / max(swap_total, 1) * 100, 1)
    else:
        # macOS: use vm_stat
        try:
            r = subprocess.run(["vm_stat"], capture_output=True, text=True)
            lines = {l.split(":")[0].strip(): l.split(":")[1].strip().rstrip(".") for l in r.stdout.splitlines() if ":" in l}
            page = 4096
            free   = int(lines.get("Pages free", 0)) * page
            active = int(lines.get("Pages active", 0)) * page
            inactive = int(lines.get("Pages inactive", 0)) * page
            wired  = int(lines.get("Pages wired down", 0)) * page
            total_mem = free + active + inactive + wired
            used  = active + wired
            ram_pct = round(used / max(total_mem, 1) * 100, 1)
            # swap: sysctl
            r2 = subprocess.run(["sysctl", "vm.swapusage"], capture_output=True, text=True)
            # e.g. "vm.swapusage: total = 2048.00M  used = 512.00M  free = 1536.00M"
            parts = r2.stdout.split()
            if "used" in r2.stdout:
                used_idx = parts.index("used") + 2
                total_idx = parts.index("total") + 2
                used_mb  = float(parts[used_idx].rstrip("M"))
                total_mb = float(parts[total_idx].rstrip("M"))
                swap_pct = round(used_mb / max(total_mb, 1) * 100, 1)
        except Exception:
            pass

    soul_running, soul_detail = probe_soul()
    soul_pg = soul_running

    issues = []
    if disk_pct >= 95: issues.append(f"CRIT:disk:{disk_pct}%")
    elif disk_pct >= 90: issues.append(f"WARN:disk:{disk_pct}%")
    if ram_pct >= 95: issues.append(f"CRIT:ram:{ram_pct}%")
    elif ram_pct >= 90: issues.append(f"WARN:ram:{ram_pct}%")
    if swap_pct >= 80: issues.append(f"CRIT:swap:{swap_pct}%")
    elif swap_pct >= 50: issues.append(f"WARN:swap:{swap_pct}%")
    if not soul_running: issues.append(f"CRIT:soul_mcp:probe:{soul_detail}")

    print(json.dumps({
        "disk_pct": disk_pct, "disk_free_gb": disk_free,
        "ram_pct": ram_pct, "swap_pct": swap_pct,
        "soul_running": soul_running, "soul_pg": soul_pg, "soul_detail": soul_detail,
        "issues": issues, "platform": platform.system()
    }))

run()
"""


def check_peer(agent, ssh_target):
    """SSH to a peer and collect health metrics."""
    script_path = f"/tmp/natasha_peer_check_{agent}.py"
    # Write script to peer
    write = subprocess.run(
        ["ssh"] + SSH_OPTS + [ssh_target, f"cat > {script_path}"],
        input=PEER_HEALTH_SCRIPT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if write.returncode != 0:
        return {
            "agent": agent,
            "reachable": False,
            "error": write.stderr.strip() or "SSH write failed",
        }

    result = subprocess.run(
        ["ssh"] + SSH_OPTS + [ssh_target, f"python3 {script_path}"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if result.returncode != 0:
        return {
            "agent": agent,
            "reachable": True,
            "error": result.stderr.strip() or "script failed",
        }

    try:
        data = json.loads(result.stdout.strip())
        data["agent"] = agent
        data["reachable"] = True
        return data
    except Exception as e:
        return {
            "agent": agent,
            "reachable": True,
            "error": f"parse failed: {e} / {result.stdout[:200]}",
        }


def repair_peer_disk(agent, ssh_target):
    """SSH to peer and attempt cache cleanup."""
    repair_cmd = (
        'python3 -c "'
        "import pathlib, time, os;"
        "cache = pathlib.Path.home() / '.hermes/cache/web';"
        "freed = 0;"
        "cutoff = time.time() - 7*86400;"
        "n = 0;"
        "[f.unlink() or n.__class__ for f in (cache.rglob('*') if cache.exists() else []) if f.is_file() and f.stat().st_mtime < cutoff and not (freed := freed) ];"
        "print('cache_cleared')"
        '"'
    )
    # Simpler: just report, don't attempt complex remote repair inline
    # For real repair: write a repair script to peer and execute it
    repair_script = """
import pathlib, time, shutil, json

freed = 0
actions = []
cache = pathlib.Path.home() / '.hermes/cache/web'
if cache.exists():
    cutoff = time.time() - 7*86400
    removed = 0
    for f in cache.rglob('*'):
        if f.is_file() and f.stat().st_mtime < cutoff:
            size = f.stat().st_size
            f.unlink(missing_ok=True)
            freed += size
            removed += 1
    if freed:
        actions.append(f'web_cache: {round(freed/1e9,2)}G freed ({removed} files)')

tmp_freed = 0
import os
for f in pathlib.Path('/tmp').iterdir():
    try:
        if f.is_file() and f.stat().st_uid == os.getuid() and (time.time() - f.stat().st_mtime) > 86400:
            tmp_freed += f.stat().st_size
            f.unlink()
    except: pass
if tmp_freed > 0:
    actions.append(f'tmp: {round(tmp_freed/1e9,2)}G freed')

print(json.dumps({'freed_gb': round((freed+tmp_freed)/1e9, 2), 'actions': actions}))
"""
    script_path = f"/tmp/natasha_repair_{agent}.py"
    write = subprocess.run(
        ["ssh"] + SSH_OPTS + [ssh_target, f"cat > {script_path}"],
        input=repair_script,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if write.returncode != 0:
        return None

    result = subprocess.run(
        ["ssh"] + SSH_OPTS + [ssh_target, f"python3 {script_path}"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    try:
        return json.loads(result.stdout.strip())
    except Exception:
        return None


# ── Collect + repair + report ─────────────────────────────────────────────────


def collect_local_health():
    checks = [check_disk()] + check_memory() + check_critical_processes() + check_cron_staleness()
    levels = [c["level"] for c in checks]
    overall = "CRIT" if "CRIT" in levels else "WARN" if "WARN" in levels else "OK"
    return {
        "agent": THIS_AGENT,
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "overall": overall,
        "checks": checks,
    }


def run_local_repairs(health):
    """Attempt to repair local issues. Returns list of repair actions taken."""
    repairs = []
    for c in health["checks"]:
        if c["level"] == "OK":
            continue
        if c["metric"] == "disk":
            freed, desc = repair_disk(c)
            if freed and freed > 0:
                repairs.append(f"🔧 disk repair: {desc}")
            else:
                repairs.append(f"⚠️ disk repair attempted: {desc}")
    return repairs


def classify_peer_soul_issue(agent, status, write_age_min=None):
    """Return a classified peer soul issue, using fleet-PG recency as evidence."""
    if status.get("soul_running"):
        return None
    if write_age_min is None:
        write_age_min = latest_soul_write_age_minutes(agent)
    level, detail = classify_soul_health(
        False,
        f"soul_summary probe failed: {status.get('soul_detail', 'unknown failure')}",
        write_age_min,
    )
    return f"{level}:soul_mcp:{detail}"


def run_peer_checks():
    """Check all peers, attempt repairs on issues found. Returns alerts list."""
    peer_alerts = []
    for agent, ssh_target in PEERS.items():
        try:
            status = check_peer(agent, ssh_target)
            if not status.get("reachable"):
                peer_alerts.append(
                    {
                        "agent": agent,
                        "level": "WARN",
                        "detail": f"unreachable via SSH: {status.get('error', '?')}",
                    }
                )
                continue

            issues = [issue for issue in status.get("issues", []) if "soul_mcp" not in issue]
            soul_issue = classify_peer_soul_issue(agent, status)
            if soul_issue:
                issues.append(soul_issue)
            if not issues:
                continue  # peer healthy

            repairs_done = []
            # Attempt disk repair on peer if disk warn/crit
            disk_issues = [i for i in issues if "disk" in i]
            if disk_issues:
                repair = repair_peer_disk(agent, ssh_target)
                if repair and repair.get("freed_gb", 0) > 0:
                    repairs_done.append(
                        f"disk: freed {repair['freed_gb']}G ({', '.join(repair.get('actions', []))})"
                    )

            # Report any remaining issues
            remaining = [
                i
                for i in issues
                if not any(r.startswith("disk:") for r in repairs_done) or "disk" not in i
            ]
            if remaining or not repairs_done:
                peer_alerts.append(
                    {
                        "agent": agent,
                        "level": "CRIT" if any("CRIT" in i for i in issues) else "WARN",
                        "detail": f"issues: {', '.join(issues)}"
                        + (f" | repairs: {', '.join(repairs_done)}" if repairs_done else ""),
                        "disk_pct": status.get("disk_pct"),
                        "ram_pct": status.get("ram_pct"),
                        "swap_pct": status.get("swap_pct"),
                    }
                )
            elif repairs_done:
                # Repaired successfully — still note it
                peer_alerts.append(
                    {
                        "agent": agent,
                        "level": "REPAIRED",
                        "detail": f"issues found and repaired: {', '.join(repairs_done)}",
                    }
                )

        except subprocess.TimeoutExpired:
            peer_alerts.append({"agent": agent, "level": "WARN", "detail": "SSH timed out"})
        except Exception as e:
            peer_alerts.append({"agent": agent, "level": "WARN", "detail": f"check failed: {e}"})

    return peer_alerts


# ── Slack formatting ──────────────────────────────────────────────────────────


def format_alert(health, repairs, peer_alerts):
    icon = {"OK": "✅", "WARN": "⚠️", "CRIT": "🔴", "REPAIRED": "🔧"}.get
    lines = [f"🏥 *Fleet Health — {THIS_AGENT}* `{health['overall']}`  `{health['ts'][:16]}Z`"]
    for c in health["checks"]:
        lines.append(f"  {icon(c['level'], '❓')} `{c['metric']}`: {c['detail']}")
    if repairs:
        lines.append("")
        lines.append("*Local repairs taken:*")
        for r in repairs:
            lines.append(f"  {r}")
    if peer_alerts:
        lines.append("")
        lines.append("*Peer status:*")
        for pa in peer_alerts:
            lines.append(f"  {icon(pa['level'], '❓')} *{pa['agent']}*: {pa['detail']}")
    return "\n".join(lines)


# ── Main ──────────────────────────────────────────────────────────────────────


def main():
    health = collect_local_health()
    repairs = run_local_repairs(health)

    # Re-check disk after repairs
    if repairs:
        new_disk = check_disk()
        for c in health["checks"]:
            if c["metric"] == "disk":
                c.update(new_disk)
        levels = [c["level"] for c in health["checks"]]
        health["overall"] = "CRIT" if "CRIT" in levels else "WARN" if "WARN" in levels else "OK"

    # Cross-check peers (SSH-based)
    peer_alerts = run_peer_checks()

    # Deliver to Slack only if something needs attention
    if health["overall"] != "OK" or peer_alerts:
        return format_alert(health, repairs, peer_alerts)

    # Quiet on OK — empty stdout = no delivery
    return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        ok, detail = probe_soul_mcp()
        age = latest_soul_write_age_minutes()
        level, detail = classify_soul_health(ok, detail, age)
        print(json.dumps({"level": level, "detail": detail, "write_age_min": age}))
        raise SystemExit(0 if level != "CRIT" else 1)
    result = main()
    if result:
        print(result)
