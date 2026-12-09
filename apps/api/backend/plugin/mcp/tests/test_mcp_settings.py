"""#521：MCP 的配置键改名（`AI_MCP_*` → `MCP_*`），旧键名并存一个 minor。

🔴 只在 `.env` 里写了旧键的部署，升级后行为不能变：不接的话 `AI_MCP_ENABLED=true` 的网关静默关掉，外部系统一律 404，
没有任何报错指向「键名改了」。新旧都写了以新的为准。真的走 `Settings()`（读环境变量），不是直接调校验器。
"""

import pytest

from backend.core import conf
from backend.core.conf import Settings

_LEGACY_ENV = {
    'AI_MCP_ENABLED': 'true',
    'AI_MCP_RATE_PER_MINUTE': '7',
    'AI_TOOL_DOMAINS': '["system"]',
    'AI_WEB_BASE_URL': 'https://old.example.com',
    'AI_CONFIRM_TOKEN_EXPIRE_SECONDS': '42',
    'AI_CONFIRM_REDIS_PREFIX': 'old:prefix',
}


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for key in [*_LEGACY_ENV, *conf._LEGACY_MCP_KEYS]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(conf, 'LEGACY_MCP_KEYS_USED', set())
    return monkeypatch


def test_only_the_old_keys_set_behaves_as_before(clean_env: pytest.MonkeyPatch) -> None:
    for key, value in _LEGACY_ENV.items():
        clean_env.setenv(key, value)
    s = Settings()
    assert s.MCP_ENABLED is True
    assert s.MCP_RATE_PER_MINUTE == 7
    assert s.MCP_TOOL_DOMAINS == ['system']
    assert s.MCP_WEB_BASE_URL == 'https://old.example.com'
    assert s.MCP_CONFIRM_TOKEN_EXPIRE_SECONDS == 42
    assert s.MCP_CONFIRM_REDIS_PREFIX == 'old:prefix'
    assert set(_LEGACY_ENV) == conf.LEGACY_MCP_KEYS_USED, '用到的旧键要记下来，启动时告警'


def test_the_new_key_wins_when_both_are_set(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv('AI_MCP_ENABLED', 'true')
    clean_env.setenv('MCP_ENABLED', 'false')
    clean_env.setenv('AI_MCP_RATE_PER_MINUTE', '7')
    clean_env.setenv('MCP_RATE_PER_MINUTE', '9')
    s = Settings()
    assert s.MCP_ENABLED is False
    assert s.MCP_RATE_PER_MINUTE == 9


def test_neither_set_gives_the_defaults(clean_env: pytest.MonkeyPatch) -> None:
    s = Settings()
    assert s.MCP_ENABLED is False
    assert s.MCP_RATE_PER_MINUTE == 120
    assert s.MCP_CONFIRM_REDIS_PREFIX == 'fba:ai:confirm', '改了的话升级那一刻发出去的确认链接全部失效'
    assert not conf.LEGACY_MCP_KEYS_USED
