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
│  ├─ tables/Arcaea万能查分表7.3.10-模板.xlsx  # 导出用模板（313KB，保留公式/样式；旧 7.3.1 模板保留兼容）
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
`/__local/yurisaki`、`/__local/check_update`、`/__local/apply_update`、
`/__local/debug-log`（仅开发版 DEBUG=True 时接收浏览器日志）。

### 3.2 打包 exe

```powershell
# 开发版：产物 dist\ArcaeaOFFLINEpro-dev.exe，终端会打印 [debug] 日志
D:\anaconda\python.exe build_exe.py --dev

# 发布版：产物 dist\ArcaeaOFFLINEpro.exe，DEBUG=False，不输出调试日志
D:\anaconda\python.exe build_exe.py --release
```

调试开关在 `tools/app_config.py` 的 `DEBUG`。`build_exe.py` 打包时临时改它：
`--dev` 强制 True，`--release`（以及默认无参数）强制 False，打完自动恢复源码。
**不要手改发布版里的 DEBUG，也不要提交改过的 app_config**；发版统一走
`tools/release.py`，它已经调用 `--release`。

> 当前正式产物名是 `dist/ArcaeaOFFLINEpro.exe`；开发版另名 `ArcaeaOFFLINEpro-dev.exe`，
> 构建时不会删掉旁边的正式版。
> 打包时只收 `ADD_DATA` / `TOOLS_ALLOW` 白名单里的文件；新增运行时需读的数据或脚本记得加进去。
> Win7 兼容要求 Python 3.8 + PyInstaller 5.13.2；但 py38 环境没有
> requests/openpyxl，直接打会缺依赖。当前本机用 `D:\anaconda\python.exe`（3.12）打包，
> 产物支持 Win8.1+。要出 Win7 版，先在 py38 环境装好依赖再打包。

### 3.3 数据重新生成（改了曲库/表时才需要）

```powershell
D:\anaconda\python.exe tools\make_pack_names.py   # 曲包名 ← 万能查分表「曲包」列
D:\anaconda\python.exe tools\export_songs.py      # 曲库 ← songlist.json + parsedconstant.csv
D:\anaconda\python.exe tools\make_table_template.py  # 模板 ← 更新查分表.py 生成的空白表（桌面原表仅作命令行兜底）
D:\anaconda\python.exe tools\make_demo_data.py    # 示例数据（默认 5% MAX / 35% PM / 40% 常规 / 20% 未游玩）
```

---

## 4. 数据管线（谁生成什么）

```
更新查分表.py 生成的空白表 ──make_table_template.py──▶ assets/tables/Arcaea万能查分表7.3.10-模板.xlsx（清 H 列，其余不动）
                                                        └──make_pack_names.py（读「曲包」列）──▶ data/pack_names.json（导出时套用）
游戏曲库 songlist.json + parsedconstant.csv ──export_songs.py──▶ data/songs.json
（素材默认取 D:\apk\tools\素材与脚本；make_table_template.py 可传源文件，桌面原表只是兜底）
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
- 定数未填（`const=0`）但有物量的谱面（新曲刚上维基时）会保留：前端 `level` 置为未知、归入 `?` 档，
  卡片显示 `定数 ?`，不参与 PTT/B50/推荐/失分；`notes<=0` 的签到/隐藏占位仍跳过。
  7.3.10：新曲定数已齐（Dancing on the Moon 3.5/6.0/8.4/9.2；Match to Doncho 4.0/7.8/9.1/10.5），
  Last | Eternity 的 3 个占位被跳过。
- 新曲定数/更正写 `素材与脚本/manual_constants.csv`（`idx,ratingclass,constant`）；`更新查分表.py`
  在维基定数为空时用它兜底。7.3.10 的 Dancing on the Moon 与 Match to Doncho 共 8 个难度定数
  都补在这份手工表里。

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
- `TABLE_URL = 'assets/tables/Arcaea万能查分表7.3.10-模板.xlsx'`（**换模板文件名必须同步改这里**）
- `TABLE_SHEET_NAME = 'Arcaea'`：导出时优先找这个名字的工作表（找不到再找名字含 Arcaea 的）

---

## 6. 万能查分表模板 + 导出（本项目最脆弱的环节，重点看）

### 6.1 模板

`assets/tables/Arcaea万能查分表7.3.10-模板.xlsx` 由 `tools/make_table_template.py` 生成：
**只清空 H 列（分数），其它一律不动**——I~N 的 ptt/准度/评价分公式、P~Y 的等级统计、
AC~AI 的爬梯计算器、全部样式/列宽/合并单元格都保留。
默认源是 `素材与脚本` 里 `更新查分表.py` 生成的空白表（桌面原表只在显式传参/兜底时用）；
模板保留源空白表的样式（当前约 313KB）。

> 7.3.10 踩过的坑：源表的自动筛选范围不会自动跟着新行扩展，新曲会落在筛选外；
> `更新查分表.py` 现已把 `auto_filter.ref` 扩到新末行，模板为 `A1:N1917`，`test_xlsx_export.py` 会断言此范围。
> 换版本时记得同步：`make_table_template.py` 的 `VERSION`、`make_pack_names.py` 的 `TABLE`、
> `js/app.js` 的 `TABLE_URL`、`tools/test_xlsx_export.py` 的模板路径与筛选预期。
>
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
当前 715 个资源文件）→ `build_exe.py --release` 打包（DEBUG=False）→ `gh release create` 上传
`ArcaeaOFFLINEpro.exe` + `manifest-<版本>.json`，最后把 `manifest.json` 覆盖到 `manifest-latest`。
`manifest-*.json` 被 .gitignore 忽略，只有 `manifest.json` 入库；清单里的哈希每次发版都要重新生成。

当前 `updates/manifest.json` 已随 **v1.3.7** 更新（app 1.3.7 / 曲目 7.3.10 / 715 个文件 /
exe `codeChanged=true`），下一次发版仍需重新生成，别直接沿用。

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

- **以下三组测试在交接前（2026-12-14，commit `392fded`）已跑绿**：`test_update.py` 14 项全过、
  `test_xlsx_patch.js` 写出 307863 字节的补丁表、`test_xlsx_export.py` 全部通过（含公式/合并/筛选/样式）。

- **AOL 失败态（临时 Playwright 脚本，未入库）**：起本地服务后，用路由 mock
  `/__local/fetch-global`，分别测登录超时、登录 401、任务 failed、任务丢失；
  断言 `#modal` 仍显示、`#aol-status` 有错误、`#qr-status` 为空、按钮恢复可用。
  成功路径 mock 一个 done 任务，断言弹窗关闭且成绩载入。
- **debug 开关**：开发版 `/__local/ping` 应返回 `debug:true`，终端有 `[debug]`；
  release 模式应返回 `debug:false`、`/__local/debug-log` 返回 404、无 `[debug]` 输出。

- **headless 浏览器验证前端**（本机可用 Edge）：先 `start.py --no-browser` 起服务，再
  `msedge --headless=new --dump-dom http://127.0.0.1:27801/` 抓 DOM 检查关键节点/文案/报错。
  曾用 `_smoke.html`、`_diag.html` 这类临时页做逻辑冒烟（`_*` 已被 .gitignore 忽略）。
- **导出样式核对**：解压导出的 xlsx 与模板，比对 sheet XML 的 `<c s="…">` 数量/分布
  （7.3.10 正常结果：29870 个单元格样式与模板一致、H 列有值、公式完整、`_test_out` 可丢弃）。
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

### 10.7 AOL 超时与开发调试日志
- 国际服登录 POST 由网页侧 `AOL_REQUEST_TIMEOUT_MS`（75 秒）兜底；服务端 `lowiro_login`
  对**真正的超时不再重试 3 次**（网络根本到不了官方时重试只会更久）。超时/失败会留在
  「载入成绩」弹窗，在 `#aol-status` 显示原因和「没有导入任何数据」，不要再写进国服的
  `#qr-status`，也不要在失败时调用 `closeModal()`。
- `pollFetchJob()` 只有真正载入成绩后才返回 true；失败/任务丢失/轮询超时都返回 false。
  `loginGlobalAndFetch()` 必须把这个返回值原样传出去，别因为 HTTP 请求成功就关弹窗。
- `tools/app_config.py` 的 `DEBUG` 只控制**开发版**：`True` 时终端多打印
  `[debug]`（请求、AOL 阶段/耗时、任务状态、浏览器转发日志），发布版必须由
  `build_exe.py --release` 打成 False。浏览器转发日志走 `/__local/debug-log`，
  release 下该接口返回 404，不会接收任何浏览器数据。
- 日志里**绝不打印密码、Cookie、账号明文**；只打路径、阶段、耗时、错误类型/文本。

### 10.8 按等级/难度查询与示例数据
- 两个查询页的总览不再显示平均 PTT / 平均分；都显示总失分数，按难度查询额外显示总分数。
  总失分数 / 总分数按「已游玩」统计；总失分只累计能算出失分的谱面（PST/PRS、缺定数/物量的未收录谱面不计）。
- 定数缺失但物量 > 0 的谱面保留在查询里并归入 `?` 档（当前 7.3.10 数据已无缺定数谱面；之后新曲定数还没填时仍按此显示），
  卡片显示 `定数 ?`，不参与 PTT/B50/推荐/失分；`loadSongData()` 只跳过 `notes<=0` 的谱面。
- 失分为 0 的卡片隐藏失分、加 `.is-silver` 银框；MAX 同时有 `.is-max`，金框规则在 CSS 里排在后面覆盖银框；
  详情弹窗仍显示 `失分数 0.00`。注意当前失分公式下 K 列准度 ≥99.5% 的 PM 也会是 0 失分，
  所以银框不一定是 MAX，别把 `is-silver` 当成 MAX 判断。
- 筛选三项：只看未游玩、只看未PM、只看未达成0失分（两个查询页状态独立，导出图片共用同一组筛选）。
  未游玩按未PM、且按满额失分计算；无失分数据（PST/PRS/缺字段）的谱面不会进入「未达成0失分」。
- 定数分组小字为 `xx/xx已游玩`；分组内分数 15px，5 列断点挪到 ≥1760px，≤1440px 降为 3 列。
- 示例数据统一由 `tools/make_demo_data.py` 生成：按最大余数法分配 5% MAX / 35% PM / 40% 常规 / 20% 未游玩。
  常规分数占满分 96%~99.9%（同时占 1e7 也 96%~99.9%）、K 列准度 80%~99%；PM 准度 99%~99.9%。
  每条分数都由合法判定数按官方计分公式算出（`FLOOR(1e7*(PURE+FAR/2)/物量)+大P`），
  `belowMax` 按 MAX=0 / PM=满分-分数 / 常规=2e7-分数回填，生成时逐条反算校验，绝不拼任意数字。
  当前默认数据（seed 20261208）共 1896 张谱面：95 MAX / 664 PM / 758 常规 / 379 未游玩（1517 条成绩）。

---

## 11. 当前状态与建议下一步

**当前开发状态（2026-12-24；v1.3.7 已发布，本地开发版 1.3.8-dev）**：

- **发布**：v1.3.7 已于 2026-12-24 发布
  （https://github.com/Distant-Sky/Arcaea-OFFLINE-pro/releases/tag/v1.3.7），资产为
  `ArcaeaOFFLINEpro.exe` + `manifest-1.3.7.json`；`manifest-latest` 已覆盖；`codeChanged=true`。
  tag `v1.3.7` 指向提交 `af7bb2a`，开发版已 bump 到 1.3.8-dev（`cce6f66`）。
- **AOL 失败/超时不再误关弹窗**：`js/app.js` 里的 `loginGlobalAndFetch()` / `pollFetchJob()`
  已修好；失败原因留在「载入成绩」弹窗的国际服状态栏，并明确写「本次没有导入任何数据」。
- **开发版调试日志**：`tools/app_config.py` 的 `DEBUG=True`（源码默认），
  `debug_log.py` + `serve.py` + `start.py` 会在终端打印 `[debug]`，浏览器关键步骤
  经 `/__local/debug-log` 转发；发布版由 `build_exe.py --release` 关闭。
- **产物**：`dist/ArcaeaOFFLINEpro-dev.exe` 已用 anaconda 3.12 构建（DEBUG=True，约 22 MB）；
  `dist/ArcaeaOFFLINEpro.exe` 是 v1.3.7 正式版（DEBUG=False）的构建产物，已发布。
- 验证：AOL 登录失败/任务失败/任务丢失三条路径均保持弹窗；源站和开发版 exe 都验证过；
  release 模式确认 `/__local/ping` 返回 `debug:false`、`/__local/debug-log` 返回 404、
  终端无 `[debug]`；`test_update.py` 14 项、xlsx 两组测试通过。
- AOL 那批改动文件：`js/app.js`、`tools/serve.py`、`start.py`、`tools/debug_log.py`（新增）、
  `tools/app_config.py`、`build_exe.py`、`tools/release.py`、`README.md`、`HANDOVER.md`。
- **2026-12-24 追加（查询页 + 示例数据）**：
  - 按等级/难度总览改为总失分数（按难度追加总分数）；三项筛选取代原「只看未游玩 / 未满」；
    0 失分银框（MAX 金框覆盖、详情仍显示 0）；定数分组 `xx/xx已游玩` 及分组卡片缩放/降列。
  - `tools/make_demo_data.py` 重写：默认 5% MAX / 35% PM / 40% 常规 / 20% 未游玩，
    分数由合法判定数生成并逐条校验；`data/players/demo.json` 已重新生成。
  - 验证：`make_demo_data.py` 自校验通过；无头 Edge 临时脚本核对载入后的 1517 条成绩
    （分类数量、分数占满分比例、K 列准度、belowMax 全部符合），查询总览/筛选/0 失分卡片与详情/
    导出/多宽度卡片回归全部通过。临时验证脚本 `_verify_query.py` 不入库（`_*.py` 已被 .gitignore 忽略）。
  - 本轮改动文件：`js/app.js`、`css/app.css`、`index.html`、`tools/make_demo_data.py`、
    `data/players/demo.json`、`README.md`、`HANDOVER.md`。
- **2026-12-24 追加（7.3.10 数据更新）**：
  - 曲库：574 首 / 1916 张有物量谱面。新增 5 首：World Extend 4 的 Bitter Times、Dancing on the Moon、
    Match to Doncho，Memory Archive 的 Everything、Rαiden；新曲包名沿用 World Extend 4 / Memory Archive。
  - 定数：Dancing on the Moon 3.5/6.0/8.4/9.2（PST 由旧手工值 3.0 更正为 3.5）；Match to Doncho
    4.0/7.8/9.1/10.5。8 个新曲难度定数全部写进 `manual_constants.csv`；Last | Eternity 的 3 个
    `notes=0` 占位仍被跳过，`loadSongData()` 只跳过 `notes<=0`，缺定数时 `level=NaN`。
  - 查分表：`素材与脚本/Arcaea 万能查分表7.3.10空白.xlsx` 与同名 `.xls`（中文表头，仅表头+公式）、
    `assets/tables/Arcaea万能查分表7.3.10-模板.xlsx`；自动筛选扩到 `A1:N1917`。`更新查分表.py`
    以后写入新末行时会同步扩展 `auto_filter.ref`。
  - 新封面 5 张已入库 `assets/jackets_sm/`（均 HTTP 200，并确认是有效 WebP）。
  - 本轮改动文件：`js/app.js`、`index.html`、`data/songs.json`、`data/pack_names.json`、
    `assets/tables/Arcaea万能查分表7.3.10-模板.xlsx`、5 张封面、`tools/make_table_template.py`、
    `tools/make_pack_names.py`、`tools/test_xlsx_export.py`、`tools/test_xlsx_patch.js`、`README.md`、
    `HANDOVER.md`；仓库外更新了 `素材与脚本/更新查分表.py`、`manual_constants.csv`、`constant.csv`、
    `parsedconstant.csv` 与两张新表。
  - 验证：Python 语法、`test_update.py` 14 项、xlsx 两组（29870 个单元格样式一致、筛选 `A1:N1917`）、
    无头浏览器 7.3.10 校验（574 首 / 1916 谱面 / 5 首新曲 8 个定数 / 0 张缺定数 / Best50 公式与剪枝 /
    浏览器内导出 1526 条）全部通过。`tools/test_xlsx_export.py` 的期望行改为按 `(idx, 难度)` 在模板里
    查找 H 列，补定数后行号位移不再造成假失败。旧 7.3.1 模板保留在 `assets/tables/`；
    `updates/manifest.json` 已随 v1.3.7 重新生成。
  - 异常物量（发版前补查，2026-12-24）：按 AOL 排行榜全 MAX 玩家的
    `score = 1e7 + 曲库物量` 与 `below_max` 规则，补查 5 首新曲共 20 张谱面：16 张正常、4 张异常，
    无请求失败或无结论。新增异常：Bitter Times FTR +2 / ETR +2（`srvNotes` 1015 / 1174）、
    Everything ETR +11（1024）、Rαiden PRS +2（892）；`data/songs.json` 异常物量谱面 76 → 80 张。
    全库 1916 张可玩谱面中仍有 2 张无全 MAX 记录（Hiiro Gekka PST、No Way Back ETR），维持原物量。
    `tools/scan_srv_notes.py` 现在显式用国际服 `lowiro` 会话与接口（`build_cookie()` 默认是国服）。

**待办（按优先级）**：

1. **模板换名/改表**：`TABLE_URL` 与模板文件名必须同步；改完跑 §9 的 3)。
2. **Excel 实机验证**：导出的 xlsx 在 Excel 打开检查样式/公式（本机无 Excel）。
3. **INS 自动识别回归**：下次官方出新 INS 时确认 `export_songs.py` 仍能自动标记（看 `ratingClassAlias`）。
4. **Win7 打包环境**：`D:\py38` 缺 requests/openpyxl，当前只能用 anaconda 3.12 出
   Win8.1+ 产物；要出 Win7 版先补依赖。
5. 可选：给 AOL 三条失败路径补自动化回归（当前用临时 Playwright 脚本验证，脚本未入库）。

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