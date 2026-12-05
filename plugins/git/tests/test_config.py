from __future__ import annotations

import pytest

from git_mcp.config import ConfigError, GitConfig


def test_gitlab_needs_its_token() -> None:
    with pytest.raises(ConfigError, match="GITLAB_TOKEN"):
        GitConfig.from_env({"GIT_PROVIDER": "gitlab", "GITHUB_TOKEN": "x"})


def test_github_needs_its_token() -> None:
    with pytest.raises(ConfigError, match="GITHUB_TOKEN"):
        GitConfig.from_env({"GIT_PROVIDER": "github", "GITLAB_TOKEN": "x"})


def test_the_provider_must_be_named() -> None:
    with pytest.raises(ConfigError, match="GIT_PROVIDER"):
        GitConfig.from_env({"GITLAB_TOKEN": "x"})


def test_gitlab_defaults() -> None:
    config = GitConfig.from_env({"GIT_PROVIDER": "GitLab", "GITLAB_TOKEN": "s3cr3t", "GITLAB_PROJECT_ID": "42"})

    assert config.provider == "gitlab"
    assert config.default_repo == "42"
    assert config.gitlab_url == "https://gitlab.com"
    assert config.ssl_verify is True
    assert config.allow_writes is False
    assert (config.host, config.port) == ("127.0.0.1", 8767)
    assert "s3cr3t" not in repr(config)


def test_knotlore_settings_and_flags() -> None:
    config = GitConfig.from_env(
        {
            "GIT_PROVIDER": "github",
            "GITHUB_TOKEN": "t",
            "GITHUB_REPO": "owner/repo",
            "GIT_ALLOW_WRITES": "true",
            "KNOTLORE_BIND": "0.0.0.0",
            "KNOTLORE_MCP_PORT": "9001",
        }
    )

    assert config.default_repo == "owner/repo"
    assert config.allow_writes is True
    assert (config.host, config.port) == ("0.0.0.0", 9001)


def test_a_flag_that_isnt_a_boolean_is_rejected() -> None:
    with pytest.raises(ConfigError, match="GIT_ALLOW_WRITES"):
        GitConfig.from_env({"GIT_PROVIDER": "gitlab", "GITLAB_TOKEN": "t", "GIT_ALLOW_WRITES": "maybe"})


def test_a_bad_port_is_rejected() -> None:
    with pytest.raises(ConfigError, match="KNOTLORE_MCP_PORT"):
        GitConfig.from_env({"GIT_PROVIDER": "gitlab", "GITLAB_TOKEN": "t", "KNOTLORE_MCP_PORT": "http"})
