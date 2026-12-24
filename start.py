#!/usr/bin/env python3
"""一键启动：准备好数据 + 起本地服务 + 打开浏览器。

做哪些事（按顺序，任一步失败都不会挡住宅服务）：
  1. 检查 Python 依赖
  2. 曲目库 data/songs.json —— 不存在就运行 export_songs.py
  3. 示例数据 data/players/demo.json —— 不存在就运行 make_demo_data.py
  4. 官方数据 data/players/official.json
       · 已存在且不算太旧 → 直接用
       · 不存在 / 过期 / --fetch → 抓官方接口再转换
       · 抓取失败（没登录、没网）→ 跳过，不影响网站使用
  5. 异常物量 —— 已内置于 data/songs.json（打包时带入，运行时只读）
  6. 启动静态服务并打开浏览器

用法：
    python start.py                  正常启动
    python start.py --fetch           强制重新抓官方数据
    python start.py --port 8080       换端口
    python start.py --no-browser      不自动开浏览器
    python start.py --data-only       只准备数据，不起服务
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

def _resolve_root():
    """定位内置资源根目录。

    * 未打包：脚本所在目录
    * PyInstaller 单文件：资源被解包到 sys._MEIPASS
    """
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass and os.path.isdir(os.path.join(meipass, 'data')):
        return meipass
    return os.path.dirname(os.path.abspath(__file__))


def _overlay_root():
    """外部数据目录（exe 旁边），用于增量更新。

    程序优先读这里，没有再退回内置资源。这样新增歌曲的数据和封面
    只需下载变化的部分，exe 本身永远不用改。
    没有这个目录时返回 None，保持原来的单文件行为。
    """
    base = os.path.dirname(os.path.abspath(
        sys.executable if getattr(sys, 'frozen', False) else __file__))
    cand = os.path.join(base, 'data_extra')
    return cand if os.path.isdir(cand) else None


HERE = _resolve_root()          # 内置资源根（只读也能用）
ROOT = HERE
OVERLAY = _overlay_root()       # 外部增量数据根（可为 None）
TOOLS = os.path.join(HERE, 'tools')                 # 查分表网站/tools/
DATA = os.path.join(ROOT, 'data')
PLAYERS = os.path.join(DATA, 'players')
SONGS = os.path.join(DATA, 'songs.json')
DEMO = os.path.join(PLAYERS, 'demo.json')
OFFICIAL = os.path.join(PLAYERS, 'official.json')
OFFICIAL_CN = os.path.join(PLAYERS, 'official_cn.json')
CACHE = os.path.join(PLAYERS, 'srv_notes_cache.json')

# 启动时最多为「检查更新」等多久（秒）。超过就先进界面，检查转后台。
# 国内访问 GitHub 常常要十几秒，不值得让用户对着启动画面干等。
QUICK_UPDATE_WAIT = 3


def version_label():
    """`--version` 的输出：'Arcaea OFFLINE pro 1.2.1-dev'。

    版本号只写在 tools/app_config.py，打包后同样能读到，避免两处维护。
    """
    try:
        if TOOLS not in sys.path:
            sys.path.insert(0, TOOLS)
        import app_config
        return '%s %s' % (app_config.APP_NAME, app_config.APP_VERSION)
    except Exception:
        return 'Arcaea OFFLINE pro'


def data_path(*parts):
    """按「外部增量目录 → 内置资源」的顺序找数据文件。

    返回第一个真实存在的路径；都不存在时返回内置路径（方便调用方报错）。
    """
    rel = os.path.join(*parts)
    if OVERLAY:
        p = os.path.join(OVERLAY, rel)
        if os.path.exists(p):
            return p
    return os.path.join(ROOT, rel)

# 官方数据超过这个天数就考虑重新抓（只提示，不强制）
OFFICIAL_MAX_AGE_DAYS = 14

# 国内镜像源：默认走清华，可用 PIP_INDEX_URL 覆盖
TSINGHUA = 'https://pypi.tuna.tsinghua.edu.cn/simple'
ALIYUN = 'https://mirrors.aliyun.com/pypi/simple/'

# 需要装的三方包（模块名 -> pip 名）
REQUIRED = {
    'requests': 'requests',
    'openpyxl': 'openpyxl',
}


def log(msg):
    """打印日志。打包成 exe 后控制台可能是 GBK，遇到打不出的字符就降级，不能崩。"""
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, 'encoding', None) or 'ascii'
        safe = str(msg).encode(enc, 'replace').decode(enc, 'replace')
        try:
            print(safe, flush=True)
        except Exception:
            pass


def debug_banner():
    """开发版打印调试开关状态；release 的 DEBUG=False 时什么也不显示。"""
    try:
        if TOOLS not in sys.path:
            sys.path.insert(0, TOOLS)
        import debug_log
        if debug_log.DEBUG:
            log(' 调试日志：开启（DEBUG=True，仅开发版；release 会关闭）')
            debug_log.debug('launcher start: %s' % version_label())
    except Exception:
        pass


def pip_install(pkg, prefer=TSINGHUA):
    """用镜像安装单包，失败自动换备用源。返回 (成功?, 输出末尾)"""
    mirrors = [os.environ.get('PIP_INDEX_URL'), prefer, ALIYUN,
               'https://pypi.org/simple']
    seen = []
    for idx in mirrors:
        if not idx or idx in seen:
            continue
        seen.append(idx)
        log(f'      pip install {pkg}  ← {idx}')
        cmd = [sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check',
               '-i', idx, '--trusted-host',
               idx.split('//', 1)[-1].split('/', 1)[0], pkg]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8',
                               errors='replace', timeout=300)
            if p.returncode == 0:
                return True, ''
        except Exception as e:
            log(f'      失败: {e}')
    return False, '所有镜像源均失败'


def ensure_deps():
    """检查并自动安装缺失的三方包。"""
    missing = []
    for mod, pkg in REQUIRED.items():
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
    if not missing:
        log('    ✓ 依赖齐全')
        return True
    log(f'    缺少: {", ".join(missing)}（自动安装，走清华镜像）')
    ok_all = True
    for pkg in missing:
        ok, err = pip_install(pkg)
        if ok:
            log(f'      ✓ {pkg} 安装完成')
        else:
            log(f'      ✗ {pkg} 安装失败：{err}')
            ok_all = False
    return ok_all


def _python_works(path):
    """确认这个路径是「真的 Python」，不是微软商店的 0 字节占位符。

    Windows 上从未装过 Python 的机器，WindowsApps 里有一个 python.exe，
    但它是 0 字节存根，执行会以 9009 失败、什么都不输出。
    shutil.which() 会把它当成「找到 python」，所以必须真跑一次验证。
    """
    if not path or not os.path.isfile(path):
        return False
    try:
        if os.path.getsize(path) == 0:       # 商店占位符
            return False
    except OSError:
        return False
    try:
        p = subprocess.run([path, '-c', 'import sys;print(sys.version_info[0])'],
                           capture_output=True, text=True, timeout=10)
        return p.returncode == 0 and p.stdout.strip().isdigit()
    except Exception:
        return False


def python_exe():
    """返回可以用来跑普通 Python 脚本的解释器路径。

    打包成 exe 后 sys.executable 是 exe 自己，不能拿它去执行 .py 脚本。
    优先用内置的（打包时 PyInstaller 会带上完整运行时，但直接调用受限），
    其次找系统里真正可用的 python，都失败就返回 None。
    """
    if not getattr(sys, 'frozen', False):
        return sys.executable

    # 允许用户通过环境变量指定
    for key in ('DSH_PYTHON', 'PYTHON_EXE', 'PYTHON'):
        cand = os.environ.get(key)
        if _python_works(cand):
            return cand

    # 常见安装位置（PATH 里可能只有商店占位符，这里直接找真货）
    local = os.environ.get('LOCALAPPDATA') or ''
    prog = os.environ.get('ProgramFiles') or r'C:\Program Files'
    cands = []
    if local:
        base = os.path.join(local, 'Programs', 'Python')
        if os.path.isdir(base):
            for name in sorted(os.listdir(base), reverse=True):
                cands.append(os.path.join(base, name, 'python.exe'))
    for root in ('Python313', 'Python312', 'Python311', 'Python310'):
        cands.append(os.path.join(prog, root, 'python.exe'))
        cands.append(os.path.join(local, 'Programs', 'Python', root, 'python.exe'))
    for root in ('C:\\Python313', 'C:\\Python312', 'C:\\Python311',
                 'D:\\anaconda', 'C:\\anaconda', 'C:\\ProgramData\\anaconda3'):
        cands.append(os.path.join(root, 'python.exe'))

    # 最后才信任 PATH（并验证不是占位符）
    for name in ('python.exe', 'python3.exe', 'python'):
        found = shutil.which(name)
        if found:
            cands.append(found)

    for c in cands:
        if _python_works(c):
            return c
    return None


def run_tool(script, *args, timeout=600):
    """运行 tools 下的脚本，返回 (成功?, 输出末尾)。

    小白的电脑通常没有装 Python —— exe 里自带的 Python 又不能直接拿去
    当解释器执行 .py（sys.executable 是 exe 本身）。所以这里改成
    「在当前进程里 import 并调用脚本的 main()」，完全不依赖系统 Python。
    只有进程内执行失败时，才退回用外部解释器的子进程方式。
    """
    path = os.path.join(TOOLS, script)
    if not os.path.exists(path):
        return False, '脚本不存在: ' + script

    # ---- 首选：进程内执行（带超时，卡住也能放弃）----
    ok, out = _run_in_process(script, *args, timeout=timeout)
    if ok is not None:
        return ok, out

    # ---- 兜底：找得到真 Python 才用子进程 ----
    py = python_exe()
    if py is None:
        return False, ('没有可用的 Python 解释器，且进程内执行 %s 失败' % script)
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    try:
        p = subprocess.run([py, path, *args], cwd=TOOLS,
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return False, '超时（%ds）' % timeout
    except Exception as e:
        return False, '启动失败：%s' % e
    out = (p.stdout or '') + (p.stderr or '')
    tail = '\n'.join(out.strip().splitlines()[-4:])
    return p.returncode == 0, tail


def _run_in_process(script, *args, timeout=None):
    """在同一个进程里调用 tools/<script> 的 main()。

    返回 (成功?, 输出尾部)；如果这个脚本没法在进程内跑，返回 (None, '')，
    让调用方退回子进程方式。

    ★ timeout 的坑：
      进程内执行没法像子进程那样 kill，一旦 main() 里卡在
      网络等待/input()，整个启动流程就停在这里，超时参数形同虚设。
      所以这里把 main() 放到守护线程里跑，主线程最多等 timeout 秒：
        超时就返回失败，线程留着自己超时结束（daemon，不阻止退出）。
      对「抓取官方数据」这类会联网的脚本尤其重要。
    """
    import contextlib
    import importlib
    import io
    import threading
    import types

    mod_name = os.path.splitext(script)[0]
    if not mod_name.isidentifier():
        return None, ''

    # 打包后 sys.path 里有 _MEIPASS，tools 脚本也在里面（flat 布局）。
    # 但脚本用 __file__ 推 ROOT，打包后这些模块的 __file__ 可能是 None
    # 或指向不存在的位置，导致 CACHE/SONGS 之类的路径拼错 → FileNotFoundError。
    # 这里先确保 tools 目录可导入，并在导入后把 __file__ 修正成真实路径。
    script_path = os.path.join(TOOLS, script)
    if not os.path.exists(script_path):
        return None, ''
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)

    saved_argv = sys.argv
    buf = io.StringIO()
    try:
        mod = importlib.import_module(mod_name)
        # 关键修正：让脚本里的 os.path.abspath(__file__) 得到真实位置
        try:
            mod.__file__ = os.path.abspath(script_path)
        except Exception:
            pass
        # 有些脚本在 import 期就算好了 HERE/ROOT/CACHE，这里再纠正一遍
        for attr, value in (('HERE', os.path.abspath(TOOLS)),
                            ('ROOT', os.path.abspath(ROOT))):
            if hasattr(mod, attr):
                try:
                    setattr(mod, attr, value)
                except Exception:
                    pass
        if hasattr(mod, 'CACHE'):
            try:
                mod.CACHE = os.path.join(ROOT, 'data', 'players',
                                         'srv_notes_cache.json')
            except Exception:
                pass
        # 有些脚本用 argparse 读 argv：伪造一份
        sys.argv = [script] + [str(a) for a in args]

        # ---- 在守护线程里跑，主线程限时等待 ----
        box = {'rc': None, 'error': None}

        def _worker():
            try:
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                    box['rc'] = mod.main()
            except SystemExit as e:
                box['rc'] = e.code if isinstance(e.code, int) else 0
            except BaseException as e:            # 线程里异常不会传到主线程
                box['error'] = e

        th = threading.Thread(target=_worker, daemon=True,
                              name='tool-%s' % mod_name)
        th.start()
        th.join(timeout)

        if th.is_alive():
            # 卡住了：不等它，直接放弃。守护线程会随进程退出被丢弃。
            # 注意不能直接读 buf —— 那个线程可能还在往里写，
            # 用一小段独立输出保证本条消息能发出去。
            msg = '超时（%ds），已放弃' % timeout if timeout else '超时，已放弃'
            try:
                text = buf.getvalue()
                tail = '\n'.join([ln for ln in text.strip().splitlines()[-3:] if ln])
            except Exception:
                tail = ''
            return False, ((tail + '\n') if tail else '') + msg

        if box['error'] is not None:
            raise box['error']

        rc = box['rc']
        ok = (rc == 0) if isinstance(rc, int) else True
        text = buf.getvalue()
        tail = '\n'.join(text.strip().splitlines()[-4:])
        return ok, tail
    except SystemExit as e:                       # argparse 正常退出
        rc = e.code if isinstance(e.code, int) else 0
        text = buf.getvalue()
        return rc == 0, '\n'.join(text.strip().splitlines()[-4:])
    except Exception as e:
        text = buf.getvalue()
        tail = '\n'.join(text.strip().splitlines()[-3:])
        msg = ('%s: %s' % (type(e).__name__, e)).strip()
        return False, (tail + '\n' + msg).strip()
    finally:
        sys.argv = saved_argv


def step_check_python():
    log('[1/7] 检查运行环境')
    # exe 模式：Python 运行时与所需依赖全部内置，绝不能再去 pip 下载（无网/无 Python 的电脑也要能直接用）
    if getattr(sys, 'frozen', False):
        log('    ✓ 内置运行时（exe 自带，无需外部 Python 或联网）')
        return True
    if sys.version_info < (3, 8):
        log('    ✗ Python 版本过低：%s（需要 3.8+）' % sys.version.split()[0])
        return False
    log('    ✓ Python %s' % sys.version.split()[0])
    ok = ensure_deps()
    if not ok:
        log('    ! 部分依赖缺失，相关功能（抓官方数据 / 读查分表）可能不可用')
        log('      可手动安装：pip install -i %s requests openpyxl' % TSINGHUA)
    return True


def step_songs():
    log('[2/7] 曲目库 data/songs.json')
    if os.path.exists(SONGS):
        try:
            d = json.load(open(SONGS, encoding='utf-8'))
            n = len(d.get('songs', []))
            c = sum(len(s.get('diff', [])) for s in d.get('songs', []))
            log('    ✓ 已存在：%d 首曲目 / %d 个谱面' % (n, c))
            return True
        except Exception as e:
            log('    ! 文件损坏（%s），尝试重建' % e)
    ok, tail = run_tool('export_songs.py')
    if ok:
        log('    ✓ 已由 export_songs.py 生成')
        log('      ' + tail.replace('\n', '\n      '))
    else:
        log('    ✗ 生成失败：')
        log('      ' + tail.replace('\n', '\n      '))
        log('      提示：重建曲目库需要游戏的 songlist.json 与 parsedconstant.csv，')
        log('            把它们放到本程序目录旁边后重试；')
        log('            通常不需要重建 —— exe 里已自带曲目库。')
    return ok


def step_demo():
    log('[3/7] 示例数据 data/players/demo.json')
    if os.path.exists(DEMO):
        try:
            d = json.load(open(DEMO, encoding='utf-8'))
            log('    ✓ 已存在：%d 条成绩' % d['meta']['scored'])
            return True
        except Exception as e:
            log('    ! 文件损坏（%s），重新生成' % e)
    ok, tail = run_tool('make_demo_data.py')
    if ok:
        log('    ✓ 已生成')
        log('      ' + tail.replace('\n', '\n      '))
    else:
        log('    ✗ 生成失败：')
        log('      ' + tail.replace('\n', '\n      '))
    return ok


def step_official(force):
    """官方数据检查。

    ★ 启动阶段绝不主动联网抓取。
      抓取要登录态（读 cookie / 扫码 / 可能需要 UAC），一旦网络或登录
      出问题就会把整个启动流程卡住（曾经卡 15 分钟以上）。
      所以这里只做三件事：
        1. 有数据 → 显示条数和新鲜度
        2. 没有数据 → 给一句提示，让用户需要时自己去「更新成绩」抓
        3. --fetch 显式要求时，才真的去抓
    """
    log('[4/7] 官方数据（国际服 / 国服）')
    servs = [('global', OFFICIAL, '国际服'), ('cn', OFFICIAL_CN, '国服')]
    missing = []
    for key, path, label in servs:
        name = os.path.basename(path)
        if os.path.exists(path):
            age = (time.time() - os.path.getmtime(path)) / 86400
            try:
                d = json.load(open(path, encoding='utf-8'))
                n = len(d.get('scores', []))
            except Exception:
                n = -1
            if n > 0:
                log('    ✓ %s：%s 有 %d 条成绩，%.1f 天前更新'
                    % (label, name, n, age))
                if age > OFFICIAL_MAX_AGE_DAYS:
                    log('        （偏旧，可用 --fetch 重新抓取）')
                continue

        # 没有可用数据 —— 默认只提示，不联网
        missing.append(label)
        if force:
            log('    · %s：强制重新抓取…' % label)
            ok, tail = run_tool('fetch_official_scores.py', '--server', key,
                                timeout=180)
            if not ok:
                log('      × %s 抓取失败，已跳过（不影响启动）' % label)
                last = (tail or '').strip().splitlines()
                if last:
                    log('        ' + last[-1])
                continue
            ok2, tail2 = run_tool('build_official_player.py', '--server', key)
            if ok2:
                log('      ✓ %s 官方数据已就绪' % label)
            else:
                log('      × %s 转换失败（已跳过）' % label)
        else:
            log('    · %s：暂无数据' % label)

    if missing and not force:
        log('    （%s 没有数据，不影响使用；需要时在网页里点「更新成绩」抓取）'
            % '、'.join(missing))
    return True


def step_anomaly():
    """异常物量：数据已在打包时植入 songs.json，运行时不需要做任何事。

    历史上这里会调 scan_srv_notes.py --apply 把缓存写回 songs.json，
    但那要求用户机器上存在 data/players/srv_notes_cache.json；
    而打包明确排除了 data/players，所以这个分支在用户机器上永远走不通。

    现在的做法：扫描在开发者机器上跑一次，结果（srvExtra 字段）随
    data/songs.json 一起打进 exe。用户端只读，不联网、不写盘。
    """
    log('[5/7] 异常物量 → 已内置于曲目数据')
    sp = os.path.join(HERE, 'data', 'songs.json')
    try:
        songs = json.load(open(sp, encoding='utf-8'))['songs']
        n = sum(1 for s in songs for d in s.get('diff') or [] if d.get('srvExtra'))
        log('    ✓ 曲目库里已带 %d 张异常物量记录（无需扫描）' % n)
    except Exception as e:
        log('    · 曲目库读取跳过：%s' % e)
    return True


def port_free(port):
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(('127.0.0.1', port))
            return True
        except OSError:
            return False


def step_serve(port, open_browser):
    log('[7/7] 启动本地服务')
    serve = os.path.join(TOOLS, 'serve.py')
    if not os.path.exists(serve):
        log('    ✗ 找不到 tools/serve.py')
        return 1
    if not port_free(port):
        for p in range(port + 1, port + 21):
            if port_free(p):
                log('    ! 端口 %d 已被占用，改用 %d' % (port, p))
                port = p
                break
        else:
            log('    ✗ 端口 %d~%d 全被占用，请用 --port 指定' % (port, port + 20))
            return 1
    url = 'http://127.0.0.1:%d/' % port
    log('    ✓ %s' % url)
    log('    按 Ctrl+C 停止\n')

    # 自检放在独立线程：服务本身必须在「主线程」跑。
    # 之前把服务放子线程、主线程 join，服务线程一有小异常整个进程就退，
    # 表现就是「网站打开后一两秒就断」。
    import threading
    import urllib.request
    import webbrowser

    def health_check():
        """等服务起来后做一次自检，并告诉用户结果。

        注意：必须绕开系统代理。很多人开着代理软件（Clash/v2ray 等），
        urllib 会把这个对 127.0.0.1 的请求也塞给代理，代理返回 502，
        于是自检「失败」——浏览器也就不再自动打开了。
        本机请求不该走代理，这里显式禁用。
        """
        # 空 ProxyHandler = 不走任何代理
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                with opener.open(url, timeout=2) as r:
                    if r.status == 200:
                        log('    ✓ 服务自检通过' + ('，浏览器即将打开' if open_browser else ''))
                        if open_browser:
                            try:
                                webbrowser.open(url)
                                log('    → %s' % url)
                            except Exception:
                                log('    ! 无法自动打开浏览器，请手动访问上面的地址')
                        return
            except Exception:
                time.sleep(0.3)
        log('    ! 自检没连上，但服务仍在运行')
        log('      如果浏览器打不开，请手动访问：%s' % url)
        log('      仍不行的话：换浏览器、或关掉代理软件后再试')
        # 自检失败也别忘了用户：照样尝试打开浏览器，
        # 打不开只是没反应，比「什么都不做」强
        if open_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass

    threading.Thread(target=health_check, daemon=True).start()

    # 服务在主线程常驻（serve.main 内部是 serve_forever）
    try:
        sys.path.insert(0, TOOLS)
        import serve as serve_mod
        serve_mod.PORT = port
        serve_mod.main()
        return 0
    except KeyboardInterrupt:
        log('\n已停止')
        return 0
    except OSError as e:
        log('    ✗ 服务启动失败：%s' % e)
        log('      端口可能被占用，试试：查分站.exe --port 8080')
        return 1
    except Exception as e:
        log('    ✗ 服务异常退出：%s: %s' % (type(e).__name__, e))
        return 1


def _spawn_background_update():
    """把更新检查丢到独立进程里继续跑，主程序立刻进入界面。

    用独立进程而不是线程：更新可能要下载 20MB 并替换 exe，
    主进程随时可能被用户关掉，独立进程能跑完。
    """
    import subprocess
    try:
        env = dict(os.environ, ARCACA_BG_UPDATE='1')
        kwargs = {}
        if os.name == 'nt':
            # 不弹窗、不抢焦点，父进程退出后仍继续
            kwargs['creationflags'] = (getattr(subprocess, 'DETACHED_PROCESS', 0)
                                       | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
                                       | getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        else:
            kwargs['start_new_session'] = True
        subprocess.Popen([sys.executable, os.path.abspath(__file__), '--bg-update'],
                         env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True, **kwargs)
    except Exception as e:
        log('      （后台更新启动失败：%s，不影响使用）' % e)


def run_background_update():
    """--bg-update 入口：检查 + 下载资源更新，带实时进度输出。

    ★ 之前完全静默（stdout 重定向到 DEVNULL），ECS 上跑了什么都看不到。
      现在每一步都打印，前台 CMD 里能实时看到进度（配合「更新任务-实时进度.bat」）。
    """
    import time
    log('=' * 56)
    log(' 自动更新任务  %s' % time.strftime('%Y-%m-%d %H:%M:%S'))
    log('=' * 56)
    try:
        sys.path.insert(0, TOOLS)
        import updater
    except Exception as e:
        log('  ✗ 更新模块不可用：%s' % e)
        return 1

    log('[1/3] 检查更新…')
    try:
        r = updater.check_updates()
    except Exception as e:
        log('  ✗ 检查异常：%s' % e)
        return 1
    if not r.get('ok'):
        log('  ✗ 检查失败：%s' % (r.get('error') or '未知错误'))
        return 1

    pending = r.get('pending') or []
    local_v = r.get('local_version') or '?'
    remote_v = r.get('remote_version') or '?'
    if not pending and not r.get('exe_newer'):
        log('  ✓ 已是最新（本地 v%s，远端 v%s）' % (local_v, remote_v))
        return 0
    log('  发现更新：本地 v%s → 远端 v%s' % (local_v, remote_v))
    if r.get('exe_newer'):
        log('  ▶ 整包更新（约 20MB）：--bg-update 不自动替换，'
            '下次启动程序时由启动器下载')
        return 0

    if pending:
        log('[2/3] 下载 %d 个资源文件…' % len(pending))
        done = {'n': 0, 'total': len(pending)}

        def on_file(rel, status):
            done['n'] += 1
            tag = '✓' if status == 'ok' else '✗'
            log('  [%d/%d] %s %s' % (done['n'], done['total'], tag, rel))

        ok, fails = updater.apply_updates(r, on_file=on_file)
        log('[3/3] 完成：成功 %d，失败 %d' % (ok, len(fails)))
        if fails:
            for path, msg in fails[:5]:
                log('  ✗ %s：%s' % (path, msg))
            return 2
    return 0


def step_update(auto, do_restart=True):
    """检查更新。

    策略（整包优先）：
      * 启动器有新版 → 下载整包自动替换 exe，并删除 data_extra
        （新 exe 自带当时的完整资源，增量目录就成了冗余）
      * 只有资源有变化 → 只下载变化的部分进 data_extra，exe 不动
    返回 True 表示已安排重启，调用方应立即退出。

    ★ 3 秒硬上限：国内网络访问 GitHub 常常要十几秒，启动被卡在
      「检查更新」上非常难受。所以这里最多等 QUICK_UPDATE_WAIT 秒，
      超时就先进界面，检查转到后台线程继续跑；后台跑出结果后
      写进缓存文件，下次启动直接复用，真正的下载由后台完成。
    """
    log('[6/7] 检查更新')
    try:
        sys.path.insert(0, TOOLS)
        import updater
        import exe_upgrade
    except Exception as e:
        log('    ! 更新模块不可用（%s），跳过' % e)
        return False

    import threading

    box = {}

    def _check():
        try:
            box['r'] = updater.check_updates()
        except BaseException as e:       # 后台线程里的异常不会传出去
            box['err'] = e

    th = threading.Thread(target=_check, daemon=True, name='update-check')
    th.start()
    th.join(QUICK_UPDATE_WAIT)

    if th.is_alive():
        # 超时：不阻塞启动。检查继续在后台跑，结束后自己处理下载。
        log('    · 网络较慢（>%ds），先进入界面，更新检查转到后台继续'
            % QUICK_UPDATE_WAIT)
        _spawn_background_update()
        return False

    r = box.get('r')
    if r is None:
        log('    · 检查更新失败（%s），跳过' % box.get('err'))
        return False

    if not r.get('ok'):
        log('    · 暂时连不上更新服务器（不影响使用）')
        first = (r.get('error') or '').splitlines()
        if first:
            log('      ' + first[0][:100])
        return False

    remote = r.get('remote_version') or '?'
    log('    · 当前版本 %s，最新版本 %s' % (r['local_version'], remote))
    if r.get('game_version'):
        log('    · 曲目数据版本 %s' % r['game_version'])

    need_exe = r.get('exe_newer')
    pending = r.get('pending') or []

    if not need_exe and not pending:
        blocked = r.get('blocked_by_version')
        if blocked:
            # 开发版版本号高于线上，资源被护栏拦下——这是有意为之，
            # 不是「没更新成功」，别让开发者误以为坏了。
            log('    ✓ 本地版本 %s 高于线上 %s，已拦截 %d 个资源的自动覆盖'
                % (r.get('local_version') or '?', remote, blocked))
        else:
            log('    ✓ 已是最新（%d 个资源文件已核对）' % r.get('uptodate', 0))
        return False

    ov = exe_upgrade.overlay_dir()
    has_overlay = os.path.isdir(ov)

    # ---------- 情况一：整包升级 ----------
    if need_exe:
        dl = r.get('exe_download') or ''
        log('    ↑ 发现新版本 %s（本次更新了程序功能）' % remote)
        if r.get('exe_notes'):
            log('      %s' % r['exe_notes'])

        if not dl:
            log('    ! 清单里没有提供整包下载地址')
            log('      请手动下载：%s' % r.get('exe_url'))
            return False

        if exe_upgrade.current_exe() is None:
            log('    · 当前是源码运行模式，不自动替换；请手动下载新版本')
            log('      %s' % r.get('exe_url'))
            return False

        dest = os.path.join(exe_upgrade.exe_dir(), '_new_version.exe.pending')
        log('    · 正在下载新版本（约 20MB，请稍候）…')

        def progress(done, total):
            pct = int(done * 100 / total) if total else 0
            bar = '#' * (pct // 5) + '.' * (20 - pct // 5)
            sys.stdout.write('\r      [%s] %3d%%  %.1f/%.1f MB'
                             % (bar, pct, done / 1048576, total / 1048576))
            sys.stdout.flush()

        ok, info = exe_upgrade.download_exe(
            dl, dest, r.get('exe_sha256') or '', on_progress=progress)
        sys.stdout.write('\n')
        if not ok:
            log('    ! 下载失败：%s' % info)
            log('      可以稍后重试，或手动下载：%s' % r.get('exe_url'))
            return False

        log('    ✓ 下载完成，正在替换…')
        if has_overlay:
            log('      新版本已自带最新资源，将同时清理增量目录')
        if not do_restart:
            log('    · 已按参数在下载后停止（--update-only）')
            log('      新版本文件：%s' % dest)
            return False

        started, msg = exe_upgrade.apply_exe_update(dest)
        if started:
            log('    ✓ 即将重启到新版本，本窗口会关闭')
            log('      你的成绩与配置保存在浏览器里，不受影响')
            if has_overlay:
                n = exe_upgrade.cleanup_overlay()
                log('      已清理增量目录（%d 个文件）' % n)
            return True
        log('    ! 自动替换失败：%s' % msg)
        log('      请手动下载：%s' % r.get('exe_url'))
        return False

    # ---------- 情况二：只更新资源 ----------
    if r.get('exe_version') and r.get('exe_version') != r['local_version']:
        log('    · 远端有新版本 %s，但只是曲目/封面更新，无需换程序'
            % r['exe_version'])
    total = sum(int(p.get('size') or 0) for p in pending)
    log('    ↑ 有 %d 个资源需要更新（约 %.1f MB）'
        % (len(pending), total / 1024 / 1024))
    for p in pending[:5]:
        log('      · %s（%s）' % (p['path'], p.get('reason')))
    if len(pending) > 5:
        log('      … 还有 %d 个' % (len(pending) - 5))

    log('      正在下载…')

    def on_file(path, status):
        if status == 'fail':
            log('      ! 失败：%s' % path)

    ok, fails = updater.apply_updates(r, on_file=on_file)
    if ok:
        log('    ✓ 已更新 %d 个文件到增量目录' % ok)
        log('      %s' % updater.overlay_dir())
        log('      新内容已在本次生效')
    if fails:
        log('    ! %d 个文件下载失败，下次启动会自动重试' % len(fails))
        for path, msg in fails[:3]:
            log('      · %s：%s' % (path, msg))
    return False


def start_serve(port, open_browser):
    """[7/7] 启动服务（拆出来，方便上面控制顺序）。"""
    return step_serve(port, open_browser)


def main():
    ap = argparse.ArgumentParser(description='一键启动 Arcaea 查分站')
    ap.add_argument('--port', type=int, default=27801,
                    help='本地服务端口（默认 27801）')
    ap.add_argument('--fetch', action='store_true', help='强制重新抓取官方数据')
    ap.add_argument('--no-browser', action='store_true', help='不自动打开浏览器')
    ap.add_argument('--data-only', action='store_true', help='只准备数据，不启动服务')
    ap.add_argument('--no-update', action='store_true', help='跳过更新检查')
    ap.add_argument('--update-only', action='store_true',
                    help='只下载更新，替换完不自动重启')
    ap.add_argument('--bg-update', action='store_true',
                    help='内部用：后台检查并下载更新，然后退出')
    ap.add_argument('--version', action='version', version=version_label(),
                    help='打印版本号后退出')
    a = ap.parse_args()

    if a.bg_update:
        return run_background_update()

    os.makedirs(PLAYERS, exist_ok=True)
    log('=' * 56)
    log(' Arcaea OFFLINE pro 启动器')
    log('=' * 56)
    debug_banner()

    step_check_python()
    step_songs()
    step_demo()
    step_official(a.fetch)
    step_anomaly()

    if a.no_update:
        log('[6/7] 检查更新')
        log('    · 已按参数跳过（--no-update）')
    else:
        will_restart = step_update(auto=True, do_restart=not a.update_only)
        if will_restart:
            # 替换脚本会等本进程退出，这里尽快结束
            log('\n正在退出，稍后会自动启动新版本…')
            return 0

    if a.data_only:
        log('\n数据准备完成（--data-only，未启动服务）')
        return 0
    return start_serve(a.port, not a.no_browser)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)