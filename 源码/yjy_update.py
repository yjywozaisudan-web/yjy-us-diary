# -*- coding: utf-8 -*-
"""yjy_update —— 版本号 / 云端版本校对 / 数据写入方标记 / 一键自更新

接入方式（两行）：
    import yjy_update                     # 放在主程序 import 区
    yjy_update.install(self)              # 放在 MainWindow.__init__ 末尾

命令行自检（不需要开界面）：
    python yjy_update.py --check <数据文件路径>
"""
from __future__ import annotations

import datetime
import json
import os
import socket
import subprocess
import sys
import threading
import urllib.request

# ---------------------------------------------------------------- 版本常量
APP_VERSION = "20261212.9"
BUILD_TIME = "2026-12-12 18:31"

MANIFEST_NAME = "version.json"
PAGE_URL = "https://yjywozaisudan-web.github.io/yjy-us-diary/"
MANIFEST_URLS = (
    "https://yjywozaisudan-web.github.io/yjy-us-diary/version.json",
    "https://raw.githubusercontent.com/yjywozaisudan-web/yjy-us-diary/main/version.json",
)
REPO = "yjywozaisudan-web/yjy-us-diary"
RELEASE_API = "https://api.github.com/repos/%s/releases/latest" % REPO
LABEL_COLOR = "#6E7B6B"
WARN_COLOR = "#B8661A"
MIN_EXE_BYTES = 40 * 1024 * 1024          # 小于这个数一律当下载失败

_manifest_cache = {"t": 0.0, "v": None}


# ---------------------------------------------------------------- 基础
def host_name() -> str:
    try:
        return socket.gethostname()
    except Exception:
        return "unknown"


def now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def ver_tuple(s):
    out = []
    for part in str(s or "").replace("-", ".").split("."):
        try:
            out.append(int(part))
        except Exception:
            out.append(0)
    return tuple(out) or (0,)


def data_date(data) -> str:
    try:
        dates = [k for k in (data.get("daily_log") or {}) if isinstance(k, str)]
        return max(dates) if dates else ""
    except Exception:
        return ""


def stamp(data) -> None:
    """每次保存数据前，写上“谁写的、什么版本写的”"""
    st = data.get("settings")
    if not isinstance(st, dict):
        st = {}
        data["settings"] = st
    st["app_version"] = APP_VERSION
    st["last_writer"] = host_name()
    st["last_write"] = now_str()


# ---------------------------------------------------------------- version.json
def build_manifest(data, data_file: str = "") -> dict:
    size = 0
    if data_file and os.path.exists(data_file):
        try:
            size = os.path.getsize(data_file)
        except Exception:
            size = 0
    return {
        "app": "yjy-us-diary",
        "app_version": APP_VERSION,
        "build_time": BUILD_TIME,
        "data_updated": data_date(data),
        "written_at": now_str(),
        "writer": host_name(),
        "data_file": os.path.basename(data_file) if data_file else "",
        "data_size": size,
    }


def write_manifest(data_file: str, data) -> None:
    if not data_file:
        return
    try:
        mpath = os.path.join(os.path.dirname(os.path.abspath(data_file)), MANIFEST_NAME)
        tmp = mpath + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(build_manifest(data, data_file), f, ensure_ascii=False, indent=2)
        os.replace(tmp, mpath)
    except Exception:
        pass


def _cloud_manifest_file():
    """本机 WPS 云盘镜像目录里的 version.json（另一台电脑写进来的那份）"""
    import glob

    home = os.path.expanduser("~")
    pats = [
        os.path.join(home, "WPSDrive", "*", "WPS云盘", "美股", "*", MANIFEST_NAME),
        os.path.join(home, "WPSDrive", "*", "WPS云盘", "美股", MANIFEST_NAME),
        os.path.join(home, "WPSDrive", "*", "WPS云盘", "*", MANIFEST_NAME),
    ]
    found = []
    for p in pats:
        found.extend(glob.glob(p))
    if not found:
        return ""
    try:
        return max(found, key=os.path.getmtime)
    except Exception:
        return found[0]


def fetch_manifest(timeout: int = 6, force: bool = False):
    """返回 (manifest or None, 错误说明)。先看 GitHub Pages，再退回本机云盘镜像里的 version.json"""
    import time

    if not force and _manifest_cache["v"] is not None and time.time() - _manifest_cache["t"] < 600:
        return _manifest_cache["v"], ""
    last_err = ""
    for url in MANIFEST_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 yjy-us-diary"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8", "replace")
            m = json.loads(raw)
            if not isinstance(m, dict):
                raise ValueError("version.json 格式不对")
            m["_source"] = url
            _manifest_cache["t"] = time.time()
            _manifest_cache["v"] = m
            return m, ""
        except Exception as e:
            last_err = f"{url} -> {e}"
    # 退路：云盘镜像目录
    cf = _cloud_manifest_file()
    if cf:
        try:
            with open(cf, "r", encoding="utf-8") as f:
                m = json.load(f)
            if isinstance(m, dict):
                m["_source"] = "云盘：" + cf
                _manifest_cache["t"] = time.time()
                _manifest_cache["v"] = m
                return m, ""
        except Exception as e:
            last_err += f" | 云盘 {cf} -> {e}"
    return None, last_err


# ---------------------------------------------------------------- 一键自更新
def latest_exe_asset(timeout: int = 15):
    """从最新 Release 里找 exe 资产：返回 (url, size, name, tag)"""
    req = urllib.request.Request(
        RELEASE_API,
        headers={"User-Agent": "yjy-us-diary", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        rel = json.loads(r.read().decode("utf-8", "replace"))
    tag = rel.get("tag_name") or ""
    for a in rel.get("assets") or []:
        name = str(a.get("name") or "")
        if name.lower().endswith(".exe"):
            return a.get("browser_download_url") or "", int(a.get("size") or 0), name, tag
    return "", 0, "", tag


def release_asset_url(ver) -> str:
    """按命名规则直接拼 Release 资产地址（API 限流时的退路）"""
    tag = "v" + str(ver or "").strip().lstrip("v")
    return "https://github.com/%s/releases/download/%s/yjy-us-diary-%s.exe" % (REPO, tag, tag)


def _frozen_exe() -> str:
    if getattr(sys, "frozen", False):
        return os.path.abspath(sys.executable)
    return ""


def _msg(win, kind, title, text):
    from PySide6.QtWidgets import QMessageBox

    fn = {"info": QMessageBox.information, "warn": QMessageBox.warning,
          "err": QMessageBox.critical}.get(kind, QMessageBox.information)
    fn(win, title, text)


def run_self_update(win):
    """工具栏「一键更新」：比版本 -> 下载 -> 换文件 -> 重启"""
    exe = _frozen_exe()
    if not exe:
        _msg(win, "info", "一键更新",
             "当前是源码运行模式，不能替换自身。\n请用打包后的 exe 运行，或在源码里更新后重新打包。")
        return
    m, err = fetch_manifest(force=True)
    if not m:
        _msg(win, "warn", "一键更新", "取不到云端版本信息：\n%s" % err[:300])
        return
    remote_ver = str(m.get("app_version") or "")
    if ver_tuple(remote_ver) <= ver_tuple(APP_VERSION):
        _msg(win, "info", "一键更新",
             "已是最新版本。\n本机 v%s（%s）\n云端 v%s" % (APP_VERSION, BUILD_TIME, remote_ver or "—"))
        return
    from PySide6.QtWidgets import QMessageBox

    ans = QMessageBox.question(
        win, "发现新版本",
        "云端有新版本：v%s（构建 %s）\n本机版本：v%s\n\n下载完成后会自动替换并重启程序。现在更新吗？"
        % (remote_ver, m.get("build_time") or "—", APP_VERSION),
        QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
    )
    if ans != QMessageBox.Yes:
        return
    url, size, name, tag = "", 0, "", ""
    try:
        url, size, name, tag = latest_exe_asset()
    except Exception:
        url, size, name, tag = "", 0, "", ""      # API 限流/超时都走下面的命名规则退路
    if not url:
        url = release_asset_url(remote_ver)
        size = 0
        name = os.path.basename(url)
    if not url:
        _msg(win, "warn", "一键更新", "拼不出下载地址，请到下载页手动取。")
        return

    dlg = _progress_dialog(win, name)
    tmp = os.path.join(os.path.dirname(exe), "美股跟踪_下载中.exe")
    state = {"done": False, "err": "", "pct": 0, "got": 0}

    def worker():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "yjy-us-diary"})
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
                total = int(r.headers.get("Content-Length") or size or 0)
                got = 0
                while True:
                    chunk = r.read(262144)
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    state["got"] = got
                    if total:
                        state["pct"] = min(99, int(got * 100 / total))
            state["pct"] = 100
        except Exception as e:
            state["err"] = str(e)
        finally:
            state["done"] = True

    th = threading.Thread(target=worker, daemon=True)
    th.start()
    import time
    from PySide6.QtWidgets import QApplication

    while not state["done"]:
        QApplication.processEvents()
        dlg.setValue(state["pct"])
        dlg.setLabelText("正在下载 %s … %d%%（%.1f MB）"
                         % (name, state["pct"], state["got"] / 1048576.0))
        time.sleep(0.12)
    dlg.close()

    if state["err"]:
        _cleanup(tmp)
        _msg(win, "err", "一键更新", "下载失败：\n%s" % state["err"][:300])
        return
    ok, why = _validate_exe(tmp, size)
    if not ok:
        _cleanup(tmp)
        _msg(win, "err", "一键更新", "下载的文件校验不通过：%s\n已删除，本机程序未改动。" % why)
        return

    backup = os.path.join(os.path.dirname(exe), "美股跟踪_上一版_v%s.exe" % APP_VERSION)
    try:
        _cleanup(backup)
        os.replace(exe, backup)          # 运行中的 exe 允许改名，不允许删除
    except Exception as e:
        _cleanup(tmp)
        _msg(win, "err", "一键更新", "备份旧程序失败，已中止：\n%s" % str(e)[:300])
        return
    try:
        os.replace(tmp, exe)
    except Exception as e:
        try:
            os.replace(backup, exe)      # 回滚
        except Exception:
            pass
        _cleanup(tmp)
        _msg(win, "err", "一键更新", "替换失败，已回滚旧程序：\n%s" % str(e)[:300])
        return

    try:
        subprocess.Popen([exe], cwd=os.path.dirname(exe), close_fds=True)
    except Exception as e:
        _msg(win, "warn", "一键更新",
             "新版本已就位，但自动启动失败：%s\n请手动双击程序。旧版备份：%s" % (str(e)[:200], backup))
    try:
        win.close()
    except Exception:
        pass
    QApplication.quit()


def _progress_dialog(win, name):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QProgressDialog

    dlg = QProgressDialog("正在下载 %s …" % name, "", 0, 100, win)
    dlg.setWindowTitle("一键更新")
    dlg.setWindowModality(Qt.WindowModal)
    dlg.setMinimumDuration(0)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    dlg.setCancelButton(None)
    dlg.show()
    return dlg


def _cleanup(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


def _validate_exe(path, expect_size=0):
    try:
        size = os.path.getsize(path)
    except Exception as e:
        return False, "文件不存在（%s）" % e
    if size < MIN_EXE_BYTES:
        return False, "体积只有 %d 字节，明显不完整" % size
    if expect_size and abs(size - expect_size) > max(4096, int(expect_size * 0.01)):
        return False, "体积 %d 与 Release 标注的 %d 不符" % (size, expect_size)
    try:
        with open(path, "rb") as f:
            if f.read(2) != b"MZ":
                return False, "不是有效的 Windows 可执行文件"
    except Exception as e:
        return False, "读取失败（%s）" % e
    return True, ""


# ---------------------------------------------------------------- 界面接入
def _find_button(win, text):
    try:
        from PySide6.QtWidgets import QPushButton
    except Exception:
        return None
    for w in win.findChildren(QPushButton):
        try:
            if w.text().strip() == text:
                return w
        except Exception:
            pass
    return None


def _label_text(win) -> str:
    try:
        st = win.store.data.get("settings") or {}
        d = data_date(win.store.data) or "—"
        w = st.get("last_writer") or host_name()
        return f"程序 v{APP_VERSION} ｜ 数据 {d[-5:] if d != '—' else d} ｜ 本机 {w}"
    except Exception:
        return f"程序 v{APP_VERSION}"


def _patch_store(win) -> None:
    store = getattr(win, "store", None)
    if store is None:
        return
    cls = type(store)
    if getattr(cls, "_yjy_save_wrapped", False):
        return
    orig_save = cls.save

    def save(self):
        try:
            stamp(self.data)
            write_manifest(getattr(self, "path", ""), self.data)
        except Exception:
            pass
        return orig_save(self)

    cls.save = save
    cls._yjy_save_wrapped = True


def _layout_of(root, widget):
    """找到真正容纳这个控件的那个布局（控件 parentWidget 不等于其所在的子布局）"""
    try:
        from PySide6.QtWidgets import QLayout
    except Exception:
        return None
    for lay in root.findChildren(QLayout):
        try:
            if lay.indexOf(widget) >= 0:
                return lay
        except Exception:
            pass
    return None


def _add_toolbar_items(win):
    """在按钮行上方插一条独立状态行：版本信息 + 检查更新 + 一键更新（避免被挤出窗口）"""
    from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton

    anchor = (_find_button(win, "数据导出") or _find_button(win, "刷新行情")
              or _find_button(win, "导出手机版"))
    if anchor is None:
        return None, None
    lay = _layout_of(win, anchor)
    if lay is None:
        return None, None

    btn = QPushButton("检查更新")
    btn.setToolTip("比对云端 version.json：看两台电脑的程序版本、数据日期是否一致")
    btn.clicked.connect(lambda: show_check_dialog(win))

    up = QPushButton("一键更新")
    up.setToolTip("从 GitHub 最新 Release 下载并替换本机程序，完成后自动重启")
    up.clicked.connect(lambda: run_self_update(win))

    lab = QLabel(_label_text(win))
    lab.setStyleSheet(f"color:{LABEL_COLOR};font-size:8pt;")

    placed = False
    try:
        from PySide6.QtWidgets import QBoxLayout

        outer = lay.parent()
        if isinstance(outer, QBoxLayout):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            row.addWidget(lab)
            row.addSpacing(10)
            row.addWidget(btn)
            row.addWidget(up)
            row.addStretch(1)
            idx = outer.indexOf(lay)
            outer.insertLayout(idx if idx >= 0 else 0, row)
            win._yjy_ver_row = row
            placed = True
    except Exception:
        placed = False
    if not placed:                       # 退路：还是塞到原来那一行末尾
        for b in (btn, up):
            try:
                b.setStyleSheet(anchor.styleSheet())
            except Exception:
                pass
        lay.addWidget(btn)
        lay.addWidget(up)
        lay.addWidget(lab)

    win._yjy_ver_label = lab
    win._yjy_ver_btn = btn
    win._yjy_up_btn = up
    return btn, lab


def install(win) -> None:
    if getattr(win, "_yjy_installed", False):
        return
    win._yjy_installed = True
    try:
        win.setWindowTitle(win.windowTitle() + "   ·   v" + APP_VERSION)
    except Exception:
        pass
    _patch_store(win)
    _add_toolbar_items(win)
    try:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(8000, lambda: _startup_check(win))
    except Exception:
        pass


def _compare(win):
    """返回 (远端 manifest, 提示文字列表)"""
    m, err = fetch_manifest()
    tips = []
    if not m:
        return None, [f"云端 version.json 取不到（{err[:80]}）"]
    try:
        local = win.store.data
        local_d = data_date(local)
    except Exception:
        local_d = ""
    if ver_tuple(m.get("app_version")) > ver_tuple(APP_VERSION):
        tips.append(f"云端有新版本 v{m.get('app_version')}（构建 {m.get('build_time')}），本机 v{APP_VERSION}，可直接点「一键更新」")
    elif ver_tuple(m.get("app_version")) < ver_tuple(APP_VERSION):
        tips.append(f"本机版本更新（v{APP_VERSION} > 云端 v{m.get('app_version')}），记得把云端补上")
    else:
        tips.append(f"程序版本一致：v{APP_VERSION}")
    if (m.get("data_updated") or "") > (local_d or ""):
        tips.append(f"云端数据更新到 {m.get('data_updated')}，本机只到 {local_d or '—'}")
    elif (m.get("data_updated") or "") == (local_d or ""):
        tips.append(f"数据日期一致：{local_d or '—'}")
    else:
        tips.append(f"本机数据更新（{local_d} > 云端 {m.get('data_updated') or '—'}），记得把云端补上")
    tips.append(f"云端由 {m.get('writer')} 于 {m.get('written_at')} 写入")
    if m.get("_source"):
        tips.append(f"来源：{m['_source']}")
    return m, tips


def show_check_dialog(win):
    from PySide6.QtWidgets import QMessageBox

    box = QMessageBox(win)
    box.setWindowTitle("检查更新")
    m, tips = _compare(win)
    body = "\n".join("· " + t for t in tips)
    if m:
        body += (f"\n\n本机：v{APP_VERSION}（{BUILD_TIME}）\n"
                 f"云端：v{m.get('app_version')}（{m.get('build_time')}）")
    box.setText(body)
    box.setIcon(QMessageBox.Information)
    newer = bool(m) and ver_tuple(m.get("app_version")) > ver_tuple(APP_VERSION)
    up_btn = box.addButton("一键更新", QMessageBox.ActionRole) if newer else None
    open_btn = box.addButton("打开下载页", QMessageBox.ActionRole)
    box.addButton("关闭", QMessageBox.RejectRole)
    box.exec()
    if up_btn is not None and box.clickedButton() is up_btn:
        run_self_update(win)
        return
    if box.clickedButton() is open_btn:
        try:
            from PySide6.QtGui import QDesktopServices
            from PySide6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl(PAGE_URL))
        except Exception:
            pass


def _startup_check(win) -> None:
    """启动后静默校对一次，有差异就把按钮/标签标成橙色，不弹窗"""
    try:
        m, tips = _compare(win)
        if not m:
            return
        bad = any(k in t for t in tips for k in ("新版本", "云端数据更新"))
        if not bad:
            return
        if getattr(win, "_yjy_ver_label", None) is not None:
            first = tips[0]
            win._yjy_ver_label.setText(f"v{APP_VERSION} ｜ {first}")
            win._yjy_ver_label.setStyleSheet(f"color:{WARN_COLOR};font-size:8pt;font-weight:600;")
        if getattr(win, "_yjy_ver_btn", None) is not None:
            win._yjy_ver_btn.setText("检查更新 ●")
            win._yjy_ver_btn.setToolTip("\n".join(tips))
    except Exception:
        pass


# ---------------------------------------------------------------- 命令行自检
def _cli(argv):
    data_file = argv[2] if len(argv) > 2 else ""
    data = {}
    if data_file and os.path.exists(data_file):
        with open(data_file, "r", encoding="utf-8") as f:
            data = json.load(f)
    print(f"本机：v{APP_VERSION}（{BUILD_TIME}） 数据 {data_date(data) or '—'} 主机 {host_name()}")
    m, err = fetch_manifest(force=True)
    if not m:
        print("云端：取不到 version.json ->", err)
        return 1
    print(f"云端：v{m.get('app_version')}（{m.get('build_time')}） 数据 {m.get('data_updated')} "
          f"写入方 {m.get('writer')} 时间 {m.get('written_at')}")
    same_ver = ver_tuple(m.get("app_version")) == ver_tuple(APP_VERSION)
    same_data = (m.get("data_updated") or "") == (data_date(data) or "")
    print("版本一致" if same_ver else "版本不一致", "|", "数据一致" if same_data else "数据不一致")
    try:
        url, size, name, tag = latest_exe_asset()
        print(f"最新 Release：{tag} 资产 {name or '（无 exe）'} {size} B")
    except Exception as e:
        print("最新 Release：读取失败", e)
    return 0


if __name__ == "__main__":
    import sys as _sys
    raise SystemExit(_cli(_sys.argv))
