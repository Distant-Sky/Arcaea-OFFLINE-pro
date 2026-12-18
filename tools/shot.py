"""无窗口截图：用 Playwright 直接拉起 headless Chromium，不依赖外部 CDP 端口。"""
import asyncio
import os
import sys

from playwright.async_api import async_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
SHOTS = os.path.join(os.path.dirname(HERE), '_shots')


async def main():
    url = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:27801/'
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(SHOTS, 'shot.png')
    script = sys.argv[3] if len(sys.argv) > 3 else ''
    os.makedirs(os.path.dirname(out), exist_ok=True)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, channel='msedge',
                                           args=['--disable-gpu', '--hide-scrollbars'])
        page = await browser.new_page(viewport={'width': 1500, 'height': 1000},
                                      device_scale_factor=1.5)
        errs = []
        page.on('pageerror', lambda e: errs.append(str(e)))
        page.on('console', lambda m: errs.append('console.' + m.type + ': ' + m.text)
                if m.type == 'error' else None)
        await page.goto(url, wait_until='networkidle', timeout=45000)
        await page.wait_for_timeout(1200)
        if script:
            r = await page.evaluate(script)
            print('eval ->', r)
            await page.wait_for_timeout(900)
        await page.screenshot(path=out, full_page=False)
        if errs:
            print('页面错误:')
            for e in errs[:10]:
                print('  ', e)
        else:
            print('无页面错误')
        print('saved', out)
        await browser.close()


if __name__ == '__main__':
    asyncio.run(main())