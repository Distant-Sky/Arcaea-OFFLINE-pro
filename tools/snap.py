#!/usr/bin/env python3
"""用无头 Edge（CDP）驱动页面并截图，用于自动化验收。

用法：
    python tools/snap.py <url> <输出png> [--wait 毫秒] [--width 1600] [--height 1400]
                         [--eval "js 表达式"] [--click "css 选择器"] [--full]

依赖：playwright（仅用于验证，不影响网页本身）。
"""
import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
EDGE = r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
PROFILE = os.path.join(os.path.dirname(HERE), '_edgeprof')


def start_edge(port=9333, width=1600, height=1400):
    args = [
        EDGE, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
        '--no-sandbox', '--disable-crash-reporter', '--disable-breakpad',
        f'--remote-debugging-port={port}', f'--window-size={width},{height}',
        f'--user-data-dir={PROFILE}', 'about:blank',
    ]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(80):
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version', timeout=0.5) as r:
                return proc, json.load(r)
        except Exception:
            time.sleep(0.15)
    proc.kill()
    raise RuntimeError('Edge 没能在 9333 端口起来')


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('url')
    ap.add_argument('out')
    ap.add_argument('--wait', type=int, default=2500)
    ap.add_argument('--width', type=int, default=1600)
    ap.add_argument('--height', type=int, default=1400)
    ap.add_argument('--eval', default=None)
    ap.add_argument('--click', default=None)
    ap.add_argument('--full', action='store_true')
    a = ap.parse_args()

    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), '_piptmp', 'libs'))
    from playwright.async_api import async_playwright

    proc, info = start_edge(a.width, a.height) if False else start_edge(9333, a.width, a.height)
    logs = []
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.connect_over_cdp(f'http://127.0.0.1:9333')
            ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
            page = await ctx.new_page()
            page.on('console', lambda m: logs.append(f'[{m.type}] {m.text}'))
            page.on('pageerror', lambda e: logs.append(f'[pageerror] {e}'))
            page.on('requestfailed', lambda r: logs.append(f'[reqfail] {r.url} {r.failure}'))
            await page.set_viewport_size({'width': a.width, 'height': a.height})
            await page.goto(a.url, wait_until='load', timeout=30000)
            await page.wait_for_timeout(a.wait)
            if a.click:
                await page.click(a.click)
                await page.wait_for_timeout(900)
            if a.eval:
                res = await page.evaluate(a.eval)
                print('EVAL:', json.dumps(res, ensure_ascii=False)[:2000])
                await page.wait_for_timeout(600)
            await page.screenshot(path=a.out, full_page=a.full)
            print(f'SHOT -> {a.out}')
    finally:
        proc.kill()
    for line in logs[:40]:
        print(line)


if __name__ == '__main__':
    asyncio.run(main())