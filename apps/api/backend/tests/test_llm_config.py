"""`LLM_*` 配置 → 客户端（#511）。不连网关，只看配置怎么翻成客户端、没配好时怎么说"""

import pytest

from backend.common.llm.client import OpenAICompatClient
from backend.common.llm.config import LlmNotConfiguredError, configured_client
from backend.core.conf import settings


@pytest.fixture
def llm(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """一份配齐的配置；各条测试再改掉其中一项"""
    for key, value in {
        'LLM_BASE_URL': 'https://gateway.example.com/v1/',
        'LLM_API_KEY': 'sk-test',
        'LLM_MODEL': 'qwen-max',
        'LLM_TIMEOUT': 30,
        'LLM_VERIFY_SSL': False,
        'LLM_USE_PROXY': True,
        'LLM_MAX_RETRIES': 2,
    }.items():
        monkeypatch.setattr(settings, key, value)
    return monkeypatch


def test_a_complete_config_builds_a_client_with_every_field(llm: pytest.MonkeyPatch) -> None:
    client = configured_client()
    assert isinstance(client, OpenAICompatClient)
    assert client.base_url == 'https://gateway.example.com/v1'  # 尾斜杠归一
    assert (client.api_key, client.model) == ('sk-test', 'qwen-max')
    # 四个可选项都要带过去：漏一个的表现是「内网证书验不过」或「该重试的没重试」，看起来都像网关挂了
    assert (client.timeout, client.verify_ssl, client.use_proxy, client.max_retries) == (30, False, True, 2)


@pytest.mark.parametrize('key', ['LLM_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL'])
@pytest.mark.parametrize('value', ['', '   '])
def test_each_required_key_missing_or_blank_is_named(llm: pytest.MonkeyPatch, key: str, value: str) -> None:
    llm.setattr(settings, key, value)
    with pytest.raises(LlmNotConfiguredError) as caught:
        configured_client()
    assert caught.value.missing == [key]


def test_a_base_url_without_scheme_is_rejected_before_any_request(llm: pytest.MonkeyPatch) -> None:
    llm.setattr(settings, 'LLM_BASE_URL', 'gateway.example.com/v1')
    with pytest.raises(LlmNotConfiguredError) as caught:
        configured_client()
    assert caught.value.missing[0].startswith('LLM_BASE_URL')


def test_nothing_configured_names_all_three(llm: pytest.MonkeyPatch) -> None:
    for key in ('LLM_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL'):
        llm.setattr(settings, key, '')
    with pytest.raises(LlmNotConfiguredError) as caught:
        configured_client()
    assert caught.value.missing == ['LLM_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL']


@pytest.mark.parametrize(
    ('key', 'value'), [('LLM_TIMEOUT', 0), ('LLM_TIMEOUT', 601), ('LLM_MAX_RETRIES', -1), ('LLM_MAX_RETRIES', 6)]
)
def test_out_of_range_numbers_are_a_config_error(llm: pytest.MonkeyPatch, key: str, value: int) -> None:
    """范围同原来的供应商表单。超时 0 不拦的话，每次请求当场超时再按重试次数失败几轮，看起来像网关挂了"""
    llm.setattr(settings, key, value)
    with pytest.raises(LlmNotConfiguredError) as caught:
        configured_client()
    assert caught.value.missing[0].startswith(key)
