"""Where the backend runs (#139), so the UI's path hints and errors needn't guess.

    GET    /runtime           -> {docker: {sources_path, sources_host, sources_setting, sample_path} | null}
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api._models import ResponseModel
from app.runtime import SOURCES_SETTING, DockerRuntime


class DockerOut(ResponseModel):
    # Where the host folder is mounted inside the container, and the host
    # folder itself as the compose file was given it. Null without the mount.
    sources_path: str | None
    sources_host: str | None
    # The compose setting that names the host folder.
    sources_setting: str
    # The bundled sample project inside the container.
    sample_path: str | None


class RuntimeOut(ResponseModel):
    # Null outside Docker.
    docker: DockerOut | None


def create_runtime_router(docker: DockerRuntime | None) -> APIRouter:
    router = APIRouter(tags=["runtime"])

    @router.get("/runtime", response_model=RuntimeOut)
    async def runtime() -> RuntimeOut:
        if docker is None:
            return RuntimeOut(docker=None)
        return RuntimeOut(
            docker=DockerOut(
                sources_path=docker.sources_path,
                sources_host=docker.sources_host,
                sources_setting=SOURCES_SETTING,
                sample_path=docker.sample_path,
            )
        )

    return router
