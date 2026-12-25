"""Where the backend runs, as far as the folders it can read go (#139).

In Docker the backend sees only its own volumes: the folder the compose file
mounts from the host's `KNOTLORE_SOURCES` setting, and the bundled sample.
The backend image sets `KNOTLORE_IN_CONTAINER=1` and `KNOTLORE_SAMPLE_DIR`;
the compose file adds `KNOTLORE_SOURCES_DIR`, where the mount is inside the
container, and `KNOTLORE_SOURCES_HOST`, the host folder it comes from."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

# The compose file's setting for the host folder mounted at the sources path.
SOURCES_SETTING = "KNOTLORE_SOURCES"


@dataclass(frozen=True)
class DockerRuntime:
    """Each path is None when the container doesn't have it, such as the image
    run without the compose file."""

    sources_path: str | None
    sources_host: str | None
    sample_path: str | None

    def missing_folder_hint(self) -> str:
        """What to tell someone whose folder the container can't find."""
        visible = []
        if self.sources_path:
            visible.append(self.sources_path)
        if self.sample_path:
            visible.append(f"the sample project ({self.sample_path})")
        sees = f"can only see {' and '.join(visible)}" if visible else "can only see its own volumes"
        if self.sources_path is None:
            return f"Knotlore runs in Docker, where it {sees}. Mount the folder into the backend container."
        host = f" (now {self.sources_host})" if self.sources_host else ""
        return (
            f"Knotlore runs in Docker, where it {sees}. Put the folder under {SOURCES_SETTING} "
            f"on the host{host} and enter it as {self.sources_path}/<name>."
        )

    def empty_folder_hint(self) -> str:
        """An empty folder in Docker is often a host folder that isn't mounted."""
        if self.sources_path is None:
            return "In Docker, check that the folder is mounted into the backend container."
        host = f" (now {self.sources_host})" if self.sources_host else ""
        return (
            f"In Docker, check that the folder is under {SOURCES_SETTING} on the host{host}, "
            f"which the container sees as {self.sources_path}."
        )


def docker_runtime(env: Mapping[str, str]) -> DockerRuntime | None:
    """The Docker side of `env`, or None outside a container."""
    if env.get("KNOTLORE_IN_CONTAINER") != "1":
        return None
    return DockerRuntime(
        sources_path=env.get("KNOTLORE_SOURCES_DIR") or None,
        sources_host=env.get("KNOTLORE_SOURCES_HOST") or None,
        sample_path=env.get("KNOTLORE_SAMPLE_DIR") or None,
    )
