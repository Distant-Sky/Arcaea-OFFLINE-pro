#!/usr/bin/env python3
"""7.3.1 版本的整页无头验收：截图 + 断言（B50 / 等级 / 详情弹窗 / 帧率 / 剪枝）。"""
import asyncio
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), '_piptmp', 'libs'))

from snap import start_edge  # noqa: E402
from playwright.async_api import async_playwright  # noqa: E402

URL = 'http://127.0.0.1:27801/'
OUT = os.path.join(os.path.dirname(HERE), '_shots')


async def main():
    os.makedirs(OUT, exist_ok=True)
    proc, _ = start_edge(9333, 1700, 1500)
    logs = []
    ok = True
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.connect_over_cdp('http://127.0.0.1:9333')
            ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
            page = await ctx.new_page()
            page.on('console', lambda m: logs.append(f'[{m.type}] {m.text}'))
            page.on('pageerror', lambda e: logs.append(f'[pageerror] {e}'))
            await page.set_viewport_size({'width': 1700, 'height': 1500})
            await page.goto(URL, wait_until='load', timeout=30000)
            await page.wait_for_timeout(1500)

            # 载入示例数据（7.3.1）
            await page.click('#btn-demo')
            await page.wait_for_timeout(2500)

            state = await page.evaluate("""() => ({
                ptt: state.player.total,
                n50: state.player.best50.length,
                sum50: state.player.sum50,
                sum10: state.player.sum10,
                stats: state.lastB50Stats,
                charts: state.chartIndex.length,
                titles: state.player.best50.slice(0,3).map(x=>x.chart.song.title),
                levels: [...new Set(state.chartIndex.map(c=>c.level))].length,
            })""")
            print('STATE:', json.dumps(state, ensure_ascii=False))
            expect_ptt = (state['sum50'] + state['sum10']) / 60
            print(f"公式校验: (Σ50+Σ10)/60 = {expect_ptt:.6f} vs total {state['ptt']:.6f} -> "
                  f"{'OK' if abs(expect_ptt - state['ptt']) < 1e-9 else 'FAIL'}")
            ok &= abs(expect_ptt - state['ptt']) < 1e-9
            print(f"剪枝: {state['stats']}")

            # 前 3 名与暴力计算对比
            brute = await page.evaluate("""() => {
                const arr = state.chartIndex.map(c => ({t:c.song.title, p:scoreToPtt(c.constant, scoreOf(c))}))
                    .filter(x => x.p > 0).sort((a,b)=>b.p-a.p).slice(0,3);
                return arr;
            }""")
            print('暴力前三:', json.dumps(brute, ensure_ascii=False))
            print('剪枝前三:', json.dumps(state['titles'], ensure_ascii=False))
            ok &= [b['t'] for b in brute] == state['titles']

            # 帧率
            await page.wait_for_timeout(2200)
            fps = await page.evaluate('getFps()')
            print('FPS:', fps)
            ok &= fps >= 30

            # 滚动性能
            sc = await page.evaluate("""async () => {
                const t0 = performance.now(); let frames = 0;
                await new Promise(res => {
                    const step = () => { frames++; window.scrollBy(0, 90);
                        if (performance.now() - t0 < 1500) requestAnimationFrame(step); else res(); };
                    requestAnimationFrame(step);
                });
                return { fps: Math.round(frames / ((performance.now()-t0)/1000)), scrollY: window.scrollY };
            }""")
            print('滚动帧率:', sc)
            ok &= sc['fps'] >= 30

            await page.evaluate('window.scrollTo(0,0)')
            await page.wait_for_timeout(400)
            await page.screenshot(path=os.path.join(OUT, 'b50-731.png'))
            await page.screenshot(path=os.path.join(OUT, 'b50-731-full.png'), full_page=False)

            # 点击第一张卡 → 详情弹窗
            await page.click('.chart-card')
            await page.wait_for_timeout(700)
            detail = await page.evaluate("""() => ({
                open: document.querySelector('#detail-modal').classList.contains('show'),
                title: document.querySelector('.dt-title')?.textContent,
                rows: [...document.querySelectorAll('.dt-row')].map(r => r.innerText.replace(/\\n/g,' ')),
                calc: document.querySelector('.dt-calc')?.innerText,
            })""")
            print('DETAIL:', json.dumps(detail, ensure_ascii=False)[:1200])
            ok &= detail['open']
            await page.screenshot(path=os.path.join(OUT, 'detail-731.png'))
            await page.keyboard.press('Escape')
            await page.wait_for_timeout(300)

            # 等级查询：18 级（9 级）
            await page.click('.tab[data-view="level"]')
            await page.wait_for_timeout(600)
            await page.click('.chip[data-level="18"]')
            await page.wait_for_timeout(900)
            lv = await page.evaluate("""() => ({
                cards: document.querySelectorAll('#level-cards .chart-card').length,
                note: document.querySelector('.list-note')?.textContent,
                inState: state.chartIndex.filter(c=>c.level===18).length,
                summary: document.querySelector('#level-summary')?.innerText.replace(/\\n/g,' | '),
            })""")
            print('LEVEL 18:', json.dumps(lv, ensure_ascii=False))
            ok &= lv['cards'] == lv['inState']
            await page.screenshot(path=os.path.join(OUT, 'level-731.png'))
            await page.evaluate('window.scrollTo(0,0)')
            await page.wait_for_timeout(300)
            await page.screenshot(path=os.path.join(OUT, 'level-731-top.png'))

            # 推荐 + 统计
            await page.click('.tab[data-view="reco"]')
            await page.wait_for_timeout(800)
            await page.screenshot(path=os.path.join(OUT, 'reco-731.png'))
            await page.evaluate("document.querySelector('.rtab[data-mode=\"loss\"]')?.click()")
            await page.wait_for_timeout(800)
            loss_vis = await page.evaluate("""() => ({
                cards: document.querySelectorAll('#reco-cards .chart-card').length,
                rc: [...new Set([...document.querySelectorAll('#reco-cards .chart-card')].map(c => state.songByKey.get(c.dataset.key).rc))],
                first: document.querySelector('#reco-cards .chart-card')?.innerText.replace(/\\n/g,' | '),
            })""")
            print('LOSS MODE:', json.dumps(loss_vis, ensure_ascii=False))
            ok &= 0 not in loss_vis['rc'] and 1 not in loss_vis['rc']
            await page.screenshot(path=os.path.join(OUT, 'reco-loss-731.png'))

            await page.click('.tab[data-view="stats"]')
            await page.wait_for_timeout(800)
            await page.screenshot(path=os.path.join(OUT, 'stats-731.png'), full_page=False)

            print('\n=== 断言结果:', 'PASS' if ok else 'FAIL')
    finally:
        proc.kill()
    for line in logs[:30]:
        print(line)


if __name__ == '__main__':
    asyncio.run(main())