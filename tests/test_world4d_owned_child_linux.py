"""Actual Linux guardian controls; requires the SAME approved sandbox as originals.

New platform guards do not skip or change either original lifecycle test. Every
sacrificial payload has an autonomous18s deadline; test failures cannot require
numeric-PID guessing for cleanup. No custom-clone capability claim is made.
"""

import errno
import json
import os
from pathlib import Path
import signal
import selectors
import socket
import subprocess
import sys
import time

import pytest

from mac import world4d_owned_child as owned

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux subreaper integration"
)


def eventually(condition, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = condition()
            if result:
                return result
        except (OSError, ValueError):
            pass
        time.sleep(0.02)
    raise AssertionError("owned fixture did not reach required state")


def listening(port):
    with socket.socket() as sock:
        sock.settimeout(0.1)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def port_number():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def denied_group_helper(tmp_path, monkeypatch):
    # Instrument the ACTUALLY EXECUTED helper copy, not the test parent's os.
    # No product permission knob or runtime/policy change exists for this.
    source = Path(owned.__file__).read_text()
    marker = 'if __name__ == "__main__":'
    assert source.count(marker) == 1
    injection = """
def _fixture_group_denial(self, payload, decide):
    decide()
    raise PermissionError(errno.EPERM, "forced own-group test")
_Kernel.group_signal = _fixture_group_denial

"""
    helper = tmp_path / "forced-group-helper.py"
    helper.write_text(source.replace(marker, injection + marker))
    monkeypatch.setattr(owned, "_HELPER", helper)
    return helper


TREE = """
import json,os,signal,socket,sys,time
from pathlib import Path
port=int(sys.argv[1]); ready=Path(sys.argv[2]); leader_exit=sys.argv[3]=='exit'
end=time.monotonic()+18
signal.signal(signal.SIGTERM, signal.SIG_IGN)
first=os.fork()
if first==0:
    os.setsid()
    second=os.fork()
    if second:
        os._exit(0)
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        sock.bind(('127.0.0.1',port));sock.listen();sock.settimeout(.05)
        ready.write_text(json.dumps({'ready':True}))
        while time.monotonic()<end:
            try:
                conn,_=sock.accept();conn.close()
            except TimeoutError:
                pass
    os._exit(0)
while not ready.exists() and time.monotonic()<end:
    time.sleep(.01)
if leader_exit:
    os._exit(0)
while time.monotonic()<end:
    time.sleep(.05)
"""


def start_tree(tmp_path, *, leader_exit=False):
    port = port_number()
    ready = tmp_path / "listener-ready.json"
    child = owned.OwnedChild.start(
        [sys.executable, "-c", TREE, str(port), str(ready), "exit" if leader_exit else "stay"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        telemetry_dir=tmp_path,
    )
    try:
        eventually(lambda: ready.exists() and listening(port))
        return child, port
    except BaseException:
        finish(child)
        raise


def finish(child):
    # Closing the owned control writer forces cleanup. Never guess numeric
    # targets, including if an earlier assertion encountered a custody failure.
    failing = sys.exc_info()[0] is not None
    try:
        child.stop(force=True)
    except owned.CustodyError:
        if not failing:
            raise
    finally:
        for stream in (child._process.stdin, child._process.stdout, child._process.stderr):
            if stream is not None:
                stream.close()


def test_real_forced_eperm_nested_term_ignoring_listener_drains(tmp_path, denied_group_helper):
    child, port = start_tree(tmp_path)
    try:
        started = time.monotonic()
        child.stop()
        elapsed = time.monotonic() - started
        assert elapsed <= owned.TERM_SECONDS + owned.KILL_SECONDS + 0.5
        assert not listening(port)
        assert child._drained and type(child.returncode) is int
        events = [json.loads(line) for line in child.telemetry_path.read_text().splitlines()]
        assert any(e["operation"] == "group" and e["errno"] == errno.EPERM for e in events)
        assert any(e["operation"] == "child" for e in events)
        assert events[-1]["operation"] == "drained"
        assert all(
            set(e)
            == {
                "phase",
                "operation",
                "errno",
                "children",
                "terminal",
                "deadline",
                "payload_status_present",
            }
            for e in events
        )
    finally:
        finish(child)


def test_exited_payload_still_drains_detached_adopted_listener(tmp_path, denied_group_helper):
    child, port = start_tree(tmp_path, leader_exit=True)
    try:
        # wait observes keeper completion, not merely the original leader's exit.
        assert child.wait(timeout=12) == 0
        assert not listening(port)
        child.stop()
        assert child._drained
    finally:
        finish(child)


def test_explicit_force_poll_and_wait_keep_one_first_stop(tmp_path, denied_group_helper):
    child, port = start_tree(tmp_path)
    try:
        assert child.poll() is None
        with pytest.raises(subprocess.TimeoutExpired):
            child.wait(timeout=0.01)
        child.request_stop()
        first = child._first_stop
        child.request_stop(force=True)
        child.stop(force=True)
        assert child._first_stop == first
        assert not listening(port)
    finally:
        finish(child)


def test_stdio_env_cwd_and_payload_exit_are_preserved(tmp_path):
    code = "import os,sys; print(os.path.basename(os.getcwd())+':'+sys.stdin.readline().strip());sys.exit(7)"
    result = owned.OwnedChild.run(
        [sys.executable, "-c", code],
        input="payload-data\n",
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=3,
    )
    assert result.returncode == 7
    assert result.stdout == tmp_path.name + ":payload-data\n"
    assert result.stderr == ""


def test_communicate_timeout_cleans_before_raising(tmp_path, denied_group_helper):
    child, port = start_tree(tmp_path)
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            child.communicate(timeout=0.05)
        assert child._drained and not listening(port)
    finally:
        finish(child)


def test_foreign_sibling_listener_survives_owned_cleanup(tmp_path, denied_group_helper):
    foreign_port = port_number()
    foreign = subprocess.Popen(
        [
            sys.executable,
            "-c",
            """
import select,socket,sys,time
with socket.socket() as sock:
 sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
 sock.bind(('127.0.0.1',int(sys.argv[1])));sock.listen();print('ready',flush=True)
 end=time.monotonic()+18
 while time.monotonic()<end:
  ready,_,_=select.select([sock,sys.stdin],[],[],.1)
  if sys.stdin in ready and not sys.stdin.buffer.read(1):break
  if sock in ready:
   conn,_=sock.accept();conn.close()
""",
            str(foreign_port),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    child = None
    try:
        eventually(lambda: listening(foreign_port))
        child, port = start_tree(tmp_path)
        child.stop(force=True)
        assert not listening(port)
        assert foreign.poll() is None and listening(foreign_port)
    finally:
        if child is not None:
            finish(child)
        foreign.stdin.close()  # owned sacrificial EOF cleanup, not a signal
        foreign.wait(timeout=2)
        foreign.stdout.close()


def test_supervisor_sigkill_eof_drains_without_payload_watchdog(tmp_path, denied_group_helper):
    port = port_number()
    ready = tmp_path / "crash-listener.json"
    driver = """
import importlib.util,sys,time
spec=importlib.util.spec_from_file_location('owned_private',sys.argv[1])
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
m._HELPER=__import__('pathlib').Path(sys.argv[2])
reader,writer=m.os.pipe()
child=m.OwnedChild.start([sys.executable,'-c',sys.argv[3],sys.argv[4],sys.argv[5],'stay'],parent_reader=reader,telemetry_dir=sys.argv[6])
m.os.close(reader)
time.sleep(18)
"""
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            driver,
            owned.__file__,
            str(denied_group_helper),
            TREE,
            str(port),
            str(ready),
            str(tmp_path),
        ]
    )
    try:
        eventually(lambda: ready.exists() and listening(port))
        proc.kill()  # exact own direct supervisor, as in the ORIGINAL crash test
        proc.wait(timeout=5)
        eventually(lambda: not listening(port), timeout=10)
        events = [
            json.loads(line)
            for p in tmp_path.glob("guardian-*.jsonl")
            for line in p.read_text().splitlines()
        ]
        assert any(e["operation"] == "failure" or e["operation"] == "eof" for e in events)
    finally:
        # If test failed before SIGKILL, its own supervisor has an autonomous
        # deadline; no numeric guardian/descendant recovery is attempted.
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_real_group_esrch_still_accounts_for_children(tmp_path, monkeypatch):
    source = Path(owned.__file__).read_text()
    injection = '\ndef _missing_group(self,payload,decide):\n    decide()\n    raise ProcessLookupError(errno.ESRCH,"forced own group")\n_Kernel.group_signal=_missing_group\n\n'
    helper = tmp_path / "missing-group-helper.py"
    helper.write_text(
        source.replace('if __name__ == "__main__":', injection + 'if __name__ == "__main__":')
    )
    monkeypatch.setattr(owned, "_HELPER", helper)
    child, port = start_tree(tmp_path)
    try:
        child.stop(force=True)
        assert child._drained and not listening(port)
        events = [json.loads(line) for line in child.telemetry_path.read_text().splitlines()]
        assert any(e["operation"] == "group" and e["errno"] == errno.ESRCH for e in events)
        assert any(e["operation"] == "child" for e in events)
    finally:
        finish(child)


def test_missing_executable_has_no_false_ready(tmp_path, monkeypatch):
    processes = []
    original = owned.subprocess.Popen

    def capture(*args, **kwargs):
        process = original(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(owned.subprocess, "Popen", capture)
    with pytest.raises(owned.CustodyError):
        owned.OwnedChild.start([str(tmp_path / "missing-payload")])
    for process in processes:
        assert process.wait(timeout=12) != 0


def test_large_private_configuration_is_not_limited_to_pipe_capacity():
    value = "x" * 100_000
    result = owned.OwnedChild.run(
        [sys.executable, "-c", "import sys;print(len(sys.argv[1]))", value],
        capture_output=True,
        text=True,
        timeout=3,
    )
    assert result.returncode == 0 and result.stdout == "100000\n"


def test_payload_has_no_keeper_control_or_telemetry_descriptors(tmp_path):
    code = """
import json,os,stat
leaks=[]
for name in os.listdir('/proc/self/fd'):
 fd=int(name)
 if fd<3:continue
 try:
  info=os.fstat(fd)
 except OSError:continue
 if stat.S_ISFIFO(info.st_mode):leaks.append(fd)
print(json.dumps(leaks))
"""
    result = owned.OwnedChild.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        telemetry_dir=tmp_path,
        timeout=3,
    )
    assert result.returncode == 0 and json.loads(result.stdout) == []


def test_late_term_handler_generation_shares_original_stop_deadline(tmp_path, denied_group_helper):
    port = port_number()
    ready = tmp_path / "late-listener.json"
    code = """
import os,signal,socket,sys,time
from pathlib import Path
end=time.monotonic()+18;made=False
port=int(sys.argv[1]);ready=Path(sys.argv[2])
def term(_signal,_frame):
 global made
 if made:return
 made=True
 time.sleep(.2)
 pid=os.fork()
 if pid==0:
  signal.signal(signal.SIGTERM,signal.SIG_IGN)
  with socket.socket() as sock:
   sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
   sock.bind(('127.0.0.1',port));sock.listen();sock.settimeout(.05)
   ready.write_text('ready')
   while time.monotonic()<end:
    try:
     conn,_=sock.accept();conn.close()
    except TimeoutError:pass
  os._exit(0)
 os._exit(0)
signal.signal(signal.SIGTERM,term)
print('handler-ready',flush=True)
while time.monotonic()<end:time.sleep(.05)
"""
    child = owned.OwnedChild.start(
        [sys.executable, "-c", code, str(port), str(ready)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        telemetry_dir=tmp_path,
    )
    try:
        # Reading the fixed payload line ensures TERM handler installation;
        # it is not a sleep-based readiness guess or raw process diagnostic.
        with selectors.DefaultSelector() as readable:
            readable.register(child._process.stdout, selectors.EVENT_READ)
            assert readable.select(3), "owned handler did not become ready"
            assert child._process.stdout.readline() == b"handler-ready\n"
        child.request_stop()
        first = child._first_stop
        eventually(lambda: ready.exists() and listening(port))
        child.stop()
        assert not listening(port)
        assert child._first_stop == first
        events = [json.loads(line) for line in child.telemetry_path.read_text().splitlines()]
        assert all(
            e["deadline"] == first + owned.TERM_SECONDS + owned.KILL_SECONDS
            for e in events
            if e["deadline"] is not None
        )
        assert any(e["children"] >= 2 for e in events)
    finally:
        finish(child)


def test_nonpython_payload_restores_normal_popen_sigpipe_semantics():
    result = owned.OwnedChild.run(
        ["/bin/sh", "-c", "kill -PIPE $$; printf unexpected"],
        capture_output=True,
        text=True,
        timeout=3,
    )
    assert result.returncode == -signal.SIGPIPE
    assert result.stdout == ""
