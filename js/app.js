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
/* INS（Inscribed）：游戏里的新难度，本质是特殊的 BYD 谱面（ratingClass 还是 3），
   所以统计、筛选、PTT 一律按 BYD 算，只有徽章和难度名显示成 INS。 */
const INS_NAME = 'INS';
function rcName(chart) {
  if (!chart) return '';
  return chart.ins ? INS_NAME : (RC_NAME[chart.rc] || ('难度 ' + chart.rc));
}
/* max-recall 素材（游戏内 Full Recall 结果页的难度牌）：
   原图 391x110，菱形主体在 x=26..125、y=5..104（中心 75.5, 54.5），
   右侧是斜纹拖尾。tools 里预裁成 132x110（保留左侧装饰 + 完整菱形），
   数字落在菱形正中。之前的 PST 用 difficulty_selector_0_trimmed 会切掉菱形，
   现在统一换成 max-recall 系列，五个难度同一套视觉。 */
const DIFF_UI = {
  0: { file: 'diff_maxrecall_0', w: 132, h: 110, numX: 22, numY: 26, numW: 106, numH: 58, numDy: 0, fontSize: 44 },
  1: { file: 'diff_maxrecall_1', w: 132, h: 110, numX: 22, numY: 26, numW: 106, numH: 58, numDy: 0, fontSize: 44 },
  2: { file: 'diff_maxrecall_2', w: 132, h: 110, numX: 22, numY: 26, numW: 106, numH: 58, numDy: 0, fontSize: 44 },
  3: { file: 'diff_maxrecall_3', w: 132, h: 110, numX: 22, numY: 26, numW: 106, numH: 58, numDy: 0, fontSize: 44 },
  4: { file: 'diff_maxrecall_4', w: 132, h: 110, numX: 24, numY: 27, numW: 106, numH: 58, numDy: 0, fontSize: 44 },
};
/* INS 徽章：游戏 7.x 结果页的 max-recall-ins 原图，与 BYD 同一套牌面裁剪 */
const DIFF_UI_INS = { file: 'diff_maxrecall_ins', w: 132, h: 110, numX: 22, numY: 26, numW: 106, numH: 58, numDy: 0, fontSize: 44 };

/* 难度色：与游戏内难度牌的主色对应（PST 蓝 / PRS 绿 / FTR 品红 / BYD 红 / ETR 紫罗兰）。
   现在只用在导出图右下角的三角标记上；主界面卡片不再画这个标记。
   INS 的徽章本身是深蓝牌面，不再使用黄色。 */
const DIFF_COLORS = {
  0: '#3f9ee0',   // PAST
  1: '#8fbf4a',   // PRESENT
  2: '#b04a86',   // FUTURE
  3: '#cf3b3b',   // BEYOND
  4: '#8a76c9',   // ETERNAL
};
const DIFF_COLOR_INS = '#3f56b8';
function diffColorOf(chart) {
  if (chart && chart.ins) return DIFF_COLOR_INS;
  return DIFF_COLORS[chart ? chart.rc : 2] || DIFF_COLORS[2];
}

/* ---------------- 状态 ---------------- */
const state = {
  songs: [],                 // 曲目（含谱面）
  songByKey: new Map(),      // idx|rc -> chart
  chartIndex: [],            // 所有谱面（扁平，= 曲库 + 未收录）
  baseChartIndex: [],        // 曲库自带的谱面（songs.json），不含未收录
  unknownCharts: [],         // 官方数据里的未收录谱面（游戏刚更新、曲库没跟上）
  scores: new Map(),         // idx|rc -> score
  player: { name: '', total: 0, played: [], best30: [], best10: [], pttBonus: 0, r10: 0, bonus: 0, sum30: 0, sum10: 0 },
  level: 9.5,
  recoMode: 'ptt',
  levelOnlyUnplayed: false,
  levelOnlyNotPm: false,
  levelOnlyNotZeroLoss: false,
  levelSearch: '',
  /* 排序：key = ptt / loss / score / const，dir = desc / asc（默认降序） */
  levelSort: { key: 'ptt', dir: 'desc' },
  /* 按难度查询：rc0..4 = PST/PRS/FTR/BYD/ETR，-1 = 主要难度（FTR+BYD+ETR） */
  diffFilter: -1,
  diffSort: { key: 'ptt', dir: 'desc' },
  diffOnlyUnplayed: false,
  diffOnlyNotPm: false,
  diffOnlyNotZeroLoss: false,
  diffSearch: '',
  view: 'b50',
  dataSource: '',
  songsMeta: null,           // songs.json 的 meta（曲目数据对应的游戏版本）
  packNames: {},             // 曲包显示名：{songs: {idx: 名}, packs: {id: 名}}（查分表优先）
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
  /* 未收录谱面（游戏刚更新、曲库还没有）用占位封面 */
  if (song && song.unknown) return UNKNOWN_COVER;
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
   有日文标题就用日文（例如 Flyburg and Endroll → フライブルクとエンドロウル），
   没有就保持英文原名；zh/ko 那几条只是拉丁转写，不再参与。 */
function localizedSongTitle(titles, fallback) {
  if (titles && typeof titles.ja === 'string' && titles.ja.trim()) return titles.ja;
  return fallback || '';
}
function songTitleOf(song) {
  if (!song) return '';
  return localizedSongTitle(song.titles, song.title);
}
function chartDisplayTitle(chart) {
  if (!chart) return '';
  if (chart.titleOverride) return chart.titleOverride;
  return songTitleOf(chart.song);
}

/* 搜索用：本地化标题 + 原始标题 + 所有语言标题都能命中（打英文也能搜到日文名） */
function chartSearchText(chart) {
  if (!chart) return '';
  const parts = [chartDisplayTitle(chart)];
  const song = chart.song;
  if (song) {
    if (song.title) parts.push(song.title);
    if (song.titles) {
      for (const v of Object.values(song.titles)) {
        if (typeof v === 'string' && v) parts.push(v);
      }
    }
  }
  return parts.join('\n').toLowerCase();
}
function diffUi(rc, ins) {
  if (ins) return DIFF_UI_INS;
  return DIFF_UI[rc] || DIFF_UI[2];
}

/* ============================================================
   公式全部移植自《Arcaea 万能查分表7.3.10.xls》（H=分数 G=定数 J=物量）：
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
/* 真·MAX：-1，或归一后到达 / 超过 1e7 + 物量（缺物量的未收录谱面不算 MAX） */
function isMaxedScore(chart, score) {
  if (!(score > 0 || score === -1)) return false;
  if (!chart || !(Number.isFinite(chart.notes) && chart.notes > 0)) return false;
  return score === -1 || normScore(score, chart.notes) >= maxScoreOf(chart.notes);
}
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

/* 表格 K 列：准度（大P数量）。逐字照抄查分表公式：
     =IF(H=-1, J, FLOOR(H-FLOOR(H/5000000*J,1)*5000000/J,1) + 1-FLOOR(H/10000000,1))
      + IF(H=0, -1, 0)

   对应到本文件：
     H = 分数（-1 表示 MAX），J = 物量
     FLOOR(x, 1) 就是 JS 的 Math.floor(x)

   准度 = K / J。MAX 时 K = J，准度 100%；
   未 MAX 时 K < J，准度不足 100%。没有任何额外估算或分段。 */
function scoreToPure(rawScore, notes) {
  if (!notes) return 0;
  if (rawScore === -1) return notes;                   // IF(H=-1, J)
  const h = normScore(rawScore, notes);
  /* 主项：FLOOR(H - FLOOR(H/5000000*J,1)*5000000/J, 1) + 1 - FLOOR(H/10000000,1) */
  let k = Math.floor(h - Math.floor(h / 5000000 * notes, 1) * 5000000 / notes, 1)
    + 1 - Math.floor(h / PM_SCORE, 1);
  /* 尾项：IF(H=0, -1, 0) */
  if (h === 0) k -= 1;
  return k;
}

/* 与 scoreToPure 完全相同的公式（失分 N 列用的也是这张表 K 列）。
   保留这个别名只是为了 lossOf 读起来清楚：它要的是「大P数量」。 */
function exactPureOf(rawScore, notes) {
  return scoreToPure(rawScore, notes);
}

/* 真实判定 → 准度（大P率）。

   ★ 已废弃：不再参与准度计算。准度统一用查分表 K 列公式反推大P数量，
     再除以物量（见 accOf）。判定明细的 PURE/FAR/MISS 是官方口径，
     分母把废弃 NOTE 也算进去，和查分表对不上，就留作参考/详情展示用。 */
function accFromDetail(detail, notes, rawScore) {
  if (rawScore === -1) return 1;
  if (!detail) return null;
  const pure = Number(detail.pure);
  if (!Number.isFinite(pure)) return null;
  const far = Number(detail.far) || 0;
  const lost = Number(detail.lost) || 0;
  const total = pure + far + lost;
  if (!total) return null;
  return pure / total;
}

/* 准度主入口：大P数量 / 物量。

   ★ 统一走查分表 K 列公式反推大P数量，不再优先用官方接口的判定明细。
     判定明细里的 PURE/FAR/MISS 是官方口径，和查分表对不上（早期谱面
     会把废弃 NOTE 算进总数），所以只用「分数」这一个稳定来源。

     公式：=IF(H=-1,J,FLOOR(H-FLOOR(H/5000000*J,1)*5000000/J,1)+1-FLOOR(H/10000000,1))+IF(H=0,-1,0)
     K = 大P数量，准度 = K / J（J = 物量）

   @param rawScore 分数（-1 = MAX）
   @param notes    物量
   @param detail   已不使用，保留参数只为兼容旧调用点 */
function accOf(rawScore, notes, detail) {
  if (!notes) return 0;
  if (rawScore === -1) return 1;                 // MAX：K = J，准度 100%
  const k = scoreToPure(rawScore, notes);
  return Math.max(0, Math.min(1, k / notes));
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
  /* 分数达到 MAX（-1，或已到/超过 1e7+物量）时失分恒为 0。
     异常物量下旧公式会在这里算出正数（服务器的 0.995 线永远打不到），
     按新口径明确归零：只有 MAX 才是 0 失分。 */
  if (rawScore === -1
    || (Number.isFinite(rawScore) && rawScore >= maxScoreOf(notes))) return 0;
  const h = (exact != null && Number.isFinite(exact) && exact > 0) ? exact : normScore(rawScore, notes);
  const k = Math.max(0, exactPureOf(rawScore === 0 ? 0 : rawScore, notes));
  /* ★ 异常物量：只影响失分，不影响准度。
     两个失分项里的「物量」全部换成服务器物量 base：
       第一项 (1e7 + 物量 - H)：服务器物量越大，同一分数离服务器的满分越远 → 失分可变大
       第二项 (0.995*J - K)/J  ：分母与目标都用 base
     注意：异常物量也可能让失分**变小**（例如服务器的 0.995 目标恰好更容易满足），
     所以这里不做任何方向性假设，公式照样算、结果由数据决定。 */
  const base = Number.isFinite(srvNotes) && srvNotes > 0 ? srvNotes : notes;
  /* ★ 异常物量溢出（99.5% 小 P 线）：
     服务器的 0.995*base 可能高于谱面真实物量，超过 notes 的那部分永远打不到，
     对应的失分不计。例：真实物量 2000、异常 +100 → 0.995 线 2089.5，
     2089.5−2000=89.5 物量带来的失分忽略；这样只在打到 MAX 时才 0 失分。 */
  const line995 = Math.min(0.995 * base, notes);
  const lost = Math.max(Math.min(28.5 * constant,
    (PM_SCORE + base - notes - h) / PM_SCORE * 100 * 28.5 * constant), 0)
    + Math.max(Math.min(9.5 * constant, (line995 - k) / base * 100 * constant), 0);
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

/* 没有服务器 belowMax 数据时的 MAX 判定（yurisaki 导出 / 万能查分表 / 缓存恢复）：
   分数达到「1e7 + 物量」即 MAX；PST/PRS 不计，口径和「账号总览」的理论值一致。 */
function deriveMaxKeys(scores) {
  const keys = new Set();
  const chartByKey = new Map((state.chartIndex || []).map((c) => [c.key, c]));
  for (const [key, s] of scores) {
    if (s === -1) { keys.add(key); continue; }
    const c = chartByKey.get(key);
    if (!c || c.rc < 2 || !(c.notes > 0)) continue;
    if (s >= maxScoreOf(c.notes)) keys.add(key);
  }
  return keys;
}

/* ---------------- 未收录谱面（游戏刚更新、曲库还没跟上） ----------------
   官方数据里出现 songs.json 没有的 song_id 时不再直接丢弃：
     · 曲名用官方接口自带的 title
     · 物量用判定数之和（perfect + near + miss）
     · 定数/等级用该谱面的结算 PTT 反推；推不出来就显示「?」
     · 封面用占位图，卡片标「未收录」
   这些谱面没有定数时不参与 PTT / B50 计算，但成绩照常显示。 */
const UNKNOWN_COVER = 'assets/img/cover_unknown.webp';

function makeUnknownChart(row, i) {
  const songId = String(row.id || row.songId || ('unknown' + i));
  const rc = Number(row.rc);
  const constant = Number.isFinite(row.constant) ? Number(row.constant) : null;
  const notes = Number.isFinite(row.notes) && row.notes > 0 ? Number(row.notes) : null;
  const title = String(row.title || songId);
  const song = {
    idx: null, id: songId, jacket: null, unknown: true,
    title, titles: { en: title }, artist: row.artist || '', pack: '',
  };
  const chart = {
    song, idx: -(1000 + i), rc, constant, notes,
    srvNotes: notes, srvExtra: 0, designer: '',
    id: songId, dataScore: null, unknown: true, songId,
    titleOverride: null,
    /* 原始行（分数 / 判定 / belowMax / 结算 PTT），载入时用 */
    row: {
      score: Number(row.score) || 0,
      belowMax: row.belowMax != null ? Number(row.belowMax) : null,
      rating: Number.isFinite(row.rating) ? Number(row.rating) : null,
      pure: row.pure, far: row.far, miss: row.miss,
      clear: row.clear, time: row.time,
    },
    level: constant == null ? NaN : levelFromConstant(constant),
  };
  chart.levelLabel = levelToLabel(chart.level);
  chart.key = 'u:' + songId + '|' + rc;
  return chart;
}

/* 官方数据里的 unknown 行 → 谱面对象（去重） */
function unknownRowsToCharts(rows) {
  const out = [];
  const seen = new Set();
  (Array.isArray(rows) ? rows : []).forEach((row, i) => {
    if (!row || typeof row !== 'object') return;
    const c = makeUnknownChart(row, i);
    if (seen.has(c.key)) return;
    seen.add(c.key);
    out.push(c);
  });
  return out;
}

/* 把未收录谱面挂进 chartIndex（曲库 + 未收录），并重建定数排序表。
   传空数组 = 回到纯曲库状态（切换到别的数据源时用）。 */
function installUnknownCharts(list) {
  for (const c of state.unknownCharts || []) state.songByKey.delete(c.key);
  state.unknownCharts = list || [];
  for (const c of state.unknownCharts) state.songByKey.set(c.key, c);
  const base = state.baseChartIndex || [];
  state.chartIndex = state.unknownCharts.length ? base.concat(state.unknownCharts) : base;
  state.chartsByConst = state.chartIndex.slice().sort(
    (a, b) => ((b.constant || -1) - (a.constant || -1)) || (a.idx - b.idx) || (a.rc - b.rc));
}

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

/* ---------------- xlsx（按需加载） ----------------
   xlsx 只有「导入/导出万能查分表」才用得到。以前是在 index.html 里直接
   挂 CDN 的 <script>，CDN 慢/被墙时整个页面都会卡在它上面（app.js 都
   不执行，只能刷新碰运气）。现在改成第一次真的要用时再加载：
   先本地 js/xlsx.full.min.js（随程序分发），没有就退回 CDN。 */
let _xlsxPromise = null;
function ensureXlsx() {
  if (typeof XLSX !== 'undefined') return Promise.resolve();
  if (_xlsxPromise) return _xlsxPromise;
  const urls = [
    'js/xlsx.full.min.js',
    'https://cdn.sheetjs.com/xlsx-0.20.3/package/dist/xlsx.full.min.js',
  ];
  _xlsxPromise = new Promise((resolve, reject) => {
    const load = (i) => {
      if (i >= urls.length) {
        _xlsxPromise = null;
        reject(new Error('表格组件加载失败，请检查网络后刷新'));
        return;
      }
      const s = document.createElement('script');
      s.src = urls[i];
      s.onload = () => {
        if (typeof XLSX !== 'undefined') resolve();
        else load(i + 1);
      };
      s.onerror = () => load(i + 1);
      document.head.appendChild(s);
    };
    load(0);
  });
  return _xlsxPromise;
}

/* ---------------- 数据加载 ---------------- */
async function fetchWithRetry(url, opts, times = 3) {
  let lastErr;
  for (let i = 0; i < times; i++) {
    try {
      const res = await fetch(url, opts);
      if (res.ok) return res;
      lastErr = new Error('HTTP ' + res.status);
    } catch (e) {
      lastErr = e;
    }
    if (i < times - 1) await new Promise((r) => setTimeout(r, 400 * (i + 1)));
  }
  throw lastErr || new Error('请求失败');
}

async function loadSongData() {
  const res = await fetchWithRetry(CFG.dataUrl, { cache: 'no-cache' });
  if (!res.ok) throw new Error('songs.json 载入失败：' + res.status);
  const payload = await res.json();
  state.songsMeta = payload.meta || null;
  /* 曲包显示名：万能查分表的「曲包」列优先（玩家在表里看到的就是它），
     取不到才退回游戏内 pack id。 */
  try {
    const pr = await fetch('data/pack_names.json', { cache: 'no-cache' });
    if (pr.ok) state.packNames = await pr.json();
  } catch (e) { state.packNames = {}; }
  state.songs = payload.songs.filter((s) => s.diff && s.diff.length);
  state.chartIndex = [];
  state.songByKey.clear();
  state.songsByTitle.clear();
  if (!state.songByJacket) state.songByJacket = new Map();
  state.songByJacket.clear();       // jacket|rc -> chart（yurisaki 导出用 SongId 匹配）
  for (const s of state.songs) {
    state.songsByTitle.set(String(s.title).trim(), s);
    for (const d of s.diff) {
      /* 等级一律由定数推算（.0~.6 普通 / .7~.9 带 +），查分表的等级列不再采用。
         新曲刚上维基、定数还没填时等级未知（"?"），不要当成 0 级或伪造等级。 */
      let lv = levelFromConstant(d.const);
      const ex = LEVEL_EXCEPTIONS.find((e) => e.rc === d.rc
        && String(s.title).trim().toLowerCase() === e.title.toLowerCase());
      if (ex && d.const > 0) lv = labelToLevel(ex.label);
      if (!(d.const > 0)) lv = NaN;
      const chart = {
        song: s, idx: s.idx, rc: d.rc, constant: d.const, notes: d.notes, designer: d.designer,
        /* 服务器物量：部分谱面在服务器上多算了 NOTE（永远打不到）。
           只用于算失分，准度仍用真实物量 notes。缺省等于 notes。 */
        srvNotes: (Number.isFinite(d.srvNotes) && d.srvNotes > d.notes) ? d.srvNotes : d.notes,
        srvExtra: Number.isFinite(d.srvExtra) ? d.srvExtra : 0,
        level: lv, levelLabel: levelToLabel(lv), levelFromTable: false,
        ins: !!d.ins,
        id: s.id,
        /* 数据包里自带的分数（查分表导入时就有；-1 = 理论值） */
        dataScore: (d.score != null && Number.isFinite(d.score)) ? d.score : null,
      };
      chart.key = chartKey(s.idx, d.rc);
      /* 该难度的独立曲名（BYD/ETR 可能是另一首歌），没有就用主曲名 */
      chart.titleOverride = d.titleOverride || null;
      if (chart.titleOverride) chart.song = { ...s, title: chart.titleOverride };
      /* 签到曲/隐藏曲可能连物量都没有，跳过；有物量但定数缺失的新曲要保留，
         这样能按曲名/难度查到、卡片显示「?」，只是不参与 PTT/B50。 */
      if (!(chart.notes > 0)) continue;
      if (chart.dataScore) state.scores.set(chart.key, chart.dataScore);
      state.chartIndex.push(chart);
      state.songByKey.set(chart.key, chart);
      if (s.jacket) state.songByJacket.set(String(s.jacket) + '|' + d.rc, chart);
    }
  }
  /* 曲库谱面存一份基线：官方数据里的未收录谱面在这个基线上叠加 */
  state.baseChartIndex = state.chartIndex.slice();
  state.unknownCharts = [];
  /* 预排序：定数从高到低（B50 剪枝要用到） */
  state.chartsByConst = state.chartIndex.slice().sort(
    (a, b) => ((b.constant || -1) - (a.constant || -1)) || (a.idx - b.idx) || (a.rc - b.rc));
  return payload;
}

/* 分数：优先用载入的成绩（导入的表格覆盖数据包自带的），没有就是 0 */
function scoreOf(chart) {
  const s = state.scores.get(chart.key);
  return (s == null || !Number.isFinite(s)) ? 0 : s;
}
function hasScore(chart) { return scoreOf(chart) !== 0; }

/* 单张谱面的失分（卡片 / 筛选 / 总览共用，保证三处口径一致）：
   - 缺定数、缺物量或 PST/PRS：没有失分（null）；
   - 未游玩：lossOf 按 H=0,K=0 计算满额失分；
   - MAX：0；另外 K 列准度达到 99.5% 的 PM 在 lossOf 公式下两项都封顶为 0，
     所以「0 失分」不只有 MAX，非 MAX 也可能带银框（金框只在 MAX 时覆盖）。 */
function chartLossOf(chart, score) {
  const raw = score != null ? score : scoreOf(chart);
  const hasConst = Number.isFinite(chart.constant) && chart.constant > 0;
  const hasNotes = Number.isFinite(chart.notes) && chart.notes > 0;
  if (!hasConst || !hasNotes) return null;
  return lossOf(chart.constant, raw, chart.notes, chart.rc, null, chart.srvNotes);
}

/* 曲包显示名：优先万能查分表的「曲包」列（和玩家手里的表一致），
   取不到才退回游戏内 packlist 的 id。 */
function packOf(song) {
  if (!song) return '';
  /* data/pack_names.json 结构：{ songs: {idx: 名}, packs: {id: 名} }
     songs 是查分表逐行原名，packs 是包级兜底（查分表没有这个包时用 packlist 名）。
     旧版文件是扁平的 {idx: 名}，一并兼容。 */
  const pn = state.packNames || {};
  const songs = pn.songs || pn;
  const packs = pn.packs || {};
  const n = songs[song.idx] || packs[song.set] || '';
  return n || song.pack || '';
}

function chartKey(idx, rc) { return idx + '|' + rc; }

function refreshLevels() {
  /* 等级只由定数推算，导入表格不会覆盖它 */
  for (const c of state.chartIndex) {
    if (c.unknown && c.constant == null) { c.level = NaN; c.levelLabel = '?'; continue; }
    c.level = levelFromConstant(c.constant);
    const ex = LEVEL_EXCEPTIONS.find((e) => e.rc === c.rc
      && String(c.song.title).trim().toLowerCase() === e.title.toLowerCase());
    if (ex) c.level = labelToLevel(ex.label);
    c.levelLabel = levelToLabel(c.level);
  }
}

/* ---------------- 解析：万能查分表 ---------------- */
/* SheetJS 的 type:'array' 只认字节视图；直接喂 ArrayBuffer 会被当成文本解析，
   读出来是一堆乱码（导入默认模板时必现「找不到曲目表头」）。统一下转成
   Uint8Array——用 instanceof 判 ArrayBuffer 不可靠（跨 realm 时永远是 false）。 */
function toXlsxBytes(ab) {
  return ab instanceof Uint8Array ? ab : new Uint8Array(ab);
}
function parseWorkbook(ab, fileName) {
  const wb = XLSX.read(toXlsxBytes(ab), { type: 'array' });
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
    /* 官方数据文件带 Pure/Far/Miss 判定明细（miss 就是 LOST），
       存到谱面上供 FR 等判定使用。 */
    if (chart.detail == null
        && (item.pure != null || item.far != null
            || item.miss != null || item.lost != null)) {
      chart.detail = {
        pure: Number(item.pure) || 0,
        far: Number(item.far) || 0,
        lost: Number(item.miss != null ? item.miss : item.lost) || 0,
        clear: item.clear != null ? Number(item.clear) : null,
        time: item.time != null ? Number(item.time) : null,
      };
    }
  }
  const extra = {};
  let server = null;
  if (!Array.isArray(data) && data) {
    const meta = data.meta || {};
    if (meta.server) server = String(meta.server);   // 官方数据文件带 meta.server
    if (meta.playerName) extra.name = String(meta.playerName);
    if (data.player) Object.assign(extra, data.player);
    if (data.ptt != null) extra.ptt = Number(data.ptt);
    if (data.name && !extra.name) extra.name = String(data.name);
  }
  return { scores, matched, unmatched, unmatchedTitles: [], source: fileName, extra, server };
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
    const acc = accOf(raw, c.notes, c.detail);
    if (acc > 0) { accSum += acc; accN++; }
    /* 未收录谱面可能缺定数 / 物量：这类谱面没有失分可言，别把 0 混进平均值 */
    const loss = (Number.isFinite(c.constant) && c.constant > 0
      && Number.isFinite(c.notes) && c.notes > 0)
      ? lossOf(c.constant, raw, c.notes, c.rc, null, c.srvNotes) : null;
    if (loss != null) { lossSum += loss; lossN++; }
    played.push({
      chart: c, score: raw, norm: n, ptt: scoreToPtt(c.constant, raw, c.notes),
      /* 大P数量统一用查分表 K 列公式反推，和准度口径保持一致 */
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
function diffBadge(rc, numberText, scale = 1, ins = false) {
  const ui = diffUi(rc, ins);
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
  return `<div class="diff-badge rc${rc}${ins ? ' ins' : ''}" style="${style}"><span style="position:absolute;left:${left}px;top:${top}px;width:${w}px;height:${h}px;display:flex;align-items:center;justify-content:center;line-height:1;font-size:${fs}px;transform:translateY(${dy}px)">${esc(numberText)}</span></div>`;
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
  /* 未收录谱面可能没有定数 / 物量：有才算 PTT、失分，没有就显示「?」 */
  const hasConst = Number.isFinite(chart.constant) && chart.constant > 0;
  const hasNotes = Number.isFinite(chart.notes) && chart.notes > 0;
  const constText = hasConst ? chart.constant.toFixed(1) : '?';
  const notesText = hasNotes ? String(chart.notes) : '?';
  const ptt = (played && hasConst) ? scoreToPtt(chart.constant, score, chart.notes) : 0;
  const perfect = played && isPmScore(score, chart.notes);
  /* MAX = 真的打满（-1，或到/超过 1e7+物量）。PM 是「全 PURE 但没到 MAX」，
     两者共用一个 isPmScore，所以卡片这里单独再判一次，给 MAX 一套更醒目的外观。 */
  const maxed = played && isMaxedScore(chart, score);
  const gradeName = played ? gradeOf(score) : '';
  const scale = opt.compact ? 0.42 : 0.5;

  const scoreHTML = played
    ? `<div class="cc-score ${perfect ? 'best' : ''}${maxed ? ' max' : ''}">${fmtScore(normScore(score, chart.notes))}</div>`
    : `<div class="cc-score dim">未游玩</div>`;

  const rightHTML = opt.showPtt && played && hasConst
    ? `<div class="cc-ptt"><small>PTT</small>${ptt.toFixed(2)}</div>`
    : '';
  let gainHTML = '';
  if (opt.gain != null) {
    const label = opt.gainLabel || '';
    gainHTML = `<div class="cc-ptt gain">${label ? `<small>${esc(label)}</small>` : ''}${opt.gain >= 0 ? '+' : ''}${opt.gain.toFixed(2)}</div>`;
  }
  /* 评级：MAX / PM 没有对应图标，用文字徽章；EX+ / EX / AA / A / B / C / D 用游戏内图片 */
  let gradeHTML = '';
  if (played) {
    if (maxed) {
      gradeHTML = '<div class="cc-grade-max" title="理论值：小 P 全满，零扣分">MAX</div>';
    } else if (gradeName === 'PM') {
      gradeHTML = '<div class="cc-grade-pm">PM</div>';
    } else {
      gradeHTML = `<img class="cc-grade-img" src="${gradeImgURL(gradeName)}" alt="${esc(gradeName)}" title="${esc(gradeName)}">`;
    }
  }
  /* 失分：分数离「满分基准」差多少分。异常物量只影响这里，不影响准度。
     失分为 0 时卡片不再写「失分 0」，改用银框标识（既包括 MAX，也包括准度 99.5%+ 的 PM）；
     MAX 同时带 is-max，由 CSS 金框覆盖银框。 */
  const lossV = played ? chartLossOf(chart, score) : null;
  const zeroLoss = played && lossV === 0;
  const lossHTML = (played && lossV != null && lossV > 0)
    ? `<span class="cc-loss" title="距理论满分差 ${lossV.toFixed(2)} 分">失分 ${lossV < 10 ? lossV.toFixed(1) : Math.round(lossV)}</span>`
    : '';
  /* 服务器物量 bug（存在多年的老问题）：belowMax + score 超过 1e7 + 库内物量时，
     说明服务器那侧记的物量比谱面真实物量多，多出来的就是「物量异常 +N」。 */
  const anomaly = played ? notesAnomaly(chart, score) : null;
  const anomalyHTML = anomaly > 0
    ? `<span class="cc-anomaly" title="服务器物量异常：服务器比谱面实际物量多 ${anomaly}，导致分数超过正常上限">异常 +${anomaly}</span>`
    : '';

  const rank = opt.rank ? `<div class="cc-rank ${opt.rank <= 10 ? 'gold' : ''}">#${opt.rank}</div>` : '';
  const bar = (played && hasNotes)
    ? `<div class="cc-bar"><i style="width:${((normScore(score, chart.notes) / maxScoreOf(chart.notes)) * 100).toFixed(2)}%"></i></div>`
    : '';

  const dispTitle = chartDisplayTitle(chart);
  const unknownHTML = chart.unknown ? '<span class="cc-unknown" title="官方刚更新、曲库里还没有这张谱面：物量来自判定数，定数由结算 PTT 反推">未收录</span>' : '';
  return `<article class="chart-card${chart.unknown ? ' is-unknown' : ''}${maxed ? ' is-max' : ''}${zeroLoss ? ' is-silver' : ''}" data-key="${chart.key}" tabindex="0" role="button" aria-label="${esc(dispTitle)}">
    <div class="cc-jacket" style="background-image:url('${jacketUrl(s, chart.rc)}')">${rank}</div>
    <div class="cc-body">
      <div class="cc-top">
        <div style="min-width:0;flex:1">
          <div class="cc-title" title="${esc(dispTitle)}">${esc(dispTitle)}${unknownHTML}</div>
          <div class="cc-meta cc-pack">${esc(packOf(s) || (chart.unknown ? '未收录谱面' : ''))}</div>
        </div>
        ${diffBadge(chart.rc, chart.levelLabel, scale, chart.ins)}
      </div>
      <div class="cc-score-row">
        ${scoreHTML}
        <div class="cc-side">${rightHTML}${gainHTML}${gradeHTML}</div>
      </div>
      <div class="cc-meta cc-foot">定数 ${constText} · 物量 ${notesText}${anomalyHTML}${lossHTML}${opt.extra ? ' · ' + esc(opt.extra) : ''}${opt.target !== undefined ? ` · 目标 <b class="cc-target">${esc(fmtScore(opt.target))}</b>` : ''}</div>
      ${bar}
    </div>
  </article>`;
}

function gradeOf(rawScore) {
  const score = normScore(rawScore);
  if (isPmScore(rawScore)) return 'PM';
  if (score >= 9900000) return 'EX+';
  if (score >= 9800000) return 'EX';
  if (score >= 9500000) return 'AA';
  if (score >= 9200000) return 'A';
  if (score >= 8900000) return 'B';
  if (score >= 8600000) return 'C';
  return 'D';
}

/* 评级图标：assets/img/grade/<name>.png（取自游戏内资源，110×110 透明底）
   PM 没有对应图片，用文字徽章显示。 */
const GRADE_IMG = {
  'EX+': 'explus', 'EX': 'ex', 'AA': 'aa', 'A': 'a', 'B': 'b', 'C': 'c', 'D': 'd',
};
function gradeImgURL(gradeName) {
  const n = GRADE_IMG[gradeName];
  return n ? `assets/img/grade/${n}.png` : '';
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
      return Number.isFinite(chart.constant) ? chart.constant : -1;
    case 'ptt':
    default:
      return played ? scoreToPtt(chart.constant, raw, chart.notes) : 0;
  }
}

/* 「小 P」数量：距离 MAX 还差多少分（MAX = 1e7 + 物量）。
   和账号总览里的「PM 曲目小 P 判定数量」同一口径。
   未游玩没有小 P 概念，返回 Infinity（失分排序时不影响并列判定）。 */
function smallPOf(chart) {
  const raw = scoreOf(chart);
  if (!(raw > 0 || raw === -1) || !chart.notes) return Infinity;
  return Math.max(0, maxScoreOf(chart.notes) - normScore(raw, chart.notes));
}

function applySort(list, sort) {
  const sign = sort.dir === 'asc' ? 1 : -1;
  return list.slice().sort((a, b) => {
    const d = (sortValueOf(a, sort.key) - sortValueOf(b, sort.key)) * sign;
    if (Math.abs(d) > 1e-9) return d;
    /* 失分并列时按「小 P 数量」排：
       升序 → 小 P 少的（更接近 MAX）在前；降序 → 反过来。
       这样同一失分的谱面里，靠 MAX 的会先出现。 */
    if (sort.key === 'loss') {
      const sa = smallPOf(a), sb = smallPOf(b);
      if (Number.isFinite(sa) && Number.isFinite(sb) && sa !== sb) {
        return (sa - sb) * sign;
      }
    }
    /* 同值时：定数高在前，再按曲目顺序 */
    return ((b.constant || -1) - (a.constant || -1)) || (a.idx - b.idx) || (a.rc - b.rc);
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

/* 搜索 / 筛选 / 排序：列表视图和图片导出共用同一套，保证「看到的」和「导出的」一致。
   三个筛选互相独立，可叠加（AND）：
   - unplayed：只看未游玩；
   - notPm：只看未PM（未游玩按未PM算）；
   - notZeroLoss：只看未达成0失分（失分不在 0 的谱面；未游玩按满额失分算）。 */
function filterCharts(all, q, filters, sort) {
  let charts = all;
  filters = filters || {};
  if (q) {
    const needle = q.toLowerCase();
    charts = charts.filter((c) => {
      const t = chartSearchText(c);
      return t.includes(needle) || (packOf(c.song) || '').toLowerCase().includes(needle);
    });
  }
  if (filters.unplayed) charts = charts.filter((c) => scoreOf(c) === 0);
  if (filters.notPm) charts = charts.filter((c) => !isPmScore(scoreOf(c), c.notes));
  if (filters.notZeroLoss) charts = charts.filter((c) => chartLossOf(c) > 0);
  return applySort(charts, sort);
}

/* 按定数分层：同一标级内，每个定数一个组（参考 yurisaki 的组面板）。
   组顺序默认按定数降序；点「定数」排序时跟随升/降序。
   组内按当前排序；按定数排序时组内改用 PTT 降序，避免未游玩混在已游玩中间。 */
function groupChartsByConstant(charts, sort) {
  const groups = new Map();
  charts.forEach((c) => {
    const hasConst = Number.isFinite(c.constant) && c.constant > 0;
    const key = hasConst ? c.constant.toFixed(1) : '?';
    if (!groups.has(key)) {
      groups.set(key, {
        constant: hasConst ? Number(c.constant.toFixed(1)) : null,
        charts: [],
      });
    }
    groups.get(key).charts.push(c);
  });
  const list = Array.from(groups.values());
  /* 按定数排序时，组内按 PTT 降序：组顺序体现定数，组内仍然先看高分/高 PTT，
     不要按曲目编号把未游玩和已游玩混在一起。 */
  if (sort.key === 'const') {
    list.forEach((g) => { g.charts = applySort(g.charts, { key: 'ptt', dir: 'desc' }); });
  }
  const dir = sort.key === 'const' && sort.dir === 'asc' ? 1 : -1;
  list.sort((a, b) => {
    if (a.constant == null && b.constant == null) return 0;
    if (a.constant == null) return 1;       // 未收录定数永远排最后
    if (b.constant == null) return -1;
    return (a.constant - b.constant) * dir;
  });
  return list;
}

function constGroupsHTML(groups) {
  return `<div class="const-groups">${groups.map((g) => {
    const total = g.charts.length;
    const played = g.charts.filter((c) => scoreOf(c) !== 0).length;
    const num = g.constant == null ? '?' : g.constant.toFixed(1);
    return `<section class="const-group" aria-label="定数 ${esc(num)}">
      <div class="const-rail">
        <span class="const-kicker">定数</span>
        <span class="const-num">${esc(num)}</span>
        <span class="const-count"><b>${played}/${total}</b>已游玩</span>
      </div>
      <div class="const-panel">
        <div class="const-cards">${g.charts.map((c) => cardHTML(c, { showPtt: true })).join('')}</div>
      </div>
    </section>`;
  }).join('')}</div>`;
}

/* 通用：把一组谱面渲染到卡片列表（含搜索 / 筛选 / 排序 / 概要） */
function renderChartList(opt) {
  const { all, q, filters = {}, sort, cardsEl, summaryEl, noteLead, groupByConstant, showTotalScore } = opt;
  const charts = filterCharts(all, q, filters, sort);

  const playedAll = all.filter((c) => scoreOf(c) !== 0);
  const pmAll = playedAll.filter((c) => isPmScore(scoreOf(c), c.notes));
  /* 总失分数 / 总分数都按「已游玩」统计（和原来的平均 PTT / 平均分同一口径）。
     总失分只累计能算出失分的谱面：PST/PRS 及缺定数/物量的未收录谱面不计。 */
  let lossSum = 0, lossCnt = 0;
  for (const c of playedAll) {
    const loss = chartLossOf(c);
    if (loss != null) { lossSum += loss; lossCnt++; }
  }
  const scSum = playedAll.reduce((a, c) => a + normScore(scoreOf(c), c.notes), 0);

  const summary = [
    ...(opt.summaryHead || []),
    lsItem(all.length, '谱面总数'),
    lsItem(`${playedAll.length} / ${all.length}`, '已游玩 / 总数'),
    lsItem(pmAll.length, 'PM 数量'),
    lsItem(lossCnt ? lossSum.toFixed(2) : '—', '总失分数'),
  ];
  if (showTotalScore) summary.push(lsItem(playedAll.length ? fmtScore(Math.round(scSum)) : '—', '总分数'));
  summaryEl.innerHTML = summary.join('');

  const filtersActive = !!(filters.unplayed || filters.notPm || filters.notZeroLoss);
  const shown = q || filtersActive
    ? `（筛选后显示 ${charts.length} / ${all.length} 张）`
    : `（共 ${all.length} 张，全部列出）`;
  const sortName = { ptt: 'PTT', loss: '失分', score: '分数', const: '定数' }[sort.key] || 'PTT';
  const orderNote = groupByConstant
    ? (sort.key === 'const'
      ? ` · 按定数${sort.dir === 'asc' ? '升序' : '降序'}分层，组内按 PTT 降序`
      : ` · 按定数分层，组内按 ${sortName} ${sort.dir === 'asc' ? '升序' : '降序'}`)
    : '';
  cardsEl.classList.toggle('is-grouped', !!groupByConstant);
  cardsEl.innerHTML = charts.length
    ? `<div class="list-note">${esc(noteLead + orderNote)} ${esc(shown)}</div>`
      + (groupByConstant
        ? constGroupsHTML(groupChartsByConstant(charts, sort))
        : charts.map((c) => cardHTML(c, { showPtt: true })).join(''))
    : emptyHTML('没有符合条件的谱面', '换个条件，或清空搜索/筛选试试。');
}

function renderLevelChips() {
  const levels = Array.from(new Set(state.chartIndex.map((c) => c.level).filter((l) => Number.isFinite(l)))).sort((a, b) => a - b);
  /* 定数缺失（含未收录谱面）的等级未知，单独一个「?」档 */
  const hasUnknown = state.chartIndex.some((c) => !Number.isFinite(c.level));
  if (!levels.length && !hasUnknown) { $('#level-chips').innerHTML = ''; return; }
  if (!hasUnknown && state.level === 'unknown' && levels.length) {
    /* 换到没有未收录谱面的数据源时，别停在空的「?」档上 */
    state.level = levels[levels.length - 1];
  } else if (state.level !== 'unknown' && !levels.includes(state.level)) {
    state.level = levels.length ? levels[levels.length - 1] : 'unknown';
  }
  const chips = levels.map((lv) =>
    `<button class="chip ${lv === state.level ? 'active' : ''}" data-level="${lv}"><span class="chip-num">${levelToLabel(lv)}</span></button>`
  );
  if (hasUnknown) {
    chips.push(`<button class="chip ${state.level === 'unknown' ? 'active' : ''}" data-level="unknown" title="定数未填写或未收录的谱面：等级未知"><span class="chip-num">?</span></button>`);
  }
  $('#level-chips').innerHTML = chips.join('');
}

/* 按等级查询的三个筛选；页面渲染和导出图片共用，避免导出漏掉勾选条件 */
function levelFilterState() {
  return {
    unplayed: state.levelOnlyUnplayed,
    notPm: state.levelOnlyNotPm,
    notZeroLoss: state.levelOnlyNotZeroLoss,
  };
}

function renderLevel() {
  renderLevelChips();
  const lv = state.level;
  const unknown = lv === 'unknown';
  const all = unknown
    ? state.chartIndex.filter((c) => !Number.isFinite(c.level))
    : state.chartIndex.filter((c) => c.level === lv);
  renderChartList({
    all,
    q: state.levelSearch.trim(),
    filters: levelFilterState(),
    sort: state.levelSort,
    cardsEl: $('#level-cards'),
    summaryEl: $('#level-summary'),
    summaryHead: [lsItem(unknown ? '?' : levelToLabel(lv), '标级')],
    noteLead: unknown ? '标级 ?（定数未填写 / 未收录谱面）' : `标级 ${levelToLabel(lv)}`,
    groupByConstant: state.levelSort.key === 'const',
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
    filters: {
      unplayed: state.diffOnlyUnplayed,
      notPm: state.diffOnlyNotPm,
      notZeroLoss: state.diffOnlyNotZeroLoss,
    },
    sort: state.diffSort,
    cardsEl: $('#diff-cards'),
    summaryEl: $('#diff-summary'),
    summaryHead: [lsItem(f < 0 ? '主要' : (RC_NAME[f] || f), '难度分类')],
    noteLead: label,
    showTotalScore: true,
  });
}

function lsItem(v, label) {
  return `<div class="ls-item"><span>${esc(v)}</span><label>${esc(label)}</label></div>`;
}

/* ---------------- 图片导出（Best 50 / 按等级） ----------------
   纯 Canvas 手绘，不依赖 html2canvas：
   封面、评级图都是本地资源，drawImage 不会污染画布，toBlob 可直接下载。
   布局和页面卡片同源：同一套数据、同一套排序，导出的就是眼前看到的。 */
const IMG_EXPORT = {
  pad: 32, headerH: 200, footerH: 52, groupH: 48,
  cols: 6, cardW: 250, cardH: 100, gapX: 10, gapY: 10,
  maxPixels: 5e6,         // 约 20MB RGBA：编码更快，画质仍然够看
  maxSide: 32000,         // Canvas 单边硬上限
};
const EXPORT_IMG_CACHE = new Map();

function imgFont(size, weight) {
  /* 和页面同一套字体（Exo + 中文回退）；权重只用 Exo 实际提供的 300~600，
     避免 700 触发浏览器合成粗体，和页面对不上。 */
  return `${weight || 400} ${size}px 'Exo', 'Segoe UI', 'Microsoft YaHei', system-ui, sans-serif`;
}

function canvasRoundRect(ctx, x, y, w, h, r) {
  const rr = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
}

/* 导出图谱面卡片右下角的难度三角：颜色对应 PST/PRS/FTR/BYD/ETR（INS 深蓝，对齐 INS 徽章） */
function drawDiffCorner(ctx, chart, x, y, w, h, size, radius) {
  ctx.save();
  canvasRoundRect(ctx, x, y, w, h, radius || 0);
  ctx.clip();
  ctx.beginPath();
  ctx.moveTo(x + w - size, y + h);
  ctx.lineTo(x + w, y + h);
  ctx.lineTo(x + w, y + h - size);
  ctx.closePath();
  ctx.fillStyle = diffColorOf(chart);
  ctx.fill();
  ctx.restore();
}

/* 按像素宽度截断，结尾省略号（Canvas 没有 CSS ellipsis） */
function textEllipsis(ctx, text, maxW) {
  const s = String(text == null ? '' : text);
  if (!maxW || ctx.measureText(s).width <= maxW) return s;
  let lo = 0, hi = s.length;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (ctx.measureText(s.slice(0, mid) + '…').width <= maxW) lo = mid; else hi = mid - 1;
  }
  return s.slice(0, lo) + '…';
}

function loadImageElement(src) {
  return new Promise((resolve) => {
    if (!src) { resolve(null); return; }
    const im = new Image();
    im.onload = () => resolve(im);
    im.onerror = () => resolve(null);
    im.src = src;
  });
}

function loadExportImage(src) {
  if (!EXPORT_IMG_CACHE.has(src)) {
    EXPORT_IMG_CACHE.set(src, loadImageElement(src).then((im) => {
      if (!im) EXPORT_IMG_CACHE.delete(src);
      return im;
    }));
  }
  return EXPORT_IMG_CACHE.get(src);
}

/* 评级图原图偏暗，页面里靠 CSS 提亮。Canvas 的 ctx.filter 每次都会强制离屏渲染，
   一打就是几十次，是掉帧元凶；改成每张评级图只提亮一次，缓存成 canvas 后直接 drawImage。 */
const BRIGHT_GRADE_CACHE = new Map();

function loadGradeCanvas(src) {
  if (!BRIGHT_GRADE_CACHE.has(src)) {
    BRIGHT_GRADE_CACHE.set(src, loadExportImage(src).then((im) => {
      if (!im || !im.width) return im;
      const cv = document.createElement('canvas');
      cv.width = im.width;
      cv.height = im.height;
      const cx = cv.getContext('2d');
      cx.filter = 'brightness(1.2) contrast(1.08)';
      cx.drawImage(im, 0, 0);
      return cv;
    }));
  }
  return BRIGHT_GRADE_CACHE.get(src);
}

/* PNG 编码放在 Web Worker 里做：大图 toBlob 会把主线程按住 1 秒以上，
   期间页面完全掉帧。这里把画布转成 ImageBitmap 丢给 worker，主线程只负责绘制。
   不支持 OffscreenCanvas 的旧浏览器自动退回主线程 toBlob。 */
let ENCODE_WORKER = null;
let ENCODE_SEQ = 0;
const ENCODE_PENDING = new Map();

function getEncodeWorker() {
  if (ENCODE_WORKER) return ENCODE_WORKER;
  const src = `self.onmessage = async (e) => {
    const { id, bitmap } = e.data;
    try {
      const oc = new OffscreenCanvas(bitmap.width, bitmap.height);
      const cx = oc.getContext('2d');
      cx.drawImage(bitmap, 0, 0);
      bitmap.close();
      const blob = await oc.convertToBlob({ type: 'image/png' });
      self.postMessage({ id, blob });
    } catch (err) {
      self.postMessage({ id, error: String(err) });
    }
  };`;
  const url = URL.createObjectURL(new Blob([src], { type: 'text/javascript' }));
  const w = new Worker(url);
  w.onmessage = (e) => {
    const { id, blob, error } = e.data;
    const job = ENCODE_PENDING.get(id);
    if (!job) return;
    ENCODE_PENDING.delete(id);
    if (blob) job.resolve(blob);
    else job.fallback(error);
  };
  w.onerror = () => {
    for (const [id, job] of ENCODE_PENDING) {
      ENCODE_PENDING.delete(id);
      job.fallback('worker error');
    }
    ENCODE_WORKER = null;
  };
  ENCODE_WORKER = w;
  return w;
}

async function encodeCanvasPng(canvas) {
  const mainThread = () => new Promise((resolve, reject) => {
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('画布生成失败'))), 'image/png');
  });
  if (typeof OffscreenCanvas === 'undefined' || typeof Worker === 'undefined' || !window.createImageBitmap) {
    return mainThread();
  }
  try {
    const bitmap = await createImageBitmap(canvas);
    return await new Promise((resolve, reject) => {
      const id = ++ENCODE_SEQ;
      const fallback = () => {
        mainThread().then(resolve, reject);
      };
      ENCODE_PENDING.set(id, { resolve, reject, fallback });
      try {
        getEncodeWorker().postMessage({ id, bitmap }, [bitmap]);
      } catch (err) {
        ENCODE_PENDING.delete(id);
        if (bitmap.close) bitmap.close();
        fallback();
      }
    });
  } catch (err) {
    return mainThread();
  }
}

/* 等级图上传 QQ 有 12MB 限制：先按 1.5× 渲染，若 PNG 仍超限，
   就按面积比例逐步缩小画布再编码，直到低于上限。
   只缩小、不转 JPEG，保持 PNG 的文字边缘；目标留一点余量（11.2MiB）。 */
async function encodeCanvasPngUnder(canvas, maxBytes) {
  let blob = await encodeCanvasPng(canvas);
  let scale = 1;
  while (blob.size > maxBytes && scale > 0.2) {
    const ratio = Math.sqrt(maxBytes / blob.size) * 0.985;
    const next = Math.max(0.2, Math.min(0.97, scale * ratio));
    if (next >= scale - 0.005) break;
    scale = next;
    const out = document.createElement('canvas');
    out.width = Math.max(1, Math.round(canvas.width * scale));
    out.height = Math.max(1, Math.round(canvas.height * scale));
    const ctx = out.getContext('2d');
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(canvas, 0, 0, out.width, out.height);
    blob = await encodeCanvasPng(out);
  }
  return blob;
}

function exportStamp() {
  const d = new Date();
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

function currentExportName() {
  const p = state.player;
  if (state.demoMode) return p.name || '示例数据';
  return p.name || '本地存档';
}

function sortLabelOf(sort) {
  const name = { ptt: 'PTT', loss: '失分', score: '分数', const: '定数' }[sort.key] || sort.key;
  return `${name} ${sort.dir === 'asc' ? '升序' : '降序'}`;
}

/* 导出一张卡片需要的数据（和 cardHTML 的判断保持一致） */
function exportItem(chart, score, rank) {
  const hasNotes = Number.isFinite(chart.notes) && chart.notes > 0;
  const hasConst = Number.isFinite(chart.constant) && chart.constant > 0;
  const played = score !== 0;
  const maxed = played && isMaxedScore(chart, score);
  const pm = played && !maxed && isPmScore(score, chart.notes);
  const grade = played ? gradeOf(score) : '';
  const gradeImg = played && !maxed && !pm && GRADE_IMG[grade] ? gradeImgURL(grade) : null;
  const loss = (played && hasConst && hasNotes)
    ? lossOf(chart.constant, score, chart.notes, chart.rc, null, chart.srvNotes) : null;
  /* 服务器异常物量：只在谱面卡片已经 PM / MAX 时展示（见 drawLevelCard），
     普通成绩只影响失分，不再额外标注。 */
  const anomaly = played ? notesAnomaly(chart, score) : 0;
  return {
    chart, score, rank, played, hasNotes, hasConst, maxed, pm, grade, gradeImg, loss, anomaly,
    jacket: jacketUrl(chart.song, chart.rc),
  };
}

function exportLossText(loss) {
  if (loss == null) return '';
  return loss < 10 ? loss.toFixed(1) : String(Math.round(loss));
}

function drawExportCard(ctx, imgs, grades, item, x, y) {
  const { cardW: w, cardH: h } = IMG_EXPORT;
  const pad = 8;
  const chart = item.chart;

  /* ★ MAX 不再描金边（用户明确说导出图里那个黄色框很丑）：
     边框统一成普通细线，只靠金色 MAX 徽章、金色分数和进度条区分。 */
  canvasRoundRect(ctx, x, y, w, h, 10);
  ctx.fillStyle = 'rgba(25, 21, 39, .94)';
  ctx.fill();
  ctx.lineWidth = 1;
  ctx.strokeStyle = item.pm ? 'rgba(255, 172, 212, .42)' : 'rgba(255, 255, 255, .11)';
  ctx.stroke();

  /* 封面（居中裁成正方形） */
  const js = 78;
  const jx = x + pad, jy = y + (h - js) / 2;
  ctx.save();
  canvasRoundRect(ctx, jx, jy, js, js, 7);
  ctx.clip();
  const im = imgs.get(item.jacket);
  if (im && im.width && im.height) {
    const side = Math.min(im.width, im.height);
    ctx.drawImage(im, (im.width - side) / 2, (im.height - side) / 2, side, side, jx, jy, js, js);
  } else {
    ctx.fillStyle = '#241d36';
    ctx.fillRect(jx, jy, js, js);
    ctx.fillStyle = 'rgba(255,255,255,.28)';
    ctx.font = imgFont(22, 400);
    ctx.textAlign = 'center';
    ctx.fillText('♪', jx + js / 2, jy + js / 2 + 9);
    ctx.textAlign = 'left';
  }
  const fade = ctx.createLinearGradient(jx + js * 0.45, 0, jx + js, 0);
  fade.addColorStop(0, 'rgba(18, 15, 30, 0)');
  fade.addColorStop(1, 'rgba(18, 15, 30, .94)');
  ctx.fillStyle = fade;
  ctx.fillRect(jx, jy, js, js);
  ctx.restore();

  /* 名次角标（B50） */
  if (item.rank) {
    const label = '#' + item.rank;
    ctx.font = imgFont(9.5, 600);
    const tw = Math.max(24, ctx.measureText(label).width + 10);
    canvasRoundRect(ctx, jx + 4, jy + 4, tw, 15, 4);
    ctx.fillStyle = item.rank <= 10 ? 'rgba(255, 205, 120, .92)' : 'rgba(10, 8, 18, .78)';
    ctx.fill();
    ctx.fillStyle = item.rank <= 10 ? '#2a1c08' : 'rgba(235, 230, 245, .92)';
    ctx.textAlign = 'center';
    ctx.fillText(label, jx + 4 + tw / 2, jy + 15);
    ctx.textAlign = 'left';
  }

  const bx = jx + js + 10;
  const bw = x + w - 10 - bx;

  /* 曲名 */
  ctx.textBaseline = 'alphabetic';
  ctx.textAlign = 'left';
  ctx.font = imgFont(12.5, 500);
  ctx.fillStyle = '#f3eefb';
  ctx.fillText(textEllipsis(ctx, chartDisplayTitle(chart), bw), bx, y + 26);

  /* 难度 + 定数 */
  ctx.font = imgFont(9.5, 400);
  ctx.fillStyle = 'rgba(196, 190, 212, .82)';
  const diffText = `${rcName(chart)} ${chart.levelLabel != null ? chart.levelLabel : '?'}`;
  const constText = item.hasConst ? `定数 ${chart.constant.toFixed(1)}` : '定数 ?';
  ctx.fillText(textEllipsis(ctx, `${diffText} · ${constText}`, bw), bx, y + 42);

  /* 分数 */
  ctx.font = imgFont(17.5, 600);
  if (item.played) {
    ctx.fillStyle = item.maxed ? '#ffe3a4' : '#ffffff';
    ctx.fillText(fmtScore(normScore(item.score, chart.notes)), bx, y + 70);
  } else {
    ctx.font = imgFont(13, 400);
    ctx.fillStyle = 'rgba(170, 163, 188, .75)';
    ctx.fillText('未游玩', bx, y + 68);
  }

  /* 右上：评级图标 / PM·MAX 标记。
     垂直中心和分数对齐：分数 17.5px、基线 y+70，视觉中心约 y+64。 */
  if (item.gradeImg) {
    const gim = grades ? grades.get(item.gradeImg) : null;
    if (gim && gim.width && gim.height) {
      const gh = 30, gw = gh * gim.width / gim.height;
      /* 评级图已在 loadGradeCanvas 里提亮过一次，这里直接画，不再走 ctx.filter */
      ctx.drawImage(gim, x + w - 10 - gw, y + 49, gw, gh);
    }
  } else if (item.maxed) {
    /* MAX 只用金色文字，不画任何框（和页面上带金色描边的卡片保持区别：
       导出图里用户嫌黄色框难看） */
    ctx.font = imgFont(10.5, 600);
    ctx.fillStyle = '#ffd77a';
    ctx.textAlign = 'right';
    ctx.fillText('MAX', x + w - 10, y + 68);
    ctx.textAlign = 'left';
  } else if (item.pm) {
    const text = 'PM';
    ctx.font = imgFont(10, 600);
    const tw = ctx.measureText(text).width + 12;
    const bh = 18;
    const bx2 = x + w - 10 - tw, by2 = y + 55;
    canvasRoundRect(ctx, bx2, by2, tw, bh, 5);
    ctx.fillStyle = 'rgba(255, 178, 218, .14)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(255, 178, 218, .6)';
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillStyle = '#ffd0e6';
    ctx.textAlign = 'right';
    ctx.fillText(text, x + w - 16, by2 + 13);
    ctx.textAlign = 'left';
  }

  /* 底部：PTT / 失分 */
  if (item.played) {
    ctx.font = imgFont(9.5, 400);
    ctx.fillStyle = 'rgba(178, 172, 198, .9)';
    let foot = '';
    if (item.hasConst) foot += `PTT ${scoreToPtt(chart.constant, item.score, chart.notes).toFixed(2)}`;
    if (item.loss != null) foot += `${foot ? ' · ' : ''}失分 ${exportLossText(item.loss)}`;
    ctx.fillText(textEllipsis(ctx, foot, bw), bx, y + h - 13);

    /* 进度条 */
    if (item.hasNotes) {
      const barW = bw, barY = y + h - 8;
      ctx.fillStyle = 'rgba(255,255,255,.09)';
      ctx.fillRect(bx, barY, barW, 3);
      const ratio = Math.max(0, Math.min(1, normScore(item.score, chart.notes) / maxScoreOf(chart.notes)));
      const bg = ctx.createLinearGradient(bx, 0, bx + barW, 0);
      if (item.maxed) { bg.addColorStop(0, '#ffd77a'); bg.addColorStop(1, '#ffb347'); }
      else if (item.pm) { bg.addColorStop(0, '#ffb8dc'); bg.addColorStop(1, '#a9c8ff'); }
      else { bg.addColorStop(0, '#7aa7ff'); bg.addColorStop(1, '#f0a8cc'); }
      ctx.fillStyle = bg;
      ctx.fillRect(bx, barY, barW * ratio, 3);
    }
  }
}

function drawExportHeader(ctx, W, info) {
  const H = IMG_EXPORT.headerH, M = IMG_EXPORT.pad;
  const g = ctx.createLinearGradient(0, 0, 0, H);
  g.addColorStop(0, '#1b1230');
  g.addColorStop(.55, '#0f0c1b');
  g.addColorStop(1, '#0b0912');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, W, H);

  const rg = ctx.createRadialGradient(W * 0.16, 0, 10, W * 0.16, 20, W * 0.55);
  rg.addColorStop(0, 'rgba(255, 130, 205, .20)');
  rg.addColorStop(1, 'rgba(0, 0, 0, 0)');
  ctx.fillStyle = rg;
  ctx.fillRect(0, 0, W, H);
  const rg2 = ctx.createRadialGradient(W * 0.9, 0, 10, W * 0.9, 10, W * 0.42);
  rg2.addColorStop(0, 'rgba(90, 150, 255, .16)');
  rg2.addColorStop(1, 'rgba(0, 0, 0, 0)');
  ctx.fillStyle = rg2;
  ctx.fillRect(0, 0, W, H);

  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 0, W, H);
  ctx.clip();
  ctx.strokeStyle = 'rgba(255,255,255,.025)';
  ctx.lineWidth = 2;
  for (let sx = -H; sx < W; sx += 14) {
    ctx.beginPath();
    ctx.moveTo(sx, H);
    ctx.lineTo(sx + H, 0);
    ctx.stroke();
  }
  ctx.restore();

  ctx.textBaseline = 'alphabetic';
  ctx.textAlign = 'left';
  ctx.fillStyle = 'rgba(255,255,255,.55)';
  ctx.font = imgFont(11, 500);
  ctx.fillText('ARCAEA · 查分台', M, 34);

  ctx.fillStyle = '#ffffff';
  ctx.font = imgFont(30, 600);
  ctx.fillText(textEllipsis(ctx, info.name, W - 520), M, 80);

  ctx.textAlign = 'right';
  ctx.fillStyle = 'rgba(255,255,255,.45)';
  ctx.font = imgFont(10, 600);
  ctx.fillText('POTENTIAL', W - M, 44);
  ctx.fillStyle = '#f6efff';
  ctx.font = imgFont(42, 600);
  ctx.fillText(info.ptt, W - M, 84);

  ctx.textAlign = 'left';
  ctx.font = imgFont(10.5, 400);
  ctx.fillStyle = 'rgba(214, 207, 230, .72)';
  ctx.fillText(info.stats, M, 116);

  ctx.font = imgFont(20, 600);
  ctx.fillStyle = '#ffe9f4';
  ctx.fillText(info.title, M, 158);

  ctx.textAlign = 'right';
  ctx.font = imgFont(10.5, 400);
  ctx.fillStyle = 'rgba(190, 183, 210, .78)';
  ctx.fillText(info.subtitle || '', W - M, 156);

  ctx.strokeStyle = 'rgba(255,255,255,.08)';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(M, H - 13);
  ctx.lineTo(W - M, H - 13);
  ctx.stroke();
}

function drawExportFooter(ctx, W, H, info) {
  const M = IMG_EXPORT.pad;
  ctx.fillStyle = 'rgba(0, 0, 0, .35)';
  ctx.fillRect(0, H - IMG_EXPORT.footerH, W, IMG_EXPORT.footerH);
  ctx.textAlign = 'left';
  ctx.font = imgFont(10, 400);
  ctx.fillStyle = 'rgba(170, 163, 190, .62)';
  ctx.fillText('由 Arcaea 查分台生成', M, H - 21);
  ctx.textAlign = 'right';
  ctx.fillStyle = 'rgba(170, 163, 190, .5)';
  ctx.fillText(`${exportStamp()} · ${info.title}`, W - M, H - 21);
}

async function ensureExportFonts() {
  /* 页面字体（Exo）是 @font-face 现载的：不等字体就绪，画布会退回系统字体 */
  if (!document.fonts || !document.fonts.load) return;
  await Promise.all([300, 400, 500, 600].map((w) =>
    document.fonts.load(`${w} 16px Exo`).catch(() => null)));
}

/* ---------------- 玩家 Best 图（BEST 50 / MAX 50 / PM 50） ----------------
   参照 yurisaki Player Bests 的紧凑排版：5 列 × 最多 10 行的一张横图，
   头像、名字、PTT、TOP10/TOP50 均值都在图头，整张图一屏装得下，
   不再是一张需要上下滚动才能看完的长网页。 */
const BEST_IMG = {
  W: 1045, pad: 32, headerH: 236, footerH: 42, bodyGap: 14,
  cols: 5, cardW: 189, cardH: 62, gapX: 9, gapY: 6,
  diffCorner: 22,          // 曲绘右下角难度色三角的直角边长
  scale: 1.75, maxPixels: 3.3e6,
};

function playerBestAverages() {
  const b = (state.player.best50 || []);
  const avg = (arr) => (arr.length ? arr.reduce((s, x) => s + (x.ptt || 0), 0) / arr.length : 0);
  return { top10: avg(b.slice(0, 10)), top50: avg(b.slice(0, 50)) };
}

function drawCoverImage(ctx, im, x, y, w, h) {
  if (!im || !im.width || !im.height) return false;
  const s = Math.max(w / im.width, h / im.height);
  const sw = w / s, sh = h / s;
  ctx.drawImage(im, (im.width - sw) / 2, (im.height - sh) / 2, sw, sh, x, y, w, h);
  return true;
}

function drawBestHeader(ctx, W, opts, imgs) {
  const H = BEST_IMG.headerH, M = BEST_IMG.pad;
  const p = state.player;

  ctx.fillStyle = '#0b0912';
  ctx.fillRect(0, 0, W, H);

  /* 背景用第一名封面铺满再压暗（和参考图的角色背景同一个思路） */
  const cover = opts.coverJacket ? imgs.get(opts.coverJacket) : null;
  if (cover) {
    ctx.save();
    ctx.globalAlpha = .62;
    drawCoverImage(ctx, cover, 0, 0, W, H);
    ctx.restore();
  }
  const shadeY = ctx.createLinearGradient(0, 0, 0, H);
  shadeY.addColorStop(0, 'rgba(9,7,15,.34)');
  shadeY.addColorStop(.55, 'rgba(9,7,15,.74)');
  shadeY.addColorStop(1, '#0b0912');
  ctx.fillStyle = shadeY;
  ctx.fillRect(0, 0, W, H);
  const shadeX = ctx.createLinearGradient(0, 0, W, 0);
  shadeX.addColorStop(0, 'rgba(8,6,14,.80)');
  shadeX.addColorStop(.55, 'rgba(8,6,14,.34)');
  shadeX.addColorStop(1, 'rgba(8,6,14,.10)');
  ctx.fillStyle = shadeX;
  ctx.fillRect(0, 0, W, H);

  ctx.textAlign = 'left';
  ctx.fillStyle = 'rgba(255,255,255,.55)';
  ctx.font = imgFont(9, 500);
  ctx.fillText('ARCAEA · 查分台', M, 28);
  ctx.fillStyle = '#fff';
  ctx.font = imgFont(28, 600);
  ctx.fillText(opts.title, M, 64);

  /* 玩家：头像 + 名字 + 数据来源 */
  const av = 40, ax = M, ay = 90;
  canvasRoundRect(ctx, ax, ay, av, av, 9);
  ctx.fillStyle = 'rgba(255,255,255,.10)';
  ctx.fill();
  ctx.strokeStyle = 'rgba(255,255,255,.22)';
  ctx.lineWidth = 1;
  ctx.stroke();
  const name = currentExportName();
  ctx.fillStyle = '#fff';
  ctx.font = imgFont(17, 600);
  ctx.textAlign = 'center';
  ctx.fillText((name || '?').slice(0, 1).toUpperCase(), ax + av / 2, ay + av / 2 + 6);
  ctx.textAlign = 'left';

  ctx.font = imgFont(18, 600);
  ctx.fillStyle = '#fff';
  ctx.fillText(textEllipsis(ctx, name, 300), ax + av + 12, ay + 20);
  ctx.font = imgFont(9, 400);
  ctx.fillStyle = 'rgba(200,193,218,.72)';
  const srcLabel = state.demoMode ? '示例数据' : (activeSlot ? slotLabel(activeSlot) : '本地存档');
  ctx.fillText(srcLabel, ax + av + 12, ay + 36);

  /* PTT 大号 */
  ctx.font = imgFont(26, 600);
  ctx.fillStyle = '#f6efff';
  ctx.fillText(p.total ? p.total.toFixed(3) : '0.000', M, 176);
  ctx.font = imgFont(8.5, 500);
  ctx.fillStyle = 'rgba(200,193,218,.6)';
  ctx.fillText('POTENTIAL', M, 192);

  /* 右列统计 */
  const stats = playerBestAverages();
  const rx = W - M;
  ctx.textAlign = 'right';
  ctx.font = imgFont(9, 500);
  ctx.fillStyle = 'rgba(200,193,218,.65)';
  ctx.fillText('BEST TOP10 AVG', rx, 44);
  ctx.font = imgFont(18, 600);
  ctx.fillStyle = '#fff';
  ctx.fillText(stats.top10 ? stats.top10.toFixed(3) : '—', rx, 64);

  ctx.font = imgFont(9, 500);
  ctx.fillStyle = 'rgba(200,193,218,.65)';
  ctx.fillText('BEST TOP50 AVG', rx, 92);
  ctx.font = imgFont(18, 600);
  ctx.fillStyle = '#fff';
  ctx.fillText(stats.top50 ? stats.top50.toFixed(3) : '—', rx, 112);

  const maxTxt = p.pmMax != null ? p.pmMax : '—';
  const acc = p.avgAcc ? (p.avgAcc * 100).toFixed(3) + '%' : '—';
  ctx.font = imgFont(9, 400);
  ctx.fillStyle = 'rgba(205,198,222,.8)';
  ctx.fillText(`已游玩 ${p.played.length} · PM ${p.pm} · MAX ${maxTxt} · 平均准度 ${acc}`, rx, 142);

  if (opts.subtitle) {
    ctx.font = imgFont(9, 400);
    ctx.fillStyle = 'rgba(205,198,222,.7)';
    ctx.fillText(opts.subtitle, rx, 163);
  }

  ctx.strokeStyle = 'rgba(255,255,255,.09)';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(M, H - 12);
  ctx.lineTo(W - M, H - 12);
  ctx.stroke();
}

/* 曲名最多两行：一行放得下就直接一行；放不下时尽量让两行长度均衡，
   不要出现第一行塞满、第二行只剩一个字的断法。第二行仍超长再截断。 */
function wrapTitleLines(ctx, text, maxW) {
  const s = String(text == null ? '' : text);
  if (!s) return ['', ''];
  if (ctx.measureText(s).width <= maxW) return [s, ''];
  let lo = 0, hi = s.length;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (ctx.measureText(s.slice(0, mid)).width <= maxW) lo = mid; else hi = mid - 1;
  }
  const cutMax = Math.max(1, Math.min(lo, s.length - 1));
  /* 两行都放得下时取接近中间的位置；实在一行装不下才用最大可容纳宽度 */
  let cut = Math.min(cutMax, Math.ceil(s.length / 2));
  if (s.length > cutMax * 2) cut = cutMax;
  /* 英文优先在空格处断，避免把单词劈开 */
  const space = s.lastIndexOf(' ', cut);
  if (space > 0 && space >= Math.floor(cut * 0.6)) cut = space;
  const line1 = s.slice(0, cut).trim();
  const line2 = textEllipsis(ctx, s.slice(cut).trim(), maxW);
  return [line1, line2];
}

function drawBestCard(ctx, imgs, grades, item, x, y) {
  const { cardW: w, cardH: h } = BEST_IMG;
  const chart = item.chart;

  canvasRoundRect(ctx, x, y, w, h, 6);
  ctx.fillStyle = 'rgba(22,18,34,.93)';
  ctx.fill();
  ctx.lineWidth = 1;
  /* 统一普通细边，不描金框（金色只用在 MAX 文字 / 分数 / 进度条上） */
  ctx.strokeStyle = 'rgba(255,255,255,.09)';
  ctx.stroke();

  /* 封面 */
  const js = 42, jx = x + 6, jy = y + 10;
  ctx.save();
  canvasRoundRect(ctx, jx, jy, js, js, 4);
  ctx.clip();
  const im = imgs.get(item.jacket);
  if (im && im.width && im.height) {
    const side = Math.min(im.width, im.height);
    ctx.drawImage(im, (im.width - side) / 2, (im.height - side) / 2, side, side, jx, jy, js, js);
  } else {
    ctx.fillStyle = '#241d36';
    ctx.fillRect(jx, jy, js, js);
  }
  ctx.restore();

  ctx.textAlign = 'left';
  ctx.textBaseline = 'alphabetic';
  const bx = jx + js + 7;
  const maxW = x + w - 26 - bx;

  /* 曲名最多两行，不再为了塞下一行把卡片撑宽 */
  ctx.font = imgFont(9.5, 500);
  ctx.fillStyle = '#f2eefb';
  const [title1, title2] = wrapTitleLines(ctx, chartDisplayTitle(chart), maxW);
  ctx.fillText(title1, bx, y + 17);
  if (title2) ctx.fillText(title2, bx, y + 29);

  ctx.font = imgFont(13, 600);
  ctx.fillStyle = item.maxed ? '#ffe3a4' : '#ffffff';
  ctx.fillText(item.played ? fmtScore(normScore(item.score, chart.notes)) : '未游玩', bx, y + 45);

  ctx.font = imgFont(7.5, 400);
  ctx.fillStyle = 'rgba(192,185,212,.85)';
  let meta = '';
  if (item.played && item.hasConst) meta += `PTT ${scoreToPtt(chart.constant, item.score, chart.notes).toFixed(2)}`;
  if (item.hasConst) meta += `${meta ? ' · ' : ''}定数 ${chart.constant.toFixed(1)}`;
  if (item.loss != null && item.loss > 0) meta += ` · 失分 ${exportLossText(item.loss)}`;
  if (meta) ctx.fillText(textEllipsis(ctx, meta, maxW), bx, y + 56);

  /* 名次 */
  if (item.rank) {
    ctx.font = imgFont(8.5, 600);
    ctx.fillStyle = item.rank <= 10 ? '#ffd77a' : 'rgba(205,198,222,.8)';
    ctx.textAlign = 'right';
    ctx.fillText('#' + item.rank, x + w - 6, y + 13);
    ctx.textAlign = 'left';
  }

  /* 右下角难度色三角：先画，后面的评级图标 / MAX / PM 字压在它上面，
     角标放大后也不会把评级图标盖掉。 */
  drawDiffCorner(ctx, chart, x, y, w, h, BEST_IMG.diffCorner, 7);

  /* 右下角：评级图标 / MAX / PM。
     B50 图的卡片只有 189×62，原来评级图标 12px 太小，和曲线/分数挤在一起；
     放大到 20px，并把 MAX/PM 文字同步放大，保证缩略图里也能看清。 */
  const gr = item.gradeImg ? grades.get(item.gradeImg) : null;
  if (gr && gr.width) {
    const gh = 20, gw = (gh * gr.width) / gr.height;
    ctx.drawImage(gr, x + w - 6 - gw, y + 28, gw, gh);
  } else if (item.maxed || item.pm) {
    ctx.font = imgFont(10, 600);
    ctx.fillStyle = item.maxed ? '#ffd77a' : '#ffb8dc';
    ctx.textAlign = 'right';
    ctx.fillText(item.maxed ? 'MAX' : 'PM', x + w - 6, y + 47);
    ctx.textAlign = 'left';
  }

  /* 底部进度条 */
  if (item.played && item.hasNotes) {
    const ratio = Math.max(0, Math.min(1, normScore(item.score, chart.notes) / maxScoreOf(chart.notes)));
    ctx.fillStyle = item.maxed ? '#ffd77a' : (item.pm ? '#f0a8cc' : '#8fb4ff');
    ctx.fillRect(x + 6, y + h - 3, (w - 12) * ratio, 2);
  }
}

function drawBestFooter(ctx, W, H) {
  const M = BEST_IMG.pad;
  ctx.textAlign = 'left';
  ctx.font = imgFont(9, 400);
  ctx.fillStyle = 'rgba(170,163,190,.55)';
  ctx.fillText(exportStamp(), M, H - 17);
  ctx.textAlign = 'right';
  ctx.fillStyle = 'rgba(170,163,190,.55)';
  ctx.fillText('Generated by Arcaea 查分台 · 本地生成', W - M, H - 17);
}

async function renderPlayerBestsImage(opts) {
  const IMG = BEST_IMG;
  const items = opts.items || [];
  await ensureExportFonts();

  const jackets = Array.from(new Set(items.map((it) => it.jacket).filter(Boolean)));
  const gradeUrls = Array.from(new Set(items.map((it) => it.gradeImg).filter(Boolean)));
  const imgs = new Map();
  const grades = new Map();
  await Promise.all([
    ...jackets.map(async (u) => imgs.set(u, await loadExportImage(u))),
    ...gradeUrls.map(async (u) => grades.set(u, await loadGradeCanvas(u))),
  ]);

  const rows = Math.max(1, Math.ceil(items.length / IMG.cols));
  const bodyTop = IMG.headerH + IMG.bodyGap;
  const W = IMG.W;
  const H = bodyTop + rows * IMG.cardH + (rows - 1) * IMG.gapY + IMG.footerH;

  const S = Math.min(IMG.scale, Math.sqrt(IMG.maxPixels / (W * H)));
  const cv = document.createElement('canvas');
  cv.width = Math.round(W * S);
  cv.height = Math.round(H * S);
  const ctx = cv.getContext('2d');
  ctx.scale(S, S);

  ctx.fillStyle = '#0b0912';
  ctx.fillRect(0, 0, W, H);

  drawBestHeader(ctx, W, {
    title: opts.title,
    subtitle: opts.subtitle,
    coverJacket: items[0] && items[0].jacket,
  }, imgs);

  for (let i = 0; i < items.length; i++) {
    const col = i % IMG.cols;
    const row = Math.floor(i / IMG.cols);
    const x = IMG.pad + col * (IMG.cardW + IMG.gapX);
    const y = bodyTop + row * (IMG.cardH + IMG.gapY);
    drawBestCard(ctx, imgs, grades, items[i], x, y);
  }

  drawBestFooter(ctx, W, H);

  return encodeCanvasPng(cv);
}

/* ---------------- 按等级成绩单（竖版小卡 + 曲绘在上 + 定数分层） ----------------
   照 yurisaki 的 Player Achievements 排版：每个定数一组，左边大定数标签，
   右边一个带边框的面板包住该定数的所有卡片；组按定数降序排列。
   卡片本身沿用「曲绘在上、曲名两行、分数在下」的样式。 */
const LEVEL_IMG = {
  pad: 32,
  cw: 112,       // 卡宽 = 曲绘边长
  cardH: 150,    // 曲绘 112 + 分数区 38（失分改到封面右下角，不再占文字行）
  gap: 8,
  headerH: 200, footerH: 52,
  cols: 9,       // 每行 9 张（用户要求）
  labelW: 96,    // 左侧大定数标签宽度
  colGap: 16,    // 标签到面板的距离
  panelPad: 12,  // 面板内边距
  panelGap: 26,  // 组与组之间的距离
  panelRadius: 18,
  diffCorner: 34,  // 曲绘右下角难度色三角的直角边长（失分数字写在上面）
  /* 1.5× 超采样：文字边缘比 1× 清楚，同时避免 2× 的 20MB 大图。
     maxPixels 留足余量，保证大图也能到 1.5×；maxBytes 是 QQ 12MB 上限，
     实际压到 11.2MiB，留出上传余量。 */
  scale: 1.5,
  maxPixels: 2.4e7,
  maxBytes: 11.2 * 1024 * 1024,
};

/* 按定数把已游玩谱面分组；组顺序固定为定数降序，未收录定数排最后。
   组内顺序沿用 items 的现有顺序（PM 按准度、其余按分数）。 */
function groupLevelItems(items) {
  const map = new Map();
  items.forEach((it) => {
    const c = it.chart.constant;
    const hasConst = Number.isFinite(c) && c > 0;
    const key = hasConst ? c.toFixed(1) : '?';
    if (!map.has(key)) {
      map.set(key, {
        constant: hasConst ? Number(c.toFixed(1)) : null,
        label: hasConst ? Number(c.toFixed(1)).toFixed(1) : '?',
        items: [],
      });
    }
    map.get(key).items.push(it);
  });
  const groups = Array.from(map.values());
  groups.sort((a, b) => {
    if (a.constant == null && b.constant == null) return 0;
    if (a.constant == null) return 1;
    if (b.constant == null) return -1;
    return b.constant - a.constant;
  });
  return groups;
}

function levelItemAcc(item) {
  const n = item.chart.notes;
  if (!item.played || !(n > 0)) return 0;
  return normScore(item.score, n) / maxScoreOf(n);
}

function drawLevelCard(ctx, imgs, item, x, y) {
  const { cw, cardH } = LEVEL_IMG;
  const chart = item.chart;

  canvasRoundRect(ctx, x, y, cw, cardH, 8);
  ctx.fillStyle = 'rgba(23, 19, 36, .94)';
  ctx.fill();
  ctx.lineWidth = 1;
  ctx.strokeStyle = item.maxed ? 'rgba(255,215,122,.34)'
    : item.pm ? 'rgba(255,178,218,.30)' : 'rgba(255,255,255,.09)';
  ctx.stroke();

  /* 曲绘在上（正方形，圆角裁切） */
  ctx.save();
  canvasRoundRect(ctx, x, y, cw, cw, 8);
  ctx.clip();
  const im = imgs.get(item.jacket);
  if (im && im.width && im.height) {
    const side = Math.min(im.width, im.height);
    ctx.drawImage(im, (im.width - side) / 2, (im.height - side) / 2, side, side, x, y, cw, cw);
  } else {
    ctx.fillStyle = '#241d36';
    ctx.fillRect(x, y, cw, cw);
    ctx.fillStyle = 'rgba(255,255,255,.25)';
    ctx.font = imgFont(20, 400);
    ctx.textAlign = 'center';
    ctx.fillText('♪', x + cw / 2, y + cw / 2 + 7);
    ctx.textAlign = 'left';
  }
  ctx.restore();

  /* 难度角标放在曲绘右下角，失分数字直接写在角标上（不再单独占一行）。
     角标先画，再把数字压在上面；深色描边保证在绿色/蓝色牌面上也能看清。
     角标放大后同步放大失分数字，避免大三角上顶着一行小字。 */
  drawDiffCorner(ctx, chart, x, y, cw, cw, LEVEL_IMG.diffCorner, 8);
  if (item.loss != null) {
    const lossText = exportLossText(item.loss);
    ctx.textAlign = 'right';
    ctx.textBaseline = 'alphabetic';
    let fs = 11;
    ctx.font = imgFont(fs, 700);
    const maxLossW = 24;
    while (ctx.measureText(lossText).width > maxLossW && fs > 8.5) {
      fs -= 0.5;
      ctx.font = imgFont(fs, 700);
    }
    const tx = x + cw - 5, ty = y + cw - 5;
    ctx.lineWidth = 3;
    ctx.strokeStyle = 'rgba(9, 7, 15, .62)';
    ctx.strokeText(lossText, tx, ty);
    ctx.fillStyle = 'rgba(255, 255, 255, .96)';
    ctx.fillText(lossText, tx, ty);
    ctx.textAlign = 'left';
  }

  /* 简化卡片不再显示曲名：封面本身足够辨识，把省下的空间留给分数。
     分数：MAX / MAX-xx / 普通分数；异常物量紧跟在 PM/MAX 分数右侧。 */
  ctx.textAlign = 'left';
  ctx.textBaseline = 'alphabetic';
  const score = normScore(item.score, chart.notes);
  const scoreBaseline = y + cw + 30;
  ctx.font = imgFont(16, 600);
  const scoreText = item.maxed ? 'MAX'
    : item.pm ? `MAX-${Math.max(0, Math.round(maxScoreOf(chart.notes) - score))}`
      : fmtScore(score);
  ctx.fillStyle = item.maxed ? '#ffe3a4' : (item.pm ? '#ffd0e6' : '#ffffff');
  ctx.fillText(scoreText, x + 6, scoreBaseline);

  if (item.anomaly > 0 && (item.maxed || item.pm)) {
    /* 和 MAX-xx 同一行；空间不够时压缩异常文字字号，优先保证不截断。 */
    const scoreW = ctx.measureText(scoreText).width;
    let anomalyText = `异常 +${item.anomaly}`;
    let anomalyFont = 8.5;
    const maxAnomalyW = cw - 12 - scoreW - 5;
    ctx.font = imgFont(anomalyFont, 500);
    while (ctx.measureText(anomalyText).width > maxAnomalyW && anomalyFont > 7) {
      anomalyFont -= 0.5;
      ctx.font = imgFont(anomalyFont, 500);
    }
    if (ctx.measureText(anomalyText).width > maxAnomalyW) {
      anomalyText = `+${item.anomaly}`;
    }
    ctx.fillStyle = 'rgba(255, 255, 255, .72)';
    ctx.fillText(anomalyText, x + 6 + scoreW + 5, scoreBaseline);
  }

  }

async function renderLevelSheetImage(opts) {
  const { items, title, subtitle, name, ptt, stats } = opts;
  await ensureExportFonts();
  const IMG = LEVEL_IMG;
  const cardH = IMG.cardH;
  const cols = IMG.cols;
  const panelX = IMG.pad + IMG.labelW + IMG.colGap;
  const panelW = IMG.panelPad * 2 + cols * IMG.cw + (cols - 1) * IMG.gap;
  const W = panelX + panelW + IMG.pad;

  const groups = groupLevelItems(items);
  groups.forEach((g) => {
    g.rows = Math.max(1, Math.ceil(g.items.length / cols));
    g.panelH = IMG.panelPad * 2 + g.rows * cardH + (g.rows - 1) * IMG.gap;
  });
  const groupsH = groups.reduce((sum, g) => sum + g.panelH, 0)
    + Math.max(0, groups.length - 1) * IMG.panelGap;
  const H = IMG.headerH + 14 + groupsH + 14 + IMG.footerH;

  const jackets = Array.from(new Set(items.map((it) => it.jacket).filter(Boolean)));
  const imgs = new Map();
  await Promise.all(jackets.map(async (u) => imgs.set(u, await loadExportImage(u))));

  const S = Math.min(IMG.scale, Math.sqrt(IMG.maxPixels / (W * H)));
  const cv = document.createElement('canvas');
  cv.width = Math.max(1, Math.round(W * S));
  cv.height = Math.max(1, Math.round(H * S));
  const ctx = cv.getContext('2d');
  ctx.scale(S, S);

  ctx.fillStyle = '#0b0912';
  ctx.fillRect(0, 0, W, H);
  const bodyG = ctx.createLinearGradient(0, IMG.headerH, 0, H);
  bodyG.addColorStop(0, '#0c0a14');
  bodyG.addColorStop(1, '#120e1d');
  ctx.fillStyle = bodyG;
  ctx.fillRect(0, IMG.headerH, W, H - IMG.headerH);

  drawExportHeader(ctx, W, { name, ptt, stats, title, subtitle });

  let y = IMG.headerH + 14;
  groups.forEach((g) => {
    /* 左侧：定数大标签 */
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = 'rgba(240, 168, 204, .78)';
    ctx.fillRect(IMG.pad, y + 10, 26, 2);
    ctx.fillStyle = 'rgba(214, 207, 230, .58)';
    ctx.font = imgFont(9, 500);
    ctx.fillText('定数', IMG.pad, y + 31);
    ctx.fillStyle = '#f7f1ff';
    ctx.font = imgFont(44, 300);
    ctx.fillText(g.label, IMG.pad, y + 74);
    ctx.fillStyle = 'rgba(214, 207, 230, .52)';
    ctx.font = imgFont(10, 400);
    ctx.fillText(`${g.items.length} 张`, IMG.pad, y + 94);

    /* 右侧：包住整组卡片的面板 */
    ctx.save();
    canvasRoundRect(ctx, panelX, y, panelW, g.panelH, IMG.panelRadius);
    const pg = ctx.createLinearGradient(0, y, 0, y + g.panelH);
    pg.addColorStop(0, 'rgba(255,255,255,.055)');
    pg.addColorStop(.48, 'rgba(255,255,255,.022)');
    pg.addColorStop(1, 'rgba(255,255,255,.012)');
    ctx.fillStyle = pg;
    ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,.085)';
    ctx.lineWidth = 1;
    ctx.stroke();
    /* 顶部内高光，让面板有一点厚度 */
    ctx.beginPath();
    ctx.moveTo(panelX + 18, y + 1);
    ctx.lineTo(panelX + panelW - 18, y + 1);
    ctx.strokeStyle = 'rgba(255,255,255,.06)';
    ctx.stroke();
    ctx.restore();

    g.items.forEach((it, i) => {
      const col = i % cols;
      const row = Math.floor(i / cols);
      const x = panelX + IMG.panelPad + col * (IMG.cw + IMG.gap);
      const cy = y + IMG.panelPad + row * (cardH + IMG.gap);
      drawLevelCard(ctx, imgs, it, x, cy);
    });

    y += g.panelH + IMG.panelGap;
  });

  drawExportFooter(ctx, W, H, { title });
  return encodeCanvasPngUnder(cv, LEVEL_IMG.maxBytes);
}

async function renderChartsImage(opts) {
  const { groups, title, subtitle, name, ptt, stats } = opts;
  const IMG = IMG_EXPORT;
  await ensureExportFonts();
  const items = [];
  groups.forEach((g) => g.items.forEach((it) => items.push(it)));

  /* 预载所有封面 / 评级图（评级图已提前提亮成 canvas） */
  const jackets = Array.from(new Set(items.map((it) => it.jacket).filter(Boolean)));
  const gradeUrls = Array.from(new Set(items.map((it) => it.gradeImg).filter(Boolean)));
  const imgs = new Map();
  const grades = new Map();
  await Promise.all([
    ...jackets.map(async (u) => imgs.set(u, await loadExportImage(u))),
    ...gradeUrls.map(async (u) => grades.set(u, await loadGradeCanvas(u))),
  ]);

  const W = IMG.pad * 2 + IMG.cols * IMG.cardW + (IMG.cols - 1) * IMG.gapX;
  let contentTop = IMG.headerH + 10;
  let y = contentTop;
  const positions = [];
  for (const g of groups) {
    const rows = Math.max(1, Math.ceil(g.items.length / IMG.cols));
    positions.push({ group: g, y, rows });
    y += 44 + rows * IMG.cardH + (rows - 1) * IMG.gapY + 24;
  }
  const H = y + IMG.footerH;

  let S = Math.min(2, Math.sqrt(IMG.maxPixels / (W * H)));
  S = Math.max(0.8, S);
  S = Math.min(S, IMG.maxSide / Math.max(W, H));
  S = Math.floor(S * 100) / 100;

  const cv = document.createElement('canvas');
  cv.width = Math.max(1, Math.round(W * S));
  cv.height = Math.max(1, Math.round(H * S));
  const ctx = cv.getContext('2d');
  ctx.scale(S, S);

  ctx.fillStyle = '#0b0912';
  ctx.fillRect(0, 0, W, H);
  const bodyG = ctx.createLinearGradient(0, IMG.headerH, 0, H);
  bodyG.addColorStop(0, '#0c0a14');
  bodyG.addColorStop(1, '#120e1d');
  ctx.fillStyle = bodyG;
  ctx.fillRect(0, IMG.headerH, W, H - IMG.headerH);

  drawExportHeader(ctx, W, { name, ptt, stats, title, subtitle });

  for (const pos of positions) {
    const { group, y: gy, rows } = pos;
    ctx.textAlign = 'left';
    ctx.font = imgFont(24, 600);
    ctx.fillStyle = '#ffffff';
    ctx.fillText(group.label, IMG.pad, gy + 32);
    ctx.textAlign = 'right';
    ctx.font = imgFont(10.5, 400);
    ctx.fillStyle = 'rgba(198, 191, 216, .78)';
    ctx.fillText(`${group.items.length} 张`, W - IMG.pad, gy + 30);
    ctx.strokeStyle = 'rgba(255,255,255,.07)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(IMG.pad, gy + 42);
    ctx.lineTo(W - IMG.pad, gy + 42);
    ctx.stroke();

    const cardsTop = gy + 44 + 6;
    for (let i = 0; i < group.items.length; i++) {
      const col = i % IMG.cols;
      const row = Math.floor(i / IMG.cols);
      const cx = IMG.pad + col * (IMG.cardW + IMG.gapX);
      const cy = cardsTop + row * (IMG.cardH + IMG.gapY);
      drawExportCard(ctx, imgs, grades, group.items[i], cx, cy);
    }
  }

  drawExportFooter(ctx, W, H, { title });

  return encodeCanvasPng(cv);
}

/* ---------------- 图片预览层 ----------------
   导出图不在点击时直接下载：先生成、挂在页面里预览。
   预览默认把整张图 fit 进可视区（不出现滚动条），并支持：
   +/- 按钮、适应屏幕、1:1、滚轮缩放、按住拖动查看。 */
const previewState = { token: null, url: null, filename: '', view: null, drag: null };
const PREVIEW_MARGIN = 18;

function previewClamp(n, lo, hi) {
  return Math.min(hi, Math.max(lo, n));
}

function previewApply() {
  const v = previewState.view;
  const stage = $('#ip-stage');
  const img = $('#ip-img');
  if (!v || !stage || !img) return;
  const rect = stage.getBoundingClientRect();
  const maxX = Math.max(0, (v.natW * v.scale - rect.width) / 2);
  const maxY = Math.max(0, (v.natH * v.scale - rect.height) / 2);
  v.x = previewClamp(v.x, -maxX, maxX);
  v.y = previewClamp(v.y, -maxY, maxY);
  img.style.transform = `translate3d(${v.x}px, ${v.y}px, 0) scale(${v.scale})`;
  const label = $('#ip-zoom-label');
  if (label) label.textContent = Math.round(v.scale * 100) + '%';
}

/* 整张图 fit 进预览区：不放大超过原图（小图 100%），大图取宽/高比例较小者。 */
function previewFitImage(img) {
  if (!img || !img.naturalWidth || !img.naturalHeight) return null;
  const stage = $('#ip-stage');
  if (!stage) return null;
  const rect = stage.getBoundingClientRect();
  if (rect.width < 10 || rect.height < 10) return null;
  const innerW = Math.max(1, rect.width - PREVIEW_MARGIN * 2);
  const innerH = Math.max(1, rect.height - PREVIEW_MARGIN * 2);
  const fit = Math.min(1, innerW / img.naturalWidth, innerH / img.naturalHeight);
  previewState.view = {
    natW: img.naturalWidth,
    natH: img.naturalHeight,
    fitScale: fit,
    minScale: fit,
    maxScale: Math.max(2, fit * 8),
    scale: fit,
    x: 0,
    y: 0,
  };
  img.style.width = img.naturalWidth + 'px';
  img.style.height = img.naturalHeight + 'px';
  previewApply();
  return previewState.view;
}

/* 以屏幕坐标 anchor 为中心缩放；不传 anchor 就以预览区中心缩放。 */
function previewSetScale(nextScale, anchor) {
  const v = previewState.view;
  const stage = $('#ip-stage');
  if (!v || !stage) return;
  const next = previewClamp(nextScale, v.minScale, v.maxScale);
  if (Math.abs(next - v.scale) < 1e-5) return;
  const rect = stage.getBoundingClientRect();
  const ax = anchor ? anchor.x - rect.left - rect.width / 2 : 0;
  const ay = anchor ? anchor.y - rect.top - rect.height / 2 : 0;
  const ix = (ax - v.x) / v.scale;
  const iy = (ay - v.y) / v.scale;
  v.scale = next;
  v.x = ax - ix * next;
  v.y = ay - iy * next;
  previewApply();
}

/* 窗口尺寸变化：若用户仍在整图模式就重新 fit，已经放大/拖动则保留当前倍率。 */
function previewRefitOnResize() {
  const v = previewState.view;
  const img = $('#ip-img');
  const stage = $('#ip-stage');
  if (!v || !img || !stage || !img.naturalWidth) return;
  const rect = stage.getBoundingClientRect();
  if (rect.width < 10 || rect.height < 10) return;
  const fit = Math.min(1,
    Math.max(1, rect.width - PREVIEW_MARGIN * 2) / img.naturalWidth,
    Math.max(1, rect.height - PREVIEW_MARGIN * 2) / img.naturalHeight);
  const wasFit = Math.abs(v.scale - v.fitScale) < 1e-4;
  v.fitScale = fit;
  v.minScale = fit;
  v.maxScale = Math.max(2, fit * 8);
  if (wasFit) {
    v.scale = fit;
    v.x = 0;
    v.y = 0;
  } else {
    v.scale = previewClamp(v.scale, v.minScale, v.maxScale);
  }
  previewApply();
}

function openImagePreview(title) {
  const overlay = $('#imgpreview');
  if (!overlay) return null;
  closeImagePreview();
  const token = 'p' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  previewState.token = token;
  overlay.hidden = false;
  overlay.classList.add('show');
  document.documentElement.classList.add('no-scroll');
  document.body.classList.add('no-scroll');
  $('#ip-title').textContent = `图片预览 · ${title}`;
  $('#ip-sub').textContent = '正在生成图片…';
  $('#ip-loading').hidden = false;
  $('#ip-error').hidden = true;
  const img = $('#ip-img');
  img.hidden = true;
  img.removeAttribute('src');
  img.style.width = '';
  img.style.height = '';
  img.style.transform = '';
  img.style.visibility = '';
  img.onload = null;
  const bar = $('#ip-zoom-bar');
  if (bar) bar.hidden = true;
  const stage = $('#ip-stage');
  if (stage) stage.classList.remove('is-dragging');
  const dl = $('#ip-download');
  if (dl) dl.disabled = true;
  return token;
}

function showImagePreview(token, blob, filename) {
  if (!previewState.token || previewState.token !== token) return;
  if (previewState.url) URL.revokeObjectURL(previewState.url);
  const url = URL.createObjectURL(blob);
  previewState.url = url;
  previewState.filename = filename;
  const img = $('#ip-img');
  img.onload = () => {
    if (previewState.token !== token) return;
    const mb = blob.size / 1048576;
    const sub = $('#ip-sub');
    if (sub) {
      sub.textContent = `${img.naturalWidth} × ${img.naturalHeight} · ${mb.toFixed(2)} MB · 滚轮缩放 / 拖动查看`;
    }
    const bar = $('#ip-zoom-bar');
    if (bar) bar.hidden = false;
    /* 工具条出现后同步计算 fit 尺寸；算好之前保持不可见，避免大图闪一下。
       这里不再延后到 rAF，避免用户已经点了缩放后又被延迟的首次 fit 覆盖。 */
    previewFitImage(img);
    img.style.visibility = 'visible';
  };
  img.src = url;
  img.alt = filename;
  img.style.visibility = 'hidden';
  img.hidden = false;
  $('#ip-loading').hidden = true;
  const dl = $('#ip-download');
  if (dl) dl.disabled = false;
}

function failImagePreview(token, err) {
  if (!previewState.token || previewState.token !== token) return;
  previewState.view = null;
  const bar = $('#ip-zoom-bar');
  if (bar) bar.hidden = true;
  const sub = $('#ip-sub');
  if (sub) sub.textContent = '生成失败';
  $('#ip-loading').hidden = true;
  const box = $('#ip-error');
  box.hidden = false;
  box.textContent = '图片生成失败：' + (err && err.message ? err.message : String(err));
}

function closeImagePreview() {
  const overlay = $('#imgpreview');
  if (!overlay) return;
  if (previewState.url) {
    URL.revokeObjectURL(previewState.url);
    previewState.url = null;
  }
  previewState.token = null;
  previewState.filename = '';
  previewState.view = null;
  previewState.drag = null;
  overlay.hidden = true;
  overlay.classList.remove('show');
  document.documentElement.classList.remove('no-scroll');
  document.body.classList.remove('no-scroll');
  const bar = $('#ip-zoom-bar');
  if (bar) bar.hidden = true;
  const stage = $('#ip-stage');
  if (stage) stage.classList.remove('is-dragging');
  const img = $('#ip-img');
  if (img) {
    img.onload = null;
    img.hidden = true;
    img.removeAttribute('src');
    img.style.width = '';
    img.style.height = '';
    img.style.transform = '';
    img.style.visibility = '';
  }
}

function downloadPreviewImage() {
  if (!previewState.url) return;
  const a = document.createElement('a');
  a.href = previewState.url;
  a.download = previewState.filename || 'arcaea-score.png';
  document.body.appendChild(a);
  a.click();
  a.remove();
  toast('已开始下载图片');
}

function bindImagePreview() {
  const overlay = $('#imgpreview');
  if (!overlay) return;
  const stage = $('#ip-stage');
  const img = $('#ip-img');

  /* 只有点「预览层外的暗色背景」才返回查分站；
     点面板本身（包括生成中）不关闭，避免误触打断生成或拖动。 */
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) closeImagePreview();
  });
  $('#ip-close').addEventListener('click', closeImagePreview);
  $('#ip-download').addEventListener('click', downloadPreviewImage);

  const zoomIn = $('#ip-zoom-in');
  const zoomOut = $('#ip-zoom-out');
  const zoomFit = $('#ip-zoom-fit');
  const zoomOne = $('#ip-zoom-one');
  if (zoomIn) zoomIn.addEventListener('click', () => {
    const v = previewState.view;
    if (v) previewSetScale(v.scale * 1.25);
  });
  if (zoomOut) zoomOut.addEventListener('click', () => {
    const v = previewState.view;
    if (v) previewSetScale(v.scale / 1.25);
  });
  if (zoomFit) zoomFit.addEventListener('click', () => {
    if (previewState.view) previewFitImage($('#ip-img'));
  });
  if (zoomOne) zoomOne.addEventListener('click', () => {
    if (previewState.view) previewSetScale(1);
  });

  if (img) img.addEventListener('dragstart', (e) => e.preventDefault());
  if (!stage) return;

  stage.addEventListener('wheel', (e) => {
    if (!previewState.view) return;
    e.preventDefault();
    previewSetScale(previewState.view.scale * Math.exp(-e.deltaY * 0.0015),
      { x: e.clientX, y: e.clientY });
  }, { passive: false });

  stage.addEventListener('pointerdown', (e) => {
    const v = previewState.view;
    if (!v || e.button > 0) return;
    previewState.drag = {
      id: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      originX: v.x,
      originY: v.y,
    };
    stage.classList.add('is-dragging');
    try { stage.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
    e.preventDefault();
  });

  const endDrag = (e) => {
    const d = previewState.drag;
    if (!d || (e && e.pointerId !== d.id)) return;
    previewState.drag = null;
    stage.classList.remove('is-dragging');
    if (e) {
      try {
        if (stage.hasPointerCapture(d.id)) stage.releasePointerCapture(d.id);
      } catch (_) { /* ignore */ }
    }
  };

  window.addEventListener('pointermove', (e) => {
    const d = previewState.drag;
    const v = previewState.view;
    if (!d || !v || e.pointerId !== d.id) return;
    v.x = d.originX + (e.clientX - d.startX);
    v.y = d.originY + (e.clientY - d.startY);
    previewApply();
    e.preventDefault();
  });
  window.addEventListener('pointerup', endDrag);
  window.addEventListener('pointercancel', endDrag);

  let resizeTimer = 0;
  window.addEventListener('resize', () => {
    if (!previewState.view || overlay.hidden) return;
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (previewState.view && !overlay.hidden) previewRefitOnResize();
    }, 120);
  });
}

function playerStatsText() {
  const p = state.player;
  const maxTxt = p.pmMax != null ? p.pmMax : '—';
  const acc = p.avgAcc ? (p.avgAcc * 100).toFixed(3) + '%' : '—';
  return `已游玩 ${p.played.length} · PM ${p.pm} · MAX ${maxTxt} · 平均准度 ${acc}`;
}

/* kind: 'b50' = Best 50 图片；'level' = 当前标级按定数分组的图片 */
async function exportChartsImage(kind) {
  const p = state.player;
  if (!p.played || !p.played.length) {
    toast('先载入成绩，才能导出图片');
    return;
  }
  let levelItems = null, title, subtitle, base, best = null;
  if (kind === 'b50') {
    if (!p.best50.length) { toast('还没有 Best 50 成绩'); return; }
    best = { items: p.best50.map((it, i) => exportItem(it.chart, it.score, i + 1)) };
    title = 'BEST 50';
    subtitle = `按 PTT 降序 · ${p.best50.length} 张`;
    base = 'Arcaea_B50';
  } else if (kind === 'level') {
    const lv = state.level;
    const unknown = lv === 'unknown';
    const all = unknown
      ? state.chartIndex.filter((c) => !Number.isFinite(c.level))
      : state.chartIndex.filter((c) => c.level === lv);
    const charts = filterCharts(all, state.levelSearch.trim(), levelFilterState(), state.levelSort)
      .filter((c) => scoreOf(c) !== 0);
    if (!charts.length) { toast('当前等级没有已游玩谱面可导出'); return; }
    /* 导出图在 renderLevelSheetImage 里按定数分层；
       这里只负责生成条目，并让组内 PM/MAX 在前（按准度）、其余按分数。 */
    levelItems = charts.map((c) => exportItem(c, scoreOf(c), null));
    levelItems.sort((a, b) => {
      const apm = a.maxed || a.pm;
      const bpm = b.maxed || b.pm;
      if (apm !== bpm) return apm ? -1 : 1;
      if (apm) return levelItemAcc(b) - levelItemAcc(a);
      return normScore(b.score, b.chart.notes) - normScore(a.score, a.chart.notes);
    });
    const lvText = levelToLabel(lv);
    title = unknown ? '标级 ?' : `标级 ${lvText}`;
    subtitle = `按定数分层 · 组内 PM 按准度、其余按分数 · ${charts.length} 张`;
    base = `Arcaea_Lv${String(lvText).replace('+', 'plus')}`;
  } else {
    /* MAX 50 / PM 50：当前难度下按定数降序取前 50 张（不足 50 就全部）。
       PM 口径和顶部统计一致：分数 > 1e7（含 MAX）。 */
    const f = state.diffFilter;
    const isMax = kind === 'max50';
    const pool = f < 0
      ? state.chartIndex.filter((c) => c.rc === 2 || c.rc === 3 || c.rc === 4)
      : state.chartIndex.filter((c) => c.rc === f);
    const picked = pool.filter((c) => {
      const raw = scoreOf(c);
      if (!(raw > 0 || raw === -1)) return false;
      return isMax ? isMaxedScore(c, raw) : isPmScore(raw, c.notes);
    });
    if (!picked.length) {
      toast(isMax ? '当前难度还没有 MAX 谱面' : '当前难度还没有 PM 谱面');
      return;
    }
    const sorted = applySort(picked, { key: 'const', dir: 'desc' }).slice(0, 50);
    const diffLabel = f < 0 ? '主要难度' : (RC_NAME[f] || ('难度 ' + f));
    const diffShort = f < 0 ? 'MAIN' : String(RC_NAME[f] || ('RC' + f)).replace(/\+/g, 'plus');
    const kindLabel = isMax ? 'MAX' : 'PM';
    best = { items: sorted.map((c, i) => exportItem(c, scoreOf(c), i + 1)) };
    title = isMax ? 'MAX 50' : 'PM 50';
    subtitle = `${diffLabel} · 按定数降序 · ${sorted.length} 张`
      + (picked.length > sorted.length ? `（共 ${picked.length} 张，显示前 50）` : '（不足 50，全部显示）')
      + (isMax ? ' · 仅 MAX' : ' · 含 MAX');
    base = `Arcaea_${diffShort}_${kindLabel}50`;
  }

  const stamp = exportStamp().replace(/[: ]/g, '-');
  const filename = `${base}_${stamp}.png`;
  /* 先开预览（显示生成中），生成完再挂图；期间用户关掉预览就丢弃结果 */
  const token = openImagePreview(title);
  try {
    /* BEST 50 / MAX 50 / PM 50 / 按等级 都是紧凑横版成绩单，预览一屏看全 */
    const blob = best
      ? await renderPlayerBestsImage({ title, subtitle, items: best.items })
      : await renderLevelSheetImage({
          items: levelItems, title, subtitle,
          name: currentExportName(),
          ptt: p.total.toFixed(3),
          stats: playerStatsText(),
        });
    showImagePreview(token, blob, filename);
  } catch (err) {
    console.error(err);
    failImagePreview(token, err);
  }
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
    const lossRows = [];
    for (const c of state.chartIndex) {
      const raw = scoreOf(c);
      /* MAX：分数已经打满，按新算法失分为 0，没有可压的空间 */
      if (raw === -1 || raw >= maxScoreOf(c.notes)) continue;
      /* 已在 Best 50 里的非 PM 谱面不再推荐（用户要求） */
      if (inB50.has(c.key) && !isPmScore(raw, c.notes)) continue;
      /* 标准失分：只按谱面真实物量算，不计服务器异常物量 */
      const loss = lossOf(c.constant, raw, c.notes, c.rc);
      /* 实际失分：把服务器异常物量算进去，用来判断「标准失分为 0」的谱面 */
      const srvLoss = lossOf(c.constant, raw, c.notes, c.rc, null, c.srvNotes);
      const stdZero = !(loss > 0.0001);
      /* 标准失分为 0、但异常物量确实带来失分：不再屏蔽，系数打 0.7 折 */
      const anomalyOnly = stdZero && srvLoss > 0.0001;
      if (stdZero && !anomalyOnly) continue;
      const usedLoss = anomalyOnly ? srvLoss : loss;
      /* 优先级系数 = 失分 / (定数 - 6)^3：
         失分越多、定数越低（越好打）越靠前；定数 ≤ 6 的给最高优先级 */
      const denom = Math.pow(c.constant - 6, 3);
      let coef = denom > 0 ? usedLoss / denom : Infinity;
      if (anomalyOnly && coef !== Infinity) coef *= 0.7;
      /* 系数量级从 0.00x 到几百都有：小于 0.01 时多留一位小数，别显示成 0.00 */
      const coefText = coef === Infinity ? '∞' : (coef >= 0.01 ? coef.toFixed(2) : coef.toFixed(3));
      const pttGain = maxPttOf(c.constant) - (raw ? scoreToPtt(c.constant, raw, c.notes) : 0);
      lossRows.push({ chart: c, raw, loss, srvLoss, anomalyOnly, coef, coefText, pttGain });
    }
    lossRows.sort((a, b) => b.coef - a.coef || b.loss - a.loss || b.chart.constant - a.chart.constant);
    hint.textContent = '压低失分：标准失分（不计服务器异常物量）越大、定数越低越值得先打，'
      + '优先级系数 = 失分 / (定数 − 6)³。'
      + '标准失分为 0、但异常物量带来失分的谱面也会列出，系数 ×0.7。'
      + '已排除 Best 50 里的非 PM 谱面；MAX 谱面失分为 0 不计。仅 FTR/BYD/ETR 统计。';
    el.innerHTML = lossRows.slice(0, 30).map((r) => cardHTML(r.chart, {
      showPtt: true, gain: r.pttGain, gainLabel: 'PTT',
      extra: `${r.raw ? '' : '未游玩 · '}`
        + `${r.anomalyOnly ? `异常失分 ${r.srvLoss.toFixed(1)}` : `标准失分 ${r.loss.toFixed(1)}`}`
        + ` · 系数 ${r.coefText}`
        + (r.anomalyOnly ? '（×0.7）' : ''),
    })).join('');
  }
}

/* 背景：始终用世界图轮换（游戏原图），不每帧重绘 */
function syncBackground() { /* 背景轮换由 startBgRotation 统一负责 */ }

/* ---------------- 视图：账号总览 ---------------- */
/* ---------------- 进度统计（Arcaea Progress 风格） ----------------
   按用户给的格式统计：游玩 / Clear / EX / EX+ / 995 / FR / PM /
   零失分 / 理论值 / 小P / 准度 / 大P率 / LS。
   LS = 失分 = notes - (score - 1e7)；未游玩的谱面按满物量计满失分。
   「失分（标准）」把服务器异常物量（srvExtra）剔除，只按谱面真实物量算。 */
let statRc = 'main';
function renderProgressPanel() {
  const el = $('#ps-body');
  if (!el) return;
  const isMain = statRc === 'main';
  const rc = isMain ? -1 : Number(statRc);
  /* FR（无 MISS）只有带判定明细的来源才可信：
     aol 官方账号（official:*）与 yurisaki 导出有 Pure/Far/Lost；
     万能查分表 / st3 存档没有明细，FR 一律置空。 */
  const frSourceOk = !!activeSlot
    && (activeSlot.startsWith('official:') || activeSlot === 'yurisaki');
  const charts = state.chartIndex.filter((c) => isMain
    ? (c.rc === 2 || c.rc === 3 || c.rc === 4) : c.rc === rc);
  if (!charts.length) { el.innerHTML = '<p class="panel-note">这个难度下没有谱面。</p>'; return; }

  const total = charts.length;
  const played = charts.filter((c) => scoreOf(c) !== 0);
  let clear = 0, ex = 0, exp = 0, n995 = 0, fr = 0, pm = 0, maxed = 0;
  let lsAll = 0, lsPlayed = 0, lsStdAll = 0, lsStdPlayed = 0;
  let smallP = 0, accSum = 0, accCnt = 0;
  let pmAccSum = 0, pmAccCnt = 0;

  for (const c of charts) {
    const s = scoreOf(c);
    const n = c.notes || 0;
    const extra = c.srvExtra || 0;
    const real = normScore(s, n);
    /* 查分表 N 列「失分数」（lossOf）：
       min(28.5G, (1e7-H)/1e7*100*28.5G) + min(9.5G, (0.995J-K)/J*100*G)
       ——和查分表原表完全一致，未游玩谱面代入 H=0,K=0 自动得满额失分。
       含服务器异常物量的口径用 base = n + extra。 */
    const lost = lossOf(c.constant, s, n, c.rc, null, n + extra) || 0;
    /* 标准口径：去掉服务器异常物量（base = 真实物量） */
    const stdLost = lossOf(c.constant, s, n, c.rc) || 0;
    lsAll += lost;
    lsStdAll += stdLost;
    if (s === 0) continue;
    lsPlayed += lost;
    lsStdPlayed += stdLost;
    if (real > 0) clear++;
    if (real >= 9800000) ex++;
    if (real >= 9900000) exp++;
    if (real >= 9950000) n995++;
    const det = c.detail;
    const hasDet = !!(det && det.far != null && det.lost != null);
    const isPm = isPmScore(s, n);
    if (isPm) pm++;
    /* FR = 没有 MISS（LOST）的谱面，FAR 允许；仅 aol / yurisaki 源可判定 */
    if (frSourceOk && hasDet && det.lost === 0) fr++;
    /* 理论值完成数：只有 MAX 分数（1e7 + 物量）的谱面才计入；PST/PRS 不参与 */
    const isMaxed = s === -1 || (n > 0 && real >= PM_SCORE + n);
    if (c.rc >= 2 && isMaxed) maxed++;
    const acc = accOf(s, n, det);
    if (acc > 0) { accSum += acc; accCnt++; }
    if (isPm) {
      /* PM 曲目平均准度：所有 PM 谱面的准度取平均；
         PM 曲目小 P 判定数量：所有 PM 谱面「距离满分的值」之和，
         即 (1e7 + 真实物量) - 归一化分数（不计异常物量）。 */
      pmAccSum += acc;
      pmAccCnt++;
      smallP += Math.max(0, (PM_SCORE + n) - normScore(s, n));
    }
  }

  const accAvg = accCnt ? accSum / accCnt : 0;
  const pmAccAvg = pmAccCnt ? pmAccSum / pmAccCnt : 0;
  const diffName = isMain ? 'FTR | BYD | ETR' : RC_NAME[rc];
  const groups = [
    ['完成度', [
      ['Clear', `${clear} / ${total}`],
      ['EX', `${ex} / ${total}`],
      ['EX+', `${exp} / ${total}`],
      ['995', `${n995} / ${total}`],
      ['FR', frSourceOk ? `${fr} / ${total}` : '—'],
      ['PM', `${pm} / ${total}`],
      ['理论值完成数', `${maxed}`],
    ]],
    ['精度', [
      ['曲目平均准度', accCnt ? `${(accAvg * 100).toFixed(3)}%` : '—'],
      ['PM 曲目平均准度', pmAccCnt ? `${(pmAccAvg * 100).toFixed(3)}%` : '—'],
      ['PM 曲目小 P 判定数量', pmAccCnt ? `${smallP} 个` : '—'],
    ]],
    ['失分（标准）', [
      ['全部计榜 LS', lsAll.toFixed(3)],
      ['已游玩曲目 LS', lsPlayed.toFixed(3)],
      ['失分（标准）', lsStdAll.toFixed(3)],
      ['已游玩失分（标准）', lsStdPlayed.toFixed(3)],
    ]],
  ];
  const pct = total ? (played.length / total * 100) : 0;
  el.innerHTML = `<div class="ps-diff">${diffName}</div>
    <div class="ps-hero">
      <div class="ps-stat"><b>${played.length}</b><span>游玩 / ${total}</span></div>
      <div class="ps-stat accent"><b>${pm}</b><span>PM</span></div>
      <div class="ps-stat gold"><b>${maxed}</b><span>理论值</span></div>
    </div>
    <div class="ps-progress"><div class="ps-progress-fill" style="width:${pct.toFixed(1)}%"></div></div>
    ${groups.map(([title, rows]) => `
      <div class="ps-group">
        <h4>${title}</h4>
        <div class="ps-grid">${rows.map(([k, v]) =>
          `<div class="ps-row"><span class="ps-k">${k}</span><span class="ps-v">${v}</span></div>`).join('')}</div>
      </div>`).join('')}`;
}

function renderStats() {
  const p = state.player;
  renderProgressPanel();

  /* 删除「达标(理论值)进度」面板后，等级分布不再需要计算 */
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
      <td class="an-title" title="${esc(chartDisplayTitle(chart))}">${esc(chartDisplayTitle(chart))}</td>
      <td>${diffBadge(chart.rc, chart.levelLabel, 0.38, chart.ins)}</td>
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
  const slot = activeSlot || '';
  /* 离线存档（万能查分表 / st3）没有账号名，统一显示「本地存档」；
     官方 aol / yurisaki 显示游戏内用户名。 */
  const isOffline = !slot || slot === 'table' || slot === 'st3' || slot === 'misc';
  const isDemo = !!state.demoMode;
  const bigName = isDemo ? (p.name || '示例数据') : (isOffline ? '本地存档' : (p.name || '玩家'));

  $('#pb-name').textContent = p.played && p.played.length ? bigName : '未载入数据';

  /* 小字 = 数据来源类别：国际服官方账号 / yurisaki / 万能查分表 / st3 存档 */
  const tag = $('#pb-slot');
  if (tag) {
    if (activeSlot && p.played && p.played.length) {
      tag.textContent = slotLabel(activeSlot);
      tag.className = 'pb-slot show';
    } else {
      tag.textContent = '';
      tag.className = 'pb-slot';
    }
  }
  $('#pb-avatar').textContent = (bigName || '?').slice(0, 1).toUpperCase();
  /* PTT 用三位小数（官方也按三位显示） */
  $('#pb-ptt').textContent = p.total ? p.total.toFixed(3) : '0.000';
  $('#pb-ptt-bonus').textContent = p.bonus ? `+${p.bonus.toFixed(3)}` : '';
  $('#pb-count').textContent = p.played.length;
  /* PM = 分数 > 1e7（全 PURE，仍可能 FAR 以外的扣分）；MAX = 服务器 belowMax === 0（真正零扣分）。
     两者不能混用：之前把 score > 1e7 当成 MAX，虚报了 1316 张。 */
  $('#pb-pm').textContent = p.pm;
  if ($('#pb-max')) $('#pb-max').textContent = p.pmMax != null ? p.pmMax : '—';
  $('#pb-avg').textContent = p.avgAcc ? (p.avgAcc * 100).toFixed(3) + '%' : '—';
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
  /* 未收录谱面可能缺定数 / 物量：缺的那项显示「?」，相关公式不算 */
  const hasG = Number.isFinite(g) && g > 0;
  const hasN = Number.isFinite(n) && n > 0;
  const pm = raw === -1;
  const played = raw !== 0;
  const norm = normScore(raw, n);
  /* PM 用真实分数（1e7 + 物量）参与公式，准度/失分才正确 */
  const ptt = (played && hasG) ? scoreToPtt(g, raw, n) : 0;
  const pure = (played && hasN) ? scoreToPure(raw, n) : 0;
  const acc = (played && hasN) ? accOf(raw, n, chart.detail) : 0;
  const loss = (played && hasG && hasN) ? lossOf(g, raw, n, chart.rc, null, chart.srvNotes) : null;
  /* 距离满分只用正常物量：异常物量只影响失分，对正常游玩的玩家没有任何影响 */
  const slack = (played && hasN) ? slackOf(raw, n) : null;
  const rp = (loss != null && hasG) ? ratingPointOf(g, loss) : null;
  const grade = played ? gradeOf(raw) : '';
  const inB50 = state.player.best50.findIndex((x) => x.chart.key === chart.key);

  /* 该谱面 ptt 上限：定数 + 2.2 */
  const pttMax = hasG ? maxPttOf(g) : null;
  /* 距离满准度还差几个判定（满准度 = 物量） */
  const pureGap = (played && hasN) ? n - pure : null;

  const row = (k, v, note) => `<div class="dt-row"><span class="dt-k">${k}</span>`
    + `<span class="dt-v">${v}${note ? `<i>${note}</i>` : ''}</span></div>`;

  const rankLine = rank != null ? `第 ${rank} 名`
    : (inB50 >= 0 ? `Best 50 第 ${inB50 + 1} 名` : (played ? '未进 Best 50' : '未游玩'));

  /* 距离满分：以前是单独一行，现在作为分数下的小字（-192 = 还差 192 分）。
     MAX 时是 0；悬停才展开「距离满分 xx 分」的说明。 */
  const slackTxt = slack == null ? '' : (slack > 0 ? '-' + fmtScore(Math.round(slack)) : '0');
  const slackNote = slackTxt
    ? `<span title="距离满分 ${slack > 0 ? fmtScore(Math.round(slack)) : '0'} 分">${slackTxt}</span>`
    : '';

  return `
    <button class="dt-close" id="dt-close" aria-label="关闭">✕</button>
    <div class="dt-head">
      <div class="dt-jacket" style="background-image:url('${jacketUrl(chart.song, chart.rc)}')"></div>
      <div class="dt-title-box">
        <div class="dt-title">${esc(chartDisplayTitle(chart))}</div>
        <div class="dt-sub">${esc(packOf(chart.song) || (chart.unknown ? '未收录谱面' : ''))} · ${esc(rcName(chart))} · 定数 ${hasG ? g.toFixed(1) : '?'}</div>
        <div class="dt-badges">
          ${diffBadge(chart.rc, chart.levelLabel, 0.46, chart.ins)}
          <span class="dt-pill">${rankLine}</span>
          ${played ? `<span class="dt-pill grade">${grade}</span>` : ''}
        </div>
      </div>
    </div>
    <div class="dt-grid">
      ${chart.unknown ? row('来源', '未收录谱面', '官方刚更新、曲库还没有这张谱面') : ''}
      ${row('物量', hasN ? String(n) + (played && notesAnomaly(chart, raw) > 0 ? ` <span class="cc-anomaly" title="服务器物量异常：服务器比谱面实际物量多 ${notesAnomaly(chart, raw)}">异常 +${notesAnomaly(chart, raw)}</span>` : '') : '?')}
      ${row('分数', played ? (pm ? `<span style="color:var(--ink-faint)">${fmtScore(norm)}（PM）</span>` : fmtScore(norm)) : '—',
        slackNote)}
      ${row('ptt', played && hasG ? ptt.toFixed(2) : (played ? '?' : '—'), pttMax != null ? `/ ${pttMax.toFixed(2)}` : '')}
      ${row('准度', played && hasN ? `${pure} / ${n}` : (played ? '?' : '—'), played && hasN ? `${pureGap > 0 ? `-${pureGap} · ` : ''}${(acc * 100).toFixed(2)}%` : '')}
      ${row('失分数', loss == null ? (hasG && chart.rc < 2 ? '不统计（PST/PRS）' : '—') : loss.toFixed(2))}
      ${row('评价分', rp == null ? '—' : rp.toFixed(2))}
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
  /* 先挂上这份数据里的未收录谱面（别的数据源没有，就回到纯曲库） */
  installUnknownCharts(result.unknownCharts || []);
  /* 记住这份数据属于哪个槽，顶部才好显示「国际服 / 国服 / yurisaki」。
     示例数据不属于任何账号，slotOf 返回 null，标签就隐藏。 */
  activeSlot = slotOf(result);
  state.scores = result.scores;
  /* MAX 计数：官方数据在解析时已按服务器 belowMax 判定（hasOwnMaxKeys），
     yurisaki / 万能查分表 / 缓存恢复没有这个字段，按「分数 = 1e7 + 物量」判定，
     保证顶部条的 MAX 和「账号总览」的理论值数量一致。 */
  if (!result.hasOwnMaxKeys) {
    state.maxKeys = deriveMaxKeys(result.scores);
    state.officialMax = state.maxKeys.size;
  }
  state.player = computePlayer(result.scores, extra || result.extra || null);
  /* 名字可能为空（离线存档没有账号名），不要塞 'player' 占位：
     renderPlayerBar 会按来源显示「本地存档 / 玩家」 */
  state.player.name = (result.extra && result.extra.name) || '';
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
const ACTIVE_SLOT_KEY = 'arcaea.activeSlot.v1'; /* 上次使用的槽：刷新/重启后优先恢复它 */
const CACHE_MAX_AGE = 60 * 24 * 3600 * 1000;   /* 60 天内的缓存仍然自动恢复 */

/* 旧端口 8000 的浏览器缓存迁移：端口变了以后 localStorage 不会跟着走，
   但旧 origin 下的数据还在。启动 8000 的临时迁移页分别读取这两个 origin。 */
const LEGACY_PORT = 8000;
const LEGACY_ORIGINS = [
  `http://127.0.0.1:${LEGACY_PORT}`,
  `http://localhost:${LEGACY_PORT}`,
];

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
    const lbl = (SERVERS[k] && SERVERS[k].label) || k;
    return lbl + '官方账号';
  }
  if (slot === 'table') return '万能查分表';
  if (slot === 'st3') return 'st3 存档';
  if (slot === 'yurisaki') return 'yurisaki';
  if (slot === 'demo') return '示例';
  return '其他';
}

/* 缓存里的账号名：旧版本可能把槽位名（yurisaki / 万能查分表…）当成账号名存下来，
   恢复时要把这种「假名字」清掉，否则顶部条会一直显示 yurisaki。 */
function cleanCachedName(name, slot) {
  const n = String(name || '').trim();
  if (!n) return '';
  if (n === slotLabel(slot) || n === '上次的数据') return '';
  return n;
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
    /* 判定明细（Pure/Far/Miss）一并保存：
       否则刷新恢复后 FR / 零失分等依赖明细的统计会全部失效 */
    const details = {};
    for (const c of state.chartIndex || []) {
      if (!result.scores.has(c.key) || !c.detail) continue;
      details[c.key] = {
        pure: c.detail.pure, far: c.detail.far, lost: c.detail.lost,
        clear: c.detail.clear, time: c.detail.time,
      };
    }
    const payload = {
      v: 4,
      slot,
      savedAt: Date.now(),
      name,
      source: result.source || '',
      matched: result.matched || rows.length,
      unmatched: result.unmatched || 0,
      rows,
      details,
      /* 未收录谱面（游戏刚更新时抓到的）：恢复缓存时要用它们重建谱面 */
      unknown: (state.unknownCharts || []).map((c) => ({
        id: c.songId,
        rc: c.rc,
        title: chartDisplayTitle(c),
        constant: c.constant,
        notes: c.notes,
      })),
    };
    const json = JSON.stringify(payload);
    /* 太大就别塞了（localStorage 一般 5MB），避免把站点配额撑爆 */
    if (json.length > 3.5 * 1024 * 1024) return;
    localStorage.setItem(CACHE_PREFIX + slot, json);
    /* 记住「上次使用的槽」，刷新/重启 exe 后优先恢复它，
       不会因为后保存的其它槽而跳到「本地存档」 */
    localStorage.setItem(ACTIVE_SLOT_KEY, slot);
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
    return { payload: p, scores, details: p.details || {} };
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
  const { payload, scores, details } = got;
  /* 缓存里的未收录谱面（旧缓存没有这个字段）先挂上，MAX 计数才数得到它们 */
  const unknownCharts = unknownRowsToCharts(payload.unknown);
  installUnknownCharts(unknownCharts);
  state.maxKeys = deriveMaxKeys(scores);
  state.officialMax = state.maxKeys.size;
  activeSlot = slot;
  /* 缓存里没存名字就留空（顶部条会显示「玩家」），
     不要拿槽位名（yurisaki / 万能查分表）当账号名 */
  const name = cleanCachedName(payload.name, slot);
  applyData({ scores, matched: scores.size, unmatched: payload.unmatched || 0,
    source: payload.source || name, extra: { name }, noCache: true,
    slot, server: slot.startsWith('official:') ? slot.slice(9) : null,
    unknownCharts }, { name });
  /* 恢复判定明细（FR / 零失分等统计依赖） */
  if (details) {
    for (const c of state.chartIndex || []) {
      if (details[c.key]) c.detail = { ...details[c.key] };
    }
  }
  try { localStorage.setItem(ACTIVE_SLOT_KEY, slot); } catch (e) { /* ignore */ }
  closeModal();
  toast(`已切换到 ${slotLabel(slot)}：${scores.size} 条成绩`);
  renderCacheState();
}

/* 用缓存恢复上次的成绩（刷新 / 重启 exe 后自动执行）
   优先恢复「上次使用的槽」ACTIVE_SLOT_KEY；找不到才退回最近保存的槽。
   同时恢复槽位标识（official:* / yurisaki 等）和判定明细。 */
function restoreUserData() {
  let lastSlot = null;
  try { lastSlot = localStorage.getItem(ACTIVE_SLOT_KEY); } catch (e) { /* ignore */ }
  let got = lastSlot ? loadSlot(lastSlot) : null;
  if (!got) {
    got = loadUserData();
    if (!got) return false;
  }
  const { payload, scores } = got;
  const slot = payload.slot || lastSlot || 'misc';
  /* 未收录谱面要一起恢复，否则它们的成绩会因为没有谱面而被丢掉。
     先挂上再算 MAX，否则从缓存恢复时未收录谱面的 MAX 会漏算。 */
  const unknownCharts = unknownRowsToCharts(payload.unknown);
  installUnknownCharts(unknownCharts);
  state.maxKeys = deriveMaxKeys(scores);
  state.officialMax = state.maxKeys.size;
  const name = cleanCachedName(payload.name, slot);
  /* noCache：恢复时不要再写一次缓存，否则会把「保存时间」刷新成现在 */
  applyData({ scores, matched: scores.size, unmatched: payload.unmatched || 0,
    source: payload.source || name, extra: { name }, noCache: true,
    slot, server: slot.startsWith('official:') ? slot.slice(9) : null,
    unknownCharts }, { name });
  /* 恢复判定明细：FR / 零失分等统计依赖 Pure/Far/Miss */
  const details = payload.details || {};
  for (const c of state.chartIndex || []) {
    if (details[c.key]) c.detail = { ...details[c.key] };
  }
  const when = new Date(payload.savedAt);
  const stamp = `${when.getMonth() + 1}/${when.getDate()} ${String(when.getHours()).padStart(2, '0')}:${String(when.getMinutes()).padStart(2, '0')}`;
  toast(`已恢复 ${slotLabel(slot)}（${stamp} 载入）：${scores.size} 条成绩`);
  return true;
}

/* 从旧端口 8000 的 iframe 里取一次 localStorage。
   浏览器不会允许 27801 直接读 8000 的 localStorage，所以让旧 origin 自己读、
   用 postMessage 交过来。 */
function legacyFrameOnce(origin, target) {
  return new Promise((resolve) => {
    const frame = document.createElement('iframe');
    frame.style.display = 'none';
    frame.setAttribute('aria-hidden', 'true');
    let settled = false;
    let timer = null;
    const done = (result) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      window.removeEventListener('message', onMessage);
      frame.remove();
      resolve(result);
    };
    const onMessage = (ev) => {
      if (ev.origin !== origin) return;
      if (!ev.data || ev.data.type !== 'arcaea-legacy') return;
      if (ev.source !== frame.contentWindow) return;
      done(ev.data);
    };
    window.addEventListener('message', onMessage);
    timer = setTimeout(() => done({ ok: false, error: 'timeout' }), 7000);
    frame.src = `${origin}/__local/legacy.html?target=${encodeURIComponent(target)}`
      + `&_=${Date.now()}`;
    document.body.appendChild(frame);
  });
}

/* 只导入新 origin 里还不存在的键；已有数据不覆盖。 */
function importLegacyEntries(data) {
  let imported = 0;
  let kept = 0;
  let failed = 0;
  for (const [k, v] of Object.entries(data || {})) {
    if (!k.startsWith('arcaea.') || typeof v !== 'string') continue;
    try {
      if (localStorage.getItem(k) === null) {
        localStorage.setItem(k, v);
        imported++;
      } else {
        kept++;
      }
    } catch (e) {
      failed++;
    }
  }
  return { imported, kept, failed };
}

async function migrateLegacyCache() {
  const btn = $('#btn-migrate-old');
  const oldText = btn ? btn.textContent : '';
  if (btn) {
    btn.disabled = true;
    btn.textContent = '正在读取 8000…';
  }
  let started = false;
  try {
    let info;
    try {
      const res = await fetch('/__local/legacy/start', { cache: 'no-store' });
      info = await res.json();
    } catch (e) {
      toast('本地服务不可用，无法读取旧端口缓存');
      return;
    }
    if (!info || !info.ok) {
      toast((info && info.error) || '无法启动 8000 旧缓存读取服务');
      return;
    }
    started = true;

    const target = location.origin;
    const results = [];
    for (const origin of LEGACY_ORIGINS) {
      results.push({ origin, ...(await legacyFrameOnce(origin, target)) });
    }

    /* 两个 origin 都可能存着数据；后读到的同键覆盖先读到的。 */
    const found = {};
    for (const r of results) {
      if (r.ok && r.data) Object.assign(found, r.data);
    }
    if (!Object.keys(found).length) {
      const errors = results.filter((r) => !r.ok).length;
      toast(errors === results.length
        ? '旧端口 8000 已无法访问，未读到缓存'
        : '旧端口 8000 没有发现查分站缓存');
      return;
    }

    const stats = importLegacyEntries(found);
    renderCacheState();
    if (stats.imported && state.scores.size === 0) restoreUserData();
    if (stats.imported) {
      toast(`已从 8000 旧端口找回 ${stats.imported} 项缓存，可在「本地缓存」里切换`);
    } else if (stats.kept) {
      toast('旧端口的缓存已经存在，无需重复导入');
    } else if (stats.failed) {
      toast('读到了旧缓存，但写入新端口失败（浏览器存储空间可能已满）');
    } else {
      toast('旧端口有数据，但没有可导入的缓存');
    }
  } finally {
    if (started) {
      fetch('/__local/legacy/stop', { cache: 'no-store' }).catch(() => {});
    }
    if (btn) {
      btn.disabled = false;
      btn.textContent = oldText || '尝试读取 8000 旧缓存';
    }
  }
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
        await ensureXlsx();               // 表格组件按需加载，首次会稍等一下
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
   四类各按比例：5% MAX、35% PM(准度99~99.9%)、40% 常规(分数96~99.9%, 准度80~99%)、20% 未游玩。 */
const PLAYER_FILES = [
  { url: 'data/players/demo.json', label: '示例数据' },
];
const RESCUE_SOURCE = '万能查分表7.3.10';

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
   因为写入方用了 data descriptor）。支持 store(0) 和 deflate(8)。

   返回 { text, comment }：text 是挑中的 CSV 文本；comment 是 zip 注释。
   yurisaki 导出包的注释里带着玩家昵称（见 yurisakiPlayerName）。 */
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

  /* zip 注释：EOCD 偏移 20 是注释长度，紧随其后就是注释内容。
     yurisaki 的导出包在这里写了 Username。 */
  const cmtLen = dv.getUint16(eocd + 20, true);
  const comment = cmtLen
    ? new TextDecoder('utf-8').decode(u8.subarray(eocd + 22, eocd + 22 + cmtLen))
    : '';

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

  const text = target.method === 0
    ? new TextDecoder('utf-8').decode(data)
    : await (async () => {
        if (target.method !== 8) throw new Error('不支持的压缩方式：' + target.method);
        const ds = new DecompressionStream('deflate-raw');
        const stream = new Blob([data]).stream().pipeThrough(ds);
        const out = await new Response(stream).arrayBuffer();
        return new TextDecoder('utf-8').decode(out);
      })();
  return { text, comment };
}

/* 从 yurisaki 导出包里取玩家昵称。
   导出包的 zip 注释是：
     User data exported from Arcaea Yurisaki API.
     User Friend Code: 857340916
     Username: Lgd64VHZek
     Exported at 2026-12-08 20:31:29
   没注释（被重新打包过）时退回文件名前缀：昵称-2026-12-08-20-31-29.zip */
function yurisakiPlayerName(comment, fileName) {
  const m = /Username:\s*(.+?)\s*(?:\r?\n|$)/i.exec(comment || '');
  if (m) return m[1].trim();
  const f = /^(.+?)[-_]\d{4}[-_]\d{2}[-_]\d{2}/.exec(String(fileName || ''));
  return f ? f[1].trim() : '';
}

/* ---------------- 通用进度条 ----------------
   给「耗时较长」的数据源用：官方 aol 抓取、yurisaki 下载。
   st3 和万能查分表是本地文件瞬时解析，不需要进度条。

   用法：
     showProgress(anchorEl, 0~100)   在 anchorEl 下方插入/更新进度条
     hideProgress(anchorEl)          移除
   进度条挂在 anchorEl 之后，不依赖具体 id，多个面板可各用各的。 */

let _progressSeq = 0;

function _progressKey(anchorEl) {
  if (!anchorEl) return null;
  if (!anchorEl.dataset.progressId) {
    _progressSeq += 1;
    anchorEl.dataset.progressId = 'pg' + _progressSeq;
  }
  return 'progress-' + anchorEl.dataset.progressId;
}

function showProgress(anchorEl, pct, text) {
  const key = _progressKey(anchorEl);
  if (!key || !anchorEl.parentNode) return;
  let box = document.getElementById(key);
  if (!box) {
    box = document.createElement('div');
    box.id = key;
    box.className = 'fs-progress';
    const bar = document.createElement('div');
    bar.className = 'fs-progress-bar';
    const inner = document.createElement('div');
    inner.className = 'fs-progress-inner';
    bar.appendChild(inner);
    const label = document.createElement('div');
    label.className = 'fs-progress-text';
    box.appendChild(bar);
    box.appendChild(label);
    anchorEl.parentNode.insertBefore(box, anchorEl.nextSibling);
  }
  const p = Math.max(0, Math.min(100, Math.round(pct || 0)));
  const inner = box.querySelector('.fs-progress-inner');
  if (inner) inner.style.width = p + '%';
  const label = box.querySelector('.fs-progress-text');
  if (label) label.textContent = text || (p + '%');
}

function hideProgress(anchorEl) {
  const key = _progressKey(anchorEl);
  if (!key) return;
  const box = document.getElementById(key);
  if (box) box.remove();
}

/* 把「下载中」的字节数变成可读进度：有总长就按百分比，没有就显示已下载量 */
function showDownloadProgress(anchorEl, loaded, total) {
  const mb = (loaded / 1048576).toFixed(1);
  if (total > 0) {
    const pct = loaded / total * 100;
    showProgress(anchorEl, pct, mb + ' / ' + (total / 1048576).toFixed(1) + ' MB');
  } else {
    /* 服务器没给 Content-Length：用渐近式假进度，最多到 90% */
    const fake = 90 * (1 - Math.exp(-loaded / (2 * 1048576)));
    showProgress(anchorEl, fake, '已下载 ' + mb + ' MB');
  }
}

async function fetchYurisaki() {
  const suffix = ($('#ys-suffix').value || '').trim();
  const statusEl = $('#ys-status');
  if (!suffix) { ysStatus('请先填网页后缀', 'bad'); return; }
  const clean = suffix.replace(/^https?:\/\/[^/]+\//i, '').replace(/\/+$/, '');
  ysStatus('正在下载导出包…');
  showProgress(statusEl, 2, '正在连接…');
  try {
    const url = '/__local/yurisaki';
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ suffix: clean }),
    });
    if (!res.ok) {
      hideProgress(statusEl);
      const e = await res.json().catch(() => ({}));
      ysStatus('下载失败：' + (e.error || ('HTTP ' + res.status)), 'bad');
      return;
    }

    /* 边读边报进度：res.body 是流，能拿到「已下载多少」 */
    const total = Number(res.headers.get('Content-Length') || 0);
    let buf;
    if (res.body && res.body.getReader) {
      const reader = res.body.getReader();
      const chunks = [];
      let loaded = 0;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        chunks.push(value);
        loaded += value.length;
        showDownloadProgress(statusEl, loaded, total);
      }
      const len = chunks.reduce((a, c) => a + c.length, 0);
      buf = new Uint8Array(len);
      let off = 0;
      for (const c of chunks) { buf.set(c, off); off += c.length; }
      buf = buf.buffer;
    } else {
      buf = await res.arrayBuffer();
    }

    showProgress(statusEl, 92, '正在解压…');
    ysStatus('已下载，正在解析…');
    const zip = await unzipText(buf, ['all_scores.csv', 'best_scores.csv', '.csv']);
    /* 导出包里带玩家昵称：顶部栏和存档都用它当账号名 */
    const playerName = yurisakiPlayerName(zip.comment, '');
    showProgress(statusEl, 96, '正在匹配谱面…');
    const result = parseCsvScores(parseCSV(zip.text), 'yurisaki 导出');
    if (!result.matched) {
      hideProgress(statusEl);
      ysStatus('解析到了但没有匹配上任何谱面', 'bad');
      return;
    }
    result.server = null;
    result.slot = 'yurisaki';
    result.extra = { name: playerName };
    showProgress(statusEl, 100, '完成');
    ysStatus(`导入成功：${result.matched} 个谱面` +
      (playerName ? `（昵称 ${playerName}）` : '') +
      (result.unmatched ? `，${result.unmatched} 条未匹配` : ''), 'ok');
    applyData(result, { name: playerName });
    closeModal();
    setTimeout(() => hideProgress(statusEl), 1200);
  } catch (err) {
    hideProgress(statusEl);
    ysStatus('失败：' + (err && err.message ? err.message : err), 'bad');
  }
}

/* 手动下载：直接用后缀打开 u.yurisaki.top，把 zip 下载到本地。
   本站代理偶尔会超时（尤其是 u.yurisaki.top 响应慢的时候），
   这条路不经过本站，下载好之后用「选择本地 zip / csv」导入即可。 */
function openYurisakiPage() {
  const raw = ($('#ys-suffix').value || '').trim();
  if (!raw) { ysStatus('请先填网页后缀', 'bad'); return; }
  const clean = raw.replace(/^https?:\/\/[^/]+\//i, '').replace(/\/+$/, '');
  if (!clean) { ysStatus('后缀看起来是空的', 'bad'); return; }
  const url = 'https://u.yurisaki.top/' + encodeURIComponent(clean);
  try {
    window.open(url, '_blank', 'noopener');
  } catch (e) {
    ysStatus('浏览器拦截了弹窗，请允许本站打开新标签页', 'bad');
    return;
  }
  ysStatus('已在新标签页打开下载页；下载好 zip 后点下面的「选择本地 zip / csv」导入');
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
      let text = '';
      let playerName = '';
      if (f.name.toLowerCase().endsWith('.zip')) {
        const zip = await unzipText(buf, ['all_scores.csv', 'best_scores.csv', '.csv']);
        text = zip.text;
        playerName = yurisakiPlayerName(zip.comment, f.name);
      } else {
        text = new TextDecoder('utf-8').decode(buf);
      }
      const result = parseCsvScores(parseCSV(text), f.name);
      if (!result.matched) { ysStatus('没有匹配上任何谱面', 'bad'); return; }
      result.slot = 'yurisaki';
      result.extra = { name: playerName };
      ysStatus(`导入成功：${result.matched} 个谱面` +
        (playerName ? `（昵称 ${playerName}）` : ''), 'ok');
      applyData(result, { name: playerName });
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
const XD_SDK_LOCAL = 'assets/xd-login-sdk.js';
const XD_SDK_URL = 'https://website.xdcdn.net/xd-login-sdk/pro/index.js';
const XD_CLIENT_ID = 'jurvwqrjelc1qoycqb';

let xdSdkPromise = null;

function loadXDSdk() {
  if (window.XDAuth) return Promise.resolve(window.XDAuth);
  if (xdSdkPromise) return xdSdkPromise;
  xdSdkPromise = new Promise((resolve, reject) => {
    /* 先加载随程序打包的本地副本，不依赖网络；本地失败才回退官方 CDN。
       之前只依赖 xdcdn.net，网络稍微不稳就报「无法加载 XD 登录 SDK」。 */
    const tryLoad = (src, fallback) => {
      const s = document.createElement('script');
      s.src = src;
      s.async = true;
      s.onload = () => {
        if (window.XDAuth) return resolve(window.XDAuth);
        let n = 0;
        const t = setInterval(() => {
          if (window.XDAuth) { clearInterval(t); resolve(window.XDAuth); }
          else if (++n > 40) {
            clearInterval(t);
            if (fallback) tryLoad(fallback);
            else reject(new Error('XD SDK 加载超时'));
          }
        }, 100);
      };
      s.onerror = () => {
        if (fallback) tryLoad(fallback);
        else reject(new Error('无法加载 XD 登录 SDK（本地与官方源均失败）'));
      };
      document.head.appendChild(s);
    };
    tryLoad(XD_SDK_LOCAL, XD_SDK_URL);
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
    const res = await Promise.race([
      XDAuth.signInWithPopup({
        env: 'prod',
        xd_client_id: XD_CLIENT_ID,
        clients: [{ platform: 'taptap', client_id: XD_CLIENT_ID }],
      }),
      new Promise((_, reject) => setTimeout(() => reject(new Error(
        '登录窗口 90 秒无响应：可能是登录页资源加载慢或被浏览器拦截。\n'
        + '▶ 请刷新弹窗重试，或换 Edge/Chrome 最新版再试；\n'
        + '▶ 也可以直接在浏览器打开 arcaea.xd.cn 登录后，回来点「读取浏览器登录状态」。')), 90000)),
    ]);
    const data = res && res.data && res.data.data;
    const kid = data && data.kid;
    /* macKey 字段名在不同 SDK 版本里可能是 macKey / mackey / mac_key，
       统一容错；两个都缺就明确提示，避免拿空凭证去换会话被 401。 */
    const macKey = data && (data.macKey || data.mackey || data.mac_key);
    if (!kid || !macKey) {
      setQrStatus('登录未完成（没有拿到凭证：'
        + JSON.stringify(data || {}).slice(0, 200) + '）', 'bad');
      return;
    }
    setQrStatus('扫码成功，正在换取会话…', 'ok');
    await exchangeXDSession(kid, macKey);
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
  let jobId = null;
  try {
    const ping = await fetch('/__local/ping', { cache: 'no-store' });
    if (!ping.ok) throw new Error('no local service');
    const res = await fetch('/__local/fetch-cn', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kid, macKey }),
    });
    const data = await res.json().catch(() => ({}));

    /* 服务端改成异步任务：返回 job id 就轮询，避免长请求被浏览器掐断 */
    if (res.ok && data.async && data.job) {
      jobId = data.job;
      /* 轮询本身不该把异常抛到外层：外层 catch 会把它误报成
         「进度查询中断」。这里兜住，失败原因写进状态栏可见。 */
      try {
        await pollFetchJob(jobId, null, null, $('#qr-status'), false);
      } catch (e) {
        console.error('[fetch job] 轮询异常', e);
        setQrStatus('抓取过程中出错：' +
          (e && e.message ? e.message : String(e)) +
          '　成绩可能已部分写入，刷新页面查看；若仍无数据请重新扫码。', 'warn');
      }
      return;
    }
    if (res.ok && data.ok) {
      /* 老服务端（同步返回）的兼容路径：同样自动载入 */
      setQrStatus('成绩已抓取完毕，正在载入…', 'ok');
      onlineCache = {};
      await checkOnline(true);
      if (onlineCache.cn && onlineCache.cn.ok) {
        if (onlineServer !== 'cn') switchServer('cn');
        await useOfficialData(true);
      }
      return;
    }
    showFetchError(data, kid, macKey);
  } catch (err) {
    /* 走不到这里就说明连 ping 都失败了 —— 本地服务真没起来 */
    if (jobId) {
      setQrStatus('抓取任务的进度查询中断了，但任务可能还在跑。' +
        '稍等片刻刷新页面看看。', 'warn');
    } else {
      setQrStatus('浏览器跨域被拦截，且本地服务未启动。' +
        '请确认程序窗口还开着（服务在 8000 端口）。', 'warn');
    }
  }
}

/* 扫码走不通时的兜底：用户在浏览器里登录过国服官网后，
   让本地服务直接读浏览器 cookie 抓取（不传凭证 = 后端走「读浏览器」分支）。 */
async function fetchCNFromBrowser() {
  const btn = $('#btn-cn-cookie');
  if (btn) btn.disabled = true;
  setQrStatus('正在读取浏览器登录状态…');
  try {
    const ping = await fetch('/__local/ping', { cache: 'no-store' });
    if (!ping.ok) {
      setQrStatus('本地服务未启动，请用 start.py / exe 启动后再试', 'bad');
      return;
    }
    const res = await fetch('/__local/fetch-cn', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.async && data.job) {
      try {
        await pollFetchJob(data.job, null, null, $('#qr-status'), false);
      } catch (e) {
        setQrStatus('读取过程中出错：' + (e && e.message ? e.message : String(e))
          + '　若仍无数据，请确认浏览器里已登录 arcaea.xd.cn 后重试。', 'warn');
      }
      return;
    }
    setQrStatus(data.error || data.message || '读取失败（浏览器里没找到国服登录状态？）', 'bad');
  } catch (e) {
    setQrStatus('读取失败：' + (e && e.message ? e.message : e), 'bad');
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* 兜底：直接把浏览器里的 Cookie 贴进来抓取。
   扫码换来的会话服务端只给「账号」权限（成绩接口回 1401），浏览器里那份
   登录态则是能读成绩的，所以把它的 Cookie 原样转给本地服务即可。 */
async function fetchCNWithPastedCookie() {
  const btn = $('#btn-cn-cookie-paste');
  const inp = $('#cn-cookie-input');
  let cookie = ((inp && inp.value) || '').trim();
  if (!cookie) {
    setQrStatus('先在上面输入框粘贴 Cookie（F12 → 网络 → 任意 webapi 请求 → 请求标头 → Cookie 整行）', 'bad');
    if (inp) inp.focus();
    return;
  }
  /* 允许整行 "Cookie: sid=…; csrf=…"，也允许只贴 sid=… */
  cookie = cookie.replace(/^cookie\s*:\s*/i, '').replace(/[\r\n]+/g, ' ').trim();
  if (btn) btn.disabled = true;
  setQrStatus('正在用粘贴的会话抓取…');
  try {
    const ping = await fetch('/__local/ping', { cache: 'no-store' });
    if (!ping.ok) {
      setQrStatus('本地服务未启动，请用 start.py / exe 启动后再试', 'bad');
      return;
    }
    const res = await fetch('/__local/fetch-cn', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cookie }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.async && data.job) {
      try {
        await pollFetchJob(data.job, null, null, $('#qr-status'), false);
      } catch (e) {
        setQrStatus('抓取过程中出错：' + (e && e.message ? e.message : String(e)), 'warn');
      }
      return;
    }
    setQrStatus(data.error || data.message || '抓取失败', 'bad');
  } catch (e) {
    setQrStatus('抓取失败：' + (e && e.message ? e.message : e), 'bad');
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* ---------------- 国际服：账号密码代登录 ----------------
   用户在网页里填 Arcaea Online 的账号（邮箱/用户名/ID）和密码，
   交给本地服务去调官方登录接口换会话，再抓成绩。
   密码只在这一次请求里传给本机 127.0.0.1，用完即弃，不写盘、不记日志。 */

function aolStatus(text, cls) {
  const el = $('#aol-status');
  if (!el) return;
  el.textContent = text || '';
  el.className = 'qr-status' + (cls ? ' ' + cls : '');
}

function aolSay(text, cls) { aolStatus(text, cls); }

/* 开发版把浏览器端关键步骤转发到 exe 终端（release 的 DEBUG=False 时
   服务端不接收，也不会建立这个通道）。绝不转发密码、Cookie、账号。 */
let DEBUG_LOG = false;

function debugLog(tag, detail) {
  if (!DEBUG_LOG) return;
  const text = '[' + tag + ']' + (detail ? ' ' + detail : '');
  try { console.debug(text); } catch (e) { /* ignore */ }
  try {
    fetch('/__local/debug-log', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
      keepalive: true,
    }).catch(() => {});
  } catch (e) { /* ignore */ }
}

/* release 下 ping 返回 debug=false，这里不会转发任何日志。 */
function detectDebugLog() {
  fetch('/__local/ping', { cache: 'no-store' })
    .then((r) => r.ok ? r.json() : null)
    .then((d) => {
      DEBUG_LOG = !!(d && d.debug);
      if (DEBUG_LOG) debugLog('page.ready', location.href);
    })
    .catch(() => {});
}

/* 国际服登录请求最多等这么久。服务端自己的 urllib 超时可能叠加，
   所以网页这边也要有上限：网络不通时不能让按钮永远转圈。
   服务端登录 30s + 权限检查 30s 都能跑完；再慢就明确告诉用户超时。 */
const AOL_REQUEST_TIMEOUT_MS = 75000;

function aolTimeoutError() {
  const e = new Error('timeout');
  e.name = 'TimeoutError';
  return e;
}

/* 带超时的 fetch。只用于本机服务调用，避免国际服网络卡住时
   浏览器一直等下去；超时统一转成 TimeoutError，方便上面给出
   「网络超时、没有导入任何数据」的明确提示。 */
async function fetchWithTimeout(url, opts, timeoutMs) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    return await fetch(url, { ...opts, signal: ctrl.signal });
  } catch (err) {
    if (err && err.name === 'AbortError') throw aolTimeoutError();
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

/* 给国际服失败提示统一补一句「没有导入数据」和可用的后路。
   服务端/浏览器给出的具体原因放在前面，用户仍能看到原始报错。 */
function aolFailureHint(reason) {
  return (reason ? reason + '\n' : '')
    + '本次没有导入任何数据。\n'
    + '国际服接口在海外，当前网络可能连不上。可换网络/开代理后重试，'
    + '或改用「yurisaki」导出导入。';
}

async function loginGlobalAndFetch(account, password) {
  aolStatus('正在向官方验证账号…');
  let jobId = null;
  let stage = 'ping';
  try {
    const ping = await fetchWithTimeout('/__local/ping', { cache: 'no-store' }, 5000);
    if (!ping.ok) throw new Error('本地服务没有响应');
    const pingData = await ping.json().catch(() => ({}));
    DEBUG_LOG = !!pingData.debug;
    debugLog('aol.login.begin', 'port=' + (pingData.port || '?'));
    stage = 'login';

    const res = await fetchWithTimeout('/__local/fetch-global', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: account, password }),
    }, AOL_REQUEST_TIMEOUT_MS);
    const data = await res.json().catch(() => ({}));
    debugLog('aol.login.response', 'http=' + res.status +
      ' async=' + !!data.async + ' job=' + (data.job || '-') +
      ' stage=' + (data.stage || '-'));

    /* 登录阶段就失败（密码错、没开通 AOL、网络超时等）：
       只要服务端标了 stage=login 且没起任务，就把原因原样展示出来，
       不要再吞成一句笼统的「登录失败」。 */
    if (!data.async && (data.stage === 'login' || !res.ok)) {
      aolStatus(aolFailureHint(data.error || ('登录失败（HTTP ' + res.status + '）')), 'bad');
      return false;
    }
    if (res.ok && data.async && data.job) {
      jobId = data.job;
      aolStatus('登录成功，开始抓取成绩…', 'ok');
      try {
        /* pollFetchJob 只在「确实把成绩载入界面」后返回 true。失败时
           它已经在国际服状态栏写好原因，这里不能再吞掉结果。 */
        const loaded = await pollFetchJob(jobId, 900, aolSay, $('#aol-status'), true);
        if (!loaded) return false;
      } catch (e) {
        console.error('[global fetch] 轮询异常', e);
        aolStatus(aolFailureHint('抓取过程中出错：' +
          (e && e.message ? e.message : e)), 'bad');
        return false;
      }
      return true;
    }
    if (res.ok && data.ok) {
      /* 老服务端（同步返回）的兼容路径：同样自动载入 */
      onlineCache = {};
      await checkOnline(true);
      if (onlineCache.global && onlineCache.global.ok) {
        if (onlineServer !== 'global') switchServer('global');
        await useOfficialData(true);
        return true;
      }
      aolStatus(aolFailureHint('官方登录成功，但没有读取到成绩数据。'), 'bad');
      return false;
    }
    aolStatus(aolFailureHint(data.error || ('请求失败（HTTP ' + res.status + '）')), 'bad');
    return false;
  } catch (err) {
    debugLog('aol.error', (err && err.name ? err.name : 'Error') + ': ' +
      (err && err.message ? err.message : String(err)));
    if (err && err.name === 'TimeoutError') {
      if (stage === 'ping') {
        aolStatus('本地服务响应超时（5 秒）。请确认程序窗口还开着；本次没有导入任何数据。', 'bad');
      } else {
        aolStatus(aolFailureHint(
          '连接官方登录接口超时（等了 ' + Math.round(AOL_REQUEST_TIMEOUT_MS / 1000) + ' 秒）。'), 'bad');
      }
    } else if (jobId) {
      aolStatus(aolFailureHint('进度查询断了，任务可能还在跑，刷新页面可以接上。'), 'warn');
    } else {
      aolStatus(aolFailureHint('连不上本地服务，请确认程序窗口还开着。' +
        (err && err.message ? '（' + err.message + '）' : '')), 'bad');
    }
    return false;
  }
}

function bindAolLogin() {
  const btn = $('#btn-aol-login');
  const web = $('#btn-aol-web');
  if (btn) {
    btn.addEventListener('click', async () => {
      const accEl = $('#aol-account');
      const pwEl = $('#aol-password');
      const account = (accEl && accEl.value || '').trim();
      const password = (pwEl && pwEl.value || '');
      if (!account || !password) {
        aolStatus('请把账号和密码都填上。', 'bad');
        return;
      }
      btn.disabled = true;
      const old = btn.textContent;
      btn.textContent = '登录中…';
      const ok = await loginGlobalAndFetch(account, password);
      if (pwEl) pwEl.value = '';          /* 密码用完立刻清掉，不在页面上留 */
      btn.disabled = false;
      btn.textContent = old;
      if (ok) closeModal();
    });
  }
  if (web) {
    web.addEventListener('click', () => {
      const url = web.dataset.url || 'https://arcaea.lowiro.com/zh';
      window.open(url, '_blank', 'noopener');
    });
  }
}

/* 轮询抓取任务进度。服务端把慢活儿放后台，
   网页每隔一会儿问一次，就不会因为长请求超时。
   sayFn 可选：把状态写到别的元素（国际服和国服各用各的状态栏）。 */
async function pollFetchJob(jobId, maxSeconds, sayFn, statusEl, isGlobalFetch) {
  const say = sayFn || setQrStatus;
  /* 进度条挂在这个状态元素下面；不传就用国服那个（老行为） */
  const pgEl = statusEl || $('#qr-status');
  const limit = maxSeconds || 600;
  const t0 = Date.now();
  let lastStage = '';
  let missStreak = 0;           /* 连续查询失败次数 */
  for (;;) {
    if (Date.now() - t0 > limit * 1000) {
      removeFetchProgressBar(pgEl);
      debugLog('aol.job.timeout', 'after ' + limit + 's job=' + jobId);
      say('等了很久还没抓完，任务可能仍在后台继续。' +
        '刷新页面可以看到最新进度；本次还没有导入成绩。', 'warn');
      return false;
    }
    await new Promise(r => setTimeout(r, 700));
    let j;
    try {
      const q = jobId ? '?id=' + encodeURIComponent(jobId) : '';
      const r = await fetch('/__local/job' + q, { cache: 'no-store' });
      if (r.status === 404) {
        /* 只有服务端明确说「没有这个任务」才判定丢失 */
        removeFetchProgressBar(pgEl);
        debugLog('aol.job.lost', 'job=' + jobId);
        say(isGlobalFetch
          ? '抓取任务已丢失（服务可能重启过），请重新点「登录并抓取」。本次还没有导入成绩。'
          : '抓取任务已丢失（服务可能重启过），请重新扫码。', 'bad');
        return false;
      }
      if (!r.ok) throw new Error('HTTP ' + r.status);
      j = await r.json();
      missStreak = 0;
    } catch (e) {
      /* 单次查询失败（网络抖动、服务端忙）不算数，继续问。
         连续失败很多次才提示，避免一句「中断了」吓到用户。 */
      missStreak += 1;
      if (missStreak >= 12) {
        removeFetchProgressBar(pgEl);
        debugLog('aol.job.unreachable', 'job=' + jobId + ' misses=' + missStreak);
        say('连不上本地服务，抓取可能已经中断。' +
          '请确认程序窗口还开着，然后' +
          (isGlobalFetch ? '重新点「登录并抓取」。' : '重新扫码。') +
          '本次还没有导入成绩。', 'warn');
        return false;
      }
      say('进度同步中…（第 ' + missStreak + ' 次重试）');
      continue;
    }

    const secs = Math.round(j.elapsed || 0);
    const p = j.progress;

    if (j.state === 'running') {
      if (j.stage === 'build') {
        /* 抓取完成、正在整理数据。这里必须 continue（继续轮询等它跑完），
           以前误写成 return，会在 5/5 之后的整理阶段直接掐断轮询，
           页面就停在「正在整理」再也不动。 */
        say('成绩已抓取完毕，正在整理数据…（已用 ' + secs + ' 秒）');
        updateFetchProgressBar(99, pgEl);
        continue;
      }
      if (p && p.phase) {
        /* 没有具体数字的阶段（登录、连服务器）也要有反馈 */
        say(p.phase + '（已用 ' + secs + ' 秒）');
        continue;
      }
      if (p && p.diffs) {
        /* 两层进度：第几档（粗）+ 当前档抓了多少条（细） */
        const diffPart = p.label
          ? '第 ' + p.diff + '/' + p.diffs + ' 档 ' + p.label
          : '';
        let cntPart = '';
        /* 档位完成时 done/total 是「第几档/共几档」，不是条数，
           这种情况只显示档位，别算成「已抓 4/5 条」。 */
        const isCount = p.total > 0 && p.total !== p.diffs;
        let pct = Math.round((p.diff || 0) / p.diffs * 100);
        if (isCount) {
          const inner = Math.min(100, Math.round(p.done / p.total * 100));
          cntPart = ' · 已抓 ' + p.done + ' / ' + p.total + ' 条（' + inner + '%）';
          /* 整体进度 = 已完成的档 + 当前档内的完成度 */
          pct = Math.min(99, Math.round(((p.diff - 1) + inner / 100) / p.diffs * 100));
        }
        say('正在抓取成绩：' + diffPart + cntPart +
          ' · 已用 ' + secs + ' 秒');
        updateFetchProgressBar(pct, pgEl);
      } else {
        const label = { fetch: '正在连接官方服务器', build: '正在整理数据' };
        say((label[j.stage] || '处理中') + '…（已用 ' + secs + ' 秒）');
      }
      lastStage = j.stage;
      continue;
    }

    removeFetchProgressBar(pgEl);

    if (j.state === 'done') {
      const isGlobal = j.server === 'global' ||
        (j.server == null && isGlobalFetch);
      const label = isGlobal ? '国际服' : '国服';
      debugLog('aol.job.done', 'job=' + jobId + ' elapsed=' + secs + 's');
      say('成绩已抓取完毕，正在载入…', 'ok');
      onlineCache = {};
      /* 抓完直接把数据载进界面：以前只刷新了状态、要用户再点
         「使用官方数据」才看得到成绩，等于白抓一场。 */
      try {
        await checkOnline(true);
        const cached = onlineCache[isGlobal ? 'global' : 'cn'];
        if (!cached || !cached.ok) {
          debugLog('aol.job.load-failed', 'cache missing or not ok');
          say(label + '成绩已抓取，但读取数据失败，请点「使用官方数据」重试。', 'warn');
          return false;
        }
        /* 切到对应服务器再用它的数据，避免串号 */
        if (onlineServer !== (isGlobal ? 'global' : 'cn')) {
          switchServer(isGlobal ? 'global' : 'cn');
        }
        await useOfficialData(true);
      } catch (e) {
        console.error('[fetch job] 自动载入失败', e);
        debugLog('aol.job.load-error', e && e.message ? e.message : String(e));
        say(label + '成绩已抓取，但自动载入失败：' +
          (e && e.message ? e.message : e) + '　点「使用官方数据」重试。', 'warn');
        return false;
      }
      /* ★ 抓完必须把用户带回主页：以前只载入了数据，弹窗还开着、
         视野停在成绩页或弹窗上，用户以为「抓了但什么都没变」。
         顺序不能反：先关弹窗、再切视图，最后滚到顶。 */
      closeModal();
      switchView('b50');
      window.scrollTo({ top: 0, behavior: 'auto' });
      debugLog('aol.job.imported', 'job=' + jobId + ' server=' + j.server);
      say(label + '成绩已导入，正在刷新…', 'ok');
      toast(label + '成绩已导入');
      return true;
    }
    if (j.state === 'failed') {
      debugLog('aol.job.failed', 'job=' + jobId + ' stage=' + (j.stage || '-') +
        ' error=' + String((j && (j.error || j.log)) || '').slice(-200));
      showFetchError(j, null, null, say, pgEl, isGlobalFetch);
      return false;
    }
  }
}

/* 进度条：贴在「当前这个状态栏」下面的一条细横线。
   国际服和国服各有自己的状态元素，进度条必须跟着各自的状态走，
   否则国际服抓取时会把进度画到国服那一栏去。 */
let _progressAnchor = null;      /* 当前进度条挂在哪个状态元素下 */

function updateFetchProgressBar(pct, anchorEl) {
  const box = anchorEl || _progressAnchor || $('#qr-status');
  if (!box || !box.parentNode) return;
  _progressAnchor = box;
  let el = box._fetchBar;
  if (!el || !el.parentNode) {
    el = document.createElement('div');
    el.style.cssText = 'height:4px;border-radius:2px;background:rgba(255,255,255,.15);' +
      'margin:6px 0 0;overflow:hidden;';
    const inner = document.createElement('div');
    inner.style.cssText = 'height:100%;width:0;background:currentColor;' +
      'transition:width .3s ease;opacity:.75;';
    el.appendChild(inner);
    box.parentNode.insertBefore(el, box.nextSibling);
    box._fetchBar = el;
  }
  const inner = el.firstChild;
  if (inner) inner.style.width = Math.max(0, Math.min(100, pct)) + '%';
}

function removeFetchProgressBar(anchorEl) {
  const box = anchorEl || _progressAnchor;
  if (box && box._fetchBar) {
    box._fetchBar.remove();
    box._fetchBar = null;
  }
  _progressAnchor = null;
}

/* 失败时：把后端日志翻译成人话，并给「重试」按钮。
   国际服传入 isGlobal，额外说明本次没有导入数据、可改走 yurisaki；
   statusEl / sayFn 保证错误写在国际服自己的状态栏，而不是国服。 */
function showFetchError(data, kid, macKey, sayFn, statusEl, isGlobal) {
  const log = String((data && (data.log || data.error)) || '');
  const text = friendlyFetchError(log, data && data.stage);
  const main = isGlobal ? aolFailureHint(text.main) : text.main;
  (sayFn || setQrStatus)(main, text.level);
  if (!text.retry || !kid) return;
  const el = statusEl || $('#qr-status');
  if (!el) return;
  const b = document.createElement('button');
  b.className = 'btn ghost';
  b.textContent = '重试';
  b.style.marginLeft = '8px';
  b.onclick = async () => {
    b.disabled = true;
    b.textContent = '重试中…';
    await exchangeXDSession(kid, macKey);
  };
  el.appendChild(b);
}

/* 把抓取脚本的原始报错整理成用户能看懂的一句话。
   返回 { main, level, retry }：
     main  = 展示文案
     level = setQrStatus 用的样式类（bad / warn）
     retry = 是否值得提供一个「重试」按钮 */
function friendlyFetchError(log, stage) {
  const s = String(log || '');
  const gw = s.match(/HTTP\s*(502|503|504)/)
    || (s.includes('Gateway Time-out') || s.includes('Gateway Timeout')
        ? [null, '504'] : null);
  if (gw) {
    return {
      main: `服务器网关超时（HTTP ${gw[1]}）。这是官方服务器繁忙，不是你的账号问题，等十几秒再点重试通常就好。`,
      level: 'warn',
      retry: true,
    };
  }
  /* 服务端明确说「没有生效中的 Arcaea Online 订阅」（成绩接口回 1401）时，
     这是账号/订阅问题，重扫多少次都没用，要直接告诉用户。 */
  if (s.includes('没有生效中的 Arcaea Online 订阅') || /1401/.test(s)) {
    return {
      main: '成绩接口返回 1401：这个账号没有生效中的 Arcaea Online 订阅。'
        + '请先在 arcaea.xd.cn 开通/续费 Arcaea Online；'
        + '或者用另一个已订阅账号的浏览器 Cookie（下方「用 Cookie 抓取」）。',
      level: 'bad',
      retry: false,
    };
  }
  /* 不要放在下面的 HTTP 400 判断之后：这种情况日志里也带 HTTP 400，
     放在后面会被误判成「登录状态无效，请重新扫码」——而扫码其实成功了。 */
  if (s.includes('成绩接口拒绝这次会话')) {
    return {
      main: '扫码成功了，但成绩接口不认这次会话（服务端问题）。'
        + '请重新扫码一次；每次都这样就把 fetch-error.log 发给作者。',
      level: 'bad',
      retry: true,
    };
  }
  if (/HTTP\s*(400|401|403)/.test(s)) {
    return {
      main: '登录状态无效（' + (s.match(/HTTP\s*(400|401|403)/) || [''])[0]
        + '）。请重新扫码登录。',
      level: 'bad',
      retry: false,
    };
  }
  if (/没有在任何浏览器里找到|没有找到.*sid/.test(s)) {
    return {
      main: '没能读到登录状态。请在弹出的窗口里用 TapTap App 扫码登录。',
      level: 'bad',
      retry: false,
    };
  }
  if (/timed out|Timeout|超时/.test(s)) {
    return {
      main: '连接官方服务器超时。请检查网络后重试。',
      level: 'warn',
      retry: true,
    };
  }
  /* 兜底：保留最后一行，至少能看出是哪一步出错。
     注意这里是 JavaScript，取最后一行要用 split('\n')，
     写成 Python 的 splitlines() 会抛「不是函数」，
     把真正的错误原因整个盖掉。 */
  const last = (s.trim().split('\n').pop() || '').trim();
  return {
    main: `导入失败（${stage || '未知'}）${last ? '：' + last.slice(-120) : ''}`,
    level: 'bad',
    retry: true,
  };
}
const TABLE_URL = 'assets/tables/' + encodeURIComponent('Arcaea万能查分表7.3.10-模板.xlsx');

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
/* 每个服务器各自的检测结果。
   这里必须是 let：抓取完成、重新检测时都会整体替换成新对象
   （onlineCache = {}），用 const 会抛
   「Assignment to constant variable」——之前抓取一跑完就报这个。 */
let onlineCache = {};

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
  showProgress(el, 3, '正在连接…');
  try {
    /* 官方数据文件有几百 KB，用流式读取顺便报进度 */
    const res = await fetch(srv.file, { cache: 'no-store' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const total = Number(res.headers.get('Content-Length') || 0);
    let payload;
    if (res.body && res.body.getReader) {
      const reader = res.body.getReader();
      const chunks = [];
      let loaded = 0;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        chunks.push(value);
        loaded += value.length;
        showDownloadProgress(el, loaded, total);
      }
      const len = chunks.reduce((a, c) => a + c.length, 0);
      const merged = new Uint8Array(len);
      let off = 0;
      for (const c of chunks) { merged.set(c, off); off += c.length; }
      showProgress(el, 95, '正在解析…');
      payload = JSON.parse(new TextDecoder('utf-8').decode(merged));
    } else {
      payload = await res.json();
    }
    const meta = payload.meta || {};
    const charts = payload.scores ? payload.scores.length : 0;
    let ageDays = null;
    if (meta.fetchedAt) ageDays = (Date.now() / 1000 - meta.fetchedAt) / 86400;
    onlineCache[onlineServer] = { ok: true, charts, meta, ageDays, payload };
    showProgress(el, 100, '完成');
  } catch (err) {
    onlineCache[onlineServer] = { ok: false, err: err.message };
  }
  renderOnlineState(onlineCache[onlineServer]);
  /* 成功后稍等一下再收起，让用户看到 100% */
  setTimeout(() => hideProgress(el), 800);
}

/* 切换国际服 / 国服 */
function switchServer(key) {
  if (!SERVERS[key] || key === onlineServer) return;
  onlineServer = key;
  document.querySelectorAll('.server-tab').forEach((t) => {
    t.classList.toggle('active', t.dataset.server === key);
  });
  /* renderServerTexts 负责两个面板谁显示谁隐藏 */
  renderServerTexts();
  if (key === 'cn') setQrStatus('');
  const ast = $('#aol-status');
  if (ast) ast.textContent = '';
  checkOnline();
}

/* 按当前服务器刷新面板：国际服显示账号登录，国服显示扫码 */
function renderServerTexts() {
  const srv = SERVERS[onlineServer] || SERVERS.global;
  const isGlobal = onlineServer === 'global';
  const aolBox = $('#aol-box');
  if (aolBox) aolBox.classList.toggle('hidden', !isGlobal);
  const qr = $('#qr-box');
  if (qr) qr.classList.toggle('hidden', isGlobal);
  /* 「在浏览器打开官网」按钮跟着服务器走 */
  const web = $('#btn-aol-web');
  if (web) web.dataset.url = srv.loginUrl;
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
    + (m.unknownCharts ? ` · 未收录 <b>${m.unknownCharts}</b> 张` : '')
    + `　抓取于 ${esc(when)}${stale ? `（${Math.floor(st.ageDays)} 天前，建议重新抓取）` : ''}`;
  if (btn) btn.disabled = false;
}

/* 用官方数据载入 */
async function useOfficialData(silent) {
  const cur = onlineCache[onlineServer];
  if (!cur || !cur.ok) return;
  const srv = SERVERS[onlineServer] || SERVERS.global;
  const a_server = onlineServer;      /* 记住这份数据属于哪个服务器 */
  const payload = cur.payload;
  const meta = payload.meta || {};
  /* 未收录谱面（游戏刚更新、曲库里没有）：带成绩显示，定数/等级能反推就显示，推不出来显示「?」 */
  const unknownCharts = unknownRowsToCharts(payload.unknown);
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
    /* 官方接口带判定明细（pure/far/miss），记下来给准度与详情用 */
    if (row.pure != null) {
      chart.detail = {
        pure: Number(row.pure) || 0,
        far: Number(row.far) || 0,
        lost: Number(row.miss) || 0,
        clear: row.clear != null ? Number(row.clear) : null,
        time: row.time != null ? Number(row.time) : null,
        source: 'official',
      };
    }
  }
  state.maxKeys = maxKeys;
  state.belowMax = belowMax;
  /* 未收录谱面的成绩 / MAX / 判定明细，和曲库谱面同等对待 */
  for (const c of unknownCharts) {
    const r = c.row || {};
    const sc = Number(r.score) || 0;
    if (r.belowMax != null) belowMax.set(c.key, r.belowMax);
    if (sc <= 0) continue;
    if (r.belowMax === 0) { maxKeys.add(c.key); maxed++; scores.set(c.key, -1); }
    else scores.set(c.key, sc);
    if (r.pure != null || r.clear != null) {
      c.detail = {
        pure: Number(r.pure) || 0,
        far: Number(r.far) || 0,
        lost: Number(r.miss) || 0,
        clear: r.clear != null ? Number(r.clear) : null,
        time: r.time != null ? Number(r.time) : null,
        source: 'official',
      };
    }
  }
  state.officialMax = maxed;
  /* 官方接口抓取完成后：把游戏内昵称带进来（fetch_official_scores.py 会写 meta.playerName），
     没有昵称就留空，顶部条回退到「玩家」。 */
  const name = (meta && meta.playerName) || '';
  applyData({ scores, matched: scores.size, unmatched: skipped, source: name,
    extra: { name }, server: a_server, hasOwnMaxKeys: true,
    unknownCharts }, { name });
  if (!silent) {
    /* 自动载入（抓取完成后）不关弹窗、不多弹一次提示，
       交给调用方决定界面怎么收尾 */
    closeModal();
    toast(`已载入${srv.label}数据：${scores.size} 条成绩（MAX ${maxed}）`
      + (unknownCharts.length ? `，含 ${unknownCharts.length} 张未收录谱面` : ''));
  } else {
    toast(`${srv.label}成绩已导入：${scores.size} 条（MAX ${maxed}）`);
  }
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

/* ---------------- 导出：带个人成绩的万能查分表 ----------------

   做两件事：
     1. 下载空白模板（不含成绩）
     2. 把当前载入的成绩写进模板的 H 列，导出成新的 xlsx

   模板结构（第一个工作表）：A=idx B=曲目 C=曲包 D=等级 E=版本
                              F=难度 G=定数 H=分数 J=物量
   只写 H 列（分数），其余全是模板自带的曲目信息和公式，
   这样导出的文件既是完整查分表，又带着自己的成绩，回导也能识别。

   分数写法遵循查分表约定：-1 表示 MAX，0/空表示未游玩。 */
const TABLE_SHEET_NAME = 'Arcaea';

/* 取当前成绩表：idx|rc -> 分数 */
function collectScoresForExport() {
  const out = [];
  if (!state.songs) return out;
  for (const song of state.songs) {
    for (const d of song.diff) {
      const key = chartKey(song.idx, d.rc);
      const raw = state.scores.get(key);
      if (raw == null || raw === 0) continue;
      out.push({ idx: song.idx, rc: d.rc, score: raw });
    }
  }
  return out;
}

/* ---------------- xlsx 模板补分（保留原样式） ----------------

   模板里的表格样式、颜色、合并单元格、页面设置全在 xlsx 的其它部件里。
   SheetJS 社区版「读进来再写出去」会把它们统统丢掉，所以这里不重写整个
   工作簿，而是直接在模板的 zip 里改 H 列：
     解压工作表 XML -> 把 H 列空单元格填上分数 -> 压回去，其它部件原样复制。
   没有 deflate-raw 的老浏览器才退回 SheetJS 方案（能导出，但会掉样式）。 */

const _crcTable = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
    t[n] = c >>> 0;
  }
  return t;
})();

function crc32(u8) {
  let c = 0xFFFFFFFF;
  for (let i = 0; i < u8.length; i++) c = _crcTable[(c ^ u8[i]) & 0xFF] ^ (c >>> 8);
  return (c ^ 0xFFFFFFFF) >>> 0;
}

function hasZipCodec() {
  return typeof DecompressionStream === 'function' && typeof CompressionStream === 'function';
}

async function streamBytes(u8, stream) {
  const pipe = new Blob([u8]).stream().pipeThrough(stream);
  return new Uint8Array(await new Response(pipe).arrayBuffer());
}
function inflateRaw(u8) { return streamBytes(u8, new DecompressionStream('deflate-raw')); }
function deflateRaw(u8) { return streamBytes(u8, new CompressionStream('deflate-raw')); }

/* 从文件尾部找 ZIP 目录结束记录（EOCD） */
function findEocd(dv, len) {
  const min = Math.max(0, len - 22 - 65535);
  for (let i = len - 22; i >= min; i--) {
    if (dv.getUint32(i, true) === 0x06054b50) return i;
  }
  return -1;
}

/* 读 zip 中央目录：只记录每个条目的位置和大小，不解压 */
function readZip(buf) {
  const dv = new DataView(buf);
  const len = buf.byteLength;
  const eocd = findEocd(dv, len);
  if (eocd < 0) throw new Error('模板不是有效的 xlsx（找不到 zip 目录）');
  const count = dv.getUint16(eocd + 10, true);
  let cdOff = dv.getUint32(eocd + 16, true);
  const entries = new Map();
  const order = [];
  const dec = new TextDecoder('utf-8');
  for (let i = 0; i < count; i++) {
    if (cdOff + 46 > len || dv.getUint32(cdOff, true) !== 0x02014b50) {
      throw new Error('模板的 zip 目录损坏');
    }
    const flags = dv.getUint16(cdOff + 8, true);
    const method = dv.getUint16(cdOff + 10, true);
    const crc = dv.getUint32(cdOff + 16, true);
    const csize = dv.getUint32(cdOff + 20, true);
    const usize = dv.getUint32(cdOff + 24, true);
    const nameLen = dv.getUint16(cdOff + 28, true);
    const extraLen = dv.getUint16(cdOff + 30, true);
    const commentLen = dv.getUint16(cdOff + 32, true);
    const lho = dv.getUint32(cdOff + 42, true);
    if (flags & 0x08) throw new Error('模板 zip 带数据描述符，无法直接改写');
    const nameBytes = new Uint8Array(buf, cdOff + 46, nameLen);
    const localNameLen = dv.getUint16(lho + 26, true);
    const localExtraLen = dv.getUint16(lho + 28, true);
    const e = {
      name: dec.decode(nameBytes), nameBytes, flags, method, crc, csize, usize, lho,
      dataStart: lho + 30 + localNameLen + localExtraLen,
    };
    entries.set(e.name, e);
    order.push(e);
    cdOff += 46 + nameLen + extraLen + commentLen;
  }
  return { entries, order };
}

/* 解压一个条目 */
async function readZipEntry(buf, e) {
  const raw = new Uint8Array(buf, e.dataStart, e.csize);
  if (e.method === 0) return raw;
  if (e.method !== 8) throw new Error('不支持的 zip 压缩方式：' + e.method);
  return inflateRaw(raw);
}

/* 重建 zip：未改动的条目连压缩数据都原样搬运，只替换 patched 里的条目 */
function writeZip(buf, zip, patched) {
  const chunks = [];
  const cd = [];
  let offset = 0;
  const enc = new TextEncoder();
  for (const e of zip.order) {
    const p = patched.get(e.name);
    if (p) {
      const nb = enc.encode(e.name);
      const lh = new Uint8Array(30 + nb.length);
      const d = new DataView(lh.buffer);
      d.setUint32(0, 0x04034b50, true);   // 本地文件头
      d.setUint16(4, 20, true);           // version needed
      d.setUint16(6, 0x0800, true);       // UTF-8 文件名
      d.setUint16(8, p.method, true);
      d.setUint16(10, 0, true);           // 时间 0
      d.setUint16(12, 0x21, true);        // 日期 1980-01-01
      d.setUint32(14, p.crc, true);
      d.setUint32(18, p.csize, true);
      d.setUint32(22, p.usize, true);
      d.setUint16(26, nb.length, true);
      lh.set(nb, 30);
      chunks.push(lh, p.data);
      cd.push({ nb, method: p.method, crc: p.crc, csize: p.csize, usize: p.usize, local: offset, flags: 0x0800 });
      offset += lh.length + p.data.length;
    } else {
      const size = (e.dataStart - e.lho) + e.csize;
      chunks.push(new Uint8Array(buf, e.lho, size));
      cd.push({ nb: e.nameBytes, method: e.method, crc: e.crc, csize: e.csize, usize: e.usize, local: offset, flags: e.flags });
      offset += size;
    }
  }
  const cdStart = offset;
  for (const c of cd) {
    const h = new Uint8Array(46 + c.nb.length);
    const d = new DataView(h.buffer);
    d.setUint32(0, 0x02014b50, true);     // 中央目录项
    d.setUint16(4, 20, true);
    d.setUint16(6, 20, true);
    d.setUint16(8, c.flags, true);
    d.setUint16(10, c.method, true);
    d.setUint16(12, 0, true);
    d.setUint16(14, 0x21, true);
    d.setUint32(16, c.crc, true);
    d.setUint32(20, c.csize, true);
    d.setUint32(24, c.usize, true);
    d.setUint16(28, c.nb.length, true);
    d.setUint32(42, c.local, true);
    h.set(c.nb, 46);
    chunks.push(h);
    offset += h.length;
  }
  const eocd = new Uint8Array(22);
  const d = new DataView(eocd.buffer);
  d.setUint32(0, 0x06054b50, true);
  d.setUint16(8, cd.length, true);
  d.setUint16(10, cd.length, true);
  d.setUint32(12, offset - cdStart, true);
  d.setUint32(16, cdStart, true);
  chunks.push(eocd);
  return new Blob(chunks, { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
}

/* 找到工作表对应的 zip 条目（xl/worksheets/sheetN.xml） */
async function pickSheetEntry(buf, zip) {
  const wbEntry = zip.entries.get('xl/workbook.xml');
  if (wbEntry) {
    const wbXml = new TextDecoder('utf-8').decode(await readZipEntry(buf, wbEntry));
    const sheets = [...wbXml.matchAll(/<sheet\b([^>]*?)\/?>/g)].map((m) => m[1]);
    let chosen = null;
    for (const attrs of sheets) {
      const nm = /name="([^"]*)"/.exec(attrs);
      const id = /r:id="([^"]*)"/.exec(attrs);
      if (!chosen) chosen = { name: nm && nm[1], rid: id && id[1] };
      if (nm && nm[1] === TABLE_SHEET_NAME) { chosen = { name: nm[1], rid: id && id[1] }; break; }
    }
    if (chosen && chosen.rid) {
      const rels = zip.entries.get('xl/_rels/workbook.xml.rels');
      if (rels) {
        const rxml = new TextDecoder('utf-8').decode(await readZipEntry(buf, rels));
        const relRe = new RegExp('<Relationship\\b[^>]*Id="' + chosen.rid.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '"[^>]*>');
        const m = relRe.exec(rxml);
        if (m) {
          const target = /Target="([^"]*)"/.exec(m[0]);
          if (target) {
            let t = target[1].replace(/^\.?\//, '');
            const full = t.startsWith('xl/') ? t : 'xl/' + t;
            if (zip.entries.has(full)) return full;
          }
        }
      }
    }
  }
  /* 兜底：只有一个工作表时直接用它 */
  const ws = zip.order.filter((e) => /^xl\/worksheets\/sheet\d+\.xml$/.test(e.name));
  if (ws.length === 1) return ws[0].name;
  return null;
}

/* 工作表 XML：A 列 idx + F 列难度 -> 行号 */
function parseTemplateRows(xml) {
  const rowOf = new Map();
  const rowRe = /<row\b[^>]*\br="(\d+)"[^>]*>([\s\S]*?)<\/row>/g;
  let m;
  while ((m = rowRe.exec(xml))) {
    const r = Number(m[1]);
    const body = m[2];
    const cell = (col) => {
      const re = new RegExp('<c r="' + col + r + '"[^>]*?(?:/>|>([\\s\\S]*?)</c>)');
      const cm = re.exec(body);
      if (!cm || !cm[1]) return null;
      const v = /<v>([^<]*)<\/v>/.exec(cm[1]);
      return v ? v[1] : null;
    };
    const a = cell('A'), f = cell('F');
    if (a == null || f == null) continue;
    const idx = Number(a), rc = Number(f);
    if (!Number.isFinite(idx) || !Number.isFinite(rc)) continue;
    rowOf.set(chartKey(idx, rc), r);
  }
  return rowOf;
}

/* 把 rows（行号 -> 分数）写进 H 列，保留单元格原有样式（s 属性） */
function patchScoreColumn(xml, rows) {
  const written = new Set();
  const out = xml.replace(/<c r="H(\d+)"([^>]*?)(?:\/>|>([\s\S]*?)<\/c>)/g, (all, r, attrs, inner) => {
    const score = rows.get(Number(r));
    if (score == null) return all;
    written.add(Number(r));
    const clean = attrs.replace(/\s+t="[^"]*"/, '');
    return '<c r="H' + r + '"' + clean + '><v>' + score + '</v></c>';
  });
  return { xml: out, written };
}

/* 老浏览器兜底：SheetJS 重写（样式会掉，但至少能导出） */
async function buildFilledTableLegacy(buf, list) {
  await ensureXlsx();
  const wb = XLSX.read(toXlsxBytes(buf), { type: 'array', cellStyles: true });
  const name = wb.SheetNames.includes(TABLE_SHEET_NAME) ? TABLE_SHEET_NAME : wb.SheetNames[0];
  const ws = wb.Sheets[name];
  if (!ws) throw new Error('模板里找不到工作表');
  const range = XLSX.utils.decode_range(ws['!ref']);
  const rowOf = new Map();
  for (let r = range.s.r + 1; r <= range.e.r; r++) {
    const a = ws[XLSX.utils.encode_cell({ r, c: 0 })];
    const f = ws[XLSX.utils.encode_cell({ r, c: 5 })];
    if (!a || !f) continue;
    const idx = Number(a.v), rc = Number(f.v);
    if (!Number.isFinite(idx) || !Number.isFinite(rc)) continue;
    rowOf.set(chartKey(idx, rc), r);
  }
  let written = 0, missed = 0;
  for (const item of list) {
    const r = rowOf.get(chartKey(item.idx, item.rc));
    if (r == null) { missed++; continue; }
    ws[XLSX.utils.encode_cell({ r, c: 7 })] = { t: 'n', v: item.score };
    written++;
  }
  if (range.e.c < 7) { range.e.c = 7; ws['!ref'] = XLSX.utils.encode_range(range); }
  return { wb, written, missed };
}

/* 生成带成绩的查分表：优先 zip 直改（保留样式） */
async function buildFilledTable() {
  const list = collectScoresForExport();
  if (!list.length) throw new Error('还没有载入任何成绩，先载入成绩再导出');

  const res = await fetch(TABLE_URL, { cache: 'no-store' });
  if (!res.ok) throw new Error('模板文件读取失败（' + res.status + '）');
  const buf = await res.arrayBuffer();

  if (!hasZipCodec()) return buildFilledTableLegacy(buf, list);

  const zip = readZip(buf);
  const sheetName = await pickSheetEntry(buf, zip);
  if (!sheetName) throw new Error('模板里找不到工作表');
  const entry = zip.entries.get(sheetName);
  const xml = new TextDecoder('utf-8').decode(await readZipEntry(buf, entry));

  const rowOf = parseTemplateRows(xml);
  const rows = new Map();
  let missed = 0;
  for (const item of list) {
    const r = rowOf.get(chartKey(item.idx, item.rc));
    if (r == null) { missed++; continue; }
    rows.set(r, item.score);
  }
  if (!rows.size) throw new Error('模板里找不到任何对应谱面，确认一下模板版本');

  const patched = patchScoreColumn(xml, rows);
  missed += rows.size - patched.written.size;

  const outBytes = new TextEncoder().encode(patched.xml);
  const deflated = await deflateRaw(outBytes);
  const p = deflated
    ? { method: 8, crc: crc32(outBytes), csize: deflated.length, usize: outBytes.length, data: deflated }
    : { method: 0, crc: crc32(outBytes), csize: outBytes.length, usize: outBytes.length, data: outBytes };
  const blob = writeZip(buf, zip, new Map([[sheetName, p]]));
  return { blob, written: patched.written.size, missed };
}

/* 下载：空白模板 */
async function downloadBlankTable() {
  const link = document.createElement('a');
  link.href = TABLE_URL;
  link.download = 'Arcaea万能查分表7.3.10-模板.xlsx';
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  toast('正在下载空白模板（不含成绩）');
}

/* 下载：带上当前成绩 */
async function downloadFilledTable() {
  const btn = $('#btn-table-export');
  if (btn) { btn.disabled = true; btn.textContent = '生成中…'; }
  try {
    const result = await buildFilledTable();
    let blob = result.blob;
    if (!blob) {   // 老浏览器兜底路径
      const out = XLSX.write(result.wb, { bookType: 'xlsx', type: 'array' });
      blob = new Blob([out], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    }
    const d = new Date();
    const stamp = d.getFullYear()
      + String(d.getMonth() + 1).padStart(2, '0')
      + String(d.getDate()).padStart(2, '0');
    const fname = 'Arcaea万能查分表-成绩-' + stamp + '.xlsx';
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = fname;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    toast(result.missed
      ? `已导出 ${result.written} 条成绩（${result.missed} 条在模板里找不到对应谱面）`
      : `已导出 ${result.written} 条成绩`);
  } catch (err) {
    toast(err.message || '导出失败');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '导出成绩表'; }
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
    /* 官方接口带判定明细（pure/far/miss），记下来给准度与详情用 */
    if (row.pure != null) {
      chart.detail = {
        pure: Number(row.pure) || 0,
        far: Number(row.far) || 0,
        lost: Number(row.miss) || 0,
        clear: row.clear != null ? Number(row.clear) : null,
        time: row.time != null ? Number(row.time) : null,
        source: 'official',
      };
    }
  }
  state.officialMax = officialMax;
  state.maxKeys = maxKeys;
  state.belowMax = belowMax;
  const name = used.label;
  /* noCache：示例数据不写进浏览器缓存；demo：不显示账号来源标签 */
  const isDemo = /demo\.json$/i.test(String(used.url || '')) || used.demo === true;
  const result = { scores, matched: scores.size, unmatched: skipped, source: name,
    extra: { name }, noCache: true, demo: isDemo, hasOwnMaxKeys: true };
  applyData(result, { name });
  /* 示例数据 = 程序生成的假数据：不需要限制下载，只标注来源 */
  setDemoMode(true);
  /* applyData 里为了切数据源先把 demoMode 关了，这里重新打开后要重画顶部条，
     否则会一直显示「本地存档」 */
  renderPlayerBar();
  const ver = state.songsMeta && state.songsMeta.gameVersion;
  const meta = payload.meta || {};
  const maxed = meta.maxed != null ? `（其中 MAX ${meta.maxed} 条）` : '';
  toast(`已载入${name}：${scores.size} 条成绩${maxed}${skipped ? `，${skipped} 条对不上已跳过` : ''}${ver ? ' · 曲目 ' + ver : ''}`);
}

/* ---------------- 检查更新（界面按钮） ----------------
   启动时 start.py 最多等 3 秒，超时就把检查转到后台、先进界面。
   用户想立刻确认版本时点这个按钮：本地服务会再查一次（同样 3 秒上限），
   有新版本就弹窗询问是否下载；整包更新会替换 exe 并自动重启。 */
async function checkUpdateNow() {
  const btn = $('#btn-check');
  if (!btn) return;
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = '检查中…';
  try {
    const res = await fetch('/__local/check_update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    const d = await res.json().catch(() => ({}));
    if (!d.ok) {
      toast(d.message || d.error || '检查更新失败（本地服务未就绪？请用 start.py/exe 启动）');
      return;
    }
    if (!d.hasUpdate) {
      toast(`已是最新版本 v${d.local || ''}`);
      return;
    }
    const lines = [`发现新版本 v${d.remote}（当前 v${d.local}）`];
    if (d.exeNewer) lines.push('本次更新了程序功能，需要下载整包（约 20MB）并在完成后自动重启。');
    else if (d.pending) lines.push(`有 ${d.pending} 个资源需要更新。`);
    if (d.notes) lines.push('更新说明：' + d.notes);
    lines.push('');
    lines.push('是否现在下载并应用？');
    if (!window.confirm(lines.join('\n'))) return;

    btn.textContent = '下载中…';
    const r2 = await fetch('/__local/apply_update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    const d2 = await r2.json().catch(() => ({}));
    if (!d2.ok) {
      toast(d2.error || d2.message || '更新失败');
      return;
    }
    toast(d2.message || '更新完成');
    if (d2.restart) {
      /* 整包替换后程序会自己重启，等服务回来再刷新 */
      let tries = 0;
      const timer = setInterval(async () => {
        tries++;
        try {
          await fetch('/__local/ping', { cache: 'no-store' });
          clearInterval(timer);
          location.reload();
        } catch (e) {
          if (tries > 30) clearInterval(timer);
        }
      }, 1000);
    } else {
      setTimeout(() => location.reload(), 1200);
    }
  } catch (err) {
    toast('检查更新失败：' + (err && err.message ? err.message : err));
  } finally {
    if (!(btn.textContent === '下载中…')) {
      btn.disabled = false;
      btn.textContent = old;
    }
  }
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
  /* 进度统计的难度切换 */
  const psTabs = $('#ps-tabs');
  if (psTabs) {
    psTabs.addEventListener('click', (e) => {
      const btn = e.target.closest('.ps-tab'); if (!btn) return;
      statRc = btn.dataset.rc;
      psTabs.querySelectorAll('.ps-tab').forEach((b) => b.classList.toggle('active', b === btn));
      renderProgressPanel();
    });
  }
  $('#btn-load').addEventListener('click', openModal);
  $('#btn-demo').addEventListener('click', loadDemo);
  const btnExportB50 = $('#btn-export-b50');
  if (btnExportB50) btnExportB50.addEventListener('click', () => exportChartsImage('b50'));
  const btnExportLevel = $('#btn-export-level');
  if (btnExportLevel) btnExportLevel.addEventListener('click', () => exportChartsImage('level'));
  const btnExportMax50 = $('#btn-export-max50');
  if (btnExportMax50) btnExportMax50.addEventListener('click', () => exportChartsImage('max50'));
  const btnExportPm50 = $('#btn-export-pm50');
  if (btnExportPm50) btnExportPm50.addEventListener('click', () => exportChartsImage('pm50'));
  bindImagePreview();
  const btnUpdate = $('#btn-check');
  if (btnUpdate) btnUpdate.addEventListener('click', checkUpdateNow);

  /* 查分表下载菜单：空白模板 / 带成绩导出 */
  const tableMenu = $('#table-menu');
  const openTableMenu = () => {
    /* 打开时刷新「导出」按钮的可用状态 */
    const btn = $('#btn-table-export');
    const hint = $('#export-hint');
    const n = collectScoresForExport().length;
    if (btn) btn.disabled = n === 0;
    if (hint) {
      hint.textContent = n
        ? `（当前 ${n} 条成绩）`
        : '（先载入成绩才能用）';
    }
    if (tableMenu) tableMenu.classList.add('show');
  };
  const closeTableMenu = () => {
    if (tableMenu) tableMenu.classList.remove('show');
  };
  const m = $('#btn-table-menu');
  if (m) m.addEventListener('click', openTableMenu);
  if (tableMenu) {
    tableMenu.addEventListener('click', (e) => {
      if (e.target.id === 'table-menu' || e.target.dataset.close === 'table-menu') closeTableMenu();
    });
  }
  const blankBtn = $('#btn-table-blank');
  if (blankBtn) blankBtn.addEventListener('click', () => { downloadBlankTable(); closeTableMenu(); });
  const exportBtn = $('#btn-table-export');
  if (exportBtn) exportBtn.addEventListener('click', async () => {
    await downloadFilledTable();
    closeTableMenu();
  });
  /* 查分表页签里的「下载万能查分表」链接也打开同一个菜单 */
  document.querySelectorAll('[data-open="table-menu"]').forEach((el) => {
    el.addEventListener('click', (e) => { e.preventDefault(); openTableMenu(); });
  });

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
  const migrateOldBtn = $('#btn-migrate-old');
  if (migrateOldBtn) migrateOldBtn.addEventListener('click', migrateLegacyCache);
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
  /* 扫码走不通时：读取浏览器登录状态 */
  const cnCookieBtn = $('#btn-cn-cookie');
  if (cnCookieBtn) cnCookieBtn.addEventListener('click', fetchCNFromBrowser);
  /* 最后兜底：手动粘贴浏览器 Cookie */
  const cnPasteBtn = $('#btn-cn-cookie-paste');
  if (cnPasteBtn) cnPasteBtn.addEventListener('click', fetchCNWithPastedCookie);
  /* yurisaki */
  const ysBtn = $('#btn-ys-fetch');
  if (ysBtn) ysBtn.addEventListener('click', fetchYurisaki);
  const ysOpen = $('#btn-ys-open');
  if (ysOpen) ysOpen.addEventListener('click', openYurisakiPage);
  const ysFile = $('#btn-ys-file');
  if (ysFile) ysFile.addEventListener('click', pickYurisakiFile);
  const ysIn = $('#ys-suffix');
  if (ysIn) ysIn.addEventListener('keydown', (e) => { if (e.key === 'Enter') fetchYurisaki(); });
  /* 国际服 / 国服切换 */
  document.querySelectorAll('.server-tab').forEach((t) => {
    t.addEventListener('click', () => switchServer(t.dataset.server));
  });
  /* 国际服账号登录，以及面板初始显示状态 */
  bindAolLogin();
  renderServerTexts();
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
    if (chip && chip.dataset.level) {
      state.level = chip.dataset.level === 'unknown' ? 'unknown' : Number(chip.dataset.level);
      renderLevel();
      return;
    }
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

  /* 按等级 / 按难度查询的三个筛选：勾选变化只重绘对应列表 */
  [
    ['#level-unplayed', 'levelOnlyUnplayed', renderLevel],
    ['#level-not-pm', 'levelOnlyNotPm', renderLevel],
    ['#level-not-zero-loss', 'levelOnlyNotZeroLoss', renderLevel],
    ['#diff-unplayed', 'diffOnlyUnplayed', renderDiff],
    ['#diff-not-pm', 'diffOnlyNotPm', renderDiff],
    ['#diff-not-zero-loss', 'diffOnlyNotZeroLoss', renderDiff],
  ].forEach(([sel, key, redraw]) => {
    const el = $(sel);
    if (el) el.addEventListener('change', (e) => { state[key] = e.target.checked; redraw(); });
  });
  let searchTimer = null;
  $('#level-search').addEventListener('input', (e) => {
    state.levelSearch = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(renderLevel, 180);
  });
  /* 按等级查询：排序 */
  bindSortBox('#level-sort', 'levelSort', renderLevel);

  /* ---- 按难度查询 ---- */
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
    if (e.key === 'Escape') { closeImagePreview(); closeModal(); closeDetail(); }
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

/* 页面刷新后，如果后台还有抓取任务在跑，自动接上进度条。
   以前刷新会直接回到「没登录」的空状态，用户以为白等了。 */
async function resumeRunningJob() {
  try {
    const r = await fetch('/__local/job', { cache: 'no-store' });
    if (!r.ok) return;
    const j = await r.json();
    if (!j || j.state !== 'running') return;
    /* 按任务所属服务器决定挂到哪个状态栏，别画错位置 */
    const isGlobal = j.server === 'global';
    const statusEl = isGlobal ? $('#aol-status') : $('#qr-status');
    if (!statusEl) return;
    const say = isGlobal ? aolSay : setQrStatus;
    say('检测到后台还在抓取成绩，已重新接上进度…');
    pollFetchJob(j.id, null, say, statusEl, isGlobal);
  } catch (e) { /* 服务没开就算了，不用打扰用户 */ }
}

/* 把未捕获的异常显示到界面上，而不是只在控制台里躺着。

    以前同步/异步代码里出错（例如对 const 赋值），用户只看到一句
    「抓取过程中出错：Assignment to constant variable」完全无从下手，
    我们也拿不到行号。这里统一捕获，把第一条堆栈贴到状态栏，
    现场就能定位是哪一行。 */
window.addEventListener('error', (e) => {
  const msg = '脚本错误：' + e.message +
    (e.lineno ? '（app.js 第 ' + e.lineno + ' 行）' : '');
  if (typeof aolStatus === 'function') aolStatus(msg, 'bad');
  if (typeof setQrStatus === 'function') setQrStatus(msg, 'bad');
});
window.addEventListener('unhandledrejection', (e) => {
  const r = e.reason;
  const msg = '未处理的异常：' + (r && r.message ? r.message : String(r));
  if (typeof aolStatus === 'function') aolStatus(msg, 'bad');
  if (typeof setQrStatus === 'function') setQrStatus(msg, 'bad');
});

document.addEventListener('DOMContentLoaded', () => {
  boot();
  detectDebugLog();
  setTimeout(resumeRunningJob, 1200);
});
