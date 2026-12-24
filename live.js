/* live.js — 手机页自己抓实时报价（腾讯 qt.gtimg.cn，开放 CORS，无需电脑、无需 GitHub 定时）
   作用：手机打开页面即可拿到盘中现价，不依赖台式机「美股跟踪.exe」是否开机。
   做法：读页面里已有的持仓(S.rows)，按 30 秒拉一次现价，就地改 S 与 KPI，再调用页面原有 patchLive() 重绘。 */
(function () {
  'use strict';
  var API = 'https://qt.gtimg.cn/q=';
  var EVERY = 30000, busy = false, fails = 0;

  function hasState() { return typeof S !== 'undefined' && S && Array.isArray(S.rows); }
  function tCode(c) { return 'us' + String(c).replace(/\./g, '$').toUpperCase(); }
  function url() {
    var cs = (S.rows || []).map(function (r) { return r.code; }).filter(Boolean).map(tCode);
    return cs.length ? API + cs.join(',') : '';
  }
  function parse(txt) {
    var out = {}, re = /v_us([A-Za-z0-9\.$]+)="([^"]*)"/g, m;
    while ((m = re.exec(txt))) {
      var code = m[1].replace(/\$/g, '.'), f = m[2].split('~');
      var p = parseFloat(f[3]), pc = parseFloat(f[4]);
      if (!isFinite(p) || p <= 0) continue;
      out[code] = { p: p, pc: (isFinite(pc) && pc > 0) ? pc : null, t: f[30] || '' };
    }
    return out;
  }
  function apply(q) {
    var k = S.kpi || {}, rows = S.rows || [], hit = 0, dSum = 0, qTime = '';
    rows.forEach(function (r) {
      var x = q[r.code]; if (!x) return;
      hit++;
      var sh = Number(r.shares) || 0;
      var old = Number(r.price);
      var dq = isFinite(old) ? (x.p - old) : 0;
      if (Math.abs(dq) > 1e-9) {
        var add = dq * sh;
        dSum += add;
        r.day = (Number(r.day != null ? r.day : r.today) || 0) + add;
        r.today = r.day;
        r.value = (Number(r.value) || 0) + add;
        r.fl = (Number(r.fl) || 0) + add;
        r.cum = (Number(r.cum) || 0) + add;
      }
      r.price = x.p;
      if (x.pc) { r.prev = x.pc; r.chg = (x.p / x.pc - 1) * 100; r.chg_amt = x.p - x.pc; }
      if (x.t) qTime = x.t;
    });
    if (!hit) return 0;
    if (Math.abs(dSum) > 0) {
      ['mv', 'today', 'float', 'cum', 'total'].forEach(function (f) {
        if (k[f] != null) k[f] = Number(k[f]) + dSum;
      });
      var mv = Number(k.mv) || 0;
      rows.forEach(function (r) { if (r.value != null && mv > 0) r.weight = Number(r.value) / mv * 100; });
      if (k.today != null && k.total != null && (k.total - k.today) > 0) k.today_pct = k.today / (k.total - k.today) * 100;
    }
    if (qTime) { try { QT = qTime.slice(11, 19) || QT; } catch (e) { } }
    return hit;
  }
  async function tick() {
    if (!hasState() || busy) return;
    if (document.visibilityState !== 'visible') return;
    var u = url(); if (!u) return;
    busy = true;
    try {
      var r = await fetch(u, { cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      var txt = await r.text();
      var q = parse(txt);
      if (apply(q)) {
        if (typeof patchLive === 'function') patchLive();
        fails = 0;
      }
    } catch (e) {
      fails++;
      if (fails % 5 === 1) console.warn('[live]', e.message);
    } finally { busy = false; }
  }
  function start() {
    if (!hasState()) { setTimeout(start, 800); return; }
    tick();
    setInterval(tick, EVERY);
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') tick();
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
