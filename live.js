/* live.js v7 — 手机页：① 自己抓实时报价（腾讯，30 秒）② 显眼的「刷新行情」悬浮按钮
   手机打开即用，不依赖电脑端「美股跟踪.exe」是否开机，也不依赖 GitHub 定时任务。 */
(function () {
  'use strict';
  var API = 'https://qt.gtimg.cn/q=';
  var EVERY = 30000, busy = false, fails = 0, lastOk = '';

  var CSS = [
    '#fab-refresh{position:fixed;right:12px;bottom:calc(72px + env(safe-area-inset-bottom));z-index:60;',
    'display:flex;align-items:center;gap:9px;padding:11px 16px 11px 13px;border:0;border-radius:999px;',
    'color:#fff;font:600 14px/1.15 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;',
    'background:linear-gradient(135deg,#3ec98a,#2f6f4f 72%);cursor:pointer;overflow:hidden;',
    'box-shadow:0 10px 22px rgba(47,111,79,.35),0 2px 6px rgba(0,0,0,.18);',
    'transition:transform .12s ease,box-shadow .2s ease}',
    '#fab-refresh:active{transform:scale(.94)}',
    '#fab-refresh .fab-ic{display:flex;align-items:center;justify-content:center;width:27px;height:27px;',
    'border-radius:50%;background:rgba(255,255,255,.24);font-size:17px;line-height:1}',
    '#fab-refresh .fab-txt{display:flex;flex-direction:column;align-items:flex-start;line-height:1.15}',
    '#fab-refresh .fab-txt b{font-size:14px;letter-spacing:.4px}',
    '#fab-refresh .fab-txt i{font-style:normal;font-size:10px;opacity:.88;font-weight:500;margin-top:2px;white-space:nowrap}',
    '#fab-refresh .fab-ring{position:absolute;inset:0;border-radius:999px;pointer-events:none;',
    'animation:fabPulse 2.6s ease-out infinite}',
    '@keyframes fabPulse{0%{box-shadow:0 0 0 0 rgba(62,201,138,.55)}70%{box-shadow:0 0 0 15px rgba(62,201,138,0)}100%{box-shadow:0 0 0 0 rgba(62,201,138,0)}}',
    '#fab-refresh.spin .fab-ic{animation:fabSpin .9s linear infinite}',
    '@keyframes fabSpin{to{transform:rotate(360deg)}}',
    '[data-theme="night"] #fab-refresh{background:linear-gradient(135deg,#5ef0a0,#166534 74%);color:#04210f;',
    'box-shadow:0 10px 24px rgba(74,222,128,.28),0 2px 6px rgba(0,0,0,.5)}',
    '[data-theme="night"] #fab-refresh .fab-ic{background:rgba(0,0,0,.16)}',
    'body{padding-bottom:calc(120px + env(safe-area-inset-bottom))!important}'
  ].join('');

  function hasState() { return typeof S !== 'undefined' && S && Array.isArray(S.rows); }
  function tCode(c) { return 'us' + String(c).replace(/\./g, '$').toUpperCase(); }
  function url() {
    var cs = (S.rows || []).map(function (r) { return r.code; }).filter(Boolean).map(tCode);
    return cs.length ? API + cs.join(',') : '';
  }
  function setTime(txt) {
    var el = document.getElementById('fab-time');
    if (el) el.textContent = txt;
  }
  function ensureCss() {
    if (document.getElementById('live-css')) return;
    var s = document.createElement('style');
    s.id = 'live-css';
    s.textContent = CSS;
    document.head.appendChild(s);
  }
  function ensureFab() {
    var b = document.getElementById('fab-refresh');
    if (b) return b;
    ensureCss();
    b = document.createElement('button');
    b.id = 'fab-refresh';
    b.type = 'button';
    b.innerHTML = '<span class="fab-ring"></span><span class="fab-ic">⟳</span>' +
      '<span class="fab-txt"><b>刷新行情</b><i id="fab-time">正在连数据…</i></span>';
    document.body.appendChild(b);
    b.addEventListener('click', function () {
      b.classList.add('spin');
      setTime('正在刷新…');
      try {
        var src = document.getElementById('btn-refresh');
        if (src) src.click();
      } catch (e) { }
      tick();
      try {
        var st = window.__qSrc ? '　源时间 ' + window.__qSrc : '';
        if (typeof toast === 'function') setTimeout(function () {
          var src = window.__qSrc ? String(window.__qSrc).slice(5, 16) : '—';
          var pull = window.__qPull || (typeof QT !== 'undefined' && QT ? String(QT).slice(0, 8) : '—');
          toast('报价源时间：' + src + '\n本次拉取：' + pull);
        }, 900);
      } catch (e) { }
      setTimeout(function () { b.classList.remove('spin'); }, 1500);
    });
    return b;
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
    /* 腾讯美股接口的时间字段停在上一交易日收盘（2026-12-24 13:00:01），
       只作来源时间记录，不再写进顶栏“行情”时间，避免看起来像停更 */
    if (qTime) { try { window.__qSrc = qTime; } catch (e) { } }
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
      var hit = apply(parse(txt));
      if (hit) {
        lastOk = new Date().toTimeString().slice(0, 8);
        try { QT = lastOk; window.__qPull = lastOk; } catch (e) { }   /* 本机最近一次成功拉价时间 */
        if (typeof patchLive === 'function') patchLive();
        fails = 0;
        try { if (typeof _qFails !== 'undefined') _qFails = 99; } catch (e) { }
        setTime('行情 ' + lastOk + ' · 实时');
      } else {
        setTime('行情暂时取不到');
      }
    } catch (e) {
      fails++;
      setTime('取行情失败（第 ' + fails + ' 次）');
    } finally { busy = false; }
  }
  function start() {
    ensureFab();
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
