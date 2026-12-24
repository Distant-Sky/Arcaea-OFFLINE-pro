/* 导出链路冒烟测试：直接跑 app.js 里的「zip 内补 H 列」逻辑。
 *
 * 为什么单独测：网页导出不能靠 SheetJS 重写（会掉样式），现在改成直接改
 * 模板 zip 里的工作表 XML。这段逻辑不依赖 DOM，用 Node 跑最快，产出的
 * xlsx 再交给 tools/test_xlsx_export.py 用 openpyxl 校验。
 *
 * 用法：
 *     node tools/test_xlsx_patch.js
 */
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.dirname(__dirname);
const APP = path.join(ROOT, 'js', 'app.js');
const TEMPLATE = path.join(ROOT, 'assets', 'tables', 'Arcaea万能查分表7.3.10-模板.xlsx');
const OUT_DIR = path.join(ROOT, '_test_out');

function loadHelpers() {
  const src = fs.readFileSync(APP, 'utf8');
  const start = src.indexOf('const _crcTable');
  const end = src.indexOf('/* 老浏览器兜底');
  if (start < 0 || end < 0 || end <= start) {
    throw new Error('在 app.js 里找不到 zip 辅助函数块（标记被改过？）');
  }
  const helpers = src.slice(start, end);
  const ctx = {
    TextDecoder, TextEncoder, Blob, Response,
    DecompressionStream, CompressionStream, console,
    chartKey: (idx, rc) => idx + '|' + rc,
    TABLE_SHEET_NAME: 'Arcaea',
  };
  vm.runInNewContext(helpers, ctx, { filename: 'app.js#zip-helpers' });
  return ctx;
}

async function main() {
  const h = loadHelpers();
  const buf = fs.readFileSync(TEMPLATE).buffer.slice(0);
  const zip = h.readZip(buf);
  const sheet = await h.pickSheetEntry(buf, zip);
  if (!sheet) throw new Error('找不到工作表条目');
  const xml = new TextDecoder().decode(await h.readZipEntry(buf, zip.entries.get(sheet)));
  const rowOf = h.parseTemplateRows(xml);
  console.log('模板行数：', rowOf.size);

  // 挑几张真实谱面：551|3 = DEINOS PHAINEIN INS，280|3 = Testify，547|3 = DREAD AREA INS
  const picks = [
    ['551|3', 9980000],
    ['280|3', 10006285],   // 物量异常那条的类似分数
    ['547|3', -1],         // MAX 记 -1
    ['116|2', 9500000],
  ];
  const rows = new Map();
  for (const [key, score] of picks) {
    const r = rowOf.get(key);
    if (r == null) throw new Error('模板里找不到 ' + key);
    rows.set(r, score);
  }
  const patched = h.patchScoreColumn(xml, rows);
  if (patched.written.size !== rows.size) {
    throw new Error(`只填进去 ${patched.written.size} 行，应该 ${rows.size} 行`);
  }

  const outBytes = new TextEncoder().encode(patched.xml);
  const deflated = await h.deflateRaw(outBytes);
  const p = deflated
    ? { method: 8, crc: h.crc32(outBytes), csize: deflated.length, usize: outBytes.length, data: deflated }
    : { method: 0, crc: h.crc32(outBytes), csize: outBytes.length, usize: outBytes.length, data: outBytes };
  const blob = h.writeZip(buf, zip, new Map([[sheet, p]]));
  const bytes = Buffer.from(await blob.arrayBuffer());

  fs.mkdirSync(OUT_DIR, { recursive: true });
  const out = path.join(OUT_DIR, 'export_patch_test.xlsx');
  fs.writeFileSync(out, bytes);
  console.log('已写出', out, bytes.length, 'bytes');
  console.log('填写行：', [...rows.entries()].map(([r, s]) => `H${r}=${s}`).join(', '));
}

main().catch((e) => { console.error(e); process.exit(1); });