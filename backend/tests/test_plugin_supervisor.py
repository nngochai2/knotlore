"""The local plugin supervisor (ADR-0039), against a fake launcher and
prober, plus one test that spawns real processes to prove Stop kills the
whole tree."""

from __future__ import annotations

import os
import socket
import sqlite3
import sys
import textwrap
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

import psutil
import pytest

from app.plugins.credentials import CredentialStore
from app.plugins.manifest import CredentialField, Manifest, RunSpec
from app.plugins.store import PluginStore
from app.plugins.supervisor import (
    LaunchError,
    PluginConflictError,
    SubprocessLauncher,
    Supervisor,
)


class FakeProcess:
    def __init__(self) -> None:
        self.exit_code: int | None = None
        self.stopped = False
        self.lines = ["booting", "listening"]

    def poll(self) -> int | None:
        return self.exit_code

    def output_tail(self) -> list[str]:
        return list(self.lines)

    def stop(self, timeout: float) -> None:
        self.stopped = True
        self.exit_code = -15


class FakeLauncher:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], Path, dict[str, str]]] = []
        self.processes: list[FakeProcess] = []

    def launch(self, argv: Sequence[str], cwd: Path, env: Mapping[str, str]) -> FakeProcess:
        self.calls.append((list(argv), cwd, dict(env)))
        proc = FakeProcess()
        self.processes.append(proc)
        return proc


class FakeProber:
    def __init__(self) -> None:
        self.healthy: set[str] = set()
        self.open_ports: set[int] = set()
        self.http_calls: list[str] = []

    def http_ok(self, url: str, via_proxy: bool = False) -> bool:
        self.http_calls.append(url)
        return url in self.healthy

    def http_any(self, url: str, via_proxy: bool = False) -> bool:
        return url in self.healthy

    def tcp(self, host: str, port: int) -> bool:
        return port in self.open_ports


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _manifest(
    tmp_path: Path,
    plugin_id: str = "demo",
    tier: str = "example",
    health_path: str | None = "/health",
    credentials: tuple[CredentialField, ...] = (),
) -> Manifest:
    folder = tmp_path / plugin_id
    folder.mkdir(exist_ok=True)
    return Manifest(
        id=plugin_id,
        label=plugin_id.title(),
        description="",
        tier=tier,  # type: ignore[arg-type]
        run=RunSpec(command=(sys.executable, "-m", "demo_mcp"), port=8800, mcp_path="/mcp"),
        health_path=health_path,
        credentials=credentials,
        path=folder / "plugin.yml",
    )


@pytest.fixture
def env(tmp_path: Path) -> dict[str, object]:
    launcher = FakeLauncher()
    prober = FakeProber()
    clock = Clock()
    creds = CredentialStore(tmp_path / "data" / "plugins")
    store = PluginStore(sqlite3.connect(":memory:", check_same_thread=False))
    sup = Supervisor(
        launcher=launcher,
        prober=prober,
        credentials=creds,
        store=store,
        bind="127.0.0.1",
        base_env={"PATH": "/usr/bin", "SystemRoot": "C:\\Windows", "KNOTLORE_ADO_PAT": "backend-secret", "UV_CACHE_DIR": "/c"},
        clock=clock,
    )
    return {"launcher": launcher, "prober": prober, "clock": clock, "creds": creds, "store": store, "sup": sup}


HEALTH = "http://127.0.0.1:8800/health"
TOKEN = CredentialField(key="DEMO_TOKEN", label="Token", secret=True, required=True)


def test_start_launches_from_the_plugin_folder_with_an_allowlisted_env(env, tmp_path: Path) -> None:
    sup, launcher, creds = env["sup"], env["launcher"], env["creds"]
    m = _manifest(tmp_path, credentials=(TOKEN,))
    creds.write(m, {"DEMO_TOKEN": "tok"})

    sup.start(m)

    (argv, cwd, child_env), = launcher.calls
    assert argv[1:] == ["-m", "demo_mcp"]
    assert Path(argv[0]).name.lower().startswith("python")
    assert cwd == m.folder
    assert child_env["DEMO_TOKEN"] == "tok"
    assert child_env["KNOTLORE_BIND"] == "127.0.0.1"
    assert child_env["KNOTLORE_MCP_PORT"] == "8800"
    assert child_env["PATH"] == "/usr/bin"
    assert child_env["SystemRoot"] == "C:\\Windows"
    assert child_env["UV_CACHE_DIR"] == "/c"
    assert "KNOTLORE_ADO_PAT" not in child_env
    assert env["store"].enabled("demo") is True


def test_a_missing_command_is_a_launch_error(env, tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    m = Manifest(**{**m.__dict__, "run": RunSpec(command=("no-such-binary-xyz",), port=8800, mcp_path="/mcp")})

    with pytest.raises(LaunchError) as exc:
        env["sup"].start(m)

    assert "no-such-binary-xyz" in str(exc.value)


def test_a_missing_command_in_the_docker_image_says_local_plugins_need_a_non_docker_install(
    env, tmp_path: Path
) -> None:
    """The backend image has no plugin runtimes (ADR-0039, ADR-0040); it sets
    KNOTLORE_IN_CONTAINER=1 so the error can say why, not just what."""
    sup = Supervisor(
        launcher=env["launcher"],
        prober=env["prober"],
        credentials=env["creds"],
        store=env["store"],
        bind="0.0.0.0",
        base_env={"PATH": "/usr/bin", "KNOTLORE_IN_CONTAINER": "1"},
    )
    m = _manifest(tmp_path)
    m = Manifest(**{**m.__dict__, "run": RunSpec(command=("no-such-binary-xyz",), port=8800, mcp_path="/mcp")})

    with pytest.raises(LaunchError) as exc:
        sup.start(m)

    assert "no-such-binary-xyz" in str(exc.value)
    assert "Docker" in str(exc.value)


def test_start_is_refused_while_a_required_credential_is_unset(env, tmp_path: Path) -> None:
    m = _manifest(tmp_path, credentials=(TOKEN,))

    with pytest.raises(PluginConflictError) as exc:
        env["sup"].start(m)

    assert "DEMO_TOKEN" in str(exc.value)
    assert env["launcher"].calls == []


def test_start_is_refused_when_something_else_holds_the_port(env, tmp_path: Path) -> None:
    env["prober"].open_ports.add(8800)

    with pytest.raises(PluginConflictError) as exc:
        env["sup"].start(_manifest(tmp_path))

    assert "8800" in str(exc.value)
    assert env["launcher"].calls == []


def test_start_twice_does_not_launch_twice(env, tmp_path: Path) -> None:
    m = _manifest(tmp_path)
    env["sup"].start(m)
    env["prober"].open_ports.add(8800)  # our own process now holds it

    env["sup"].start(m)

    assert len(env["launcher"].calls) == 1


def test_status_moves_from_starting_to_running(env, tmp_path: Path) -> None:
    sup, prober = env["sup"], env["prober"]
    m = _manifest(tmp_path)
    sup.start(m)

    assert sup.status(m).state == "starting"
    prober.healthy.add(HEALTH)
    assert sup.status(m).state == "running"


def test_never_healthy_within_the_grace_period_is_unhealthy(env, tmp_path: Path) -> None:
    sup, clock = env["sup"], env["clock"]
    m = _manifest(tmp_path)
    sup.start(m)

    clock.now += 14
    assert sup.status(m).state == "starting"
    clock.now += 2
    assert sup.status(m).state == "unhealthy"


def test_a_running_plugin_that_stops_answering_is_unhealthy(env, tmp_path: Path) -> None:
    sup, prober = env["sup"], env["prober"]
    m = _manifest(tmp_path)
    sup.start(m)
    prober.healthy.add(HEALTH)
    assert sup.status(m).state == "running"

    prober.healthy.clear()

    assert sup.status(m).state == "unhealthy"


def test_without_a_health_path_a_tcp_connect_counts(env, tmp_path: Path) -> None:
    sup, prober = env["sup"], env["prober"]
    m = _manifest(tmp_path, health_path=None)
    sup.start(m)
    prober.open_ports.add(8800)

    assert sup.status(m).state == "running"
    assert prober.http_calls == []


def test_a_process_that_exits_is_crashed_with_its_output_and_not_restarted(env, tmp_path: Path) -> None:
    sup, launcher = env["sup"], env["launcher"]
    m = _manifest(tmp_path)
    sup.start(m)
    launcher.processes[0].exit_code = 3
    launcher.processes[0].lines = ["Traceback", "boom"]

    status = sup.status(m)

    assert status.state == "crashed"
    assert status.exit_code == 3
    assert status.log_tail == ["Traceback", "boom"]
    assert sup.status(m).state == "crashed"
    assert len(launcher.calls) == 1


def test_start_after_a_crash_launches_again(env, tmp_path: Path) -> None:
    sup, launcher = env["sup"], env["launcher"]
    m = _manifest(tmp_path)
    sup.start(m)
    launcher.processes[0].exit_code = 1
    sup.status(m)

    sup.start(m)

    assert len(launcher.calls) == 2
    assert sup.status(m).state == "starting"


def test_stop_stops_the_process_and_clears_enabled(env, tmp_path: Path) -> None:
    sup, launcher = env["sup"], env["launcher"]
    m = _manifest(tmp_path)
    sup.start(m)

    sup.stop(m)

    assert launcher.processes[0].stopped
    assert sup.status(m).state == "stopped"
    assert env["store"].enabled("demo") is False


def test_a_port_held_by_another_process_is_reported_not_adopted(env, tmp_path: Path) -> None:
    env["prober"].open_ports.add(8800)

    assert env["sup"].status(_manifest(tmp_path)).state == "port_in_use"


def test_core_plugins_are_enabled_by_default_and_others_are_not(env, tmp_path: Path) -> None:
    sup = env["sup"]

    assert sup.is_enabled(_manifest(tmp_path, "core", tier="core"))
    assert not sup.is_enabled(_manifest(tmp_path, "demo"))

    env["store"].set_enabled("core", False)
    assert not sup.is_enabled(_manifest(tmp_path, "core", tier="core"))


def test_autostart_starts_enabled_plugins_and_skips_the_rest(env, tmp_path: Path) -> None:
    sup, launcher = env["sup"], env["launcher"]
    core = _manifest(tmp_path, "core", tier="core")
    off = _manifest(tmp_path, "off")
    on = Manifest(**{**_manifest(tmp_path, "on").__dict__, "run": RunSpec(command=(sys.executable,), port=8801, mcp_path="/mcp")})
    blocked = Manifest(
        **{**_manifest(tmp_path, "blocked", credentials=(TOKEN,)).__dict__, "run": RunSpec(command=(sys.executable,), port=8802, mcp_path="/mcp")}
    )
    env["store"].set_enabled("on", True)
    env["store"].set_enabled("blocked", True)

    sup.autostart([core, off, on, blocked])

    assert sorted(cwd.name for _, cwd, _ in launcher.calls) == ["core", "on"]


def test_shutdown_stops_everything_but_keeps_the_flags(env, tmp_path: Path) -> None:
    sup, launcher = env["sup"], env["launcher"]
    m = _manifest(tmp_path)
    sup.start(m)

    sup.shutdown()

    assert launcher.processes[0].stopped
    assert env["store"].enabled("demo") is True


def test_probes_go_to_loopback_when_bound_to_all_interfaces(tmp_path: Path) -> None:
    prober = FakeProber()
    sup = Supervisor(
        launcher=FakeLauncher(),
        prober=prober,
        credentials=CredentialStore(tmp_path),
        store=PluginStore(sqlite3.connect(":memory:", check_same_thread=False)),
        bind="0.0.0.0",
        base_env={},
    )
    m = _manifest(tmp_path)
    sup.start(m)
    prober.healthy.add(HEALTH)

    assert sup.status(m).state == "running"


# --- real processes -------------------------------------------------------

_GRANDCHILD = textwrap.dedent(
    """
    import socket, sys, time
    s = socket.socket()
    s.bind(("127.0.0.1", int(sys.argv[1])))
    s.listen()
    print("listening", flush=True)
    time.sleep(60)
    """
)

_PARENT = textwrap.dedent(
    """
    import subprocess, sys, time
    child = subprocess.Popen([sys.executable, "-c", sys.argv[1], sys.argv[2]])
    print("child", child.pid, flush=True)
    time.sleep(60)
    """
)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.2)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _wait_for(predicate, timeout: float = 10.0) -> None:  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("timed out")
        time.sleep(0.05)


def test_stop_kills_the_whole_process_tree_and_frees_the_port(tmp_path: Path) -> None:
    port = _free_port()
    proc = SubprocessLauncher().launch(
        [sys.executable, "-c", _PARENT, _GRANDCHILD, str(port)], cwd=tmp_path, env=dict(os.environ)
    )
    try:
        _wait_for(lambda: _port_open(port))
        _wait_for(lambda: any(line.startswith("child ") for line in proc.output_tail()))
        child_pid = int(next(l for l in proc.output_tail() if l.startswith("child ")).split()[1])
        assert "listening" in proc.output_tail()

        proc.stop(timeout=5)

        assert proc.poll() is not None
        _wait_for(lambda: not psutil.pid_exists(child_pid) or psutil.Process(child_pid).status() == psutil.STATUS_ZOMBIE)
        _wait_for(lambda: not _port_open(port))
    finally:
        proc.stop(timeout=1)


def test_output_tail_keeps_the_last_fifty_lines(tmp_path: Path) -> None:
    proc = SubprocessLauncher().launch(
        [sys.executable, "-c", "for i in range(80): print(i)\nraise SystemExit(2)"],
        cwd=tmp_path,
        env=dict(os.environ),
    )
    _wait_for(lambda: proc.poll() is not None)
    _wait_for(lambda: proc.output_tail()[-1:] == ["79"])

    assert proc.poll() == 2
    assert proc.output_tail() == [str(i) for i in range(30, 80)]


def test_a_start_racing_a_stop_waits_for_it_instead_of_reporting_port_in_use(env, tmp_path: Path) -> None:
    import threading

    sup, launcher, prober = env["sup"], env["launcher"], env["prober"]
    m = _manifest(tmp_path)
    sup.start(m)
    prober.open_ports.add(8800)  # our process holds the port
    proc = launcher.processes[0]

    def slow_stop(timeout: float) -> None:
        time.sleep(0.3)
        prober.open_ports.discard(8800)
        proc.stopped = True
        proc.exit_code = -15

    proc.stop = slow_stop  # type: ignore[method-assign]
    stopper = threading.Thread(target=sup.stop, args=(m,))
    stopper.start()
    time.sleep(0.05)

    sup.start(m)  # must not raise "port in use"
    stopper.join()

    assert proc.stopped
    assert len(launcher.calls) == 2


def test_a_slow_start_does_not_block_another_plugins_status(env, tmp_path: Path) -> None:
    import threading

    sup, launcher = env["sup"], env["launcher"]
    slow = _manifest(tmp_path, "slow")
    other = Manifest(**{**_manifest(tmp_path, "other").__dict__, "run": RunSpec(command=(sys.executable,), port=8801, mcp_path="/mcp")})
    release = threading.Event()
    original = launcher.launch

    def blocking_launch(argv, cwd, env_):  # type: ignore[no-untyped-def]
        if cwd.name == "slow":
            release.wait(5)
        return original(argv, cwd, env_)

    launcher.launch = blocking_launch  # type: ignore[method-assign]
    starter = threading.Thread(target=sup.start, args=(slow,))
    starter.start()
    time.sleep(0.05)

    began = time.monotonic()
    assert sup.status(other).state == "stopped"
    assert time.monotonic() - began < 1

    release.set()
    starter.join()
