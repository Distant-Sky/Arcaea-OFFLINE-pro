#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证 exe 打包修复：grade 评级图标 + 本地 XD SDK 加载。"""
import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(HERE, 'dist', 'ArcaeaOFFLINEpro.exe')


def wait_port(port, timeout=150):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=2):
                return True
        except Exception:
            time.sleep(1.5)
    return False


def main():
    proc = subprocess.Popen([EXE, '--no-browser', '--no-update'],
                            cwd=os.path.dirname(EXE),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print('[1] exe 启动 pid=', proc.pid)
    if not wait_port(27801):
        print('✗ 服务未就绪')
        proc.kill()
        return 1
    print('[2] 服务就绪')

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width': 1400, 'height': 900})
        page.goto('http://127.0.0.1:27801/', wait_until='load', timeout=180000)
        for _ in range(60):
            if page.evaluate("() => !!document.querySelector('#btn-check')"):
                break
            page.wait_for_timeout(2000)
        page.wait_for_timeout(2000)

        # 1) grade 图标 HTTP 状态
        base = 'http://127.0.0.1:27801/'
        for name in ['explus', 'ex', 'aa', 'a', 'b', 'c', 'd']:
            r = page.request.get(base + f'assets/img/grade/{name}.png')
            print(f'[3] grade/{name}.png -> HTTP {r.status} ({len(r.body())} bytes)')

        # 2) 本地 XD SDK 可加载
        sdk = page.evaluate("""() => new Promise((resolve) => {
          const s = document.createElement('script');
          s.src = 'assets/xd-login-sdk.js';
          s.onload = () => resolve({ loaded: !!window.XDAuth, hasFn: !!(window.XDAuth && window.XDAuth.signInWithPopup) });
          s.onerror = () => resolve({ loaded: false, error: 'onerror' });
          document.head.appendChild(s);
        })""")
        print('[4] 本地 XD SDK:', sdk)

        # 3) 页面有成绩数据时评级图标能显示（载入示例数据）
        page.click('#btn-demo')
        page.wait_for_timeout(3500)
        imgs = page.evaluate("""() => {
          const out = [];
          document.querySelectorAll('img.cc-grade-img').forEach(im => {
            out.push({ src: im.getAttribute('src'), ok: im.complete && im.naturalWidth > 0 });
          });
          return out.slice(0, 8);
        }""")
        print('[5] 评级图标渲染:', imgs)
        page.screenshot(path=os.path.join(HERE, '_shots', 'fix_check.png'))
        browser.close()
    proc.kill()
    ok = all(x['ok'] for x in imgs) if imgs else False
    print('结果:', 'PASS' if ok else 'FAIL（无评级图标或未渲染）')
    return 0 if ok else 2


if __name__ == '__main__':
    sys.exit(main())