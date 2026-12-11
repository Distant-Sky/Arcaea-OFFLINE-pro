#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键更新测试：启动旧版 exe → 页面上点「检查更新」→ 验证下载/替换。

用法：python tools/test_update_click.py
"""
import hashlib
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(HERE, 'dist', 'ArcaeaOFFLINEpro.exe')
SHOTS = os.path.join(HERE, '_shots')
os.makedirs(SHOTS, exist_ok=True)


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


import socket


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
    before = sha(EXE)
    print(f'[0] 更新前 exe sha256 = {before[:16]}…')

    proc = subprocess.Popen([EXE, '--no-browser', '--no-update'],
                            cwd=os.path.dirname(EXE),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f'[1] 已启动测试 exe（旧版 1.1.1-dev），pid={proc.pid}')

    if not wait_port(8000):
        print('✗ 服务未就绪')
        proc.kill()
        return 1
    print('[2] PyWebIO 服务已就绪 http://127.0.0.1:8000/')

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width': 1400, 'height': 900})
        page.on('dialog', lambda d: d.accept())   # confirm 弹窗一律确认
        page.goto('http://127.0.0.1:8000/', wait_until='load', timeout=180000)
        # 等前端 UI 就绪（物量数据加载完）
        for _ in range(60):
            if page.evaluate("() => !!document.querySelector('#btn-check')"):
                break
            page.wait_for_timeout(2000)
        page.wait_for_timeout(3000)
        page.screenshot(path=os.path.join(SHOTS, 'upd_1_page.png'))
        print('[3] 页面就绪，点击「检查更新」')

        page.evaluate("() => { const b = document.querySelector('#btn-check'); if (b) b.click(); }")
        print('[3] 已触发「检查更新」（JS 点击）')
        seen = False
        clicked = False
        download_seen = False
        for i in range(120):
            page.wait_for_timeout(1000)
            st = page.evaluate("""() => {
              const ov = document.querySelector('.upd-overlay');
              return {
                overlay: !!ov,
                title: document.querySelector('#upd-title')?.textContent || '',
                body: (document.querySelector('#upd-body')?.innerText || '').slice(0, 300),
              };
            }""")
            if st['overlay'] and not seen:
                seen = True
                print(f'[4] 弹窗出现: {st["title"]} | {st["body"][:120]}')
                page.screenshot(path=os.path.join(SHOTS, 'upd_2_found.png'))
            if seen and not clicked and st['overlay']:
                try:
                    page.evaluate(
                        "() => { const b = document.querySelector('#upd-ok'); if (b) b.click(); }")
                    clicked = True
                    print('[5] 已点击「确定更新」')
                except Exception as e:
                    print('  点确定失败:', e)
            if seen and st['body'] and ('下载' in st['body'] or '%' in st['body']) and not download_seen:
                download_seen = True
                print(f'[6] 下载进行中: {st["body"][:140]}')
            if download_seen and i % 5 == 0:
                print(f'    [{i}s] {st["title"]} | {st["body"][:120]}')

        # 等下载完成 / exe 被替换
        replaced = False
        for i in range(180):
            time.sleep(2)
            if sha(EXE) != before:
                replaced = True
                print(f'[7] exe 文件已变化（替换生效）！新 sha256 = {sha(EXE)[:16]}…')
                break
            if proc.poll() is not None:
                print(f'[7] 进程退出（poll={proc.poll()}），检查文件')
                if sha(EXE) != before:
                    replaced = True
                    print(f'    exe 已替换，新 sha256 = {sha(EXE)[:16]}…')
                break
        try:
            final = page.evaluate(
                "() => document.querySelector('#upd-body')?.innerText || ''")
            print('[8] 最终弹窗内容:', (final or '(空)')[:400])
            page.screenshot(path=os.path.join(SHOTS, 'upd_3_progress.png'))
        except Exception:
            print('[8] 页面已断开（exe 重启/退出）')
        browser.close()

    print(f'[9] 进程退出码: {proc.poll()}')
    after = sha(EXE)
    print(f'[10] 更新后 exe sha256 = {after[:16]}…  变化: {after != before}')
    if after != before:
        try:
            r = subprocess.run([EXE, '--version'], capture_output=True,
                               text=True, timeout=30)
            out = (r.stdout or '').strip()
            print('[11] 新 exe 版本:', out[:120])
        except Exception as e:
            print('[11] 新 exe 版本检查失败:', e)
    print('结果:', 'PASS' if (seen and after != before) else 'FAIL')
    return 0 if (seen and after != before) else 2


if __name__ == '__main__':
    sys.exit(main())