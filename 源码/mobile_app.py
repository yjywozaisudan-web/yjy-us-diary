# -*- coding: utf-8 -*-
"""
YJY 美股日记 · 手机版生成器（纯标准库，不依赖 PySide6 / matplotlib）

用法：
    python mobile_app.py 美股跟踪数据.json 手机版_美股跟踪.html
    python mobile_app.py 美股跟踪数据.json 手机版_美股跟踪.html --data-url https://xxx/data.json

桌面程序（mobile_export.build）也会调用这里，保证两边界面一致。
"""
import os
import sys
import json
import bisect
import datetime
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_FILE = os.path.join(HERE, "mobile_template.html")
DEFAULT_DATA_URL = "https://yjywozaisudan-web.github.io/yjy-us-diary/data.json"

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

UP, DOWN = "#e5342b", "#17a34a"   # 涨绿跌红：涨=绿 …（手机端统一用 CSS 变量，此常量仅供服务端提示）


def sector_of(code):
    return _CODE_SECTOR.get((code or "").upper(), "其他")


def f2(v, nd=2):
    try:
        return round(float(v or 0), nd)
    except Exception:
        return 0.0


# ---------------------------------------------------------------- 账务（与桌面端同口径）
def compute_positions(txs):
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


def stock_ledger(txs, code):
    code = (code or "").upper()
    rows, shares, avg, realized, div = [], 0.0, 0.0, 0.0, 0.0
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
        rows.append({"d": t.get("date", ""), "type": typ, "price": f2(price, 3), "qty": round(qty, 4),
                     "amt": f2(amt), "lock": f2(lock), "shares_after": round(shares, 4),
                     "avg_after": f2(avg, 3), "note": t.get("note") or "",
                     "fee": f2(t.get("fee") or 0)})
    return rows, realized, div


def positions_on(txs, date):
    out = {}
    for t in sorted(txs, key=lambda x: (x.get("date", ""), x.get("id", 0))):
        if (t.get("date") or "") > date:
            break
        code = (t.get("code") or "").upper()
        if not code:
            continue
        qty = float(t.get("qty") or 0)
        if t.get("type") == "买入":
            out[code] = out.get(code, 0.0) + qty
        elif t.get("type") == "卖出":
            out[code] = out.get(code, 0.0) - qty
    return {c: s for c, s in out.items() if s > 1e-9}


def cash_on(data, date=None):
    cal = data.get("cash_calibration") or {}
    anchor_date = cal.get("date") or date or datetime.date.today().isoformat()
    anchor_cash = float(cal.get("cash") or 0)
    date = date or datetime.date.today().isoformat()
    flows = []
    for t in data.get("transactions") or []:
        amt = float(t.get("amount") or 0)
        if t.get("type") == "买入":
            flows.append((t.get("date", ""), -amt))
        elif t.get("type") == "卖出":
            flows.append((t.get("date", ""), amt))
        elif t.get("type") == "除权除息":
            flows.append((t.get("date", ""), amt))
    for r in data.get("transfers") or []:
        amt = float(r.get("amount") or 0)
        flows.append((r.get("date", ""), amt if r.get("direction") == "转入" else -amt))
    if date >= anchor_date:
        delta = sum(a for d, a in flows if anchor_date < d <= date)
    else:
        delta = -sum(a for d, a in flows if date < d <= anchor_date)
    return anchor_cash + delta


def principal_on(data, date=None):
    total = float(data.get("principal_override") or 0)
    if not date:
        return total
    later = 0.0
    for r in data.get("transfers") or []:
        if r.get("date", "") > date:
            amt = float(r.get("amount") or 0)
            later += amt if r.get("direction") == "转入" else -amt
    return total - later


def pct_over_days(closes, price, days):
    if not closes or not price:
        return None
    keys = sorted(k for k in closes if closes.get(k))
    if len(keys) < 2:
        return None
    ref = datetime.date.fromisoformat(keys[-1])
    cutoff = (ref - datetime.timedelta(days=days)).isoformat()
    older = [k for k in keys if k <= cutoff]
    if not older:
        return None
    base = float(closes[older[-1]] or 0)
    if not base:
        return None
    return (float(price) / base - 1) * 100


# ---------------------------------------------------------------- 行情补全（Yahoo）
QUOTE_CACHE = os.path.abspath(os.path.join(HERE, "..", "行情补全缓存.json"))


def _yahoo_session():
    import urllib.request, http.cookiejar
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    op.addheaders = [("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)")]
    try:
        op.open("https://fc.yahoo.com", timeout=10).read()
    except Exception:
        pass
    try:
        crumb = op.open("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=10).read().decode()
    except Exception:
        crumb = ""
    return op, crumb


def load_quote_extras(codes, max_age=1800):
    """返回 {code: {price,pct,prev,open,high,low,hi52,lo52,pe,fpe,div,turn,y2,...}}，本地缓存 max_age 秒。"""
    import time, urllib.request, urllib.parse
    cache = {}
    try:
        with open(QUOTE_CACHE, "r", encoding="utf-8") as f:
            cache = json.load(f) or {}
    except Exception:
        cache = {}
    now = time.time()
    codes = [c for c in codes if c]
    need = [c for c in codes if now - (cache.get(c, {}).get("_ts") or 0) > max_age]
    if not need:
        return {c: cache.get(c, {}) for c in codes}

    op, crumb = _yahoo_session()
    # 1) 批量实时快照
    for i in range(0, len(need), 30):
        part = need[i:i + 30]
        ysym = [x.replace(".", "-") for x in part]
        url = ("https://query1.finance.yahoo.com/v7/finance/quote?symbols="
               + urllib.parse.quote(",".join(ysym)) + "&crumb=" + urllib.parse.quote(crumb))
        try:
            d = json.loads(op.open(url, timeout=25).read())
            for q in (d.get("quoteResponse") or {}).get("result") or []:
                c = (q.get("symbol") or "").upper().replace("-", ".")
                shares = q.get("sharesOutstanding") or 0
                vol = q.get("regularMarketVolume") or 0
                cache.setdefault(c, {}).update({
                    "price": q.get("regularMarketPrice"),
                    "pct": q.get("regularMarketChangePercent"),
                    "prev": q.get("regularMarketPreviousClose"),
                    "open": q.get("regularMarketOpen"),
                    "high": q.get("regularMarketDayHigh"),
                    "low": q.get("regularMarketDayLow"),
                    "hi52": q.get("fiftyTwoWeekHigh"),
                    "lo52": q.get("fiftyTwoWeekLow"),
                    "pe": q.get("trailingPE"),
                    "fpe": q.get("forwardPE"),
                    "div": q.get("dividendYield"),
                    "turn": (round(vol / shares * 100, 4) if shares else None),
                    "_ts": now,
                })
        except Exception:
            pass

    # 2) 两年收益（缺 y2 的才拉历史）
    for c in need:
        if cache.get(c, {}).get("y2") not in (None, ""):
            continue
        try:
            u = ("https://query1.finance.yahoo.com/v8/finance/chart/"
                 + urllib.parse.quote(c.replace(".", "-")) + "?range=5y&interval=1d")
            d = json.loads(op.open(u, timeout=25).read())
            res = (d["chart"]["result"] or [None])[0]
            ts = res["timestamp"]
            cl = res["indicators"]["quote"][0]["close"]
            pairs = [(t, v) for t, v in zip(ts, cl) if v]
            if len(pairs) > 60:
                last_t, last_c = pairs[-1]
                cut = last_t - 730 * 86400
                base = None
                for t, v in pairs:
                    if t <= cut:
                        base = v
                    else:
                        break
                if base:
                    cache.setdefault(c, {})["y2"] = round((last_c / base - 1) * 100, 2)
        except Exception:
            pass

    try:
        os.makedirs(os.path.dirname(QUOTE_CACHE), exist_ok=True)
        with open(QUOTE_CACHE, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=1)
    except Exception:
        pass
    return {c: cache.get(c, {}) for c in codes}


# ---------------------------------------------------------------- 行情兜底
def _closes(data):
    out = {}
    for code, m in (data.get("daily_closes") or {}).items():
        keys = sorted(k for k, v in (m or {}).items() if v)
        out[(code or "").upper()] = (keys, m or {})
    return out


def _hl(data):
    out = {}
    for code, m in (data.get("daily_hl") or {}).items():
        keys = sorted(k for k, v in (m or {}).items() if v)
        out[(code or "").upper()] = (keys, m or {})
    return out


def _price_at(store, code, ds):
    item = store.get(code)
    if not item:
        return None
    keys, m = item
    i = bisect.bisect_right(keys, ds) - 1
    if i < 0:
        return None
    return float(m[keys[i]])


def _hl_at(store, code, ds):
    item = store.get(code)
    if not item:
        return None
    keys, m = item
    i = bisect.bisect_right(keys, ds) - 1
    if i < 0 or keys[i] != ds:
        return None
    v = m[keys[i]]
    try:
        return float(v[0]), float(v[1])
    except Exception:
        return None


def _seg(t):
    t = (t or "").lower()
    if "pre" in t:
        return "盘前"
    if "after" in t or "post" in t:
        return "盘后"
    return "未定"


WK = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


# ---------------------------------------------------------------- 组装给手机的数据
def build_payload(data, quotes=None, log=None):
    quotes = quotes or {}
    txs = data.get("transactions") or []
    pos = compute_positions(txs)
    closes = _closes(data)
    hls = _hl(data)
    notes = data.get("daily_notes") or {}
    pp = (data.get("prepost") or {}).get("items") or {}

    # 最后交易日 / 今天的数据日期
    all_days = [keys[-1] for keys, _m in closes.values() if keys]
    session = max(all_days) if all_days else datetime.date.today().isoformat()
    today = datetime.date.today().isoformat()
    intraday = data.get("intraday") or {}

    name_of = {}
    for t in txs:
        c = (t.get("code") or "").upper()
        if c and t.get("name"):
            name_of[c] = t["name"]

    rows = []
    for code, p in pos.items():
        if p["shares"] <= 1e-9:
            continue
        keys, m = closes.get(code, ([], {}))
        price = m.get(keys[-1]) if keys else None
        prev = m.get(keys[-2]) if len(keys) > 1 else price
        if code in quotes and quotes.get(code):
            price, prev = quotes[code]
        try:
            price = float(price or 0)
        except Exception:
            price = 0.0
        prev = float(prev or price or 0)
        _r, locked, div = stock_ledger(txs, code)
        fl = (price - p["avg_cost"]) * p["shares"]
        today_pnl = (price - prev) * p["shares"]
        v = pp.get(code) or {}
        rows.append({
            "code": code, "name": name_of.get(code) or p["name"] or code,
            "price": f2(price, 3), "prev": f2(prev, 3),
            "chg": f2((price / prev - 1) * 100 if prev else 0, 2),
            "shares": round(p["shares"], 4), "avg": f2(p["avg_cost"], 3), "dil": f2(p["diluted_cost"], 3),
            "value": f2(price * p["shares"]), "fl": f2(fl), "locked": f2(locked), "div": f2(div),
            "cum": f2(fl + locked), "today": f2(today_pnl),
            "sec": sector_of(code),
            "r30": (None if pct_over_days(m, price, 30) is None else f2(pct_over_days(m, price, 30))),
            "r90": (None if pct_over_days(m, price, 90) is None else f2(pct_over_days(m, price, 90))),
            "r365": (None if pct_over_days(m, price, 365) is None else f2(pct_over_days(m, price, 365))),
            "r730": (None if pct_over_days(m, price, 730) is None else f2(pct_over_days(m, price, 730))),
            "pre": f2(v.get("pre")) if v.get("pre") else None,
            "pre_chg": (f2((v["pre"] - v["prev"]) / v["prev"] * 100)
                        if (v.get("pre") and v.get("prev")) else None),
            "post": f2(v.get("post")) if v.get("post") else None,
            "open": f2(v.get("reg")) if v.get("reg") else None,
        })
    mv = sum(r["value"] for r in rows)
    for r in rows:
        r["weight"] = f2(r["value"] / mv * 100 if mv else 0)
    rows.sort(key=lambda r: -r["value"])

    cash = cash_on(data, session)
    principal = principal_on(data, session)
    float_pnl = sum(r["fl"] for r in rows)
    realized = 0.0
    for code in {(t.get("code") or "").upper() for t in txs if t.get("code")}:
        realized += stock_ledger(txs, code)[1]
    total = mv + cash
    cum = total - principal
    today_pnl = sum(r["today"] for r in rows)

    # 盘前 / 盘后
    pre_pnl = post_pnl = 0.0
    n_pre = n_post = 0
    pp_day = ""
    for code, p in pos.items():
        v = pp.get(code) or {}
        pre, reg, post, prev = v.get("pre"), v.get("reg"), v.get("post"), v.get("prev")
        if pre and prev:
            pre_pnl += (pre - prev) * p["shares"]
            n_pre += 1
        if post and reg:
            post_pnl += (post - reg) * p["shares"]
            n_post += 1
        if v.get("day") and not pp_day:
            pp_day = v["day"]

    # ---- 每日盈亏
    raw = data.get("daily_log") or {}
    items = []
    if isinstance(raw, dict):
        for d, r in sorted(raw.items()):
            items.append({"d": d, "total": f2(r.get("total")), "pnl": f2(r.get("pnl")),
                          "pct": f2(r.get("pct"), 4), "real": f2(r.get("realized")),
                          "float": f2(r.get("float"))})
    elif isinstance(raw, list):
        for r in raw:
            items.append({"d": r.get("date") or r.get("d"), "total": f2(r.get("total")),
                          "pnl": f2(r.get("pnl")), "pct": f2(r.get("pct"), 4),
                          "real": f2(r.get("realized")), "float": f2(r.get("float"))})
    by_date = defaultdict(list)
    for t in sorted(txs, key=lambda x: (x.get("date", ""), x.get("id", 0))):
        by_date[t.get("date", "")].append(t)
    flow = defaultdict(float)
    for r in data.get("transfers") or []:
        amt = float(r.get("amount") or 0)
        flow[r.get("date", "")] += amt if r.get("direction") == "转入" else -amt

    prev_total = None
    for it in items:
        d = it["d"]
        pr = principal_on(data, d)
        it["cum"] = f2(it["total"] - pr)
        it["cum_pct"] = f2((it["total"] - pr) / pr * 100 if pr else 0, 2)
        it["principal"] = f2(pr)
        # 当日区间：按各持仓当天最高/最低价推
        sh = positions_on(txs, d)
        up = down = 0.0
        for code, n in sh.items():
            pc = _price_at(closes, code, d)
            hl = _hl_at(hls, code, d)
            if pc and hl:
                up += (max(hl[0], pc) - pc) * n
                down += (min(hl[1], pc) - pc) * n
        it["hi"] = f2(it["pnl"] + up)
        it["lo"] = f2(it["pnl"] + down)
        # 涨跌归因
        manual = notes.get(d) or ""
        parts = []
        if abs(it["pnl"]) >= 0.005:
            contrib = []
            for code, n in sh.items():
                pc = _price_at(closes, code, d)
                keys, m = closes.get(code, ([], {}))
                prevs = [k for k in keys if k < d]
                if not pc or not prevs:
                    continue
                base = float(m[max(prevs)] or 0)
                if not base:
                    continue
                contrib.append(((pc - base) * n, (pc / base - 1) * 100, name_of.get(code) or code))
            if contrib:
                contrib.sort(key=lambda x: x[0])
                up_side = it["pnl"] >= 0
                head = contrib[-1] if up_side else contrib[0]
                parts.append("主因 %s %+.1f%%" % (head[2], head[1]))
                rest = contrib[:-1] if up_side else contrib[1:]
                if rest:
                    sec = rest[-1] if up_side else rest[0]
                    if abs(sec[0]) >= max(abs(head[0]) * 0.25, 50):
                        parts.append("次因 %s %+.1f%%" % (sec[2], sec[1]))
                opp = contrib[0] if up_side else contrib[-1]
                if (opp[0] < 0) if up_side else (opp[0] > 0):
                    if abs(opp[0]) >= max(abs(head[0]) * 0.3, 100):
                        parts.append("逆势 %s %+.1f%%" % (opp[2], opp[1]))
        it["note"] = (manual + "｜" if manual else "") + "；".join(parts) if parts else manual
        prev_total = it["total"]

    # 盘中实时补今天
    if intraday.get("date") == session and int(intraday.get("samples") or 0) >= 1 and items:
        last = items[-1]
        if last["d"] == session:
            base = items[-2]["total"] if len(items) > 1 else last["total"]
            f = flow.get(session, 0.0)
            last["hi"] = f2(max(last["hi"], (intraday.get("hi") or 0) - base - f))
            last["lo"] = f2(min(last["lo"], (intraday.get("lo") or 0) - base - f))
            last["live"] = True

    daily = items[-365:]

    # ---- 个股明细
    detail = {}
    for code in sorted({(t.get("code") or "").upper() for t in txs if t.get("code")}):
        rowsx, locked, div = stock_ledger(txs, code)
        hold = next((r for r in rows if r["code"] == code), None)
        price = hold["price"] if hold else 0.0
        avg = (hold.get("dil") if hold else 0.0)
        shares = hold["shares"] if hold else 0.0
        mvx = price * shares
        fl = hold["fl"] if hold else 0.0
        plan = []
        if shares > 0 and mvx > 0:
            for pct in (5, 10, 15, 20, 30):
                tgt = round(price * (1 - pct / 100.0), 2)
                money = mvx * 0.20
                qty = max(1, int(money / tgt)) if tgt > 0 else 0
                new_cost = (avg * shares + tgt * qty) / (shares + qty) if (shares + qty) else 0
                plan.append({"k": "加仓", "lv": "-%d%%" % pct, "px": f2(tgt), "qty": qty,
                             "amt": f2(tgt * qty), "tip": "加仓后成本 %.3f" % new_cost})
            for pct in (10, 20, 30, 50):
                tgt = round(avg * (1 + pct / 100.0), 2)
                qty = round(shares * 0.25, 2)
                plan.append({"k": "止盈", "lv": "+%d%%" % pct, "px": f2(tgt), "qty": round(qty, 4),
                             "amt": f2((tgt - avg) * qty), "tip": "减 25% 持仓"})
        _cl = (data.get("daily_closes") or {}).get(code) or {}
        _prev = hold.get("prev") if hold else None
        detail[code] = {"name": name_of.get(code) or code, "shares": round(shares, 4),
                        "avg": f2(avg, 3), "price": f2(price, 3), "value": f2(mvx),
                        "fl": f2(fl), "locked": f2(locked), "div": f2(div),
                        "cum": f2(fl + locked), "txs": rowsx, "plan": plan,
                        "chg": f2((price - _prev) / _prev * 100 if _prev else 0.0),
                        "r30": (None if pct_over_days(_cl, price, 30) is None else f2(pct_over_days(_cl, price, 30))),
                        "r90": (None if pct_over_days(_cl, price, 90) is None else f2(pct_over_days(_cl, price, 90))),
                        "r365": (None if pct_over_days(_cl, price, 365) is None else f2(pct_over_days(_cl, price, 365))),
                        "r730": (None if pct_over_days(_cl, price, 730) is None else f2(pct_over_days(_cl, price, 730))),
                        "sec": (hold.get("sec") if hold else "")}

    # ---- 交易 / 转账流水
    txs_out = [{"d": t.get("date", ""), "code": (t.get("code") or "").upper(),
                "name": t.get("name") or t.get("code") or "",
                "type": t.get("type", ""), "price": f2(t.get("price"), 3),
                "qty": round(float(t.get("qty") or 0), 4), "amt": f2(t.get("amount")),
                "fee": f2(t.get("fee")), "note": t.get("note") or ""}
               for t in sorted(txs, key=lambda x: (x.get("date", ""), x.get("id", 0)), reverse=True)]
    trs_out = [{"d": r.get("date", ""), "dir": r.get("direction", ""),
                "amt": f2(r.get("amount")), "note": r.get("note") or "",
                "id": r.get("id")}
               for r in sorted(data.get("transfers") or [],
                               key=lambda x: (x.get("date", ""), x.get("id", 0)), reverse=True)]

    # ---- 个股财报
    earn = data.get("earnings") or {}
    by = earn.get("by_symbol") or {}
    lasts = earn.get("last_reported") or {}
    t0 = datetime.date.fromisoformat(today)
    erows = []
    for code in sorted(set(detail.keys()) | set(by.keys()) | set(lasts.keys())):
        items_e = by.get(code) or []
        nxt = next((x for x in items_e if (x.get("date") or "") >= today), None)
        base = {"code": code, "name": (detail.get(code) or {}).get("name") or code,
                "shares": (detail.get(code) or {}).get("shares") or 0}
        if nxt:
            dd = datetime.date.fromisoformat(nxt["date"])
            base.update(date=nxt["date"], wd=WK[dd.weekday()], tm=_seg(nxt.get("time")),
                        eps=nxt.get("eps") or "", days=(dd - t0).days, state="待公布")
        elif items_e:
            lastd = items_e[-1]
            dd = datetime.date.fromisoformat(lastd["date"])
            base.update(date=lastd["date"], wd=WK[dd.weekday()], tm=_seg(lastd.get("time")),
                        eps=lastd.get("eps") or "", days=(dd - t0).days, state="已公布")
        elif lasts.get(code):
            base.update(date="", wd="", tm="", eps="", days=None, state="日期未定",
                        last=lasts[code])
        else:
            base.update(date="", wd="", tm="", eps="", days=None, state="无财报")
        erows.append(base)
    erows.sort(key=lambda r: (0, r["days"]) if r["state"] == "待公布"
               else ((1, -r["days"]) if r["state"] == "已公布" else (2, 0)))

    # ---- 拟加仓（自选 + 当前持仓），含两年至今收益
    snap = {k: v for k, v in (data.get("watch_snapshot") or {}).items() if isinstance(v, dict)}
    held = {r["code"]: r for r in rows}
    codes = []
    for code in (data.get("watchlist") or []):
        c = (code or "").upper()
        if c and c not in codes:
            codes.append(c)
    for r in rows:
        if r["shares"] > 0 and r["code"] not in codes:
            codes.append(r["code"])
    ext = load_quote_extras(codes) if codes else {}
    watch = []
    for c in codes:
        v = snap.get(c) or {}
        e = ext.get(c) or {}
        h = held.get(c)
        keys_, m_ = closes.get(c, ([], {}))
        price = e.get("price") or v.get("price") or (h["price"] if h else None)

        def _p(days, _m=m_, _p0=price):
            x = pct_over_days(_m, _p0, days) if (_m and _p0) else None
            return None if x is None else f2(x)

        y1 = f2((v.get("y1") or 0) * 100, 2) if v.get("y1") is not None else _p(252)
        _div = e.get("div")
        if _div is None and v.get("div") is not None:
            _div = (v.get("div") * 100) if abs(v.get("div")) < 1 else v.get("div")
        watch.append({
            "code": c, "name": v.get("name") or (h["name"] if h else c),
            "held": bool(h and h["shares"] > 0),
            "shares": (round(h["shares"], 4) if h and h["shares"] else None),
            "price": f2(price, 3) if price else None,
            "avg": (f2(h["avg"], 3) if (h and h.get("shares") and h.get("avg")) else None),
            "chg": (f2(e["pct"], 2) if e.get("pct") is not None else
                    (f2((v.get("pct") or 0) * 100, 2) if v.get("pct") is not None else _p(1))),
            "mtd": (f2((v.get("mtd") or 0) * 100, 2) if v.get("mtd") is not None else _p(21)),
            "m3": (f2((v.get("m3") or 0) * 100, 2) if v.get("m3") is not None else _p(63)),
            "y1": y1,
            "y2": (e.get("y2") if e.get("y2") is not None else _p(504)),
            "pe": (f2(e["pe"], 1) if e.get("pe") is not None else
                   (None if v.get("pe") is None else f2(v.get("pe"), 1))),
            "fpe": (f2(e["fpe"], 1) if e.get("fpe") is not None else
                    (None if v.get("fpe") is None else f2(v.get("fpe"), 1))),
            "turn": (f2(e["turn"], 2) if e.get("turn") is not None else
                     (None if v.get("turnover") is None else f2(v.get("turnover") * 100, 2))),
            "lo52": f2(e["lo52"] if e.get("lo52") else v.get("lo52"), 2) if (e.get("lo52") or v.get("lo52")) else None,
            "hi52": f2(e["hi52"] if e.get("hi52") else v.get("hi52"), 2) if (e.get("hi52") or v.get("hi52")) else None,
            "div": (f2(_div, 2) if _div else None),
            "open": f2(e["open"] if e.get("open") else v.get("open"), 3) if (e.get("open") or v.get("open")) else None,
            "high": f2(e["high"] if e.get("high") else v.get("high"), 3) if (e.get("high") or v.get("high")) else None,
            "low": f2(e["low"] if e.get("low") else v.get("low"), 3) if (e.get("low") or v.get("low")) else None,
            "prev": f2(e["prev"] if e.get("prev") else v.get("prev"), 3) if (e.get("prev") or v.get("prev")) else None,
            "type": v.get("type") or ("" if not h else "EQUITY"),
        })
    watch.sort(key=lambda w: (0 if w["held"] else 1, w["code"]))

    payload = {
        "meta": {
            "app": "yjy-us-diary",
            "app_version": (data.get("settings") or {}).get("app_version") or "",
            "exported": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "session": session,
            "today": today,
            "writer": (data.get("settings") or {}).get("last_writer") or "",
            "pp_day": pp_day,
            "pp_fetched": (data.get("prepost") or {}).get("fetched") or "",
            "intraday": {"samples": int(intraday.get("samples") or 0),
                         "hi": f2(intraday.get("hi")), "lo": f2(intraday.get("lo")),
                         "date": intraday.get("date") or ""},
        },
        "idx": ((data.get("indices") or {}).get("items") or []),
        "kpi": {"mv": f2(mv), "cash": f2(cash), "total": f2(total), "principal": f2(principal),
                "float": f2(float_pnl), "realized": f2(realized), "cum": f2(cum),
                "cum_pct": f2(cum / principal * 100 if principal else 0),
                "today": f2(today_pnl),
                "today_pct": f2(today_pnl / (total - today_pnl) * 100 if (total - today_pnl) else 0),
                "pre": f2(pre_pnl), "pre_n": n_pre, "post": f2(post_pnl), "post_n": n_post},
        "sectors": SECTOR_ORDER,
        "rows": rows,
        "daily": daily,
        "detail": detail,
        "tx": txs_out,
        "tr": trs_out,
        "earn": erows,
        "watch": watch,
        "counts": {"pos": len(rows), "tx": len(txs_out), "tr": len(trs_out),
                   "stock": len(detail), "watch": len(watch), "earn": len(erows)},
    }
    return payload


# ---------------------------------------------------------------- 输出 HTML
def load_template():
    with open(TEMPLATE_FILE, "r", encoding="utf-8") as f:
        return f.read()


def render(payload, data_url=""):
    tpl = load_template()
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return (tpl.replace("__DATA__", blob)
               .replace("__DATA_URL__", data_url or DEFAULT_DATA_URL)
               .replace("__STAMP__", payload["meta"]["exported"]))


def build_from_data(data, out_path, quotes=None, log=None, data_url=""):
    payload = build_payload(data, quotes=quotes, log=log)
    html = render(payload, data_url=data_url)
    d = os.path.dirname(os.path.abspath(out_path))
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    return payload


def build_from_file(data_path, out_path=None, data_url=""):
    out_path = out_path or os.path.join(os.path.dirname(os.path.abspath(data_path)),
                                        "手机版_美股跟踪.html")
    with open(data_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return build_from_data(data, out_path, data_url=data_url)


def main(argv):
    if len(argv) < 2:
        print("用法: python mobile_app.py 美股跟踪数据.json [输出.html] [--data-url URL]")
        return 2
    src = argv[1]
    out = argv[2] if len(argv) > 2 and not argv[2].startswith("--") else None
    url = ""
    if "--data-url" in argv:
        url = argv[argv.index("--data-url") + 1]
    p = build_from_file(src, out, data_url=url)
    k = p["kpi"]
    print("[mobile] %s  %d pos  total %.2f  today %.2f  cum %.2f"
          % (out or src, len(p["rows"]), k["total"], k["today"], k["cum"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))



