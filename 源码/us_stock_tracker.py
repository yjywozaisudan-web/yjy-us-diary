# -*- coding: utf-8 -*-
"""
YJY美股日记 — PySide6 桌面版
数据：同目录 美股跟踪数据.json
行情：Yahoo Finance 公共接口（无需 key）
"""
import os
import sys
import json
import math
import time
import shutil
import datetime
import traceback
import bisect
import re
import weakref

try:
    from zoneinfo import ZoneInfo
    _ET_TZ = ZoneInfo("America/New_York")
except Exception:  # 老系统没装 tzdata 时退回固定偏移
    _ET_TZ = None
from collections import defaultdict

import requests
import matplotlib
matplotlib.use("QtAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas

from PySide6.QtCore import Qt, QTimer, QThread, Signal, QDate
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QTableWidget, QTableWidgetItem, QHeaderView, QTabWidget,
    QCheckBox, QSpinBox, QDialog, QComboBox, QLineEdit, QDoubleSpinBox, QDateEdit,
    QFormLayout, QMessageBox, QFileDialog, QSizePolicy, QAbstractItemView, QSplitter,
    QScrollArea, QFrame, QInputDialog,
)
import yjy_update
try:
    import watchlist
except Exception:                       # 老版本目录里没有这个模块也不影响主程序
    watchlist = None

APP_NAME = "YJY美股日记"
DATA_FILE = "美股跟踪数据.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
UP_COLOR = "#2ea44f"
DOWN_COLOR = "#e05252"
TYPES = ["买入", "卖出", "除权除息"]
HEADERS = ["名称/代码", "现价", "涨跌", "盘前涨跌", "市值", "占比", "持仓", "摊薄/成本",
           "浮动盈亏", "累计盈亏", "30日", "90日", "1年", "2年", "操作"]
SORTABLE = {0: "name", 1: "price", 2: "chg", 3: "pre_chg", 4: "value", 5: "weight", 6: "shares",
            7: "cost", 8: "fl", 9: "cum", 10: "r30", 11: "r90", 12: "r365", 13: "r730"}

# 持仓板块分组：同一大类的代码归到一组，组头按「大类名 + 只数 + 市值 + 占比 + 浮动」显示
# 想调整归类，直接改这里；没收录的代码会落到「其他」
SECTOR_MAP = {
    "指数ETF": ["VOO", "QQQM", "QQQ", "DRAM", "SPY", "IVV"],
    "债券与商品ETF": ["SGOV", "SLV", "GLD", "TLT"],
    "半导体芯片": ["NVDA", "AVGO", "TSM", "ASML", "MU", "INTC", "MRVL", "AMD", "SMH", "QCOM"],
    "加密货币与稳定币": ["COIN", "CRCL", "MSTR", "MARA"],
    "软件与云服务": ["MSFT", "ORCL", "PLTR", "CRM", "NOW", "ADBE"],
    "互联网平台": ["GOOG", "GOOGL", "META"],
    "电商与流媒体": ["AMZN", "PDD", "NFLX", "SHOP", "BABA"],
    "消费电子与通信": ["AAPL", "NOK", "SONY"],
    "新能源车": ["TSLA", "RIVN", "LCID", "NIO"],
    "券商与支付": ["HOOD", "PYPL", "IBKR", "SQ"],
    "航天国防与工业": ["RKLB", "ONDS", "LMT", "RTX"],
    "医疗健康": ["ISRG", "HIMS", "LLY", "UNH"],
    "房地产REIT": ["O", "SPG", "PLD"],
}
SECTOR_ORDER = list(SECTOR_MAP.keys()) + ["其他"]
_CODE_SECTOR = {c: s for s, codes in SECTOR_MAP.items() for c in codes}


def sector_of(code):
    """按代码归大类，未收录的算「其他」"""
    return _CODE_SECTOR.get((code or "").upper(), "其他")


def pct_over_days(closes, price, days):
    """现价相对 N 个自然日前那根日线收盘的涨跌幅（%），数据不足返回 None"""
    if not closes or not price:
        return None
    keys = sorted(k for k in closes if closes.get(k))
    if len(keys) < 2:
        return None
    try:
        ref = datetime.date.fromisoformat(keys[-1])
    except Exception:
        return None
    cutoff = (ref - datetime.timedelta(days=days)).isoformat()
    older = [k for k in keys if k <= cutoff]
    if not older:
        return None
    try:
        base = float(closes[older[-1]] or 0)
    except Exception:
        return None
    if base <= 0:
        return None
    return (float(price) - base) / base * 100

matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
matplotlib.rcParams["axes.unicode_minus"] = False


# ---------------------------------------------------------------- 配色主题（可切换）
# 四套皮肤共用一套 QSS 模板，只换色板；图表底色、涨跌色、组头色一起跟着换。
# 历史代码里写死的旧色值由 _translate_ss() 统一映射到当前主题，换肤时整体重刷。
THEMES = {
    "护眼": {
        "bg": "#EDF1E9", "card": "#FBFCF8", "alt": "#F4F7F0", "border": "#D7DFCE",
        "text": "#2F3B31", "sub": "#6E7B6B", "sub2": "#8A968A", "text2": "#40503F",
        "accent": "#4A7C59", "accentd": "#3F6B4C", "soft": "#E3EDE1",
        "buy": "#2E7D4F", "sell": "#B4514A",
        "head_bg": "#E6EDDF", "head_tx": "#55645A", "grid": "#E7ECE1",
        "input": "#FFFFFF", "btnb": "#CBD6C6", "hover": "#F1F6EC", "press": "#E1EBD9",
        "dis_bg": "#F2F5EF", "dis_bd": "#DDE4D8", "dis_fg": "#A9B3A6",
        "sel_tx": "#22301F", "scroll": "#C4D2BC", "scroll_h": "#AEC0A4",
        "tab_hover": "#E8EFE1", "note": "#4B5B4A", "blue": "#3B6FD4",
        "up": "#2EA44F", "down": "#E05252",
        "axes_bg": "#FCFDFA", "axis_lab": "#5A685C", "axis_tx": "#41503F", "axis_grid": "#E3E9DD",
    },
    "夜间": {
        "bg": "#151A17", "card": "#1E2521", "alt": "#232B26", "border": "#33403A",
        "text": "#DCE5DD", "sub": "#93A79A", "sub2": "#7E9084", "text2": "#C6D3C7",
        "accent": "#63B37E", "accentd": "#4F9C69", "soft": "#2A3A2F",
        "buy": "#3AAE6B", "sell": "#D96A61",
        "head_bg": "#26302A", "head_tx": "#A9BCAD", "grid": "#2C3A31",
        "input": "#232B26", "btnb": "#3A4A41", "hover": "#2A352E", "press": "#33443A",
        "dis_bg": "#1B211D", "dis_bd": "#2C3830", "dis_fg": "#5E7064",
        "sel_tx": "#EAF2EB", "scroll": "#3A4A41", "scroll_h": "#4B6152",
        "tab_hover": "#27332B", "note": "#A9C0AE", "blue": "#6BA6F0",
        "up": "#45C97A", "down": "#F0736A",
        "axes_bg": "#1B221E", "axis_lab": "#A7BBAC", "axis_tx": "#C9D6CA", "axis_grid": "#2E3B33",
    },
    "热烈": {
        "bg": "#F7E7D5", "card": "#FFF8F0", "alt": "#FAEDDD", "border": "#E2C6AB",
        "text": "#4A2E22", "sub": "#8F6A55", "sub2": "#A98570", "text2": "#6B4433",
        "accent": "#C0562F", "accentd": "#A6461F", "soft": "#F6DDC6",
        "buy": "#2E7D4F", "sell": "#C0453C",
        "head_bg": "#F1D8C0", "head_tx": "#7E4F37", "grid": "#EFD9C4",
        "input": "#FFFFFF", "btnb": "#E3CBB4", "hover": "#FBEDE0", "press": "#F1DCC8",
        "dis_bg": "#FBF3EA", "dis_bd": "#EBDACB", "dis_fg": "#C2AC9B",
        "sel_tx": "#3A2018", "scroll": "#E2C8B0", "scroll_h": "#D2AF92",
        "tab_hover": "#F6E4D2", "note": "#7A4B34", "blue": "#2F6FB5",
        "up": "#2E8B57", "down": "#C0453C",
        "axes_bg": "#FFFBF5", "axis_lab": "#9A7460", "axis_tx": "#5A3A29", "axis_grid": "#F0DECD",
    },
    "素雅": {
        "bg": "#EEF2F6", "card": "#FBFCFD", "alt": "#F3F6FA", "border": "#D5DEE8",
        "text": "#24303C", "sub": "#6B7C8D", "sub2": "#8A99A8", "text2": "#3B4A59",
        "accent": "#3F6E9E", "accentd": "#345C86", "soft": "#E1EAF4",
        "buy": "#2E7D5B", "sell": "#B4514A",
        "head_bg": "#E4EBF3", "head_tx": "#56697C", "grid": "#E6EDF4",
        "input": "#FFFFFF", "btnb": "#C7D3E0", "hover": "#F0F5FB", "press": "#E2EBF5",
        "dis_bg": "#F3F6F9", "dis_bd": "#DEE5ED", "dis_fg": "#A6B2BF",
        "sel_tx": "#1E2A36", "scroll": "#C6D3E2", "scroll_h": "#ADBED2",
        "tab_hover": "#E9F0F8", "note": "#4B5F73", "blue": "#3B6FD4",
        "up": "#2E8B57", "down": "#C4514A",
        "axes_bg": "#FCFDFE", "axis_lab": "#6E8092", "axis_tx": "#31414F", "axis_grid": "#E6EDF4",
    },
}
THEME_NAMES = list(THEMES.keys())
THEME_NAME = "护眼"
THEME = dict(THEMES[THEME_NAME])

_QSS_TMPL = """
QMainWindow, QDialog { background: @BG@; }
QWidget { color: @TEXT@; }
QLabel { background: transparent; }
QToolTip { background: @CARD@; color: @TEXT@; border: 1px solid @BORDER@; padding: 4px; }

QTabWidget::pane { border: 1px solid @BORDER@; background: @CARD@; border-radius: 8px; top: -1px; }
QTabBar::tab { background: @ALT@; color: @SUB@; padding: 7px 18px; margin-right: 3px;
    border: 1px solid @BORDER@; border-bottom: 0;
    border-top-left-radius: 8px; border-top-right-radius: 8px; }
QTabBar::tab:selected { background: @CARD@; color: @TEXT@; font-weight: 600; }
QTabBar::tab:hover:!selected { background: @TAB_HOVER@; }

QTableWidget, QTableView { background: @CARD@; alternate-background-color: @ALT@;
    border: 1px solid @BORDER@; border-radius: 8px; gridline-color: @GRID@;
    selection-background-color: @SOFT@; selection-color: @SEL_TX@; }
QHeaderView::section { background: @HEAD_BG@; color: @HEAD_TX@; border: 0;
    border-right: 1px solid @BORDER@; border-bottom: 1px solid @BORDER@;
    padding: 6px 4px; font-weight: 600; }
QTableCornerButton::section { background: @HEAD_BG@; border: 0; }

QPushButton { background: @CARD@; border: 1px solid @BTNB@; border-radius: 7px;
    padding: 6px 14px; color: @TEXT@; }
QPushButton:hover { background: @HOVER@; border-color: @ACCENT@; }
QPushButton:pressed { background: @PRESS@; }
QPushButton:checked { background: @ACCENT@; border-color: @ACCENT@; color: #FFFFFF; font-weight: 600; }
QPushButton:disabled { color: @DIS_FG@; border-color: @DIS_BD@; background: @DIS_BG@; }

QPushButton[role="primary"] { background: @ACCENT@; border-color: @ACCENT@; color: #FFFFFF; font-weight: 600; }
QPushButton[role="primary"]:hover { background: @ACCENTD@; border-color: @ACCENTD@; }
QPushButton[role="buy"] { background: @BUY@; border-color: @BUY@; color: #FFFFFF; font-weight: 600; }
QPushButton[role="buy"]:hover { background: @ACCENTD@; }
QPushButton[role="sell"] { background: @SELL@; border-color: @SELL@; color: #FFFFFF; font-weight: 600; }
QPushButton[role="sell"]:hover { background: @SELL@; }
QPushButton[role="accent"] { background: @ACCENTD@; border: 1px solid @ACCENTD@; color: #FFFFFF; font-weight: 600; }
QPushButton[role="accent"]:hover { background: @ACCENT@; border-color: @ACCENTD@; }
QPushButton[role="ghost"] { background: transparent; border: 1px solid @BTNB@; color: @TEXT2@; }
QPushButton[role="ghost"]:hover { background: @SOFT@; border-color: @ACCENT@; }
QPushButton[role="mini"] { padding: 1px 8px; border-radius: 5px; font-size: 8pt; }
QPushButton[role="danger"] { background: transparent; border: 1px solid @SELL@; color: @SELL@;
    padding: 1px 7px; border-radius: 5px; }
QPushButton[role="danger"]:hover { background: @SOFT@; }

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateEdit { background: @INPUT@;
    border: 1px solid @BTNB@; border-radius: 6px; padding: 3px 6px; min-height: 20px;
    color: @TEXT@; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QDateEdit:focus {
    border: 1px solid @ACCENT@; }
QComboBox::drop-down { border: 0; width: 18px; }
QComboBox QAbstractItemView { background: @CARD@; border: 1px solid @BORDER@;
    selection-background-color: @SOFT@; selection-color: @TEXT@; color: @TEXT@; }

QCheckBox { spacing: 6px; }
QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid @BTNB@;
    border-radius: 4px; background: @INPUT@; }
QCheckBox::indicator:checked { background: @ACCENT@; border-color: @ACCENT@; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: @SCROLL@; border-radius: 5px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: @SCROLL_H@; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: @SCROLL@; border-radius: 5px; min-width: 24px; }
QScrollBar::handle:horizontal:hover { background: @SCROLL_H@; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QSplitter::handle { background: @BORDER@; }
QFrame[frameShape="4"], QFrame[frameShape="5"] { color: @BORDER@; }
QScrollArea { border: 0; background: transparent; }
QMenu { background: @CARD@; border: 1px solid @BORDER@; color: @TEXT@; }
QMenu::item:selected { background: @SOFT@; }
"""

# 旧代码里写死的护眼色值 -> 主题键；换肤时旧样式串按当前主题重新翻译
_LEGACY_COLORS = {
    "#6e7b6b": "sub", "#8a968a": "sub2", "#40503f": "text2", "#2f3b31": "text",
    "#4a7c59": "accent", "#f1f5ea": "soft", "#fbfcf8": "card", "#d7dfce": "border",
    "#e3ede1": "soft", "#ffffff": "input", "#cbd6c6": "btnb", "#e6eddf": "head_bg",
    "#55645a": "head_tx", "#4b5b4a": "note", "#3b6fd4": "blue", "#2ea44f": "up",
    "#e05252": "down", "#fcfdfa": "axes_bg", "#5a685c": "axis_lab", "#41503f": "axis_tx",
    "#e3e9dd": "axis_grid", "#f2f5ef": "dis_bg", "#a9b3a6": "dis_fg", "#dde4d8": "dis_bd",
    "#b9c7b2": "btnb", "#c4d2bc": "scroll", "#aec0a4": "scroll_h", "#e2e8da": "border",
    "#e7ece1": "grid", "#e8efe1": "tab_hover", "#9c4640": "sell", "#276b43": "accentd",
    "#a9bc9f": "accent", "#bfcdb8": "btnb", "#e3c6c2": "sell", "#f8eae8": "soft",
}
_LEGACY_RE = re.compile("|".join(re.escape(k) for k in sorted(_LEGACY_COLORS)), re.I)
_ORIG_SS = weakref.WeakKeyDictionary()
_ORIG_SET_STYLE = QWidget.setStyleSheet


def _translate_ss(s):
    if not s:
        return s
    return _LEGACY_RE.sub(lambda m: THEME[_LEGACY_COLORS[m.group(0).lower()]], s)


def _patched_setStyleSheet(self, s):
    try:
        _ORIG_SS[self] = s or ""
    except Exception:
        pass
    _ORIG_SET_STYLE(self, _translate_ss(s))


QWidget.setStyleSheet = _patched_setStyleSheet


def theme_qss():
    s = _QSS_TMPL
    for k, v in THEME.items():
        s = s.replace("@" + k.upper() + "@", v)
    return s


def set_role(w, role):
    """给按钮打角色标记，QSS 按 role 上色"""
    w.setProperty("role", role)
    return w


def _apply_chart_theme():
    matplotlib.rcParams.update({
        "figure.facecolor": THEME["card"],
        "savefig.facecolor": THEME["card"],
        "axes.facecolor": THEME["axes_bg"],
        "axes.edgecolor": THEME["border"],
        "axes.labelcolor": THEME["axis_lab"],
        "text.color": THEME["axis_tx"],
        "xtick.color": THEME["sub"],
        "ytick.color": THEME["sub"],
        "grid.color": THEME["axis_grid"],
    })


def apply_theme(app, name=None):
    """切换/初始化皮肤：QSS + 图表底色 + 全局部件旧色重译"""
    global THEME_NAME, UP_COLOR, DOWN_COLOR
    if name in THEMES:
        THEME_NAME = name
    THEME.clear()
    THEME.update(THEMES[THEME_NAME])
    UP_COLOR = THEME["up"]
    DOWN_COLOR = THEME["down"]
    try:
        app.setStyle("Fusion")
        app.setStyleSheet(theme_qss())
    except Exception:
        pass
    _apply_chart_theme()


def reapply_widget_styles():
    """把已经设置过的内联样式按当前主题重刷一遍"""
    for w, s in list(_ORIG_SS.items()):
        try:
            _ORIG_SET_STYLE(w, _translate_ss(s))
        except Exception:
            pass


# ---------------------------------------------------------------- 基础工具
def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def data_path():
    return os.path.join(app_dir(), DATA_FILE)


def today_str():
    return datetime.date.today().strftime("%Y-%m-%d")


def session_date_str():
    """美股当天交易日对应的日期（按美东时间算，避免本地时区把夜盘算到第二天）"""
    return (datetime.datetime.utcnow() - datetime.timedelta(hours=5)).strftime("%Y-%m-%d")


def mmdd(d):
    """把 YYYY-MM-DD 缩成 MM-DD，拿不到就原样返回"""
    d = str(d or "")
    return d[5:] if len(d) >= 10 and d[4] == "-" else d


def fmt_money(v, nd=2):
    if v is None:
        v = 0.0
    return f"{v:,.{nd}f}"


def fmt_signed(v, nd=2):
    return f"{v:+,.{nd}f}"


def pnl_color(v, eps=0.005):
    """涨绿跌红，接近 0 走中性灰"""
    if v is None or abs(v) < eps:
        return "#666"
    return UP_COLOR if v > 0 else DOWN_COLOR


def fmt_pct(v, nd=2):
    return f"{v:+.{nd}f}%"


def default_data():
    return {
        "principal_override": 0.0,
        "cash_calibration": {"date": today_str(), "cash": 0.0},
        "transactions": [],
        "transfers": [],
        "daily_closes": {},
        "daily_hl": {},
        "closes_updated": {},
        "daily_log": {},
        "daily_notes": {},
        "intraday": {},
        "settings": {"auto_refresh": True, "refresh_sec": 60, "hidden_codes": [], "theme": "护眼"},
    }


class Store:
    def __init__(self, path):
        self.path = path
        self.data = self._load()

    def _load(self):
        if not os.path.exists(self.path):
            return default_data()
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            try:
                shutil.copy2(self.path, self.path + ".broken-" + datetime.datetime.now().strftime("%Y%m%d%H%M%S"))
            except Exception:
                pass
            return default_data()
        base = default_data()
        for k, v in base.items():
            d.setdefault(k, v)
        d.setdefault("settings", {})
        d["settings"].setdefault("auto_refresh", True)
        d["settings"].setdefault("refresh_sec", 60)
        d["settings"].setdefault("hidden_codes", [])
        d["settings"].setdefault("theme", "护眼")
        if d["settings"].get("theme") not in THEMES:
            d["settings"]["theme"] = "护眼"
        return d

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, self.path)

    # --- 便捷 ---
    @property
    def txs(self):
        return self.data["transactions"]

    @property
    def transfers(self):
        return self.data["transfers"]

    def next_tx_id(self):
        return max([t.get("id", 0) for t in self.txs] + [0]) + 1

    def next_tr_id(self):
        return max([t.get("id", 0) for t in self.transfers] + [0]) + 1


# ---------------------------------------------------------------- 计算
def compute_positions(txs):
    """返回 {code: {name, shares, avg_cost, diluted_cost, buy, sell, div}}"""
    st = {}
    for t in sorted(txs, key=lambda x: (x.get("date", ""), x.get("id", 0))):
        code = (t.get("code") or "").upper()
        if not code:
            continue
        s = st.setdefault(code, {"name": t.get("name") or code, "shares": 0.0, "avg_cost": 0.0,
                                 "buy": 0.0, "sell": 0.0, "fee": 0.0, "div": 0.0})
        typ = t.get("type")
        qty = float(t.get("qty") or 0)
        amt = float(t.get("amount") or 0)
        fee = float(t.get("fee") or 0)
        if typ == "买入":
            s["buy"] += amt
            s["fee"] += fee
            if qty > 0:
                s["avg_cost"] = (s["avg_cost"] * s["shares"] + amt) / (s["shares"] + qty)
                s["shares"] += qty
        elif typ == "卖出":
            s["sell"] += amt
            s["fee"] += fee
            s["shares"] -= qty
        else:
            s["div"] += amt
    for s in st.values():
        if abs(s["shares"]) < 1e-9:
            s["shares"] = 0.0
        s["diluted_cost"] = ((s["buy"] - s["sell"] + s["fee"]) / s["shares"]) if s["shares"] else 0.0
    return st


def positions_on(txs, date):
    """某一天收盘时的持股数 {code: shares}（把当天及以前的交易按顺序回放）"""
    out = {}
    for t in sorted(txs, key=lambda x: (x.get("date", ""), x.get("id", 0))):
        if (t.get("date") or "") > date:
            break
        code = (t.get("code") or "").upper()
        if not code:
            continue
        qty = float(t.get("qty") or 0)
        typ = t.get("type")
        if typ == "买入":
            out[code] = out.get(code, 0.0) + qty
        elif typ == "卖出":
            out[code] = out.get(code, 0.0) - qty
    return {c: s for c, s in out.items() if s > 1e-9}


def stock_ledger(txs, code):
    """单只股票逐笔台账：返回 (逐笔列表, 已锁定收益, 分红合计)"""
    code = (code or "").upper()
    rows = []
    shares = 0.0
    avg = 0.0
    realized = 0.0
    div = 0.0
    picked = [x for x in txs if (x.get("code") or "").upper() == code]
    for t in sorted(picked, key=lambda x: (x.get("date", ""), x.get("id", 0))):
        typ = t.get("type")
        qty = float(t.get("qty") or 0)
        amt = float(t.get("amount") or 0)
        price = float(t.get("price") or 0)
        lock = 0.0
        if typ == "买入":
            unit = (amt / qty) if qty else price
            if qty > 0:
                avg = (avg * shares + amt) / (shares + qty)
                shares += qty
            price = unit or price
        elif typ == "卖出":
            sp = price or ((amt / qty) if qty else 0)
            lock = (sp - avg) * qty
            realized += lock
            shares -= qty
            price = sp
        else:
            div += amt
            realized += amt
            lock = amt
            price = 0.0
        rows.append({"date": t.get("date", ""), "type": typ, "price": price, "qty": qty,
                     "amount": amt, "lock": lock, "shares_after": shares, "avg_after": avg,
                     "note": t.get("note") or ""})
    return rows, realized, div


def _flow_list(data):
    """现金流入流出：交易与转账，返回 [(date, amount)]，金额已带符号"""
    out = []
    for t in data["transactions"]:
        amt = float(t.get("amount") or 0)
        if t.get("type") == "买入":
            out.append((t["date"], -amt))
        elif t.get("type") == "卖出":
            out.append((t["date"], amt))
        elif t.get("type") == "除权除息":
            out.append((t["date"], amt))
    for r in data["transfers"]:
        amt = float(r.get("amount") or 0)
        out.append((r["date"], amt if r.get("direction") == "转入" else -amt))
    out.sort(key=lambda x: x[0])
    return out


def cash_on(data, date=None):
    cal = data.get("cash_calibration") or {}
    anchor_date = cal.get("date") or today_str()
    anchor_cash = float(cal.get("cash") or 0)
    date = date or today_str()
    flows = _flow_list(data)
    delta = sum(a for d, a in flows if anchor_date < d <= date)
    if date < anchor_date:
        delta = -sum(a for d, a in flows if date < d <= anchor_date)
    return anchor_cash + delta


def principal_on(data, date=None):
    total = float(data.get("principal_override") or 0)
    date = date or today_str()
    if not date:
        return total
    later = 0.0
    for r in data["transfers"]:
        if r["date"] > date:
            amt = float(r.get("amount") or 0)
            later += amt if r.get("direction") == "转入" else -amt
    return total - later


def shares_on(txs_by_code, code, date):
    s = 0.0
    for t in txs_by_code.get(code, []):
        if t["date"] > date:
            break
        if t.get("type") == "买入":
            s += float(t.get("qty") or 0)
        elif t.get("type") == "卖出":
            s -= float(t.get("qty") or 0)
    return s


def us_eastern_now():
    """美东当前时间（自动处理夏令时；zoneinfo 不可用时按 UTC-5 兜底）"""
    if _ET_TZ is not None:
        return datetime.datetime.now(datetime.timezone.utc).astimezone(_ET_TZ)
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(hours=5)


def us_market_open_now():
    """美东时间 9:30-16:00（粗略，不含节假日）"""
    et = us_eastern_now()
    if et.weekday() >= 5:
        return False
    minutes = et.hour * 60 + et.minute
    return 9 * 60 + 30 <= minutes <= 16 * 60


def us_extended_open_now():
    """美东 4:00-20:30：盘前 4:00-9:30、常规 9:30-16:00、盘后 16:00-20:00，
    再往后多留半小时给收盘价落地（粗略，不含节假日）"""
    et = us_eastern_now()
    if et.weekday() >= 5:
        return False
    minutes = et.hour * 60 + et.minute
    return 4 * 60 <= minutes <= 20 * 60 + 30


# ---------------------------------------------------------------- 手机页面发布
GH_DEFAULT_REPO = "yjywozaisudan-web/yjy-us-diary"
GH_DEFAULT_BRANCH = "main"
GH_DEFAULT_URL = "https://yjywozaisudan-web.github.io/yjy-us-diary/"


def _dpapi(data: bytes, protect: bool) -> bytes:
    """Windows DPAPI 加/解密（只在本机、本账户可解），失败时抛异常"""
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out))
    if not ok:
        raise OSError("DPAPI 调用失败")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def seal_secret(text: str) -> str:
    import base64
    raw = text.encode("utf-8")
    try:
        return "dpapi:" + base64.b64encode(_dpapi(raw, True)).decode("ascii")
    except Exception:
        return "b64:" + base64.b64encode(raw).decode("ascii")


def unseal_secret(stored: str) -> str:
    import base64
    if not stored:
        return ""
    if stored.startswith("dpapi:"):
        return _dpapi(base64.b64decode(stored[6:]), False).decode("utf-8")
    if stored.startswith("b64:"):
        return base64.b64decode(stored[4:]).decode("utf-8")
    return ""


# ---------------------------------------------------------------- 行情
class PriceService:
    def __init__(self, store):
        self.store = store
        self.session = requests.Session()
        self.session.headers.update(UA)
        self._cache = {}

    def _chart(self, code, rng="5y", interval="1d", timeout=15):
        key = (code, rng, interval)
        url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{code}"
               f"?range={rng}&interval={interval}")
        r = self.session.get(url, timeout=timeout)
        r.raise_for_status()
        return r.json()["chart"]["result"][0]

    def _batch_tencent(self, codes, timeout=8):
        """腾讯行情，一次请求可查多只，返回 {code: (现价, 昨收)}"""
        out = {}
        for i in range(0, len(codes), 20):
            chunk = codes[i:i + 20]
            try:
                r = self.session.get("https://qt.gtimg.cn/q=" + ",".join("us" + c for c in chunk),
                                     timeout=timeout)
                txt = r.content.decode("gbk", "ignore")
            except Exception:
                continue
            for part in txt.split(";"):
                if "=" not in part:
                    continue
                body = part.split("=", 1)[1].strip().strip('"')
                f = body.split("~")
                if len(f) < 5:
                    continue
                code = f[2].split(".")[0].strip().upper()
                try:
                    price = float(f[3])
                    prev = float(f[4])
                except Exception:
                    continue
                if price > 0:
                    out[code] = (price, prev if prev > 0 else price)
        return out

    def _batch_sina(self, codes, timeout=8):
        """新浪行情（GBK），一次请求可查多只"""
        out = {}
        hdr = {"Referer": "https://finance.sina.com.cn"}
        for i in range(0, len(codes), 20):
            chunk = codes[i:i + 20]
            try:
                r = self.session.get("https://hq.sinajs.cn/list=" + ",".join("gb_" + c.lower() for c in chunk),
                                     headers=hdr, timeout=timeout)
                txt = r.content.decode("gbk", "ignore")
            except Exception:
                continue
            for part in txt.split(";"):
                if "=" not in part:
                    continue
                head, body = part.split("=", 1)
                code = head.split("_")[-1].strip().upper()
                f = body.strip().strip('"').split(",")
                if len(f) < 5:
                    continue
                try:
                    price = float(f[1])
                    chg = float(f[4])
                except Exception:
                    continue
                if price > 0:
                    out[code] = (price, price - chg if chg == chg else price)
        return out

    def fetch_quotes(self, codes):
        """批量取现价：腾讯 → 新浪 → 雅虎兜底，返回 {code: (现价, 昨收)}"""
        codes = [c for c in dict.fromkeys(codes) if c]
        if not codes:
            return {}
        out = self._batch_tencent(codes)
        miss = [c for c in codes if c not in out]
        if miss:
            out.update(self._batch_sina(miss))
            miss = [c for c in miss if c not in out]
        for code in miss:            # 极少见：仍缺的退回雅虎逐只
            price, prev = self.fetch_quote(code)
            if price:
                out[code] = (price, prev)
        return out

    def fetch_quote(self, code):
        """返回 (现价, 昨收)"""
        close_map = self.store.data["daily_closes"].get(code) or {}
        today = today_str()
        prev = None
        for d in sorted(close_map):
            if d < today:
                prev = close_map[d]
        try:
            res = self._chart(code, rng="1d", interval="1d", timeout=12)
            meta = res.get("meta") or {}
            price = meta.get("regularMarketPrice")
            if price is None:
                closes = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
                closes = [c for c in closes if c is not None]
                price = closes[-1] if closes else None
            if prev is None:
                prev = meta.get("chartPreviousClose") or meta.get("previousClose") or price
            if price is None:
                raise ValueError("无价格")
            return float(price), float(prev or price)
        except Exception:
            if prev is None and close_map:
                prev = close_map[sorted(close_map)[-1]]
            if prev is None:
                return None, None
            return float(prev), float(prev)

    def fetch_prepost(self, codes, timeout=20):
        """盘前/盘后价格：Yahoo spark 批量（一次多只，含 04:00-20:00 分段数据）。
        返回 {code: {"pre","reg","post","prev","day","phase"}}，取不到的代码不返回"""
        out = {}
        codes = [c for c in dict.fromkeys(codes) if c]
        for i in range(0, len(codes), 20):
            chunk = codes[i:i + 20]
            url = ("https://query1.finance.yahoo.com/v7/finance/spark?symbols="
                   + ",".join(chunk) + "&range=2d&interval=5m&includePrePost=true")
            try:
                r = self.session.get(url, timeout=timeout)
                r.raise_for_status()
                js = r.json()
            except Exception:
                continue
            for e in (js.get("spark", {}).get("result") or []):
                sym = (e.get("symbol") or "").upper().strip()
                resp = (e.get("response") or [{}])[0]
                info = self._split_prepost(resp)
                if sym and info:
                    out[sym] = info
        return out

    @staticmethod
    def _split_prepost(resp):
        """把 5 分钟线按美东时段切成 盘前/常规/盘后，取各段最后价"""
        meta = resp.get("meta") or {}
        ts = resp.get("timestamp") or []
        cl = ((resp.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
        off = int(meta.get("gmtoffset") or -18000)
        tz = datetime.timezone(datetime.timedelta(seconds=off))
        pts = []
        for i, t in enumerate(ts):
            c = cl[i] if i < len(cl) else None
            if c is None:
                continue
            pts.append((datetime.datetime.fromtimestamp(int(t), tz), float(c)))
        if not pts:
            return None
        days = {}
        for d, c in pts:
            days.setdefault(d.strftime("%Y-%m-%d"), []).append((d.hour * 60 + d.minute, c))

        def last_in(bucket, a, b):
            v = [c for m, c in bucket if a <= m < b]
            return v[-1] if v else None

        # 关键：以「数据里最新的日期」为准（盘前时今天只有 04:00-09:30 的点，没有常规时段），
        # 否则会一直停留在前一天，盘前盈亏也就变成昨天的盘前数据。
        keys = sorted(days)
        day = keys[-1]
        bucket = days[day]
        pre = last_in(bucket, 240, 570)
        reg = last_in(bucket, 570, 960)
        post = last_in(bucket, 960, 1200)
        prev = None
        for d in reversed(keys):
            if d < day:
                prev = last_in(days[d], 570, 960)
                if prev is not None:
                    break
        if prev is None:
            prev = meta.get("previousClose") or meta.get("chartPreviousClose")
        prev = float(prev) if prev else None
        now_et = datetime.datetime.now(datetime.timezone.utc).astimezone(tz)
        mins = now_et.hour * 60 + now_et.minute
        if now_et.strftime("%Y-%m-%d") != day:
            phase = "closed"
        elif 240 <= mins < 570:
            phase = "pre"
        elif 570 <= mins < 960:
            phase = "reg"
        elif 960 <= mins < 1200:
            phase = "post"
        else:
            phase = "closed"
        # 盘前时段若今天还没有成交点，用 meta 里的最新价兜底，避免整栏空着
        if phase == "pre" and pre is None:
            pre = meta.get("regularMarketPrice") or prev
        # 盘前/常规还没走完时，不要把前一天的盘后价当今天用
        if phase == "pre" and reg is None:
            post = None
        return {"pre": pre, "reg": reg, "post": post, "prev": prev,
                "day": day, "phase": phase, "tzoff": off, "asof": now_et.strftime("%H:%M")}

    def ensure_daily_closes(self, code, force=False):
        closes_map = self.store.data["daily_closes"]
        hl_map = self.store.data.setdefault("daily_hl", {})
        updated = self.store.data["closes_updated"]
        have = closes_map.get(code) or {}
        have_hl = hl_map.get(code) or {}
        last = updated.get(code)
        today = today_str()
        if (have and have_hl and not force and last
                and (datetime.date.fromisoformat(last) >= datetime.date.today() - datetime.timedelta(days=1))):
            return have
        rng = "5y" if (force or not have or not have_hl) else "1mo"
        try:
            res = self._chart(code, rng=rng, interval="1d", timeout=20)
        except Exception:
            return have
        ts = res.get("timestamp") or []
        q = (res.get("indicators", {}).get("quote") or [{}])[0]
        cl = q.get("close") or []
        hi = q.get("high") or []
        lo = q.get("low") or []
        got, got_hl = {}, {}
        for i, t in enumerate(ts):
            c = cl[i] if i < len(cl) else None
            if c is None:
                continue
            d = datetime.datetime.utcfromtimestamp(int(t)).strftime("%Y-%m-%d")
            got[d] = round(float(c), 4)
            h = hi[i] if i < len(hi) else None
            l = lo[i] if i < len(lo) else None
            if h and l:
                got_hl[d] = [round(float(h), 2), round(float(l), 2)]
        if got:
            have.update(got)
            closes_map[code] = have
            if got_hl:
                have_hl.update(got_hl)
                hl_map[code] = have_hl
            updated[code] = max(got)
        return have


class Refresher(QThread):
    done = Signal(dict)
    prepost = Signal(dict)
    hist_done = Signal()

    def __init__(self, store, prices, codes):
        super().__init__()
        self.store = store
        self.prices = prices
        self.codes = codes

    def run(self):
        try:
            out = self.prices.fetch_quotes(self.codes)
        except Exception:
            out = {}
        self.done.emit(out)
        try:
            pp = self.prices.fetch_prepost(self.codes)
        except Exception:
            pp = {}
        if pp:
            self.prepost.emit(pp)


INDEX_SYMBOLS = [("^GSPC", "标普500"), ("^IXIC", "纳斯达克"), ("^DJI", "道琼斯")]


class IndexFetcher(QThread):
    """抓三大指数（标普500 / 纳斯达克 / 道琼斯），失败静默"""
    done = Signal(list)

    def __init__(self, prices):
        super().__init__()
        self.prices = prices

    def run(self):
        out = []
        for sym, name in INDEX_SYMBOLS:
            try:
                res = self.prices._chart(sym, rng="1d", interval="1d", timeout=10)
                meta = res.get("meta") or {}
                p = meta.get("regularMarketPrice")
                prev = meta.get("chartPreviousClose") or meta.get("previousClose")
                if p is None:
                    closes = [c for c in ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or [] if c]
                    p = closes[-1] if closes else None
                if p:
                    p = float(p)
                    prev = float(prev) if prev else p
                    out.append({"sym": sym, "n": name, "p": p,
                                "c": (p / prev - 1) * 100 if prev else 0.0})
            except Exception:
                pass
            time.sleep(0.15)
        self.done.emit(out)


class HistoryFetcher(QThread):
    hist_done = Signal()

    def __init__(self, store, prices, codes):
        super().__init__()
        self.store = store
        self.prices = prices
        self.codes = codes

    def run(self):
        for code in self.codes:
            try:
                self.prices.ensure_daily_closes(code)
            except Exception:
                pass
        try:
            self.prices.ensure_daily_closes("^GSPC")
        except Exception:
            pass
        self.hist_done.emit()


class WatchWorker(QThread):
    """拟加仓自选池：逐只抓 Yahoo 快照，抓到一只就发一只"""
    one = Signal(str, dict)
    progress = Signal(str)
    done = Signal()

    def __init__(self, codes):
        super().__init__()
        self.codes = list(codes)

    def run(self):
        if watchlist is None:
            self.done.emit()
            return
        svc = watchlist.WatchService()
        total = len(self.codes)
        failed = []
        for i, code in enumerate(self.codes, 1):
            self.progress.emit("正在抓取 %d/%d：%s" % (i, total, code))
            try:
                d = svc.fetch(code) or {}
            except Exception:
                d = {}
            if not d.get("price"):
                failed.append(code)
            self.one.emit(code, d)
        # 第一轮没抓到的，歇 3 秒换会话再来一轮
        if failed:
            time.sleep(3)
            svc = watchlist.WatchService()
            for j, code in enumerate(failed, 1):
                self.progress.emit("补抓 %d/%d：%s" % (j, len(failed), code))
                try:
                    d = svc.fetch(code) or {}
                except Exception:
                    d = {}
                if d.get("price"):
                    self.one.emit(code, d)
                time.sleep(0.4)
        self.done.emit()


class EarningsWorker(QThread):
    """扫 Nasdaq 财报日历（按日期逐天查，只留自己持仓的代码）"""
    progress = Signal(str)
    done = Signal(dict)

    NASDAQ_HDR = {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Origin": "https://www.nasdaq.com",
        "Referer": "https://www.nasdaq.com/",
    }

    def __init__(self, codes, back=14, ahead=100):
        super().__init__()
        self.codes = {c.upper() for c in codes if c}
        self.back = back
        self.ahead = ahead

    def run(self):
        from concurrent.futures import ThreadPoolExecutor
        start = datetime.date.today() - datetime.timedelta(days=self.back)
        days = [(start + datetime.timedelta(days=i)).isoformat()
                for i in range(self.back + self.ahead)]
        out = {}

        def one(d):
            try:
                r = requests.get("https://api.nasdaq.com/api/calendar/earnings?date=" + d,
                                 headers=self.NASDAQ_HDR, timeout=15)
                if r.status_code != 200:
                    return d, []
                return d, (((r.json().get("data") or {}).get("rows")) or [])
            except Exception:
                return d, []

        n = 0
        try:
            with ThreadPoolExecutor(max_workers=12) as ex:
                for d, rows in ex.map(one, days):
                    n += 1
                    if n % 12 == 0:
                        self.progress.emit(f"财报日历抓取中 {n}/{len(days)} 天…")
                    for r in rows:
                        sym = (r.get("symbol") or "").upper().strip()
                        if sym not in self.codes:
                            continue
                        out.setdefault(sym, []).append({
                            "date": d,
                            "time": r.get("time") or "",
                            "fiscal": r.get("fiscalQuarterEnding") or "",
                            "eps": r.get("epsForecast") or "",
                            "name": r.get("name") or "",
                        })
        except Exception:
            traceback.print_exc()
        for v in out.values():
            v.sort(key=lambda x: x["date"])
        # 日历里没有「未来日期」的，用历史财报补一个「上次公布日」，避免大片空白
        today = datetime.date.today().isoformat()
        need = [c for c in self.codes
                if not any(x["date"] >= today for x in out.get(c, []))]
        lasts = {}

        def one_last(sym):
            try:
                r = requests.get("https://api.nasdaq.com/api/company/%s/earnings-surprise" % sym,
                                 headers=self.NASDAQ_HDR, timeout=15)
                if r.status_code != 200:
                    return sym, ""
                rows = ((((r.json().get("data") or {}).get("earningsSurpriseTable") or {})
                         .get("rows")) or [])
                for row in rows:
                    s = (row.get("dateReported") or "").strip()
                    if not s:
                        continue
                    return sym, datetime.datetime.strptime(s, "%m/%d/%Y").date().isoformat()
            except Exception:
                pass
            return sym, ""

        if need:
            self.progress.emit(f"补查上次财报日 {len(need)} 只…")
            try:
                with ThreadPoolExecutor(max_workers=8) as ex:
                    for sym, d in ex.map(one_last, need):
                        if d:
                            lasts[sym] = d
            except Exception:
                traceback.print_exc()
        self.done.emit({
            "fetched": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "from": days[0], "to": days[-1], "by_symbol": out, "last_reported": lasts,
        })


# ---------------------------------------------------------------- 弹窗
class TxDialog(QDialog):
    def __init__(self, parent, tx=None, preset_code="", preset_type="买入"):
        super().__init__(parent)
        self.setMinimumWidth(400)
        self.store = parent.store
        self.tx = tx
        self.setWindowTitle("修改交易" if tx else "添加交易")
        self.setMinimumWidth(360)
        form = QFormLayout(self)

        self.cb_type = QComboBox()
        self.cb_type.addItems(TYPES)
        self.ed_code = QLineEdit()
        self.ed_name = QLineEdit()
        self.ed_date = QDateEdit()
        self.ed_date.setCalendarPopup(True)
        self.ed_date.setDisplayFormat("yyyy-MM-dd")
        self.sp_price = QDoubleSpinBox()
        self.sp_price.setDecimals(4)
        self.sp_price.setMaximum(10_000_000)
        self.sp_qty = QDoubleSpinBox()
        self.sp_qty.setDecimals(4)
        self.sp_qty.setMaximum(10_000_000)
        self.sp_amount = QDoubleSpinBox()
        self.sp_amount.setDecimals(2)
        self.sp_amount.setMaximum(100_000_000)
        self.sp_fee = QDoubleSpinBox()
        self.sp_fee.setDecimals(2)
        self.sp_fee.setMaximum(100_000)
        self.ed_note = QLineEdit()

        self.lbl_price = QLabel("成交价")
        self.lbl_qty = QLabel("数量")
        self.lbl_amount = QLabel("金额")
        form.addRow("类型", self.cb_type)
        form.addRow("代码", self.ed_code)
        form.addRow("名称", self.ed_name)
        form.addRow("日期", self.ed_date)
        form.addRow(self.lbl_price, self.sp_price)
        form.addRow(self.lbl_qty, self.sp_qty)
        form.addRow(self.lbl_amount, self.sp_amount)
        form.addRow("佣金", self.sp_fee)
        form.addRow("备注", self.ed_note)

        row = QHBoxLayout()
        ok = QPushButton("确定")
        cancel = QPushButton("取消")
        set_role(ok, "primary")
        set_role(cancel, "ghost")
        ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(ok)
        row.addWidget(cancel)
        form.addRow(row)

        if tx:
            self.cb_type.setCurrentText(tx.get("type", "买入"))
            self.ed_code.setText(tx.get("code", ""))
            self.ed_name.setText(tx.get("name", ""))
            d = QDate.fromString(tx.get("date", today_str()), "yyyy-MM-dd")
            self.ed_date.setDate(d if d.isValid() else QDate.currentDate())
            self.sp_price.setValue(float(tx.get("price") or 0))
            self.sp_qty.setValue(float(tx.get("qty") or 0))
            self.sp_amount.setValue(float(tx.get("amount") or 0))
            self.sp_fee.setValue(float(tx.get("fee") or 0))
            self.ed_note.setText(tx.get("note", ""))
        else:
            self.cb_type.setCurrentText(preset_type)
            self.ed_code.setText(preset_code)
            self.ed_date.setDate(QDate.currentDate())
            if preset_code:
                nm = self._name_of(preset_code)
                self.ed_name.setText(nm)

        self.sp_price.valueChanged.connect(self._sync_amount)
        self.sp_qty.valueChanged.connect(self._sync_amount)
        self.cb_type.currentTextChanged.connect(self._toggle_fields)
        self._toggle_fields(self.cb_type.currentText())

    def _name_of(self, code):
        pos = compute_positions(self.store.txs).get(code.upper())
        if pos:
            return pos["name"]
        for t in self.store.txs:
            if (t.get("code") or "").upper() == code.upper():
                return t.get("name", "")
        return ""

    def _sync_amount(self):
        if self.cb_type.currentText() == "除权除息":
            return
        amt = round(self.sp_price.value() * self.sp_qty.value(), 2)
        if amt:
            self.sp_amount.blockSignals(True)
            self.sp_amount.setValue(amt)
            self.sp_amount.blockSignals(False)

    def _toggle_fields(self, typ):
        div = typ == "除权除息"
        self.sp_price.setEnabled(not div)
        self.sp_qty.setEnabled(not div)
        self.lbl_price.setText("每股分红" if div else "成交价")
        self.lbl_qty.setText("—" if div else "数量")
        self.lbl_amount.setText("分红金额" if div else "金额")
        if div:
            self.sp_price.setValue(0)
            self.sp_qty.setValue(0)

    def _ok(self):
        code = self.ed_code.text().strip().upper()
        if not code:
            QMessageBox.warning(self, APP_NAME, "请填写代码")
            return
        typ = self.cb_type.currentText()
        rec = {
            "type": typ, "code": code,
            "name": self.ed_name.text().strip() or code,
            "date": self.ed_date.date().toString("yyyy-MM-dd"),
            "price": 0.0 if typ == "除权除息" else round(self.sp_price.value(), 4),
            "qty": 0.0 if typ == "除权除息" else round(self.sp_qty.value(), 4),
            "amount": round(self.sp_amount.value(), 2),
            "fee": round(self.sp_fee.value(), 2),
            "note": self.ed_note.text().strip(),
        }
        if typ != "除权除息" and not rec["amount"]:
            QMessageBox.warning(self, APP_NAME, "金额不能为 0")
            return
        if self.tx:
            self.tx.update(rec)
        else:
            rec["id"] = self.store.next_tx_id()
            self.store.txs.append(rec)
        self.store.save()
        self.accept()


class TransferDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setMinimumWidth(400)
        self.store = parent.store
        self.setWindowTitle("银证转账")
        self.setMinimumWidth(320)
        form = QFormLayout(self)
        self.cb_dir = QComboBox()
        self.cb_dir.addItems(["转入", "转出"])
        self.ed_date = QDateEdit()
        self.ed_date.setCalendarPopup(True)
        self.ed_date.setDisplayFormat("yyyy-MM-dd")
        self.ed_date.setDate(QDate.currentDate())
        self.sp_amount = QDoubleSpinBox()
        self.sp_amount.setDecimals(2)
        self.sp_amount.setMaximum(100_000_000)
        self.ed_note = QLineEdit()
        form.addRow("转账方式", self.cb_dir)
        form.addRow("市场", QLabel("美股（$）"))
        form.addRow("日期", self.ed_date)
        form.addRow("金额", self.sp_amount)
        form.addRow("备注", self.ed_note)
        row = QHBoxLayout()
        ok = QPushButton("确定")
        cancel = QPushButton("取消")
        set_role(ok, "primary")
        set_role(cancel, "ghost")
        ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(ok)
        row.addWidget(cancel)
        form.addRow(row)

    def _ok(self):
        amt = round(self.sp_amount.value(), 2)
        if amt <= 0:
            QMessageBox.warning(self, APP_NAME, "金额需大于 0")
            return
        self.store.transfers.append({
            "id": self.store.next_tr_id(),
            "date": self.ed_date.date().toString("yyyy-MM-dd"),
            "direction": self.cb_dir.currentText(),
            "amount": amt,
            "note": self.ed_note.text().strip(),
        })
        self.store.save()
        self.accept()


class CalibDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setMinimumWidth(400)
        self.store = parent.store
        self.setWindowTitle("本金 / 现金校准")
        self.setMinimumWidth(340)
        form = QFormLayout(self)
        cal = self.store.data.get("cash_calibration") or {}
        self.ed_date = QDateEdit()
        self.ed_date.setCalendarPopup(True)
        self.ed_date.setDisplayFormat("yyyy-MM-dd")
        d = QDate.fromString(cal.get("date") or today_str(), "yyyy-MM-dd")
        self.ed_date.setDate(d if d.isValid() else QDate.currentDate())
        self.sp_cash = QDoubleSpinBox()
        self.sp_cash.setDecimals(2)
        self.sp_cash.setMaximum(100_000_000)
        self.sp_cash.setValue(float(cal.get("cash") or 0))
        self.sp_principal = QDoubleSpinBox()
        self.sp_principal.setDecimals(2)
        self.sp_principal.setMaximum(100_000_000)
        self.sp_principal.setValue(float(self.store.data.get("principal_override") or 0))
        form.addRow("对账日期", self.ed_date)
        form.addRow("当日现金", self.sp_cash)
        form.addRow("本金", self.sp_principal)
        row = QHBoxLayout()
        ok = QPushButton("确定")
        cancel = QPushButton("取消")
        set_role(ok, "primary")
        set_role(cancel, "ghost")
        ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(ok)
        row.addWidget(cancel)
        form.addRow(row)

    def _ok(self):
        self.store.data["cash_calibration"] = {
            "date": self.ed_date.date().toString("yyyy-MM-dd"),
            "cash": round(self.sp_cash.value(), 2),
        }
        self.store.data["principal_override"] = round(self.sp_principal.value(), 2)
        self.store.save()
        self.accept()


# ---------------------------------------------------------------- 主窗口
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1440, 980)
        self.store = Store(data_path())
        self.prices = PriceService(self.store)
        self.quotes = {}
        self.prepost = dict((self.store.data.get("prepost") or {}).get("items") or {})
        self._refreshing = False
        self._expanded_code = None
        self._catchup_day = None
        self._sort_col = None
        self._sort_desc = True
        self._pnl_days = 91
        self._pnl_log = None
        self._pnl_key = None
        self._worker = None
        self._hist_worker = None

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # 汇总区
        top = QGridLayout()
        left = QVBoxLayout()
        self.lbl_mv_title = QLabel("总市值(美元)")
        self.lbl_mv_title.setStyleSheet("color:#6E7B6B;font-size:8pt;")
        self.lbl_mv = QLabel("0.00")
        f = QFont()
        f.setPointSize(26)
        f.setBold(True)
        self.lbl_mv.setFont(f)
        left.addWidget(self.lbl_mv_title)
        left.addWidget(self.lbl_mv)
        top.addLayout(left, 0, 0)

        self.lbl_today = QLabel("0.00")
        self.lbl_pre = QLabel("—")
        self.lbl_post = QLabel("—")
        self.lbl_float = QLabel("0.00")
        self.lbl_cum = QLabel("0.00")
        self.lbl_total = QLabel("0.00")
        self.lbl_cash = QLabel("0.00")
        self.lbl_principal = QLabel("0.00")
        self.lbl_pos_pct = QLabel("0.00%")
        self.lbl_cash_pct = QLabel("0.00%")
        for lab in (self.lbl_pre, self.lbl_post):
            lab.setStyleSheet("color:#8A968A;font-weight:600;")
        self.lbl_pre.setToolTip("盘前盈亏：美东 04:00-09:30 各家盘前价相对上一交易日收盘的合计盈亏\n"
                                "（换算迪拜时间约 13:00-18:30）")
        self.lbl_post.setToolTip("盘后盈亏：美东 16:00-20:00 各家盘后价相对当日收盘的合计盈亏\n"
                                 "（换算迪拜时间约次日 01:00-05:00）")
        self._head_titles = {}
        pairs = [("今日盈亏", self.lbl_today), ("盘前盈亏", self.lbl_pre), ("盘后盈亏", self.lbl_post),
                 ("浮动盈亏", self.lbl_float), ("现金", self.lbl_cash),
                 ("累计盈亏", self.lbl_cum), ("总资产", self.lbl_total), ("本金", self.lbl_principal),
                 ("仓位占比", self.lbl_pos_pct), ("现金占比", self.lbl_cash_pct)]
        for i, (title, lab) in enumerate(pairs):
            box = QVBoxLayout()
            box.setContentsMargins(0, 0, 0, 0)
            t = QLabel(title)
            t.setStyleSheet("color:#6E7B6B;font-size:8pt;")
            t.setAlignment(Qt.AlignRight)
            self._head_titles[title] = t
            lab.setAlignment(Qt.AlignRight)
            lab.setMinimumWidth(100)
            lab.setStyleSheet("color:#2F3B31;font-weight:600;")
            if lab in (self.lbl_pos_pct, self.lbl_cash_pct):
                lab.setStyleSheet("color:#4A7C59;font-weight:700;font-size:13px;")
            box.addWidget(t)
            box.addWidget(lab)
            top.addLayout(box, i // 5, 1 + i % 5)
            top.setColumnMinimumWidth(1 + i % 5, 104)
        top.setColumnStretch(0, 3)
        top.setHorizontalSpacing(18)
        root.addLayout(top)

        # 指数条：标普500 / 纳斯达克 / 道琼斯
        self.idx_labels = []
        idxrow = QHBoxLayout()
        idxrow.setSpacing(20)
        idxrow.setContentsMargins(2, 0, 2, 0)
        for _sym, _name in INDEX_SYMBOLS:
            lab = QLabel(f"{_name}  —")
            lab.setStyleSheet("color:#6E7B6B;font-weight:600;font-size:9pt;")
            idxrow.addWidget(lab)
            self.idx_labels.append(lab)
        idxrow.addStretch(1)
        root.addLayout(idxrow)

        # 工具栏
        bar = QHBoxLayout()
        self.btn_refresh = QPushButton("刷新行情")
        self.btn_buy = QPushButton("买入")
        self.btn_sell = QPushButton("卖出")
        self.btn_div = QPushButton("除权除息")
        self.btn_transfer = QPushButton("银证转账")
        self.btn_export = QPushButton("数据导出")
        self.btn_mobile = QPushButton("导出手机版")
        self.btn_publish = QPushButton("一键同步手机")
        self.btn_publish.setToolTip("导出手机版并直接覆盖线上页面，手机重开 APP 就是最新数据\n"
                                    "第一次点会让你粘一次 GitHub 令牌，之后本机加密记住")
        self.btn_calib = QPushButton("本金/现金校准")
        set_role(self.btn_refresh, "primary")
        set_role(self.btn_publish, "accent")
        for b in (self.btn_buy,):
            set_role(b, "buy")
        for b in (self.btn_sell,):
            set_role(b, "sell")
        for b in (self.btn_div, self.btn_transfer, self.btn_export, self.btn_mobile, self.btn_calib):
            set_role(b, "ghost")
        self.chk_auto = QCheckBox("盘中自动刷新")
        self.chk_auto.setChecked(bool(self.store.data["settings"].get("auto_refresh", True)))
        self.chk_autopub = QCheckBox("收盘后自动同步手机")
        self.chk_autopub.setChecked(bool(self.store.data["settings"].get("auto_publish", True)))
        self.chk_autopub.setToolTip("每天美东收盘后（16:10 之后）自动把手机版页面发布一次，\n"
                                    "手机上不用做任何操作。取消勾选就只在你点「一键同步手机」时发布。")
        self.chk_intrapub = QCheckBox("盘中每3分钟同步")
        self.chk_intrapub.setChecked(bool(self.store.data["settings"].get("auto_publish_intraday", True)))
        self.chk_intrapub.setToolTip("美股盘前/盘中/盘后（美东 4:00-20:30）每 3 分钟把最新行情发布到手机页面；\n"
                                     "手机打开或停留在页面上会自动刷新。不额外抓行情，只上传页面。")
        self.chk_group = QCheckBox("板块分组")
        self.chk_group.setChecked(bool(self.store.data["settings"].get("group_by_sector", True)))
        self.chk_group.setToolTip("按大类把同一类型的股票归到一组，组头显示该大类的只数、市值、占比、浮动盈亏\n"
                                  "关掉就是原来的平铺列表（列头排序照旧）")
        self.sp_sec = QSpinBox()
        self.sp_sec.setRange(10, 3600)
        self.sp_sec.setValue(int(self.store.data["settings"].get("refresh_sec", 60)))
        self.sp_sec.setSuffix(" 秒")
        self.cmb_theme = QComboBox()
        self.cmb_theme.addItems(THEME_NAMES)
        self.cmb_theme.setToolTip("界面配色，选中后立即换肤并记住：\n"
                                  "护眼＝豆绿米白（默认）；夜间＝深色低亮；"
                                  "热烈＝米黄暖橙；素雅＝浅蓝灰")
        self.cmb_theme.setFixedWidth(96)
        _saved = str(self.store.data["settings"].get("theme", "护眼"))
        self.cmb_theme.setCurrentText(_saved if _saved in THEMES else "护眼")
        self.cmb_theme.currentTextChanged.connect(self._change_theme)
        self.lbl_status = QLabel("")
        self.lbl_status.setStyleSheet("color:#6E7B6B;")
        for w in (self.btn_refresh, self.btn_buy, self.btn_sell, self.btn_div,
                  self.btn_transfer, self.btn_export, self.btn_mobile, self.btn_publish, self.btn_calib):
            bar.addWidget(w)
        bar.addWidget(self.chk_auto)
        bar.addWidget(self.chk_autopub)
        bar.addWidget(self.chk_intrapub)
        bar.addWidget(self.chk_group)
        bar.addWidget(self.sp_sec)
        bar.addWidget(QLabel("风格"))
        bar.addWidget(self.cmb_theme)
        bar.addWidget(self.lbl_status, 1)
        root.addLayout(bar)

        # 页签
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self.tbl_pos = QTableWidget(0, len(HEADERS))
        self.tbl_pos.setHorizontalHeaderLabels(HEADERS)
        self._setup_table(self.tbl_pos, wide_col=0)
        self.tbl_pos.horizontalHeader().sectionClicked.connect(self._on_header_click)
        self.tbl_pos.horizontalHeader().setSectionsClickable(True)
        self._apply_pos_widths()
        self.tabs.addTab(self.tbl_pos, "持仓")

        self.tbl_tx = QTableWidget(0, 8)
        self.tbl_tx.setHorizontalHeaderLabels(
            ["日期", "名称/代码", "类型", "成交价", "数量", "金额", "备注", "操作"])
        self._setup_table(self.tbl_tx, wide_col=1)
        self.tabs.addTab(self.tbl_tx, "交易记录")

        self.tbl_tr = QTableWidget(0, 5)
        self.tbl_tr.setHorizontalHeaderLabels(["日期", "操作", "金额", "备注", "删除"])
        self._setup_table(self.tbl_tr, wide_col=None)
        self._apply_other_widths()

        tr_box = QWidget()
        trv = QVBoxLayout(tr_box)
        trv.setContentsMargins(0, 0, 0, 0)
        trv.setSpacing(6)
        self.fig_tr = Figure(figsize=(9, 2.3), tight_layout=True)
        self.canvas_tr = FigureCanvas(self.fig_tr)
        self.canvas_tr.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.canvas_tr.setFixedHeight(220)
        self.canvas_tr.setToolTip("出入金累计曲线：绿点上三角＝转入，红点下三角＝转出；"
                                  "曲线＝累计净入金（本金）")
        trv.addWidget(self.canvas_tr)
        trv.addWidget(self.tbl_tr, 1)
        self.tabs.addTab(tr_box, "转账记录")

        chart_box = QWidget()
        cv = QVBoxLayout(chart_box)
        row = QHBoxLayout()
        self.range_buttons = {}
        for name, days in [("1月", 30), ("3月", 91), ("6月", 182), ("1年", 365), ("全部", 100000)]:
            b = QPushButton(name)
            b.setCheckable(True)
            b.clicked.connect(lambda _, d=days, n=name: self._draw_charts(d, n))
            self.range_buttons[name] = b
            row.addWidget(b)
        self.range_buttons["6月"].setChecked(True)
        row.addStretch(1)
        b_hist = QPushButton("更新历史行情")
        set_role(b_hist, "ghost")
        b_hist.clicked.connect(lambda: self._start_history(force=True))
        row.addWidget(b_hist)
        cv.addLayout(row)

        self.fig_yield = Figure(figsize=(9, 3.2), tight_layout=True)
        self.canvas_yield = FigureCanvas(self.fig_yield)
        self.canvas_yield.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.canvas_yield.setFixedHeight(250)

        self.fig_amount = Figure(figsize=(9, 2.6), tight_layout=True)
        self.canvas_amount = FigureCanvas(self.fig_amount)
        self.canvas_amount.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.canvas_amount.setMinimumHeight(240)

        self.fig_comp = Figure(figsize=(9, 2.4), tight_layout=True)
        self.canvas_comp = FigureCanvas(self.fig_comp)
        self.canvas_comp.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.canvas_comp.setFixedHeight(200)

        self.fig_pie = Figure(figsize=(4.2, 3.4), tight_layout=True)
        self.canvas_pie = FigureCanvas(self.fig_pie)
        self.canvas_pie.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.canvas_pie.setFixedHeight(240)

        # 左栏：两张曲线；右栏：饼图 + 占比表；下方通栏：持仓构成 + 个股累计收益汇总
        left_col = QWidget()
        lv = QVBoxLayout(left_col)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(8)
        lv.addWidget(self.canvas_yield)
        lv.addWidget(self.canvas_amount, 1)

        right_col = QWidget()
        rv = QVBoxLayout(right_col)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(8)
        rv.addWidget(self.canvas_pie)

        self.tbl_pie = QTableWidget(0, 5)
        self.tbl_pie.setHorizontalHeaderLabels(["名称/代码", "市值(USD)", "占比", "累计盈亏(USD)", ""])
        self._setup_table(self.tbl_pie, wide_col=0)
        for col, wd in ((0, 200), (1, 110), (2, 72), (3, 110)):
            self.tbl_pie.setColumnWidth(col, wd)
        self.tbl_pie.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.tbl_pie.setMinimumHeight(330)
        rv.addWidget(self.tbl_pie, 1)

        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        grid.addWidget(left_col, 0, 0)
        grid.addWidget(right_col, 0, 1)
        grid.addWidget(self.canvas_comp, 1, 0, 1, 2)

        self.tbl_stock_pl = QTableWidget(0, 9)
        self.tbl_stock_pl.setHorizontalHeaderLabels(
            ["名称/代码", "持仓", "摊薄成本", "现价", "市值(USD)", "浮动盈亏", "已锁定收益", "累计盈亏", ""])
        self._setup_table(self.tbl_stock_pl, wide_col=0)
        for col, wd in ((0, 300), (1, 96), (2, 100), (3, 96), (4, 122), (5, 116), (6, 118), (7, 122)):
            self.tbl_stock_pl.setColumnWidth(col, wd)
        self.tbl_stock_pl.horizontalHeader().setSectionResizeMode(8, QHeaderView.Stretch)

        self.lbl_stock_pl_sum = QLabel("个股累计收益汇总（浮动 + 已锁定，按金额降序；含已清仓的已实现收益）")
        self.lbl_stock_pl_sum.setStyleSheet("color:#40503F;font-weight:600;padding-top:6px;")
        grid.addWidget(self.lbl_stock_pl_sum, 2, 0, 1, 2)
        grid.addWidget(self.tbl_stock_pl, 3, 0, 1, 2)

        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)

        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setWidget(body)
        self.yield_scroll = sc
        cv.addWidget(sc, 1)
        self.tabs.addTab(chart_box, "收益分析")

        # 每日盈亏日记
        pnl_box = QWidget()
        ov = QVBoxLayout(pnl_box)
        ov.setContentsMargins(0, 0, 0, 0)
        pnl_inner = QWidget()
        pv = QVBoxLayout(pnl_inner)
        pv.setContentsMargins(6, 6, 6, 6)
        prow = QHBoxLayout()
        self.pnl_buttons = {}
        for name, days in [("1月", 30), ("3月", 91), ("6月", 182), ("1年", 365), ("全部", 100000)]:
            b = QPushButton(name)
            b.setCheckable(True)
            b.clicked.connect(lambda _, d=days, n=name: self._draw_daily(d, n))
            self.pnl_buttons[name] = b
            prow.addWidget(b)
        self.pnl_buttons["3月"].setChecked(True)
        self.lbl_pnl_sum = QLabel("")
        self.lbl_pnl_sum.setStyleSheet("color:#6E7B6B;font-weight:600;")
        self.lbl_pnl_sum.setWordWrap(True)
        self.lbl_pnl_sum.setMinimumWidth(120)
        self.lbl_pnl_sum.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        prow.addStretch(1)
        pv.addLayout(prow)
        pv.addWidget(self.lbl_pnl_sum)

        self.tbl_pnl = QTableWidget(0, 12)
        self.tbl_pnl.setHorizontalHeaderLabels(
            ["日期", "当日盈亏(USD)", "备注（涨跌归因）", "当日最高(USD)", "当日最低(USD)", "占总资产%",
             "总资产(USD)", "已实现盈亏(累计)", "浮动盈亏(当日)", "累计盈亏(USD)", "累计收益率%", ""])
        self.tbl_pnl.setToolTip(
            "当日最高/最低＝这一天盈亏的波动区间：最高是盘中摸到的最大浮盈，最低是最大浮亏。\n"
            "当日（含今天）用实时采样；历史日按各持仓当天最高/最低价合计推得，是区间上/下界。\n"
            "备注＝按当天各股价格变动×持股数自动归纳的涨跌主因；双击备注可补充新闻原因（如财报、突发事件）。")
        self._setup_table(self.tbl_pnl)
        for _c, _tip in ((3, "当日最大浮盈（收盘后按各股当日最高价估算，今天为实时采样）"),
                         (4, "当日最大浮亏（收盘后按各股当日最低价估算，今天为实时采样）"),
                         (2, "主因＝当天贡献最大的那只股票；次因＝第二大；逆势＝与账户方向相反的最大一只。\n"
                             "双击可补充新闻原因，手工备注会显示在最前面。")):
            _it = self.tbl_pnl.horizontalHeaderItem(_c)
            if _it is not None:
                _it.setToolTip(_tip)
        self.tbl_pnl.cellDoubleClicked.connect(self._edit_day_note)
        self.tbl_pnl.setMinimumHeight(40 + 15 * 26)   # 至少露出 15 天，窗口再矮也不压成一行
        pv.addWidget(self.tbl_pnl, 1)

        self.fig_pnl = Figure(figsize=(9, 2.6), tight_layout=True)
        self.canvas_pnl = FigureCanvas(self.fig_pnl)
        self.canvas_pnl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.canvas_pnl.setFixedHeight(240)
        pv.addWidget(self.canvas_pnl, 0)

        self.fig_pnl2 = Figure(figsize=(9, 2.2), tight_layout=True)
        self.canvas_pnl2 = FigureCanvas(self.fig_pnl2)
        self.canvas_pnl2.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.canvas_pnl2.setFixedHeight(200)
        pv.addWidget(self.canvas_pnl2, 0)
        pnl_sc = QScrollArea()
        pnl_sc.setWidgetResizable(True)
        pnl_sc.setFrameShape(QFrame.NoFrame)
        pnl_sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        pnl_sc.setWidget(pnl_inner)
        self.pnl_scroll = pnl_sc
        ov.addWidget(pnl_sc)
        self.pnl_box = pnl_box
        self.tabs.addTab(pnl_box, "每日盈亏")

        # 个股明细：已锁定收益 / 加仓详情 / 交易记录 / 分级点位
        stk_box = QWidget()
        svb = QVBoxLayout(stk_box)
        svb.setContentsMargins(6, 6, 6, 6)
        svb.setSpacing(6)
        self.lbl_stk_sum = QLabel("← 左侧点选个股：已锁定收益、加仓明细、交易记录、分级加仓/止盈点位")
        self.lbl_stk_sum.setStyleSheet("color:#6E7B6B;")
        svb.addWidget(self.lbl_stk_sum)

        hsplit = QSplitter(Qt.Horizontal)
        self.tbl_stk = QTableWidget(0, 6)
        self.tbl_stk.setHorizontalHeaderLabels(
            ["名称/代码", "持仓", "摊薄成本", "现价", "已锁定收益", "浮动盈亏"])
        self._setup_table(self.tbl_stk, wide_col=0)
        self.tbl_stk.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col, wd in ((1, 66), (2, 86), (3, 74), (4, 92), (5, 96)):
            self.tbl_stk.setColumnWidth(col, wd)
        self.tbl_stk.setMinimumWidth(520)
        self.tbl_stk.itemSelectionChanged.connect(self._on_stock_select)
        hsplit.addWidget(self.tbl_stk)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(6, 0, 0, 0)
        rv.setSpacing(4)
        self.lbl_stk_info = QLabel("")
        self.lbl_stk_info.setStyleSheet("color:#2F3B31;font-weight:600;")
        self.lbl_stk_info.setWordWrap(True)
        rv.addWidget(self.lbl_stk_info)

        vsplit = QSplitter(Qt.Vertical)
        self.tbl_plan = QTableWidget(0, 7)
        self.tbl_plan.setHorizontalHeaderLabels(
            ["类型", "档位", "触发价", "距现价", "股数", "金额 / 锁定收益", "说明"])
        self._setup_table(self.tbl_plan)
        self.tbl_plan.horizontalHeader().setSectionResizeMode(6, QHeaderView.Stretch)
        for col, wd in ((0, 64), (1, 62), (2, 92), (3, 84), (4, 68), (5, 136)):
            self.tbl_plan.setColumnWidth(col, wd)
        vsplit.addWidget(self.tbl_plan)

        self.tbl_add = QTableWidget(0, 6)
        self.tbl_add.setHorizontalHeaderLabels(
            ["日期", "成交价", "加仓股数", "成交金额", "加仓后持仓", "加仓后成本"])
        self._setup_table(self.tbl_add)
        for col, wd in ((0, 96), (1, 96), (2, 92), (3, 104), (4, 100)):
            self.tbl_add.setColumnWidth(col, wd)
        self.tbl_add.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        vsplit.addWidget(self.tbl_add)

        self.tbl_stk_tx = QTableWidget(0, 6)
        self.tbl_stk_tx.setHorizontalHeaderLabels(["日期", "类型", "成交价", "数量", "金额", "备注"])
        self._setup_table(self.tbl_stk_tx)
        for col, wd in ((0, 96), (1, 80), (2, 96), (3, 84), (4, 104)):
            self.tbl_stk_tx.setColumnWidth(col, wd)
        self.tbl_stk_tx.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        vsplit.addWidget(self.tbl_stk_tx)
        vsplit.setSizes([300, 170, 250])
        rv.addWidget(vsplit, 1)
        hsplit.addWidget(right)
        hsplit.setStretchFactor(0, 0)
        hsplit.setStretchFactor(1, 1)
        hsplit.setSizes([560, 850])
        svb.addWidget(hsplit, 1)
        self.tabs.addTab(stk_box, "个股明细")
        self._stock_code = None

        # 个股财报：持仓公司的财报日期（Nasdaq 财报日历）
        earn_box = QWidget()
        ev = QVBoxLayout(earn_box)
        ev.setContentsMargins(6, 6, 6, 6)
        ev.setSpacing(6)
        erow = QHBoxLayout()
        self.btn_earn = QPushButton("刷新财报日历")
        set_role(self.btn_earn, "ghost")
        self.btn_earn.clicked.connect(lambda: self._start_earnings(force=True))
        erow.addWidget(self.btn_earn)
        self.lbl_earn_sum = QLabel("财报日历：未加载（首次抓取约 20 秒）")
        self.lbl_earn_sum.setStyleSheet("color:#40503F;font-weight:600;")
        erow.addWidget(self.lbl_earn_sum)
        erow.addStretch(1)
        self.lbl_earn_src = QLabel("数据源：Nasdaq 财报日历 · 日期为美东日期")
        self.lbl_earn_src.setStyleSheet("color:#6E7B6B;font-size:8pt;")
        erow.addWidget(self.lbl_earn_src)
        ev.addLayout(erow)

        self.tbl_earn = QTableWidget(0, 9)
        self.tbl_earn.setHorizontalHeaderLabels(
            ["名称/代码", "持仓", "财报日期", "星期", "时段(美东)", "财报季度", "EPS 预期",
             "距今天数", "状态"])
        self._setup_table(self.tbl_earn, wide_col=0)
        hh = self.tbl_earn.horizontalHeader()
        for col, wd in ((0, 250), (1, 100), (2, 104), (3, 62), (4, 100), (5, 92), (6, 90), (7, 88)):
            self.tbl_earn.setColumnWidth(col, wd)
        hh.setSectionResizeMode(0, QHeaderView.Interactive)
        hh.setSectionResizeMode(8, QHeaderView.Stretch)
        self.tbl_earn.setToolTip(
            "财报日期取自 Nasdaq 财报日历（美东日期）。\n"
            "时段：盘前≈迪拜 13:00-18:30；盘后≈迪拜次日 01:00-05:00；公司未定则显示「未定」。\n"
            "EPS 预期为市场一致预期（Consensus EPS），仅作参考。\n"
            "ETF（VOO/QQQM/DRAM 等）不发财报，会显示「无财报数据」。")
        ev.addWidget(self.tbl_earn, 1)

        self.lbl_earn_note = QLabel(
            "说明：日期为美东日期，越接近越靠上；「距今天数」负数表示已经公布过（灰字）。"
            "财报日历只覆盖最近 14 天到未来 100 天，超出范围的下一季会在刷新后补上。")
        self.lbl_earn_note.setStyleSheet("color:#6E7B6B;font-size:8pt;")
        self.lbl_earn_note.setWordWrap(True)
        ev.addWidget(self.lbl_earn_note)
        self._earn_worker = None
        self.tabs.addTab(earn_box, "个股财报")

        # 拟加仓个股（自选池，只读行情）
        watch_box = QWidget()
        wv = QVBoxLayout(watch_box)
        wv.setContentsMargins(6, 6, 6, 6)
        wv.setSpacing(6)
        wrow = QHBoxLayout()
        self.btn_watch_refresh = QPushButton("刷新数据")
        self.btn_watch_add = QPushButton("添加代码")
        self.btn_watch_del = QPushButton("删除选中")
        for _b in (self.btn_watch_refresh, self.btn_watch_add, self.btn_watch_del):
            wrow.addWidget(_b)
        wrow.addSpacing(12)
        self.lbl_watch_sum = QLabel("点「刷新数据」拉取估值、股息与区间涨跌")
        self.lbl_watch_sum.setStyleSheet("color:#6E7B6B;")
        wrow.addWidget(self.lbl_watch_sum, 1)
        wv.addLayout(wrow)

        self.tbl_watch = QTableWidget(0, 19)
        self.tbl_watch.setHorizontalHeaderLabels([
            "代码", "名称", "昨收", "现价", "涨跌幅%", "持仓均价", "本月%", "3个月%", "1年%", "2年%",
            "市盈率TTM", "远期PE", "换手率%", "52周低", "52周高", "股息率%", "今开", "盘中高", "盘中低"])
        self._setup_table(self.tbl_watch)
        hw = self.tbl_watch.horizontalHeader()
        hw.setSectionResizeMode(0, QHeaderView.Fixed)
        hw.setSectionResizeMode(1, QHeaderView.Stretch)
        for _c, _wd in ((0, 78), (2, 80), (3, 84), (4, 76), (5, 82), (6, 76), (7, 78), (8, 76),
                        (9, 76), (10, 88), (11, 84), (12, 76), (13, 82), (14, 82), (15, 76),
                        (16, 80), (17, 80), (18, 80)):
            self.tbl_watch.setColumnWidth(_c, _wd)
        self.tbl_watch.setToolTip(
            "拟加仓：当前持仓自动并入（代码格浅绿底）＋自选池，只读行情、不会下单。\n"
            "本月＝本月至今；3个月≈91 天；1年≈365 天；2年≈730 天；换手率＝成交量÷流通股本。\n"
            "「持仓均价」＝按你的成交记录加权算出的成本价，只对持仓股显示。\n"
            "ETF 没有市盈率/换手率时显示「—」。数据来自 Yahoo Finance。")
        self.tbl_watch.cellDoubleClicked.connect(self._watch_edit_name)
        wv.addWidget(self.tbl_watch, 1)

        self.lbl_watch_note = QLabel(
            "当前持仓的个股会自动出现在本页（代码格浅绿底），自选池仍然只有你手动添加的代码。"
            "代码按雪球写法录入（BRK.B 自动换成 BRK-B 取数）。右侧列可左右拖动表头调整；"
            "「添加代码」「删除选中」只改自选池，改完自动存盘，双击名称可改中文备注。"
            "「持仓均价」按你的成交记录加权计算，只对持仓股显示；昨收在现价左边。\n"
            "ETF 不适用市盈率、换手率，写「ETF」或「—」；亏损股市盈率写「亏损」。")
        self.lbl_watch_note.setStyleSheet("color:#6E7B6B;font-size:8pt;")
        self.lbl_watch_note.setWordWrap(True)
        wv.addWidget(self.lbl_watch_note)
        self.watch_box = watch_box
        self._watch_worker = None
        self._watch_rows = {}
        self._watch_names = dict(self.store.data.get("watch_names") or {})
        self.tabs.addTab(watch_box, "拟加仓")
        self._watch_fill(self._watch_codes(), self.store.data.get("watch_snapshot") or {})
        self.btn_watch_refresh.clicked.connect(lambda: self._watch_refresh(force=True))
        self.btn_watch_add.clicked.connect(self._watch_add)
        self.btn_watch_del.clicked.connect(self._watch_del)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        # 信号
        self.btn_refresh.clicked.connect(lambda: self.refresh_quotes(manual=True))
        self.btn_buy.clicked.connect(lambda: self._open_tx_dialog(preset_type="买入"))
        self.btn_sell.clicked.connect(lambda: self._open_tx_dialog(preset_type="卖出"))
        self.btn_div.clicked.connect(lambda: self._open_tx_dialog(preset_type="除权除息"))
        self.btn_transfer.clicked.connect(self._open_transfer)
        self.btn_calib.clicked.connect(self._open_calib)
        self.btn_export.clicked.connect(self._export_csv)
        self.btn_mobile.clicked.connect(self._export_mobile)
        self.btn_publish.clicked.connect(lambda: self._publish_mobile())
        self.chk_auto.toggled.connect(self._save_settings)
        self.chk_autopub.toggled.connect(self._save_settings)
        self.chk_intrapub.toggled.connect(self._save_settings)
        self.chk_group.toggled.connect(self._save_settings)
        self.chk_group.toggled.connect(lambda _v: self.refresh_tables())
        self.sp_sec.valueChanged.connect(self._save_settings)
        self._init_theme()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._auto_tick)
        self.timer.start(15000)

        self.refresh_tables()
        QTimer.singleShot(600, lambda: self._draw_charts(182, "6月"))
        QTimer.singleShot(900, lambda: self._draw_daily(91, "3月"))
        QTimer.singleShot(2200, self._start_history)
        QTimer.singleShot(3200, self._start_earnings)
        self._render_indices((self.store.data.get("indices") or {}).get("items") or [])
        QTimer.singleShot(1500, self._start_indices)

    # ---- 表格样式
        yjy_update.install(self)   # 版本标识 / 检查更新 / 写入方标记

    def _cell(self, tbl, row, col, text, color=None, align_left=False, bold=False):
        it = QTableWidgetItem(str(text))
        it.setTextAlignment((Qt.AlignLeft if align_left else Qt.AlignRight) | Qt.AlignVCenter)
        if color:
            it.setForeground(QColor(color))
        if bold:
            f = it.font()
            f.setBold(True)
            it.setFont(f)
        tbl.setItem(row, col, it)
        return it

    def _setup_table(self, tbl, wide_col=None):
        tbl.verticalHeader().setVisible(False)
        tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        tbl.setAlternatingRowColors(False)
        tbl.setShowGrid(True)
        hh = tbl.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(QHeaderView.Interactive)
        if wide_col is not None:
            hh.setSectionResizeMode(wide_col, QHeaderView.Interactive)
            tbl.setColumnWidth(wide_col, 200)
        tbl.setSortingEnabled(False)
        tbl.setStyleSheet(
            "QTableWidget{border:1px solid #D7DFCE;border-radius:8px;}"
            "QPushButton{padding:1px 6px;}"
        )

    def _apply_pos_widths(self):
        hh = self.tbl_pos.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(14, QHeaderView.Fixed)
        for col, wd in ((1, 90), (2, 142), (3, 108), (4, 106), (5, 70), (6, 70),
                        (7, 142), (8, 158), (9, 158), (10, 76), (11, 76), (12, 76), (13, 76), (14, 166)):
            self.tbl_pos.setColumnWidth(col, wd)
        self.tbl_pos.setMinimumWidth(1440)

    def _apply_other_widths(self):
        hx = self.tbl_tx.horizontalHeader()
        for col, wd in ((0, 108), (1, 210), (3, 112), (4, 80), (5, 120), (7, 136)):
            self.tbl_tx.setColumnWidth(col, wd)
        hx.setSectionResizeMode(6, QHeaderView.Stretch)
        hx.setSectionResizeMode(1, QHeaderView.Interactive)
        self.tbl_tx.setColumnWidth(1, 210)
        ht = self.tbl_tr.horizontalHeader()
        ht.setSectionResizeMode(3, QHeaderView.Stretch)
        for col, wd in ((0, 120), (1, 90), (2, 140), (4, 80)):
            self.tbl_tr.setColumnWidth(col, wd)

    # ---- 排序
    def _header_texts(self):
        texts = []
        for i, h in enumerate(HEADERS):
            if self._sort_col == i:
                texts.append(f"{h} {'↓' if self._sort_desc else '↑'}")
            else:
                texts.append(h)
        return texts

    def _on_header_click(self, idx):
        if idx not in SORTABLE:
            return
        if self._sort_col != idx:
            self._sort_col, self._sort_desc = idx, True
        elif self._sort_desc:
            self._sort_desc = False
        else:
            self._sort_col = None
        self.refresh_tables()

    # ---- 设置
    def _init_theme(self):
        name = os.environ.get("YJY_THEME") or str(self.store.data["settings"].get("theme", "护眼"))
        if name not in THEMES:
            name = "护眼"
        apply_theme(QApplication.instance(), name)
        reapply_widget_styles()
        self.cmb_theme.blockSignals(True)
        self.cmb_theme.setCurrentText(name)
        self.cmb_theme.blockSignals(False)

    def _change_theme(self, name):
        if name not in THEMES:
            return
        apply_theme(QApplication.instance(), name)
        reapply_widget_styles()
        self.store.data["settings"]["theme"] = name
        self.store.save()
        try:
            self.refresh_tables()
            self._draw_charts(182, "6月")
            self._draw_daily(getattr(self, "_pnl_days", 91), None)
        except Exception:
            traceback.print_exc()
        self.lbl_status.setText("已切换风格：%s" % name)

    def _save_settings(self):
        self.store.data["settings"]["auto_refresh"] = self.chk_auto.isChecked()
        self.store.data["settings"]["group_by_sector"] = self.chk_group.isChecked()
        self.store.data["settings"]["refresh_sec"] = self.sp_sec.value()
        self.store.data["settings"]["auto_publish"] = self.chk_autopub.isChecked()
        self.store.data["settings"]["auto_publish_intraday"] = self.chk_intrapub.isChecked()
        self.store.save()

    # ---- 行情
    def refresh_quotes(self, manual=False):
        if self._refreshing:
            return
        codes = sorted(compute_positions(self.store.txs).keys())
        if not codes:
            return
        self._refreshing = True
        if manual:
            self.lbl_status.setText("行情刷新中...")
        self._worker = Refresher(self.store, self.prices, codes)
        self._worker.done.connect(self._on_quotes)
        self._worker.prepost.connect(self._on_prepost)
        self._worker.start()

    def refresh_wait(self, max_sec=20):
        """同步刷新行情（导出手机版前用，避免导出旧价/0 盈亏）"""
        import time as _t
        self.refresh_quotes(manual=True)
        t0 = _t.time()
        while self._refreshing and _t.time() - t0 < max_sec:
            QApplication.processEvents()
            _t.sleep(0.05)
        QApplication.processEvents()
        return bool(self.quotes)

    def _on_quotes(self, quotes):
        self.quotes.update(quotes)
        self._refreshing = False
        self.lbl_status.setText("行情更新：" + datetime.datetime.now().strftime("%H:%M:%S"))
        self.refresh_tables()
        # 正在看每日盈亏时，顺手把今日实时行和区间刷出来
        try:
            if getattr(self, "pnl_box", None) is not None and self.tabs.currentWidget() is self.pnl_box:
                self._draw_daily(getattr(self, "_pnl_days", 91), None)
        except Exception:
            traceback.print_exc()

    def _on_prepost(self, pp):
        """盘前/盘后价格回来：存内存 + 落盘快照（这样重开程序也有数）"""
        if not pp:
            return
        self.prepost.update(pp)
        self.store.data["prepost"] = {
            "fetched": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "items": self.prepost,
        }
        try:
            self.store.save()
        except Exception:
            traceback.print_exc()
        self.refresh_tables()

    def _track_intraday(self, total, float_pnl):
        """当日盈亏范围：记录今天总资产摸到的最高/最低点（每次刷新打一个采样点）"""
        d = session_date_str()
        it = self.store.data.get("intraday") or {}
        if it.get("date") != d:
            it = {"date": d, "hi": None, "lo": None, "hi_t": "", "lo_t": "", "samples": 0}
        hi, lo = it.get("hi"), it.get("lo")
        now = datetime.datetime.now().strftime("%H:%M")
        changed = False
        if hi is None or total > hi + 0.005:
            it["hi"], it["hi_t"] = round(total, 2), now
            changed = True
        if lo is None or total < lo - 0.005:
            it["lo"], it["lo_t"] = round(total, 2), now
            changed = True
        if it.get("hi") is None or it.get("lo") is None:
            it["hi"] = it.get("hi") or round(total, 2)
            it["lo"] = it.get("lo") or round(total, 2)
            changed = True
        it["samples"] = int(it.get("samples") or 0) + 1
        it["float"] = round(float_pnl or 0, 2)
        self.store.data["intraday"] = it
        if changed:
            try:
                self.store.save()
            except Exception:
                traceback.print_exc()

    def _start_indices(self):
        try:
            self._idx_worker = IndexFetcher(self.prices)
            self._idx_worker.done.connect(self._on_indices)
            self._idx_worker.start()
        except Exception:
            traceback.print_exc()

    def _on_indices(self, items):
        if not items:
            return
        self.store.data["indices"] = {
            "fetched": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "items": items,
        }
        self.store.data["idx"] = items  # 供手机端 data.json 直接读取
        try:
            self.store.save()
        except Exception:
            traceback.print_exc()
        self._render_indices(items)

    def _render_indices(self, items):
        m = {it.get("sym"): it for it in (items or [])}
        for lab, (sym, name) in zip(getattr(self, "idx_labels", []), INDEX_SYMBOLS):
            it = m.get(sym)
            if not it or not it.get("p"):
                lab.setText(f"{name}  —")
                continue
            c = it.get("c") or 0.0
            lab.setText(f"{name}  {it['p']:,.2f}  {c:+.2f}%")
            lab.setStyleSheet("color:%s;font-weight:600;font-size:9pt;"
                              % (UP_COLOR if c >= 0 else DOWN_COLOR))

    def _auto_tick(self):
        if not self.chk_auto.isChecked():
            return
        if us_extended_open_now() and not self._refreshing:
            last = getattr(self, "_last_auto", 0)
            if time.time() - last >= self.sp_sec.value():
                self._last_auto = time.time()
                self.refresh_quotes()
        self._after_close_catchup()
        if us_extended_open_now() and time.time() - getattr(self, "_last_idx", 0) >= 90:
            self._last_idx = time.time()
            self._start_indices()
        self._auto_publish_check()
        self._intraday_publish_check()

    def _after_close_catchup(self):
        """收盘后补抓当日日线：避免日记把当天记成 0 盈亏（每天美东 20:15 后只跑一次）"""
        et = us_eastern_now()
        if et.weekday() >= 5:
            return
        minutes = et.hour * 60 + et.minute
        if minutes < 20 * 60 + 15 or minutes > 23 * 60 + 50:
            return
        day = et.strftime("%Y-%m-%d")
        if getattr(self, "_catchup_day", None) == day:
            return
        self._catchup_day = day
        codes = sorted({(t.get("code") or "").upper() for t in self.store.txs} |
                       set(compute_positions(self.store.txs).keys()))
        cu = self.store.data.get("closes_updated") or {}
        stale = [c for c in codes if c and (cu.get(c) or "") < day]
        if not stale:
            return
        self.lbl_status.setText("收盘后补抓日线（%d 只）..." % len(stale))
        self._start_history(force=True)

    def _start_history(self, force=False):
        codes = sorted({(t.get("code") or "").upper() for t in self.store.txs} |
                       set(compute_positions(self.store.txs).keys()))
        codes = [c for c in codes if c]
        if force:
            for c in codes:
                self.store.data["closes_updated"].pop(c, None)
        need = [c for c in codes if force or c not in self.store.data["daily_closes"]
                or not self.store.data["closes_updated"].get(c)]
        if not need and not force:
            self._draw_charts(182, "6月")
            return
        self._hist_worker = HistoryFetcher(self.store, self.prices, codes)
        self._hist_worker.hist_done.connect(self._on_hist_done)
        self._hist_worker.start()

    def _on_hist_done(self):
        self.store.save()
        try:
            self._daily_log(100000)      # 日线补齐后重算日记，把 0 盈亏的行覆盖成真实值
            self.refresh_tables()
            if getattr(self, "pnl_box", None) is not None and self.tabs.currentWidget() is self.pnl_box:
                self._draw_daily(getattr(self, "_pnl_days", 91), None)
        except Exception:
            traceback.print_exc()
        self._draw_charts(182, "6月")

    # ---- 个股财报
    def _start_earnings(self, force=False):
        cache = self.store.data.get("earnings") or {}
        try:
            f = datetime.datetime.strptime(cache.get("fetched", ""), "%Y-%m-%d %H:%M")
            fresh = (datetime.datetime.now() - f).total_seconds() < 12 * 3600
        except Exception:
            fresh = False
        if not force and cache.get("by_symbol") is not None and (fresh or "--shot" in sys.argv):
            self._fill_earnings(cache)
            return
        if self._earn_worker is not None and self._earn_worker.isRunning():
            return
        codes = sorted({(t.get("code") or "").upper() for t in self.store.txs if t.get("code")})
        if not codes:
            self.lbl_earn_sum.setText("财报日历：还没有任何交易记录")
            return
        self.btn_earn.setEnabled(False)
        self.lbl_earn_sum.setText("财报日历抓取中…（约 20 秒，抓完自动落盘）")
        self._earn_worker = EarningsWorker(codes)
        self._earn_worker.progress.connect(self.lbl_earn_sum.setText)
        self._earn_worker.done.connect(self._on_earnings)
        self._earn_worker.start()

    def _on_earnings(self, res):
        self.store.data["earnings"] = res
        try:
            self.store.save()
        except Exception:
            traceback.print_exc()
        self.btn_earn.setEnabled(True)
        self._fill_earnings(res)

    @staticmethod
    def _earn_time_cn(t):
        return {"time-pre-market": "盘前", "time-after-hours": "盘后"}.get(t or "", "未定")

    def _fill_earnings(self, res):
        txs = self.store.txs
        pos = compute_positions(txs)
        codes = sorted({(t.get("code") or "").upper() for t in txs if t.get("code")})
        by = res.get("by_symbol") or {}
        lasts = res.get("last_reported") or {}
        today = datetime.date.today()
        wk = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        rows = []
        for code in codes:
            p = pos.get(code) or {}
            name = p.get("name") or code
            shares = float(p.get("shares") or 0.0)
            items = by.get(code) or []
            nxt = next((x for x in items if x.get("date", "") >= today.isoformat()), None)
            if nxt:
                d = datetime.date.fromisoformat(nxt["date"])
                rows.append({"code": code, "name": name, "shares": shares, "d": d, "it": nxt,
                             "days": (d - today).days, "state": "待公布"})
            elif items:
                last = items[-1]
                d = datetime.date.fromisoformat(last["date"])
                rows.append({"code": code, "name": name, "shares": shares, "d": d, "it": last,
                             "days": (d - today).days, "state": "已公布"})
            elif lasts.get(code):
                rows.append({"code": code, "name": name, "shares": shares, "d": None, "it": {},
                             "days": None, "state": "待公布", "last": lasts[code]})
            else:
                rows.append({"code": code, "name": name, "shares": shares, "d": None, "it": {},
                             "days": None, "state": "无财报数据"})

        def key(r):
            if r["state"] == "待公布":
                return (0, r["days"] if r["days"] is not None else 9000)
            if r["state"] == "已公布":
                return (1, -r["days"])
            return (2, 0)

        rows.sort(key=key)
        self.tbl_earn.setRowCount(len(rows))
        for i, r in enumerate(rows):
            upcoming = r["state"] == "待公布"
            soon = upcoming and r["days"] is not None and r["days"] <= 7
            gray = "#8A968A"
            color = ("#4A7C59" if soon else ("#2F3B31" if upcoming else gray))
            self._cell(self.tbl_earn, i, 0, f"{r['name']} {r['code']}", color, align_left=True, bold=soon)
            self._cell(self.tbl_earn, i, 1,
                       f"{r['shares']:g}" if r["shares"] > 1e-9 else "0（已清仓）", color)
            self._cell(self.tbl_earn, i, 2, r["d"].isoformat() if r["d"] else "—", color)
            self._cell(self.tbl_earn, i, 3, wk[r["d"].weekday()] if r["d"] else "—", color)
            self._cell(self.tbl_earn, i, 4, self._earn_time_cn(r["it"].get("time")) if r["it"] else "—",
                       color)
            self._cell(self.tbl_earn, i, 5, r["it"].get("fiscal") or "—", color)
            self._cell(self.tbl_earn, i, 6, r["it"].get("eps") or "—", color)
            if r["days"] is None:
                self._cell(self.tbl_earn, i, 7, "—", color)
            else:
                self._cell(self.tbl_earn, i, 7, f"{r['days']:+d} 天", color, bold=soon)
            state = r["state"]
            if state == "待公布" and r.get("last"):
                state = f"日期待公布（上次 {r['last'][5:]}）"
            elif state == "无财报数据":
                state = "无财报数据（ETF 或未收录）"
            self._cell(self.tbl_earn, i, 8, state, color, bold=soon, align_left=True)

        n_up = sum(1 for r in rows if r["state"] == "待公布" and r["d"])
        n7 = sum(1 for r in rows if r["state"] == "待公布" and r["days"] is not None and r["days"] <= 7)
        n_tbd = sum(1 for r in rows if r["state"] == "待公布" and not r["d"])
        n_pass = sum(1 for r in rows if r["state"] == "已公布")
        nxt = next((r for r in rows if r["state"] == "待公布" and r["d"]), None)
        tip = f"共 {len(rows)} 只 · 已定档 {n_up} 只（7 天内 {n7}）· 未定档 {n_tbd} 只 · 刚公布 {n_pass} 只"
        if nxt:
            tip += (f" · 下一场 {nxt['d'].strftime('%m-%d')} {nxt['code']}"
                    f"（{self._earn_time_cn(nxt['it'].get('time'))}）")
        tip += f"　抓取于 {res.get('fetched', '—')}，覆盖 {res.get('from', '')} ~ {res.get('to', '')}"
        self.lbl_earn_sum.setText(tip)

    # ---- 表格填充
    def refresh_tables(self):
        txs = self.store.txs
        pos = compute_positions(txs)
        hidden = set(self.store.data["settings"].get("hidden_codes") or [])
        rows = []
        mv = 0.0
        float_pnl = 0.0
        today_pnl = 0.0
        for code, p in pos.items():
            if p["shares"] <= 1e-9 and code in hidden:
                continue
            if p["shares"] <= 1e-9:
                continue
            q = self.quotes.get(code)
            price, prev = (q if q else (None, None))
            if price is None:
                closes = self.store.data["daily_closes"].get(code) or {}
                keys = sorted(closes)
                if keys:
                    price = closes[keys[-1]]
                    prev = closes[keys[-2]] if len(keys) > 1 else price
                else:
                    price = p["avg_cost"]
                    prev = price
            value = price * p["shares"]
            fl = (price - p["avg_cost"]) * p["shares"]
            cum = (price - p["diluted_cost"]) * p["shares"]
            dpnl = (price - (prev or price)) * p["shares"]
            mv += value
            float_pnl += fl
            today_pnl += dpnl
            _closes = self.store.data["daily_closes"].get(code) or {}
            rows.append({"code": code, "name": p["name"], "price": price, "prev": prev,
                         "shares": p["shares"], "avg": p["avg_cost"], "dil": p["diluted_cost"],
                         "value": value, "fl": fl, "cum": cum,
                         "chg": (price - prev) / prev * 100 if prev else 0.0,
                         "r30": pct_over_days(_closes, price, 30),
                         "r90": pct_over_days(_closes, price, 90),
                         "r365": pct_over_days(_closes, price, 365),
                         "r730": pct_over_days(_closes, price, 730),
                         "pre": None, "pre_prev": None, "pre_chg": 0.0, "pre_day": ""})

        cash = cash_on(self.store.data)
        principal = principal_on(self.store.data)
        total = mv + cash
        cum_total = total - principal
        for r in rows:
            r["weight"] = (r["value"] / mv * 100) if mv else 0.0
            ppv = self.prepost.get(r["code"]) or {}
            p_pre, p_prev = ppv.get("pre"), ppv.get("prev")
            if p_pre and p_prev:
                r["pre"], r["pre_prev"] = p_pre, p_prev
                r["pre_chg"] = (p_pre - p_prev) / p_prev * 100
                r["pre_day"] = ppv.get("day") or ""
                r["pre_phase"] = ppv.get("phase") or ""

        # 盘前/盘后盈亏：盘前价对上一交易日收盘、盘后价对当日收盘
        pre_pnl = post_pnl = 0.0
        pre_base = post_base = 0.0
        pre_n = post_n = 0
        pre_day = post_day = ""
        for r in rows:
            pp = self.prepost.get(r["code"]) or {}
            pre, reg, post, prev = (pp.get("pre"), pp.get("reg"), pp.get("post"), pp.get("prev"))
            if pre and prev:
                pre_pnl += (pre - prev) * r["shares"]
                pre_base += prev * r["shares"]
                pre_n += 1
                pre_day = pp.get("day") or pre_day
            if post and reg:
                post_pnl += (post - reg) * r["shares"]
                post_base += reg * r["shares"]
                post_n += 1
                post_day = pp.get("day") or post_day
        self._set_prepost(self.lbl_pre, pre_pnl, pre_pnl / pre_base * 100 if pre_base else 0.0,
                          pre_n, "盘前", pre_day)
        self._set_prepost(self.lbl_post, post_pnl, post_pnl / post_base * 100 if post_base else 0.0,
                          post_n, "盘后", post_day)

        # 顶栏三栏标注数据日期，避免把昨天的数当成今天
        try:
            self._head_titles["今日盈亏"].setText("今日盈亏 " + mmdd(self._pnl_date()))
            self._head_titles["盘前盈亏"].setText(
                "盘前盈亏" + ((" " + mmdd(pre_day)) if pre_day else ""))
            self._head_titles["盘后盈亏"].setText(
                "盘后盈亏" + ((" " + mmdd(post_day)) if post_day else ""))
            self._head_titles["今日盈亏"].setToolTip(
                "数据日 %s（美东）；= 各股现价相对上一个交易日收盘的差额 × 当前持仓。"
                % (self._pnl_date() or "—"))
        except Exception:
            pass

        self.lbl_mv.setText(fmt_money(mv))
        self.lbl_mv.setStyleSheet(f"color:{UP_COLOR if today_pnl >= 0 else DOWN_COLOR}")
        self._set_pnl(self.lbl_today, today_pnl, today_pnl / mv * 100 if mv else 0)
        self._set_pnl(self.lbl_float, float_pnl, float_pnl / principal * 100 if principal else 0)
        self._set_pnl(self.lbl_cum, cum_total, cum_total / principal * 100 if principal else 0)
        self.lbl_total.setText(fmt_money(total))
        self.lbl_cash.setText(fmt_money(cash))
        self.lbl_principal.setText(fmt_money(principal))
        cash_pct = (cash / total * 100) if total else 0.0
        pos_pct = (mv / total * 100) if total else 0.0
        self.lbl_cash_pct.setText(f"{cash_pct:,.2f}%")
        self.lbl_pos_pct.setText(f"{pos_pct:,.2f}%")
        self.lbl_cash_pct.setStyleSheet("color:#4A7C59;font-weight:700;font-size:13px;")
        self.lbl_pos_pct.setStyleSheet("color:#4A7C59;font-weight:700;font-size:13px;")

        # 当日盈亏范围：记下今天的总资产最高/最低（每次刷新打一个点）
        self._track_intraday(total, float_pnl)
        self._live = {"date": session_date_str(), "total": total, "float": float_pnl}

        # 排序
        if self._sort_col is not None:
            key = SORTABLE[self._sort_col]
            if key == "name":
                rows.sort(key=lambda r: r["name"].lower(), reverse=self._sort_desc)
            elif key == "cost":
                rows.sort(key=lambda r: r["dil"], reverse=self._sort_desc)
            else:
                # 缺数据的（比如上市不满 1 年没有 1 年涨跌幅）永远排在最后
                rows.sort(key=lambda r: (r.get(key) is None,
                                         -(r.get(key) or 0) if self._sort_desc else (r.get(key) or 0)))

        self.tbl_pos.blockSignals(True)
        self.tbl_pos.setRowCount(0)
        self.tbl_pos.setHorizontalHeaderLabels(self._header_texts())

        # 板块分组：完全关闭时就是平铺；行内顺序沿用当前排序
        grouping = getattr(self, "chk_group", None) is not None and self.chk_group.isChecked()
        if grouping:
            buckets = {}
            for r in rows:
                buckets.setdefault(sector_of(r["code"]), []).append(r)
            seq = [g for g in SECTOR_ORDER if g in buckets]
            # 组内没有「其他」时自然排在最后；组之间按市值从大到小
            seq.sort(key=lambda g: (g == "其他", -sum(x["value"] for x in buckets[g])))
            plan = []
            for g in seq:
                grp = buckets[g]
                plan.append(("h", g, grp))
                plan += [("r", r, None) for r in grp]
        else:
            plan = [("r", r, None) for r in rows]

        for kind, obj, grp in plan:
            if kind == "h":
                hr = self.tbl_pos.rowCount()
                self.tbl_pos.insertRow(hr)
                self.tbl_pos.setSpan(hr, 0, 1, len(HEADERS))
                g_mv = sum(x["value"] for x in grp)
                g_fl = sum(x["fl"] for x in grp)
                g_pct = (g_mv / mv * 100) if mv else 0.0
                head = QTableWidgetItem(
                    f"{obj}　{len(grp)} 只　市值 {fmt_money(g_mv)}　占比 {g_pct:.2f}%　"
                    f"浮动 {fmt_signed(g_fl)}（{fmt_pct(g_fl / g_mv * 100 if g_mv else 0)}）")
                f = head.font()
                f.setBold(True)
                head.setFont(f)
                head.setForeground(QColor(THEME["text"]))
                head.setBackground(QColor(THEME["soft"]))
                head.setFlags(Qt.ItemIsEnabled)
                head.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                self.tbl_pos.setItem(hr, 0, head)
                self.tbl_pos.setRowHeight(hr, 26)
                continue
            r = obj
            r_i = self.tbl_pos.rowCount()
            self.tbl_pos.insertRow(r_i)
            items = [
                (f"{r['name']}  {r['code']}", None),
                (fmt_money(r["price"]), None),
                (f"{fmt_signed(r['price'] - r['prev'], 2)}({fmt_pct(r['chg'])})", r["chg"]),
                (f"{fmt_pct(r['pre_chg'])}" if r["pre"] else "—",
                 r["pre_chg"] if r["pre"] else None),
                (fmt_money(r["value"]), None),
                (f"{r['weight']:.2f}%", None),
                (f"{r['shares']:g}", None),
                (f"{fmt_money(r['dil'], 3)}/{fmt_money(r['avg'], 3)}", None),
                (f"{fmt_signed(r['fl'])}({fmt_pct(r['fl'] / (r['avg'] * r['shares']) * 100 if r['avg'] * r['shares'] else 0)})", r["fl"]),
                (f"{fmt_signed(r['cum'])}({fmt_pct(r['cum'] / (r['dil'] * r['shares']) * 100 if r['dil'] * r['shares'] else 0)})", r["cum"]),
                (fmt_pct(r["r30"]) if r.get("r30") is not None else "—", r.get("r30")),
                (fmt_pct(r["r90"]) if r.get("r90") is not None else "—", r.get("r90")),
                (fmt_pct(r["r365"]) if r.get("r365") is not None else "—", r.get("r365")),
                (fmt_pct(r["r730"]) if r.get("r730") is not None else "—", r.get("r730")),
            ]
            for col, (text, color_val) in enumerate(items):
                it = QTableWidgetItem(text)
                if col in (1, 3, 4, 5, 6, 7):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col in (2, 8, 9, 10, 11, 12, 13):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if color_val is not None:
                    it.setForeground(QColor(UP_COLOR if color_val >= 0 else DOWN_COLOR))
                if col == 3:
                    it.setToolTip(
                        (f"盘前价 {fmt_money(r['pre'])} 对上一交易日收盘 {fmt_money(r['pre_prev'])}\n"
                         f"盘前盈亏 {fmt_signed((r['pre'] - r['pre_prev']) * r['shares'])}"
                         f"，数据日 {r['pre_day'] or '—'}（美东）{'· 盘前交易中' if r.get('pre_phase') == 'pre' else ''}")
                        if r["pre"] else "暂无盘前报价（刷新行情后自动补）")
                if col == 10:
                    it.setToolTip("现价相对 30 个自然日前的收盘价（前复权日线口径）")
                if col == 11:
                    it.setToolTip("现价相对 90 个自然日前的收盘价（前复权日线口径）")
                if col == 12:
                    it.setToolTip("现价相对约一年前的收盘价（前复权日线口径）")
                if col == 13:
                    it.setToolTip("现价相对约两年前（730 天）的收盘价；上市不足两年显示 —")
                self.tbl_pos.setItem(r_i, col, it)
            self.tbl_pos.setCellWidget(r_i, 14, self._pos_actions(r["code"]))
            self.tbl_pos.setRowHeight(r_i, 30)
            if self._expanded_code == r["code"]:
                dr = self.tbl_pos.rowCount()
                self.tbl_pos.insertRow(dr)
                self.tbl_pos.setSpan(dr, 0, 1, len(HEADERS))
                w = self._stock_detail_widget(r["code"])
                self.tbl_pos.setCellWidget(dr, 0, w)
                self.tbl_pos.setRowHeight(dr, max(w.height(), 60))
        self.tbl_pos.blockSignals(False)
        self.tabs.setTabText(0, f"持仓（{len(rows)}）")

        # 交易记录
        txs_sorted = sorted(txs, key=lambda x: (x.get("date", ""), x.get("id", 0)), reverse=True)
        self.tbl_tx.blockSignals(True)
        self.tbl_tx.setRowCount(0)
        for t in txs_sorted:
            i = self.tbl_tx.rowCount()
            self.tbl_tx.insertRow(i)
            vals = [t.get("date", ""), f"{t.get('name', '')}  {t.get('code', '')}",
                    t.get("type", ""), fmt_money(t.get("price") or 0, 3),
                    f"{float(t.get('qty') or 0):g}", fmt_money(t.get("amount") or 0),
                    t.get("note", "")]
            for col, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if col in (3, 4, 5):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col == 2:
                    c = {"买入": UP_COLOR, "卖出": DOWN_COLOR, "除权除息": "#888"}.get(str(v))
                    if c:
                        it.setForeground(QColor(c))
                self.tbl_tx.setItem(i, col, it)
            self.tbl_tx.setCellWidget(i, 7, self._tx_actions(t))
            self.tbl_tx.setRowHeight(i, 28)
        self.tbl_tx.blockSignals(False)
        self.tabs.setTabText(1, f"交易记录（{len(txs_sorted)}）")

        # 转账
        trs = sorted(self.store.transfers, key=lambda x: (x.get("date", ""), x.get("id", 0)), reverse=True)
        self.tbl_tr.setRowCount(0)
        for r in trs:
            i = self.tbl_tr.rowCount()
            self.tbl_tr.insertRow(i)
            vals = [r.get("date", ""), r.get("direction", ""), fmt_money(r.get("amount") or 0),
                    r.get("note", "")]
            for col, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if col == 2:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    it.setForeground(QColor(UP_COLOR if r.get("direction") == "转入" else DOWN_COLOR))
                self.tbl_tr.setItem(i, col, it)
            b = QPushButton("×")
            b.setFixedWidth(30)
            set_role(b, "danger")
            b.clicked.connect(lambda _, rec=r: self._del_transfer(rec))
            self.tbl_tr.setCellWidget(i, 4, b)
            self.tbl_tr.setRowHeight(i, 28)
        self.tabs.setTabText(2, f"转账记录（{len(trs)}）")
        if hasattr(self, "fig_tr"):
            try:
                self._draw_transfers()
            except Exception:
                traceback.print_exc()

        if hasattr(self, "fig_pnl"):
            self._draw_daily(getattr(self, "_pnl_days", 91), None)
        self._refresh_stock_tab()

    # ---- 个股明细页
    def _stock_codes(self):
        txs = self.store.txs
        pos = compute_positions(txs)
        codes = [c for c, p in pos.items() if p["shares"] > 1e-9]
        for c in sorted({(t.get("code") or "").upper() for t in txs if t.get("code")}):
            if c in codes:
                continue
            _, real, _ = stock_ledger(txs, c)
            if abs(real) > 0.005:
                codes.append(c)
        return codes

    def _stock_price(self, code, avg=0.0):
        q = self.quotes.get(code)
        if q and q[0]:
            return float(q[0])
        closes = self.store.data["daily_closes"].get(code) or {}
        if closes:
            return float(closes[sorted(closes)[-1]])
        return float(avg or 0.0)

    def _refresh_stock_tab(self):
        if not hasattr(self, "tbl_stk"):
            return
        txs = self.store.txs
        pos = compute_positions(txs)
        codes = self._stock_codes()
        keep = self._stock_code
        self.tbl_stk.blockSignals(True)
        self.tbl_stk.setRowCount(0)
        for c in codes:
            p = pos.get(c) or {"name": c, "shares": 0.0, "diluted_cost": 0.0}
            shares = p["shares"]
            avg = p["diluted_cost"]
            price = self._stock_price(c, avg)
            _, realized, _ = stock_ledger(txs, c)
            fl = (price - avg) * shares if shares else 0.0
            i = self.tbl_stk.rowCount()
            self.tbl_stk.insertRow(i)
            it = QTableWidgetItem(f"{p['name']}  {c}")
            it.setData(Qt.UserRole, c)
            self.tbl_stk.setItem(i, 0, it)
            vals = [(1, f"{shares:g}", None),
                    (2, fmt_money(avg, 3), None),
                    (3, fmt_money(price), None),
                    (4, fmt_signed(realized), realized if shares or realized else None),
                    (5, fmt_signed(fl) if shares else "--", fl if shares else None)]
            for col, text, color in vals:
                cell = QTableWidgetItem(text)
                cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if color is not None:
                    cell.setForeground(QColor(UP_COLOR if color >= 0 else DOWN_COLOR))
                self.tbl_stk.setItem(i, col, cell)
            self.tbl_stk.setRowHeight(i, 28)
        self.tbl_stk.blockSignals(False)
        self.tabs.setTabText(5, f"个股明细（{len(codes)}）")

        target = keep if keep in codes else (codes[0] if codes else None)
        if target:
            for r in range(self.tbl_stk.rowCount()):
                if self.tbl_stk.item(r, 0).data(Qt.UserRole) == target:
                    self.tbl_stk.selectRow(r)
                    break
            self._stock_code = target
            self._fill_stock_detail(target)
        else:
            self.lbl_stk_info.setText("暂无持仓")

    def _on_stock_select(self):
        items = self.tbl_stk.selectedItems()
        if not items:
            return
        code = self.tbl_stk.item(items[0].row(), 0).data(Qt.UserRole)
        if not code:
            return
        self._stock_code = code
        self._fill_stock_detail(code)

    def _fill_stock_detail(self, code):
        txs = self.store.txs
        pos = compute_positions(txs)
        p = pos.get(code) or {"name": code, "shares": 0.0, "diluted_cost": 0.0}
        shares = p["shares"]
        avg = p["diluted_cost"]
        price = self._stock_price(code, avg)
        rows, realized, div = stock_ledger(txs, code)
        mv = price * shares
        fl = (price - avg) * shares
        cum = realized + fl
        self.lbl_stk_info.setText(
            f"{p['name']} {code}　持仓 {shares:g} 股 ｜ 摊薄成本 {fmt_money(avg, 3)} ｜ 现价 {fmt_money(price)} ｜ "
            f"已锁定收益 {fmt_signed(realized)}（分红 {fmt_money(div)}） ｜ 浮动 {fmt_signed(fl)}")
        self.lbl_stk_info.setStyleSheet(
            f"color:{UP_COLOR if cum >= 0 else DOWN_COLOR};font-weight:600;")

        # 加仓明细
        self.tbl_add.setRowCount(0)
        for r in rows:
            if r["type"] != "买入":
                continue
            i = self.tbl_add.rowCount()
            self.tbl_add.insertRow(i)
            vals = [r["date"], fmt_money(r["price"], 3), f"{r['qty']:g}", fmt_money(r["amount"]),
                    f"{r['shares_after']:g}", fmt_money(r["avg_after"], 3)]
            for col, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if col >= 1:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.tbl_add.setItem(i, col, it)
            self.tbl_add.setRowHeight(i, 26)

        # 分级点位
        self.tbl_plan.setRowCount(0)
        plan = []
        if shares > 0 and mv > 0:
            for pct in (5, 10, 15, 20, 30):
                tgt = round(price * (1 - pct / 100.0), 2)
                money = mv * 0.20
                qty = max(1, int(money / tgt)) if tgt > 0 else 0
                new_cost = (avg * shares + tgt * qty) / (shares + qty) if (shares + qty) > 0 else 0
                plan.append(["加仓", f"-{pct}%", fmt_money(tgt), fmt_pct(-pct), f"{qty}",
                             fmt_money(tgt * qty), f"加仓后成本 {fmt_money(new_cost, 3)}"])
            for pct in (10, 20, 30, 50):
                tgt = round(avg * (1 + pct / 100.0), 2)
                qty = round(shares * 0.25, 2)
                plan.append(["止盈", f"+{pct}%", fmt_money(tgt), fmt_pct(pct), f"{qty:g}",
                             fmt_money((tgt - avg) * qty), "减 25% 持仓"])
        if not plan:
            plan.append(["—", "—", "—", "—", "—", "—", "暂无持仓，先建底仓"])
        for r in plan:
            i = self.tbl_plan.rowCount()
            self.tbl_plan.insertRow(i)
            for col, v in enumerate(r):
                it = QTableWidgetItem(str(v))
                if col in (2, 3, 4, 5):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col == 0:
                    it.setForeground(QColor("#2f6fd0" if v == "加仓" else UP_COLOR))
                self.tbl_plan.setItem(i, col, it)
            self.tbl_plan.setRowHeight(i, 26)

        # 该股全部交易记录
        self.tbl_stk_tx.setRowCount(0)
        for r in reversed(rows):
            i = self.tbl_stk_tx.rowCount()
            self.tbl_stk_tx.insertRow(i)
            price_txt = fmt_money(r["price"], 3) if r["type"] != "除权除息" else "--"
            vals = [r["date"], r["type"], price_txt, f"{r['qty']:g}" if r["qty"] else "--",
                    fmt_money(r["amount"]), r["note"]]
            for col, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if col in (2, 3, 4):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col == 1:
                    c = {"买入": UP_COLOR, "卖出": DOWN_COLOR}.get(r["type"])
                    if c:
                        it.setForeground(QColor(c))
                self.tbl_stk_tx.setItem(i, col, it)
            self.tbl_stk_tx.setRowHeight(i, 26)

    def _pnl_date(self):
        """今日盈亏对应的交易日：盘中/盘后按美东当天，收盘数据没补齐时退回落盘的最近收盘日"""
        try:
            et = us_eastern_now()
        except Exception:
            et = None
        today = et.strftime("%Y-%m-%d") if et else ""
        latest = ""
        for _m in (self.store.data.get("daily_closes") or {}).values():
            if isinstance(_m, dict) and _m:
                _d = max(_m)
                if _d > latest:
                    latest = _d
        if today and latest >= today:
            return today
        if et is not None and et.weekday() < 5 and (et.hour * 60 + et.minute) >= 9 * 60 + 30:
            return today or latest
        return latest or today

    def _set_prepost(self, label, val, pct, n, which, day):
        """盘前/盘后一栏：没有数据就显示 —，有就按涨绿跌红显示金额 + 百分比"""
        if not n:
            label.setText("—")
            label.setStyleSheet("color:#8A968A;font-weight:600;")
            label.setToolTip(
                f"暂无{which}数据（行情刷新后自动补）。\n"
                f"{'盘前价对上一交易日收盘' if which == '盘前' else '盘后价对当日收盘'}。\n"
                "美东 04:00-09:30 盘前 ≈ 迪拜 13:00-18:30；\n"
                "美东 16:00-20:00 盘后 ≈ 迪拜次日 01:00-05:00。")
            return
        label.setText(f"{fmt_signed(val)}({fmt_pct(pct)})")
        label.setStyleSheet(f"color:{UP_COLOR if val >= 0 else DOWN_COLOR};font-weight:600;")
        ref = "上一交易日收盘" if which == "盘前" else "当日收盘"
        label.setToolTip(
            f"{which}盈亏 {fmt_signed(val)}（{fmt_pct(pct)}），{n} 只有报价\n"
            f"口径：各股{which}价相对{ref}的差额 × 当前持仓，合计。\n"
            f"数据日：{day or '—'}（美东）；美东 04:00-09:30 盘前 ≈ 迪拜 13:00-18:30，\n"
            "美东 16:00-20:00 盘后 ≈ 迪拜次日 01:00-05:00。")

    def _set_pnl(self, label, val, pct):
        label.setText(f"{fmt_signed(val)}({fmt_pct(pct)})")
        label.setStyleSheet(f"color:{UP_COLOR if val >= 0 else DOWN_COLOR};font-weight:600;")

    def _pos_actions(self, code):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(2, 2, 2, 2)
        h.setSpacing(4)
        b1 = QPushButton("收起" if self._expanded_code == code else "记录")
        b1.clicked.connect(lambda: self._toggle_detail(code))
        b2 = QPushButton("添加")
        b2.clicked.connect(lambda: self._open_tx_dialog(preset_code=code))
        b3 = QPushButton("×")
        b3.setFixedWidth(24)
        b3.clicked.connect(lambda: self._hide_stock(code))
        for b in (b1, b2, b3):
            b.setFixedHeight(22)
            set_role(b, "danger" if b is b3 else "mini")
            h.addWidget(b)
        return w

    def _toggle_detail(self, code):
        self._expanded_code = None if self._expanded_code == code else code
        self.refresh_tables()

    def _stock_detail_widget(self, code):
        txs = sorted([t for t in self.store.txs if (t.get("code") or "").upper() == code],
                     key=lambda x: (x.get("date", ""), x.get("id", 0)), reverse=True)
        p = compute_positions(self.store.txs).get(code, {})
        buy_q = sum(float(t.get("qty") or 0) for t in txs if t.get("type") == "买入")
        sell_q = sum(float(t.get("qty") or 0) for t in txs if t.get("type") == "卖出")
        div = sum(float(t.get("amount") or 0) for t in txs if t.get("type") == "除权除息")

        box = QWidget()
        box.setStyleSheet("background:#F1F5EA;border-radius:8px;")
        v = QVBoxLayout(box)
        v.setContentsMargins(10, 6, 10, 6)
        v.setSpacing(6)
        title = QLabel(f"{p.get('name', code)} {code}　共 {len(txs)} 笔　买入 {buy_q:g} 股　"
                       f"卖出 {sell_q:g} 股　分红 ${div:,.2f}　当前持仓 {p.get('shares', 0):g} 股")
        title.setStyleSheet("color:#40503F;font-weight:600;background:transparent;")
        if len(txs) > 10:
            title.setText(title.text() + f"　（下表显示最近 10 笔，可滚动查看全部 {len(txs)} 笔）")
        v.addWidget(title)

        tbl = QTableWidget(0, 8)
        tbl.setHorizontalHeaderLabels(["交易日期", "类型", "成交价", "数量", "佣金", "成交金额", "备注", "操作"])
        tbl.verticalHeader().setVisible(False)
        tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        tbl.setStyleSheet("QTableWidget{background:#FBFCF8;border:1px solid #D7DFCE;border-radius:6px;}"
                          "QHeaderView::section{background:#E6EDDF;color:#55645A;border:0;padding:4px;}")
        row_h = 28
        tbl.verticalHeader().setDefaultSectionSize(row_h)
        for t in txs:
            r = tbl.rowCount()
            tbl.insertRow(r)
            is_div = t.get("type") == "除权除息"
            price = float(t.get("price") or 0)
            qty = float(t.get("qty") or 0)
            fee = float(t.get("fee") or 0)
            vals = [t.get("date", ""), t.get("type", ""),
                    "--" if is_div or not price else f"{price:g}",
                    "--" if is_div or not qty else f"{qty:g}",
                    f"${fee:,.2f}" if fee else "--",
                    fmt_money(t.get("amount") or 0), t.get("note") or "--"]
            for col, text in enumerate(vals):
                it = QTableWidgetItem(str(text))
                if col in (4, 5):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col == 1:
                    c = {"买入": UP_COLOR, "卖出": DOWN_COLOR}.get(t.get("type"))
                    if c:
                        it.setForeground(QColor(c))
                tbl.setItem(r, col, it)
            act = QWidget()
            ah = QHBoxLayout(act)
            ah.setContentsMargins(0, 0, 0, 0)
            ah.setSpacing(4)
            mb = QPushButton("修改")
            mb.setFixedHeight(20)
            mb.clicked.connect(lambda _, tr=t: self._open_tx_dialog(tx=tr))
            db = QPushButton("×")
            db.setFixedHeight(20)
            db.setFixedWidth(24)
            db.clicked.connect(lambda _, tr=t: self._del_tx(tr))
            set_role(mb, "mini")
            set_role(db, "danger")
            ah.addWidget(mb)
            ah.addWidget(db)
            tbl.setCellWidget(r, 7, act)

        hh = tbl.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Fixed)
        hh.setSectionResizeMode(6, QHeaderView.Stretch)
        for col, wd in ((0, 96), (1, 76), (2, 88), (3, 78), (4, 68), (5, 104), (7, 104)):
            tbl.setColumnWidth(col, wd)
        shown = min(max(len(txs), 1), 10)
        head_h = max(tbl.horizontalHeader().sizeHint().height(), 26)
        tbl_h = head_h + shown * row_h + 2
        tbl.setFixedHeight(tbl_h)
        v.addWidget(tbl)
        box.setFixedHeight(tbl_h + 46)
        return box

    def _hide_stock(self, code):
        pos = compute_positions(self.store.txs)
        p = pos.get(code)
        if p and p["shares"] > 1e-9:
            QMessageBox.information(self, APP_NAME, "仅已清仓股票可隐藏（交易记录仍保留）")
            return
        hidden = self.store.data["settings"].setdefault("hidden_codes", [])
        if code not in hidden:
            hidden.append(code)
            self.store.save()
        self.refresh_tables()

    def _tx_actions(self, t):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(2, 2, 2, 2)
        h.setSpacing(4)
        b1 = QPushButton("修改")
        b2 = QPushButton("删除")
        b1.setFixedHeight(22)
        b2.setFixedHeight(22)
        set_role(b1, "mini")
        set_role(b2, "danger")
        b1.clicked.connect(lambda: self._open_tx_dialog(tx=t))
        b2.clicked.connect(lambda: self._del_tx(t))
        h.addWidget(b1)
        h.addWidget(b2)
        return w

    # ---- 增删改
    def _open_tx_dialog(self, tx=None, preset_code="", preset_type="买入"):
        dlg = TxDialog(self, tx=tx, preset_code=preset_code, preset_type=preset_type)
        if dlg.exec() == QDialog.Accepted:
            self.refresh_tables()
            self._draw_charts(182, "6月")

    def _del_tx(self, t):
        if QMessageBox.question(self, APP_NAME, f"删除 {t.get('date')} {t.get('code')} {t.get('type')} 这笔记录？") != QMessageBox.Yes:
            return
        self.store.data["transactions"] = [x for x in self.store.txs if x is not t]
        self.store.save()
        self.refresh_tables()
        self._draw_charts(182, "6月")

    def _open_transfer(self):
        dlg = TransferDialog(self)
        if dlg.exec() == QDialog.Accepted:
            self.refresh_tables()
            self._draw_charts(182, "6月")

    def _del_transfer(self, r):
        if QMessageBox.question(self, APP_NAME, "删除该转账记录？") != QMessageBox.Yes:
            return
        self.store.data["transfers"] = [x for x in self.store.transfers if x is not r]
        self.store.save()
        self.refresh_tables()
        self._draw_charts(182, "6月")

    def _open_calib(self):
        dlg = CalibDialog(self)
        if dlg.exec() == QDialog.Accepted:
            self.refresh_tables()
            self._draw_charts(182, "6月")

    def _export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出数据", os.path.join(app_dir(), "交易记录导出.csv"),
                                              "CSV 文件 (*.csv)")
        if not path:
            return
        import csv
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["日期", "代码", "名称", "类型", "成交价", "数量", "金额", "佣金", "备注"])
            for t in sorted(self.store.txs, key=lambda x: x.get("date", "")):
                w.writerow([t.get("date"), t.get("code"), t.get("name"), t.get("type"),
                            t.get("price"), t.get("qty"), t.get("amount"), t.get("fee"), t.get("note")])
        QMessageBox.information(self, APP_NAME, f"已导出：\n{path}")

    def _export_mobile(self):
        """把当前数据导成手机端单文件网页"""
        import mobile_export
        default = os.path.join(app_dir(), "手机版_美股跟踪.html")
        path, _ = QFileDialog.getSaveFileName(self, "导出手机版",
                                              default, "HTML 文件 (*.html)")
        if not path:
            return
        try:
            self.refresh_wait()          # 先同步刷一次实时行情，导出的是最新价
            log = self._daily_log()
            mobile_export.build(self.store, getattr(self, "quotes", {}) or {}, log, path)
            size = os.path.getsize(path)
            QMessageBox.information(
                self, APP_NAME,
                f"手机版已生成（{size/1024:.0f} KB）：\n{path}\n\n"
                "用法：把这个 html 放到云盘，手机浏览器打开，再「添加到主屏幕」即可。\n"
                "页面离线可用；盘中要看实时，先在电脑端点刷新行情，再重新导出。")
        except Exception:
            traceback.print_exc()
            QMessageBox.warning(self, APP_NAME, "导出失败，详见控制台输出。")

    # ---- 手机页面：一键发布
    def _gh_cfg(self):
        st = self.store.data["settings"]
        st.setdefault("gh_repo", GH_DEFAULT_REPO)
        st.setdefault("gh_branch", GH_DEFAULT_BRANCH)
        st.setdefault("gh_page_url", GH_DEFAULT_URL)
        return st

    def _gh_token(self, force_ask=False):
        """取令牌；本机用 DPAPI 加密存在设置里，只在这台机器这个账户能解"""
        st = self._gh_cfg()
        enc = st.get("gh_token_enc") or ""
        if enc and not force_ask:
            try:
                tok = unseal_secret(enc).strip()
                if tok:
                    return tok
            except Exception:
                traceback.print_exc()
        while True:
            tok, ok = QInputDialog.getText(
                self, "同步手机（只需一次）",
                "粘贴 GitHub 令牌（fine-grained，勾 Contents: Read and write，只给这一个仓库）：\n"
                "生成地址：github.com/settings/personal-access-tokens/new\n\n"
                "令牌保存在本机（Windows 加密），不会进数据文件、不会上传。",
                QLineEdit.Password, "")
            if not ok:
                return ""
            tok = (tok or "").strip()
            if not tok:
                QMessageBox.warning(self, APP_NAME, "令牌不能为空。")
                continue
            st["gh_token_enc"] = seal_secret(tok)
            self.store.save()
            return tok

    def _publish_mobile(self, silent=False, refresh=True):
        """对外入口：同一时间只允许一个发布任务在跑，避免盘中/收盘自动同步撞车"""
        if getattr(self, "_publishing", False):
            return False
        self._publishing = True
        try:
            return self._publish_mobile_impl(silent=silent, refresh=refresh)
        finally:
            self._publishing = False

    def _gh_put_file(self, name, body, hdr, repo, branch, message="update mobile"):
        """按 contents API 覆盖单个文件；内容相同则跳过，返回是否真的上传"""
        import base64 as _b64
        api = f"https://api.github.com/repos/{repo}/contents/{name}"
        r = requests.get(api, headers=hdr, params={"ref": branch}, timeout=20)
        sha = None
        if r.status_code == 200:
            j = r.json()
            sha = j.get("sha")
            if j.get("content"):
                try:
                    if _b64.b64decode(j["content"]) == body:
                        return False
                except Exception:
                    pass
        elif r.status_code != 404:
            raise RuntimeError(f"读取 {name} 失败 HTTP {r.status_code}")
        p = {"message": message, "content": _b64.b64encode(body).decode("ascii"), "branch": branch}
        if sha:
            p["sha"] = sha
        r = requests.put(api, headers=hdr, json=p, timeout=40)
        if r.status_code not in (200, 201):
            raise RuntimeError(f"上传 {name} 失败 HTTP {r.status_code}: {r.text[:200]}")
        return True

    def _publish_mobile_impl(self, silent=False, refresh=True):
        """导出手机版 -> 覆盖 GitHub 上的 index.html -> 校验线上可访问"""
        import base64
        st = self._gh_cfg()
        repo, branch = st["gh_repo"], st["gh_branch"]
        token = self._gh_token()
        if not token:
            return False
        if refresh:
            self.refresh_wait()
        out = os.path.join(app_dir(), "手机版_美股跟踪.html")
        try:
            import mobile_export
            mobile_export.build(self.store, getattr(self, "quotes", {}) or {}, self._daily_log(), out)
            body = open(out, "rb").read()
        except Exception:
            traceback.print_exc()
            if not silent:
                QMessageBox.warning(self, APP_NAME, "生成手机版失败，详见控制台输出。")
            return False

        api = f"https://api.github.com/repos/{repo}/contents/index.html"
        hdr = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "User-Agent": "YJY-US-Diary"}
        self.lbl_status.setText("同步手机：检查线上文件...")
        QApplication.processEvents()
        sha, remote = None, None
        try:
            r = requests.get(api, headers=hdr, params={"ref": branch}, timeout=20)
            if r.status_code == 200:
                j = r.json()
                sha = j.get("sha")
                if j.get("content"):
                    remote = base64.b64decode(j["content"])
            elif r.status_code == 404:
                sha = None
            elif r.status_code in (401, 403):
                QMessageBox.warning(self, APP_NAME,
                                    f"令牌没通过（HTTP {r.status_code}）：\n"
                                    "可能是令牌已过期/被撤销，或没有这个仓库的 Contents 写权限。\n"
                                    "我会让你重新输一次。")
                self.store.data["settings"]["gh_token_enc"] = ""
                self.store.save()
                return self._publish_mobile_impl(silent=silent, refresh=False)
            else:
                raise RuntimeError(f"读取线上文件失败 HTTP {r.status_code}: {r.text[:200]}")
            if remote is not None and remote == body:
                self.lbl_status.setText("同步手机：数据没有变化，跳过")
                if not silent:
                    QMessageBox.information(self, APP_NAME, "线上已经是最新，这次没有重复上传。")
                return True

            payload = {"message": f"update mobile page {datetime.datetime.now():%Y-%m-%d %H:%M}",
                       "content": base64.b64encode(body).decode("ascii"),
                       "branch": branch}
            if sha:
                payload["sha"] = sha
            self.lbl_status.setText("同步手机：上传中...")
            QApplication.processEvents()
            r = requests.put(api, headers=hdr, json=payload, timeout=40)
            if r.status_code not in (200, 201):
                raise RuntimeError(f"上传失败 HTTP {r.status_code}: {r.text[:200]}")
        except Exception as e:
            traceback.print_exc()
            self.lbl_status.setText("同步手机：失败")
            if not silent:
                QMessageBox.warning(self, APP_NAME, f"同步失败：\n{e}")
            return False

        # 同时刷新 data.json 与 m.html，保证手机收藏任一地址都能看到同一时点数据
        def _plog(msg):
            try:
                with open(os.path.join(app_dir(), "_publish_err.log"), "a", encoding="utf-8") as _f:
                    _f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n")
            except Exception:
                pass

        try:
            import mobile_app
            payload_obj = mobile_app.build_payload(
                self.store.data, getattr(self, "quotes", {}) or {}, self._daily_log())
            data_txt = json.dumps(payload_obj, ensure_ascii=False, separators=(",", ":"))
            try:
                self._gh_put_file("data.json", data_txt.encode("utf-8"), hdr, repo, branch)
            except Exception as e:
                _plog("data.json 失败: %r" % (e,))
            data_url = st["gh_page_url"].rstrip("/") + "/data.json"
            try:
                mhtml = mobile_app.render(payload_obj, data_url)
            except Exception as e:
                _plog("render 失败，改用 index 同源页面: %r" % (e,))
                mhtml = body.decode("utf-8", "ignore")
            try:
                self._gh_put_file("m.html", mhtml.encode("utf-8"), hdr, repo, branch)
            except Exception as e:
                _plog("m.html 失败: %r" % (e,))
        except Exception as e:
            _plog("payload 失败: %r" % (e,))

        st["last_publish"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.store.save()
        ok_online = True
        try:
            u = st["gh_page_url"].rstrip("/") + f"/?v={int(time.time())}"
            rr = requests.get(u, timeout=20, headers=UA)
            ok_online = (rr.status_code == 200 and len(rr.content) > 1000)
        except Exception:
            ok_online = False
        self.lbl_status.setText("同步手机：完成 " + datetime.datetime.now().strftime("%H:%M"))
        if not silent:
            QMessageBox.information(
                self, APP_NAME,
                f"已同步到手机（{len(body)/1024:.0f} KB）。\n"
                f"线上地址：{st['gh_page_url']}\n"
                f"Pages 状态：{'可访问' if ok_online else '刚提交，等 1-2 分钟生效'}\n\n"
                "手机上：把 APP 从后台划掉再打开（或点一次刷新），就是最新数据，不用重装。")
        return True

    def _auto_publish_check(self):
        """收盘后自动发布一次（默认开启，没配令牌就静默跳过）"""
        st = self.store.data["settings"]
        if not st.get("auto_publish", True) or not st.get("gh_token_enc"):
            return
        et = us_eastern_now()
        if et.weekday() >= 5:
            return
        if et.hour * 60 + et.minute < 16 * 60 + 10:
            return
        day = et.strftime("%Y-%m-%d")
        if st.get("last_publish_day") == day:
            return
        st["last_publish_day"] = day
        self.store.save()
        self.lbl_status.setText("收盘后自动同步手机...")
        self._publish_mobile(silent=True, refresh=True)

    def _intraday_publish_check(self):
        """盘中每 N 分钟（默认 10）把最新行情同步到手机页面；只上传页面，不重复抓行情"""
        st = self.store.data["settings"]
        if not st.get("auto_publish_intraday", True) or not st.get("gh_token_enc"):
            return
        if getattr(self, "_publishing", False):
            return
        if not us_extended_open_now():
            return
        try:
            every = max(3, int(st.get("publish_every_min") or 3))
        except Exception:
            every = 3
        now = time.time()
        if now - getattr(self, "_last_intra_pub", 0.0) < every * 60:
            return
        # 先占位，避免发布耗时期间又被下一次 tick 触发
        self._last_intra_pub = now
        self.lbl_status.setText(f"盘中自动同步手机（每 {every} 分钟）...")
        QApplication.processEvents()
        self._publish_mobile(silent=True, refresh=False)
        self._last_intra_pub = time.time()

    # ---- 图表
    def _draw_charts(self, days=182, name="6月"):
        for n, b in self.range_buttons.items():
            b.setChecked(n == name)
        try:
            self._draw_yield(days)
            self._draw_comp(days)
            self._draw_amount(days)
            self._draw_pie()
            self._fill_pie_table()
            self._fill_stock_pl()
        except Exception:
            traceback.print_exc()

    def _portfolio_series(self, days):
        txs = sorted(self.store.txs, key=lambda x: x.get("date", ""))
        if not txs:
            return [], []
        first = datetime.date.fromisoformat(txs[0]["date"])
        end = datetime.date.today()
        start = max(first, end - datetime.timedelta(days=days)) if days < 100000 else first
        by_code = defaultdict(list)
        for t in txs:
            by_code[(t.get("code") or "").upper()].append(t)
        for v in by_code.values():
            v.sort(key=lambda x: (x["date"], x.get("id", 0)))
        dates, values = [], []
        d = start
        while d <= end:
            ds = d.strftime("%Y-%m-%d")
            mv = 0.0
            for code, lst in by_code.items():
                sh = shares_on(by_code, code, ds)
                if sh <= 0:
                    continue
                closes = self.store.data["daily_closes"].get(code) or {}
                price = None
                for k in sorted(closes, reverse=True):
                    if k <= ds:
                        price = closes[k]
                        break
                if price is None:
                    closes_all = sorted(closes)
                    price = closes_all and closes[closes_all[0]] or 0.0
                mv += sh * price
            cash = cash_on(self.store.data, ds)
            dates.append(d)
            values.append(mv + cash)
            d += datetime.timedelta(days=1)
        return dates, values

    def _draw_yield(self, days):
        dates, values = self._portfolio_series(days)
        fig = self.fig_yield
        fig.clear()
        ax = fig.add_subplot(111)
        ax.set_title("收益率（组合 vs 标普500）", fontsize=10, loc="left", color="#555")
        if len(dates) < 2:
            self.canvas_yield.draw()
            return
        principal_first = principal_on(self.store.data, dates[0].strftime("%Y-%m-%d"))
        ys = [(v - principal_on(self.store.data, d.strftime("%Y-%m-%d"))) /
              (principal_on(self.store.data, d.strftime("%Y-%m-%d")) or 1) * 100
              for d, v in zip(dates, values)]
        ax.plot(dates, ys, color="#2d7ff9", linewidth=1.4, label="美股组合")

        closes = self.store.data["daily_closes"].get("^GSPC") or {}
        if closes:
            keys = sorted(closes)
            base = None
            bx, by = [], []
            for d in dates:
                ds = d.strftime("%Y-%m-%d")
                val = None
                for k in reversed(keys):
                    if k <= ds:
                        val = closes[k]
                        break
                if val is None:
                    continue
                if base is None:
                    base = val
                bx.append(d)
                by.append((val - base) / base * 100)
            if bx:
                ax.plot(bx, by, color="#e0a526", linewidth=1.2, label="标普500指数")
        ax.axhline(0, color="#ddd", linewidth=0.8)
        ax.grid(alpha=0.25, linestyle=":")
        ax.set_ylabel("%")
        ax.legend(loc="upper left", fontsize=8, frameon=False)
        ax.tick_params(labelsize=8)
        fig.tight_layout()
        self.canvas_yield.draw()

    def _draw_comp(self, days):
        dates, _ = self._portfolio_series(days)
        fig = self.fig_comp
        fig.clear()
        ax = fig.add_subplot(111)
        ax.set_title("持仓构成（单位：$）", fontsize=10, loc="left", color="#555")
        if len(dates) < 2:
            self.canvas_comp.draw()
            return
        step = max(1, len(dates) // 120)
        sample = dates[::step]
        pos = compute_positions(self.store.txs)
        codes = sorted(pos.keys(), key=lambda c: -pos[c]["shares"] * (pos[c]["avg_cost"] or 0))[:9]
        series = []
        for code in codes:
            lst = defaultdict(list)
            for t in self.store.txs:
                if (t.get("code") or "").upper() == code:
                    lst[code.upper()].append(t)
            lst[code.upper()].sort(key=lambda x: (x["date"], x.get("id", 0)))
            closes = self.store.data["daily_closes"].get(code) or {}
            ys = []
            for d in sample:
                ds = d.strftime("%Y-%m-%d")
                sh = shares_on(lst, code, ds)
                price = None
                for k in sorted(closes, reverse=True):
                    if k <= ds:
                        price = closes[k]
                        break
                ys.append(sh * (price or 0))
            series.append((pos[code]["name"], ys))
        # 其余合并
        others = []
        for d in sample:
            ds = d.strftime("%Y-%m-%d")
            total = 0.0
            for code, p in pos.items():
                if code in codes:
                    continue
                lst = defaultdict(list)
                for t in self.store.txs:
                    if (t.get("code") or "").upper() == code:
                        lst[code].append(t)
                sh = shares_on(lst, code, ds)
                if sh <= 0:
                    continue
                closes = self.store.data["daily_closes"].get(code) or {}
                price = None
                for k in sorted(closes, reverse=True):
                    if k <= ds:
                        price = closes[k]
                        break
                total += sh * (price or 0)
            others.append(total)
        labels = [n for n, _ in series] + ["其他/历史持仓"]
        ys = [y for _, y in series] + [others]
        ax.stackplot(sample, *ys, labels=labels, alpha=0.95)
        ax.legend(loc="upper left", fontsize=7, frameon=False, ncol=2)
        ax.tick_params(labelsize=8)
        ax.grid(alpha=0.2, linestyle=":")
        fig.tight_layout()
        self.canvas_comp.draw()

    # ---- 收益分析页新增：金额曲线 / 持仓占比饼图 + 表 / 个股累计收益汇总
    def _spot_rows(self):
        """当前持仓的即时市值行（价格优先用实时行情，否则用最近收盘）"""
        pos = compute_positions(self.store.txs)
        rows = []
        for code, p in pos.items():
            if p["shares"] <= 1e-9:
                continue
            q = self.quotes.get(code)
            price = q[0] if q else None
            if price is None:
                closes = self.store.data["daily_closes"].get(code) or {}
                keys = sorted(closes)
                price = closes[keys[-1]] if keys else p["avg_cost"]
            rows.append({"code": code, "name": p["name"], "shares": p["shares"],
                         "avg": p["avg_cost"], "price": price,
                         "value": price * p["shares"]})
        return rows

    def _realized_by_code(self):
        out = {}
        codes = {(t.get("code") or "").upper() for t in self.store.txs}
        for code in codes:
            if not code:
                continue
            try:
                _rows, realized, _div = stock_ledger(self.store.txs, code)
            except Exception:
                realized = 0.0
            out[code] = realized
        return out

    # ---- 拟加仓
    @staticmethod
    def _wf(v, nd=2):
        if v is None:
            return "—"
        try:
            return f"{float(v):,.{nd}f}"
        except Exception:
            return "—"

    @staticmethod
    def _wp(v):
        if v is None:
            return "—"
        try:
            return f"{float(v) * 100:+.2f}%"
        except Exception:
            return "—"

    def _watch_codes(self):
        """自选池 + 当前持仓（持仓只并入显示，不写进 watchlist）"""
        d = self.store.data
        lst = d.get("watchlist")
        if not isinstance(lst, list) or not lst:
            lst = list(watchlist.DEFAULT_SYMBOLS) if watchlist else []
            d["watchlist"] = lst
        codes = [str(x).strip().upper() for x in lst if str(x).strip()]
        try:
            held = positions_on(self.store.txs, "9999-12-31")
        except Exception:
            held = {}
        self._watch_held = held
        try:
            _pos = compute_positions(self.store.txs)
        except Exception:
            _pos = {}
        self._watch_avg = {c: (p.get("avg_cost") or 0.0) for c, p in _pos.items()
                           if (p.get("shares") or 0) > 0}
        # 持仓排前面（按代码），自选池其余保持原顺序
        head = sorted(held)
        tail = [c for c in codes if c not in held]
        codes = head + tail
        return codes

    def _on_tab_changed(self, idx):
        if getattr(self, "watch_box", None) is not None and self.tabs.widget(idx) is self.watch_box:
            self._watch_refresh(force=False)

    def _watch_refresh(self, force=False):
        if self._watch_worker is not None and self._watch_worker.isRunning():
            return
        codes = self._watch_codes()
        snap = self.store.data.get("watch_snapshot") or {}
        self._watch_fill(codes, snap)
        try:
            age = time.time() - float(snap.get("_ts") or 0)
        except Exception:
            age = 1e9
        miss_codes = [c for c in codes if not (snap.get(c) or {}).get("price")]
        if not force and age < 600 and len(snap) > 1 and not miss_codes and int(snap.get("_v") or 0) >= 2:
            self.lbl_watch_sum.setText("更新于 %s（10 分钟内直接看缓存）" % (snap.get("_time") or "—"))
            return
        if watchlist is None:
            self.lbl_watch_sum.setText("缺少 watchlist 模块，无法抓取")
            return
        self._watch_worker = WatchWorker(codes)
        self._watch_worker.one.connect(self._watch_one)
        self._watch_worker.progress.connect(self.lbl_watch_sum.setText)
        self._watch_worker.done.connect(self._watch_done)
        self._watch_worker.start()

    def _watch_fill(self, codes, snap):
        tbl = self.tbl_watch
        tbl.setRowCount(0)
        self._watch_rows = {}
        for code in codes:
            self._watch_append_row(code, snap.get(code) or {})

    def _watch_append_row(self, code, d):
        tbl = self.tbl_watch
        i = tbl.rowCount()
        tbl.insertRow(i)
        tbl.setRowHeight(i, 26)
        self._watch_rows[code] = i
        self._watch_set_row(i, code, d)

    def _watch_set_row(self, i, code, d):
        tbl = self.tbl_watch
        cn = (watchlist.CN_NAMES.get(code) if watchlist else "") or ""
        name = str(d.get("name") or self._watch_names.get(code) or cn or code)
        price = d.get("price")
        nd = 3 if (isinstance(price, (int, float)) and price < 10) else 2
        avg = (getattr(self, "_watch_avg", {}) or {}).get(code)
        cells = [
            (0, code, None),
            (1, name, None),
            (2, self._wf(d.get("prev"), nd), None),
            (3, self._wf(price, nd), None),
            (4, self._wp(d.get("pct")), d.get("pct")),
            (5, (self._wf(avg, nd) if isinstance(avg, (int, float)) and avg > 0 else "—"), None),
            (6, self._wp(d.get("mtd")), d.get("mtd")),
            (7, self._wp(d.get("m3")), d.get("m3")),
            (8, self._wp(d.get("y1")), d.get("y1")),
            (9, self._wp(d.get("y2")), d.get("y2")),
            (10, self._watch_pe(d), None),
            (11, self._wf(d.get("fpe")), None),
            (12, self._wp(d.get("turnover")), None),
            (13, self._wf(d.get("lo52"), nd), None),
            (14, self._wf(d.get("hi52"), nd), None),
            (15, self._wp(d.get("div")), d.get("div")),
            (16, self._wf(d.get("open"), nd), None),
            (17, self._wf(d.get("high"), nd), None),
            (18, self._wf(d.get("low"), nd), None),
        ]
        for col, text, tone in cells:
            it = QTableWidgetItem(str(text))
            it.setTextAlignment((Qt.AlignLeft if col in (0, 1) else Qt.AlignRight) | Qt.AlignVCenter)
            if isinstance(tone, (int, float)):
                it.setForeground(QColor(UP_COLOR if tone >= 0 else DOWN_COLOR))
            tbl.setItem(i, col, it)
        held = getattr(self, "_watch_held", {}) or {}
        if code in held:
            sh = held.get(code)
            it0 = tbl.item(i, 0)
            if it0 is not None:
                it0.setBackground(QColor("#EAF3E3"))
                _a = (getattr(self, "_watch_avg", {}) or {}).get(code)
                it0.setToolTip("当前持仓 %s 股%s" % (
                    (("%g" % sh) if isinstance(sh, (int, float)) else "—"),
                    ("　均价 %s" % self._wf(_a, 3)) if isinstance(_a, (int, float)) and _a > 0 else ""))

    def _watch_pe(self, d):
        """ETF 没有市盈率，亏损股也没有，直接标出来，别留空白"""
        if d.get("pe") is not None:
            return self._wf(d.get("pe"))
        if (d.get("type") or "") == "ETF":
            return "ETF"
        eps = d.get("eps")
        if isinstance(eps, (int, float)) and eps < 0:
            return "亏损"
        return "—"

    def _watch_one(self, code, d):
        if not d:
            return
        self._watch_live = getattr(self, "_watch_live", {})
        self._watch_live[code] = d
        i = self._watch_rows.get(code)
        if i is None:
            self._watch_append_row(code, d)
        else:
            self._watch_set_row(i, code, d)

    def _watch_done(self):
        new = dict(getattr(self, "_watch_live", {}) or {})
        old = dict(self.store.data.get("watch_snapshot") or {})
        old.pop("_ts", None)
        old.pop("_time", None)
        miss = [c for c in self._watch_codes() if not (new.get(c) or {}).get("price")]
        snap = dict(old)
        snap.update({k: v for k, v in new.items() if v})
        if not snap:
            self._watch_live = {}
            return
        snap["_ts"] = time.time()
        snap["_time"] = time.strftime("%m-%d %H:%M")
        snap["_v"] = 2
        self.store.data["watch_snapshot"] = snap
        try:
            self.store.save()
        except Exception:
            pass
        self._watch_live = {}
        txt = "更新于 %s　自选 %d 只（数据来自 Yahoo Finance）" % (snap.get("_time"), len(self._watch_rows))
        if miss:
            txt += "　%d 只没抓到：%s，点「刷新数据」重试" % (len(miss), "、".join(miss[:6]))
        self.lbl_watch_sum.setText(txt)

    def _watch_edit_name(self, row, col):
        if col != 1:
            return
        code = self.tbl_watch.item(row, 0).text().strip().upper()
        cur = self.tbl_watch.item(row, 1).text()
        text, ok = QInputDialog.getText(self, "改备注", "%s 的显示名：" % code, text=cur)
        if not ok:
            return
        names = dict(self.store.data.get("watch_names") or {})
        if text.strip():
            names[code] = text.strip()
        else:
            names.pop(code, None)
        self.store.data["watch_names"] = names
        self._watch_names = names
        self.store.save()
        self.tbl_watch.setItem(row, 1, QTableWidgetItem(names.get(code) or (watchlist.CN_NAMES.get(code) if watchlist else code)))

    def _watch_add(self):
        text, ok = QInputDialog.getText(self, "添加拟加仓代码",
                                        "代码，多个用逗号/空格分隔（例：NVDA, AMD, BRK.B）：")
        if not ok or not text.strip():
            return
        raw = [x.strip().upper() for x in re.split(r"[,，;；\s]+", text) if x.strip()]
        codes = self._watch_codes()
        added = [c for c in raw if c not in codes]
        if not added:
            QMessageBox.information(self, "添加代码", "这些代码已经在自选池里了。")
            return
        wl = [str(x).strip().upper() for x in (self.store.data.get("watchlist") or []) if str(x).strip()]
        wl.extend(added)
        self.store.data["watchlist"] = wl
        self.store.save()
        self._watch_fill(self._watch_codes(), self.store.data.get("watch_snapshot") or {})
        self._watch_refresh(force=True)

    def _watch_del(self):
        rows = sorted({i.row() for i in self.tbl_watch.selectedIndexes()})
        if not rows:
            QMessageBox.information(self, "删除选中", "先在表里选中要删的行。")
            return
        drop = {self.tbl_watch.item(r, 0).text().strip().upper() for r in rows
                if self.tbl_watch.item(r, 0) is not None}
        wl = [str(x).strip().upper() for x in (self.store.data.get("watchlist") or []) if str(x).strip()]
        wl = [c for c in wl if c not in drop]
        self.store.data["watchlist"] = wl
        codes = [c for c in self._watch_codes() if c not in drop]
        snap = dict(self.store.data.get("watch_snapshot") or {})
        for c in drop:
            snap.pop(c, None)
        self.store.data["watch_snapshot"] = snap
        self.store.save()
        self._watch_fill(codes, snap)
        self.lbl_watch_sum.setText("已删除 %s，剩 %d 只" % ("、".join(sorted(drop)), len(codes)))

    def _draw_amount(self, days):
        fig = self.fig_amount
        fig.clear()
        ax = fig.add_subplot(111)
        ax.set_title("账户总体收益（金额，USD）", fontsize=10, loc="left", color="#555")
        log = self._daily_log(100000)
        if days < 100000 and log:
            cut = (datetime.date.today() - datetime.timedelta(days=days)).strftime("%Y-%m-%d")
            log = [r for r in log if r["date"] >= cut]
        if len(log) < 2:
            self.canvas_amount.draw()
            return
        xs = [datetime.date.fromisoformat(r["date"]) for r in log]
        ys = [r.get("cum", r["total"] - r.get("principal", 0)) for r in log]
        rz = [r.get("realized", 0.0) for r in log]
        ax.plot(xs, ys, color="#2d7ff9", linewidth=1.5, label="累计盈亏")
        ax.plot(xs, rz, color="#2ea44f", linewidth=1.1, linestyle="--", label="已实现（累计）")
        ax.fill_between(xs, ys, 0, where=[v >= 0 for v in ys], color="#2ea44f", alpha=0.13)
        ax.fill_between(xs, ys, 0, where=[v < 0 for v in ys], color="#e05252", alpha=0.13)
        ax.axhline(0, color="#ccc", linewidth=0.9)
        last = ys[-1]
        ax.annotate(f"{last:+,.0f}", xy=(xs[-1], last), xytext=(4, 6),
                    textcoords="offset points", fontsize=8,
                    color=UP_COLOR if last >= 0 else DOWN_COLOR)
        ax.grid(alpha=0.25, linestyle=":")
        ax.set_ylabel("USD")
        ax.legend(loc="upper left", fontsize=8, frameon=False)
        ax.tick_params(labelsize=8)
        fig.tight_layout()
        self.canvas_amount.draw()

    def _draw_transfers(self):
        """转账记录折线图：累计净入金曲线 + 每笔入/出金标记"""
        fig = self.fig_tr
        fig.clear()
        ax = fig.add_subplot(111)
        trs = sorted(self.store.transfers, key=lambda x: (x.get("date", ""), x.get("id", 0)))
        if not trs:
            ax.set_title("转账记录（暂无出入金）", fontsize=10, loc="left", color="#555")
            ax.set_xticks([])
            ax.set_yticks([])
            ax.grid(alpha=0.15, linestyle=":")
            fig.tight_layout()
            self.canvas_tr.draw()
            return
        from matplotlib import dates as mdates
        xs, ys, marks, iin, iout = [], [], [], 0.0, 0.0
        cur = 0.0
        for r in trs:
            amt = float(r.get("amount") or 0)
            up = (r.get("direction") == "转入")
            cur += amt if up else -amt
            if up:
                iin += amt
            else:
                iout += amt
            try:
                _d = datetime.date.fromisoformat(str(r.get("date") or "")[:10])
            except Exception:
                _d = None
            xs.append(_d)
            ys.append(cur)
            marks.append(up)
        if any(x is None for x in xs):
            xs = list(range(len(trs)))
        ax.plot(xs, ys, color="#2d7ff9", linewidth=1.6, zorder=2)
        ax.fill_between(xs, ys, 0, color="#2d7ff9", alpha=0.10, zorder=1)
        for x, y, up in zip(xs, ys, marks):
            ax.scatter([x], [y], marker=("^" if up else "v"), s=32, zorder=3,
                       color=(UP_COLOR if up else DOWN_COLOR),
                       edgecolors="white", linewidths=0.5)
        ax.axhline(0, color="#ccc", linewidth=0.9)
        if isinstance(xs[0], datetime.date):
            ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=9))
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%y-%m"))
        else:
            step = max(1, len(xs) // 8)
            ticks = list(range(0, len(xs), step))
            if ticks[-1] != len(xs) - 1:
                ticks.append(len(xs) - 1)
            ax.set_xticks(ticks)
            ax.set_xticklabels([str(trs[i].get("date") or "")[5:] for i in ticks], fontsize=7.5)
        ax.set_title("出入金累计（净入金）　入金 %s ／ 出金 %s ／ 净 %s　共 %d 笔"
                     % (fmt_money(iin, 0), fmt_money(iout, 0), fmt_money(cur, 0), len(trs)),
                     fontsize=10, loc="left", color="#555")
        ax.annotate("%s" % fmt_money(cur, 0), xy=(xs[-1], cur), xytext=(4, 6),
                    textcoords="offset points", fontsize=8, color="#2d7ff9")
        ax.set_ylabel("累计净入金(USD)", fontsize=8)
        ax.grid(alpha=0.25, linestyle=":")
        ax.tick_params(labelsize=8)
        ax.margins(x=0.02)
        fig.tight_layout()
        self.canvas_tr.draw()

    def _draw_pie(self):
        fig = self.fig_pie
        fig.clear()
        ax = fig.add_subplot(111)
        rows = sorted(self._spot_rows(), key=lambda r: -r["value"])
        if not rows:
            ax.set_title("持仓占比（无持仓）", fontsize=10, loc="left", color="#555")
            self.canvas_pie.draw()
            return
        mv = sum(r["value"] for r in rows)
        cash = cash_on(self.store.data)
        total = mv + cash
        head, rest = rows[:10], rows[10:]
        vals = [r["value"] for r in head]
        labs = [f"{r['name'] or r['code']}" for r in head]
        if rest:
            vals.append(sum(r["value"] for r in rest))
            labs.append(f"其他{len(rest)}只")
        colors = ["#2d7ff9", "#2ea44f", "#e0a526", "#8e6cf0", "#e05252",
                  "#22b8cf", "#f783ac", "#94a3b8", "#a9e34b", "#ff922b", "#c9d3e0"]
        wedges, _t = ax.pie(vals, colors=colors[:len(vals)], startangle=90,
                            counterclock=False,
                            wedgeprops={"linewidth": 1.2, "edgecolor": "white"})
        for w, v in zip(wedges, vals):
            pct = v / mv * 100 if mv else 0
            if pct < 8:
                continue
            ang = (w.theta1 + w.theta2) / 2
            x = 0.68 * math.cos(math.radians(ang))
            y = 0.62 * math.sin(math.radians(ang))
            ax.text(x, y, f"{pct:.1f}%", ha="center", va="center", fontsize=7.5,
                    color="white", fontweight="bold")
        ax.set_title(f"持仓占比（市值 ${mv:,.0f} ／ 仓位 {mv / total * 100 if total else 0:.1f}%）",
                     fontsize=9.5, loc="left", color="#555")
        ax.legend(wedges, [f"{l}  {v / mv * 100:.1f}%" for l, v in zip(labs, vals)],
                  loc="center left", bbox_to_anchor=(1.0, 0.5), fontsize=7, frameon=False)
        ax.set_aspect("equal")
        fig.tight_layout()
        self.canvas_pie.draw()

    def _fill_pie_table(self):
        rows = sorted(self._spot_rows(), key=lambda r: -r["value"])
        mv = sum(r["value"] for r in rows)
        cash = cash_on(self.store.data)
        total = mv + cash
        rz = self._realized_by_code()
        tbl = self.tbl_pie
        tbl.setSortingEnabled(False)
        tbl.setRowCount(len(rows) + 1)
        for i, r in enumerate(rows):
            cum = (r["price"] - r["avg"]) * r["shares"] + rz.get(r["code"], 0.0)
            self._cell(tbl, i, 0, f"{r['name']}（{r['code']}）", align_left=True)
            self._cell(tbl, i, 1, f"{r['value']:,.2f}")
            self._cell(tbl, i, 2, f"{r['value'] / total * 100:.2f}%" if total else "—")
            self._cell(tbl, i, 3, f"{cum:+,.2f}", color=pnl_color(cum))
        i = len(rows)
        self._cell(tbl, i, 0, "现金（未投资）", align_left=True, bold=True)
        self._cell(tbl, i, 1, f"{cash:,.2f}", bold=True)
        self._cell(tbl, i, 2, f"{cash / total * 100:.2f}%" if total else "—", bold=True)
        self._cell(tbl, i, 3, "—", bold=True)
        for r_i in range(tbl.rowCount()):
            tbl.setRowHeight(r_i, 26)

    def _fill_stock_pl(self):
        spot = {r["code"]: r for r in self._spot_rows()}
        rz = self._realized_by_code()
        codes = sorted(set(spot) | {c for c, v in rz.items() if abs(v) > 0.005})
        rows = []
        for code in codes:
            s = spot.get(code)
            locked = rz.get(code, 0.0)
            if s:
                fl = (s["price"] - s["avg"]) * s["shares"]
                rows.append({"code": code, "name": s["name"], "shares": s["shares"],
                             "avg": s["avg"], "price": s["price"], "value": s["value"],
                             "fl": fl, "locked": locked, "cum": fl + locked})
            else:
                name = next((t.get("name") for t in self.store.txs
                             if (t.get("code") or "").upper() == code), code)
                rows.append({"code": code, "name": name, "shares": 0.0, "avg": 0.0,
                             "price": 0.0, "value": 0.0, "fl": 0.0, "locked": locked,
                             "cum": locked})
        rows.sort(key=lambda r: -r["cum"])
        tbl = self.tbl_stock_pl
        tbl.setSortingEnabled(False)
        tbl.setRowCount(len(rows) + 1)
        for i, r in enumerate(rows):
            cleared = r["shares"] <= 1e-9
            self._cell(tbl, i, 0, f"{r['name']}（{r['code']}）" + ("  已清仓" if cleared else ""),
                       align_left=True)
            self._cell(tbl, i, 1, "—" if cleared else f"{r['shares']:,.4g}".rstrip("0").rstrip("."))
            self._cell(tbl, i, 2, "—" if cleared else f"{r['avg']:,.2f}")
            self._cell(tbl, i, 3, "—" if cleared else f"{r['price']:,.2f}")
            self._cell(tbl, i, 4, "—" if cleared else f"{r['value']:,.2f}")
            self._cell(tbl, i, 5, "—" if cleared else f"{r['fl']:+,.2f}",
                       color=pnl_color(r["fl"]))
            locked_txt = f"{r['locked']:+,.2f}" if abs(r["locked"]) > 0.005 else "—"
            self._cell(tbl, i, 6, locked_txt, color=pnl_color(r["locked"]))
            self._cell(tbl, i, 7, f"{r['cum']:+,.2f}", color=pnl_color(r["cum"]), bold=True)
        i = len(rows)
        t_fl = sum(r["fl"] for r in rows)
        t_lk = sum(r["locked"] for r in rows)
        t_cum = sum(r["cum"] for r in rows)
        self._cell(tbl, i, 0, f"合计（{len(rows)} 只）", align_left=True, bold=True)
        self._cell(tbl, i, 1, "", bold=True)
        self._cell(tbl, i, 2, "", bold=True)
        self._cell(tbl, i, 3, "", bold=True)
        self._cell(tbl, i, 4, f"{sum(r['value'] for r in rows):,.2f}", bold=True)
        self._cell(tbl, i, 5, f"{t_fl:+,.2f}", color=pnl_color(t_fl), bold=True)
        self._cell(tbl, i, 6, f"{t_lk:+,.2f}", color=pnl_color(t_lk), bold=True)
        self._cell(tbl, i, 7, f"{t_cum:+,.2f}", color=pnl_color(t_cum), bold=True)
        self.lbl_stock_pl_sum.setText(
            f"个股累计收益汇总（浮动 {t_fl:+,.2f} + 已锁定 {t_lk:+,.2f} = {t_cum:+,.2f}，"
            f"共 {len(rows)} 只，含已清仓）")
        # 表高跟着行数走，最多 620px；超出时表内滚动，表头始终可见
        rh = 26
        for r_i in range(tbl.rowCount()):
            tbl.setRowHeight(r_i, rh)
        full = tbl.horizontalHeader().height() + rh * tbl.rowCount() + 8
        tbl.setFixedHeight(min(full, 620))

    # ---- 每日盈亏日记
    def _daily_log(self, days=100000):
        key = (days, len(self.store.txs), len(self.store.transfers),
               self.store.data.get("cash_calibration", {}).get("date"),
               max((max(c) for c in self.store.data["daily_closes"].values() if c), default=""),
               len(self.store.data.get("daily_hl") or {}),
               (self.store.data.get("intraday") or {}).get("date"),
               round((self.store.data.get("intraday") or {}).get("hi") or 0, 2),
               round((self.store.data.get("intraday") or {}).get("lo") or 0, 2),
               round((getattr(self, "_live", None) or {}).get("total") or 0, 2))
        if getattr(self, "_pnl_key", None) == key and getattr(self, "_pnl_log", None):
            return self._pnl_log
        dates, values = self._portfolio_series(days)
        flow = defaultdict(float)
        for t in self.store.transfers:
            amt = float(t.get("amount") or 0)
            flow[t.get("date", "")] += amt if t.get("direction") == "转入" else -amt

        # 逐日推进持仓状态，算「已实现盈亏（累计）」与「浮动盈亏（当日）」
        by_date = defaultdict(list)
        for t in sorted(self.store.txs, key=lambda x: (x.get("date", ""), x.get("id", 0))):
            by_date[t.get("date", "")].append(t)
        closes_sorted = {}
        for code, m_ in (self.store.data["daily_closes"] or {}).items():
            keys = sorted(k for k, v in m_.items() if v)
            closes_sorted[code.upper()] = (keys, m_)
        hl_sorted = {}
        for code, m_ in (self.store.data.get("daily_hl") or {}).items():
            keys = sorted(k for k, v in m_.items() if v)
            hl_sorted[code.upper()] = (keys, m_)

        def price_on(code, ds):
            item = closes_sorted.get(code)
            if not item:
                return None
            keys, mp = item
            idx = bisect.bisect_right(keys, ds) - 1
            if idx < 0:
                return None
            return float(mp[keys[idx]])

        def hl_on(code, ds):
            """当天该股的最高/最低价（找不到就返回 None）"""
            item = hl_sorted.get(code)
            if not item:
                return None
            keys, mp = item
            idx = bisect.bisect_right(keys, ds) - 1
            if idx < 0 or keys[idx] != ds:
                return None
            v = mp[keys[idx]]
            try:
                return float(v[0]), float(v[1])
            except Exception:
                return None

        st = {}          # code -> [shares, avg_cost]
        realized = 0.0   # 累计已实现（卖出盈亏 + 分红）
        d0 = datetime.date.fromisoformat(dates[0].strftime("%Y-%m-%d")) if dates else None
        log = []
        prev = None
        applied = ""     # 已应用到哪一天
        for d, v in zip(dates, values):
            ds = d.strftime("%Y-%m-%d")
            for t in by_date.get(ds, []):
                code = (t.get("code") or "").upper()
                q = float(t.get("qty") or 0)
                amt = float(t.get("amount") or 0)
                o = st.setdefault(code, [0.0, 0.0])
                if t.get("type") == "买入":
                    if q > 0:
                        o[1] = (o[1] * o[0] + amt) / (o[0] + q)
                        o[0] += q
                elif t.get("type") == "卖出":
                    realized += (float(t.get("price") or 0) - o[1]) * q
                    o[0] -= q
                else:
                    realized += amt
            applied = ds
            floating = 0.0
            up_side = 0.0     # 各股按当日最高价算，比收盘多出来的市值
            down_side = 0.0   # 各股按当日最低价算，比收盘少掉的市值
            for code, (sh, avg) in st.items():
                if sh <= 1e-9:
                    continue
                pr_c = price_on(code, ds)
                if pr_c is None:
                    continue
                floating += (pr_c - avg) * sh
                hl = hl_on(code, ds)
                if hl and pr_c > 0:
                    up_side += (max(hl[0], pr_c) - pr_c) * sh
                    down_side += (min(hl[1], pr_c) - pr_c) * sh
            # 日盈亏要剔除银证转入/转出，否则入金会被算成“赚”
            pnl = 0.0 if prev is None else (v - prev - flow.get(ds, 0.0))
            pct = 0.0 if not prev else pnl / prev * 100
            pr = principal_on(self.store.data, ds)
            cum = v - pr
            log.append({"date": ds, "total": v, "pnl": pnl, "pct": pct,
                        "realized": realized, "float": floating,
                        "hi": pnl + up_side, "lo": pnl + down_side,
                        "est": True,
                        "principal": pr, "cum": cum,
                        "cum_pct": (cum / pr * 100 if pr else 0.0)})
            prev = v

        # 今日实时行：当日收盘还没落地时，用最新价补一条（区间取盘中实时采样的最高/最低）
        today = session_date_str()
        it = self.store.data.get("intraday") or {}
        live = getattr(self, "_live", None)
        # 序列尾部可能出现“今天收盘价还没落地”的空行（盈亏 0、无区间），先剔掉
        while (log and log[-1]["date"] > today and abs(log[-1]["pnl"]) < 0.005
               and abs(log[-1].get("hi", 0) - log[-1].get("lo", 0)) < 0.01):
            log.pop()
        if log and it.get("date") == today and int(it.get("samples") or 0) >= 1:
            base = log[-2]["total"] if len(log) > 1 else log[-1]["total"]
            fl = flow.get(today, 0.0)
            if log[-1]["date"] == today:
                # 当天的日线已经有了（盘中就返回当日 bar），把实时采样并进区间一起取极值
                log[-1]["hi"] = max(log[-1].get("hi", log[-1]["pnl"]), (it.get("hi") or 0) - base - fl)
                log[-1]["lo"] = min(log[-1].get("lo", log[-1]["pnl"]), (it.get("lo") or 0) - base - fl)
                log[-1]["live"] = True
            elif log[-1]["date"] < today and live and live.get("date") == today:
                pnl = live["total"] - base - fl
                pr = principal_on(self.store.data, today)
                cum = live["total"] - pr
                log.append({"date": today, "total": live["total"], "pnl": pnl,
                            "pct": (pnl / base * 100) if base else 0.0,
                            "realized": log[-1]["realized"], "float": live.get("float", 0.0),
                            "hi": max(pnl, (it.get("hi") or 0) - base - fl),
                            "lo": min(pnl, (it.get("lo") or 0) - base - fl),
                            "est": False, "live": True,
                            "principal": pr, "cum": cum,
                            "cum_pct": (cum / pr * 100 if pr else 0.0)})
        self._pnl_key, self._pnl_log = key, log
        if not log:          # 空数据（新机 / 目录里没有 json）时直接返回，别越界
            return log
        # 只保留用得到的口径，顺手写进数据文件做长期日记
        snap = {r["date"]: {"total": round(r["total"], 2),
                            "pnl": round(r["pnl"], 2),
                            "pct": round(r["pct"], 4),
                            "realized": round(r["realized"], 2),
                            "float": round(r["float"], 2)} for r in log}
        old = self.store.data.get("daily_log") or {}
        last_key = log[-1]["date"]
        if len(old) != len(snap) or old.get(last_key) != snap[last_key]:
            self.store.data["daily_log"] = snap
            try:
                self.store.save()
            except Exception:
                traceback.print_exc()
        return log

    def _code_name(self, code):
        for t in reversed(self.store.txs):
            if (t.get("code") or "").upper() == code:
                return t.get("name") or code
        return code

    def _day_note(self, r):
        """用当天各股价格变动×持股数，归纳账户涨跌的主因/次因/逆势"""
        d = r["date"]
        live = bool(r.get("live"))
        shares = positions_on(self.store.txs, d)
        closes = self.store.data.get("daily_closes") or {}
        items = []
        for code, sh in shares.items():
            cm = closes.get(code) or {}
            if live and self.quotes.get(code):
                price, base = self.quotes[code]
            else:
                price = cm.get(d)
                prev_keys = [k for k in cm if k < d]
                base = cm[max(prev_keys)] if prev_keys else None
            if not price or not base:
                continue
            items.append(((price - base) * sh, (price / base - 1) * 100, code))
        manual = (self.store.data.get("daily_notes") or {}).get(d) or ""
        if live and abs(r["pnl"]) < 0.005:
            tip = "今日未开盘／休市，暂无盈亏归因"
            return f"{manual}｜{tip}" if manual else tip
        if not items:
            return manual
        items.sort(key=lambda x: x[0])
        up = r["pnl"] >= 0
        head = items[-1] if up else items[0]
        parts = [f"主因 {self._code_name(head[2])} {head[1]:+.1f}%（{fmt_signed(head[0])}）"]
        rest = items[:-1] if up else items[1:]
        if rest:
            second = rest[-1] if up else rest[0]
            if abs(second[0]) >= max(abs(head[0]) * 0.25, 50):
                parts.append(f"次因 {self._code_name(second[2])} {second[1]:+.1f}%（{fmt_signed(second[0])}）")
        opp = items[0] if up else items[-1]
        if (opp[0] < 0) if up else (opp[0] > 0):
            if abs(opp[0]) >= max(abs(head[0]) * 0.3, 100):
                parts.append(f"逆势 {self._code_name(opp[2])} {opp[1]:+.1f}%（{fmt_signed(opp[0])}）")
        text = "；".join(parts)
        return f"{manual}｜{text}" if manual else text

    def _edit_day_note(self, row, col):
        """双击备注列补写新闻原因，存在 daily_notes[日期] 里"""
        if col != 2:
            return
        it = self.tbl_pnl.item(row, 0)
        if it is None:
            return
        d = it.text().replace(" 今日", "").strip()
        if not d:
            return
        old = (self.store.data.get("daily_notes") or {}).get(d, "")
        text, ok = QInputDialog.getText(self, "补充备注", f"{d} 的备注（新闻原因，留空则只显示自动归因）：", text=old)
        if not ok:
            return
        notes = self.store.data.setdefault("daily_notes", {})
        if text.strip():
            notes[d] = text.strip()
        else:
            notes.pop(d, None)
        self.store.save()
        self._draw_daily(self._pnl_days if hasattr(self, "_pnl_days") else 91, None)

    def _draw_daily(self, days=91, name="3月"):
        self._pnl_days = days
        if name and getattr(self, "pnl_buttons", None):
            for n, b in self.pnl_buttons.items():
                b.setChecked(n == name)
        try:
            log = self._daily_log(100000)
            last_close_date = max((max(c) for c in self.store.data["daily_closes"].values() if c), default="")
            sel = [r for r in (log[-days:] if days < 100000 else log)
                   if datetime.date.fromisoformat(r["date"]).weekday() < 5]
            # 今天收盘价还没落地时，序列尾部会补出“盈亏为 0”的空行，去掉
            sel = [r for r in sel if not (r["date"] > last_close_date and abs(r["pnl"]) < 0.005
                                          and abs(r.get("hi", 0) - r.get("lo", 0)) < 0.01)]
            # 没有交易也没有价格变动的日子（美股休市）不进去噪后的日记
            busy = {t.get("date") for t in self.store.txs} | {x.get("date") for x in self.store.transfers}
            if sel:
                last_date = sel[-1]["date"]
                sel = [r for r in sel
                       if r["pnl"] != 0 or (r.get("hi", 0) - r.get("lo", 0)) > 0.01
                       or r["date"] in busy or r["date"] == last_date]
            if not sel:
                self.canvas_pnl.draw()
                return
            tbl = self.tbl_pnl
            tbl.blockSignals(True)
            tbl.setRowCount(0)
            rows = list(reversed(sel))
            shown = rows[:400]
            for r in shown:
                i = tbl.rowCount()
                tbl.insertRow(i)
                hi, lo = r.get("hi", r["pnl"]), r.get("lo", r["pnl"])
                dlabel = r["date"] + (" 今日" if r.get("live") else "")
                note = self._day_note(r)
                vals = [dlabel, fmt_signed(r["pnl"]), note, fmt_signed(hi), fmt_signed(lo),
                        f"{r['pct']:+.2f}%", fmt_money(r["total"]), fmt_signed(r["realized"]),
                        fmt_signed(r["float"]), fmt_signed(r["cum"]), f"{r['cum_pct']:+.2f}%"]
                for col, text in enumerate(vals):
                    it = QTableWidgetItem(str(text))
                    if col == 2:
                        it.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                        it.setForeground(QColor(THEME["note"]))
                        it.setToolTip(note or "无当日持仓变动可归因")
                    elif col:
                        it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    if col in (1, 5):
                        it.setForeground(QColor(UP_COLOR if r["pnl"] >= 0 else DOWN_COLOR))
                    if col == 3:
                        it.setForeground(QColor(UP_COLOR if hi >= 0 else DOWN_COLOR))
                    if col == 4:
                        it.setForeground(QColor(UP_COLOR if lo >= 0 else DOWN_COLOR))
                    if col == 7:
                        it.setForeground(QColor(UP_COLOR if r["realized"] >= 0 else DOWN_COLOR))
                    if col == 8:
                        it.setForeground(QColor(UP_COLOR if r["float"] >= 0 else DOWN_COLOR))
                    if col == 9:
                        it.setForeground(QColor(UP_COLOR if r["cum"] >= 0 else DOWN_COLOR))
                    if r.get("live") and col == 0:
                        it.setForeground(QColor("#3b6fd4"))
                    tbl.setItem(i, col, it)
                tbl.setRowHeight(i, 26)
            tbl.blockSignals(False)
            # 表体高度跟着行数走，最多留 15 行的高，其余给表内滚动
            tbl.setMinimumHeight(40 + min(max(len(shown), 1), 15) * 26)
            hh = tbl.horizontalHeader()
            hh.setSectionResizeMode(0, QHeaderView.Fixed)
            hh.setSectionResizeMode(2, QHeaderView.Stretch)
            hh.setSectionResizeMode(11, QHeaderView.Fixed)
            for col, wd in ((0, 132), (1, 112), (3, 112), (4, 112), (5, 92), (6, 112),
                            (7, 120), (8, 120), (9, 118), (10, 100), (11, 10)):
                tbl.setColumnWidth(col, wd)

            # 区间统计
            wins = [r for r in sel if r["pnl"] > 0]
            losses = [r for r in sel if r["pnl"] < 0]
            total_pnl = sum(r["pnl"] for r in sel)
            base = sel[-1]["total"]
            total_pct = total_pnl / base * 100 if base else 0.0
            best = max(sel, key=lambda r: r["pnl"])
            worst = min(sel, key=lambda r: r["pnl"])
            peak = max(sel, key=lambda r: r.get("hi", r["pnl"]))
            trough = min(sel, key=lambda r: r.get("lo", r["pnl"]))
            widest = max(sel, key=lambda r: r.get("hi", r["pnl"]) - r.get("lo", r["pnl"]))
            txt = (f"区间 {sel[0]['date']} ~ {sel[-1]['date']}　累计 {fmt_signed(total_pnl)} "
                   f"（占当前总资产 {total_pct:+.2f}%）　上涨 {len(wins)} 天 / 下跌 {len(losses)} 天　"
                   f"最好 {best['date']} {fmt_signed(best['pnl'])}　最差 {worst['date']} {fmt_signed(worst['pnl'])}　"
                   f"| 单日最高浮盈 {peak['date']} {fmt_signed(peak.get('hi', peak['pnl']))}　"
                   f"单日最大浮亏 {trough['date']} {fmt_signed(trough.get('lo', trough['pnl']))}　"
                   f"最大振幅 {widest['date']} {fmt_money(widest.get('hi', 0) - widest.get('lo', 0))}")
            if len(shown) < len(rows):
                txt += f"　（表内最近 {len(shown)} 天）"
            self.lbl_pnl_sum.setText(txt)
            self.lbl_pnl_sum.setToolTip(
                "当日盈亏范围：最高＝当天盘中最大浮盈，最低＝当天最大浮亏。\n"
                "今天按实时行情每分钟采样；历史日按各持仓当日最高/最低价合计推算，是区间的上界/下界。")

            fig = self.fig_pnl
            fig.clear()
            ax = fig.add_subplot(111)
            ax.set_title("每日盈亏与当日盈亏范围（美元，涨绿跌红；灰线＝当日最高浮盈→最大浮亏）",
                         fontsize=10, loc="left", color="#555")
            xs = list(range(len(sel)))
            ys = [r["pnl"] for r in sel]
            colors = [UP_COLOR if y >= 0 else DOWN_COLOR for y in ys]
            ax.vlines(xs, [r.get("lo", r["pnl"]) for r in sel], [r.get("hi", r["pnl"]) for r in sel],
                      color="#c9d3e0", lw=2.4, zorder=0)
            ax.bar(xs, ys, color=colors, width=0.8, zorder=2)
            ax.axhline(0, color="#999", lw=0.8)
            ax.grid(alpha=0.2, linestyle=":")
            ax.tick_params(labelsize=8)
            ax.set_ylabel("日盈亏($)", fontsize=8)
            step = max(1, len(sel) // 8)
            ax.set_xticks(xs[::step])
            ax.set_xticklabels([sel[i]["date"][5:] for i in xs[::step]], fontsize=8)
            ax2 = ax.twinx()
            ax2.plot(xs, [r["pct"] for r in sel], color="#3b6fd4", lw=1.1)
            ax2.axhline(0, color="#bcd", lw=0.6, ls="--")
            ax2.tick_params(labelsize=8, colors="#3b6fd4")
            from matplotlib.patches import Patch
            from matplotlib.lines import Line2D
            ax.legend(handles=[Patch(color=UP_COLOR, label="当日盈亏($)"),
                               Line2D([0], [0], color="#c9d3e0", lw=2.4, label="当日盈亏范围(最高→最低)"),
                               Line2D([0], [0], color="#3b6fd4", lw=1.2, label="占总资产%(右轴)")],
                      loc="upper left", fontsize=8, frameon=False)
            fig.tight_layout()
            self.canvas_pnl.draw()

            # 第二张：已实现 / 浮动 / 累计盈亏
            f2 = self.fig_pnl2
            f2.clear()
            bx = f2.add_subplot(111)
            bx.set_title("已实现盈亏、浮动盈亏与累计盈亏（美元）", fontsize=10, loc="left", color="#555")
            bx.plot(xs, [r["realized"] for r in sel], color="#c98a00", lw=1.3, label="已实现盈亏(累计)")
            bx.plot(xs, [r["float"] for r in sel], color="#8e44ad", lw=1.3, label="浮动盈亏(当日)")
            bx.plot(xs, [r["cum"] for r in sel], color="#555", lw=1.0, ls="--", label="累计盈亏")
            bx.axhline(0, color="#999", lw=0.8)
            bx.grid(alpha=0.2, linestyle=":")
            bx.tick_params(labelsize=8)
            bx.set_xticks(xs[::step])
            bx.set_xticklabels([sel[i]["date"][5:] for i in xs[::step]], fontsize=8)
            bx.legend(loc="lower left", fontsize=8, frameon=False, ncol=3)
            f2.tight_layout()
            self.canvas_pnl2.draw()
        except Exception:
            traceback.print_exc()


# ---------------------------------------------------------------- 自检 / 截图
def selftest():
    store = Store(data_path())
    pos = compute_positions(store.txs)
    quotes = {}
    ps = PriceService(store)
    mv = fl = 0.0
    for code, p in sorted(pos.items(), key=lambda kv: -kv[1]["shares"]):
        price, prev = ps.fetch_quote(code) or (None, None)
        if price is None:
            closes = store.data["daily_closes"].get(code) or {}
            price = closes[max(closes)] if closes else p["avg_cost"]
            prev = price
        quotes[code] = (price, prev)
        mv += price * p["shares"]
        fl += (price - p["avg_cost"]) * p["shares"]
    cash = cash_on(store.data)
    principal = principal_on(store.data)
    print(f"持仓 {len(pos)} 只  交易 {len(store.txs)} 笔  转账 {len(store.transfers)} 条")
    print(f"市值 {mv:,.2f}  现金 {cash:,.2f}  总资产 {mv+cash:,.2f}  本金 {principal:,.2f}  累计 {mv+cash-principal:,.2f}")
    print(f"浮动 {fl:,.2f}")
    # 盘前/盘后核对
    try:
        pp = ps.fetch_prepost(list(quotes.keys()))
        pnl_pre = pnl_post = base_pre = base_post = 0.0
        for code, p in pos.items():
            v = pp.get(code) or {}
            pre, reg, post, prev = v.get("pre"), v.get("reg"), v.get("post"), v.get("prev")
            if pre and prev:
                pnl_pre += (pre - prev) * p["shares"]
                base_pre += prev * p["shares"]
            if post and reg:
                pnl_post += (post - reg) * p["shares"]
                base_post += reg * p["shares"]
        print(f"盘前 {pnl_pre:+,.2f} ({pnl_pre/base_pre*100 if base_pre else 0:+.2f}%)  "
              f"盘后 {pnl_post:+,.2f} ({pnl_post/base_post*100 if base_post else 0:+.2f}%)  "
              f"覆盖 {len(pp)}/{len(pos)} 只")
        day = next((v.get("day") for v in pp.values() if v.get("day")), "")
        print(f"盘前盘后数据日 {day}")
    except Exception:
        traceback.print_exc()


def main():
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei", 9))
    apply_theme(app)
    win = MainWindow()
    win.show()

    if "--mobile" in sys.argv:
        i = sys.argv.index("--mobile")
        out = sys.argv[i + 1] if i + 1 < len(sys.argv) else os.path.join(app_dir(), "手机版_美股跟踪.html")
        import mobile_export
        win.refresh_wait()               # 导出前先同步刷一次实时行情
        mobile_export.build(win.store, getattr(win, "quotes", {}) or {}, win._daily_log(), out)
        print("[mobile]", out, os.path.getsize(out))
        return

    shot = None
    if "--shot" in sys.argv:
        i = sys.argv.index("--shot")
        if i + 1 < len(sys.argv):
            shot = sys.argv[i + 1]
    if shot:
        win.refresh_wait(25)             # 截图前先同步刷一次行情+盘前盘后，保证顶栏是真实数值
        os.makedirs(shot, exist_ok=True)
        state = {"i": 0}

        def grab_next():
            n = win.tabs.count()
            if state["i"] >= n:
                for nm, dlg in [("买入", TxDialog(win, preset_code="NVDA", preset_type="买入")),
                                ("卖出", TxDialog(win, preset_code="GOOG", preset_type="卖出")),
                                ("除权除息", TxDialog(win, preset_code="NVDA", preset_type="除权除息")),
                                ("银证转账", TransferDialog(win)),
                                ("本金现金校准", CalibDialog(win))]:
                    dlg.show()
                    app.processEvents()
                    dlg.grab().save(os.path.join(shot, f"dlg_{nm}.png"))
                    dlg.close()
                app.quit()
                return
            idx = state["i"]
            win.tabs.setCurrentIndex(idx)
            if idx == 0:
                win._expanded_code = "GOOG"
                win.refresh_tables()
            app.processEvents()
            title = win.tabs.tabText(idx)
            if idx == 0:
                title += "_展开GOOG"
            path = os.path.join(shot, f"tab{idx}_{title}.png")
            win.grab().save(path)
            print("[shot]", path)
            if idx == 0:
                win._expanded_code = None
                win._sort_col, win._sort_desc = 7, True
                win.refresh_tables()
                app.processEvents()
                p2 = os.path.join(shot, "tab0b_按浮动盈亏降序.png")
                win.grab().save(p2)
                print("[shot]", p2)
            state["i"] += 1
            QTimer.singleShot(400, grab_next)

        QTimer.singleShot(3000, grab_next)

    sys.exit(app.exec())


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        main()