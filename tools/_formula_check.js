/* 校核网页公式 vs 表格 I/K/L/M/N 列。
   口径：-1 = MAX（1e7+物量）；H 为空/0 = 未游玩（K=0，N 为满额失分，表格里就是这么填的）。
   期望值由 tools/_expect.py 从 xls 导出（键 = idx|rc）。 */
const fs = require('fs');
const path = require('path');
const SRC = fs.readFileSync(path.join(__dirname, '..', 'js', 'app.js'), 'utf8');
const s = SRC.indexOf('const PM_SCORE');
const e = SRC.indexOf('/* ---------------- 等级 → 替代标级');
const api = new Function(SRC.slice(s, e)
  + '\nreturn {scoreToPtt,scoreToPure,accOf,lossOf,slackOf,ratingPointOf,normScore,maxScoreOf};')();
const { scoreToPtt, scoreToPure, lossOf, slackOf, ratingPointOf, normScore } = api;

const songs = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'data', 'songs.json'), 'utf8')).songs;
const expect = JSON.parse(fs.readFileSync(path.join(__dirname, '_expect.json'), 'utf8'));

const rows = [];
for (const sg of songs) for (const d of sg.diff) {
  rows.push({ key: sg.idx + '|' + d.rc, title: sg.title, rc: d.rc, g: d.const, h: d.score, j: d.notes });
}

const keys = ['ptt', 'pure', 'loss', 'slack', 'rating'];
const maxDiff = {}; keys.forEach((k) => { maxDiff[k] = 0; });
let found = 0, compared = 0, bad = [], playedN = 0, maxN = 0, unplayedN = 0;

for (const r of rows) {
  const ex = expect[r.key];
  if (!ex) continue;
  found++;
  const raw = r.h == null ? 0 : r.h;            // data 里没成绩的行 score 可能是 null
  if (raw === -1) maxN++; else if (raw > 0) playedN++; else unplayedN++;

  const loss = lossOf(r.g, raw, r.j, r.rc);
  const got = {
    ptt: raw === 0 ? 0 : scoreToPtt(r.g, raw, r.j),
    pure: raw === 0 ? 0 : scoreToPure(raw, r.j),
    loss,
    slack: slackOf(raw, r.j),
    rating: loss == null ? null : ratingPointOf(r.g, loss),
  };
  for (const k of keys) {
    const ev = ex[k], gv = got[k];
    if (r.rc < 2 && (k === 'loss' || k === 'rating')) {
      if (gv !== null) bad.push({ key: r.key, k, ev, gv, why: 'PST/PRS 不应展示' });
      continue;
    }
    if (ev == null || gv == null) { if (ev !== gv) bad.push({ key: r.key, k, ev, gv }); continue; }
    compared++;
    const d = Math.abs(ev - gv);
    if (d > maxDiff[k]) maxDiff[k] = d;
    const tol = k === 'pure' ? 0 : 1e-6;
    if (d > tol) bad.push({ key: r.key, title: r.title, k, ev, gv, d });
  }
}

console.log(`对照 ${found} 张谱面（MAX ${maxN} / 已游玩 ${playedN} / 未游玩 ${unplayedN}），比较 ${compared} 个数值`);
console.log('最大误差：', Object.fromEntries(Object.entries(maxDiff).map(([k, v]) => [k, Number(v.toExponential(2))])));
if (bad.length) {
  console.log(`❌ ${bad.length} 处不一致，前 8：`);
  bad.slice(0, 8).forEach((b) => console.log('  ', JSON.stringify(b)));
} else {
  console.log('✅ ptt / 准度 / 失分 / 余量 / 评价分 全部与表格一致（含未游玩行）');
}

/* 边界自检 */
const chk = [
  ['未游玩满额失分 = 28.5G + 9.5G（两项都封顶）', lossOf(12, 0, 2228, 3), 28.5 * 12 + 9.5 * 12],
  ['未游玩准度 = 0', scoreToPure(0, 2228), 0],
  ['未游玩 ptt = 0', scoreToPtt(12, 0, 2228), 0],
  ['MAX 失分 = 0', lossOf(12, -1, 2221, 3), 0],
  ['MAX 准度 = 物量', scoreToPure(-1, 2221), 2221],
  ['PM(1e7+100) 失分 > 0', lossOf(12, 10000100, 2221, 3) > 0, true],
  ['PST 无失分', lossOf(3.5, 0, 400, 0), null],
];
for (const [name, got, want] of chk) {
  const ok = typeof want === 'number' ? Math.abs(got - want) < 1e-9 : got === want;
  console.log(`${ok ? '✅' : '❌'} ${name}: ${JSON.stringify(got)}${ok ? '' : ' (期望 ' + JSON.stringify(want) + ')'}`);
}