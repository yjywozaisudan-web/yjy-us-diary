"""云端行情生成：在 GitHub Actions 里把账本 + Yahoo 行情算成手机端 data.json。

不依赖任何一台电脑。输出 data.json 与桌面程序推送的格式完全一致（复用 mobile_app.build_payload）。
"""
import datetime
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "源码"))

import mobile_app  # noqa: E402

LEDGER = os.environ.get("LEDGER") or os.path.join(HERE, "ledger.json")
OUT = os.environ.get("OUT") or os.path.join(HERE, "data.json")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122 Safari/537.36"
INDICES = [("^GSPC", "标普500"), ("^IXIC", "纳斯达克"), ("^DJI", "道琼斯")]


def get_json(url, tries=3):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    print("FAIL", url, last)
    return None


def chart(symbol, rng="3y", interval="1d"):
    sym = urllib.parse.quote(symbol)
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=%s&interval=%s"
           "&includePrePost=false" % (sym, rng, interval))
    j = get_json(url)
    try:
        res = j["chart"]["result"][0]
        return res
    except Exception:
        return None


def series(res):
    """返回 (按日期升序的收盘价字典, 最新价, 前收, 最后日期, 当日高, 当日低)"""
    try:
        ts = res["timestamp"]
        q = res["indicators"]["quote"][0]
        closes = q.get("close") or []
        highs = q.get("high") or []
        lows = q.get("low") or []
        meta = res.get("meta") or {}
        off = meta.get("gmtoffset") or 0
    except Exception:
        return {}, None, None, None, None, None
    out = {}
    _rmp = meta.get("regularMarketPrice")
    for i, t in enumerate(ts):
        c = closes[i] if i < len(closes) else None
        if not c and i == len(ts) - 1:
            c = _rmp  # 当日 bar 未定型时用实时价兜底
        if not c:
            continue
        _dt = datetime.datetime.fromtimestamp(t + off, datetime.timezone.utc)
        if _dt.hour >= 18:  # Yahoo 给 00:00 UTC 时会被偏移推回前一天
            _dt = datetime.datetime.fromtimestamp(t, datetime.timezone.utc)
        d = _dt.date().isoformat()
        out[d] = round(float(c), 4)
    days = sorted(out)
    price = meta.get("regularMarketPrice") or (out[days[-1]] if days else None)
    prev = out[days[-2]] if len(days) >= 2 else (meta.get("previousClose") or meta.get("chartPreviousClose"))
    hi = lo = None
    if days:
        i = len(ts) - 1
        try:
            hi = float(highs[i]) if i < len(highs) and highs[i] else None
            lo = float(lows[i]) if i < len(lows) and lows[i] else None
        except Exception:
            hi = lo = None
    return out, price, prev, (days[-1] if days else None), hi, lo


def split_prepost(resp):
    """把 5 分钟线按美东时段切成 盘前/常规/盘后，取各段最后价（与桌面程序同一算法）"""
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
    return {"pre": pre, "reg": reg, "post": post,
            "prev": (float(prev) if prev else None), "day": day, "phase": phase,
            "asof": now_et.strftime("%H:%M")}


def fetch_prepost(codes, timeout=25):
    out = {}
    codes = [c for c in dict.fromkeys(codes) if c]
    for i in range(0, len(codes), 20):
        chunk = [c.replace(".", "-") for c in codes[i:i + 20]]
        url = ("https://query1.finance.yahoo.com/v7/finance/spark?symbols="
               + urllib.parse.quote(",".join(chunk))
               + "&range=2d&interval=5m&includePrePost=true")
        j = get_json(url, tries=2)
        if not j:
            continue
        for e in (j.get("spark", {}).get("result") or []):
            sym = (e.get("symbol") or "").upper().strip().replace("-", ".")
            resp = (e.get("response") or [{}])[0]
            info = split_prepost(resp)
            if sym and info:
                out[sym] = info
        time.sleep(0.3)
    return out


def main():
    with open(LEDGER, "r", encoding="utf-8") as f:
        data = json.load(f)

    quotes = {}
    closes = data.setdefault("daily_closes", {})
    hls = data.setdefault("daily_hl", {})

    held = mobile_app.compute_positions(data.get("transactions") or [])
    codes = [c for c, p in held.items() if p.get("shares", 0) > 1e-9]
    for c in (data.get("watchlist") or []):
        c = (c or "").upper()
        if c and c not in codes:
            codes.append(c)

    ok = 0
    for i, code in enumerate(codes):
        res = chart(code.replace(".", "-"))
        if not res:
            continue
        m, price, prev, last_day, hi, lo = series(res)
        if not m:
            continue
        closes[code] = m
        if last_day and hi and lo:
            hls.setdefault(code, {})[last_day] = [round(hi, 4), round(lo, 4)]
        if price:
            quotes[code] = (round(float(price), 4), round(float(prev or price), 4))
            ok += 1
        if i % 8 == 7:
            time.sleep(0.4)

    idx = []
    pp = fetch_prepost(codes)
    if pp:
        data["prepost"] = {"fetched": datetime.datetime.now(
            datetime.timezone(datetime.timedelta(hours=4))).strftime("%Y-%m-%d %H:%M"),
            "items": pp}
    for sym, nm in INDICES:
        res = chart(sym, "5d", "1d")
        m, price, prev, last_day, hi, lo = series(res)
        if price and prev:
            idx.append({"sym": sym, "n": nm, "p": round(float(price), 2),
                        "c": round((float(price) / float(prev) - 1) * 100, 3)})
    if idx:
        data["idx"] = idx
        data["indices"] = {"fetched": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                           "items": idx}

    payload = mobile_app.build_payload(data, quotes, None)
    # 导出时间统一用阿联酋时间，和桌面程序一致（否则云端 UTC 与本地 +4 混比会让手机端选错版本）
    dxb = datetime.timezone(datetime.timedelta(hours=4))
    now_dxb = datetime.datetime.now(dxb).strftime("%Y-%m-%d %H:%M")
    (payload.get("meta") or {})["exported"] = now_dxb
    kpi = payload.get("kpi") or {}
    print("quotes ok=%d/%d  总资产=%s  今日=%s  导出=%s" %
          (ok, len(codes), kpi.get("total"), kpi.get("today"), (payload.get("meta") or {}).get("exported")))
    if not quotes:
        raise SystemExit("没有任何行情，放弃发布")
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    print("wrote", OUT, os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()
