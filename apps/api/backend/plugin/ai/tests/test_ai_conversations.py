"""会话的增删改 + 消息回放 + 供应商详情（#499 补的：这几条接口原来没有任何 pytest 打到过）

会话接口只挂 `DependsJwtAuth`、不挂权限码，全靠 service 里按 `request.user.id` 收窄 ——
所以要守的是**别人的会话碰不到**：读消息、改名、删除都是 404（不是 403：那等于确认了这个 ID 存在），
而且碰完之后那条会话原样还在。
"""

import os
import uuid

from collections.abc import Iterator

import pytest
import sqlalchemy as sa

from starlette.testclient import TestClient

from backend.core.conf import settings
from backend.plugin.ai.model import AiConversation, AiProvider
from backend.tests.utils.db import sync_test_db_url

CONVERSATIONS = '/ai/conversations'
PROVIDERS = '/ai/providers'
RUN = uuid.uuid4().hex[:8]
TITLE = f'pytest-conv-{RUN}'


@pytest.fixture(scope='module')
def engine() -> Iterator[sa.Engine]:
    eng = sa.create_engine(sync_test_db_url())
    yield eng
    with eng.begin() as conn:
        conn.execute(
            sa.delete(AiConversation.__table__).where(AiConversation.__table__.c.title.like(f'pytest-conv-{RUN}%'))
        )
        conn.execute(sa.delete(AiProvider.__table__).where(AiProvider.__table__.c.name.like(f'pytest-conv-{RUN}%')))
    eng.dispose()


@pytest.fixture(scope='module')
def other_headers(client: TestClient) -> dict[str, str]:
    """另一个人（种子里的 test 账号）"""
    login = client.post('/auth/login/swagger', params={'username': 'test', 'password': '123456'})
    assert login.status_code == 200, login.text
    return {'Authorization': f'Bearer {login.json()["access_token"]}'}


def _titles(client: TestClient, headers: dict[str, str]) -> dict[str, str]:
    res = client.get(CONVERSATIONS, headers=headers, params={'title': TITLE, 'page': 1, 'size': 50})
    assert res.json()['code'] == 200, res.text
    return {item['id']: item['title'] for item in res.json()['data']['items']}


def test_create_rename_delete_my_conversation(
    client: TestClient, token_headers: dict[str, str], engine: sa.Engine
) -> None:
    res = client.post(CONVERSATIONS, headers=token_headers, json={'title': TITLE})
    assert res.json()['code'] == 200, res.text
    pk = res.json()['data']['id']
    assert isinstance(pk, str), '会话 ID 是雪花，要按字符串下发（硬纪律 6）'
    assert _titles(client, token_headers) == {pk: TITLE}

    messages = client.get(f'{CONVERSATIONS}/{pk}/messages', headers=token_headers).json()
    assert (messages['code'], messages['data']) == (200, []), '新会话的消息是空列表'

    renamed = f'{TITLE}-改'
    assert client.put(f'{CONVERSATIONS}/{pk}', headers=token_headers, json={'title': renamed}).json()['code'] == 200
    assert _titles(client, token_headers) == {pk: renamed}

    assert client.delete(f'{CONVERSATIONS}/{pk}', headers=token_headers).json()['code'] == 200
    assert _titles(client, token_headers) == {}
    assert client.get(f'{CONVERSATIONS}/{pk}/messages', headers=token_headers).status_code == 404


def test_someone_elses_conversation_is_404_and_untouched(
    client: TestClient, token_headers: dict[str, str], other_headers: dict[str, str], engine: sa.Engine
) -> None:
    pk = client.post(CONVERSATIONS, headers=token_headers, json={'title': f'{TITLE}-私'}).json()['data']['id']
    assert _titles(client, token_headers) == {pk: f'{TITLE}-私'}, '前提：在自己的列表里'

    assert _titles(client, other_headers) == {}, '别人的列表里不该有它'
    assert client.get(f'{CONVERSATIONS}/{pk}/messages', headers=other_headers).status_code == 404
    assert client.put(f'{CONVERSATIONS}/{pk}', headers=other_headers, json={'title': '被改了'}).status_code == 404
    assert client.delete(f'{CONVERSATIONS}/{pk}', headers=other_headers).status_code == 404

    assert _titles(client, token_headers) == {pk: f'{TITLE}-私'}, '别人碰过之后，名字和存在都不能变'


def test_provider_detail_never_carries_the_key(
    client: TestClient, token_headers: dict[str, str], engine: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`GET /ai/providers/{pk}`：只给掩码，明文和密文都不下发（密文 + 一次代码泄露 = 明文）"""
    monkeypatch.setattr(settings, 'AI_ENCRYPT_SECRET_KEY', os.urandom(32).hex())
    name = f'pytest-conv-{RUN}-p'
    secret = f'sk-pytest-{uuid.uuid4().hex}'
    body = {
        'name': name,
        'provider_type': 'custom',
        'base_url': 'http://127.0.0.1:9/v1',
        'model': 'm',
        'api_key': secret,
    }
    assert client.post(PROVIDERS, headers=token_headers, json=body).json()['code'] == 200
    with engine.connect() as conn:
        table = AiProvider.__table__
        pk = conn.execute(sa.select(table.c.id).where(table.c.name == name)).scalar_one()

    res = client.get(f'{PROVIDERS}/{pk}', headers=token_headers)
    assert res.json()['code'] == 200, res.text
    detail = res.json()['data']
    assert (detail['id'], detail['name'], detail['model']) == (str(pk), name, 'm')
    assert detail['api_key_mask'] and secret not in detail['api_key_mask']
    assert 'api_key' not in detail and 'api_key_cipher' not in detail
    assert secret not in res.text

    assert client.get(f'{PROVIDERS}/999999999999999999', headers=token_headers).status_code == 404
