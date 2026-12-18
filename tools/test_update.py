"""更新链路测试：版本比较 / 清单格式 / 待更新判定 / 下载校验 / exe 替换与重启。

跑法：
    python tools/test_update.py

只依赖标准库，不联网（下载测试用本地临时 HTTP 服务）。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import http.server
import socketserver

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import app_config          # noqa: E402
import updater             # noqa: E402
import exe_upgrade         # noqa: E402


# ---------------------------------------------------------------- 版本比较
class TestVersion(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(updater.parse_version('1.1.0'), (1, 1, 0))
        self.assertEqual(updater.parse_version('v1.0.6'), (1, 0, 6))
        self.assertEqual(updater.parse_version('2'), (2,))

    def test_newer(self):
        self.assertTrue(updater.is_newer('1.1.0', '1.0.6'))
        self.assertFalse(updater.is_newer('1.0.6', '1.1.0'))
        self.assertFalse(updater.is_newer('1.1.0', '1.1.0'))
        self.assertTrue(updater.is_newer('1.10.0', '1.9.9'))


# ---------------------------------------------------------------- 清单格式
class TestManifest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = os.path.join(ROOT, 'updates', 'manifest.json')
        with open(p, encoding='utf-8') as f:
            cls.m = json.load(f)

    def test_dev_version_above_manifest(self):
        # 开发版（1.1.1-dev）必须不低于清单里的正式版（1.1.0），
        # 否则 updater 的版本护栏失效，本地改动会被线上覆盖。
        self.assertGreaterEqual(
            updater.parse_version(app_config.APP_VERSION),
            updater.parse_version(self.m['app']['version']))

    def test_files_have_multi_source_urls(self):
        files = self.m.get('files') or []
        self.assertGreater(len(files), 0)
        for f in files[:20]:
            for key in ('path', 'size', 'sha256', 'urls'):
                self.assertIn(key, f)
            self.assertGreaterEqual(len(f['urls']), 2, f['path'])
            # 镜像优先
            self.assertEqual(f['urls'][0],
                             app_config.MIRROR_BASE.rstrip('/') + '/' + f['path'])

    def test_exe_points_to_github_release(self):
        e = self.m['exe']
        self.assertTrue(e['download'].startswith(
            'https://github.com/%s/releases/download/' % app_config.APP_REPO),
            e['download'])
        self.assertTrue(e['sha256'] and len(e['sha256']) == 64)
        self.assertTrue(e['codeChanged'])
        self.assertIn(app_config.MIRROR_BASE.rstrip('/') + '/ArcaeaOFFLINEpro.exe',
                      e['urls'])


# ---------------------------------------------------------------- 待更新判定
class TestLocalState(unittest.TestCase):
    def test_pending_when_file_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = updater.overlay_dir
            updater.overlay_dir = lambda: os.path.join(tmp, 'overlay')
            try:
                m = {'files': [{
                    'path': 'data/x.json', 'size': 3,
                    'sha256': hashlib.sha256(b'abc').hexdigest(),
                    'urls': ['http://127.0.0.1:1/data/x.json'],
                }]}
                pending, up = updater.local_state(m)
                self.assertEqual(len(pending), 1)
                self.assertEqual(up, 0)
            finally:
                updater.overlay_dir = old

    def test_up_to_date_when_hash_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            ov = os.path.join(tmp, 'overlay')
            os.makedirs(os.path.join(ov, 'data'))
            with open(os.path.join(ov, 'data', 'x.json'), 'wb') as f:
                f.write(b'abc')
            old = updater.overlay_dir
            updater.overlay_dir = lambda: ov
            try:
                m = {'files': [{
                    'path': 'data/x.json', 'size': 3,
                    'sha256': hashlib.sha256(b'abc').hexdigest(),
                    'urls': ['http://127.0.0.1:1/data/x.json'],
                }]}
                pending, up = updater.local_state(m)
                self.assertEqual(pending, [])
                self.assertEqual(up, 1)
            finally:
                updater.overlay_dir = old


# ---------------------------------------------------------------- 下载 + 校验
class _Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


class TestDownload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 本机代理软件会把 127.0.0.1 的请求也塞给代理，直接 502。
        # 这里显式把本地地址加入 no_proxy。
        os.environ['no_proxy'] = '127.0.0.1,localhost'
        os.environ['NO_PROXY'] = '127.0.0.1,localhost'

    def test_download_and_sha(self):
        payload = b'{"hello": "world"}'
        expected = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            srv_dir = os.path.join(tmp, 'srv')
            os.makedirs(os.path.join(srv_dir, 'data'))
            with open(os.path.join(srv_dir, 'data', 'x.json'), 'wb') as f:
                f.write(payload)
            handler = lambda *a, **k: _Handler(*a, directory=srv_dir, **k)  # noqa: E731
            httpd = socketserver.TCPServer(('127.0.0.1', 0), handler)
            port = httpd.server_address[1]
            th = threading.Thread(target=httpd.serve_forever, daemon=True)
            th.start()
            try:
                ov = os.path.join(tmp, 'overlay')
                item = {
                    'path': 'data/x.json', 'size': len(payload),
                    'sha256': expected,
                    'urls': ['http://127.0.0.1:%d/data/x.json' % port],
                }
                ok, err = updater.download_one(item, '', ov)
                self.assertTrue(ok, err)
                got = open(os.path.join(ov, 'data', 'x.json'), 'rb').read()
                self.assertEqual(got, payload)
            finally:
                httpd.shutdown()

    def test_download_sha_mismatch_rejected(self):
        payload = b'bad'
        with tempfile.TemporaryDirectory() as tmp:
            srv_dir = os.path.join(tmp, 'srv')
            os.makedirs(os.path.join(srv_dir, 'data'))
            with open(os.path.join(srv_dir, 'data', 'x.json'), 'wb') as f:
                f.write(payload)
            handler = lambda *a, **k: _Handler(*a, directory=srv_dir, **k)  # noqa: E731
            httpd = socketserver.TCPServer(('127.0.0.1', 0), handler)
            port = httpd.server_address[1]
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                ov = os.path.join(tmp, 'overlay')
                item = {
                    'path': 'data/x.json', 'size': len(payload),
                    'sha256': hashlib.sha256(b'expected').hexdigest(),
                    'urls': ['http://127.0.0.1:%d/data/x.json' % port],
                }
                ok, err = updater.download_one(item, '', ov)
                self.assertFalse(ok)
                self.assertIn('校验', err)
            finally:
                httpd.shutdown()


# ---------------------------------------------------------------- exe 替换与重启
class TestExeReplace(unittest.TestCase):
    def test_replace_script_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, 'ArcaeaOFFLINEpro.exe')
            new = os.path.join(tmp, '_new_version.exe.pending')
            open(exe, 'wb').write(b'old')
            open(new, 'wb').write(b'new')
            old_dir = exe_upgrade.exe_dir
            exe_upgrade.exe_dir = lambda: tmp
            try:
                bat = exe_upgrade.build_replace_script(exe, new, os.path.join(tmp, 'ov'))
                txt = open(bat, encoding='utf-8').read()
                # 等本进程退出
                self.assertIn('timeout /t 2', txt)
                # 改名旧 exe → 释放占用；判断条件必须是「旧文件已消失」，
                # 这里曾经写成 if exist，改名成功后反而一直循环。
                self.assertIn('ren', txt)
                self.assertIn('if not exist', txt)
                # 更新时默认结束残留旧进程（Python 侧 + 批处理兜底）
                self.assertIn('taskkill', txt)
                self.assertIn('gtr 20', txt)
                # 新文件就位
                self.assertIn('move /y', txt)
                # 重启新 exe
                self.assertIn('start ""', txt)
                # 自删除
                self.assertIn('del /f /q', txt)
            finally:
                exe_upgrade.exe_dir = old_dir

    def test_terminate_other_instances_by_image_name(self):
        """同名旧进程会被结束，当前进程不受影响。"""
        if os.name != 'nt':
            self.skipTest('Windows only')
        ping = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'),
                            'System32', 'ping.exe')
        if not os.path.isfile(ping):
            self.skipTest('ping.exe not found')
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, 'ArcaeaUpdateTest_%d.exe' % os.getpid())
            shutil.copyfile(ping, fake)
            procs = [subprocess.Popen([fake, '-t', '127.0.0.1'],
                                      stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL,
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                     for _ in range(2)]
            time.sleep(0.3)
            exe_upgrade.terminate_other_instances(fake)
            for proc in procs:
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    self.fail('旧进程没有被结束')
            self.assertTrue(all(proc.poll() is not None for proc in procs))

    def test_apply_exe_update_rejects_small_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, 'ArcaeaOFFLINEpro.exe')
            new = os.path.join(tmp, '_new_version.exe.pending')
            open(exe, 'wb').write(b'old' * 10)
            open(new, 'wb').write(b'small')
            old_exe, old_dir = exe_upgrade.current_exe, exe_upgrade.exe_dir
            exe_upgrade.current_exe = lambda: exe
            exe_upgrade.exe_dir = lambda: tmp
            try:
                ok, msg = exe_upgrade.apply_exe_update(new)
                self.assertFalse(ok)
                self.assertIn('过小', msg)
            finally:
                exe_upgrade.current_exe, exe_upgrade.exe_dir = old_exe, old_dir


# ---------------------------------------------------------------- 端到端检查
class TestCheckUpdates(unittest.TestCase):
    """用本地构造的清单替换 fetch_manifest，验证 check_updates 的判定。"""

    def _run_with(self, manifest):
        old = updater.fetch_manifest
        updater.fetch_manifest = lambda: (manifest, 'http://127.0.0.1:1')
        try:
            return updater.check_updates()
        finally:
            updater.fetch_manifest = old

    def test_newer_exe_detected(self):
        m = {
            'app': {'version': '9.9.9'},
            'exe': {'version': '9.9.9', 'codeChanged': True,
                    'download': 'https://example.com/x.exe',
                    'sha256': 'a' * 64, 'urls': [], 'url': 'https://example.com'},
            'assets': {'gameVersion': '6.0.0'},
            'files': [],
        }
        r = self._run_with(m)
        self.assertTrue(r['ok'])
        self.assertTrue(r['exe_newer'])
        self.assertEqual(r['remote_version'], '9.9.9')

    def test_older_exe_ignored(self):
        m = {
            'app': {'version': '1.0.0'},
            'exe': {'version': '1.0.0', 'codeChanged': True,
                    'download': '', 'sha256': '', 'urls': [], 'url': ''},
            'assets': {'gameVersion': '6.0.0'},
            'files': [],
        }
        r = self._run_with(m)
        self.assertTrue(r['ok'])
        self.assertFalse(r['exe_newer'])


if __name__ == '__main__':
    unittest.main(verbosity=2)