"""Runs local plugins (ADR-0039): start, stop, status, autostart, shutdown.

Processes are launched through the `Launcher` protocol, so tests use a fake
and never spawn `uv`. The real `SubprocessLauncher` starts each plugin in
its own process group and stops it by terminating the whole tree, because
`uv run` leaves the Python it spawned behind if only `uv` is killed.

Status is worked out when asked (no background poller): a process that has
exited on its own is `crashed`, with its last lines of output; otherwise the
plugin's health is probed. It is `starting` until the first healthy probe,
`unhealthy` if none comes within the grace period or a later probe fails.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

import psutil

from app.plugins.credentials import CredentialStore
from app.plugins.manifest import Manifest
from app.plugins.store import PluginStore

logger = logging.getLogger(__name__)

START_GRACE_SECONDS = 15.0
STOP_TIMEOUT_SECONDS = 5.0
OUTPUT_TAIL_LINES = 50

# What a plugin inherits from the backend's environment: enough to find
# executables, a home and temp dir, uv's cache, and the proxy. Nothing else,
# so the backend's own secrets never reach a plugin.
_ALLOWED_ENV = frozenset(
    {
        "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC",
        "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
        "TEMP", "TMP", "TMPDIR", "LANG", "LANGUAGE", "TZ",
        "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
        "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE",
    }
)
_ALLOWED_ENV_PREFIXES = ("UV_", "XDG_", "LC_")

State = Literal[
    "stopped", "starting", "running", "unhealthy", "crashed", "port_in_use", "reachable", "unreachable"
]


class PluginConflictError(Exception):
    """The plugin can't be started in its current state (HTTP 409)."""


class LaunchError(Exception):
    """The plugin's command couldn't be launched at all."""


class Process(Protocol):
    def poll(self) -> int | None: ...
    def output_tail(self) -> list[str]: ...
    def stop(self, timeout: float) -> None: ...


class Launcher(Protocol):
    def launch(self, argv: Sequence[str], cwd: Path, env: Mapping[str, str]) -> Process: ...


class HealthProber(Protocol):
    def http_ok(self, url: str, via_proxy: bool = False) -> bool: ...
    def http_any(self, url: str, via_proxy: bool = False) -> bool: ...
    def tcp(self, host: str, port: int) -> bool: ...


@dataclass(frozen=True)
class Status:
    state: State
    exit_code: int | None = None
    log_tail: list[str] = field(default_factory=list)


def _kill_tree(pid: int, timeout: float) -> None:
    try:
        parent = psutil.Process(pid)
        procs = [*parent.children(recursive=True), parent]
    except psutil.NoSuchProcess:
        return
    for p in procs:
        try:
            p.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(procs, timeout=timeout)
    for p in alive:
        try:
            p.kill()
        except psutil.NoSuchProcess:
            pass
    psutil.wait_procs(alive, timeout=timeout)


class _PopenProcess:
    def __init__(self, popen: subprocess.Popen[str]) -> None:
        self._popen = popen
        self._tail: deque[str] = deque(maxlen=OUTPUT_TAIL_LINES)
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        assert self._popen.stdout is not None
        for line in self._popen.stdout:
            self._tail.append(line.rstrip("\r\n"))

    def poll(self) -> int | None:
        return self._popen.poll()

    def output_tail(self) -> list[str]:
        return list(self._tail)

    def stop(self, timeout: float) -> None:
        if self._popen.poll() is None:
            _kill_tree(self._popen.pid, timeout)
        try:
            self._popen.wait(timeout)
        except subprocess.TimeoutExpired:
            logger.warning("plugin process %s did not exit", self._popen.pid)
        self._reader.join(timeout=1)


class SubprocessLauncher:
    """Launches a plugin as a child process in its own process group, with
    stdout and stderr merged into a rolling tail."""

    def launch(self, argv: Sequence[str], cwd: Path, env: Mapping[str, str]) -> Process:
        kwargs: dict[str, object] = {}
        if sys.platform == "win32":  # a check mypy understands, so each OS type-checks its own branch
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        else:
            kwargs["start_new_session"] = True
        popen = subprocess.Popen(  # noqa: S603 - argv from a manifest on disk, never from the API
            list(argv),
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **kwargs,  # type: ignore[call-overload]
        )
        return _PopenProcess(popen)


def probe_host(bind: str) -> str:
    """Where the backend reaches a plugin bound to `bind`."""
    return "127.0.0.1" if bind in ("", "0.0.0.0", "::", "localhost") else bind


@dataclass
class _Running:
    process: Process
    started_at: float
    seen_healthy: bool = False


class Supervisor:
    def __init__(
        self,
        *,
        launcher: Launcher,
        prober: HealthProber,
        credentials: CredentialStore,
        store: PluginStore,
        bind: str,
        base_env: Mapping[str, str],
        clock: Callable[[], float] = time.monotonic,
        start_grace: float = START_GRACE_SECONDS,
    ) -> None:
        self._launcher = launcher
        self._prober = prober
        self._credentials = credentials
        self._store = store
        self._bind = bind
        self._base_env = dict(base_env)
        self._clock = clock
        self._start_grace = start_grace
        self._running: dict[str, _Running] = {}
        self._crashed: dict[str, Status] = {}
        # One lock per plugin, so a slow start or stop of one plugin (a 2 s
        # probe, a 5 s kill) never holds up another plugin's status.
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    def _lock(self, plugin_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(plugin_id, threading.Lock())

    @property
    def bind(self) -> str:
        return self._bind

    # --- environment and command -----------------------------------------

    def _child_env(self, manifest: Manifest) -> dict[str, str]:
        env = {
            k: v
            for k, v in self._base_env.items()
            if k.upper() in _ALLOWED_ENV or k.upper().startswith(_ALLOWED_ENV_PREFIXES)
        }
        env.update(self._credentials.env_for(manifest))
        env["PYTHONUNBUFFERED"] = "1"
        env["KNOTLORE_BIND"] = self._bind
        env["KNOTLORE_MCP_PORT"] = str(manifest.run.port)
        return env

    @staticmethod
    def _resolve(argv: Sequence[str], cwd: Path, env: Mapping[str, str]) -> list[str]:
        program = argv[0]
        if os.sep in program or (os.altsep and os.altsep in program):
            candidate = Path(program) if Path(program).is_absolute() else cwd / program
            resolved = shutil.which(str(candidate))
        else:
            path = next((v for k, v in env.items() if k.upper() == "PATH"), None)
            resolved = shutil.which(program, path=path)
        if resolved is None:
            raise LaunchError(f"{program!r} was not found (is it installed and on PATH?)")
        return [resolved, *argv[1:]]

    # --- lifecycle --------------------------------------------------------

    def is_enabled(self, manifest: Manifest) -> bool:
        stored = self._store.enabled(manifest.id)
        return manifest.tier == "core" if stored is None else stored

    def start(self, manifest: Manifest) -> None:
        with self._lock(manifest.id):
            running = self._running.get(manifest.id)
            if running is not None:
                if running.process.poll() is None:
                    self._store.set_enabled(manifest.id, True)
                    return
                running.process.stop(STOP_TIMEOUT_SECONDS)  # reap it and its output reader
            missing = self._credentials.missing_required(manifest)
            if missing:
                raise PluginConflictError(f"required credentials are not set: {', '.join(missing)}")
            if self._prober.tcp(probe_host(self._bind), manifest.run.port):
                raise PluginConflictError(
                    f"port {manifest.run.port} is already in use by a process Knotlore didn't start"
                )
            env = self._child_env(manifest)
            try:
                argv = self._resolve(manifest.run.command, manifest.folder, env)
            except LaunchError as exc:
                if self._base_env.get("KNOTLORE_IN_CONTAINER") == "1":
                    raise LaunchError(
                        f"{exc}. Local plugins can't run inside the Knotlore Docker image, which has no "
                        "plugin runtimes; run Knotlore outside Docker to use them (ADR-0039)"
                    ) from exc
                raise
            try:
                process = self._launcher.launch(argv, manifest.folder, env)
            except OSError as exc:
                raise LaunchError(f"couldn't start {argv[0]!r}: {exc}") from exc
            self._crashed.pop(manifest.id, None)
            self._running[manifest.id] = _Running(process, self._clock())
            self._store.set_enabled(manifest.id, True)

    def stop(self, manifest: Manifest) -> None:
        # Held until the process is gone, so a Start racing this Stop can't
        # mistake our own dying process for someone else's on the port.
        with self._lock(manifest.id):
            self._store.set_enabled(manifest.id, False)
            self._crashed.pop(manifest.id, None)
            running = self._running.pop(manifest.id, None)
            if running is not None:
                running.process.stop(STOP_TIMEOUT_SECONDS)

    def autostart(self, manifests: Iterable[Manifest]) -> None:
        for manifest in manifests:
            if not self.is_enabled(manifest):
                continue
            try:
                self.start(manifest)
            except (PluginConflictError, LaunchError) as exc:
                logger.warning("not starting plugin %s: %s", manifest.id, exc)

    def shutdown(self) -> None:
        """Stop every process without touching the enabled flags, so the next
        boot brings back what was running."""
        for plugin_id in list(self._running):
            with self._lock(plugin_id):
                running = self._running.pop(plugin_id, None)
                if running is not None:
                    running.process.stop(STOP_TIMEOUT_SECONDS)

    # --- status -----------------------------------------------------------

    def _healthy(self, manifest: Manifest) -> bool:
        host = probe_host(self._bind)
        if manifest.health_path:
            return self._prober.http_ok(f"http://{host}:{manifest.run.port}{manifest.health_path}")
        return self._prober.tcp(host, manifest.run.port)

    def status(self, manifest: Manifest) -> Status:
        with self._lock(manifest.id):
            running = self._running.get(manifest.id)
            if running is not None:
                exit_code = running.process.poll()
                if exit_code is not None:
                    running.process.stop(STOP_TIMEOUT_SECONDS)  # already exited: just reaps it
                    crashed = Status("crashed", exit_code, running.process.output_tail())
                    self._crashed[manifest.id] = crashed
                    del self._running[manifest.id]
                    return crashed
            elif manifest.id in self._crashed:
                return self._crashed[manifest.id]

        if running is None:
            if self._prober.tcp(probe_host(self._bind), manifest.run.port):
                return Status("port_in_use")
            return Status("stopped")

        if self._healthy(manifest):
            running.seen_healthy = True
            return Status("running")
        if not running.seen_healthy and self._clock() - running.started_at < self._start_grace:
            return Status("starting")
        return Status("unhealthy", log_tail=running.process.output_tail())
