"""API keys from a file (api_key_file) as a fallback to the environment variable."""

from leanforge_mcp.core.config import LLMConfig, LLMTierConfig
from leanforge_mcp.core.llm_client import LLMClient, resolve_api_key


def _tier(env="LF_TEST_KEY", path=""):
    return LLMTierConfig(provider="openai_compat", model="m", api_key_env=env, api_key_file=path)


def test_env_wins_over_file(tmp_path, monkeypatch):
    f = tmp_path / "key"
    f.write_text("from-file\n", encoding="utf-8")
    monkeypatch.setenv("LF_TEST_KEY", "from-env")
    assert resolve_api_key(_tier(path=str(f))) == "from-env"


def test_file_used_when_env_unset(tmp_path, monkeypatch):
    f = tmp_path / "key"
    f.write_text("  sk-abc123  \nsecond line ignored\n", encoding="utf-8")
    monkeypatch.delenv("LF_TEST_KEY", raising=False)
    assert resolve_api_key(_tier(path=str(f))) == "sk-abc123"


def test_tilde_is_expanded(tmp_path, monkeypatch):
    (tmp_path / ".secrets").mkdir()
    (tmp_path / ".secrets" / "k").write_text("sk-home", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("LF_TEST_KEY", raising=False)
    assert resolve_api_key(_tier(path="~/.secrets/k")) == "sk-home"


def test_missing_file_means_tier_unavailable(tmp_path, monkeypatch):
    monkeypatch.delenv("LF_TEST_KEY", raising=False)
    cfg = LLMConfig(tier2=_tier(path=str(tmp_path / "nope")))
    client = LLMClient(config=cfg, start_tier=1, max_tier=2)
    problem = client.tier_problem(2)
    assert "no API key found" in problem
    assert "LF_TEST_KEY" in problem and "nope" in problem
    assert not client.tier_available(2)


def test_file_only_config_makes_tier_available(tmp_path, monkeypatch):
    f = tmp_path / "key"
    f.write_text("sk-x", encoding="utf-8")
    cfg = LLMConfig(tier2=_tier(env="", path=str(f)))
    assert LLMClient(config=cfg, start_tier=2).tier_available(2)
