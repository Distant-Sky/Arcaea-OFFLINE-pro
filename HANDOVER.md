# 交接文档 · Arcaea 万能查分表 / Arcaea OFFLINE pro

> 交接时间：2026-12-14。代码基线 `392fded`（= 当时 `origin/main`），本文随 `69abe63` 入库。
> 本文只覆盖**本项目**（查分表网站 + 打包出来的 OFFLINE pro 桌面版），不涉及其他仓库/程序。

---

## 0. 一句话认识这个项目

同一套前端代码，两种交付形态：

1. **网页版「Arcaea 万能查分表」**：纯静态站点（`index.html + js/app.js + data/ + assets/`），
   导入玩家自己的成绩（万能查分表 xlsx / 存档 CSV/JSON / yurisaki 导出 / 官方接口），
   算 PTT、Best50、按等级/难度查询、推荐游玩，并能**导出一份带自己成绩的万能查分表 xlsx**。
2. **桌面版「Arcaea OFFLINE pro」**：`build_exe.py` 用 PyInstaller 把同一套站点 + 一个本地
   HTTP 服务（`tools/serve.py`，由 `start.py` 启动）打成单文件 exe，功能与网页版完全一致，
   额外带：本机数据准备、官方成绩抓取、**自动更新（含 exe 自替换）**。

网页版是本体，exe 只是「本地服务器 + 启动器」的外壳。改 UI/逻辑一律改前端文件，
exe 里没有第二套代码。

---

## 1. 环境与仓库

| 项 | 值 |
|---|---|
| 仓库根目录 | `D:\apk\tools\查分表网站` |
| Git remote | `https://github.com/Distant-Sky/Arcaea-OFFLINE-pro.git`（`origin/main`） |
| 应用版本 | `APP_VERSION = '1.2.1-dev'`（`tools/app_config.py`），最近发布的是 1.2.0 |
| 运行时 Python | `D:\anaconda\python.exe`（3.12.7）——项目脚本都按这个跑 |
| 系统 Python | PATH 里的 `python` 是 3.13.3，`py_compile`/小工具也能用；**exe 打包只用 3.12** |
| Node | `C:\Program Files\nodejs\node.exe`（v22.15.0），只用于 `tools/test_xlsx_patch.js` |
| 依赖 | `requests openpyxl xlrd`（`pip install` 即可；xlrd 只有读老 .xls 时才用到） |
| 用户文档 | `README.md`（面向玩家：怎么用、导入格式、隐私说明） |
| 前端 | 原生 JS，无构建步骤，无 npm 依赖（SheetJS 已 vendored 成 `js/xlsx.full.min.js`） |

> ⚠ `git` 的全局/仓库配置里有一个已失效的代理 `http.proxy=127.0.0.1:29290`，
> 直接 `git push` 会报 `Failed to connect to github.com ... over proxy`。
> 在本机推送/拉取时用：`git -c http.proxy= -c https.proxy= push origin main`（代理真的开着时才需要代理）。

---

## 2. 目录地图

```
D:\apk\tools\查分表网站\
├─ index.html                  # 唯一页面，全部结构/文案（约 16KB）
├─ css/app.css                 # 全部样式（约 200KB，无预处理器）
├─ js/app.js                   # 全部前端逻辑（约 4000 行，单文件，分区注释见 §5）
├─ js/xlsx.full.min.js         # SheetJS 0.20.3（vendored，勿升级——见 §10.1）
├─ app_entry.py                # exe 入口（PyInstaller 用）
├─ start.py                    # 启动器：数据准备 → 更新检查 → 起服务 → 开浏览器
├─ build_exe.py                # 打包脚本 → dist/ArcaeaOFFLINEpro.exe
├─ data/
│  ├─ songs.json               # 曲库（曲目+谱面+定数+物量+曲包名+INS 标记），前端唯一数据源
│  ├─ pack_names.json          # 曲包显示名映射 {songs:[...], packs:[...]}
│  ├─ packlist.json            # 游戏 packlist 原始结构（pack_names 的兜底数据源）
│  └─ players/demo.json        # 示例数据（假数据）；其余 players/* 不入库
├─ assets/
│  ├─ tables/Arcaea万能查分表7.3.1-模板.xlsx   # 导出用的模板（310KB，保留公式/样式）
│  ├─ jackets_sm/*.webp        # 封面缩略图（入库，随更新包下发）
│  └─ img/layouts/*.png        # 游戏 UI 素材（难度牌、登录页、背景等）
├─ tools/                      # Python 维护脚本 + 测试（见下）
├─ updates/manifest.json       # 增量更新清单（发版产物，入库；manifest-*.json 不入库）
└─ HANDOVER.md                 # 本文
```

`tools/` 里真正会随 exe 发布/运行时调用的只有一部分（`build_exe.py` 里有白名单），
其余（`verify*.py`、`test_*.py`、`snap.py`、`shot.py` 等）是维护/测试脚本，不进 exe。

---

## 3. 快速上手

### 3.1 本地跑网页版（开发用）

```powershell
cd D:\apk\tools\查分表网站
D:\anaconda\python.exe start.py                 # 默认 27801 端口，自动开浏览器
D:\anaconda\python.exe start.py --port 8080 --no-browser --no-update
```

只要静态服务、不跑启动器：

```powershell
D:\anaconda\python.exe tools\serve.py             # 直接 serve.py 默认端口也是 27801
```

打开 `http://127.0.0.1:<端口>/` 即可。`serve.py` 提供的前端可调用接口：
`/__local/ping`、`/__local/fetch-cn`、`/__local/fetch-global`、`/__local/job`、
`/__local/yurisaki`、`/__local/check_update`、`/__local/apply_update`。

### 3.2 打包 exe

```powershell
D:\anaconda\python.exe build_exe.py
# 产物：dist\ArcaeaOFFLINEpro.exe（约 22MB，单文件）
```

> README 里写的「产物：dist/查分站.exe」是旧名，**实际产物是 `dist/ArcaeaOFFLINEpro.exe`**。
> 打包时只收 `ADD_DATA` 白名单里的路径；新增运行时需读的数据文件记得加进去。
> Win7 兼容要求 Python 3.8 + PyInstaller 5.13.2 打包（用 3.12 打出来的只支持 Win8.1+）。

### 3.3 数据重新生成（改了曲库/表时才需要）

```powershell
D:\anaconda\python.exe tools\make_pack_names.py   # 曲包名 ← 万能查分表「曲包」列
D:\anaconda\python.exe tools\export_songs.py      # 曲库 ← songlist.json + parsedconstant.csv
D:\anaconda\python.exe tools\make_table_template.py  # 模板 ← 桌面原版查分表
D:\anaconda\python.exe tools\make_demo_data.py    # 示例数据
```

---

## 4. 数据管线（谁生成什么）

```
桌面原表 Arcaea 万能查分表7.3.1.xlsx ──make_table_template.py──▶ assets/tables/*-模板.xlsx（清 H 列，其余不动）
        │                                                     ▲
        └──make_pack_names.py──▶ data/pack_names.json ────────┘ 导出时套用
游戏曲库 songlist.json + parsedconstant.csv ──export_songs.py──▶ data/songs.json
（素材默认取 D:\apk\tools\素材与脚本，可用命令行参数指定）
```

- **`data/songs.json`** 是前端的唯一数据源：每首歌含 `title/set/bg/version/jacket`，
  每个谱面含 `idx/ratingClass/rating/difficulty(note 物量)/ins`。
  - 曲包名（`pack`）已直接用查分表口径（`make_pack_names.py` 的结果），不是游戏内 packlist 名。
  - `ins: true` 由 `export_songs.py` 自动识别（songlist 里 `ratingClass=3` 且带 `ratingClassAlias`），
    以后官方再出 INS 谱面不需要改代码。
- **`assets/jackets_sm/`** 封面按 `data/songs.json` 的 `jacket` 字段找 `xxx.webp`；
  缺图时前端回退到占位图（不会报错）。
- **`data/players/`** 是玩家成绩缓存（启动器抓的官方成绩写这里），**绝不入库**；
  `demo.json` 除外（程序生成的假数据）。
- 等级：前端一律**由定数推标级**（`levelFromConstant`，定数小数 .7 起算 +，如 9.7→9+；dropdead 例外），
  不依赖查分表的「等级」列。`export_songs.py` 里还留着一个旧表的等级列输入（`LEVEL_SOURCES`，
  读 `~/Desktop/Arcaea 万能查分表6.13.2.xls`）只作兼容参考，换电脑/换表名时不用处理它。
- `data/songs.json` 里 `const`（定数）与 `notes`（物量）来自 `parsedconstant.csv`；两者是 PTT/MAX 计算的基础。

---

## 5. 前端逻辑地图（`js/app.js`）

单文件，按注释分区（行号以 `392fded` 为准，只作定位参考）：

| 区 | 行 | 内容 |
|---|---|---|
| 状态 / 工具 | 39~105 | `state`、`$`/`esc`/`num`/`clamp`/`fmtScore` |
| PTT 公式 | 105~308 | `scoreToPtt` / `scoreToStep` / `scoreToPure` / `exactPureOf` / `scoreNeededForPtt`（分数↔ptt 反推、MAX 处理、推荐分数对齐）、`isPmScore`/`normScore`/`maxScoreOf`（满分 = 1e7 + 物量） |
| 未收录谱面 | 308 | 游戏更新早于曲库时，导入的谱面临时合成条目 |
| 等级→标级 | 373 | `levelFromConstant`（定数 .7 起算 +：9.7→9+）、`levelToLabel`、`labelToLevel`、`levelIndexOf`（配色）；`LEVEL_EXCEPTIONS` 里是 dropdead FTR=8+ |
| xlsx 按需加载 | 420~448 | `ensureXlsx()` 动态插 `<script src="js/xlsx.full.min.js">`，首屏不加载 1.5MB 组件 |
| 数据加载 | 448 | `loadSongs()`、封面回退 |
| 解析 | 557~793 | 万能查分表 xlsx/xls（`parseWorkbook`/`parseTableText`）、CSV/JSON（`parseCsvScores`/`parseJsonScores`/`parseYurisakiCsv`）、yurisaki 导出包 zip（`unzipText` 2152，内置 zip 解析） |
| 计算/渲染 | 793~1606 | `computePlayer`(802) 算 PTT/B50/MAX、难度徽章 `diffBadge(rc, numberText, scale, ins)`、谱面卡、Best50、按等级/难度查询、推荐游玩、进度统计、详情弹窗 |
| 背景 | 1606~1729 | 背景轮换（`startBgRotation`）+ 背景粒子（`startParticles`） |
| 缓存 | 1772~2135 | 多账号槽 localStorage：`arcaea.scoreSlot.v1:<slot>`、`arcaea.activeSlot.v1`；示例数据不占槽 |
| 抓取 | 2135~3235 | yurisaki 后缀抓包、国服扫码（XD SDK）、国际服账号密码、官方接口 |
| 导出 | 3235~3682 | 见 §6 |
| 更新 | 3682~3753 | 「检查更新」按钮 → `/__local/check_update` |
| 启动 | 3753~end | `boot()`：加载曲库 → 恢复上次槽/示例数据 → 绑定事件 |

关键常量：

- `CFG.dataUrl = 'data/songs.json'`
- `DIFF_UI` / `DIFF_UI_INS`：难度牌（`assets/img/layouts/diff_maxrecall_*.png` / `diff_maxrecall_ins.png`），
  含数字在牌面上的 `numX/numY/numW/numH` 微调参数
- `TABLE_URL = 'assets/tables/Arcaea万能查分表7.3.1-模板.xlsx'`（**换模板文件名必须同步改这里**）
- `TABLE_SHEET_NAME = 'Arcaea'`：导出时优先找这个名字的工作表（找不到再找名字含 Arcaea 的）

---

## 6. 万能查分表模板 + 导出（本项目最脆弱的环节，重点看）

### 6.1 模板

`assets/tables/Arcaea万能查分表7.3.1-模板.xlsx` 由 `tools/make_table_template.py` 生成：
**只清空 H 列（分数），其它一律不动**——I~N 的 ptt/准度/评价分公式、P~Y 的等级统计、
AC~AI 的爬梯计算器、全部样式/列宽/合并单元格都保留。
模板的 `styles.xml` 与桌面原表逐字节一致（310KB → 这也是它比 197KB 版本「大」的原因）。

> 如果以后改表：重新生成模板后，**导出 xlsx 的「保留样式」逻辑必须再验证一遍**（§9）。

### 6.2 导出原理（为什么不用 SheetJS 重写）

SheetJS 读入再写出会**丢掉大部分样式**（实测导出表里大量单元格的样式索引退化为默认值，
和桌面原表对不上）。所以 `downloadFilledTable()` 走的是「zip 内打补丁」：

1. `readZip()` 解析模板 zip 的中央目录（手写 EOCD/中央目录解析，见 `crc32`~`writeZip`，3282~3420）；
2. `pickSheetEntry()` 找到目标工作表 XML；
3. `parseTemplateRows(xml)` 建「(idx, 难度) → 行号」映射（读 A 列 idx、F 列难度）；
   `patchScoreColumn()` 用正则替换 `<c r="H<行号>">` 的 `<v>` 值，**其余属性原样保留**
   （包括 `s=` 样式索引），只去掉类型属性 `t=`；
4. `writeZip()` 重新计算 CRC/大小写回 zip（未改的条目原样拷贝）。

函数清单：`collectScoresForExport`(3250) → `readZip`(3309) → `pickSheetEntry`(3420) →
`patchScoreColumn`(3480) → `buildFilledTable`(3521) → `downloadFilledTable`(3571)。

约束/兜底：

- 只填 **H 列**（表结构依赖这个位置，改列必须同时改模板和这里的列号逻辑）。
- 旧浏览器没有 `DecompressionStream`（`hasZipCodec()` 为假）时退回 `buildFilledTableLegacy`：
  解析出分数后**重写工作簿**（样式会丢，但文件能打开）——不要删这个兜底。
- `buildFilledTable()` 先 `fetch(TABLE_URL)`（`cache:'no-store'`）取模板，失败报「模板文件读取失败（状态码）」。
- 导出表能被网站自己「导入万能查分表」完整读回（已测）。

---

## 7. INS 难度（7.3.1 新增，2026-12 完成）

- 游戏里 INS 是**特殊的 BYD 谱面**：`ratingClass` 仍是 3，靠 `ratingClassAlias` 区分。
- 前端：`rcName(chart)` 对 `chart.ins` 返回 `'INS'`；徽章用 `diff_maxrecall_ins.png`（`DIFF_UI_INS`），
  `diffBadge(rc, numberText, scale, ins)` 里 INS 走独立分支（`diffUi(rc, ins)` 选素材）。**统计/筛选/PTT 仍按 BYD 算**（不要改成 ETR 之类的新档位）。
- 当前 INS 谱面（7.3.1）：DEINOS PHAINEIN(10.7/11.4)、Cataclysm Cry(10.4/11.2)、
  DREAD AREA(10.1)、Riven Pilgrimage(9.6)，曲包 **Divine Oblivion**（EX 难度键）。
- 导出 xlsx：INS 谱面直接写自己那一行（与 BYD 行不同行），无需特殊处理。

---

## 8. 更新机制与发版

### 8.1 客户端（start.py / updater.py）

1. 启动 → `step_songs` 检查 `data/songs.json` → `step_demo` → `step_official`（有缓存就不重复抓）→
   `step_anomaly` → `step_update`；
2. `step_update` 调 `updater.py`：从 Release API 找**最新版本里的 `manifest-*.json`**（按版本号排序），
   比对 `APP_VERSION` + 本地文件哈希，列出待下载文件；
3. 下载写到 `data_extra/`（增量覆盖目录，`serve.py` 的 `overlay_root()` 优先读它），exe 更新则下载新 exe、
   写入替换脚本、进程退出后自替换重启；
4. 页面「检查更新」按钮 → `/__local/check_update`（走同一套逻辑）。

### 8.2 发版（一条龙）

```powershell
D:\anaconda\python.exe tools\release.py --version 1.2.1 --game-version 7.3.1 --notes "..."
```

`release.py` 做四件事：改 `app_config.APP_VERSION` → 生成 `updates/manifest.json`（每个文件的 sha256，
含 708 个资源文件）→ `build_exe.py` 打包 → `gh release create` 上传
`ArcaeaOFFLINEpro.exe` + `manifest.json` + `manifest-1.2.1.json`。
**发版后记得 `git add updates/manifest.json` 提交**（`manifest-*.json` 被 .gitignore 忽略，只有 `manifest.json` 入库）。

当前 `updates/manifest.json` 还是 **1.2.0** 的（内含旧模板 197785B 的哈希），
所以下次发版前必须先重新生成清单，否则客户端会少拿到/拿错模板与素材。

---

## 9. 测试与验证（改完必须跑）

```powershell
cd D:\apk\tools\查分表网站

# 1) Python 语法
D:\anaconda\python.exe -m py_compile start.py build_exe.py app_entry.py
D:\anaconda\python.exe -m compileall -q tools

# 2) 更新链路（离线，标准库；下载测试用本地临时 HTTP 服务）
D:\anaconda\python.exe tools\test_update.py

# 3) 导出 xlsx：先 Node 打补丁，再 openpyxl 复核
node tools\test_xlsx_patch.js          # 生成 _test_out/export_patch_test.xlsx
D:\anaconda\python.exe tools\test_xlsx_export.py

# 4) exe 打包冒烟（可选，较慢；校验等级图标与 XD SDK 本地加载）
D:\anaconda\python.exe tools\test_ui_fixes.py
```

补充手段：

- **以下三组测试在交接前（2026-12-14，commit `392fded`）已跑绿**：`test_update.py` 13 项全过、
  `test_xlsx_patch.js` 写出 307863 字节的补丁表、`test_xlsx_export.py` 全部通过（含公式/合并/筛选/样式）。

- **headless 浏览器验证前端**（本机可用 Edge）：先 `start.py --no-browser` 起服务，再
  `msedge --headless=new --dump-dom http://127.0.0.1:27801/` 抓 DOM 检查关键节点/文案/报错。
  曾用 `_smoke.html`、`_diag.html` 这类临时页做逻辑冒烟（`_*` 已被 .gitignore 忽略）。
- **导出样式核对**：解压导出的 xlsx 与模板，比对 sheet XML 的 `<c s="…">` 数量/分布
  （正常结果：29590 个单元格样式与模板一致、H 列有值、公式完整、`_test_out` 可丢弃）。
- 本机没有 Excel/WPS，导出表是「openpyxl + XML 比对」验证的，没有在 Excel 里肉眼打开过——
  有条件时找一台装 Excel 的机器打开一次更稳妥。

---

## 10. 已知坑 / 纪律（踩过的）

### 10.1 SheetJS 版本与二进制传参
- `js/xlsx.full.min.js` 固定 **0.20.3**，不要升级（API 差异会连锁改导入/导出）。
- 0.20.3 的 `XLSX.read(data, {type:'array'})` **必须给 `Uint8Array`**；给 `ArrayBuffer` 会被当文本解析，
  表现为「导入 xlsx 报找不到曲目表头」。统一走 `toXlsxBytes()`（app.js 561）。

### 10.2 导出只许改 H 列
- 不要用 SheetJS 重写工作簿做导出（样式全丢）。
- `patchScoreColumn` 依赖模板行序；模板重新生成后跑一次 §9 的 3) 验证。

### 10.3 数据/隐私
- `data/players/*` 绝不入库；导入的玩家成绩只存在浏览器 `localStorage`（多账号槽）。
- `assets/jackets/`、`assets/img/world/`、`assets/css/`、`assets/js/`（大图/游戏原始素材）被 .gitignore 忽略。
- `_*.py`、`_*.json`、`_*.log`、`docs/`、`dist/`、`*.spec` 都被忽略，放临时文件不要用正式名。

### 10.4 版本号与清单同步
- 改 `app_config.APP_VERSION`（`release.py` 会做）；`updates/manifest.json` 里的 `app.version`、`exe.url` 要一起更新。
- 模板/封面/数据变更后，清单里的哈希必须重新生成，否则旧客户端增量更新会缺文件。

### 10.5 端口与「本地接口」
- `serve.py` 直接跑默认 27801；`start.py` 默认 27801 并覆盖 `serve_mod.PORT`。
- 页面里的 `/__local/*` 只在 exe/本地服务下有效；纯静态托管（GitHub Pages）时这些按钮会失败，属预期。
- 浏览器 `localStorage` 按 origin（含端口）隔离，旧 8000 的成绩不会跟到 27801。
  迁移接口：`GET /__local/legacy/start` 临时在 `127.0.0.1:8000` 起一页只读迁移页，
  前端 iframe 分别读取 `http://127.0.0.1:8000` 和 `http://localhost:8000` 的
  `arcaea.*` 键后 `postMessage` 回 27801；读完调 `GET /__local/legacy/stop` 释放。
  8000 已被占用时先探测端口并返回 409，不要长期占用 8000。

### 10.6 UI 素材尺寸
- 难度牌 `DIFF_UI` 里的 `numX/numY/numW/numH` 是按 132×110 预裁图调的；换图要一起改。
- INS 徽章（`diff_maxrecall_ins.png`）的徽章 CSS 配色是继承 rc=3（BYD）的，别单独写死颜色。

---

## 11. 当前状态与建议下一步

**已完成并推送到 `origin/main`（功能基线 `392fded`，本文随 `69abe63`/`1da01de` 提交）**：
INS 难度支持；曲包名改用查分表口径；导出 xlsx 保留原样式（zip 补丁）；导入 xlsx 的 SheetJS 参数 bug 修复；
`dist/ArcaeaOFFLINEpro.exe` 已按最新代码重建（但**还没发 Release**）。

**待办（按优先级）**：

1. **发版 1.2.1**：`tools/release.py --version 1.2.1 --game-version 7.3.1 ...`，
   确认 manifest 含新模板（310KB 哈希）与 INS 素材；推 `updates/manifest.json`。
2. **模板换名/改表**：`TABLE_URL` 与模板文件名必须同步；改完跑 §9 的 3)。
3. **Excel 实机验证**：导出的 xlsx 在 Excel 打开检查样式/公式（本机无 Excel）。
4. **INS 自动识别回归**：下次官方出新 INS 时确认 `export_songs.py` 仍能自动标记（看 `ratingClassAlias`）。
5. 可选：`README.md` 的 exe 产物名（`dist/查分站.exe` → `dist/ArcaeaOFFLINEpro.exe`）顺手改掉。

---

## 12. 关键入口速查

| 想改什么 | 去哪 |
|---|---|
| 页面结构/文案 | `index.html` |
| 样式/布局/难度牌视觉 | `css/app.css`（搜索 `.diff-badge`、`.card`） |
| 导入格式（查分表/CSV/yurisaki） | `js/app.js` §解析 557~793：`parseWorkbook`/`parseTableText`/`parseCSV`/`parseJsonScores`/`parseYurisakiCsv` |
| PTT/B50 公式 | `js/app.js` §PTT 105~308 |
| 导出 xlsx | `js/app.js` 3235~3682 + `tools/test_xlsx_patch.js` |
| 更新逻辑 | `tools/updater.py`、`start.py` `step_update`、`/__local/check_update` |
| 打包 exe | `build_exe.py`（`ADD_DATA` / tools 白名单） |
| 数据生成 | `tools/export_songs.py`、`make_pack_names.py`、`make_table_template.py` |
| 发版 | `tools/release.py`、`tools/make_manifest.py` |

## 13. 新接手 30 分钟清单

1. 读 `README.md` 第 1~5 节（面向用户的功能全貌）。
2. `git log --oneline -10` 看最近三个改动（1.2.0 发版 → 未收录谱面 → INS/曲包/导出）。
3. 跑 §9 的 1)、2)、3) 三组测试，确认基线是绿的。
4. 起 `start.py --no-browser --no-update`，浏览器里点一遍：导入示例数据 → Best50 → 按等级/难度 → 导出表格。
5. 注意 §10 的坑（尤其 §10.1 SheetJS 与 §10.3 隐私）。