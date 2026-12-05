from jenkins_mcp.config import JenkinsConfig


def _cfg(**kw):
    return JenkinsConfig(url="u", ssl_verify=True, timeout=1.0, **kw)


def test_all_tools_enabled_by_default():
    assert _cfg().is_tool_enabled("jenkins_delete_job")


def test_block_list_disables_listed_tools():
    cfg = _cfg(block_tools=frozenset({"jenkins_delete_job"}))
    assert not cfg.is_tool_enabled("jenkins_delete_job")
    assert cfg.is_tool_enabled("jenkins_get_job_status")


def test_allow_list_wins_over_block_list():
    cfg = _cfg(
        allow_tools=frozenset({"jenkins_get_job_status"}),
        block_tools=frozenset({"jenkins_get_job_status"}),
    )
    assert cfg.is_tool_enabled("jenkins_get_job_status")
    assert not cfg.is_tool_enabled("jenkins_list_jobs")


def test_from_env_needs_the_jenkins_url():
    import pytest

    from jenkins_mcp.config import ConfigError

    with pytest.raises(ConfigError, match="JENKINS_URL"):
        JenkinsConfig.from_env({})


def test_from_env_defaults_and_knotlore_settings():
    config = JenkinsConfig.from_env({"JENKINS_URL": "https://ci.example.test/jenkins/"})

    assert config.url == "https://ci.example.test/jenkins"
    assert (config.ssl_verify, config.timeout, config.allow_writes) == (True, 30.0, False)
    assert (config.host, config.port) == ("127.0.0.1", 8768)

    config = JenkinsConfig.from_env(
        {
            "JENKINS_URL": "https://ci.example.test",
            "JENKINS_ALLOW_WRITES": "yes",
            "JENKINS_BLOCK_TOOLS": "jenkins_safe_restart, jenkins_delete_job",
            "KNOTLORE_BIND": "0.0.0.0",
            "KNOTLORE_MCP_PORT": "9002",
        }
    )
    assert config.allow_writes is True
    assert config.block_tools == frozenset({"jenkins_safe_restart", "jenkins_delete_job"})
    assert (config.host, config.port) == ("0.0.0.0", 9002)
