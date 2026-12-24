# -*- coding: utf-8 -*-
"""手机端独立行情快照（GitHub Actions 定时跑，不依赖电脑开机）

读仓库根目录 data.json（持仓、成本、股数、现金等静态口径），
从 Yahoo chart 接口取最新价与前收盘，按桌面端 mobile_export.quote_payload
的口径重算 q.json，让手机页面自己就能刷新价格。
"""
import datetime
import json
import math
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data.json")
QFILE = os.path.join(ROOT, "q.json")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
YH = "https://query1.finance.yahoo.com/v8/finance/chart/%s?range=1d&interval=1m"


def r2(v):
    try:
        return round(float(v or 0), 2)
    except Exception:
        return 0.0


def yahoo(sym):
    """返回 (最新价, 前收盘)；取不到返回 (None, None)"""
    url = YH % sym.replace(".", "-")
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=15) as r:
                j = json.loads(r.read().decode("utf-8", "ignore"))
            res = j["chart"]["result"][0]["meta"]
            px = res.get("regularMarketPrice")
            prev = res.get("previousClose") or res.get("chartPreviousClose")
            if px:
                return float(px), (float(prev) if prev else None)
        except Exception as e:
            if attempt == 2:
                sys.stderr.write("yahoo fail %s: %s\n" % (sym, e))
            time.sleep(1 + attempt)
    return None, None


def main():
    if not os.path.exists(DATA):
        print("data.json 不存在，跳过")
        return 0
    with open(DATA, encoding="utf-8") as f:
        d = json.load(f)
    rows = d.get("rows") or []
    if not rows:
        print("data.json 里没有持仓行，跳过")
        return 0

    codes = [r["code"] for r in rows if r.get("code")]
    quotes = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for c, (px, prev) in zip(codes, ex.map(yahoo, codes)):
            if px:
                quotes[c] = (px, prev)

    old = {}
    if os.path.exists(QFILE):
        try:
            with open(QFILE, encoding="utf-8") as f:
                old = json.load(f)
        except Exception:
            old = {}
    old_kpi = old.get("kpi") or {}
    old_pos = old.get("pos") or {}

    pos = {}
    mv = 0.0
    today_raw = 0.0
    float_pnl = 0.0
    locked_sum = 0.0
    pre_pnl = post_pnl = base_pre = base_post = 0.0
    n_pre = n_post = 0
    for r in rows:
        code = r.get("code")
        if not code:
            continue
        shares = float(r.get("shares") or 0)
        if shares <= 1e-9:
            continue
        px, prev = quotes.get(code, (None, None))
        if px is None:
            o = old_pos.get(code) or {}
            px = o.get("price") or r.get("price") or 0.0
            prev = r.get("prev")
        if not prev:
            prev = r.get("prev")
        avg = float(r.get("avg") or 0)
        dil = float(r.get("dil") or avg or 0)
        locked = float(r.get("locked") or 0)
        value = px * shares
        fl = (px - avg) * shares
        cum = fl + locked
        mv += value
        today_raw += (px - (prev or px)) * shares
        float_pnl += fl
        locked_sum += locked
        # 盘前/盘后：盘前对上一交易日收盘，盘后对当日收盘（口径同桌面端）
        rpre, rprev, rpost = r.get("pre"), r.get("prev"), r.get("post")
        if rpre and rprev:
            pre_pnl += (float(rpre) - float(rprev)) * shares
            base_pre += float(rprev) * shares
            n_pre += 1
        if rpost and r.get("price"):
            post_pnl += (float(rpost) - float(r["price"])) * shares
            base_post += float(r["price"]) * shares
            n_post += 1
        pos[code] = {
            "price": r2(px), "chg": r2((px - prev) / prev * 100 if prev else 0),
            "chg_amt": r2(px - (prev or px)), "day": r2((px - (prev or px)) * shares),
            "value": r2(value), "fl": r2(fl), "weight": 0.0,
            "locked": r2(locked), "cum": r2(cum),
            "fl_pct": r2(fl / (avg * shares) * 100 if avg and shares else 0),
            "cum_pct": r2(cum / (dil * shares) * 100 if dil and shares else 0),
            "locked_pct": r2(locked / (dil * shares) * 100 if dil and shares else 0),
            "shares": round(shares, 4),
        }
    if not pos:
        print("无可计算持仓，跳过")
        return 0
    for v in pos.values():
        v["weight"] = r2(v["value"] / mv * 100 if mv else 0)

    k0 = d.get("kpi") or {}
    cash = float(k0.get("cash") or 0)
    principal = float(k0.get("principal") or 0)
    total = mv + cash
    cum = total - principal
    kpi = {
        "mv": r2(mv), "cash": r2(cash), "total": r2(total), "principal": r2(principal),
        "float": r2(float_pnl), "float_pct": r2(float_pnl / principal * 100 if principal else 0),
        "cum": r2(cum), "cum_pct": r2(cum / principal * 100 if principal else 0),
        "realized": r2(k0.get("realized")),
        "locked": r2(locked_sum), "locked_pct": r2(locked_sum / principal * 100 if principal else 0),
        "today": r2(today_raw), "today_pct": r2(today_raw / mv * 100 if mv else 0),
        "pos_pct": r2(mv / total * 100 if total else 0),
        "cash_pct": r2(cash / total * 100 if total else 0),
        # 盘前/盘后：优先用本次从 data.json 行里算出的值，算不出再沿用上一次的
        "pre": r2(pre_pnl) if n_pre else old_kpi.get("pre", k0.get("pre")),
        "pre_pct": r2(pre_pnl / base_pre * 100) if (n_pre and base_pre) else old_kpi.get("pre_pct"),
        "pre_n": n_pre or old_kpi.get("pre_n", k0.get("pre_n")),
        "post": r2(post_pnl) if n_post else old_kpi.get("post", k0.get("post")),
        "post_pct": r2(post_pnl / base_post * 100) if (n_post and base_post) else old_kpi.get("post_pct"),
        "post_n": n_post or old_kpi.get("post_n", k0.get("post_n")),
        "pp_day": old_kpi.get("pp_day") or (d.get("meta") or {}).get("pp_day") or "",
        "today_day": (d.get("meta") or {}).get("session") or old_kpi.get("today_day") or "",
        "pre_day": old_kpi.get("pre_day") or (d.get("meta") or {}).get("pp_day") or "",
        "post_day": old_kpi.get("post_day") or (d.get("meta") or {}).get("pp_day") or "",
    }

    now = datetime.datetime.now()
    payload = {"t": int(now.timestamp()), "exported": now.strftime("%Y-%m-%d %H:%M:%S"),
               "ver": old.get("ver") or (d.get("meta") or {}).get("app_version") or "",
               "kpi": kpi, "pos": pos}

    # 价格没变化就不写文件，避免每 10 分钟产生一个空提交
    changed = True
    if old_pos:
        changed = any(abs((old_pos.get(c) or {}).get("price", -1) - pos[c]["price"]) > 1e-9 for c in pos) \
            or set(old_pos) != set(pos)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if not changed:
        print("价格未变，跳过写入")
        return 0
    with open(QFILE, "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    print("写 q.json：%d 只持仓，市值 %.2f，今日 %+.2f（%s）"
          % (len(pos), mv, today_raw, now.strftime("%Y-%m-%d %H:%M:%S")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
