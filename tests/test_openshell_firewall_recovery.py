"""Execute the installed firewall template with absent/recreated bridge state."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def template(bridge: str) -> str:
    source = (ROOT / "deploy/openshell/bootstrap-openshell.sh").read_text()
    body = source.split(
        "sudo tee /usr/local/sbin/mac-openshell-firewall.sh >/dev/null <<'EOF'\n", 1
    )[1].split("\nEOF", 1)[0]
    return body.replace("__OPENSH_BRIDGE_IFACE__", bridge)


@pytest.fixture
def firewall(tmp_path):
    binary = tmp_path / "bin"
    binary.mkdir()
    state = tmp_path / "rules.json"
    ip = binary / "ip"
    ip.write_text(
        f"#!{sys.executable}\nimport os,sys\n"
        "sys.exit(0 if sys.argv[1:3]==['link','show'] and "
        "sys.argv[3] in os.environ['PRESENT_BRIDGES'].split() else 1)\n"
    )
    ip.chmod(0o755)
    implementation = """import json,os,sys
from pathlib import Path
p=Path(os.environ['RULE_STATE'])
data=json.loads(p.read_text()) if p.exists() else {}
rules=data.setdefault(Path(sys.argv[0]).name,{'INPUT':[]})
op,chain,*args=sys.argv[1:]
status=0
if op=='-N':
    if chain in rules: status=1
    else: rules[chain]=[]
elif op=='-F': rules[chain]=[]
elif op=='-A': rules[chain].append(args)
elif op=='-I': rules[chain].insert(int(args[0])-1,args[1:])
elif op=='-C': status=0 if args in rules.get(chain,[]) else 1
else: raise AssertionError(op)
p.write_text(json.dumps(data))
sys.exit(status)
"""
    for name in ["iptables", "ip6tables"]:
        target = binary / name
        target.write_text(f"#!{sys.executable}\n" + implementation)
        target.chmod(0o755)

    def run(bridge, present):
        result = subprocess.run(
            ["/bin/bash"],
            input=template(bridge),
            text=True,
            capture_output=True,
            timeout=10,
            env={
                **os.environ,
                "PATH": f"{binary}:/usr/bin:/bin",
                "RULE_STATE": str(state),
                "PRESENT_BRIDGES": " ".join(present),
            },
        )
        assert result.returncode == 0, result.stderr
        return json.loads(state.read_text())

    return run


def assert_boundary(rules, allowed_bridge=None):
    for family in ["iptables", "ip6tables"]:
        expected = [["-i", "lo", "-j", "RETURN"]]
        if allowed_bridge:
            expected.append(["-i", allowed_bridge, "-j", "RETURN"])
        expected.append(["-j", "DROP"])
        assert rules[family]["MAC_OPENSH_GW"] == expected
        assert rules[family]["INPUT"] == [["-p", "tcp", "--dport", "17670", "-j", "MAC_OPENSH_GW"]]


def test_boot_without_old_bridge_still_installs_both_family_boundaries(firewall):
    assert_boundary(firewall("br-retired", ["docker0", "br-unrelated"]))


def test_present_bridge_is_exact_and_reapplication_does_not_duplicate_jump(firewall):
    for _ in range(2):
        assert_boundary(
            firewall("br-openshell", ["br-openshell", "docker0", "br-unrelated"]),
            "br-openshell",
        )


def test_disappearing_bridge_removes_its_access_and_keeps_the_deny_rule(firewall):
    assert_boundary(firewall("br-old", ["br-old"]), "br-old")
    assert_boundary(firewall("br-old", ["docker0", "br-unrelated"]))


def test_bootstrap_recreated_bridge_replaces_only_the_exact_allowed_interface(firewall):
    assert_boundary(firewall("br-old", ["br-old"]), "br-old")
    assert_boundary(firewall("br-new", ["br-new", "br-unrelated"]), "br-new")
