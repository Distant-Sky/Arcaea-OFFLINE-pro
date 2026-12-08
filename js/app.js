/* ============================================================
   Arcaea 查分台 — 逻辑层
   数据来源：万能查分表(xlsx/xls) / 存档 CSV / JSON
   ============================================================ */
'use strict';

const CFG = {
  assetBase: 'assets/',
  dataUrl: 'data/songs.json',
  jacketExt: '.webp',
  jacketDir: 'assets/jackets_sm/',
  // 背景循环使用的 world 背景
  bgPool: ['1', '2', '3', '4', '5', '6', '7', '8', '9', '10', 'world', 'world2', '1001'],
};

const RC_NAME = { 0: 'PAST', 1: 'PRESENT', 2: 'FUTURE', 3: 'BEYOND', 4: 'ETERNAL' };
/* difficulty_selector_*.png 的尺寸与数字所占区域（像素，基于 1080p 素材）。
   numX/numY 是**数字框左上角**：由菱形色块实测中心（rc0 = 186,57；其余 = 116,57）
   减去半个框（numW/2、numH/2）得到，保证数字落在菱形正中，而不是整张图的中间。
   numDy 是字体视觉重心的垂直补偿（数字默认略偏上）。 */
const DIFF_UI = {
  0: { file: 'difficulty_selector_0', w: 293, h: 124, numX: 133, numY: 28, numW: 106, numH: 58, numDy: 0, fontSize: 44 },
  1: { file: 'difficulty_selector_1', w: 218, h: 124, numX: 63, numY: 28, numW: 106, numH: 58, numDy: 0, fontSize: 44 },
  2: { file: 'difficulty_selector_2', w: 218, h: 124, numX: 63, numY: 28, numW: 106, numH: 58, numDy: 0, fontSize: 44 },
  3: { file: 'difficulty_selector_3', w: 209, h: 124, numX: 63, numY: 28, numW: 106, numH: 58, numDy: 0, fontSize: 44 },
  4: { file: 'difficulty_selector_4', w: 209, h: 124, numX: 63, numY: 28, numW: 106, numH: 58, numDy: 0, fontSize: 44 },
};

/* ---------------- 状态 ---------------- */
const state = {
  songs: [],                 // 曲目（含谱面）
  songByKey: new Map(),      // idx|rc -> chart
  chartIndex: [],            // 所有谱面（扁平）
  scores: new Map(),         // idx|rc -> score
  player: { name: '', total: 0, played: [], best30: [], best10: [], pttBonus: 0, r10: 0, bonus: 0, sum30: 0, sum10: 0 },
  level: 9.5,
  recoMode: 'ptt',
  levelOnlyUnplayed: false,
  levelSearch: '',
  /* 排序：key = ptt / loss / score / const，dir = desc / asc（默认降序） */
  levelSort: { key: 'ptt', dir: 'desc' },
  /* 按难度查询：rc0..4 = PST/PRS/FTR/BYD/ETR，-1 = 主要难度（FTR+BYD+ETR） */
  diffFilter: -1,
  diffSort: { key: 'ptt', dir: 'desc' },
  diffOnlyUnplayed: false,
  diffSearch: '',
  view: 'b50',
  dataSource: '',
  songsMeta: null,           // songs.json 的 meta（曲目数据对应的游戏版本）
  songsByTitle: new Map(),   // 曲名 -> song（导入表格时按曲名兜底匹配）
  chartsByConst: [],         // 定数降序的谱面（B50 剪枝用）
  lastB50Stats: null,        // 上一次 B50 计算的剪枝统计（详情面板里展示）
};

/* ---------------- 工具 ---------------- */
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.prototype.slice.call(document.querySelectorAll(sel));
const pad2 = (n) => String(n).padStart(2, '0');
const fmtScore = (s) => (s === null || s === undefined || s <= 0) ? '—' : String(s).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const fmtNum = (n, d = 2) => (Number.isFinite(n) ? n.toFixed(d) : '—');
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function jacketUrl(song, rc) {
  /* songs.json 的 jacket 字段是封面文件名主干（游戏 song id），缺失时退回 idx。
     BYD / ETR 等难度可能有独立封面（songlist 里 jacketOverride=true），
     游戏包里对应 <id>_<rc>.jpg，提取时也存成 <id>_<rc>.webp。
     存在就用专属图，否则退回基础图。rc 传 undefined 时一律用基础图。 */
  const stem = (song && (song.jacket || song.id)) || '';
  const base = CFG.jacketDir + encodeURIComponent(stem);
  if (rc != null && song && song.jacketOverride && song.jacketOverride[rc]) {
    return base + '_' + rc + CFG.jacketExt;
  }
  return base + CFG.jacketExt;
}
function bgUrl(name) { return CFG.assetBase + 'img/world/' + name + '.jpg'; }

/* 某个谱面实际显示的曲名。
   BYD / ETR 有可能是另一首歌（songlist 里该难度带 title_localized），
   例如 PRAGMATISM 的 BYD 叫 PRAGMATISM -RESURRECTION-。 */
function chartDisplayTitle(chart) {
  if (!chart) return '';
  if (chart.titleOverride) return chart.titleOverride;
  return (chart.song && chart.song.title) || '';
}
function diffUi(rc) { return DIFF_UI[rc] || DIFF_UI[2]; }

/* ============================================================
   公式全部移植自《Arcaea 万能查分表7.3.1.xls》（H=分数 G=定数 J=物量）：
     I 列 ptt     = IF(H=-1, G+2.2, IF(H<5900000, 0, MAX(MIN(G+(H-9600000)/200000, G+2),
                    G+(H-9500000)/300000, 0) + 0.2))
     K 列 准度(大p)= IF(H=-1, J, FLOOR(H-FLOOR(H/5000000*J,1)*5000000/J,1) + 1-FLOOR(H/10000000,1)) + IF(H=0,-1,0)
     L 列 评价分  = G*38 - N
     M 列 余量    = IF(H=-1, 0, J + 10000000 - H)
     N 列 失分数  = IF(H=-1, 0, MAX(MIN(28.5*G, (10000000-H)/10000000*100*28.5*G), 0)
                    + MAX(MIN(9.5*G, (0.995*J-K)/J*100*G), 0))
     U11 Best50   = (前50名之和 + 前10名之和) / 60
   ============================================================ */
const PM_SCORE = 10000000;
/* 体系（以用户给的口径为准）：
     MAX  = 10,000,000 + 物量（每个 NOTE 多 1 分）—— 表格里记作 -1
     PM   = 分数 > 10,000,000 但未到 MAX（有零点几个小 P 不是 PURE）
     0 失分 = 准度 100%（小 P 全满，即达到 MAX），不需要额外条件 */
function isPmScore(score, notes) {
  if (score === -1) return true;                    // -1 = MAX
  if (!Number.isFinite(score)) return false;
  if (notes && score >= PM_SCORE + notes) return true;   // 到 MAX 也算全 P
  return score > PM_SCORE;                          // >1e7 但未到 MAX = PM
}
/* MAX 分数 = 10,000,000 + 物量 */
function maxScoreOf(notes) { return PM_SCORE + (notes || 0); }
/* 把 -1（MAX）归一成真实 MAX 分数，其它保持原值 */
function normScore(score, notes) {
  if (score === -1) return maxScoreOf(notes);
  return Number.isFinite(score) && score > 0 ? score : 0;
}

/* scoreToPtt 的反函数：某个定数的谱面要拿到 targetPtt，最低需要多少分。
   直接对 ptt 公式做二分，不用代数反解——公式里有 floor 归一化，
   代数解的取整会和实际差 1 分，二分能保证「这个分数够、少 1 分不够」。
   打满也到不了则返回 null。 */
function scoreNeededForPtt(constant, targetPtt, notes) {
  if (!(constant > 0)) return null;
  const n = notes || 0;
  const cap = maxScoreOf(n);
  // 打满（MAX，等价于 -1）都拿不到就放弃
  if (scoreToPtt(constant, -1, n) < targetPtt) return null;
  if (scoreToPtt(constant, 0, n) >= targetPtt) return 1;   // 随便打都有
  let lo = 1, hi = cap;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (scoreToPtt(constant, mid, n) >= targetPtt) hi = mid;
    else lo = mid + 1;
  }
  return lo;
}

/* 把分数对齐成「游戏里正常能打出来的整数」：末尾补到整百。
   二分给出的可能比理论值多 1~2 分（物量归一化取整导致），
   向上取整到整百仍然达标，也更符合实际打歌的分数形态。 */
function alignScoreForPtt(constant, targetPtt, notes, rawNeed) {
  if (rawNeed == null || rawNeed <= 1) return rawNeed;
  const n = notes || 0;
  const step = 100;
  let v = Math.ceil(rawNeed / step) * step;
  const cap = maxScoreOf(n);
  if (v > cap) v = rawNeed;          // 越界就不对齐
  // 对齐后必须仍然达标
  return scoreToPtt(constant, v, n) >= targetPtt ? v : rawNeed;
}

/* 表格 I 列：ptt。MAX（H=-1）拿 +2.2；PM（>1e7）封顶 +2.2；其余 +0.2 */
function scoreToPtt(constant, rawScore, notes) {
  if (!(constant > 0)) return 0;
  if (rawScore === -1) return constant + 2.2;
  const h = normScore(rawScore, notes);
  if (h < 5900000) return 0;
  const base = Math.max(Math.min(constant + (h - 9600000) / 200000, constant + 2),
    constant + (h - 9500000) / 300000, 0);
  return Math.min(base + 0.2, constant + 2.2);
}
/* 不含 +0.2 的基础 ptt */
function scoreToStep(constant, rawScore, notes) {
  if (!(constant > 0)) return 0;
  if (rawScore === -1) return constant + 2;
  const h = normScore(rawScore, notes);
  return Math.max(Math.min(constant + (h - 9600000) / 200000, constant + 2),
    constant + (h - 9500000) / 300000, 0);
}

/* 表格 K 列：准度（纯小 P 数）；MAX（-1）时准度 = 物量。
   未游玩（H=0）时表格给 K=0（不是 -1），以便 N 列算出满额失分。 */
function scoreToPure(rawScore, notes) {
  if (!notes) return 0;
  if (rawScore === -1) return notes;
  if (rawScore === 0) return 0;
  const h = normScore(rawScore, notes);
  if (h <= 0) return 0;
  return Math.floor(h - Math.floor(h / 5000000 * notes, 1) * 5000000 / notes, 1)
    + 1 - Math.floor(h / PM_SCORE, 1);
}
/* 准度百分比（K/J） */
function accOf(rawScore, notes) {
  if (!notes) return 0;
  if (isPmScore(rawScore)) return 1;
  return Math.max(0, Math.min(1, scoreToPure(rawScore, notes) / notes));
}
/* 表格 N 列：失分数；PST/PRS 不参与（返回 null）
   失分对**未游玩**的谱面同样成立：H=0、K=0 代入即得满额失分 28.5G（+ MIN 项封顶），
   这正是表格里那些空行的取值。
   MAX（-1）按真实分数 1e7+物量 算，准度满所以失分为 0。

   ★ 异常物量：部分谱面在服务器上多算了一些 NOTE（永远打不到），
     这些额外物量**只影响失分**，不影响准度。
     所以本函数多接一个 srvNotes：失分里的「满分基准」用它，准度仍用真实物量 notes。
   @param rawScore  表格原始分数（-1 = MAX，0 = 未游玩）
   @param notes     真实物量（准度用）
   @param srvNotes  服务器物量（失分用）；缺省时与 notes 相同
   @param exact     可选：已知的精确分数 */
function lossOf(constant, rawScore, notes, rc, exact, srvNotes) {
  if (rc != null && rc < 2) return null;
  if (!(constant > 0) || !notes) return 0;
  const h = (exact != null && Number.isFinite(exact) && exact > 0) ? exact : normScore(rawScore, notes);
  const k = Math.max(0, scoreToPure(rawScore === 0 ? 0 : rawScore, notes));
  /* ★ 异常物量：只影响失分，不影响准度。
     两个失分项里的「物量」全部换成服务器物量 base：
       第一项 (1e7 + 物量 - H)：服务器物量越大，同一分数离服务器的满分越远 → 失分可变大
       第二项 (0.995*J - K)/J  ：分母与目标都用 base
     注意：异常物量也可能让失分**变小**（例如服务器的 0.995 目标恰好更容易满足），
     所以这里不做任何方向性假设，公式照样算、结果由数据决定。 */
  const base = Number.isFinite(srvNotes) && srvNotes > 0 ? srvNotes : notes;
  const lost = Math.max(Math.min(28.5 * constant,
    (PM_SCORE + base - notes - h) / PM_SCORE * 100 * 28.5 * constant), 0)
    + Math.max(Math.min(9.5 * constant, (0.995 * base - k) / base * 100 * constant), 0);
  return lost;
}
/* 表格 M 列：余量 / 距离满分
   只用正常物量：异常物量**只影响失分**，对玩家实际游玩体验没有任何影响。 */
function slackOf(rawScore, notes) {
  return notes + PM_SCORE - normScore(rawScore, notes);
}
/* 表格 L 列：评价分 */
function ratingPointOf(constant, loss) {
  if (loss == null) return null;
  return constant * 38 - loss;
}

/* 该谱面能达到的最高 ptt（表格 U12 里也是 定数+2.2） */
function maxPttOf(constant) { return constant + 2.2; }

/* ---------------- 等级 → 标级 ---------------- */
/* 标级由**定数的小数位**决定（不再使用查分表的等级列）：
     定数 .0 ~ .6 → 普通等级      例：9.5 → 9、11.3 → 11
     定数 .7 ~ .9 → 带 + 的等级   例：9.7 → 9+、11.8 → 11+
   唯一例外：dropdead FTR（定数 9.1）官方标级是 8+。
   内部一律存"等级值"：整数 = 普通，+.5 表示带 +（9 = 9，9.5 = 9+），
   这样排序、筛选、文案都只要处理一种数字。 */
const LEVEL_EXCEPTIONS = [
  /* title, rc, 标级字符串 */
  { title: 'dropdead', rc: 2, label: '8+' },
];

function levelFromConstant(constant) {
  if (!(constant > 0)) return 0;
  const base = Math.floor(constant + 1e-9);
  const frac = constant - base;
  /* .7 起算 +（浮点误差用 1e-9 兜底） */
  return frac >= 0.7 - 1e-9 ? base + 0.5 : base;
}

/* 等级值 → 展示字符串（9 → "9"，9.5 → "9+"） */
function levelToLabel(level) {
  if (!Number.isFinite(level) || level <= 0) return '?';
  const i = Math.floor(level + 1e-9);
  return Math.abs(level - i - 0.5) < 1e-9 ? `${i}+` : String(i);
}

/* 展示字符串 → 等级值（"9+" → 9.5，"11" → 11） */
function labelToLevel(label) {
  const m = String(label).trim().match(/^(\d+)(\+?)$/);
  if (!m) return NaN;
  return Number(m[1]) + (m[2] ? 0.5 : 0);
}

/* 等级值 → "9+" / "9" 这一档对应的等级列索引（用于配色）
   普通 9 = 18，9+ = 19，与旧等级列一致，配色表不用改 */
function levelIndexOf(level) {
  const i = Math.floor(level + 1e-9);
  return Math.abs(level - i - 0.5) < 1e-9 ? i * 2 + 1 : i * 2;
}

/* ---------------- 数据加载 ---------------- */
async function loadSongData() {
  const res = await fetch(CFG.dataUrl, { cache: 'no-cache' });
  if (!res.ok) throw new Error('songs.json 载入失败：' + res.status);
  const payload = await res.json();
  state.songsMeta = payload.meta || null;
  state.songs = payload.songs.filter((s) => s.diff && s.diff.length);
  state.chartIndex = [];
  state.songByKey.clear();
  state.songsByTitle.clear();
  if (!state.songByJacket) state.songByJacket = new Map();
  state.songByJacket.clear();       // jacket|rc -> chart（yurisaki 导出用 SongId 匹配）
  for (const s of state.songs) {
    state.songsByTitle.set(String(s.title).trim(), s);
    for (const d of s.diff) {
      /* 等级一律由定数推算（.0~.6 普通 / .7~.9 带 +），查分表的等级列不再采用 */
      let lv = levelFromConstant(d.const);
      const ex = LEVEL_EXCEPTIONS.find((e) => e.rc === d.rc
        && String(s.title).trim().toLowerCase() === e.title.toLowerCase());
      if (ex) lv = labelToLevel(ex.label);
      const chart = {
        song: s, idx: s.idx, rc: d.rc, constant: d.const, notes: d.notes, designer: d.designer,
        /* 服务器物量：部分谱面在服务器上多算了 NOTE（永远打不到）。
           只用于算失分，准度仍用真实物量 notes。缺省等于 notes。 */
        srvNotes: (Number.isFinite(d.srvNotes) && d.srvNotes > d.notes) ? d.srvNotes : d.notes,
        srvExtra: Number.isFinite(d.srvExtra) ? d.srvExtra : 0,
        level: lv, levelLabel: levelToLabel(lv), levelFromTable: false,
        id: s.id,
        /* 数据包里自带的分数（查分表导入时就有；-1 = 理论值） */
        dataScore: (d.score != null && Number.isFinite(d.score)) ? d.score : null,
      };
      chart.key = chartKey(s.idx, d.rc);
      /* 该难度的独立曲名（BYD/ETR 可能是另一首歌），没有就用主曲名 */
      chart.titleOverride = d.titleOverride || null;
      if (chart.titleOverride) chart.song = { ...s, title: chart.titleOverride };
      /* 签到曲/隐藏曲定数为 0，跳过，避免污染等级与推荐 */
      if (!(chart.constant > 0) || !(chart.notes > 0)) continue;
      if (chart.dataScore) state.scores.set(chart.key, chart.dataScore);
      state.chartIndex.push(chart);
      state.songByKey.set(chart.key, chart);
      if (s.jacket) state.songByJacket.set(String(s.jacket) + '|' + d.rc, chart);
    }
  }
  /* 预排序：定数从高到低（B50 剪枝要用到） */
  state.chartsByConst = state.chartIndex.slice().sort((a, b) => b.constant - a.constant || a.idx - b.idx || a.rc - b.rc);
  return payload;
}

/* 分数：优先用载入的成绩（导入的表格覆盖数据包自带的），没有就是 0 */
function scoreOf(chart) {
  const s = state.scores.get(chart.key);
  return (s == null || !Number.isFinite(s)) ? 0 : s;
}
function hasScore(chart) { return scoreOf(chart) !== 0; }

function chartKey(idx, rc) { return idx + '|' + rc; }

function refreshLevels() {
  /* 等级只由定数推算，导入表格不会覆盖它 */
  for (const c of state.chartIndex) {
    c.level = levelFromConstant(c.constant);
    const ex = LEVEL_EXCEPTIONS.find((e) => e.rc === c.rc
      && String(c.song.title).trim().toLowerCase() === e.title.toLowerCase());
    if (ex) c.level = labelToLevel(ex.label);
    c.levelLabel = levelToLabel(c.level);
  }
}

/* ---------------- 解析：万能查分表 ---------------- */
function parseWorkbook(ab, fileName) {
  const wb = XLSX.read(ab, { type: 'array' });
  const sheet = wb.Sheets[wb.SheetNames[0]];
  const rows = XLSX.utils.sheet_to_json(sheet, { header: 1, raw: true, defval: null });
  let headerRow = -1;
  for (let i = 0; i < Math.min(rows.length, 6); i++) {
    if (rows[i] && String(rows[i][1] || '').trim() === '曲目') { headerRow = i; break; }
  }
  if (headerRow < 0) throw new Error('表格里没有找到"曲目"表头，确认这是万能查分表吗？');

  const scores = new Map();
  let matched = 0, unmatched = 0;
  const unmatchedTitles = [];
  for (let r = headerRow + 1; r < rows.length; r++) {
    const row = rows[r]; if (!row) continue;
    const title = String(row[1] == null ? '' : row[1]).trim();
    if (!title) continue;
    const diff = Number(row[5]);
    const constRaw = Number(row[6]);
    const rawScore = row[7] == null || row[7] === '' ? 0 : Number(row[7]);
    const idx = Number(row[0]);
    if (!Number.isFinite(diff)) continue;

    /* 等级列（D 列）忽略：标级由定数推算 */
    const rc = diff;
    /* 查分表约定：-1 = 理论值；空/0 = 没打 */
    if (!Number.isFinite(rawScore) || rawScore === 0) continue;

    let chart = state.songByKey.get(chartKey(idx, rc)) || null;
    if (!chart && Number.isFinite(constRaw)) {
      /* idx 变了（版本漂移）：先按曲名 + 定数，再按曲名 + 难度 */
      const song = state.songsByTitle.get(title);
      if (song) {
        const byConst = song.diff.find((d) => d.rc === rc && Math.abs(d.const - constRaw) < 0.001);
        if (byConst) chart = state.songByKey.get(chartKey(song.idx, byConst.rc)) || null;
        if (!chart) chart = state.songByKey.get(chartKey(song.idx, rc)) || null;
      }
    }
    if (!chart) {
      unmatched++;
      if (unmatchedTitles.length < 8) unmatchedTitles.push(title);
      continue;
    }
    matched++;
    scores.set(chart.key, rawScore === -1 ? -1 : rawScore);
  }
  /* 表格的等级列（D 列）不采用：等级只由定数推算，见 refreshLevels() */
  refreshLevels();
  return { scores, matched, unmatched, unmatchedTitles, source: fileName };
}

/* ---------------- 解析：CSV / JSON ---------------- */
function parseTableText(text, fileName) {
  const trimmed = text.trim();
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) return parseJsonScores(JSON.parse(trimmed), fileName);
  return parseCsvScores(parseCSV(text), fileName);
}

function parseCSV(text) {
  const rows = []; let row = []; let cur = ''; let q = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (q) {
      if (ch === '"') { if (text[i + 1] === '"') { cur += '"'; i++; } else q = false; }
      else cur += ch;
    } else if (ch === '"') q = true;
    else if (ch === ',') { row.push(cur); cur = ''; }
    else if (ch === '\n') { row.push(cur); rows.push(row); row = []; cur = ''; }
    else if (ch === '\r') { /* skip */ }
    else cur += ch;
  }
  if (cur.length || row.length) { row.push(cur); rows.push(row); }
  return rows.filter((r) => r.some((c) => String(c).trim() !== ''));
}

function findCol(header, names) {
  for (const n of names) {
    const i = header.findIndex((h) => String(h).trim().toLowerCase() === n.toLowerCase());
    if (i >= 0) return i;
  }
  for (const n of names) {
    const i = header.findIndex((h) => String(h).trim().toLowerCase().includes(n.toLowerCase()));
    if (i >= 0) return i;
  }
  return -1;
}

function parseCsvScores(rows, fileName) {
  if (!rows.length) throw new Error('CSV 是空的');
  /* yurisaki 导出格式：SongId,Difficulty,Score,Constant,Potential,LS,MaxPure,... */
  const head0 = rows[0].map((c) => String(c).trim());
  if (head0.includes('SongId') && head0.includes('Difficulty')) {
    return parseYurisakiCsv(rows, fileName);
  }
  let headerRow = 0;
  for (let i = 0; i < Math.min(rows.length, 4); i++) {
    const lower = rows[i].map((c) => String(c).toLowerCase());
    if (lower.some((c) => c.includes('rating') || c === '难度' || c === 'rc')) { headerRow = i; break; }
  }
  const header = rows[headerRow].map((c) => String(c));
  const iIdx = findCol(header, ['idx', 'songid', '歌曲id']);
  const iTitle = findCol(header, ['title', '曲目', 'song']);
  const iRc = findCol(header, ['ratingclass', 'rating_class', 'rc', '难度']);
  const iScore = findCol(header, ['score', '分数']);
  const iConst = findCol(header, ['constant', '定数']);
  const scores = new Map(); let matched = 0, unmatched = 0;
  if (iScore < 0) {
    /* 没有分数列：这是谱面表本身，只能拿曲目信息 */
    return { scores, matched: 0, unmatched: rows.length - headerRow - 1, unmatchedTitles: [], source: fileName, note: '这份 CSV 没有 score 列，已只用来匹配曲目' };
  }
  for (let r = headerRow + 1; r < rows.length; r++) {
    const row = rows[r];
    const title = iTitle >= 0 ? String(row[iTitle] || '').trim() : '';
    const idx = iIdx >= 0 ? Number(row[iIdx]) : NaN;
    const rc = iRc >= 0 ? Number(row[iRc]) : NaN;
    const score = Number(row[iScore]);
    const constRaw = iConst >= 0 ? Number(row[iConst]) : NaN;
    if (!Number.isFinite(score) || score === 0) continue;
    let chart = null;
    if (Number.isFinite(idx) && Number.isFinite(rc)) chart = state.songByKey.get(chartKey(idx, rc));
    if (!chart && title) {
      const song = state.songsByTitle.get(title);
      if (song) {
        chart = Number.isFinite(rc) ? (state.songByKey.get(chartKey(song.idx, rc)) || null) : null;
        if (!chart && Number.isFinite(constRaw)) {
          const byConst = song.diff.find((d) => Math.abs(d.const - constRaw) < 0.001);
          if (byConst) chart = state.songByKey.get(chartKey(song.idx, byConst.rc)) || null;
        }
      }
    }
    if (!chart) { unmatched++; continue; }
    matched++;
    scores.set(chart.key, score === -1 ? -1 : score);
  }
  return { scores, matched, unmatched, unmatchedTitles: [], source: fileName };
}

/* ---------------- yurisaki 第三方导出（推荐，不需要 Arcaea Online） ----------------
   流程：对 yurisaki bot 私聊 /a export → 验证账号归属 → 得到一串后缀
        → 访问 u.yurisaki.top/<后缀> 下载 zip → 里面是 all_scores.csv / best_scores.csv
   列：SongId,Difficulty,Score,Constant,Potential,LS,MaxPure,Pure,Far,Lost,ClearType,Timestamp,DateTime
     SongId 就是游戏内 song id，和 songs.json 的 jacket 字段一致，比按曲名对更准。
     注意：它的导出不含大量 PST/PRS 低分成（那些不计 rating），FTR/BYD/ETR 是完整的。 */
function parseYurisakiCsv(rows, fileName) {
  const header = rows[0].map((c) => String(c).trim());
  const col = (n) => header.findIndex((h) => h.toLowerCase() === n.toLowerCase());
  const iSong = col('SongId'), iDiff = col('Difficulty'), iScore = col('Score');
  const iPure = col('Pure'), iFar = col('Far'), iLost = col('Lost');
  const iTime = col('Timestamp'), iClear = col('ClearType');
  const iMaxPure = col('MaxPure');
  if (iSong < 0 || iDiff < 0 || iScore < 0) {
    throw new Error('yurisaki CSV 缺少 SongId / Difficulty / Score 列');
  }
  const scores = new Map(); let matched = 0, unmatched = 0;
  const missing = [];
  for (let r = 1; r < rows.length; r++) {
    const row = rows[r];
    const songId = String(row[iSong] || '').trim();
    const rc = Number(row[iDiff]);
    const score = Number(row[iScore]);
    if (!songId || !Number.isFinite(rc) || !Number.isFinite(score) || score <= 0) continue;
    const chart = state.songByJacket && state.songByJacket.get(songId + '|' + rc);
    if (!chart) { unmatched++; if (missing.length < 8) missing.push(songId + '(' + rc + ')'); continue; }
    matched++;
    /* 同一个谱面可能多行（历史成绩），保留最高分 */
    const prev = scores.get(chart.key);
    if (prev == null || score > prev) scores.set(chart.key, score);
    /* 顺手记下判定明细，详情弹窗能用到 */
    if (iPure >= 0 && chart.detail == null) {
      chart.detail = {
        pure: Number(row[iPure]) || 0, far: Number(row[iFar]) || 0,
        lost: Number(row[iLost]) || 0,
        time: iTime >= 0 ? Number(row[iTime]) : null,
        clear: iClear >= 0 ? Number(row[iClear]) : null,
        maxPure: iMaxPure >= 0 ? Number(row[iMaxPure]) : null,
      };
    }
  }
  return {
    scores, matched, unmatched, unmatchedTitles: missing, source: fileName,
    note: unmatched ? `${unmatched} 条未匹配（可能是新曲/未收录谱面）` : '',
    slot: 'yurisaki',
  };
}

function parseJsonScores(data, fileName) {
  const list = Array.isArray(data) ? data : (data.scores || data.records || data.clears || []);
  const scores = new Map(); let matched = 0, unmatched = 0;
  for (const item of list) {
    const idx = item.idx != null ? Number(item.idx) : (item.songIdx != null ? Number(item.songIdx) : NaN);
    const rc = item.rc != null ? Number(item.rc) : (item.ratingClass != null ? Number(item.ratingClass) : NaN);
    const score = item.score != null ? Number(item.score) : NaN;
    if (!Number.isFinite(score) || score === 0) continue;
    let chart = null;
    if (Number.isFinite(idx) && Number.isFinite(rc)) chart = state.songByKey.get(chartKey(idx, rc));
    if (!chart && item.title && Number.isFinite(rc)) {
      const song = state.songsByTitle.get(String(item.title).trim());
      if (song) chart = state.songByKey.get(chartKey(song.idx, rc)) || null;
    }
    if (!chart) { unmatched++; continue; }
    matched++;
    scores.set(chart.key, score === -1 ? -1 : score);
  }
  const extra = {};
  if (!Array.isArray(data) && data) {
    if (data.player) Object.assign(extra, data.player);
    if (data.ptt != null) extra.ptt = Number(data.ptt);
    if (data.name) extra.name = String(data.name);
  }
  return { scores, matched, unmatched, unmatchedTitles: [], source: fileName, extra };
}

/* ---------------- 计算玩家数据 ---------------- */
/* Best 50 —— 与查分表 U11 完全一致的算法：
     Best50 = (前 50 名之和 + 前 10 名之和) / 60
   （前 10 的权重翻倍，等价于 60 个成绩求和）

   性能：1896 张谱面里绝大多数没成绩，没必要全算。
   按定数从高到低扫描，只有 score > 0 的谱面才计算 ptt；
   当 定数 + 2.2 < 当前第 50 名的 ptt 时，后面的谱面即使全 PM 也挤不进前 50，
   直接剪掉（state.lastB50Stats 里记录了扫描了多少行、省掉多少张）。 */
function computePlayer(scores, extra) {
  const list = state.chartsByConst && state.chartsByConst.length ? state.chartsByConst : state.chartIndex;
  const PRUNE = 2.2;                       // 单曲 ptt 上限 = 定数 + 2.2
  const kept = [];                         // 已进入前 50 的条目（ptt 降序）
  let scanned = 0, withScore = 0, pruned = 0;
  let threshold = 0;                       // 第 50 名的 ptt，未填满前为 0
  let filled = false;

  for (const c of list) {
    scanned++;
    if (filled && c.constant + PRUNE < threshold) {
      /* 后面的定数只会更低，全部剪掉 */
      pruned = list.length - scanned + 1;
      break;
    }
    const raw = scores.get(c.key);
    if (!raw) continue;
    withScore++;
    const ptt = scoreToPtt(c.constant, raw, c.notes);
    if (ptt <= 0) continue;
    if (filled && ptt <= threshold) continue;   // 进不了前 50
    /* 插入到降序位置 */
    let lo = 0, hi = kept.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (kept[mid].ptt >= ptt) lo = mid + 1; else hi = mid; }
    kept.splice(lo, 0, { chart: c, score: raw, ptt });
    if (kept.length > 50) kept.length = 50;
    if (kept.length === 50) { filled = true; threshold = kept[49].ptt; }
  }

  const best50 = kept;
  const sum50 = best50.reduce((a, x) => a + x.ptt, 0);
  const sum10 = best50.slice(0, 10).reduce((a, x) => a + x.ptt, 0);
  const total = best50.length ? (sum50 + sum10) / 60 : 0;

  /* 全量成绩（给等级分布 / 推荐 / 总览用），按 ptt 降序 */
  const played = [];
  let pm = 0, pmMax = 0, accSum = 0, accN = 0, lossSum = 0, lossN = 0;
  for (const c of list) {
    const raw = scores.get(c.key);
    if (!raw) continue;
    const n = normScore(raw, c.notes);
    if (n >= PM_SCORE) pm++;                     // 分数 > 1e7 即 PM（含 MAX）
    if (state.maxKeys && state.maxKeys.has(c.key)) pmMax++;   // 服务器 belowMax === 0
    const acc = accOf(raw, c.notes);
    if (acc > 0) { accSum += acc; accN++; }
    const loss = lossOf(c.constant, raw, c.notes, c.rc, null, c.srvNotes);
    if (loss != null) { lossSum += loss; lossN++; }
    played.push({
      chart: c, score: raw, norm: n, ptt: scoreToPtt(c.constant, raw, c.notes),
      pure: scoreToPure(raw, c.notes), acc, loss,
    });
  }
  played.sort((a, b) => b.ptt - a.ptt || b.norm - a.norm);

  state.lastB50Stats = {
    total: list.length, scanned, withScore, pruned, kept: best50.length,
    threshold: filled ? threshold : null,
    cutoffConst: filled ? threshold - PRUNE : null,
  };

  return {
    played, best50, best30: best50.slice(0, 30), best10: best50.slice(30, 50),
    total, sum50, sum10, r50: best50.length ? sum50 / 60 : 0,
    pm, pmMax, avgAcc: accN ? accSum / accN : 0, avgLoss: lossN ? lossSum / lossN : 0,
    bonus: (extra && Number.isFinite(extra.pttBonus)) ? extra.pttBonus : 0,
    name: (extra && extra.name) || state.player.name || 'player',
  };
}

/* ---------------- 渲染：难度徽章 ---------------- */
function diffBadge(rc, numberText, scale = 1) {
  const ui = diffUi(rc);
  const height = Math.round(ui.h * scale);
  const width = Math.round(ui.w * scale);
  const style = [
    `width:${width}px`, `height:${height}px`,
    `background-image:url('${CFG.assetBase}img/layouts/${ui.file}.png')`,
  ].join(';');
  const fs = (ui.fontSize * scale).toFixed(1);
  const left = (ui.numX * scale).toFixed(1);
  const top = (ui.numY * scale).toFixed(1);
  const w = (ui.numW * scale).toFixed(1);
  const h = (ui.numH * scale).toFixed(1);
  const dy = ((ui.numDy || 0) * scale).toFixed(1);
  return `<div class="diff-badge rc${rc}" style="${style}"><span style="position:absolute;left:${left}px;top:${top}px;width:${w}px;height:${h}px;display:flex;align-items:center;justify-content:center;line-height:1;font-size:${fs}px;transform:translateY(${dy}px)">${esc(numberText)}</span></div>`;
}

/* ---------------- 服务器物量异常 ----------------
   服务器返回的 below_max 是「距 MAX 的扣分」，正常应满足
       score + below_max == 10,000,000 + 物量
   但当服务器侧物量比谱面真实物量多时，这个等式左边会偏大，多出来的量即「物量异常 +N」。
   例如 Arcana Eden PST：物量 1097，score 10,001,094，below_max 4
       → 4 + 10,001,094 = 10,001,098 = 1e7 + 1098，服务器按 1098 物量记，异常 +1。
   @returns {number} 异常量（0 表示正常）
   数据来源：载入官方数据时存在 state.belowMax[chart.key]。 */
function notesAnomaly(chart, score) {
  /* 优先用扫描得到的确切值（songs.json 的 srvExtra，由 tools/scan_srv_notes.py 写入）：
     这是全 MAX 玩家 below_max 的取值，与玩家自己的扣分无关，是真正的服务器额外物量。 */
  if (chart && chart.srvExtra > 0) return chart.srvExtra;
  const bm = state.belowMax && state.belowMax.get(chart.key);
  if (bm == null) return 0;
  const raw = score != null ? score : scoreOf(chart);
  if (!raw || chart.notes == null) return 0;
  /* MAX 记作 -1 时用 1e7+物量 还原真实分数 */
  const s = raw === -1 ? maxScoreOf(chart.notes) : raw;
  /* 服务器对部分记录返回的 belowMax 取值是 2e7 - score（多算了一个 1e7），
     不是「距 MAX 的扣分」，也与物量无关，不能当物量异常。
     识别方式：belowMax 超出 1e7，且扣掉 1e7 后恰好等于 1e7 - score。 */
  if (bm >= 10000000 && bm - 10000000 === 10000000 - s) return 0;
  /* 扣分 = 额外物量 + 玩家自己没打满的部分，所以只有「全 MAX 记录」才能直接当额外物量 */
  if (s !== maxScoreOf(chart.notes)) return 0;
  return bm > 0 ? bm : 0;
}

/* ---------------- 渲染：谱面卡 ---------------- */
function cardHTML(chart, opt) {
  opt = opt || {};
  const s = chart.song;
  const score = opt.score != null ? opt.score : scoreOf(chart);
  const played = score !== 0;
  const ptt = played ? scoreToPtt(chart.constant, score, chart.notes) : 0;
  const perfect = played && isPmScore(score, chart.notes);
  const gradeName = played ? gradeOf(score) : '';
  const scale = opt.compact ? 0.42 : 0.5;

  const scoreHTML = played
    ? `<div class="cc-score ${perfect ? 'best' : ''}">${fmtScore(normScore(score, chart.notes))}</div>`
    : `<div class="cc-score dim">未游玩</div>`;

  const rightHTML = opt.showPtt && played
    ? `<div class="cc-ptt"><small>PTT</small>${ptt.toFixed(2)}</div>`
    : '';
  let gainHTML = '';
  if (opt.gain != null) {
    const label = opt.gainLabel || '';
    gainHTML = `<div class="cc-ptt gain">${label ? `<small>${esc(label)}</small>` : ''}${opt.gain >= 0 ? '+' : ''}${opt.gain.toFixed(2)}</div>`;
  }
  const gradeHTML = played ? `<div class="cc-grade ${perfect ? 'big' : ''}">${gradeName}</div>` : '';
  /* 服务器物量 bug（存在多年的老问题）：belowMax + score 超过 1e7 + 库内物量时，
     说明服务器那侧记的物量比谱面真实物量多，多出来的就是「物量异常 +N」。 */
  const anomaly = played ? notesAnomaly(chart, score) : null;
  const anomalyHTML = anomaly > 0
    ? `<div class="cc-anomaly" title="服务器物量异常：服务器比谱面实际物量多 ${anomaly}，导致分数超过正常上限">物量异常+${anomaly}</div>`
    : '';

  const rank = opt.rank ? `<div class="cc-rank ${opt.rank <= 10 ? 'gold' : ''}">#${opt.rank}</div>` : '';
  const bar = played ? `<div class="cc-bar"><i style="width:${((normScore(score, chart.notes) / maxScoreOf(chart.notes)) * 100).toFixed(2)}%"></i></div>` : '';

  const dispTitle = chartDisplayTitle(chart);
  return `<article class="chart-card" data-key="${chart.key}" tabindex="0" role="button" aria-label="${esc(dispTitle)}">
    <div class="cc-jacket" style="background-image:url('${jacketUrl(s, chart.rc)}')">${rank}</div>
    <div class="cc-body">
      <div class="cc-top">
        <div style="min-width:0;flex:1">
          <div class="cc-title" title="${esc(dispTitle)}">${esc(dispTitle)}</div>
          <div class="cc-meta">${esc(s.pack || '')}</div>
        </div>
        ${diffBadge(chart.rc, chart.levelLabel, scale)}
      </div>
      <div class="cc-score-row">
        ${scoreHTML}
        <div class="cc-side">${rightHTML}${gainHTML}${gradeHTML}</div>
      </div>
      <div class="cc-meta" style="margin-top:6px">定数 ${chart.constant.toFixed(1)} · 物量 ${chart.notes}${opt.extra ? ' · ' + esc(opt.extra) : ''}${opt.target !== undefined ? ` · 目标 <b class="cc-target">${esc(fmtScore(opt.target))}</b>` : ''}${anomalyHTML}</div>
      ${bar}
    </div>
  </article>`;
}

function gradeOf(rawScore) {
  const score = normScore(rawScore);
  if (isPmScore(rawScore)) return 'PURE MEMORY';
  if (score >= 9900000) return 'EX+';
  if (score >= 9800000) return 'EX';
  if (score >= 9500000) return 'AA';
  if (score >= 9200000) return 'A';
  if (score >= 8900000) return 'B';
  if (score >= 8600000) return 'C';
  return 'D';
}

/* ---------------- 视图：Best 50 ---------------- */
function renderB50() {
  const el = $('#b50-grid');
  const p = state.player;
  if (!p.played.length) {
    el.innerHTML = emptyHTML('还没有成绩数据', '点击右上角「读取数据」，载入万能查分表或存档文件；也可以先点「示例数据」看看效果。');
    return;
  }
  const st = state.lastB50Stats;
  if (st) {
    const saved = st.total - st.scanned;
    $('#b50-hint').textContent = `Best 50 = (前 50 名之和 + 前 10 名之和) / 60 · 剪枝：按定数降序只扫了 ${st.scanned}/${st.total} 张`
      + `（第 50 名 ${st.threshold != null ? st.threshold.toFixed(2) : '—'}，定数 < ${st.cutoffConst != null ? st.cutoffConst.toFixed(1) : '—'} 的谱面已屏蔽，省 ${saved} 张）`;
  }
  el.innerHTML = p.best50.map((it, i) => cardHTML(it.chart, {
    score: it.score, showPtt: true, rank: i + 1, compact: true,
  })).join('');
}

/* ---------------- 视图：按等级查询 / 按难度查询 ---------------- */

/* 某谱面的排序值。未游玩（0 / 非数字）一律按 0 处理；
   但 -1 是表格约定的「已 MAX」，它代表满分，必须换算成真实分数，
   否则会被当成 0 排到最底部（这正是 MAX 谱面被排到未游玩下面的原因）。 */
function sortValueOf(chart, key) {
  const raw = scoreOf(chart);
  /* 只要有分数就按真实分数算：-1 → MAX，其它原样。没打过才是 0。 */
  const played = raw > 0 || raw === -1;
  switch (key) {
    case 'loss': {
      const v = lossOf(chart.constant, raw, chart.notes, chart.rc, null, chart.srvNotes);
      return v == null ? 0 : v;
    }
    case 'score':
      return played ? normScore(raw, chart.notes) : 0;
    case 'const':
      return chart.constant;
    case 'ptt':
    default:
      return played ? scoreToPtt(chart.constant, raw, chart.notes) : 0;
  }
}

function applySort(list, sort) {
  const sign = sort.dir === 'asc' ? 1 : -1;
  return list.slice().sort((a, b) => {
    const d = (sortValueOf(a, sort.key) - sortValueOf(b, sort.key)) * sign;
    if (Math.abs(d) > 1e-9) return d;
    /* 同值时：定数高在前，再按曲目顺序 */
    return (b.constant - a.constant) || (a.idx - b.idx) || (a.rc - b.rc);
  });
}

/* 给排序按钮绑定点击：点同一项切换升/降序，点别的项换成该项并保持当前方向 */
function bindSortBox(sel, stateKey, onChange) {
  const box = $(sel);
  if (!box) return;
  box.addEventListener('click', (e) => {
    const btn = e.target.closest('.sortbtn');
    if (!btn) return;
    const key = btn.dataset.sort;
    const cur = state[stateKey];
    if (cur.key === key) cur.dir = cur.dir === 'desc' ? 'asc' : 'desc';
    else { cur.key = key; cur.dir = 'desc'; }
    syncSortUI(sel, cur);
    onChange();
  });
  syncSortUI(sel, state[stateKey]);
}

function syncSortUI(sel, sort) {
  const box = $(sel);
  if (!box) return;
  box.querySelectorAll('.sortbtn').forEach((b) => {
    const on = b.dataset.sort === sort.key;
    b.classList.toggle('active', on);
    const d = b.querySelector('.dir');
    if (d) d.className = 'dir ' + (sort.dir === 'asc' ? 'asc' : 'desc');
  });
}

/* 通用：把一组谱面渲染到卡片列表（含搜索 / 未游玩筛选 / 排序 / 概要） */
function renderChartList(opt) {
  const { all, q, onlyUnplayed, sort, cardsEl, summaryEl, noteLead } = opt;
  let charts = all;
  if (q) {
    const needle = q.toLowerCase();
    charts = charts.filter((c) => {
      const t = chartDisplayTitle(c).toLowerCase();
      return t.includes(needle) || (c.song.pack || '').toLowerCase().includes(needle);
    });
  }
  if (onlyUnplayed) charts = charts.filter((c) => scoreOf(c) === 0);
  charts = applySort(charts, sort);

  const playedAll = all.filter((c) => scoreOf(c) !== 0);
  const pmAll = playedAll.filter((c) => isPmScore(scoreOf(c), c.notes));
  const pttSum = playedAll.reduce((a, c) => a + scoreToPtt(c.constant, scoreOf(c), c.notes), 0);
  const scSum = playedAll.reduce((a, c) => a + normScore(scoreOf(c), c.notes), 0);

  summaryEl.innerHTML = [
    ...(opt.summaryHead || []),
    lsItem(all.length, '谱面总数'),
    lsItem(`${playedAll.length} / ${all.length}`, '已游玩 / 总数'),
    lsItem(pmAll.length, 'PM 数量'),
    lsItem(playedAll.length ? (pttSum / playedAll.length).toFixed(2) : '—', '平均 PTT'),
    lsItem(playedAll.length ? fmtScore(Math.round(scSum / playedAll.length)) : '—', '平均分'),
  ].join('');

  const shown = q || onlyUnplayed
    ? `（筛选后显示 ${charts.length} / ${all.length} 张）`
    : `（共 ${all.length} 张，全部列出）`;
  cardsEl.innerHTML = charts.length
    ? `<div class="list-note">${esc(noteLead)} ${esc(shown)}</div>` + charts.map((c) => cardHTML(c, { showPtt: true })).join('')
    : emptyHTML('没有符合条件的谱面', '换个条件，或清空搜索/筛选试试。');
}

function renderLevelChips() {
  const levels = Array.from(new Set(state.chartIndex.map((c) => c.level).filter((l) => Number.isFinite(l)))).sort((a, b) => a - b);
  if (!levels.length) { $('#level-chips').innerHTML = ''; return; }
  if (!levels.includes(state.level)) state.level = levels[levels.length - 1];
  $('#level-chips').innerHTML = levels.map((lv) =>
    `<button class="chip ${lv === state.level ? 'active' : ''}" data-level="${lv}"><span class="chip-num">${levelToLabel(lv)}</span></button>`
  ).join('');
}

function renderLevel() {
  renderLevelChips();
  const lv = state.level;
  const all = state.chartIndex.filter((c) => c.level === lv);
  renderChartList({
    all,
    q: state.levelSearch.trim(),
    onlyUnplayed: state.levelOnlyUnplayed,
    sort: state.levelSort,
    cardsEl: $('#level-cards'),
    summaryEl: $('#level-summary'),
    summaryHead: [lsItem(levelToLabel(lv), '标级')],
    noteLead: `标级 ${levelToLabel(lv)}`,
  });
}

/* 难度筛选项：-1=主要难度(FTR+BYD+ETR)，0..4=单难度 */
const DIFF_FILTERS = [
  { rc: -1, label: '主要难度', sub: 'FTR+BYD+ETR' },
  { rc: 2, label: 'FTR' },
  { rc: 3, label: 'BYD' },
  { rc: 4, label: 'ETR' },
  { rc: 1, label: 'PRS' },
  { rc: 0, label: 'PST' },
];

function renderDiffChips() {
  const box = $('#diff-chips');
  if (!box) return;
  const present = new Set(state.chartIndex.map((c) => c.rc));
  box.innerHTML = DIFF_FILTERS.map((f) => {
    if (f.rc >= 0 && !present.has(f.rc)) return '';
    const on = f.rc === state.diffFilter ? 'active' : '';
    return `<button class="chip ${on}" data-diff="${f.rc}"><span class="chip-num">${esc(f.label)}</span></button>`;
  }).join('');
}

function renderDiff() {
  renderDiffChips();
  const f = state.diffFilter;
  const all = f < 0
    ? state.chartIndex.filter((c) => c.rc === 2 || c.rc === 3 || c.rc === 4)
    : state.chartIndex.filter((c) => c.rc === f);
  const label = f < 0 ? '主要难度（FTR + BYD + ETR）' : (RC_NAME[f] || ('难度 ' + f));
  renderChartList({
    all,
    q: state.diffSearch.trim(),
    onlyUnplayed: state.diffOnlyUnplayed,
    sort: state.diffSort,
    cardsEl: $('#diff-cards'),
    summaryEl: $('#diff-summary'),
    summaryHead: [lsItem(f < 0 ? '主要' : (RC_NAME[f] || f), '难度分类')],
    noteLead: label,
  });
}

function lsItem(v, label) {
  return `<div class="ls-item"><span>${esc(v)}</span><label>${esc(label)}</label></div>`;
}

/* ---------------- 视图：推荐游玩 ---------------- */
function renderReco() {
  const el = $('#reco-cards');
  const hint = $('#reco-hint');
  const p = state.player;
  if (!p.played.length) {
    el.innerHTML = emptyHTML('还没有成绩数据', '先载入成绩，才能计算"还能涨多少 PTT"。');
    hint.textContent = '';
    return;
  }
  const scores = state.scores;
  const total = p.total;
  /* 第 50 名的 ptt（B50 门槛）与被挤掉的位置 */
  const b50 = p.best50;
  const threshold50 = b50.length >= 50 ? b50[49].ptt : 0;
  const threshold10 = b50.length >= 10 ? b50[9].ptt : 0;
  const inB50 = new Set(b50.map((x) => x.chart.key));

  if (state.recoMode === 'ptt') {
    /* 目标：打出能顶替第 50 名的成绩。
       单曲 ptt = 定数 + 2.2 只在理论值(MAX)时成立，实际很难到。
       为了用「能打到的分数」合理顶掉第 50 名，推荐定数取
           阈值 − 2.2 ~ 阈值 − 1.0
       即：定数低到「打满(MAX)刚好够顶」，高到「打 989 就能顶」。
       目标分数跟着定数走：要顶掉阈值需要的实际分数 = 让 ptt 等于阈值。 */
    const TARGET = threshold50;                      // 要顶掉的名次 ptt（第 50 名）
    const LO = TARGET - 2.2;                         // 定数下限：打满刚好够
    const HI = TARGET - 1.0;                         // 定数上限：留足余量
    /* best 50 末位过高时，低定数谱面即使 MAX 也不够顶：
       定数 10.8 的 MAX ptt 正好 13.0，所以门槛 > 13.0 时，
       10.8 及以下的谱面打了也顶不掉第 50 名，直接排除。
       注意这是「额外剔除」，不改 LO/HI 本身，否则下限会高过上限。 */
    const LOW_CUT = 10.8;
    const dropLow = TARGET > 13.0;                   // 是否要剔除低定数谱面

    hint.textContent = `提升 PTT：Best 50 门槛（第 50 名）是 ${TARGET.toFixed(2)}，当前 PTT ${total.toFixed(2)}。`
      + `推荐定数 ${LO.toFixed(1)} ~ ${HI.toFixed(1)}`
      + (dropLow
        ? `，已排除定数 ≤ ${LOW_CUT}（这类谱面即使 MAX 也只有 ${(LOW_CUT + 2.2).toFixed(1)}，顶不掉第 50 名）`
        : '')
      + '，且不含已进 Best 50 的谱面。'
      + '定数偏低的要打满才够，偏高的打出标出的目标分就能顶掉第 50 名。';

    const rows = [];
    for (const c of state.chartIndex) {
      const raw = scoreOf(c);
      if (raw === -1) continue;                      // 已经 MAX，没空间
      if (inB50.has(c.key)) continue;                // 已在 Best 50 里，提升它不算「顶掉末位」
      const cur = raw ? scoreToPtt(c.constant, raw, c.notes) : 0;
      if (cur >= TARGET) continue;                   // 当前已经比第 50 名强
      if (!(c.constant >= LO && c.constant <= HI)) continue;   // 定数不在推荐区间
      if (dropLow && c.constant <= LOW_CUT) continue;          // 太低，MAX 也顶不掉
      /* 双保险：这张谱面就算打满也顶不过门槛，就没有推荐价值 */
      if (maxPttOf(c.constant) <= TARGET) continue;
      const need0 = scoreNeededForPtt(c.constant, TARGET, c.notes);
      if (need0 == null) continue;                   // 打满也顶不掉
      /* 对齐成整百，更接近实际打歌分数 */
      const need = alignScoreForPtt(c.constant, TARGET, c.notes, need0);
      if (need === 1) continue;                      // 随便打都够，不算推荐
      if (raw && normScore(raw, c.notes) >= need) continue;    // 已经够这个分
      rows.push({
        chart: c, raw, cur, target: need,
        potential: TARGET - cur,
      });
    }
    /* 同样都能顶掉第 50 名时，优先定数低（更好打）的 */
    rows.sort((a, b) => (b.potential - a.potential)
      || (a.chart.constant - b.chart.constant)
      || (a.chart.idx - b.chart.idx));
    el.innerHTML = rows.length
      ? rows.slice(0, 30).map((r) => cardHTML(r.chart, {
        showPtt: true, gain: r.potential, gainLabel: 'B50',
        extra: `${r.raw ? `当前 ${fmtScore(r.raw)}` : '未游玩'} · ptt ${TARGET.toFixed(2)}`,
        target: r.target,
      })).join('')
      : emptyHTML('没有合适的推荐谱面',
        `门槛 ${TARGET.toFixed(2)} 对应定数 ${LO.toFixed(1)} ~ ${HI.toFixed(1)}，`
        + '这个区间里你已经都打到目标分了。');
  } else {
    hint.textContent = '压低失分：用查分表 N 列公式（失分数 = 定数加权后的小P/大P失分之和）。'
      + '未游玩的谱面按 H=0、准度 0 计入（满额失分），MAX 失分为 0。仅 FTR/BYD/ETR 统计，PST/PRS 不展示。';
    const lossRows = [];
    for (const c of state.chartIndex) {
      const raw = scoreOf(c);
      if (raw === -1 || raw >= maxScoreOf(c.notes)) continue;   /* MAX：没有失分 */
      const loss = lossOf(c.constant, raw, c.notes, c.rc, null, c.srvNotes);
      if (loss == null || loss <= 0.0001) continue;
      const pttGain = maxPttOf(c.constant) - (raw ? scoreToPtt(c.constant, raw, c.notes) : 0);
      lossRows.push({ chart: c, raw, loss, pttGain });
    }
    lossRows.sort((a, b) => b.loss - a.loss || b.chart.constant - a.chart.constant);
    el.innerHTML = lossRows.slice(0, 30).map((r) => cardHTML(r.chart, {
      showPtt: true, gain: r.pttGain, gainLabel: 'PTT',
      extra: `${r.raw ? '' : '未游玩 · '}失分 ${r.loss.toFixed(1)} · 评价分 ${ratingPointOf(r.chart.constant, r.loss).toFixed(1)}`,
    })).join('');
  }
}

/* 背景：始终用世界图轮换（游戏原图），不每帧重绘 */
function syncBackground() { /* 背景轮换由 startBgRotation 统一负责 */ }

/* ---------------- 视图：账号总览 ---------------- */
function renderStats() {
  const p = state.player;

  /* PTT 构成（Best 50 = 前 50 名 + 前 10 名，再 / 60） */
  const b10Avg = p.best50.slice(0, 10).reduce((a, x) => a + x.ptt, 0) / 10;
  const restAvg = p.best50.slice(10).length
    ? p.best50.slice(10).reduce((a, x) => a + x.ptt, 0) / p.best50.slice(10).length : 0;
  const maxPossible = Math.max(1, p.best50.length ? p.best50[0].chart.constant + 2.2 : 12, p.total);
  $('#ptt-diagram').innerHTML = `
    <div class="pd-row">
      <div class="pd-arc" style="--v:${Math.min(1, p.total / maxPossible).toFixed(3)}"><div class="inner">${p.total.toFixed(2)}</div></div>
      <div class="pd-info">
        <b>Best 50 = (Σ前50 + Σ前10) / 60</b><br>
        前 10 平均 <b>${p.best50.length ? b10Avg.toFixed(2) : '—'}</b> · 11~50 平均 <b>${p.best50.length > 10 ? restAvg.toFixed(2) : '—'}</b><br>
        Σ 前50 <b>${p.sum50.toFixed(2)}</b> · Σ 前10 <b>${p.sum10.toFixed(2)}</b>
      </div>
    </div>
    <div class="pd-row">
      <div class="pd-arc blue" style="--v:${(p.best50.length / 50).toFixed(3)}"><div class="inner">${p.best50.length}/50</div></div>
      <div class="pd-info">Best 50 收录进度：还需 <b>${Math.max(0, 50 - p.best50.length)}</b> 张谱面填满<br>
        PM <b>${p.pm}</b> · 平均准度 <b>${(p.avgAcc * 100).toFixed(2)}%</b></div>
    </div>`;

  /* 等级分布 */
  const byLevel = new Map();
  for (const c of state.chartIndex) {
    const lv = c.level; if (!Number.isFinite(lv)) continue;
    if (!byLevel.has(lv)) byLevel.set(lv, { total: 0, played: 0, pm: 0 });
    const b = byLevel.get(lv); b.total++;
    const s = scoreOf(c);
    if (s !== 0) b.played++;
    if (isPmScore(s, c.notes)) b.pm++;
  }
  const lvRows = Array.from(byLevel.entries()).sort((a, b) => b[0] - a[0]).slice(0, 16);
  const maxTotal = Math.max(1, ...lvRows.map((r) => r[1].total));
  $('#lv-bars').innerHTML = lvRows.map(([lv, b]) =>
    `<div class="bar-row"><span class="bl">${levelToLabel(lv)}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${(b.played / maxTotal * 100).toFixed(1)}%"></div></div>
      <span class="bv">${b.played}/${b.total}</span></div>`).join('');

  /* 评级分布 */
  const grades = ['PURE MEMORY', 'EX+', 'EX', 'AA', 'A', 'B', 'C', 'D'];
  const gCount = new Map(grades.map((g) => [g, 0]));
  for (const it of p.played) gCount.set(gradeOf(it.score), (gCount.get(gradeOf(it.score)) || 0) + 1);
  const maxG = Math.max(1, ...grades.map((g) => gCount.get(g)));
  $('#grade-bars').innerHTML = grades.map((g) =>
    `<div class="bar-row"><span class="bl">${g}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${(gCount.get(g) / maxG * 100).toFixed(1)}%"></div></div>
      <span class="bv">${gCount.get(g)}</span></div>`).join('');

  /* 各难度统计 */
  const rows = [];
  for (const rc of [0, 1, 2, 3, 4]) {
    const all = state.chartIndex.filter((c) => c.rc === rc);
    if (!all.length) continue;
    const played = all.filter((c) => scoreOf(c) !== 0);
    const pm = all.filter((c) => isPmScore(scoreOf(c), c.notes));
    const avg = played.length ? played.reduce((a, c) => a + normScore(scoreOf(c), c.notes), 0) / played.length : 0;
    const avgPtt = played.length ? played.reduce((a, c) => a + scoreToPtt(c.constant, scoreOf(c), c.notes), 0) / played.length : 0;
    const avgAcc = played.length ? played.reduce((a, c) => a + accOf(scoreOf(c), c.notes), 0) / played.length : 0;
    rows.push(`<tr><td>${RC_NAME[rc]}</td><td>${played.length}/${all.length}</td><td>${pm.length}</td><td>${played.length ? fmtScore(Math.round(avg)) : '—'}</td><td>${played.length ? (avgAcc * 100).toFixed(2) + '%' : '—'}</td><td>${played.length ? avgPtt.toFixed(2) : '—'}</td></tr>`);
  }
  $('#diff-table').innerHTML = `<thead><tr><th>难度</th><th>游玩</th><th>PM</th><th>平均分</th><th>平均准度</th><th>平均 PTT</th></tr></thead><tbody>${rows.join('')}</tbody>`;

  /* 达标进度（按等级） */
  const prog = lvRows.slice(0, 10).map(([lv, b]) => {
    const pct = b.total ? (b.played / b.total * 100) : 0;
    return `<div class="pg-row"><span class="pl">${levelToLabel(lv)}</span>
      <div class="pg-track"><div class="pg-fill" style="width:${pct.toFixed(1)}%"></div></div>
      <span class="pv">${b.played}/${b.total} · PM ${b.pm}</span></div>`;
  });
  $('#progress-list').innerHTML = prog.join('');
  renderAnomalyTable();
}

/* 账号总览里的「服务器物量异常」清单：
   列出全库所有 srvExtra > 0 的谱面（数据来自 songs.json，与是否游玩无关），
   并标出当前玩家是否打过、是否有该谱面的成绩。 */
function renderAnomalyTable() {
  const tbl = $('#anomaly-table');
  if (!tbl) return;
  const list = [];
  for (const chart of state.chartIndex || []) {
    if (!(chart.srvExtra > 0)) continue;
    const score = scoreOf(chart);
    list.push({ chart, score, played: score !== 0 });
  }
  list.sort((a, b) => b.chart.srvExtra - a.chart.srvExtra);

  const cnt = $('#anomaly-count');
  if (cnt) {
    const mine = list.filter((x) => x.played).length;
    cnt.textContent = `（全库 ${list.length} 张，你打过 ${mine} 张）`;
  }
  if (!list.length) {
    tbl.innerHTML = '<tbody><tr><td class="dim">没有发现物量异常</td></tr></tbody>';
    return;
  }
  const rows = list.map(({ chart, score, played }) => {
    const extra = chart.srvExtra;
    const srv = chart.srvNotes || chart.notes + extra;
    const loss = played ? lossOf(chart.constant, score, chart.notes, chart.rc, null, chart.srvNotes) : null;
    /* PST/PRS 没有这套失分公式（lossOf 返回 null），显示 — */
    const lossHTML = !played ? '<span class="dim">未游玩</span>'
      : (loss == null ? '<span class="dim">—</span>' : loss.toFixed(2));
    return `<tr class="${played ? 'hit' : ''}">
      <td class="an-title" title="${esc(chart.song.title)}">${esc(chart.song.title)}</td>
      <td>${diffBadge(chart.rc, chart.levelLabel, 0.38)}</td>
      <td class="mono">${chart.notes}</td>
      <td class="mono an-extra">+${extra}</td>
      <td class="mono">${srv}</td>
      <td class="mono">${lossHTML}</td>
    </tr>`;
  });
  tbl.innerHTML = `<thead><tr><th>曲目</th><th>难度</th><th>谱面物量</th><th>额外</th><th>服务器物量</th><th>你的失分</th></tr></thead><tbody>${rows.join('')}</tbody>`;
}

/* ---------------- 顶部概览 ---------------- */
function renderPlayerBar() {
  const p = state.player;
  $('#pb-name').textContent = p.name || '未载入数据';
  /* 当前数据属于哪个账号（国际服 / 国服 / 查分表 …），避免两个号看串 */
  const tag = $('#pb-slot');
  if (tag) {
    if (activeSlot && state.player.played && state.player.played.length) {
      tag.textContent = slotLabel(activeSlot);
      tag.className = 'pb-slot show';
    } else {
      tag.textContent = '';
      tag.className = 'pb-slot';
    }
  }
  $('#pb-avatar').textContent = (p.name || '?').slice(0, 1).toUpperCase();
  $('#pb-ptt').textContent = p.total ? p.total.toFixed(2) : '0.00';
  $('#pb-ptt-bonus').textContent = p.bonus ? `+${p.bonus.toFixed(2)}` : '';
  $('#pb-count').textContent = p.played.length;
  /* PM = 分数 > 1e7（全 PURE，仍可能 FAR 以外的扣分）；MAX = 服务器 belowMax === 0（真正零扣分）。
     两者不能混用：之前把 score > 1e7 当成 MAX，虚报了 1316 张。 */
  $('#pb-pm').textContent = p.pm;
  if ($('#pb-max')) $('#pb-max').textContent = p.pmMax != null ? p.pmMax : '—';
  $('#pb-avg').textContent = p.avgAcc ? (p.avgAcc * 100).toFixed(2) + '%' : '—';
}

function emptyHTML(title, sub) {
  return `<div class="empty" style="grid-column:1/-1"><b>${esc(title)}</b><br>${esc(sub)}</div>`;
}

/* ---------------- 谱面详情弹窗 ----------------
   把查分表每一列（ptt / 准度 / 评价分 / 余量 / 失分数）的算式逐项摊开，
   公式完全照搬表格的 I/K/L/M/N 列。 */
function detailHTML(chart, rank) {
  const raw = scoreOf(chart);
  const n = chart.notes, g = chart.constant;
  const pm = raw === -1;
  const played = raw !== 0;
  const norm = normScore(raw, n);
  /* PM 用真实分数（1e7 + 物量）参与公式，准度/失分才正确 */
  const ptt = played ? scoreToPtt(g, raw, n) : 0;
  const pure = played ? scoreToPure(raw, n) : 0;
  const acc = played ? accOf(raw, n) : 0;
  const loss = played ? lossOf(g, raw, n, chart.rc, null, chart.srvNotes) : null;
  /* 距离满分只用正常物量：异常物量只影响失分，对正常游玩的玩家没有任何影响 */
  const slack = played ? slackOf(raw, n) : n + PM_SCORE;
  const rp = loss != null ? ratingPointOf(g, loss) : null;
  const grade = played ? gradeOf(raw) : '';
  const inB50 = state.player.best50.findIndex((x) => x.chart.key === chart.key);

  /* 该谱面 ptt 上限：定数 + 2.2 */
  const pttMax = chart.constant > 0 ? maxPttOf(chart.constant) : null;
  /* 距离满准度还差几个判定（满准度 = 物量） */
  const pureGap = played ? n - pure : null;

  const row = (k, v, note) => `<div class="dt-row"><span class="dt-k">${k}</span>`
    + `<span class="dt-v">${v}${note ? `<i>${note}</i>` : ''}</span></div>`;

  const rankLine = rank != null ? `第 ${rank} 名`
    : (inB50 >= 0 ? `Best 50 第 ${inB50 + 1} 名` : (played ? '未进 Best 50' : '未游玩'));

  return `
    <button class="dt-close" id="dt-close" aria-label="关闭">✕</button>
    <div class="dt-head">
      <div class="dt-jacket" style="background-image:url('${jacketUrl(chart.song, chart.rc)}')"></div>
      <div class="dt-title-box">
        <div class="dt-title">${esc(chartDisplayTitle(chart))}</div>
        <div class="dt-sub">${esc(chart.song.pack || '')} · ${RC_NAME[chart.rc]} · 定数 ${g.toFixed(1)}</div>
        <div class="dt-badges">
          ${diffBadge(chart.rc, chart.levelLabel, 0.46)}
          <span class="dt-pill">${rankLine}</span>
          ${played ? `<span class="dt-pill grade">${grade}</span>` : ''}
        </div>
      </div>
    </div>
    <div class="dt-grid">
      ${row('物量', String(n) + (played && notesAnomaly(chart, raw) > 0 ? ` <span class="cc-anomaly">物量异常+${notesAnomaly(chart, raw)}</span>` : ''))}
      ${row('分数', played ? (pm ? `<span style="color:var(--ink-faint)">${fmtScore(norm)}（PM）</span>` : fmtScore(norm)) : '—')}
      ${row('ptt', played ? ptt.toFixed(2) : '—', pttMax != null ? `/ ${pttMax.toFixed(2)}` : '')}
      ${row('准度', played ? `${pure} / ${n}` : '—', played ? `${pureGap > 0 ? `-${pureGap} · ` : ''}${(acc * 100).toFixed(2)}%` : '')}
      ${row('失分数', loss == null ? (chart.rc < 2 ? '不统计（PST/PRS）' : '—') : loss.toFixed(2))}
      ${row('评价分', rp == null ? '—' : rp.toFixed(2))}
      ${row('距离满分', played ? slack.toFixed(0) : '—')}
    </div>`;
}

let detailKey = null;
function openDetail(chart, rank) {
  const m = $('#detail-modal');
  if (!m) return;
  detailKey = chart.key;
  $('#detail-card').innerHTML = detailHTML(chart, rank);
  m.classList.add('show');
  const close = $('#dt-close');
  if (close) close.addEventListener('click', closeDetail);
}
function closeDetail() {
  const m = $('#detail-modal');
  if (m) m.classList.remove('show');
  detailKey = null;
}

/* ---------------- 背景轮换 ----------------
   打包精简版不带 assets/img/world 的游戏原图（24.9MB），
   所以先探测一张是否可用；不可用就只保留 CSS 渐变底色，不影响任何功能。 */
let bgTimer = null;
let bgAvailable = null;

function probeBg() {
  if (bgAvailable !== null) return Promise.resolve(bgAvailable);
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => { bgAvailable = true; resolve(true); };
    img.onerror = () => { bgAvailable = false; resolve(false); };
    img.src = bgUrl(CFG.bgPool[0]);
    /* 3 秒还没结果就当没有，别卡住首屏 */
    setTimeout(() => { if (bgAvailable === null) { bgAvailable = false; resolve(false); } }, 3000);
  });
}

function startBgRotation() {
  const pool = CFG.bgPool;
  const bg = $('#bg');
  let i = 0;
  probeBg().then((ok) => {
    if (!ok) {
      /* 没有背景图：用渐变兜底，保持配色一致 */
      if (bg) bg.style.background = 'radial-gradient(120% 90% at 50% 0%, #2b2340 0%, #16131f 55%, #0c0a12 100%)';
      return;
    }
    const apply = () => {
      const name = pool[i % pool.length]; i++;
      if (bg) bg.style.backgroundImage = `url('${bgUrl(name)}')`;
      bgTimer = setTimeout(apply, 16000);
    };
    apply();
  });
}

/* ---------------- 背景粒子（性能优先） ----------------
   之前每帧给 70 个粒子各建一个径向渐变，等于每帧几十次 createRadialGradient + 抗锯齿大圆填充，
   在 2x DPR 下是最重的开销。现在改成：预渲染两张发光贴图（粉/蓝），之后只做 drawImage。 */
let fxRunning = true;
let frames = 0, fpsStart = 0, fps = 0;
function startParticles() {
  const cv = $('#fx');
  if (!cv) return;
  const ctx = cv.getContext('2d', { alpha: true });
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  let w = 0, h = 0;
  let parts = [];
  let spritePink = null, spriteBlue = null;

  function makeSprite(rgb) {
    const size = 64;
    const c = document.createElement('canvas');
    c.width = c.height = size;
    const g = c.getContext('2d');
    const grad = g.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    grad.addColorStop(0, `rgba(${rgb},0.95)`);
    grad.addColorStop(0.35, `rgba(${rgb},0.45)`);
    grad.addColorStop(1, `rgba(${rgb},0)`);
    g.fillStyle = grad;
    g.fillRect(0, 0, size, size);
    return c;
  }

  function resize() {
    const iw = window.innerWidth, ih = window.innerHeight;
    /* 粒子层不需要和 UI 一样清晰，DPR 上限压到 1.5，像素量直接减半 */
    const scale = Math.min(1.5, dpr);
    w = cv.width = Math.floor(iw * scale);
    h = cv.height = Math.floor(ih * scale);
    cv.style.width = iw + 'px';
    cv.style.height = ih + 'px';
    /* 粒子数按面积给，最多 48 个 */
    const count = Math.min(48, Math.round(iw * ih / 42000));
    parts = new Array(count).fill(0).map(() => ({
      x: Math.random() * w, y: Math.random() * h,
      s: (Math.random() * 26 + 14) * scale,        // 贴图绘制尺寸（已含发光）
      vy: (Math.random() * 0.35 + 0.08) * scale,
      vx: (Math.random() - 0.5) * 0.18 * scale,
      a: Math.random() * 0.45 + 0.15,
      sp: Math.random() > 0.5 ? spritePink : spriteBlue,
    }));
  }

  spritePink = makeSprite('255, 190, 225');
  spriteBlue = makeSprite('180, 215, 255');

  let last = performance.now();
  function frame(now) {
    if (!fxRunning) return;
    const dt = Math.min(3, (now - last) / 16.7);
    last = now;
    frames++;
    if (now - fpsStart > 1000) { fps = Math.round(frames * 1000 / (now - fpsStart)); frames = 0; fpsStart = now; }
    ctx.globalAlpha = 1;
    ctx.clearRect(0, 0, w, h);
    for (let i = 0; i < parts.length; i++) {
      const p = parts[i];
      p.x += p.vx * dt; p.y += p.vy * dt;
      if (p.y - p.s > h) { p.y = -p.s; p.x = Math.random() * w; }
      if (p.x < -p.s) p.x = w + p.s; else if (p.x > w + p.s) p.x = -p.s;
      ctx.globalAlpha = p.a;
      ctx.drawImage(p.sp, p.x - p.s / 2, p.y - p.s / 2, p.s, p.s);
    }
    ctx.globalAlpha = 1;
    requestAnimationFrame(frame);
  }
  resize();
  /* 页面隐藏时停掉，回来再继续 */
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { fxRunning = false; }
    else if (!fxRunning) { fxRunning = true; last = performance.now(); requestAnimationFrame(frame); }
  });
  window.addEventListener('resize', (() => {
    let t = 0;
    return () => { clearTimeout(t); t = setTimeout(resize, 200); };
  })());
  fpsStart = performance.now();
  requestAnimationFrame(frame);
}
function getFps() { return fps; }

/* ---------------- 交互 ---------------- */
function switchView(name) {
  state.view = name;
  $$('.tab').forEach((t) => t.classList.toggle('active', t.dataset.view === name));
  $$('.view').forEach((v) => v.classList.toggle('active', v.id === 'view-' + name));
  if (name === 'b50') renderB50();
  if (name === 'level') renderLevel();
  if (name === 'diff') renderDiff();
  if (name === 'reco') renderReco();
  if (name === 'stats') renderStats();
  syncBackground();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function applyData(result, extra) {
  /* 换数据来源 = 退出示例模式（示例模式下禁止下载；示例本身由 loadDemo 再打开） */
  setDemoMode(false);
  /* 记住这份数据属于哪个槽，顶部才好显示「国际服 / 国服 / yurisaki」。
     示例数据不属于任何账号，slotOf 返回 null，标签就隐藏。 */
  activeSlot = slotOf(result);
  state.scores = result.scores;
  state.player = computePlayer(result.scores, extra || result.extra || null);
  state.player.name = (result.extra && result.extra.name) || state.player.name || 'player';
  refreshLevels();
  renderPlayerBar();
  renderLevelChips();
  switchView(state.view);
  const msg = `已载入 ${result.source}：命中 ${result.matched} 个谱面成绩` + (result.unmatched ? `，${result.unmatched} 行未匹配` : '');
  toast(msg);
  saveUserData(result, extra);
}

/* ---------------- 用户数据缓存（多账号槽） ----------------
   国服玩家多数也有国际服账号，两个号的数据必须各存各的、切来切去不互相覆盖。
   所以按「槽位」存：官方数据用服务器名做槽（global / cn），
   查分表 / 存档用各自的固定槽。每个槽独立保存，互不影响。
   示例数据（demo）不存：它是程序生成、随时可重建的。 */
const CACHE_PREFIX = 'arcaea.scoreSlot.v1:';
const CACHE_LEGACY = 'arcaea.scoreCache.v1';   /* 旧版单一缓存，启动时迁移 */
const CACHE_MAX_AGE = 60 * 24 * 3600 * 1000;   /* 60 天内的缓存仍然自动恢复 */

/* 当前数据属于哪个槽：官方数据 = 服务器名，其他为固定槽 */
let activeSlot = null;

function slotOf(result) {
  if (!result) return 'misc';
  if (result.demo) return null;          /* 示例数据不属于任何账号 */
  if (result.server && SERVERS[result.server]) return 'official:' + result.server;
  if (result.slot) return result.slot;
  return 'misc';
}

function slotLabel(slot) {
  if (slot.startsWith('official:')) {
    const k = slot.slice('official:'.length);
    return (SERVERS[k] && SERVERS[k].label) || k;
  }
  if (slot === 'table') return '查分表';
  if (slot === 'st3') return 'st3 存档';
  if (slot === 'yurisaki') return 'yurisaki';
  if (slot === 'demo') return '示例';
  return '其他';
}

function saveUserData(result, extra) {
  try {
    if (!result || !result.scores) return;
    /* 示例数据是程序生成的，不占缓存 */
    if (result.noCache) return;
    const slot = slotOf(result);
    activeSlot = slot;
    const name = (result.extra && result.extra.name) || (extra && extra.name) || '';
    /* Map -> 数组；MAX 记作 -1，直接原样保存 */
    const rows = [];
    for (const [key, score] of result.scores) {
      if (!Number.isFinite(score)) continue;
      rows.push([key, score]);
    }
    const payload = {
      v: 2,
      slot,
      savedAt: Date.now(),
      name,
      source: result.source || '',
      matched: result.matched || rows.length,
      unmatched: result.unmatched || 0,
      rows,
    };
    const json = JSON.stringify(payload);
    /* 太大就别塞了（localStorage 一般 5MB），避免把站点配额撑爆 */
    if (json.length > 3.5 * 1024 * 1024) return;
    localStorage.setItem(CACHE_PREFIX + slot, json);
  } catch (e) {
    /* 隐私模式/配额满：静默失败，不影响使用 */
  }
}

/* 列出所有已保存的槽（含旧版单一缓存的迁移） */
function listSlots() {
  const out = [];
  try {
    /* 旧版单一缓存：迁移成一个 official:global 槽，避免老用户丢数据 */
    const legacy = localStorage.getItem(CACHE_LEGACY);
    if (legacy) {
      try {
        const p = JSON.parse(legacy);
        if (p && Array.isArray(p.rows) && p.rows.length) {
          const slot = 'official:global';
          if (!localStorage.getItem(CACHE_PREFIX + slot)) {
            localStorage.setItem(CACHE_PREFIX + slot, JSON.stringify(
              { ...p, v: 2, slot }));
          }
        }
      } catch (e) { /* ignore */ }
      localStorage.removeItem(CACHE_LEGACY);
    }
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (!k || !k.startsWith(CACHE_PREFIX)) continue;
      const slot = k.slice(CACHE_PREFIX.length);
      const got = loadSlot(slot);
      if (got) out.push({ slot, ...got });
    }
  } catch (e) { /* ignore */ }
  out.sort((a, b) => (b.payload.savedAt || 0) - (a.payload.savedAt || 0));
  return out;
}

function loadSlot(slot) {
  try {
    const raw = localStorage.getItem(CACHE_PREFIX + slot);
    if (!raw) return null;
    const p = JSON.parse(raw);
    if (!p || !Array.isArray(p.rows) || !p.rows.length) return null;
    if (Date.now() - (p.savedAt || 0) > CACHE_MAX_AGE) {
      localStorage.removeItem(CACHE_PREFIX + slot);
      return null;
    }
    const scores = new Map();
    for (const [k, s] of p.rows) scores.set(k, s);
    return { payload: p, scores };
  } catch (e) {
    return null;
  }
}

/* 兼容旧调用：取最近保存的那个槽 */
function loadUserData() {
  const all = listSlots();
  return all.length ? all[0] : null;
}

/* 删除某个槽 */
function clearSlot(slot) {
  try {
    localStorage.removeItem(CACHE_PREFIX + slot);
  } catch (e) { /* ignore */ }
}

/* 清空全部槽（保留给「全部清除」按钮用）
   同时清掉登录态、yurisaki 后缀等所有留在本设备的数据，
   否则换账号测试时会残留上一个账号的记录。 */
function clearUserData() {
  try {
    const keys = [];
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k && k.startsWith(CACHE_PREFIX)) keys.push(k);
    }
    keys.forEach((k) => localStorage.removeItem(k));
    localStorage.removeItem(CACHE_LEGACY);
  } catch (e) { /* ignore */ }
}

/* 彻底清空本设备的所有查分站数据（含登录态 / 后缀 / 偏好） */
function purgeDeviceData() {
  const keep = [];
  try {
    const names = [];
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k) names.push(k);
    }
    for (const k of names) {
      try {
        localStorage.removeItem(k);
      } catch (e) { keep.push(k); }
    }
  } catch (e) { /* ignore */ }
  return keep;
}

/* 弹窗里的缓存状态 */
function renderCacheState() {
  const el = $('#cache-state');
  if (!el) return;
  const all = listSlots();
  if (!all.length) {
    el.className = 'src-note';
    el.innerHTML = '当前没有本地缓存（载入一次成绩后会自动保存）';
    return;
  }
  const pad = (n) => String(n).padStart(2, '0');
  const fmt = (t) => {
    const w = new Date(t);
    return `${w.getFullYear()}-${pad(w.getMonth() + 1)}-${pad(w.getDate())} ${pad(w.getHours())}:${pad(w.getMinutes())}`;
  };
  /* 每个槽一行：名称 + 条数 + 时间 + 操作 */
  const rows = all.map((s) => {
    const { payload, scores } = s;
    const slot = payload.slot || '';
    const active = slot === activeSlot;
    return `<div class="slot-row ${active ? 'active' : ''}" data-slot="${esc(slot)}">
      <span class="slot-tag">${esc(slotLabel(slot))}</span>
      <span class="slot-name">${esc(payload.name || '未命名')}</span>
      <span class="slot-meta">${scores.size} 条 · ${fmt(payload.savedAt)}</span>
      <span class="slot-acts">
        <button class="btn tiny slot-use" data-slot="${esc(slot)}">${active ? '当前' : '切换'}</button>
        <button class="btn tiny ghost slot-del" data-slot="${esc(slot)}">删除</button>
      </span>
    </div>`;
  });
  el.className = 'src-note';
  el.innerHTML = `<div class="slot-list">${rows.join('')}</div>`;
  el.querySelectorAll('.slot-use').forEach((b) => {
    b.addEventListener('click', () => useSlot(b.dataset.slot));
  });
  el.querySelectorAll('.slot-del').forEach((b) => {
    b.addEventListener('click', () => {
      clearSlot(b.dataset.slot);
      if (activeSlot === b.dataset.slot) activeSlot = null;
      renderCacheState();
      toast('已删除该账号的缓存');
    });
  });
}

/* 切换到某个槽（= 恢复那个账号的数据） */
function useSlot(slot) {
  const got = loadSlot(slot);
  if (!got) { toast('该缓存已失效'); return; }
  const { payload, scores } = got;
  const maxKeys = new Set();
  for (const [k, s] of scores) if (s === -1) maxKeys.add(k);
  state.maxKeys = maxKeys;
  state.officialMax = maxKeys.size;
  activeSlot = slot;
  const name = payload.name || slotLabel(slot);
  applyData({ scores, matched: scores.size, unmatched: payload.unmatched || 0,
    source: payload.source || name, extra: { name }, noCache: true,
    slot, server: slot.startsWith('official:') ? slot.slice(9) : null }, { name });
  closeModal();
  toast(`已切换到 ${slotLabel(slot)}：${scores.size} 条成绩`);
  renderCacheState();
}

/* 用缓存恢复上次的成绩 */
function restoreUserData() {
  const got = loadUserData();
  if (!got) return false;
  const { payload, scores } = got;
  const maxKeys = new Set();
  for (const [k, s] of scores) if (s === -1) maxKeys.add(k);
  state.maxKeys = maxKeys;
  state.officialMax = maxKeys.size;
  const name = payload.name || '上次的数据';
  /* noCache：恢复时不要再写一次缓存，否则会把「保存时间」刷新成现在 */
  applyData({ scores, matched: scores.size, unmatched: payload.unmatched || 0,
    source: payload.source || name, extra: { name }, noCache: true }, { name });
  const when = new Date(payload.savedAt);
  const stamp = `${when.getMonth() + 1}/${when.getDate()} ${String(when.getHours()).padStart(2, '0')}:${String(when.getMinutes()).padStart(2, '0')}`;
  toast(`已恢复 ${stamp} 载入的数据：${scores.size} 条成绩`);
  return true;
}

let toastTimer = null;
function toast(msg) {
  const t = $('#toast');
  t.textContent = msg; t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 3200);
}

/* 文件读取 */
async function handleFiles(files) {
  const status = $('#modal-status');
  const list = Array.from(files);
  if (!list.length) return;
  let loaded = 0;
  for (const f of list) {
    const name = f.name.toLowerCase();
    try {
      if (name.endsWith('.xlsx') || name.endsWith('.xls')) {
        status.textContent = `正在解析 ${f.name} …`;
        const ab = await f.arrayBuffer();
        const result = parseWorkbook(ab, f.name);
        applyData(result);
        loaded++;
      } else if (name.endsWith('.csv') || name.endsWith('.json') || name.endsWith('.txt')) {
        status.textContent = `正在解析 ${f.name} …`;
        let text = await readTextSmart(f);
        const result = parseTableText(text, f.name);
        applyData(result);
        loaded++;
      }
    } catch (err) {
      console.error(err);
      status.textContent = `${f.name} 解析失败：${err.message}`;
    }
  }
  if (loaded) {
    status.textContent = `完成，共解析 ${loaded} 个文件。`;
    setTimeout(() => closeModal(), 700);
  }
}

async function readTextSmart(file) {
  const buf = await file.arrayBuffer();
  let text = new TextDecoder('utf-8').decode(buf);
  if (text.includes('\uFFFD')) text = new TextDecoder('gbk').decode(buf);
  return text.replace(/^\uFEFF/, '');
}

function openModal() { $('#modal').classList.add('show'); }
function closeModal() { $('#modal').classList.remove('show'); }

/* 示例数据：由 tools/make_demo_data.py 程序生成的**假数据**（不含任何真实玩家成绩）。
   四类各按比例：30% MAX、30% PM(90~99.5%)、20% 准度99%、20% 未游玩。 */
const PLAYER_FILES = [
  { url: 'data/players/demo.json', label: '示例数据' },
];
const RESCUE_SOURCE = '万能查分表7.3.1';

/* ---------------- yurisaki：按后缀抓取导出包 ----------------
   用户填的后缀 → 访问 u.yurisaki.top/<后缀> → 返回 zip。
   浏览器直接 fetch 这个域名会被 CORS 拦住，所以走本地服务代理：
       POST /__local/yurisaki  { suffix }  →  { ok, name, base64 }
   拿回 zip 后在浏览器里解压（用的是内置的 zip 解析），只取 all_scores.csv。 */
function ysStatus(text, cls) {
  const el = $('#ys-status');
  if (!el) return;
  el.textContent = text || '';
  el.className = 'qr-status' + (cls ? ' ' + cls : '');
}

/* 极简 zip 解析：走中央目录（local header 里的 size 可能是 0，
   因为写入方用了 data descriptor）。支持 store(0) 和 deflate(8)。 */
async function unzipText(buf, preferName) {
  const dv = new DataView(buf);
  const u8 = new Uint8Array(buf);

  /* 1. 找 EOCD（End of Central Directory）：签名 PK\x05\x06，从尾部往前扫 */
  let eocd = -1;
  for (let i = u8.length - 22; i >= Math.max(0, u8.length - 65558); i--) {
    if (u8[i] === 0x50 && u8[i + 1] === 0x4b && u8[i + 2] === 0x05 && u8[i + 3] === 0x06) {
      eocd = i; break;
    }
  }
  if (eocd < 0) throw new Error('不是有效的 zip（找不到目录结尾）');

  const count = dv.getUint16(eocd + 10, true);
  let p = dv.getUint32(eocd + 16, true);        // 中央目录起始偏移

  /* 2. 遍历中央目录，收集每个文件的真实偏移与大小 */
  const entries = [];
  for (let k = 0; k < count && p + 46 <= u8.length; k++) {
    if (!(u8[p] === 0x50 && u8[p + 1] === 0x4b && u8[p + 2] === 0x01 && u8[p + 3] === 0x02)) break;
    const method = dv.getUint16(p + 10, true);
    const compSize = dv.getUint32(p + 20, true);
    const nameLen = dv.getUint16(p + 28, true);
    const extraLen = dv.getUint16(p + 30, true);
    const cmtLen = dv.getUint16(p + 32, true);
    const localOff = dv.getUint32(p + 42, true);
    const name = new TextDecoder('utf-8').decode(u8.subarray(p + 46, p + 46 + nameLen));
    entries.push({ name, method, compSize, localOff });
    p += 46 + nameLen + extraLen + cmtLen;
  }
  if (!entries.length) throw new Error('zip 目录为空');

  /* 3. 挑出想要的文件（优先 all_scores） */
  const want = preferName.map((w) => w.toLowerCase());
  const score = (n) => {
    const base = n.split('/').pop().toLowerCase();
    const i = want.findIndex((w) => base.includes(w));
    return i < 0 ? 999 : i;
  };
  entries.sort((a, b) => score(a.name) - score(b.name));
  const target = entries[0];
  if (score(target.name) === 999) {
    throw new Error('zip 里没找到 ' + preferName.join(' / ') +
      '（实际有：' + entries.slice(0, 5).map((e) => e.name).join(', ') + '）');
  }

  /* 4. 定位本地头，跳过文件名和 extra 字段 */
  const lp = target.localOff;
  if (!(u8[lp] === 0x50 && u8[lp + 1] === 0x4b && u8[lp + 2] === 0x03 && u8[lp + 3] === 0x04)) {
    throw new Error('zip 结构异常（本地文件头签名不符）');
  }
  const lNameLen = dv.getUint16(lp + 26, true);
  const lExtraLen = dv.getUint16(lp + 28, true);
  const dataStart = lp + 30 + lNameLen + lExtraLen;
  const data = u8.subarray(dataStart, dataStart + target.compSize);

  if (target.method === 0) return new TextDecoder('utf-8').decode(data);
  if (target.method !== 8) throw new Error('不支持的压缩方式：' + target.method);
  const ds = new DecompressionStream('deflate-raw');
  const stream = new Blob([data]).stream().pipeThrough(ds);
  const out = await new Response(stream).arrayBuffer();
  return new TextDecoder('utf-8').decode(out);
}

async function fetchYurisaki() {
  const suffix = ($('#ys-suffix').value || '').trim();
  if (!suffix) { ysStatus('请先填网页后缀', 'bad'); return; }
  const clean = suffix.replace(/^https?:\/\/[^/]+\//i, '').replace(/\/+$/, '');
  ysStatus('正在下载导出包…');
  try {
    const url = '/__local/yurisaki';
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ suffix: clean }),
    });
    if (!res.ok) {
      const e = await res.json().catch(() => ({}));
      ysStatus('下载失败：' + (e.error || ('HTTP ' + res.status)), 'bad');
      return;
    }
    ysStatus('已下载，正在解析…');
    const buf = await res.arrayBuffer();
    const text = await unzipText(buf, ['all_scores.csv', 'best_scores.csv', '.csv']);
    const result = parseCsvScores(parseCSV(text), 'yurisaki 导出');
    if (!result.matched) { ysStatus('解析到了但没有匹配上任何谱面', 'bad'); return; }
    result.server = null;
    result.slot = 'yurisaki';
    ysStatus(`导入成功：${result.matched} 个谱面` +
      (result.unmatched ? `，${result.unmatched} 条未匹配` : ''), 'ok');
    applyData(result, { name: 'yurisaki 导出' });
    closeModal();
  } catch (err) {
    ysStatus('失败：' + (err && err.message ? err.message : err), 'bad');
  }
}

function pickYurisakiFile() {
  const inp = document.createElement('input');
  inp.type = 'file';
  inp.accept = '.zip,.csv';
  inp.addEventListener('change', async () => {
    const f = inp.files && inp.files[0];
    if (!f) return;
    try {
      const buf = await f.arrayBuffer();
      let text;
      if (f.name.toLowerCase().endsWith('.zip')) {
        text = await unzipText(buf, ['all_scores.csv', 'best_scores.csv', '.csv']);
      } else {
        text = new TextDecoder('utf-8').decode(buf);
      }
      const result = parseCsvScores(parseCSV(text), f.name);
      if (!result.matched) { ysStatus('没有匹配上任何谱面', 'bad'); return; }
      result.slot = 'yurisaki';
      ysStatus(`导入成功：${result.matched} 个谱面`, 'ok');
      applyData(result, { name: 'yurisaki 导出' });
      closeModal();
    } catch (err) {
      ysStatus('读取失败：' + (err && err.message ? err.message : err), 'bad');
    }
  });
  inp.click();
}
   /* ---------------- 国服：TapTap 扫码登录 ----------------
   国服官网用「XD 登录 SDK」完成第三方登录，流程见其前端 bundle：
       const ss = "jurvwqrjelc1qoycqb";                    // xd_client_id
       const SDK = "https://website.xdcdn.net/xd-login-sdk/pro/index.js";
       XDAuth.signInWithPopup({
         env: "prod", xd_client_id: ss,
         clients: [{ platform: "taptap", client_id: ss }],
       })  →  { data: { data: { kid, macKey } } }
   拿到 kid + macKey 后交给 /authapi/auth/login/exchange 换会话。
   这里只负责把用户引导到官方登录窗口并拿到凭证，账号密码全程不经过本站。 */
const XD_SDK_URL = 'https://website.xdcdn.net/xd-login-sdk/pro/index.js';
const XD_CLIENT_ID = 'jurvwqrjelc1qoycqb';

let xdSdkPromise = null;

function loadXDSdk() {
  if (window.XDAuth) return Promise.resolve(window.XDAuth);
  if (xdSdkPromise) return xdSdkPromise;
  xdSdkPromise = new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = XD_SDK_URL;
    s.async = true;
    s.onload = () => {
      if (window.XDAuth) return resolve(window.XDAuth);
      let n = 0;
      const t = setInterval(() => {
        if (window.XDAuth) { clearInterval(t); resolve(window.XDAuth); }
        else if (++n > 40) { clearInterval(t); reject(new Error('XD SDK 加载超时')); }
      }, 100);
    };
    s.onerror = () => reject(new Error('无法加载 XD 登录 SDK（网络问题？）'));
    document.head.appendChild(s);
  });
  return xdSdkPromise;
}

function setQrStatus(text, cls) {
  const el = $('#qr-status');
  if (!el) return;
  el.textContent = text || '';
  el.className = 'qr-status' + (cls ? ' ' + cls : '');
}

async function startTapTapLogin() {
  const btn = $('#btn-qq-login');
  if (btn) btn.disabled = true;
  setQrStatus('正在加载登录组件…');
  try {
    const XDAuth = await loadXDSdk();
    setQrStatus('请在弹出窗口里用 TapTap App 扫码');
    const res = await XDAuth.signInWithPopup({
      env: 'prod',
      xd_client_id: XD_CLIENT_ID,
      clients: [{ platform: 'taptap', client_id: XD_CLIENT_ID }],
    });
    const data = res && res.data && res.data.data;
    if (!data || !data.kid) {
      setQrStatus('登录未完成（没有拿到凭证）', 'bad');
      return;
    }
    setQrStatus('扫码成功，正在换取会话…', 'ok');
    await exchangeXDSession(data.kid, data.macKey);
  } catch (err) {
    console.error('TapTap 登录失败', err);
    setQrStatus('登录失败：' + (err && err.message ? err.message : '未知错误'), 'bad');
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* 用 kid + macKey 换取登录会话。
   浏览器直接调会被 CORS 拦（官方接口没有 CORS 头），所以：
     1) 先试本地服务 /__local/fetch-cn —— 由本地 Python 换会话 + 抓全部成绩
     2) 本地服务不在，才回退到「提示用户自己跑脚本」
   这样扫码成功后用户不需要手动做任何事。 */
async function exchangeXDSession(kid, macKey) {
  setQrStatus('扫码成功，正在交给本地程序拉取成绩…');
  try {
    const ping = await fetch('/__local/ping', { cache: 'no-store' });
    if (!ping.ok) throw new Error('no local service');
    const res = await fetch('/__local/fetch-cn', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kid, macKey }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.ok) {
      setQrStatus('成绩已导入，正在刷新…', 'ok');
      onlineCache = {};                 /* 清掉旧缓存，重新检测 */
      await checkOnline(true);
      toast('国服成绩已导入');
    } else {
      setQrStatus('导入失败（' + (data.stage || '未知') + '）：' +
        String(data.log || '').slice(-160), 'bad');
    }
  } catch (err) {
    /* 本地服务不可用 */
    setQrStatus('浏览器跨域被拦截，且本地服务未启动。' +
      '请在项目目录运行 tools/fetch_official_scores.py --server cn', 'warn');
  }
}
const TABLE_URL = 'assets/tables/' + encodeURIComponent('Arcaea万能查分表7.3.1-模板.xlsx');

/* 官方渠道的两套服务器。接口路径完全相同，只有域名与登录站不同：
     国际服：登录 arcaea.lowiro.com     接口 webapi.lowiro.com
     国服  ：登录 arcaea.xd.cn/zh/login 接口 arcaea.xd.cn
   数据文件各自独立，避免互相覆盖。 */
const SERVERS = {
  global: {
    key: 'global',
    label: '国际服',
    loginUrl: 'https://arcaea.lowiro.com/zh',
    loginName: 'arcaea.lowiro.com',
    file: 'data/players/official.json',
    cmd: 'python tools/fetch_official_scores.py --server global',
  },
  cn: {
    key: 'cn',
    label: '国服',
    loginUrl: 'https://arcaea.xd.cn/zh/login',
    loginName: 'arcaea.xd.cn',
    file: 'data/players/official_cn.json',
    cmd: 'python tools/fetch_official_scores.py --server cn',
  },
};
let onlineServer = 'global';          /* 当前选中的服务器 */
const onlineCache = {};               /* 每个服务器各自的检测结果 */

/* 示例数据是程序生成的假数据：只做角标提示，不限制任何操作 */
function setDemoMode(on) {
  state.demoMode = !!on;
  const badge = $('#demo-badge');
  if (badge) badge.classList.toggle('hidden', !state.demoMode);
}

/* 检测当前所选服务器的官方数据文件是否存在，并检查是否过期 */
async function checkOnline(force) {
  const el = $('#online-state');
  if (!el) return;
  const srv = SERVERS[onlineServer] || SERVERS.global;
  if (onlineCache[onlineServer] && !force) { renderOnlineState(onlineCache[onlineServer]); return; }
  el.textContent = `正在检测${srv.label}官方数据…`;
  el.className = 'src-note';
  try {
    const res = await fetch(srv.file, { cache: 'no-store' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const payload = await res.json();
    const meta = payload.meta || {};
    const charts = payload.scores ? payload.scores.length : 0;
    let ageDays = null;
    if (meta.fetchedAt) ageDays = (Date.now() / 1000 - meta.fetchedAt) / 86400;
    onlineCache[onlineServer] = { ok: true, charts, meta, ageDays, payload };
  } catch (err) {
    onlineCache[onlineServer] = { ok: false, err: err.message };
  }
  renderOnlineState(onlineCache[onlineServer]);
}

/* 切换国际服 / 国服 */
function switchServer(key) {
  if (!SERVERS[key] || key === onlineServer) return;
  onlineServer = key;
  document.querySelectorAll('.server-tab').forEach((t) => {
    t.classList.toggle('active', t.dataset.server === key);
  });
  renderServerTexts();
  /* TapTap 扫码框只对国服显示 */
  const qr = $('#qr-box');
  if (qr) qr.classList.toggle('hidden', key !== 'cn');
  if (key === 'cn') setQrStatus('');
  checkOnline();
}

/* 按当前服务器刷新面板上的文案（登录链接、命令、说明） */
function renderServerTexts() {
  const srv = SERVERS[onlineServer] || SERVERS.global;
  const link = $('#online-login-link');
  if (link) { link.href = srv.loginUrl; link.textContent = srv.loginName; }
  const cmd = $('#online-cmd-text');
  if (cmd) cmd.textContent = srv.cmd + ' && python tools/build_official_player.py';
}

function renderOnlineState(st) {
  const el = $('#online-state');
  if (!el) return;
  const srv = SERVERS[onlineServer] || SERVERS.global;
  const btn = $('#btn-use-online');
  if (!st.ok) {
    el.className = 'src-note src-bad';
    el.innerHTML = `未检测到${srv.label}数据（${esc(st.err)}）。请按下面的步骤运行一次本地脚本。`;
    if (btn) btn.disabled = true;
    return;
  }
  const m = st.meta || {};
  const when = m.fetchedAt ? new Date(m.fetchedAt * 1000).toLocaleString('zh-CN') : '未知时间';
  const stale = st.ageDays != null && st.ageDays > 7;
  el.className = 'src-note ' + (stale ? 'src-warn' : 'src-ok');
  el.innerHTML = `<b>${srv.label}</b>：已找到官方数据 <b>${st.charts}</b> 张谱面`
    + (m.maxed != null ? ` · MAX <b>${m.maxed}</b>` : '')
    + `　抓取于 ${esc(when)}${stale ? `（${Math.floor(st.ageDays)} 天前，建议重新抓取）` : ''}`;
  if (btn) btn.disabled = false;
}

/* 用官方数据载入 */
async function useOfficialData() {
  const cur = onlineCache[onlineServer];
  if (!cur || !cur.ok) return;
  const srv = SERVERS[onlineServer] || SERVERS.global;
  const a_server = onlineServer;      /* 记住这份数据属于哪个服务器 */
  const payload = cur.payload;
  const meta = payload.meta || {};
  const scores = new Map();
  const maxKeys = new Set();
  const belowMax = new Map();
  let skipped = 0, maxed = 0;
  for (const row of payload.scores) {
    const chart = state.songByKey.get(chartKey(row.idx, row.rc));
    if (!chart) { skipped++; continue; }
    if (row.belowMax != null) belowMax.set(chart.key, row.belowMax);
    if (row.score <= 0) continue;
    if (row.belowMax === 0) { maxKeys.add(chart.key); maxed++; scores.set(chart.key, -1); }
    else scores.set(chart.key, row.score);
  }
  state.officialMax = maxed;
  state.maxKeys = maxKeys;
  state.belowMax = belowMax;
  const name = srv.label + '官方账号';
  applyData({ scores, matched: scores.size, unmatched: skipped, source: name,
    extra: { name }, server: a_server }, { name });
  closeModal();
  toast(`已载入${srv.label}数据：${scores.size} 条成绩（MAX ${maxed}）`);
}

/* 查分表下载链接是否可用 */
async function checkTableDownload() {
  const warn = $('#table-dl-missing');
  if (!warn) return;
  try {
    const res = await fetch(TABLE_URL, { method: 'HEAD', cache: 'no-store' });
    warn.classList.toggle('hidden', res.ok);
  } catch (err) {
    warn.classList.remove('hidden');
  }
}

function copyText(text) {
  const done = () => toast('已复制到剪贴板');
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
  } else fallbackCopy(text, done);
}

function fallbackCopy(text, done) {
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  try { document.execCommand('copy'); done(); } catch (e) { toast('复制失败，请手动选择'); }
  document.body.removeChild(ta);
}

/* 示例数据：优先官方接口抓的真实成绩，其次查分表导出 */
async function loadDemo() {
  let payload = null, used = null;
  for (const f of PLAYER_FILES) {
    try {
      const res = await fetch(f.url, { cache: 'no-store' });
      if (!res.ok) continue;
      payload = await res.json();
      used = f;
      break;
    } catch (err) { /* 继续找下一个 */ }
  }
  if (!payload) {
    toast('找不到成绩数据，先运行 tools/fetch_official_scores.py 或 tools/import_table_full.py');
    return;
  }
  const scores = new Map();
  const maxKeys = new Set();        /* 服务器 belowMax === 0 的谱面：真正的 MAX */
  const belowMax = new Map();       /* 服务器 belowMax，用来判定物量异常 */
  let skipped = 0, officialMax = 0;
  for (const row of payload.scores) {
    const chart = state.songByKey.get(chartKey(row.idx, row.rc));
    if (!chart) { skipped++; continue; }
    if (row.belowMax != null) belowMax.set(chart.key, row.belowMax);
    if (row.score <= 0) continue;
    /* MAX 判定以服务器 belowMax 字段为准：belowMax === 0 才是 MAX。
       分数 > 1e7 只代表 PM（全 PURE），仍可能有扣分，不能当 MAX。 */
    if (row.belowMax === 0) { maxKeys.add(chart.key); officialMax++; scores.set(chart.key, -1); }
    else scores.set(chart.key, row.score);
  }
  state.officialMax = officialMax;
  state.maxKeys = maxKeys;
  state.belowMax = belowMax;
  const name = used.label;
  /* noCache：示例数据不写进浏览器缓存；demo：不显示账号来源标签 */
  const isDemo = /demo\.json$/i.test(String(used.url || '')) || used.demo === true;
  const result = { scores, matched: scores.size, unmatched: skipped, source: name,
    extra: { name }, noCache: true, demo: isDemo };
  applyData(result, { name });
  /* 示例数据 = 程序生成的假数据：不需要限制下载，只标注来源 */
  setDemoMode(true);
  const ver = state.songsMeta && state.songsMeta.gameVersion;
  const meta = payload.meta || {};
  const maxed = meta.maxed != null ? `（其中 MAX ${meta.maxed} 条）` : '';
  toast(`已载入${name}：${scores.size} 条成绩${maxed}${skipped ? `，${skipped} 条对不上已跳过` : ''}${ver ? ' · 曲目 ' + ver : ''}`);
}

/* ---------------- 启动 ---------------- */
async function boot() {
  startParticles();
  startBgRotation();
  let payload;
  try {
    payload = await loadSongData();
    state.player.name = '';
    renderPlayerBar();
    renderLevelChips();
    state.level = 9.5;
    switchView('b50');
    /* 曲目就绪后：自动恢复上次载入的用户数据（没有就停在空状态） */
    restoreUserData();
  } catch (err) {
    console.error(err);
    $('#b50-grid').innerHTML = emptyHTML('曲目数据载入失败', err.message + '　请确认 web/data/songs.json 存在（运行 tools/export_songs.py 生成）。');
  }

  $('#tabs').addEventListener('click', (e) => {
    const btn = e.target.closest('.tab'); if (!btn) return;
    switchView(btn.dataset.view);
  });
  $('#btn-load').addEventListener('click', openModal);
  $('#btn-demo').addEventListener('click', loadDemo);
  if (state.songsMeta && state.songsMeta.gameVersion) {
    $('#btn-demo').title = `载入《${RESCUE_SOURCE}》里的真实成绩（已按 ${state.songsMeta.gameVersion} 曲目同步）`;
  }
  $('#btn-close-modal').addEventListener('click', closeModal);
  $('#modal').addEventListener('click', (e) => { if (e.target.id === 'modal') closeModal(); });

  /* 三种数据来源的切换 */
  document.querySelectorAll('.src-tab').forEach((t) => {
    t.addEventListener('click', () => {
      document.querySelectorAll('.src-tab').forEach((x) => x.classList.toggle('active', x === t));
      document.querySelectorAll('.src-pane').forEach((p) => {
        p.classList.toggle('active', p.id === 'pane-' + t.dataset.src);
      });
      if (t.dataset.src === 'online') checkOnline();
      if (t.dataset.src === 'table') checkTableDownload();
      if (t.dataset.src === 'cache') renderCacheState();
    });
  });
  $('#btn-use-online').addEventListener('click', useOfficialData);
  $('#btn-clear-cache').addEventListener('click', () => {
    if (!window.confirm('确定清除本设备上的所有成绩数据吗？\n\n'
      + '会删除：本地缓存的所有存档、登录状态、yurisaki 后缀记录。\n'
      + '清除后页面会回到「未载入成绩」的初始状态，此操作不可撤销。')) return;
    purgeDeviceData();
    /* 回到初始状态：清空内存里的成绩，刷新页面重新开始 */
    toast('已清除本设备的所有数据，正在重置…');
    setTimeout(() => location.reload(), 600);
    return;
  });
  $('#btn-recheck-online').addEventListener('click', () => checkOnline(true));
  /* TapTap 扫码登录 */
  const qqBtn = $('#btn-qq-login');
  if (qqBtn) qqBtn.addEventListener('click', startTapTapLogin);
  /* yurisaki */
  const ysBtn = $('#btn-ys-fetch');
  if (ysBtn) ysBtn.addEventListener('click', fetchYurisaki);
  const ysFile = $('#btn-ys-file');
  if (ysFile) ysFile.addEventListener('click', pickYurisakiFile);
  const ysIn = $('#ys-suffix');
  if (ysIn) ysIn.addEventListener('keydown', (e) => { if (e.key === 'Enter') fetchYurisaki(); });
  /* 国际服 / 国服切换 */
  document.querySelectorAll('.server-tab').forEach((t) => {
    t.addEventListener('click', () => switchServer(t.dataset.server));
  });
  $('#btn-copy-cmd').addEventListener('click', () => {
    const srv = SERVERS[onlineServer] || SERVERS.global;
    copyText(srv.cmd + ' && python tools/build_official_player.py');
  });
  $('#btn-copy-st3').addEventListener('click', () => copyText('python tools/import_st3.py'));

  /* 两个拖拽区（查分表 / 存档）走同一套处理 */
  for (const [dzId, inputId] of [['dropzone', 'file-input'], ['dropzone2', 'file-input2']]) {
    const dz = $('#' + dzId);
    const fi = $('#' + inputId);
    if (!dz || !fi) continue;
    fi.addEventListener('change', (e) => handleFiles(e.target.files));
    ['dragenter', 'dragover'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add('over'); }));
    ['dragleave', 'drop'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove('over'); }));
    dz.addEventListener('drop', (e) => { if (e.dataTransfer.files && e.dataTransfer.files.length) handleFiles(e.dataTransfer.files); });
  }
  checkTableDownload();
  renderServerTexts();
  checkOnline();

  document.addEventListener('click', (e) => {
    const chip = e.target.closest('.chip');
    if (chip && chip.dataset.level) { state.level = Number(chip.dataset.level); renderLevel(); return; }
    const rtab = e.target.closest('.rtab');
    if (rtab) {
      $$('.rtab').forEach((t) => t.classList.toggle('active', t === rtab));
      state.recoMode = rtab.dataset.mode;
      renderReco();
      return;
    }
    const card = e.target.closest('.chart-card');
    if (card && card.dataset.key) {
      const c = state.songByKey.get(card.dataset.key);
      if (c) {
        /* 当前视图里的排名（B50 里就是名次，其它视图没有） */
        const idx = state.view === 'b50'
          ? state.player.best50.findIndex((x) => x.chart.key === c.key) : -1;
        openDetail(c, idx >= 0 ? idx + 1 : null);
      }
      return;
    }
    if (e.target.id === 'detail-modal') closeDetail();
  });

  /* 键盘：Enter / 空格 打开卡片详情 */
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const card = e.target.closest && e.target.closest('.chart-card');
    if (!card || !card.dataset.key) return;
    e.preventDefault();
    const c = state.songByKey.get(card.dataset.key);
    if (c) openDetail(c, null);
  });

  $('#level-unplayed').addEventListener('change', (e) => { state.levelOnlyUnplayed = e.target.checked; renderLevel(); });
  let searchTimer = null;
  $('#level-search').addEventListener('input', (e) => {
    state.levelSearch = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(renderLevel, 180);
  });
  /* 按等级查询：排序 */
  bindSortBox('#level-sort', 'levelSort', renderLevel);

  /* ---- 按难度查询 ---- */
  const diffUnplayed = $('#diff-unplayed');
  if (diffUnplayed) diffUnplayed.addEventListener('change', (e) => {
    state.diffOnlyUnplayed = e.target.checked; renderDiff();
  });
  let diffSearchTimer = null;
  const diffSearchEl = $('#diff-search');
  if (diffSearchEl) diffSearchEl.addEventListener('input', (e) => {
    state.diffSearch = e.target.value;
    clearTimeout(diffSearchTimer);
    diffSearchTimer = setTimeout(renderDiff, 180);
  });
  const diffChips = $('#diff-chips');
  if (diffChips) diffChips.addEventListener('click', (e) => {
    const b = e.target.closest('.chip');
    if (!b) return;
    state.diffFilter = Number(b.dataset.diff);
    renderDiff();
  });
  bindSortBox('#diff-sort', 'diffSort', renderDiff);

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { closeModal(); closeDetail(); }
  });

  /* 拖到任意位置也能载入 */
  window.addEventListener('dragover', (e) => e.preventDefault());
  window.addEventListener('drop', (e) => {
    e.preventDefault();
    if (e.dataTransfer.files && e.dataTransfer.files.length) {
      openModal();
      handleFiles(e.dataTransfer.files);
    }
  });
}

document.addEventListener('DOMContentLoaded', boot);
