"""启动器整包升级：下载新 exe → 替换旧的 → 清掉增量资源目录。

为什么要删 data_extra：
    新 exe 自带当时的完整曲目库和封面，data_extra 里的旧增量就成了冗余，
    留着反而可能盖住新版资源。所以换包成功后一并清理。

安全性设计（重要）：
  1. 新 exe 先下载到临时文件并校验大小/哈希，确认完整后才动手
  2. Windows 下运行中的 exe 不能覆盖自己，所以用「改名 → 落地 → 重启」
     的批处理中转，进程退出后再替换
  3. 替换失败时旧 exe 仍在（改名后的 .old），不会让用户无程序可用
"""
import hashlib
import os
import subprocess
import sys


def _p(msg):
    print(msg, flush=True)


def terminate_other_instances(exe_path=None):
    """结束同名的其它启动器进程（保留当前进程）。

    更新整包时旧进程会锁住 exe，导致「改名 → 落地」失败，用户看到的就是
    「更新完了但没有新 exe」。这里在替换前默认把所有同名旧进程结束掉，
    不询问用户；Windows 的 taskkill 用 PID 过滤排除当前进程。
    返回 True 表示 taskkill 执行成功（没有其它进程时返回码可能非 0，忽略）。
    """
    exe = os.path.abspath(exe_path or current_exe() or '')
    if not exe:
        return False
    name = os.path.basename(exe)
    if not name:
        return False
    try:
        r = subprocess.run(
            ['taskkill', '/F', '/T', '/IM', name, '/FI', 'PID ne %d' % os.getpid()],
            capture_output=True, text=True, errors='replace', timeout=15,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return r.returncode == 0
    except Exception:
        return False


def overlay_dir():
    """增量资源目录（与 updater.overlay_dir 保持一致）。"""
    base = exe_dir()
    return os.path.join(base, 'data_extra')


def exe_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def current_exe():
    """当前 exe 路径；源码运行时返回 None（不允许自动替换）。"""
    if not getattr(sys, 'frozen', False):
        return None
    return os.path.abspath(sys.executable)


def download_exe(url, dest, expect_sha256='', on_progress=None):
    """下载新 exe 到 dest（临时文件），返回 (成功?, 说明)。"""
    import urllib.request
    tmp = dest + '.download'
    try:
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Arcaea-OFFLINE-pro-updater'})
        h = hashlib.sha256()
        total = 0
        with urllib.request.urlopen(req, timeout=30) as r, open(tmp, 'wb') as f:
            length = int(r.headers.get('Content-Length') or 0)
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                total += len(chunk)
                if on_progress and length:
                    on_progress(total, length)
        if expect_sha256:
            if h.hexdigest().lower() != expect_sha256.lower():
                os.remove(tmp)
                return False, '校验失败，下载的文件不完整'
        os.replace(tmp, dest)
        return True, tmp
    except Exception as e:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False, str(e)


def cleanup_overlay():
    """删除增量资源目录。返回删除的文件数。"""
    import shutil
    ov = overlay_dir()
    if not os.path.isdir(ov):
        return 0
    n = sum(len(files) for _, _, files in os.walk(ov))
    shutil.rmtree(ov, ignore_errors=True)
    return n


def build_replace_script(exe_path, new_file, remove_dir):
    """生成「等本进程退出后替换 exe」的批处理。

    Windows 不允许覆盖正在运行的可执行文件，所以：
      1. 脚本先等 2 秒，确保本进程已退出
      2. 再按镜像名结束残留旧进程（Python 侧通常会先杀一遍，这里兜底）
      3. 把旧 exe 改名成 .old（失败就说明还被占用，最多重试 20 秒）
      4. 把新文件改名为正式 exe
      5. 删除增量目录
      6. 重启新 exe
      7. 删掉自己
    任何一步失败都会尽量把 .old 改回去并重启旧版，避免用户没有程序可用。
    """
    bat = os.path.join(exe_dir(), '_update_exe.bat')
    q = lambda s: '"%s"' % s            # noqa: E731
    name = os.path.basename(exe_path)
    lines = [
        '@echo off',
        'chcp 65001 >nul',
        'timeout /t 2 /nobreak >nul',
        'rem 兜底：按镜像名结束旧进程；当前进程此时已退出，不会杀到自己',
        'taskkill /F /T /IM %s >nul 2>&1' % q(name),
        'set /a tries=0',
        ':waitloop',
        'set /a tries+=1',
        'if %tries% gtr 20 goto failed',
        'del /f /q "%s.old" >nul 2>&1' % exe_path,
        'ren %s "%s.old" 2>nul' % (q(exe_path), name),
        'if not exist %s goto renamed' % q(exe_path),
        'timeout /t 1 /nobreak >nul',
        'goto waitloop',
        ':renamed',
        'move /y %s %s >nul' % (q(new_file), q(exe_path)),
        'if not exist %s goto failed_restore' % q(exe_path),
        'if exist %s (' % q(remove_dir),
        '  rmdir /s /q %s' % q(remove_dir),
        ')',
        'del /f /q "%s.old" 2>nul' % exe_path,
        'start "" %s' % q(exe_path),
        'del /f /q "%%~f0"',
        'exit /b 0',
        ':failed_restore',
        'if exist "%s.old" ren "%s.old" %s' % (exe_path, exe_path, q(name)),
        'start "" %s' % q(exe_path),
        'del /f /q %s >nul 2>&1' % q(new_file),
        'del /f /q "%%~f0"',
        'exit /b 1',
        ':failed',
        'if exist "%s.old" ren "%s.old" %s' % (exe_path, exe_path, q(name)),
        'start "" %s' % q(exe_path),
        'del /f /q "%%~f0"',
        'exit /b 1',
    ]
    with open(bat, 'w', encoding='utf-8') as f:
        f.write('\r\n'.join(lines) + '\r\n')
    return bat


def apply_exe_update(new_file, will_restart=True):
    """用已下载好的 new_file 替换当前 exe。

    返回 (成功?, 说明)。成功时调用方应立即退出进程。
    """
    exe = current_exe()
    if not exe:
        return False, '当前是源码运行模式，不支持自动替换，请手动下载新版本'
    if not os.path.isfile(new_file):
        return False, '新版本文件不存在'
    need = os.path.getsize(exe)
    got = os.path.getsize(new_file)
    # 粗略完整性检查：新 exe 至少 5MB，否则肯定下载坏了
    if got < 5 * 1024 * 1024:
        return False, '新版本文件过小（%d 字节），可能下载不完整' % got

    # 更新前默认结束所有同名旧进程：多个窗口同时开着时，旧进程会锁住 exe，
    # 「改名 → 落地」就会卡住，最后用户看到更新完成却没有新 exe。
    if terminate_other_instances(exe):
        _p('  · 已结束其它旧版启动器进程')

    bat = build_replace_script(exe, new_file, overlay_dir())
    try:
        subprocess.Popen(['cmd', '/c', bat], cwd=exe_dir(),
                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return True, bat
    except Exception as e:
        return False, '无法启动替换脚本：%s' % e