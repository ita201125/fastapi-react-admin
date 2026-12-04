"""接口覆盖报告「这次算不算跑了整套」的判据（`conftest.py: pytest_terminal_summary`，#499）

用 pytester 起一个带 `testpaths` 的最小项目，让 pytest **自己解析**真实命令行拿到 `Config` ——
判据要对的就是 pytest 的解析结果，手搓一个假 config 测不出「`-p` 后面那个值」这类问题。
"""

import pytest

from backend.tests.utils.coverage_report import is_full_run

pytest_plugins = ['pytester']


@pytest.fixture
def project(pytester: pytest.Pytester) -> pytest.Pytester:
    pytester.makeini('[pytest]\ntestpaths = suite\n')
    pytester.mkdir('suite')
    return pytester


def _config(project: pytest.Pytester, *args: str) -> pytest.Config:
    return project.parseconfigure(*args)


@pytest.mark.parametrize(
    'args',
    [
        (),
        ('-q',),
        # 🔴 原来的判据栽在这里：`no:cacheprovider` 不以 `-` 开头，被当成了「指定了路径」
        ('-p', 'no:cacheprovider'),
        ('-p', 'no:cacheprovider', '-q', '--tb', 'short'),
    ],
)
def test_full_run_with_any_options(project: pytest.Pytester, args: tuple[str, ...]) -> None:
    assert is_full_run(_config(project, *args), {}) is True


@pytest.mark.parametrize('args', [('suite',), ('suite/test_x.py',), ('-p', 'no:cacheprovider', 'suite')])
def test_explicit_paths_are_partial(project: pytest.Pytester, args: tuple[str, ...]) -> None:
    assert is_full_run(_config(project, *args), {}) is False


def test_deselected_items_make_it_partial(project: pytest.Pytester) -> None:
    # -k / -m / --lf / --deselect 都落在这里
    assert is_full_run(_config(project), {'deselected': [object()]}) is False


@pytest.mark.parametrize('args', [('-x',), ('--maxfail', '3')])
def test_stop_early_is_partial(project: pytest.Pytester, args: tuple[str, ...]) -> None:
    assert is_full_run(_config(project, *args), {}) is False


@pytest.mark.parametrize('args', [('--ignore', 'suite/test_x.py'), ('--ignore-glob', 'suite/*_x.py')])
def test_ignored_files_make_it_partial(project: pytest.Pytester, args: tuple[str, ...]) -> None:
    # --ignore 的文件根本不收集，也不进 deselected：不判的话会把它们打到的接口报成「没打到」（PR #504 评审）
    assert is_full_run(_config(project, *args), {}) is False
