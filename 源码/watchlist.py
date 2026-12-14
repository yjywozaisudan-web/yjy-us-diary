# -*- coding: utf-8 -*-
"""「拟加仓」行情快照：Yahoo quoteSummary（估值/股息/52周/日内）+ 1 年日线（区间涨跌）。

只做只读抓取，不含任何交易动作。所有字段拿不到时返回 None，界面显示「—」。
"""

import http.cookiejar
import json
import time
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timezone

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

# 用户「建仓」自选里的 29 只（顺序照雪球列表）
DEFAULT_SYMBOLS = [
    "EU", "LUNR", "CEG", "UNH", "IBM", "KO", "SCHD", "BRK.B", "PG", "IWM",
    "DIA", "WMT", "RSP", "SLV", "LLY", "SOFI", "IAUM", "GLW", "XLK", "UUUU",
    "LULU", "QCOM", "MRVL", "INTC", "GE", "SKHY", "SPCX", "MU", "TER",
]

CN_NAMES = {
    "EU": "Encore Energy", "LUNR": "Intuitive Machines", "CEG": "Constellation Energy",
    "UNH": "联合健康", "IBM": "IBM", "KO": "可口可乐", "SCHD": "美国红利股ETF-Schwab",
    "BRK.B": "伯克希尔-B", "PG": "宝洁", "IWM": "罗素2000ETF", "DIA": "道指ETF",
    "WMT": "沃尔玛", "RSP": "标普等权ETF", "SLV": "白银ETF", "LLY": "礼来",
    "SOFI": "SoFi科技", "IAUM": "黄金信托-iShares", "GLW": "康宁", "XLK": "科技精选ETF",
    "UUUU": "Energy Fuels", "LULU": "Lululemon", "QCOM": "高通", "MRVL": "迈威尔科技",
    "INTC": "英特尔", "GE": "GE航空航天", "SKHY": "SK海力士", "SPCX": "SpaceX",
    "MU": "美光科技", "TER": "泰瑞达", "QQQM": "纳指100ETF-QQQM", "QQQ": "纳指100ETF-QQQ",
    "AAPL": "苹果", "MSFT": "微软", "NVDA": "英伟达", "GOOG": "谷歌C", "GOOGL": "谷歌A",
    "AMZN": "亚马逊", "META": "Meta", "TSLA": "特斯拉", "AVGO": "博通", "ASML": "阿斯麦",
    "TSM": "台积电", "ORCL": "甲骨文", "NFLX": "奈飞", "PDD": "拼多多", "COIN": "Coinbase",
    "CRCL": "Circle", "RKLB": "Rocket Lab", "ONDS": "Ondas", "NOK": "诺基亚",
    "VOO": "标普500ETF-Vanguard", "DRAM": "Roundhill记忆ETF", "HIMS": "Hims & Hers",
}


def yahoo_symbol(code):
    """雪球写法转 Yahoo：BRK.B -> BRK-B"""
    return (code or "").strip().upper().replace(".", "-")


def _raw(v):
    if isinstance(v, dict):
        v = v.get("raw")
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return None


class WatchService:
    """一个实例复用一个 cookie + crumb 会话，顺序抓取，避免被限流。"""

    def __init__(self):
        self._opener = None
        self._crumb = ""
        self._crumb_ts = 0.0

    # ---------------------------------------------------------------- 会话
    def _session(self, force=False):
        if not force and self._opener is not None and self._crumb and time.time() - self._crumb_ts < 1800:
            return
        cj = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        try:
            req = urllib.request.Request("https://fc.yahoo.com/", headers={"User-Agent": UA})
            op.open(req, timeout=8).read()
        except Exception:
            pass
        crumb = ""
        for host in ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"):
            try:
                req = urllib.request.Request(host + "/v1/test/getcrumb", headers={"User-Agent": UA})
                crumb = op.open(req, timeout=8).read().decode("utf-8", "replace").strip()
                if crumb:
                    break
            except Exception:
                continue
        self._opener, self._crumb, self._crumb_ts = op, crumb, time.time()

    def _get(self, url, timeout=12):
        self._session()
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with self._opener.open(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")

    def _get_json(self, url, timeout=12):
        return json.loads(self._get(url, timeout))

    def _retry_json(self, url, tries=3):
        """429/超时退避重试，401/403/429 换 crumb 再来；全失败返回 None"""
        if not hasattr(self, "last_error"):
            self.last_error = ""
        for i in range(tries):
            try:
                target = url() if callable(url) else url
                return self._get_json(target)
            except urllib.error.HTTPError as e:
                self.last_error = "HTTP %s" % e.code
                if e.code in (401, 403, 429):
                    self._session(force=True)
                time.sleep(1.0 + 1.2 * i)
            except Exception as e:
                self.last_error = str(e)
                time.sleep(0.8 + 1.0 * i)
        return None

    # ---------------------------------------------------------------- 抓取
    def fetch(self, code):
        sym = yahoo_symbol(code)
        out = {"code": code, "name": CN_NAMES.get(code, code), "sym": sym, "ts": time.time()}
        def qs_url():
            return ("https://query1.finance.yahoo.com/v10/finance/quoteSummary/%s"
                    "?modules=summaryDetail,price,defaultKeyStatistics&crumb=%s"
                    % (sym, urllib.parse.quote(self._crumb)))
        payload = self._retry_json(qs_url, tries=3)
        if payload:
            try:
                res = (payload.get("quoteSummary") or {}).get("result") or []
                if res:
                    d = res[0]
                    sd, pr, ks = d.get("summaryDetail", {}), d.get("price", {}), d.get("defaultKeyStatistics", {})
                    out.update({
                        "name": CN_NAMES.get(code) or pr.get("shortName") or pr.get("longName") or out["name"],
                        "price": _raw(pr.get("regularMarketPrice")),
                        "pct": _raw(pr.get("regularMarketChangePercent")),
                        "pe": _raw(sd.get("trailingPE")),
                        "fpe": _raw(sd.get("forwardPE")),
                        "div": (_raw(sd.get("dividendYield"))
                                if _raw(sd.get("dividendYield")) is not None
                                else _raw(sd.get("yield"))),
                        "lo52": _raw(sd.get("fiftyTwoWeekLow")),
                        "hi52": _raw(sd.get("fiftyTwoWeekHigh")),
                        "open": _raw(sd.get("regularMarketOpen")) or _raw(pr.get("regularMarketOpen")),
                        "prev": _raw(sd.get("previousClose")) or _raw(pr.get("regularMarketPreviousClose")),
                        "high": _raw(sd.get("dayHigh")) or _raw(pr.get("regularMarketDayHigh")),
                        "low": _raw(sd.get("dayLow")) or _raw(pr.get("regularMarketDayLow")),
                        "vol": _raw(sd.get("volume")) or _raw(pr.get("regularMarketVolume")),
                        "shares": _raw(ks.get("sharesOutstanding")),
                        "eps": _raw(ks.get("trailingEps")),
                        "type": pr.get("quoteType") or sd.get("quoteType") or "",
                    })
            except Exception:
                pass        # 日线：区间涨跌（本月/3个月/1年/2年）+ 52 周高低兜底
        try:
            ch = self._retry_json("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=5y&interval=1d" % sym, tries=3)
            res = ((ch or {}).get("chart") or {}).get("result") or []
            if res:
                r0 = res[0]
                meta = r0.get("meta") or {}
                for k, m in (("price", "regularMarketPrice"), ("prev", "chartPreviousClose"),
                             ("prev", "previousClose")):
                    if out.get(k) is None and meta.get(m):
                        out[k] = meta.get(m)
                ts = r0.get("timestamp") or []
                q = ((r0.get("indicators") or {}).get("quote") or [{}])[0]
                closes, highs, lows = q.get("close") or [], q.get("high") or [], q.get("low") or []
                series = [(t, c) for t, c in zip(ts, closes) if c]
                if series:
                    last_t, last = series[-1]
                    month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                    prev_month = [c for t, c in series
                                  if datetime.fromtimestamp(t, timezone.utc) < month_start]
                    out["mtd"] = (last / prev_month[-1] - 1) if prev_month and prev_month[-1] else None

                    def _base(days):
                        cut = last_t - days * 86400
                        b = None
                        for t, c in series:
                            if t <= cut:
                                b = c
                            else:
                                break
                        return b

                    b3, b1, b2 = _base(91), _base(365), _base(730)
                    out["m3"] = (last / b3 - 1) if b3 else None
                    out["y1"] = (last / b1 - 1) if b1 else None
                    out["y2"] = (last / b2 - 1) if b2 else None
                    if out.get("price") is None:
                        out["price"] = last
                    # 52 周高低只看最近一年
                    cut1 = last_t - 365 * 86400
                    win = [(h, l) for t, h, l in zip(ts, highs, lows) if t >= cut1]
                    hs = [h for h, _l in win if h]
                    ls = [l for _h, l in win if l]
                    if hs and out.get("hi52") is None:
                        out["hi52"] = max(hs)
                    if ls and out.get("lo52") is None:
                        out["lo52"] = min(ls)
        except Exception:
            pass
        if out.get("turnover") is None and out.get("vol") and out.get("shares"):
            try:
                out["turnover"] = out["vol"] / out["shares"]
            except Exception:
                pass
        if out.get("div") is not None:
            out["div"] = out["div"]  # 已是小数，界面按 % 显示
        return out
