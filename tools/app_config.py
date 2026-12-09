"""版本号与更新源配置。

改版本时只改这里，打包脚本和界面都会读它。
"""

APP_NAME = 'Arcaea OFFLINE pro'
APP_VERSION = '1.0.6'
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

# Release 资产直链（稳定版指针，发版时覆盖）
MANIFEST_URLS = [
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