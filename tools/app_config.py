"""版本号与更新源配置。

改版本时只改这里，打包脚本和界面都会读它。
"""

APP_NAME = 'Arcaea OFFLINE pro'

# ★ 开发调试开关。
#   True  = 终端打印 [debug] 详细日志（请求、AOL 阶段、任务状态），供开发排查；
#   False = 不发任何调试日志，发布版必须是 False。
# build_exe.py --release 打包前会自动改成 False，打完再恢复源码里的值；
# build_exe.py --dev 打包的开发版强制为 True。不要手动把发布版留成 True。
DEBUG = True
# 开发版版本号：永远比 GitHub 上的最新正式版高一个 patch，并带 -dev 后缀。
#   线上 v1.1.0 → 开发版 1.1.1-dev
#   发布 1.1.1 后，本地自动变回 1.1.2-dev（tools/release.py 处理）
# 这样 updater 的「版本护栏」永远生效：开发者本地改过的资源
# 不会被线上旧文件判定成「有更新」而覆盖掉。
APP_VERSION = '1.3.7-dev'
APP_REPO = 'Distant-Sky/Arcaea-OFFLINE-pro'

# ---------------------------------------------------------------
# 更新清单来源
#
# 为什么不用 raw.githubusercontent.com：
#   实测它会 cache 旧内容好几分钟，发版后用户拉到的还是上一版清单，
#   而且对私有仓库的缓存副本仍有短暂的匿名可读窗口。
#   jsDelivr 同理由 CDN 缓存，也不适合做「发布即生效」的更新源。
#
# 因此清单挂在 Release 资产上：每次发版重新上传，URL 带版本号，
# 永远不存在「读到旧内容」的问题。
# 发版脚本会先把清单传成 manifest-v<版本>.json，再更新 stable 指针。
# ---------------------------------------------------------------
MANIFEST_ASSET_PREFIX = 'manifest-'

# ---------------------------------------------------------------
# 国内镜像（自建 ECS，IIS 静态目录）
#
# GitHub 系（Release 资产 / api.github.com / jsDelivr）在部分地区不稳定，
# 这里放一个国内直连的落点，优先尝试。
#
# 服务器侧由 tools/sync_mirror.ps1 定时同步：它拉上游清单 + 全部资源，
# 并把 manifest 里每个文件的 url 改写成镜像自己的地址，
# 所以客户端拿到这份清单后，后续下载也全部走镜像。
#
# 地址形如 http://1.2.3.4:8080/manifest.json（IP 用弹性公网 IP，不要写内网）。
# 留空表示不启用镜像，只走 GitHub。
# ---------------------------------------------------------------
MIRROR_BASE = 'http://dl.lgdydhy.top'   # 自建 ECS 镜像（80 端口，主机头分流，不碰主站）
MIRROR_URLS = ([MIRROR_BASE.rstrip('/') + '/manifest.json'] if MIRROR_BASE else [])

# Release 资产直链（稳定版指针，发版时覆盖）
MANIFEST_URLS = MIRROR_URLS + [
    'https://github.com/%s/releases/download/manifest-latest/manifest.json'
    % APP_REPO,
    # 兜底：直接读仓库文件（可能滞后，但总比没有好）
    'https://cdn.jsdelivr.net/gh/%s@main/updates/manifest.json' % APP_REPO,
]

# 启动器（exe）最新版页面与 API
RELEASE_PAGE = 'https://github.com/%s/releases/latest' % APP_REPO
RELEASE_API = 'https://api.github.com/repos/%s/releases/latest' % APP_REPO
# 列出全部 release：预发布版会被 /latest 跳过，所以自己挑版本号最大的那个
RELEASE_LIST_API = ('https://api.github.com/repos/%s/releases?per_page=20'
                    % APP_REPO)

# 网络超时（秒）
NET_TIMEOUT = 6

# 更新资源目录名（exe 旁边）
OVERLAY_NAME = 'data_extra'