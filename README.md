# Arcaea OFFLINE pro

> 把你的 Arcaea 战绩做成一个能离线运行的查分站 —— 双击即用，不需要装 Python，不需要联网。

![版本](https://img.shields.io/github/v/release/Distant-Sky/Arcaea-OFFLINE-pro?label=version&color=blue)
![平台](https://img.shields.io/badge/platform-Windows%2010%2F11-lightgrey)
![许可](https://img.shields.io/badge/license-MIT-green)

---

## 这是什么

**Arcaea OFFLINE pro** 是一个本地运行的 Arcaea 成绩分析工具。启动后会开一个本地网页
（`http://127.0.0.1:27801`），用更好的美术风格展示你的成绩。

所有计算都在你自己的电脑上完成，**成绩不会上传到任何服务器**。

## 功能

### Best 50

按官方规则算出你的潜力值：

```
Best 50 = (前 50 名单曲 PTT 之和 + 前 10 名之和) / 60
```

前 10 名权重翻倍。表格标出每一张的成绩、定数、单曲 PTT，以及它对你的 PTT 的贡献。

### 按等级查询

按游戏里的等级（1 ~ 12）列出**全部**谱面。


### 按难度查询

按难度分类浏览，多一个「主要难度」合并视图：

| 分类 | 含义 |
| --- | --- |
| 主要难度 | FTR + BYD + ETR 合并 |
| FTR / BYD / ETR | 分别查看 |
| PRS / PST | 低难度 |

**INS（Inscribed）**：游戏 7.0 起的新难度，本质是特殊的 BYD 谱面（songlist 里
`ratingClass=3` + `ratingClassAlias` 标注）。统计、PTT、筛选都归 **BYD**，
只有徽章和难度名显示为 INS（蓝色牌面）。目前 4 张，都在 Divine Oblivion 曲包；
以后官方加新 INS 谱面，`tools/export_songs.py` 会自动识别，不用改代码。

### 排序

两个查询页都支持按 **PTT / 失分 / 分数 / 定数** 排序，点一次降序、再点升序（▲▼ 指示当前方向）。

### 推荐游玩

**提升 PTT** —— 瞄准你的 Best 50 门槛（第 50 名）给出可执行的建议：

- 推荐定数区间：`第50名PTT − 2.2` ~ `第50名PTT − 1.0`
  （最低到「打满刚好够」，最高到「打出 989 就能顶」）
- **目标分数随定数变化**：用单曲 PTT 公式反解出顶掉第 50 名所需的最低分，对齐到整百
- 自动排除已经在你 Best 50 里的谱面

**压低失分** —— 按失分数值排序，指出哪些谱面还有提升空间。

### 谱面详情

点任意一张卡片，展开完整数据：PTT、准度、失分数、评价分、余量，每一项都摊开算式。

### 未收录谱面

游戏刚更新、曲目库还没跟上时，官方数据里会出现库里没有的 song_id。这些谱面不会被丢掉：

- **曲名**：用官方接口自带的标题（en / ja）
- **物量**：用该次游玩的判定数反推（perfect + near + miss，实测与谱面物量一致）
- **定数**：用该谱面的结算 PTT 反推（`PTT` 与分数代入官方公式解出定数，定数按 0.1 取整并回代校验）；反推不出来就显示 `?`
- **封面**：用占位图，卡片标「未收录」，按等级查询里单独一个 `?` 档

没有定数的谱面不参与 PTT / Best 50 计算，但成绩照常显示、照常计入已游玩数量。

### 账号总览

PTT 构成、各等级成绩分布、评级分布、各难度统计、达标进度。

---

## 多渠道导入存档

支持 5 种方式，任选其一：

| 来源 | 适用场景 | 说明 |
| --- | --- | --- |
| **官方账号** | 想直接抓最新成绩 | 需要在官网订阅Arcaea Online服务；支持国际服 / 国服 |
| **yurisaki** | 最推荐，FTR/BYD/ETR 完整 | 对 yurisaki bot 私聊发 `/a export`，把返回的后缀填进来，或直接选择下载好的 zip/csv |
| **万能查分表** | 已有查分表存档 | 导入 `.xls/.xlsx`，或粘贴表格内容 |
| **st3 存档** | 有游戏存档文件 | 读取本地 Arcaea 存档 |
| **本地缓存** | 换设备 / 重复查看 | 之前载入过的成绩会自动存一份，直接调用 |

> 也可以直接点「示例数据」看功能，不需要自己的账号，我们会生成随机生成的存档。

导入后成绩会缓存在浏览器本地（localStorage），下次打开自动恢复。
需要清空时：**载入成绩 → 本地缓存 → 清除本地缓存**，会删掉本设备上的所有数据并回到初始状态。

> 从旧版本（8000 端口）升级后，旧缓存不会自动出现在新端口：打开
> **载入成绩 → 本地缓存 → 尝试读取 8000 旧缓存**。程序会临时读取
> `localhost:8000` / `127.0.0.1:8000` 下的旧数据，读完自动释放 8000；
> 如果 8000 正被其他程序占用，会提示关闭后再试。

---

## 下载使用

1. 到 [Releases](https://github.com/Distant-Sky/Arcaea-OFFLINE-pro/releases/latest) 下载 `ArcaeaOFFLINEpro.exe`
2. 双击运行 —— 不用安装，不用装 Python
3. 浏览器会自动打开 `http://127.0.0.1:27801`

**首次启动会慢几秒**（要把资源解包到临时目录），之后正常。

如果浏览器没自动打开，手动访问上面的地址。

<details>
<summary>打不开网页怎么办</summary>

按顺序试：

1. **端口被占用** —— 启动时如果提示端口被占用，程序会自动换到 27802 / 27803；
   也可以手动指定：`ArcaeaOFFLINEpro.exe --port 8080`
2. **代理软件拦截** —— Clash / v2ray 之类的把 `127.0.0.1` 设为直连，或临时关掉
3. **防火墙拦截** —— 在弹出的提示里点「允许访问」
4. **安全软件误报** —— PyInstaller 打包的 exe 偶尔会被拦，选择信任即可

程序启动时会在黑框窗口里显示自检结果，哪一步出问题都会写清楚。
</details>

<details>
<summary>命令行参数</summary>

```
ArcaeaOFFLINEpro.exe                 正常启动
ArcaeaOFFLINEpro.exe --port 8080     指定端口
ArcaeaOFFLINEpro.exe --no-browser    不自动开浏览器
ArcaeaOFFLINEpro.exe --no-update     跳过更新检查
ArcaeaOFFLINEpro.exe --update-only   只下载更新，不自动重启
ArcaeaOFFLINEpro.exe --fetch         强制重新抓取官方数据
ArcaeaOFFLINEpro.exe --data-only     只准备数据，不启动服务
ArcaeaOFFLINEpro.exe --version       打印版本号后退出
```
</details>

---

## 更新机制

程序启动时会自动检查更新（连不上就安静跳过，不影响使用）。

采用**两种粒度的更新**：

### 新增歌曲 / 封面 → 增量更新

只下载变化的部分，放进 exe 旁边的 `data_extra/` 目录：

```
ArcaeaOFFLINEpro.exe
data_extra/                    ← 增量资源，只有需要时才生成
  data/songs.json              ← 新版曲目库
  assets/jackets_sm/xxx.webp   ← 新歌封面
```

程序读取时优先用 `data_extra/`，没有就退回 exe 内置资源。
**exe 本体不动**，所以不会因为更新把程序搞坏。

典型更新体积：**几百 KB ~ 1 MB**，而不是重新下载 20 MB。

### 功能更新 → 整包替换

启动器本身有新版本时，自动下载完整 exe 并替换：

1. 下载到临时文件并校验 SHA256，确认完整才动手
2. 通过批处理中转完成替换（Windows 不允许覆盖运行中的 exe）
3. 替换成功后**删除 `data_extra/`** —— 新 exe 已自带当时的完整资源，
   增量目录留着反而会盖住新版资源
4. 替换失败时旧版仍在（改名为 `.old`），不会让用户无程序可用
5. 自动重启到新版本

> 你的成绩保存在浏览器 localStorage 里，更新不会影响它。

---

## 从源码运行

需要 Python 3.8+。

```bash
pip install requests openpyxl xlrd
python start.py
```

无 Python 环境时要打包成 exe：

```bash
python build_exe.py
# 产物：dist/ArcaeaOFFLINEpro.exe
```

### 维护者：发布新版本

```bash
# 1. 更新曲目库（新增歌曲后）
#    曲包名优先用万能查分表的「曲包」列，表里没有的包才用 packlist 的名字
python tools/make_pack_names.py      # 生成 data/pack_names.json（需要 data/packlist.json）
python tools/export_songs.py        # 生成 data/songs.json（INS 谱面自动标记）

# 1.5 万能查分表模板（表格样式/公式从桌面原表来；改了表或游戏版本才需要重跑）
python tools/make_table_template.py

# 2. 放新封面到 assets/jackets_sm/

# 3. 生成更新清单（--bump 同时改版本号）
python tools/make_manifest.py --game-version 6.1.0 \
    --notes "新增 5 首曲目" --bump 1.0.1

# 4. 打包并发布
python build_exe.py
gh release create v1.0.1 dist/ArcaeaOFFLINEpro.exe --title "v1.0.1" --notes "新增 5 首曲目"

# 5. 把清单里 exe 的 download 地址填成 release 资产直链后提交
git add updates/manifest.json && git commit -m "release 1.0.1" && git push
```

---

## 数据来源与公式

所有 PTT / 失分计算照搬《Arcaea 万能查分表》的公式，实现见 `js/app.js` 顶部注释。

**曲包名**：优先用万能查分表「曲包」列的名字（`data/pack_names.json`，由
`tools/make_pack_names.py` 按曲包 id 汇总）；查分表里没有的包才退回游戏
packlist 的名字（`data/packlist.json`）。

**导出成绩表**：导出的 xlsx 不是重写工作簿，而是直接改模板 zip 里的工作表
XML（只往 H 列填分数），样式、颜色、公式、合并单元格原样保留。模板本身由
`tools/make_table_template.py` 从桌面原表生成——只清 H 列，ptt/准度/评价分、
等级统计、爬梯计算器的公式全部保留，打开就按分数重算。

**分数口径**：
- `MAX = 10,000,000 + 物量`（每个 NOTE 多 1 分）
- `PM = 分数 > 10,000,000` 但未达 MAX
- `0 失分` 需要准度 99.5%（小 P 少于0.5%）

---

## 致谢与声明

- 曲目信息、难度定数来自社区整理的查分表
- 失分公式来自bilibili @石原坂奈 和本人 @VHZek
- 万能查分表作者为本人 @VHZek
- 游戏美术素材版权归 **lowiro** 所有，本项目仅用于个人学习与成绩分析，非商业用途
- 本项目与 lowiro 官方无关联

## 许可

代码以 [MIT](LICENSE) 协议开源。
