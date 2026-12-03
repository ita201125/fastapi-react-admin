import pytest


def is_full_run(config: pytest.Config, stats: dict) -> bool:
    """这一次是不是跑了整套（只有整套的「没打到」才等于「没测试」）

    判据是 pytest 自己说的「用例路径从哪来」，**不解析命令行**：

    - `args_source == TESTPATHS`：命令行里没给路径，用的是 `pyproject.toml` 的 `testpaths`。
      给了路径是 `ARGS`；在别的目录下跑是 `INVOCATION_DIR`（只收那个目录）
    - 没有被筛掉的用例：`-k` / `-m` / `--lf` / `--deselect` 都会落进 `deselected`
    - 没有 `-x` / `--maxfail` 这种「红了就停」：停下来的话后面的用例没跑
    - 没有 `--ignore` / `--ignore-glob`：被忽略的文件根本不收集，也不进 `deselected`，
      不判的话会把它们打到的接口报成一批假的「没打到」（PR #504 评审）

    🔴 原来是「命令行里有不以 `-` 开头的参数就算局部」（#499）。带取值的选项把值单独写一格时，
    那个值也不以 `-` 开头 —— `pytest -p no:cacheprovider` 跑全量，全绿，报告一个字不打。
    """
    if config.args_source != pytest.Config.ArgsSource.TESTPATHS:
        return False
    if stats.get('deselected'):
        return False
    if config.getoption('ignore', None) or config.getoption('ignore_glob', None):
        return False
    return not config.option.maxfail
