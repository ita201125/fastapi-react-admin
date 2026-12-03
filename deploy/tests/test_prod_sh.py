"""`deploy/prod.sh` 的回归测试：python -m unittest discover -s deploy/tests -v（只需要 bash，不需要 Docker）。

守的是部署后「线上是不是刚部署的那一版」这一步（#378）。这段逻辑只在真的发版时才跑，
写反一个条件的后果是**静默**的：要么该拦的没拦，要么把回滚堵死 —— 而 CI 里没有别的东西会碰到它。

做法：把 `prod.sh` 里的几个函数原样取出来，在一个桩环境里执行（假的 `curl` / `docker` / `git`）。
不整份执行脚本：`up` 的前置检查要求 `.env.server` 属主是 uid 1000，CI 的 runner 不是。
"""

import re
import shutil
import subprocess
import tempfile
import unittest

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PROD_SH = REPO / 'deploy' / 'prod.sh'
BASH = shutil.which('bash')

FULL = '2b41a75c0ffee0123456789abcdef0123456789a'
OLD_STATUS = '{"status":"ok","services":{"api":{"status":"ok"}},"heartbeat_max_age_seconds":180}'
OLD_VERSION = '{"buildId":"x-1","builtAt":"2026-11-10T00:00:00.000Z"}'


def status(commit: str | None) -> str:
    value = 'null' if commit is None else f'"{commit}"'
    return OLD_STATUS[:-1] + f',"version":"1.1.2","commit":{value}}}'


def version_json(commit: str | None) -> str:
    value = 'null' if commit is None else f'"{commit}"'
    return OLD_VERSION[:-1] + f',"version":"1.1.2","commit":{value}}}'


def functions(*names: str) -> str:
    """从 prod.sh 里按名字取函数定义（顶格 `name() {` 到顶格 `}`，单行的也认）"""
    src = PROD_SH.read_text(encoding='utf-8').replace('\r\n', '\n')
    out = []
    for name in names:
        m = re.search(rf'^{name}\(\) \{{.*?^\}}$|^{name}\(\) \{{.*\}}$', src, re.MULTILINE | re.DOTALL)
        if m is None:
            raise AssertionError(f'prod.sh 里找不到函数 {name} —— 被删了或改名了')
        out.append(m.group(0))
    return '\n'.join(out)


# 桩：输出走 stdout 并带前缀，`fail` 以 1 退出；`curl` 按 URL 回不同的东西，
# `/api/health/status` 的第 N 次调用回 STATUS_N（没有就回最后一个），调用次数记在文件里
HARNESS = r"""
set -euo pipefail
fail() { printf 'FAIL: %s\n' "$1"; exit 1; }
warn() { printf 'WARN: %s\n' "$1"; }
info() { printf 'INFO: %s\n' "$*"; }
ok() { printf 'OK: %s\n' "$*"; }
sleep() { :; }
setting() { if [ "$1" = TAG ]; then printf '%s\n' "$T_TAG"; else printf '%s\n' "$2"; fi; }
dc() { echo cid123; }
docker() { if [ -n "$T_LABEL" ]; then printf '%s\n' "$T_LABEL"; else printf '<no value>\n'; fi; }
curl() {
  local url="${!#}" n
  case $url in
    */version.json) printf '%s' "$T_WEB" ;;
    */api/health/status)
      n=$(($(cat "$T_COUNT" 2>/dev/null || echo 0) + 1))
      echo "$n" >"$T_COUNT"
      local var="T_STATUS_$n"
      printf '%s' "${!var-$T_STATUS_LAST}"
      ;;
  esac
}
"""


@unittest.skipUnless(BASH, '没有 bash')
class ProdShTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def bash(self, script: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        path = Path(self.tmp.name) / 'case.sh'
        path.write_text(script, encoding='utf-8', newline='\n')
        (Path(self.tmp.name) / 'count').unlink(missing_ok=True)  # 子用例之间调用次数要清零
        base = {'PATH': str(Path(BASH).parent), 'T_COUNT': (Path(self.tmp.name) / 'count').as_posix()}
        return subprocess.run(
            [BASH, path.as_posix()],
            env={**base, **env},
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=60,
            check=False,
        )

    def verify(
        self, *, body: str, web: str = '', tag: str = 'latest', label: str = FULL
    ) -> subprocess.CompletedProcess[str]:
        script = (
            HARNESS + functions('image_label', 'json_str', 'verify_deployed_commit') + '\n'
            'verify_deployed_commit http://x "$T_BODY"\n'
        )
        return self.bash(script, {'T_BODY': body, 'T_WEB': web, 'T_TAG': tag, 'T_LABEL': label, 'T_STATUS_LAST': body})

    # ── 一致：放行，并且明说核对过了 ────────────────────────────────────────

    def test_all_agree(self) -> None:
        for tag in ('latest', 'sha-2b41a75', f'sha-{FULL}'):
            with self.subTest(tag=tag):
                r = self.verify(body=status('2b41a75'), web=version_json('2b41a75'), tag=tag)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn('OK: 线上提交号 2b41a75', r.stdout)

    # ── 不一致：必须失败 ────────────────────────────────────────────────────

    def test_mismatches_fail_the_deploy(self) -> None:
        cases = {
            'TAG 点名的不是线上那个': {'tag': 'sha-deadbee'},
            '镜像标签和接口对不上': {'label': 'deadbeef' * 5},
            '前后端不同提交': {'web': version_json('deadbee')},
        }
        for name, override in cases.items():
            with self.subTest(name):
                args = {'body': status('2b41a75'), 'web': version_json('2b41a75'), **override}
                r = self.verify(**args)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('FAIL:', r.stdout)
                self.assertNotIn('OK:', r.stdout)

    def test_label_without_baked_commit_fails(self) -> None:
        """镜像有 revision 标签而接口报 null = 构建时漏了 --build-arg GIT_SHA"""
        r = self.verify(body=status(None), web=version_json(None))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('commit: null', r.stdout)

    # ── 没法核对：放行，但不能说成「一致」──────────────────────────────────

    def test_rollback_to_an_image_without_the_field_is_not_blocked(self) -> None:
        """🔴 回滚到 #378 之前的镜像：接口里没有 commit 字段。拦下来等于把回滚堵死"""
        r = self.verify(body=OLD_STATUS, web=OLD_VERSION, tag='sha-0963d34')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('INFO:', r.stdout)
        self.assertNotIn('OK:', r.stdout)

    def test_locally_built_image_is_not_blocked(self) -> None:
        for commit in (None, '2b41a75'):
            with self.subTest(commit=commit):
                r = self.verify(body=status(commit), web=version_json(commit), label='')
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_old_or_broken_web_does_not_fail(self) -> None:
        for web in (OLD_VERSION, '<!doctype html><html></html>', ''):
            with self.subTest(web=web):
                r = self.verify(body=status('2b41a75'), web=web)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn('OK: 线上提交号 2b41a75', r.stdout)

    def test_unrecognisable_status_is_a_warning_not_a_silent_skip(self) -> None:
        """🔴 接口没给出认得出来的响应：放行，但必须是警告 —— 不能和「旧镜像」「核对过了」长得一样"""
        for body in ('', '<html>502 Bad Gateway</html>', '{"status":"unavailable"}'):
            with self.subTest(body=body):
                r = self.verify(body=body, web=version_json('2b41a75'))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn('WARN:', r.stdout)
                self.assertIn('没有核对', r.stdout)
                self.assertNotIn('OK:', r.stdout)
                self.assertNotIn('INFO:', r.stdout)

    # ── 取 status：一次没取到要重试 ─────────────────────────────────────────

    def fetch(self, *bodies: str) -> tuple[str, int]:
        script = HARNESS + functions('fetch_status_body') + '\nfetch_status_body http://x\n'
        env = {f'T_STATUS_{i}': b for i, b in enumerate(bodies, 1)}
        r = self.bash(script, {**env, 'T_STATUS_LAST': bodies[-1], 'T_WEB': '', 'T_TAG': '', 'T_LABEL': ''})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = int((Path(self.tmp.name) / 'count').read_text().strip())
        return r.stdout, calls

    def test_fetch_retries_until_the_body_is_recognisable(self) -> None:
        """🔴 第一下恰好超时 / 回了 nginx 的 unavailable：重试，不能直接拿着空响应去「核对」"""
        body, calls = self.fetch('', '{"status":"unavailable"}', status('2b41a75'))
        self.assertEqual(body, status('2b41a75'))
        self.assertEqual(calls, 3)

    def test_fetch_accepts_a_degraded_or_old_body_at_once(self) -> None:
        """503 降级、旧镜像的响应都「认得出来」，不该白等"""
        for good in (status('2b41a75'), OLD_STATUS, status(None).replace('"ok"', '"degraded"', 1)):
            with self.subTest(good=good):
                body, calls = self.fetch(good)
                self.assertEqual((body, calls), (good, 1))

    def test_fetch_gives_up_after_five_tries(self) -> None:
        body, calls = self.fetch('<html></html>')
        self.assertEqual((body, calls), ('<html></html>', 5))

    # ── build 时烙哪个提交号 ────────────────────────────────────────────────

    def build_commit(self, *, head: str, porcelain: str, given: str = '') -> subprocess.CompletedProcess[str]:
        script = (
            HARNESS + 'project_dir=/repo\n'
            # 真脚本的 warn 走 stderr；这里输出要被 $(…) 接住，桩也得走 stderr，否则警告会混进提交号里
            'warn() { printf "WARN: %s\\n" "$1" >&2; }\n'
            'git() { case "$*" in *rev-parse*) printf "%s" "$T_HEAD" ;; *status*) printf "%s" "$T_DIRTY" ;; esac; }\n'
            + functions('build_commit')
            + '\nprintf "sha=[%s]\\n" "$(build_commit)"\n'
        )
        env = {'T_HEAD': head, 'T_DIRTY': porcelain, 'T_WEB': '', 'T_TAG': '', 'T_LABEL': '', 'T_STATUS_LAST': ''}
        if given:
            env['GIT_SHA'] = given
        r = self.bash(script, env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def test_build_stamps_head_only_on_a_clean_tree(self) -> None:
        self.assertIn(f'sha=[{FULL}]', self.build_commit(head=FULL, porcelain='').stdout)

    def test_build_does_not_stamp_a_dirty_tree(self) -> None:
        """🔴 工作区有改动（含未跟踪文件）：镜像内容比 HEAD 多，烙上 HEAD 等于让线上自称是另一份源码"""
        for porcelain in (' M deploy/prod.sh\n', '?? scratch.py\n'):
            with self.subTest(porcelain=porcelain):
                r = self.build_commit(head=FULL, porcelain=porcelain)
                self.assertIn('sha=[]', r.stdout)
                self.assertIn('WARN:', r.stderr, '不烙提交号要说出来，不能悄悄给个 null')

    def test_build_honours_an_explicit_sha_and_survives_no_repo(self) -> None:
        self.assertIn('sha=[abc1234]', self.build_commit(head=FULL, porcelain=' M x\n', given='abc1234').stdout)
        self.assertIn('sha=[]', self.build_commit(head='', porcelain='').stdout)

    # ── 接线：函数在，但没人调用，等于没有 ──────────────────────────────────

    def test_script_parses_and_the_check_is_wired_into_up(self) -> None:
        r = subprocess.run([BASH, '-n', PROD_SH.as_posix()], capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        probe = functions('probe_after_up')
        self.assertIn('fetch_status_body "$base"', probe)
        self.assertIn('verify_deployed_commit "$base" "$status_body"', probe)
        src = PROD_SH.read_text(encoding='utf-8')
        self.assertRegex(src, r'(?s)\n  up\)\n[^;]*cmd_up\n')
        self.assertRegex(src, r'(?s)\ncmd_up\(\) \{\n.*?\n  probe_after_up\n\}\n')
        self.assertRegex(src, r'(?s)\n  build\)\n\s+GIT_SHA=\$\(build_commit\)\n\s+export GIT_SHA\n')


# 端口 / 绑定地址（#492）：`setting` 按 T_<名字> 取值，没设就用默认值
WEB_HARNESS = r"""
set -euo pipefail
fail() { printf 'FAIL: %s\n' "$1"; exit 1; }
warn() { printf 'WARN: %s\n' "$1"; }
info() { :; }
ok() { :; }
sleep() { :; }
setting() { local v="T_$1"; if [ -n "${!v-}" ]; then printf '%s\n' "${!v}"; else printf '%s\n' "$2"; fi; }
curl() { printf '%s\n' "${!#}" >>"$T_URLS"; printf 200; }
fetch_status_body() { :; }
verify_deployed_commit() { :; }
"""


@unittest.skipUnless(BASH, '没有 bash')
class WebPortTest(unittest.TestCase):
    setUp = ProdShTest.setUp
    bash = ProdShTest.bash

    def run_web(self, call: str, **env: str) -> subprocess.CompletedProcess[str]:
        urls = Path(self.tmp.name) / 'urls'
        urls.unlink(missing_ok=True)
        script = WEB_HARNESS + functions('check_web_port', 'web_probe_base', 'probe_after_up') + f'\n{call}\n'
        r = self.bash(script, {'T_URLS': urls.as_posix(), **{f'T_{k}': v for k, v in env.items()}})
        r.urls = urls.read_text(encoding='utf-8').split() if urls.exists() else []  # type: ignore[attr-defined]
        return r

    def test_probe_uses_only_the_port_and_the_bind_address(self) -> None:
        """🔴 原来拼成 `http://127.0.0.1:${FBA_WEB_PORT}`，带了地址前缀就是 `127.0.0.1:127.0.0.1:8080`，等满 60 秒判失败"""
        cases = {
            '默认': ({}, 'http://127.0.0.1:80/api/health/ready'),
            '只改端口': ({'FBA_WEB_PORT': '8080'}, 'http://127.0.0.1:8080/api/health/ready'),
            '绑回环': ({'FBA_WEB_BIND': '127.0.0.1', 'FBA_WEB_PORT': '8080'}, 'http://127.0.0.1:8080/api/health/ready'),
            '显式全部地址': ({'FBA_WEB_BIND': '0.0.0.0', 'FBA_WEB_PORT': '8080'}, 'http://127.0.0.1:8080/api/health/ready'),
            '绑某个内网地址': ({'FBA_WEB_BIND': '10.0.0.5', 'FBA_WEB_PORT': '8080'}, 'http://10.0.0.5:8080/api/health/ready'),
            'IPv6 回环': ({'FBA_WEB_BIND': '::1', 'FBA_WEB_PORT': '8080'}, 'http://[::1]:8080/api/health/ready'),
            # 旧写法（地址写进端口）还要能用一个 minor：探活自己拆
            '旧写法 回环': ({'FBA_WEB_PORT': '127.0.0.1:8080'}, 'http://127.0.0.1:8080/api/health/ready'),
            '旧写法 全部地址': ({'FBA_WEB_PORT': '0.0.0.0:8080'}, 'http://127.0.0.1:8080/api/health/ready'),
            '旧写法 IPv6': ({'FBA_WEB_PORT': '[::1]:8080'}, 'http://[::1]:8080/api/health/ready'),
        }
        for name, (env, url) in cases.items():
            with self.subTest(name):
                r = self.run_web('probe_after_up', **env)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(r.urls[:1], [url])  # type: ignore[attr-defined]

    def test_port_value_checks(self) -> None:
        """纯端口放行；旧写法（地址:端口）只警告不拒绝（配置键新旧并存一个 minor）；两个一起写、或不是端口的拦下"""
        for good in ('80', '8080'):
            with self.subTest(good=good):
                r = self.run_web('check_web_port', FBA_WEB_PORT=good)
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertNotIn('WARN', r.stdout)
        for old in ('127.0.0.1:8080', '0.0.0.0:80', '[::1]:8080'):
            with self.subTest(old=old):
                r = self.run_web('check_web_port', FBA_WEB_PORT=old)
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertIn('WARN: FBA_WEB_PORT=', r.stdout)
        r = self.run_web('check_web_port', FBA_WEB_PORT='127.0.0.1:8080', FBA_WEB_BIND='127.0.0.1')
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn('两个只能用一个', r.stdout)
        for bad in ('8080/tcp', ' ', '127.0.0.1:', 'abc'):
            with self.subTest(bad=bad):
                r = self.run_web('check_web_port', FBA_WEB_PORT=bad)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn('不是一个端口号', r.stdout)

    def test_compose_port_line_keeps_the_old_rendering(self) -> None:
        """默认不带地址（和原来的 "80:80" 一样 IPv4 + IPv6 都听）；旧写法渲染不变（#502 评审，docker compose config 实测）"""
        compose = (REPO / 'docker-compose.prod.yml').read_text(encoding='utf-8')
        self.assertIn('"${FBA_WEB_BIND:+${FBA_WEB_BIND}:}${FBA_WEB_PORT:-80}:80"', compose)

    def run_up(self, migrate_exit: str) -> subprocess.CompletedProcess[str]:
        """`dc up -d` 失败；`dc ps -a --format … migrate` 回 T_MIG（空 = 没有这个容器）"""
        script = (
            WEB_HARNESS
            + 'check_web_port() { :; }\ncheck_image_names() { :; }\nprobe_after_up() { echo PROBED; }\n'
            + 'dc() { case "$1 $2" in "up -d") echo "compose: up failed" >&2; return 1 ;;'
            + ' "logs --no-log-prefix") echo "MIGRATE-LOG: $*" ;;'
            + ' "ps -a") if [ "${3-}" = --format ]; then [ -z "$T_MIG" ] || echo "$T_MIG"; else echo "PS-TABLE"; fi ;; esac; }\n'
            + functions('cmd_up')
            + '\ncmd_up\n'
        )
        return self.bash(script, {'T_URLS': '/dev/null', 'T_MIG': migrate_exit})

    def test_a_failed_migrate_shows_why_it_stopped(self) -> None:
        """🔴 compose 只说 migrate exit 2，看不到「先跑 init」；migrate 没过时要把它的最后输出带出来"""
        r = self.run_up('2')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('MIGRATE-LOG: logs --no-log-prefix --tail 30 migrate', r.stderr)
        self.assertIn('FAIL: 迁移没过（migrate 退出码 2）', r.stdout)
        self.assertNotIn('PROBED', r.stdout)

    def test_other_failures_do_not_blame_migrate(self) -> None:
        """migrate 成功了、别的服务没起来（或者 migrate 根本没起来）：不贴它的日志、不提 init，列出各容器状态（复审）"""
        for code in ('0', ''):
            with self.subTest(migrate_exit=code or '没有容器'):
                r = self.run_up(code)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn('PS-TABLE', r.stderr)
                self.assertNotIn('MIGRATE-LOG', r.stdout + r.stderr)
                self.assertNotIn('init', r.stdout)
                self.assertIn('不是迁移的问题', r.stdout)

    def test_dotenv_values_are_trimmed_like_compose_does(self) -> None:
        """`FBA_WEB_PORT= 8080` / `8080 ` compose 照收；这里不去空白的话 check_web_port 把它当成「不是端口」（复审）"""
        project = Path(self.tmp.name)
        cases = {
            'FBA_WEB_PORT= 8080': '[8080]',
            'FBA_WEB_PORT=8080 ': '[8080]',
            'FBA_WEB_PORT=\t8080\t': '[8080]',
            'FBA_WEB_PORT = "8080" ': '[8080]',
            "FBA_WEB_PORT=' 8080'": '[ 8080]',  # 引号里的空白是值的一部分，不动
            'FBA_WEB_PORT=8080 # 宝塔占了 80': '[8080]',
        }
        for line, want in cases.items():
            with self.subTest(line=line):
                (project / '.env').write_text(line + '\n', encoding='utf-8')
                script = f'set -euo pipefail\nproject_dir={project.as_posix()}\n' + functions('dotenv_get')
                script += '\nprintf "[%s]\\n" "$(dotenv_get FBA_WEB_PORT)"\n'
                self.assertEqual(self.bash(script, {}).stdout.strip(), want)
        # 接到 check_web_port 上：带空白的纯端口不再被拒
        (project / '.env').write_text('FBA_WEB_PORT= 8080 \n', encoding='utf-8')
        script = (
            'set -euo pipefail\n'
            f'project_dir={project.as_posix()}\n'
            "fail() { printf 'FAIL: %s\\n' \"$1\"; exit 1; }\nwarn() { :; }\n"
            + functions('dotenv_get', 'setting', 'check_web_port')
            + '\ncheck_web_port && echo accepted\n'
        )
        self.assertIn('accepted', self.bash(script, {}).stdout)

    def test_stale_image_name_on_latest_is_refused_but_rollback_tags_pass(self) -> None:
        """🔴 `fba-*` 从 1.2.x 起不再推：照旧名字拉 latest 永远停在旧版本，不报错（#492）"""
        script = (
            'set -euo pipefail\n'
            "fail() { printf 'FAIL: %s\\n' \"$1\"; exit 1; }\n"
            'dc() { printf "%s\\n" $T_IMAGES; }\n' + functions('check_image_names') + '\ncheck_image_names\necho passed\n'
        )
        cases = {
            'ghcr.io/o/fra-api:latest ghcr.io/o/fra-web:latest': 0,
            'ghcr.io/o/fba-api:sha-abc1234 ghcr.io/o/fba-web:sha-abc1234': 0,
            'ghcr.io/o/fba-api:latest ghcr.io/o/fba-web:latest': 1,
            'ghcr.io/o/fra-api:latest ghcr.io/o/fba-web:latest': 1,
        }
        for images, code in cases.items():
            with self.subTest(images=images):
                r = self.bash(script, {'T_IMAGES': images})
                self.assertEqual(r.returncode, code, r.stdout + r.stderr)
                if code:
                    self.assertIn('FAIL: compose 里的镜像还是旧名字', r.stdout)
        src = PROD_SH.read_text(encoding='utf-8')
        self.assertRegex(src, r'(?s)\ncmd_pull\(\) \{\n  check_image_names\n')
        self.assertRegex(src, r'(?s)\ncmd_up\(\) \{\n[^}]*check_image_names\n[^}]*dc up -d')

    def test_port_check_is_wired_into_up_and_config_and_init_exists(self) -> None:
        src = PROD_SH.read_text(encoding='utf-8')
        self.assertRegex(src, r'(?s)\n  up\)\n[^;]*cmd_up\n')
        self.assertRegex(src, r'(?s)\ncmd_up\(\) \{\n[^}]*check_web_port\n[^}]*dc up -d')
        self.assertRegex(src, r'(?s)\n  config\)\n[^;]*check_web_port\n')
        self.assertRegex(src, r'(?s)\n  init\)\n[^;]*deploy_migrate --init')
        self.assertIn('base=$(web_probe_base)', functions('probe_after_up'))


if __name__ == '__main__':
    unittest.main()
