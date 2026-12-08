"""版本号与更新源配置。

改版本时只改这里，打包脚本和界面都会读它。
"""

APP_NAME = 'Arcaea OFFLINE pro'
APP_VERSION = '1.0.0'
APP_REPO = 'Distant-Sky/Arcaea-OFFLINE-pro'

# 更新清单地址：优先 raw 域名（CDN，无需 API 限额），拿不到再回落到 API。
# 清单里记录每个资源文件的版本与哈希，程序只下载变化的部分。
MANIFEST_URLS = [
    'https://raw.githubusercontent.com/%s/main/updates/manifest.json' % APP_REPO,
    'https://cdn.jsdelivr.net/gh/%s@main/updates/manifest.json' % APP_REPO,
]

# 启动器（exe）最新版下载页
RELEASE_PAGE = 'https://github.com/%s/releases/latest' % APP_REPO
RELEASE_API = 'https://api.github.com/repos/%s/releases/latest' % APP_REPO

# 网络超时（秒）
NET_TIMEOUT = 6