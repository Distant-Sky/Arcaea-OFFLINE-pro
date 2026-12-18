#!/usr/bin/env python3
"""用 CDP 跑一组页面交互并截图，用于验收（改完代码后跑一遍）。

python tools/verify.py            # 走一遍全部视图
"""
import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, '_shots')
EDGE = r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
sys.path.insert(0, os.path.join(os.path.dirname(ROOT), '_piptmp', 'libs'))
from playwright.async_api import async_playwright  # noqa: E402

PORT = 9345


def start_edge():
    proc = subprocess.Popen([
        EDGE, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
        '--no-sandbox', '--disable-crash-reporter', '--disable-breakpad',
        f'--remote-debugging-port={PORT}', '--window-size=1600,1400',
        f'--user-data-dir={os.path.join(ROOT, "_edgeprof2")}', 'about:blank',
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{PORT}/json/version', timeout=0.5).close()
            return proc
        except Exception:
            time.sleep(0.15)
    proc.kill()
    raise RuntimeError('edge 启动失败')


async def main():
    os.makedirs(OUT, exist_ok=True)
    proc = start_edge()
    logs = []
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.connect_over_cdp(f'http://127.0.0.1:{PORT}')
            ctx = browser.contexts[0]
            page = await ctx.new_page()
            page.on('console', lambda m: logs.append(f'[{m.type}] {m.text}'))
            page.on('pageerror', lambda e: logs.append(f'[pageerror] {e}'))
            page.on('requestfailed', lambda r: logs.append(f'[reqfail] {r.url[:110]}'))
            await page.set_viewport_size({'width': 1600, 'height': 1400})
            await page.goto('http://127.0.0.1:27801/', wait_until='load')
            await page.wait_for_timeout(2500)

            info = await page.evaluate("({songs: state.songs.length, charts: state.chartIndex.length, levels: [...new Set(state.chartIndex.map(c=>c.level))].sort((a,b)=>a-b)})")
            print('DATA:', json.dumps(info, ensure_ascii=False))

            await page.evaluate('loadDemo()')
            await page.wait_for_timeout(1200)
            await page.screenshot(path=os.path.join(OUT, 'b50.png'))
            print('SHOT b50')

            await page.click('.tab[data-view="level"]')
            await page.wait_for_timeout(1200)
            await page.screenshot(path=os.path.join(OUT, 'level.png'))
            print('SHOT level')

            await page.click('.tab[data-view="reco"]')
            await page.wait_for_timeout(1200)
            await page.screenshot(path=os.path.join(OUT, 'reco.png'))
            print('SHOT reco')

            await page.click('.tab[data-view="stats"]')
            await page.wait_for_timeout(1400)
            await page.screenshot(path=os.path.join(OUT, 'stats.png'))
            print('SHOT stats')

            bad = await page.evaluate('''async () => {
              const urls = new Set();
              document.querySelectorAll('*').forEach((el) => {
                const bg = getComputedStyle(el).backgroundImage;
                const m = bg && bg.match(/url\\("?([^")]+)"?\\)/);
                if (m) urls.add(m[1]);
              });
              const bad = [];
              await Promise.all(Array.from(urls).map((u) => new Promise((res) => {
                const img = new Image();
                img.onload = () => res();
                img.onerror = () => { bad.push(u); res(); };
                img.src = u;
              })));
              return { total: urls.size, bad: bad };
            }''')
            print('IMAGES:', json.dumps(bad, ensure_ascii=False)[:600])
    finally:
        proc.kill()
    for line in logs:
        if 'error' in line.lower() or 'fail' in line.lower():
            print(line)


if __name__ == '__main__':
    asyncio.run(main())