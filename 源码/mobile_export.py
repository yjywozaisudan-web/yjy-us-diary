# -*- coding: utf-8 -*-
"""
手机版导出：把当前数据打成一张离线 HTML（单文件，无外部依赖）
用法（独立）: python mobile_export.py 美股跟踪数据.json 手机版_美股跟踪.html
在程序里：工具栏「导出手机版」按钮调用 build()
"""
import os
import sys
import json
import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _fmt(v):
    return round(float(v or 0), 2)


def _signed(v, d=2):
    v = float(v or 0)
    return ("+" if v >= 0 else "-") + format(abs(v), ",.%df" % d)


def collect(store, quotes=None, log=None):
    """把 json + 实时行情 + 每日盈亏序列压成手机端要的一坨数据"""
    import us_stock_tracker as app

    quotes = quotes or {}
    txs = store.txs
    pos = app.compute_positions(txs)
    data = store.data

    rows = []
    today_raw = 0.0
    for code, p in pos.items():
        if p["shares"] <= 1e-9:
            continue
        q = quotes.get(code)
        price, prev = (q if q else (None, None))
        if price is None:
            closes = data["daily_closes"].get(code) or {}
            keys = sorted(closes)
            price = closes[keys[-1]] if keys else p["avg_cost"]
            prev = closes[keys[-2]] if len(keys) > 1 else price
        _r, locked, _d = app.stock_ledger(txs, code)
        fl = (price - p["avg_cost"]) * p["shares"]
        today_raw += (price - (prev or price)) * p["shares"]
        _cl = data["daily_closes"].get(code) or {}
        _r30 = app.pct_over_days(_cl, price, 30)
        _r90 = app.pct_over_days(_cl, price, 90)
        _r365 = app.pct_over_days(_cl, price, 365)
        _r730 = app.pct_over_days(_cl, price, 730)
        rows.append({
            "code": code, "name": p["name"] or code,
            "price": _fmt(price), "chg": _fmt((price - prev) / prev * 100 if prev else 0),
            "shares": round(p["shares"], 4), "avg": _fmt(p["avg_cost"]), "dil": _fmt(p["diluted_cost"]),
            "value": _fmt(price * p["shares"]), "fl": _fmt(fl), "locked": _fmt(locked),
            "cum": _fmt(fl + locked), "sec": app.sector_of(code),
            "r30": (None if _r30 is None else _fmt(_r30)),
            "r90": (None if _r90 is None else _fmt(_r90)),
            "r365": (None if _r365 is None else _fmt(_r365)),
            "r730": (None if _r730 is None else _fmt(_r730)),
        })
    mv = sum(r["value"] for r in rows)
    for r in rows:
        r["weight"] = _fmt(r["value"] / mv * 100 if mv else 0)
    rows.sort(key=lambda r: -r["value"])

    cash = app.cash_on(data)
    principal = app.principal_on(data)
    total = mv + cash
    float_pnl = sum(r["fl"] for r in rows)
    # 已实现要算全部代码（含已清仓），否则会漏掉清仓那部分
    realized = 0.0
    for code in {(t.get("code") or "").upper() for t in txs if t.get("code")}:
        realized += app.stock_ledger(txs, code)[1]

    # 涨跌榜（按累计盈亏）
    ranked = sorted(rows, key=lambda r: -r["cum"])

    # 饼图：前 10 + 其他
    pie = [{"name": r["name"], "value": r["value"], "pct": r["weight"]} for r in rows[:10]]
    rest = rows[10:]
    if rest:
        pv = sum(r["value"] for r in rest)
        pie.append({"name": "其他%d只" % len(rest), "value": _fmt(pv),
                    "pct": _fmt(pv / mv * 100 if mv else 0)})

    # 每日盈亏序列
    if log is None:
        log = []
    daily = []
    for r in log:
        daily.append({"d": r["date"], "total": _fmt(r["total"]), "pnl": _fmt(r["pnl"]),
                      "pct": _fmt(r["pct"]), "hi": _fmt(r.get("hi", r["pnl"])),
                      "lo": _fmt(r.get("lo", r["pnl"])), "real": _fmt(r.get("realized")),
                      "float": _fmt(r.get("float")), "cum": _fmt(r.get("cum")),
                      "cum_pct": _fmt(r.get("cum_pct"))})

    # 每日盈亏的涨跌归因（口径同桌面端：当天各股价格变动×持股数）
    notes = data.get("daily_notes") or {}
    nmap = {(t.get("code") or "").upper(): (t.get("name") or t.get("code")) for t in txs}
    _lc = max((max(c) for c in data["daily_closes"].values() if c), default="")
    for row in daily:
        d = row["d"]
        pnl = row["pnl"]
        manual = notes.get(d) or ""
        if abs(pnl) < 0.005 and d >= _lc:
            row["note"] = (manual + "｜未开盘／休市，暂无归因") if manual else "未开盘／休市，暂无归因"
            continue
        items = []
        for c, n in app.positions_on(txs, d).items():
            cm = data["daily_closes"].get(c) or {}
            cur = cm.get(d)
            prevs = [k for k in cm if k < d]
            if not cur or not prevs:
                continue
            base = cm[max(prevs)]
            items.append(((cur - base) * n, (cur / base - 1) * 100, nmap.get(c) or c))
        if not items:
            row["note"] = manual
            continue
        items.sort(key=lambda x: x[0])
        up = pnl >= 0
        head = items[-1] if up else items[0]
        parts = ["主因 %s %+.1f%%（%s）" % (head[2], head[1], _signed(head[0]))]
        rest = items[:-1] if up else items[1:]
        if rest:
            second = rest[-1] if up else rest[0]
            if abs(second[0]) >= max(abs(head[0]) * 0.25, 50):
                parts.append("次因 %s %+.1f%%（%s）" % (second[2], second[1], _signed(second[0])))
        opp = items[0] if up else items[-1]
        if (opp[0] < 0) if up else (opp[0] > 0):
            if abs(opp[0]) >= max(abs(head[0]) * 0.3, 100):
                parts.append("逆势 %s %+.1f%%（%s）" % (opp[2], opp[1], _signed(opp[0])))
        row["note"] = (manual + "｜" if manual else "") + "；".join(parts)

    # 个股：已清仓的也要（只有已锁定收益）
    all_codes = {(t.get("code") or "").upper() for t in txs}
    detail = {}
    for code in sorted(all_codes):
        if not code:
            continue
        trows, locked, div = app.stock_ledger(txs, code)
        name = next((t.get("name") for t in txs if (t.get("code") or "").upper() == code), code)
        hold = next((r for r in rows if r["code"] == code), None)
        detail[code] = {
            "name": name or code, "locked": _fmt(locked), "div": _fmt(div),
            "fl": hold["fl"] if hold else 0.0,
            "cum": _fmt((hold["fl"] if hold else 0.0) + locked),
            "shares": hold["shares"] if hold else 0.0,
            "txs": [{"d": t["date"], "type": t["type"], "price": _fmt(t["price"]),
                     "qty": round(t["qty"], 4), "amt": _fmt(t["amount"]),
                     "lock": _fmt(t["lock"])} for t in trows],
        }

    last_close = max((max(c) for c in data["daily_closes"].values() if c), default="")
    has_range = any(abs(r.get("hi", 0) - r.get("lo", 0)) > 0.01 for r in log)

    # ---- 盘前 / 盘后（口径同桌面端：盘前对上一交易日收盘，盘后对当日收盘）
    pp = (data.get("prepost") or {}).get("items") or {}
    pre_pnl = post_pnl = base_pre = base_post = 0.0
    n_pre = n_post = 0
    pp_day = ""
    for code, p in pos.items():
        v = pp.get(code) or {}
        pre, reg, post, prev = v.get("pre"), v.get("reg"), v.get("post"), v.get("prev")
        if pre and prev:
            pre_pnl += (pre - prev) * p["shares"]
            base_pre += prev * p["shares"]
            n_pre += 1
        if post and reg:
            post_pnl += (post - reg) * p["shares"]
            base_post += reg * p["shares"]
            n_post += 1
        if v.get("day") and not pp_day:
            pp_day = v["day"]

    for r in rows:
        v = pp.get(r["code"]) or {}
        pre, prev = v.get("pre"), v.get("prev")
        r["pre"] = _fmt(pre) if pre else None
        r["pre_chg"] = _fmt((pre - prev) / prev * 100) if (pre and prev) else None

    # ---- 个股财报（读桌面端缓存的 Nasdaq 日历）
    earn = data.get("earnings") or {}
    by = earn.get("by_symbol") or {}
    lasts = earn.get("last_reported") or {}
    today = datetime.date.today()
    erows = []
    wk = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

    def _seg(t):
        t = (t or "").lower()
        if "pre" in t:
            return "盘前"
        if "after" in t or "post" in t:
            return "盘后"
        return "未定"
    for code in sorted(set(detail.keys()) | set(by.keys()) | set(lasts.keys())):
        d0 = detail.get(code) or {}
        items = by.get(code) or []
        nxt = next((x for x in items if (x.get("date") or "") >= today.isoformat()), None)
        row = {"code": code, "name": d0.get("name") or code,
               "shares": d0.get("shares") or 0}
        if nxt:
            dd = datetime.date.fromisoformat(nxt["date"])
            row.update(date=nxt["date"], wd=wk[dd.weekday()], time=_seg(nxt.get("time")),
                       eps=nxt.get("eps") or "", days=(dd - today).days, state="待公布")
        elif items:
            last = items[-1]
            dd = datetime.date.fromisoformat(last["date"])
            row.update(date=last["date"], wd=wk[dd.weekday()], time=_seg(last.get("time")),
                       eps=last.get("eps") or "", days=(dd - today).days, state="已公布")
        elif lasts.get(code):
            row.update(date="", wd="", time="", eps="", days=None, state="日期未定",
                       last=lasts[code])
        else:
            row.update(date="", wd="", time="", eps="", days=None, state="无财报")
        erows.append(row)
    erows.sort(key=lambda r: (0, r["days"]) if r["state"] == "待公布"
               else ((1, -r["days"]) if r["state"] == "已公布"
                     else ((2, 0) if r["state"] == "日期未定" else (3, 0))))

    out = {
        "exported": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "session": last_close,
        "has_range": has_range,
        "kpi": {
            "mv": _fmt(mv), "cash": _fmt(cash), "total": _fmt(total), "principal": _fmt(principal),
            "float": _fmt(float_pnl), "float_pct": _fmt(float_pnl / principal * 100 if principal else 0),
            "cum": _fmt(total - principal), "cum_pct": _fmt((total - principal) / principal * 100 if principal else 0),
            "realized": _fmt(realized),
            "today": _fmt(today_raw),
            "today_pct": _fmt(today_raw / mv * 100 if mv else 0),
            "pos_pct": _fmt(mv / total * 100 if total else 0),
            "cash_pct": _fmt(cash / total * 100 if total else 0),
            "pre": _fmt(pre_pnl), "pre_pct": _fmt(pre_pnl / base_pre * 100 if base_pre else 0),
            "pre_n": n_pre, "post": _fmt(post_pnl),
            "post_pct": _fmt(post_pnl / base_post * 100 if base_post else 0),
            "post_n": n_post, "pp_day": pp_day,
        },
        "earnings": {"rows": erows, "fetched": earn.get("fetched", ""),
                     "from": earn.get("from", ""), "to": earn.get("to", "")},
        "idx": ((data.get("indices") or {}).get("items") or []),
        "positions": rows,
        "ranked": [{"code": r["code"], "name": r["name"], "cum": r["cum"],
                    "fl": r["fl"], "locked": r["locked"]} for r in ranked],
        "pie": pie,
        "daily": daily,
        "detail": detail,
    }
    return out


def build_html(payload, out_path):
    html = TEMPLATE.replace("__DATA__", json.dumps(payload, ensure_ascii=False).replace("</", "<\\/"))
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    return out_path


def build(store, quotes, log, out_path):
    return build_html(collect(store, quotes, log), out_path)


TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#111827">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<title>YJY美股日记</title>
<style>
:root{--up:#2ea44f;--down:#c9564e;--ink:#2F3B31;--sub:#6E7B6B;--line:#E3E8DC;--bg:#EDF1E9;--card:#FBFCF8;}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;padding:0;background:var(--bg);color:var(--ink);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
  font-size:14px;-webkit-text-size-adjust:100%}
body{padding-bottom:calc(64px + env(safe-area-inset-bottom))}
.hd{position:sticky;top:0;z-index:20;background:linear-gradient(160deg,#3C5541,#31452F 70%,#2A3A2F);
  color:#fff;padding:calc(12px + env(safe-area-inset-top)) 16px 14px;border-radius:0 0 18px 18px;
  box-shadow:0 6px 18px rgba(47,59,49,.18)}
.hd .r1{display:flex;justify-content:space-between;align-items:baseline;font-size:12px;color:#aab4c2}
.hd .big{font-size:30px;font-weight:700;letter-spacing:.5px;margin:2px 0 10px}
.kpis{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.kpi{background:rgba(255,255,255,.09);border-radius:10px;padding:7px 8px;min-width:0;overflow:hidden}
.kpi b{display:block;font-size:13px;font-weight:600;margin-top:2px;font-variant-numeric:tabular-nums;white-space:nowrap}
.kpi span{font-size:11px;color:#aab4c2}
.ratios{display:flex;gap:14px;margin-top:10px;font-size:12px;color:#aab4c2;flex-wrap:wrap}
.ratios b{color:#fff;font-weight:600}
.idx{display:flex;gap:14px;margin-top:8px;font-size:11px;color:#aab4c2;flex-wrap:wrap}
.idx b{font-variant-numeric:tabular-nums}
main{padding:12px 12px 4px}
.card{background:var(--card);border-radius:14px;padding:12px;margin-bottom:12px;
  box-shadow:0 1px 3px rgba(17,24,39,.06)}
.card h3{margin:0 0 8px;font-size:13px;color:var(--sub);font-weight:600;display:flex;justify-content:space-between;align-items:center}
.card h3 em{font-style:normal;color:#9aa3ae;font-weight:400;font-size:11px}
.up{color:var(--up)}.down{color:var(--down)}.flat{color:var(--sub)}
.row{display:flex;align-items:center;gap:10px;padding:10px 2px;border-bottom:1px solid var(--line)}
.row:last-child{border-bottom:none}
.row .l{flex:1;min-width:0}
.row .nm{font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.row .cd{font-size:11px;color:var(--sub);margin-top:2px}
 .row .nt{font-size:11px;color:#5b6b58;margin-top:3px;line-height:1.35;white-space:normal}
.row .r{text-align:right;min-width:96px}
.row .v{font-weight:600;font-variant-numeric:tabular-nums}
.row .s{font-size:11px;color:var(--sub);margin-top:2px;font-variant-numeric:tabular-nums}
.grp{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin:12px 0 2px;padding:5px 10px;
  background:#E3EDE1;border-radius:8px;font-size:12px;font-weight:700;color:#2F3B31}
.grp span{font-weight:400;font-size:11px;color:#4b5b4a;font-variant-numeric:tabular-nums}
.det{display:none;background:#fafbfc;border-radius:10px;padding:10px;margin:0 0 8px;font-size:12px;color:#374151}
.det.open{display:block}
.det .g{display:grid;grid-template-columns:1fr 1fr;gap:6px 10px}
.det .g div{display:flex;justify-content:space-between}
.det .g span{color:var(--sub)}
.seg{display:flex;gap:6px;overflow:auto;padding:2px 0 6px;scrollbar-width:none}
.seg::-webkit-scrollbar{display:none}
.seg button{flex:0 0 auto;border:1px solid #dfe3e8;background:#fff;color:#374151;
  padding:6px 12px;border-radius:999px;font-size:12px}
.seg button.on{background:#111827;border-color:#111827;color:#fff}
canvas{width:100%;display:block}
.list .row{padding:9px 2px}
.bar{height:6px;border-radius:3px;background:#eef0f3;overflow:hidden;margin-top:6px}
.bar i{display:block;height:100%;border-radius:3px}
.tabbar{position:fixed;left:0;right:0;bottom:0;z-index:30;display:flex;background:rgba(255,255,255,.96);
  border-top:1px solid #DDE4D6;padding-bottom:env(safe-area-inset-bottom);backdrop-filter:blur(8px)}
.tabbar button{flex:1;border:0;background:none;padding:9px 0 8px;font-size:11px;color:#8b95a1;
  display:flex;flex-direction:column;align-items:center;gap:3px}
.tabbar button i{font-size:18px;font-style:normal;line-height:1}
.tabbar button.on{color:#111827;font-weight:600}
.foot{color:#9aa3ae;font-size:11px;text-align:center;padding:6px 16px 18px;line-height:1.6}
.hidden{display:none!important}
.stat{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;font-size:12px;color:#374151}
.stat div{background:#fafbfc;border-radius:10px;padding:8px 10px;display:flex;justify-content:space-between}
.stat span{color:var(--sub)}
</style>
</head>
<body>

<header class="hd">
  <div class="r1"><div>总资产（USD）</div><div id="stamp"></div></div>
  <div class="big" id="total">--</div>
  <div class="kpis" id="kpis"></div>
  <div class="ratios" id="ratios"></div>
  <div class="idx" id="idx"></div>
</header>

<main>
  <section id="p-pos">
    <div class="card">
      <h3>持仓 <em id="pos-note"></em></h3>
      <div class="seg" id="sortseg">
        <button class="on" data-k="value">按市值</button>
        <button data-k="fl">按浮动</button>
        <button data-k="cum">按累计</button>
        <button data-k="chg">按涨跌</button>
        <button data-k="r30">按30日</button>
      </div>
      <div id="poslist"></div>
    </div>
  </section>

  <section id="p-yield" class="hidden">
    <div class="card">
      <h3>账户总体收益（USD）<em>累计盈亏 / 已实现</em></h3>
      <canvas id="cv-cum" height="180"></canvas>
    </div>
    <div class="card">
      <h3>持仓占比 <em id="pie-note"></em></h3>
      <canvas id="cv-pie" height="190"></canvas>
      <div id="pie-legend" style="margin-top:6px"></div>
    </div>
    <div class="card">
      <h3>个股累计收益排行 <em>浮动 + 已锁定</em></h3>
      <div id="rank"></div>
    </div>
  </section>

  <section id="p-daily" class="hidden">
    <div class="card">
      <h3>每日盈亏（最近 60 个交易日）<em>柱=当日盈亏，灰线=最高~最低</em></h3>
      <canvas id="cv-daily" height="180"></canvas>
    </div>
    <div class="card">
      <h3>区间统计 <em id="stat-note"></em></h3>
      <div class="stat" id="stat"></div>
    </div>
    <div class="card">
      <h3>每日明细 <em>点日期看详情</em></h3>
      <div id="dailylist" class="list"></div>
    </div>
  </section>

  <section id="p-stock" class="hidden">
    <div class="card">
      <h3>个股（含已清仓）<em>点开看交易与已锁定收益</em></h3>
      <div class="seg" id="stkseg">
        <button class="on" data-k="cum">按累计</button>
        <button data-k="locked">按已锁定</button>
        <button data-k="name">按名称</button>
      </div>
      <div id="stklist" class="list"></div>
    </div>
  </section>

  <section id="p-earn" class="hidden">
    <div class="card">
      <h3>个股财报 <em id="earn-note"></em></h3>
      <div id="earnlist" class="list"></div>
    </div>
  </section>
</main>

<nav class="tabbar">
  <button class="on" data-tab="pos"><i>▤</i>持仓</button>
  <button data-tab="yield"><i>◔</i>收益</button>
  <button data-tab="daily"><i>▥</i>每日</button>
  <button data-tab="stock"><i>☰</i>个股</button>
  <button data-tab="earn"><i>◷</i>财报</button>
</nav>

<div class="foot" id="foot"></div>

<script id="data" type="application/json">__DATA__</script>
<script>
(function(){
const D = JSON.parse(document.getElementById('data').textContent);
const $ = s => document.querySelector(s);
const money = v => (v<0?'-':'') + Math.abs(v).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const signed = v => (v>=0?'+':'-') + Math.abs(v).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const pct = v => (v>=0?'+':'') + v.toFixed(2) + '%';
const cls = v => v>0.004?'up':(v<-0.004?'down':'flat');
const sh = s => (s>0?'+':'-') + Math.abs(s).toLocaleString('en-US',{maximumFractionDigits:4});

$('#stamp').textContent = '导出于 ' + D.exported;
$('#total').textContent = money(D.kpi.total);

const K = D.kpi;
$('#kpis').innerHTML = [
  ['今日盈亏', signed(K.today), pct(K.today_pct), cls(K.today)],
  ['盘前盈亏', K.pre_n? signed(K.pre):'—', K.pre_n? pct(K.pre_pct):('覆盖 0 只'), cls(K.pre)],
  ['盘后盈亏', K.post_n? signed(K.post):'—', K.post_n? pct(K.post_pct):('覆盖 0 只'), cls(K.post)],
  ['浮动盈亏', signed(K.float), pct(K.float_pct), cls(K.float)],
  ['累计盈亏', signed(K.cum), pct(K.cum_pct), cls(K.cum)],
].map(([t,v,p,c]) => `<div class="kpi"><span>${t}</span><b class="${c}">${v}<br><small style="font-weight:400;font-size:11px">${p}</small></b></div>`).join('');
$('#ratios').innerHTML =
  `<div>市值 <b>${money(K.mv)}</b></div><div>现金 <b>${money(K.cash)}</b></div>`+
  `<div>仓位 <b>${K.pos_pct.toFixed(2)}%</b></div><div>现金占比 <b>${K.cash_pct.toFixed(2)}%</b></div>`+
  `<div>已实现 <b>${signed(K.realized)}</b></div>`+
  (K.pp_day? `<div>盘前盘后数据日 <b>${K.pp_day.slice(5)}</b></div>`:'');

/* ---------------- 持仓 ---------------- */
let sortKey='value';
function renderPos(){
  const rows = D.positions.slice().sort((a,b)=> b[sortKey]-a[sortKey]);
  const rowHtml = r=>`
    <div class="row" data-code="${r.code}">
      <div class="l">
        <div class="nm">${r.name}</div>
        <div class="cd">${r.code} · ${r.weight.toFixed(2)}%</div>
      </div>
      <div class="r">
        <div class="v">${money(r.value)}</div>
        <div class="s ${cls(r.chg)}">${money(r.price)} · ${pct(r.chg)}</div>
      </div>
    </div>
    <div class="det" id="d-${r.code}">
      <div class="g">
        <div><span>持仓</span><b>${r.shares}</b></div>
        <div><span>现价</span><b>${money(r.price)}</b></div>
        <div><span>成本</span><b>${money(r.avg)}</b></div>
        <div><span>摊薄</span><b>${money(r.dil)}</b></div>
        <div><span>浮动</span><b class="${cls(r.fl)}">${signed(r.fl)}</b></div>
        <div><span>盘前</span><b class="${cls(r.pre_chg||0)}">${r.pre? money(r.pre)+' · '+pct(r.pre_chg) : '—'}</b></div>
        <div><span>已锁定</span><b class="${cls(r.locked)}">${r.locked?signed(r.locked):'—'}</b></div>
        <div><span>累计</span><b class="${cls(r.cum)}">${signed(r.cum)}</b></div>
        <div><span>市值占比</span><b>${r.weight.toFixed(2)}%</b></div>
        <div><span>近30日</span><b class="${cls(r.r30)}">${r.r30===null?'—':pct(r.r30)}</b></div>
        <div><span>近90日</span><b class="${cls(r.r90)}">${r.r90===null?'—':pct(r.r90)}</b></div>
        <div><span>近1年</span><b class="${cls(r.r365)}">${r.r365===null?'—':pct(r.r365)}</b></div>
        <div><span>近2年</span><b class="${cls(r.r730)}">${r.r730==null?'—':pct(r.r730)}</b></div>
      </div>
    </div>`;
  /* 按大类分组：组头为该大类的只数、市值、占比、浮动合计；组按市值从大到小 */
  const groups = {};
  rows.forEach(r=>{ const k=r.sec||'其他'; (groups[k]=groups[k]||[]).push(r); });
  const order = Object.keys(groups).sort((a,b)=>{
    if(a==='其他') return 1; if(b==='其他') return -1;
    return groups[b].reduce((s,x)=>s+x.value,0) - groups[a].reduce((s,x)=>s+x.value,0);
  });
  $('#poslist').innerHTML = order.map(g=>{
    const gs = groups[g];
    const gv = gs.reduce((s,x)=>s+x.value,0);
    const gf = gs.reduce((s,x)=>s+x.fl,0);
    const gp = K.mv? gv/K.mv*100 : 0;
    return `<div class="grp">${g}<span>${gs.length} 只 · ${money(gv)} · ${gp.toFixed(2)}% · 浮动 ${signed(gf)}</span></div>`
      + gs.map(rowHtml).join('');
  }).join('');
  $('#pos-note').textContent = D.positions.length + ' 只 · ' + order.length + ' 个大类 · 收盘 ' + D.session;
}
$('#poslist').addEventListener('click', e=>{
  const row = e.target.closest('.row'); if(!row) return;
  const d = document.getElementById('d-'+row.dataset.code); if(d) d.classList.toggle('open');
});
$('#sortseg').addEventListener('click', e=>{
  const b=e.target.closest('button'); if(!b) return;
  [...$('#sortseg').children].forEach(x=>x.classList.remove('on'));
  b.classList.add('on'); sortKey=b.dataset.k; renderPos();
});

/* ---------------- 图表工具 ---------------- */
function setup(cv){
  const dpr = window.devicePixelRatio||1;
  const w = cv.clientWidth, h = parseInt(cv.getAttribute('height'),10);
  cv.width = w*dpr; cv.height = h*dpr;
  const c = cv.getContext('2d'); c.setTransform(dpr,0,0,dpr,0,0);
  return {c,w,h};
}
function axes(c,w,h,min,max,padL){
  const L=padL||52, R=8, T=10, B=22;
  const y = v => T + (1-(v-min)/(max-min||1))*(h-T-B);
  c.strokeStyle='#eef0f3'; c.lineWidth=1; c.font='10px -apple-system,sans-serif';
  c.fillStyle='#9aa3ae';
  for(let i=0;i<=4;i++){
    const v = min + (max-min)*i/4, yy = y(v);
    c.beginPath(); c.moveTo(L,yy); c.lineTo(w-R,yy); c.stroke();
    c.textAlign='right'; c.fillText((Math.abs(v)>=1000? (v/1000).toFixed(1)+'k' : v.toFixed(0)), L-6, yy+3);
  }
  return {L,R,T,B,y};
}
function drawCum(){
  const cv=$('#cv-cum'); const {c,w,h}=setup(cv);
  const arr=D.daily; if(!arr.length) return;
  const vals=arr.map(r=>r.cum), rz=arr.map(r=>r.real);
  let min=Math.min(0,...vals), max=Math.max(0,...vals);
  const pad=(max-min)*0.12||1; min-=pad; max+=pad;
  const {L,R,T,B,y}=axes(c,w,h,min,max);
  const x = i => L + i*(w-L-R)/(arr.length-1||1);
  // 零轴
  c.strokeStyle='#c9cfd6'; c.beginPath(); c.moveTo(L,y(0)); c.lineTo(w-R,y(0)); c.stroke();
  // 正负填充
  for(let i=0;i<arr.length-1;i++){
    const v0=vals[i], v1=vals[i+1];
    c.fillStyle = ((v0+v1)/2>=0) ? 'rgba(46,164,79,.14)' : 'rgba(224,82,82,.13)';
    c.beginPath(); c.moveTo(x(i),y(0)); c.lineTo(x(i),y(v0)); c.lineTo(x(i+1),y(v1)); c.lineTo(x(i+1),y(0)); c.closePath(); c.fill();
  }
  c.strokeStyle='#2d7ff9'; c.lineWidth=1.6; c.beginPath();
  vals.forEach((v,i)=> i? c.lineTo(x(i),y(v)) : c.moveTo(x(i),y(v))); c.stroke();
  c.strokeStyle='#2ea44f'; c.lineWidth=1.1; c.setLineDash([4,3]); c.beginPath();
  rz.forEach((v,i)=> i? c.lineTo(x(i),y(v)) : c.moveTo(x(i),y(v))); c.stroke(); c.setLineDash([]);
  // x 轴：均匀取 5 个日期，避免标签叠字
  c.fillStyle='#9aa3ae'; c.textAlign='center';
  const n=arr.length, k=Math.min(4, n-1);
  for(let j=0;j<=k;j++){ const i=Math.round(j*(n-1)/k); c.fillText(arr[i].d.slice(2,7), Math.min(w-R-14, Math.max(L+14, x(i))), h-6); }
  // 末值
  const lv=vals[vals.length-1];
  c.fillStyle = lv>=0? '#2ea44f':'#e05252'; c.textAlign='right'; c.font='bold 11px sans-serif';
  c.fillText(signed(lv), w-R-2, y(lv)-6);
}
function drawPie(){
  const cv=$('#cv-pie'); const {c,w,h}=setup(cv);
  const items=D.pie; if(!items.length) return;
  const cx=w/2, cy=h/2-6, r=Math.min(w,h)/2-14;
  const colors=['#2d7ff9','#2ea44f','#e0a526','#8e6cf0','#e05252','#22b8cf','#f783ac','#94a3b8','#a9e34b','#ff922b','#c9d3e0'];
  let a=-Math.PI/2;
  items.forEach((it,i)=>{
    const ang=it.pct/100*Math.PI*2;
    c.beginPath(); c.moveTo(cx,cy); c.arc(cx,cy,r,a,a+ang); c.closePath();
    c.fillStyle=colors[i%colors.length]; c.fill();
    c.strokeStyle='#fff'; c.lineWidth=1.5; c.stroke();
    a+=ang;
  });
  // 中心挖空
  c.beginPath(); c.arc(cx,cy,r*0.55,0,Math.PI*2); c.fillStyle='#fff'; c.fill();
  c.fillStyle='#111827'; c.font='bold 12px sans-serif'; c.textAlign='center';
  c.fillText(money(D.kpi.mv), cx, cy-2);
  c.fillStyle='#9aa3ae'; c.font='10px sans-serif'; c.fillText('市值', cx, cy+13);
  $('#pie-legend').innerHTML = items.map((it,i)=>
    `<div style="display:flex;justify-content:space-between;font-size:12px;padding:3px 0">
      <span><i style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${colors[i%colors.length]};margin-right:6px"></i>${it.name}</span>
      <b style="font-variant-numeric:tabular-nums">${money(it.value)} · ${it.pct.toFixed(2)}%</b></div>`).join('');
  $('#pie-note').textContent = '仓位 ' + K.pos_pct.toFixed(2) + '%';
}
function drawRank(){
  const arr=D.ranked.slice(0,6), tail=D.ranked.slice(-6).reverse();
  const box = v => `<div class="row"><div class="l"><div class="nm">${v.name}</div><div class="cd">${v.code}</div></div>
    <div class="r"><div class="v ${cls(v.cum)}">${signed(v.cum)}</div>
    <div class="s">浮 ${signed(v.fl)} · 锁 ${v.locked?signed(v.locked):'—'}</div>
    <div class="bar"><i style="width:${Math.min(100,Math.abs(v.cum)/Math.max(1,Math.abs(arr[0].cum))*100)}%;background:${v.cum>=0?'#2ea44f':'#e05252'}"></i></div></div></div>`;
  $('#rank').innerHTML = arr.map(box).join('') +
    '<div style="text-align:center;color:#c3c9d1;font-size:11px;padding:6px 0">⋯ 最差 6 只 ⋯</div>' +
    tail.map(box).join('');
}
function drawDailyChart(){
  const cv=$('#cv-daily'); const {c,w,h}=setup(cv);
  const arr=D.daily.slice(-60); if(!arr.length) return;
  let mn=0,mx=0;
  arr.forEach(r=>{ mn=Math.min(mn,r.lo); mx=Math.max(mx,r.hi); });
  const pad=(mx-mn)*0.1||1; mn-=pad; mx+=pad;
  const {L,R,T,B,y}=axes(c,w,h,mn,mx);
  const step=(w-L-R)/arr.length, bw=Math.max(1.5, step*0.55);
  c.strokeStyle='#c9cfd6'; c.beginPath(); c.moveTo(L,y(0)); c.lineTo(w-R,y(0)); c.stroke();
  arr.forEach((r,i)=>{
    const cx = L + step*i + step/2;
    c.strokeStyle='#dfe4ea'; c.lineWidth=1.6;
    c.beginPath(); c.moveTo(cx,y(r.lo)); c.lineTo(cx,y(r.hi)); c.stroke();
    c.fillStyle = r.pnl>=0? '#2ea44f':'#e05252';
    const y0=y(0), y1=y(r.pnl);
    c.fillRect(cx-bw/2, Math.min(y0,y1), bw, Math.max(1,Math.abs(y1-y0)));
  });
  c.fillStyle='#9aa3ae'; c.textAlign='center';
  { const n=arr.length, k=Math.min(3, n-1);
    for(let j=0;j<=k;j++){ const i=Math.round(j*(n-1)/k);
      c.fillText(arr[i].d.slice(5), Math.min(w-R-14, Math.max(L+14, L+step*i+step/2)), h-6); } }
}
function drawStat(){
  const arr=D.daily.slice(-91);
  const up=arr.filter(r=>r.pnl>0).length, dn=arr.filter(r=>r.pnl<0).length;
  let best=arr[0]||{pnl:0,d:'-'}, worst=arr[0]||{pnl:0,d:'-'}, hi=arr[0]||{hi:0,d:'-'}, lo=arr[0]||{lo:0,d:'-'};
  arr.forEach(r=>{ if(r.pnl>best.pnl) best=r; if(r.pnl<worst.pnl) worst=r;
                   if(r.hi>hi.hi) hi=r; if(r.lo<lo.lo) lo=r; });
  const sum=arr.reduce((s,r)=>s+r.pnl,0);
  $('#stat-note').textContent = '近 ' + arr.length + ' 个交易日';
  const rng = D.has_range ? `
    <div><span>最高浮盈 ${hi.d.slice(5)}</span><b class="up">${signed(hi.hi)}</b></div>
    <div><span>最大浮亏 ${lo.d.slice(5)}</span><b class="down">${signed(lo.lo)}</b></div>` : '';
  $('#stat').innerHTML = `
    <div><span>累计</span><b class="${cls(sum)}">${signed(sum)}</b></div>
    <div><span>上涨/下跌</span><b>${up} / ${dn} 天</b></div>
    <div><span>最好 ${best.d.slice(5)}</span><b class="up">${signed(best.pnl)}</b></div>
    <div><span>最差 ${worst.d.slice(5)}</span><b class="down">${signed(worst.pnl)}</b></div>` + rng;
}
function drawDailyList(){
  const arr=D.daily.slice(-90).reverse();
  const rng = (r)=> D.has_range ? ` · 区间 ${signed(r.lo)} ~ ${signed(r.hi)}` : '';
  $('#dailylist').innerHTML = arr.map(r=>`
    <div class="row" data-d="${r.d}">
      <div class="l"><div class="nm">${r.d}${r.d===D.session?' · 最新':''}</div>
        <div class="cd">总资产 ${money(r.total)}${rng(r)}</div>
        ${r.note?`<div class="nt">${r.note}</div>`:''}</div>
      <div class="r"><div class="v ${cls(r.pnl)}">${signed(r.pnl)}</div>
        <div class="s ${cls(r.pnl)}">${pct(r.pct)}</div></div>
    </div>
    <div class="det" id="dd-${r.d}">
      <div class="g">
        <div><span>当日盈亏</span><b class="${cls(r.pnl)}">${signed(r.pnl)}</b></div>
        <div><span>涨跌幅</span><b class="${cls(r.pnl)}">${pct(r.pct)}</b></div>
        ${D.has_range?`<div><span>最高</span><b class="up">${signed(r.hi)}</b></div>
        <div><span>最低</span><b class="down">${signed(r.lo)}</b></div>`:''}
        <div><span>浮盈</span><b class="${cls(r.float)}">${signed(r.float)}</b></div>
        <div><span>已实现(累计)</span><b class="${cls(r.real)}">${signed(r.real)}</b></div>
        <div><span>总资产</span><b>${money(r.total)}</b></div>
        <div><span>累计盈亏</span><b class="${cls(r.cum)}">${signed(r.cum)}</b></div>
        ${r.note?`<div style="grid-column:1/-1"><span>备注</span><b style="font-weight:500;text-align:left">${r.note}</b></div>`:''}
      </div>
    </div>`).join('');
}
document.getElementById('dailylist').addEventListener('click', e=>{
  const row=e.target.closest('.row'); if(!row) return;
  const d=document.getElementById('dd-'+row.dataset.d); if(d) d.classList.toggle('open');
});

/* ---------------- 个股 ---------------- */
let stkKey='cum';
function renderStk(){
  const codes=Object.keys(D.detail);
  const rows=codes.map(k=>({code:k,...D.detail[k]}));
  rows.sort((a,b)=> stkKey==='name' ? a.name.localeCompare(b.name,'zh') : b[stkKey]-a[stkKey]);
  $('#stklist').innerHTML = rows.map(r=>`
    <div class="row" data-code="${r.code}">
      <div class="l"><div class="nm">${r.name}${r.shares>0?'':' <span style="color:#9aa3ae;font-size:11px">已清仓</span>'}</div>
        <div class="cd">${r.code}${r.shares>0?' · '+r.shares+' 股':''}</div></div>
      <div class="r"><div class="v ${cls(r.cum)}">${signed(r.cum)}</div>
        <div class="s">锁定 ${r.locked?signed(r.locked):'—'}</div></div>
    </div>
    <div class="det" id="s-${r.code}">
      <div class="g">
        <div><span>已锁定</span><b class="${cls(r.locked)}">${signed(r.locked)}</b></div>
        <div><span>浮动</span><b class="${cls(r.fl)}">${signed(r.fl)}</b></div>
        <div><span>累计</span><b class="${cls(r.cum)}">${signed(r.cum)}</b></div>
        <div><span>分红</span><b>${signed(r.div)}</b></div>
      </div>
      <div style="margin-top:8px;color:#6b7280;font-size:11px">交易记录（${r.txs.length} 笔）</div>
      <div style="margin-top:4px">
        ${r.txs.slice().reverse().slice(0,30).map(t=>`
          <div style="display:flex;justify-content:space-between;padding:3px 0;border-bottom:1px dashed #eceef1">
            <span>${t.d.slice(5)} ${t.type}</span>
            <span>${t.qty} @ ${money(t.price)}</span>
            <b class="${cls(t.lock)}">${t.lock?signed(t.lock):'—'}</b>
          </div>`).join('')}
      </div>
    </div>`).join('');
}
$('#stklist').addEventListener('click', e=>{
  const row=e.target.closest('.row'); if(!row) return;
  const d=document.getElementById('s-'+row.dataset.code); if(d) d.classList.toggle('open');
});
$('#stkseg').addEventListener('click', e=>{
  const b=e.target.closest('button'); if(!b) return;
  [...$('#stkseg').children].forEach(x=>x.classList.remove('on'));
  b.classList.add('on'); stkKey=b.dataset.k; renderStk();
});

/* ---------------- 个股财报 ---------------- */
function renderEarn(){
  const rows = (D.earnings && D.earnings.rows) || [];
  if(!rows.length){
    $('#earnlist').innerHTML = '<div style="color:#6E7B6B;font-size:12px;padding:6px 2px">暂无财报数据，请在电脑版点「刷新财报」后再导出</div>';
    $('#earn-note').textContent = '';
    return;
  }
  const st = r => {
    if(r.state==='待公布'){
      if(r.days<=7) return `<b style="color:#2F6B3F;background:#E3EDE1;border-radius:8px;padding:1px 6px">${r.days} 天后</b>`;
      return `<span style="color:#6E7B6B">${r.days} 天后</span>`;
    }
    if(r.state==='已公布') return `<span style="color:#8b95a1">已公布 ${Math.abs(r.days)} 天前</span>`;
    if(r.state==='无财报') return `<span style="color:#c3c9d1">无财报（ETF 或未收录）</span>`;
    return `<span style="color:#8b95a1">${r.last? '上次 '+r.last : '日期未定'}</span>`;
  };
  $('#earnlist').innerHTML = rows.map(r=>`
    <div class="row" data-code="${r.code}">
      <div class="l"><div class="nm">${r.name}${r.shares>0?'':' <span style="color:#9aa3ae;font-size:11px">已清仓</span>'}</div>
        <div class="cd">${r.code}${r.date? ' · '+r.wd : ''}${r.time && r.time!=='未定'? ' · '+r.time : ''}</div></div>
      <div class="r"><div class="v" style="font-size:13px">${r.date? r.date.slice(5) : '—'}</div>
        <div class="s">${st(r)}</div></div>
    </div>
    <div class="det" id="e-${r.code}">
      <div class="g">
        <div><span>财报日期</span><b>${r.date||'待公布'}</b></div>
        <div><span>交易时段</span><b>${r.time||'—'}</b></div>
        <div><span>EPS 预期</span><b>${r.eps||'—'}</b></div>
        <div><span>距今天数</span><b>${r.days===null||r.days===undefined?'—':r.days}</b></div>
        <div><span>持仓</span><b>${r.shares||0} 股</b></div>
        <div><span>状态</span><b>${r.state}</b></div>
      </div>
    </div>`).join('');
  const up = rows.filter(r=>r.state==='待公布').length;
  const soon = rows.filter(r=>r.state==='待公布' && r.days<=7).length;
  $('#earn-note').textContent = `${rows.length} 只 · 待公布 ${up} · 7 天内 ${soon}`;
}
document.getElementById('earnlist').addEventListener('click', e=>{
  const row=e.target.closest('.row'); if(!row) return;
  const d=document.getElementById('e-'+row.dataset.code); if(d) d.classList.toggle('open');
});

/* ---------------- 切换 ---------------- */
const done={};
function show(tab){
  ['pos','yield','daily','stock','earn'].forEach(t=>{
    $('#p-'+t).classList.toggle('hidden', t!==tab);
  });
  [...document.querySelectorAll('.tabbar button')].forEach(b=>b.classList.toggle('on', b.dataset.tab===tab));
  window.scrollTo({top:0});
  if(tab==='yield' && !done.y){ done.y=1; requestAnimationFrame(()=>{drawCum();drawPie();drawRank();}); }
  if(tab==='daily' && !done.d){ done.d=1; requestAnimationFrame(()=>{drawDailyChart();drawStat();drawDailyList();}); }
}
document.querySelector('.tabbar').addEventListener('click', e=>{
  const b=e.target.closest('button'); if(b){ show(b.dataset.tab); location.hash=b.dataset.tab; }
});
const h0=(location.hash||'').replace('#','');
if(['yield','daily','stock','earn'].includes(h0)) show(h0);
window.addEventListener('resize', ()=>{ done.y=0; done.d=0;
  if(!$('#p-yield').classList.contains('hidden')){done.y=1;drawCum();drawPie();}
  if(!$('#p-daily').classList.contains('hidden')){done.d=1;drawDailyChart();}
});

renderPos(); renderStk(); renderEarn();
$('#foot').innerHTML = '数据截至 ' + D.session + ' 收盘 · 导出于 ' + D.exported +
  '<br>行情为导出时最新价，盘中要看实时请用电脑版刷新后重新导出';
})();
</script>
<script>
(function(){
  var items=(D.idx)||((D.indices||{}).items)||[];
  var el=document.getElementById('idx');
  if(el){
    if(!items.length){ el.innerHTML='<span>指数：暂无数据</span>'; }
    else {
      el.innerHTML=items.map(function(it){
        var c=it.c||0, cls=c>=0?'up':'down';
        return '<span>'+it.n+' <b class="'+cls+'">'+
          it.p.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})+
          ' '+((c>=0?'+':'')+c.toFixed(2)+'%')+'</b></span>';
      }).join('');
    }
  }
  setInterval(function(){
    if(document.visibilityState==='visible'){ location.replace(location.pathname+'?t='+Date.now()); }
  }, 180000);
})();
</script>
</body>
</html>
"""

def log_from_store(store):
    """不启界面时用持久化的 daily_log 兜底（没有当日最高/最低区间）"""
    import us_stock_tracker as app
    lg = store.data.get("daily_log") or {}
    out = []
    for ds in sorted(lg):
        r = lg[ds]
        pr = app.principal_on(store.data, ds)
        cum = r["total"] - pr
        out.append({"date": ds, "total": r["total"], "pnl": r["pnl"], "pct": r["pct"],
                    "realized": r.get("realized", 0), "float": r.get("float", 0),
                    "hi": r["pnl"], "lo": r["pnl"], "principal": pr, "cum": cum,
                    "cum_pct": (cum / pr * 100 if pr else 0.0)})
    return out


if __name__ == "__main__":
    import us_stock_tracker as app
    data_path = sys.argv[1] if len(sys.argv) > 1 else app.data_path()
    out_path = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        os.path.dirname(os.path.abspath(data_path)), "手机版_美股跟踪.html")
    st = app.Store(data_path)
    payload = collect(st, {}, log_from_store(st))
    build_html(payload, out_path)
    print("ok", out_path, os.path.getsize(out_path))
