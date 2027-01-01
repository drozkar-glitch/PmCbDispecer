# STAVITEL_WIN_APP: PmCbDispecer
"""HTML, PWA Service Worker a 3D SVG sablona pro mobilni webovy dispecink CB + KI pres Wi-Fi a VPN."""

FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<defs>
  <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="#1e3a5f"/><stop offset="100%" stop-color="#0b1324"/>
  </linearGradient>
  <linearGradient id="sh" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="#06b6d4"/><stop offset="100%" stop-color="#0e7490"/>
  </linearGradient>
</defs>
<rect x="4" y="4" width="56" height="56" rx="14" fill="url(#bg)" stroke="#38bdf8" stroke-width="2"/>
<polygon points="32,11 49,17 47,36 32,53 17,36 15,17" fill="#f59e0b"/>
<polygon points="32,15 45,20 43,35 32,48 21,35 19,20" fill="url(#sh)"/>
<circle cx="32" cy="31" r="7" fill="#10b981"/>
</svg>"""

PWA_SW_JS = r"""const CACHE_NAME = 'pmcb-dispecer-v13';
const SHELL_ASSETS = ['/', '/favicon.svg', '/icon-192.png', '/icon-512.png', '/manifest.webmanifest'];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE_NAME).then((c) => c.addAll(SHELL_ASSETS)).catch(() => {}));
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET' || url.pathname.startsWith('/api/')) return;
  event.respondWith(
    fetch(event.request).then((resp) => {
      if (resp && resp.status === 200) {
        const copy = resp.clone();
        caches.open(CACHE_NAME).then((c) => c.put(event.request, copy)).catch(() => {});
      }
      return resp;
    }).catch(() => caches.match(event.request).then((r) => r || caches.match('/')))
  );
});
"""

MOBILE_WEB_HTML = r"""<!DOCTYPE html>
<html lang="cs">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0b1120" id="meta-theme-color">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="CB Dispečer">
<title>PM CB Dispečer</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png">
<link rel="apple-touch-icon" href="/icon-192.png">
<style>
:root {
  --bg: #f1f5f9; --card: #ffffff; --text: #0f172a; --sub: #475569; --brd: #cbd5e1;
  --acc: #0284c7; --ok: #059669; --warn: #d97706; --err: #dc2626; --inp: #f8fafc;
}
html[data-theme="dark"] {
  --bg: #0b1120; --card: #151f32; --text: #f8fafc; --sub: #94a3b8; --brd: #293548;
  --acc: #38bdf8; --ok: #10b981; --warn: #f59e0b; --err: #ef4444; --inp: #0f172a;
}
* { box-sizing: border-box; }
body {
  margin: 0; padding: 12px; font-family: "Segoe UI", system-ui, sans-serif;
  background: var(--bg); color: var(--text); max-width: 620px; margin-inline: auto;
}
.card { background: var(--card); border: 1px solid var(--brd); border-radius: 16px; padding: 12px; margin-bottom: 10px; }
.title-row { display: flex; align-items: center; gap: 9px; margin-bottom: 9px; }
.dot { width: 11px; height: 11px; border-radius: 50%; background: var(--sub); flex-shrink: 0; }
.dot.ok { background: var(--ok); box-shadow: 0 0 8px var(--ok); }
.dot.warn { background: var(--warn); }
.dot.err { background: var(--err); }
.title-txt { font-weight: 700; font-size: 16px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: 1; }
.theme-bar { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }
.tbtn { border: 1px solid var(--brd); background: var(--inp); color: var(--sub); border-radius: 10px; padding: 7px 6px; font-size: 12px; font-weight: 700; cursor: pointer; }
.tbtn.active { border-color: var(--acc); color: var(--acc); }
.tbtn.armed-w { border-color: var(--ok); color: var(--ok); }
.grid3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 7px; margin-bottom: 8px; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.grid5 { display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; margin: 8px 0; }
.wbtn { border: 1px solid var(--brd); background: var(--inp); color: var(--text); border-radius: 11px; padding: 8px 6px; font-size: 13px; font-weight: 700; cursor: pointer; text-align: center; }
.wbtn.armed-w { border-color: var(--ok); background: rgba(16, 185, 129, 0.10); }
.wbtn.sel { border: 2px solid var(--acc); }
.wbtn small { display: block; font-size: 11px; color: var(--sub); font-weight: 600; margin-top: 2px; }
.wbtn.live small { color: var(--ok); }
.ivbtn { border: 1px solid var(--brd); background: var(--inp); color: var(--text); border-radius: 10px; padding: 8px 4px; font-size: 12px; font-weight: 700; cursor: pointer; text-align: center; }
.ivbtn.sel { border: 1.5px solid var(--ok); color: var(--ok); }
.badges { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
.badge { font-size: 12px; font-weight: 700; padding: 4px 9px; border-radius: 999px; border: 1px solid var(--brd); background: var(--inp); }
.badge.clickable { cursor: pointer; user-select: none; }
.badge.active-pill { border-color: var(--acc); color: var(--acc); }
.stats-panel { background: var(--inp); border: 1px solid var(--brd); border-radius: 12px; padding: 9px 11px; margin: 4px 0 8px; display: none; }
.stats-row { display: flex; justify-content: space-between; align-items: center; font-size: 12px; padding: 4px 0; border-top: 1px solid var(--brd); }
.badge.ok { border-color: var(--ok); color: var(--ok); }
.badge.warn { border-color: var(--warn); color: var(--warn); }
.badge.err { border-color: var(--err); color: var(--err); }
.status-box { font-size: 14px; font-weight: 700; line-height: 1.35; margin: 4px 0; }
.sub { font-size: 12px; color: var(--sub); }
.sep { border: none; border-top: 1px solid var(--brd); margin: 10px 0; }
.btn { width: 100%; border: 1px solid var(--brd); border-radius: 12px; padding: 11px 10px; font-size: 13px; font-weight: 700; cursor: pointer; background: var(--inp); color: var(--text); }
.btn-main { background: var(--ok); color: #fff; border-color: var(--ok); font-size: 14px; }
.btn-main.armed { background: var(--warn); border-color: var(--warn); }
.btn-stop { background: var(--err); color: #fff; border-color: var(--err); font-size: 14px; }
.btn-acc { background: var(--acc); color: #fff; border-color: var(--acc); }
.btn.active { border-color: var(--acc); box-shadow: inset 0 0 0 1px var(--acc); }
.trow { display: flex; justify-content: space-between; align-items: center; padding: 6px 0; border-bottom: 1px solid var(--brd); font-size: 13px; }
.trow:last-child { border-bottom: none; }
.lim-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 8px 0; }
.lim-grid label { display: block; font-size: 11px; color: var(--sub); font-weight: 600; margin-bottom: 4px; }
.inp { width: 100%; padding: 8px; border-radius: 9px; border: 1px solid var(--brd); background: var(--inp); color: var(--text); font-weight: 700; }
.prev-wrap { position: relative; margin-top: 8px; display: none; }
#preview-img { width: 100%; display: block; border-radius: 10px; border: 1px solid var(--brd); user-select: none; -webkit-user-drag: none; }
#preview-img.clickable { border: 2px solid var(--warn); cursor: crosshair; }
.tap-dot { position: absolute; width: 18px; height: 18px; border-radius: 50%; border: 2px solid #fff; background: rgba(245,158,11,0.75); transform: translate(-50%,-50%); pointer-events: none; display: none; }
.foot { text-align: center; font-size: 12px; color: var(--sub); padding: 8px 0 14px; }
</style>
</head>
<body>
<div class="card">
  <div class="title-row">
    <span class="dot" id="dot"></span>
    <span class="title-txt" id="hdr-title">CB Dispečer • Svět H</span>
  </div>
  <div class="theme-bar">
    <button class="tbtn" data-m="auto">🌗 Auto</button>
    <button class="tbtn" data-m="light">☀️ Den</button>
    <button class="tbtn" data-m="dark">🌙 Noc</button>
  </div>
</div>

<div class="card">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
    <b style="font-size:13px;">🌍 Světy FoE (priorita H)</b>
    <button class="tbtn" id="btn-extra-w" style="padding:4px 9px;">⋯ Další (C až G)</button>
  </div>
  <div class="grid3" id="w-primary"></div>
  <div class="badges" id="w-extra" style="display:none;margin-bottom:8px;"></div>
  <div class="grid2">
    <button class="btn" id="btn-focus-w">🖥️ Okno do popředí</button>
    <button class="btn btn-acc" id="btn-new-w">🪟 Nové okno</button>
  </div>
</div>

<div class="card">
  <div class="badges">
    <span class="badge" id="b-auto">F9: VYPNUTO</span>
    <span class="badge" id="b-cbt" style="display:none">🎯 Start CB</span>
    <span class="badge" id="b-ki">⚡ KI: VYP</span>
    <span class="badge" id="b-att">Oslabení: ?</span>
    <span class="badge" id="b-season" style="display:none"></span>
    <span class="badge clickable" id="b-fights" title="Ťuknutím zobrazíš statistiku celého CB">CB dnes: 0 ▾</span>
  </div>
  <div class="stats-panel" id="cb-stats-box"></div>
  <div class="status-box" id="st-main">Načítám stav serveru...</div>
  <div class="sub" id="st-sub">Čekám na spojení...</div>
</div>

<div class="card">
  <div class="grid2" style="margin-bottom:8px;">
    <button class="btn btn-main" id="btn-f9">▶ Zapnout F9</button>
    <button class="btn btn-stop" id="btn-stop">🛑 Nouzový STOP</button>
  </div>
  <button class="btn btn-acc" id="btn-enter-cb" style="margin-bottom:8px;">⚔️ Vstoupit do CB z města</button>
  <div class="grid2">
    <button class="btn" id="btn-wake">🌐 Probudit FoE</button>
    <button class="btn" id="btn-lt">🧭 Srovnat (LT)</button>
  </div>
</div>

<div class="card">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;">
    <b style="font-size:13px;">🎯 Start kola CB &amp; Zkouška (více světů • priorita H)</b>
    <span class="badge" id="b-cbt-state">⏸ VYPNUTO</span>
  </div>
  <div class="sub" style="margin-bottom:5px;font-weight:600;">Fronta světů pro start CB (ťuknutím přidáš/odebereš svět):</div>
  <div class="badges" id="cbt-queue-chips" style="margin-bottom:8px;"></div>
  <div class="grid2" style="margin-bottom:8px;">
    <div>
      <label style="display:block;font-size:11px;color:var(--sub);font-weight:600;margin-bottom:4px;">Upravit zkoušku světa</label>
      <select class="inp" id="sel-cbt-world">
        <option value="H">Svět H (cz8)</option>
        <option value="A">Svět A (cz1)</option>
        <option value="B">Svět B (cz2)</option>
        <option value="C">Svět C (cz3)</option>
        <option value="D">Svět D (cz4)</option>
        <option value="E">Svět E (cz5)</option>
        <option value="F">Svět F (cz6)</option>
        <option value="G">Svět G (cz7)</option>
      </select>
    </div>
    <div>
      <label style="display:block;font-size:11px;color:var(--sub);font-weight:600;margin-bottom:4px;">Zkouška (1–50)</label>
      <input type="number" class="inp" id="in-cbt-trial" min="1" max="50" value="50">
    </div>
  </div>
  <button class="btn btn-acc" id="btn-cbt-nextday" style="margin-bottom:7px;">📅 Změnit zkoušku na další den (T)</button>
  <div class="grid2" style="margin-bottom:7px;">
    <button class="btn" id="btn-cbt-save">💾 Uložit zkoušku</button>
    <button class="btn btn-main" id="btn-cbt-arm">🎯 Zapnout start CB</button>
  </div>
  <div class="sub" id="cbt-note">Před 8:00 zkontroluje/restartuje Chrome, spustí nové kolo CB podle priority (H vždy 1.), nahraje profil světa a předá do F9.</div>
</div>

<div class="card">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;">
    <b style="font-size:13px;">🌀 Kvantové invaze (KI • Artilerie)</b>
    <span class="badge" id="b-ki-fights">KI bojů: 0</span>
  </div>
  <div class="grid2" style="margin-bottom:7px;">
    <button class="btn btn-main" id="btn-ki-toggle">⚡ Zapnout KI (F6)</button>
    <button class="btn btn-acc" id="btn-enter-ki">🌀 Vstoupit do KI</button>
  </div>
  <div class="sub" id="ki-note">Otevři bojový uzel v KI (nebo ťukni v náhledu níže) a zapni KI Automat.</div>
</div>

<div class="card">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:7px;gap:6px;">
    <b style="font-size:13px;" id="prof-card-title">⚔️ Bojový profil &amp; Priorita (Svět H)</b>
    <span class="badge" id="b-prio-rank">🥇 #1</span>
  </div>
  <div class="grid2" style="margin-bottom:7px;">
    <button class="btn" id="btn-prio-up">▲ Vyšší priorita</button>
    <button class="btn" id="btn-prio-down">▼ Nižší priorita</button>
  </div>
  <div class="sub" id="prio-order-note" style="margin-bottom:8px;">Pořadí: H → A → B → C → D → E → F → G</div>
  <button class="btn" id="btn-mode" style="margin-bottom:7px;">🎯 Cíl: JEN TERČE</button>
  <button class="btn" id="btn-guard-center" style="margin-bottom:7px;">🛡️ Střed 1–2: NEHLÍDAT</button>
  <button class="btn" id="btn-mark20" style="margin-bottom:7px;">🎯 Značit 20% sektory: VYP</button>
  <div style="display:flex;gap:7px;margin-bottom:7px;">
    <button class="btn" id="btn-chat-cb" style="flex:1;">📢 Chat CB (5m • 🏹): VYP</button>
    <button class="btn btn-acc" id="btn-chat-now" style="width:auto;padding:10px 14px;" title="Hned vypsat zamčené 🎯 20% sektory do vlákna Cechovní bitvy">📢 Teď</button>
  </div>
  <div class="grid2" style="margin-bottom:7px;">
    <button class="btn" id="btn-unl">♾️ Bez limitů: VYP</button>
    <button class="btn" id="btn-camps">🏰 Oblehy: VYP</button>
  </div>
  <button class="btn" id="btn-camp-mode" style="margin-bottom:7px;">🏰 Režim oblehů: 2× Polní tábor</button>
  <button class="btn" id="btn-panel-vis" style="margin-bottom:9px;">👁️ Panel Štítu ve hře: SKRYTÝ</button>
  <hr class="sep">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:6px;">
    <b style="font-size:12.5px;">🤝 Spojenci v tomto CB (okolí domečku)</b>
    <span class="sub" id="ally-round-hint">jen toto CB</span>
  </div>
  <div class="badges" id="ally-guilds-chips" style="margin-bottom:2px;"></div>
</div>

<div class="card">
  <div style="font-weight:700;font-size:13px;margin-bottom:6px;">Sledované sektory v CB</div>
  <div id="targets-box" class="sub">Žádná telemetrie ze hry.</div>
</div>

<div class="card">
  <div style="font-weight:700;font-size:13px;">Limity autopilota</div>
  <div class="lim-grid">
    <div><label>Postih %</label><input type="number" class="inp" id="in-pen" min="0" max="100" value="20"></div>
    <div><label>Stop osl.</label><input type="number" class="inp" id="in-att" min="1" max="5000" value="110"></div>
    <div><label>Rezerva</label><input type="number" class="inp" id="in-mar" min="0" max="50" value="0"></div>
  </div>
  <button class="btn btn-acc" id="btn-save-lim">💾 Uložit limity do hry</button>
</div>

<div class="card">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;">
    <b style="font-size:13px;">💻 Obrazovka a údržba Chrome</b>
    <span class="badge" id="b-wd">♻️ 60m</span>
  </div>
  <div class="grid2">
    <button class="btn" id="btn-disp-off">🌙 Zhasnout displej</button>
    <button class="btn" id="btn-disp-on">☀️ Rozsvítit displej</button>
  </div>
  <hr class="sep">
  <div style="font-weight:700;font-size:12.5px;">♻️ Automatický restart Chrome při nečinnosti (F9)</div>
  <div class="grid5" id="wd-intervals">
    <button class="ivbtn" data-iv="0">Vyp</button>
    <button class="ivbtn" data-iv="45">45m</button>
    <button class="ivbtn" data-iv="60">60m</button>
    <button class="ivbtn" data-iv="90">90m</button>
    <button class="ivbtn" data-iv="120">120m</button>
  </div>
  <button class="btn" id="btn-restart-foe" style="margin-bottom:8px;">🔄 Restartovat FoE hned (→ CB)</button>
  <div class="sub" id="wd-note" style="margin-bottom:8px;"></div>
  <div class="grid2">
    <button class="btn" id="btn-prev">📺 Živý náhled PC</button>
    <button class="btn" id="btn-remote-arm" style="display:none;">👆 Klik do PC: VYP</button>
  </div>
  <div class="prev-wrap" id="prev-wrap">
    <img id="preview-img" alt="Náhled FoE">
    <span class="tap-dot" id="tap-dot"></span>
  </div>
  <div class="sub" id="click-note" style="margin-top:6px;display:none;"></div>
</div>

<div class="foot">© 2026 Created by Pavel Mareš</div>

<script>
const PRIMARY_W = [{l:'A',c:'cz1'},{l:'B',c:'cz2'},{l:'H',c:'cz8'}];
const EXTRA_W = [{l:'C',c:'cz3'},{l:'D',c:'cz4'},{l:'E',c:'cz5'},{l:'F',c:'cz6'},{l:'G',c:'cz7'}];
let selectedWorld = localStorage.getItem('pmcb_sel_world') || 'H';
let syncedFirst = false, showExtraW = false, showPreview = false, remoteClickArmed = false, showCbStats = false, lastState = null, editingInputs = false;

if ('serviceWorker' in navigator && window.isSecureContext) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}

function fmtCountdown(sec) {
  if (!sec || sec <= 0) return 'čeká na klid';
  const m = Math.floor(sec / 60), s = sec % 60;
  return m >= 1 ? `${m}m ${String(s).padStart(2, '0')}s` : `${s}s`;
}

function applyTheme(mode) {
  localStorage.setItem('pmcb_vpn_theme', mode);
  const dark = mode === 'dark' || (mode === 'auto' && window.matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
  document.getElementById('meta-theme-color').setAttribute('content', dark ? '#0b1120' : '#f1f5f9');
  document.querySelectorAll('[data-m]').forEach(b => b.classList.toggle('active', b.dataset.m === mode));
}
document.querySelectorAll('[data-m]').forEach(b => b.onclick = () => applyTheme(b.dataset.m));
applyTheme(localStorage.getItem('pmcb_vpn_theme') || 'auto');

let editingCbt = false, cbtSyncedOnce = false;
['sel-cbt-world', 'in-cbt-trial'].forEach(id => {
  const el = document.getElementById(id);
  el.addEventListener('focus', () => editingCbt = true);
  el.addEventListener('blur', () => setTimeout(() => editingCbt = false, 1200));
});
['in-pen', 'in-att', 'in-mar'].forEach(id => {
  const el = document.getElementById(id);
  el.addEventListener('focus', () => editingInputs = true);
  el.addEventListener('blur', () => setTimeout(() => editingInputs = false, 1200));
});

async function postAction(payload) {
  try {
    const r = await fetch('/api/action', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    const j = await r.json().catch(() => ({}));
    await refreshStatus();
    return j;
  } catch (_) { return {}; }
}

function pickWorld(ltr) {
  selectedWorld = ltr;
  lastLimWorld = '';
  localStorage.setItem('pmcb_sel_world', ltr);
  const autoRunning = Boolean(lastState?.autoToggle || (Array.isArray(lastState?.watchedWorlds) && lastState.watchedWorlds.length > 0));
  postAction({action: 'select_world', world: ltr, focusWindow: !autoRunning});
}

let lastLimWorld = '';
function toggleCbtQueueWorld(ltr) {
  document.getElementById('sel-cbt-world').value = ltr;
  const byW = lastState?.cbTrial?.trialsByWorld || {};
  if (byW[ltr] !== undefined) document.getElementById('in-cbt-trial').value = byW[ltr];
  postAction({action: 'toggle_cb_trial_world', world: ltr});
}
function toggleWorldAlly(gid) {
  postAction({action: 'toggle_world_ally', world: selectedWorld, guildId: Number(gid) || 0});
}

document.getElementById('btn-extra-w').onclick = () => {
  showExtraW = !showExtraW;
  document.getElementById('w-extra').style.display = showExtraW ? 'flex' : 'none';
};
document.getElementById('b-fights').onclick = () => {
  showCbStats = !showCbStats;
  document.getElementById('cb-stats-box').style.display = showCbStats ? 'block' : 'none';
  document.getElementById('b-fights').classList.toggle('active-pill', showCbStats);
  if (lastState) refreshStatus();
};
document.getElementById('btn-focus-w').onclick = () => postAction({action: 'select_world', world: selectedWorld, focusWindow: true});
document.getElementById('btn-new-w').onclick = () => postAction({action: 'open_world_window', world: selectedWorld, newWindow: true});
document.getElementById('btn-f9').onclick = () => postAction({action: 'toggle_auto', world: selectedWorld});
document.getElementById('btn-stop').onclick = () => postAction({action: 'emergency_stop'});
document.getElementById('btn-enter-cb').onclick = () => postAction({action: 'enter_cb', world: selectedWorld});
document.getElementById('btn-wake').onclick = () => postAction({action: 'wake_foe', world: selectedWorld});
document.getElementById('btn-lt').onclick = () => postAction({action: 'align_lt', world: selectedWorld});
document.getElementById('sel-cbt-world').onchange = (ev) => {
  const w = ev.target.value || 'H';
  const byW = lastState?.cbTrial?.trialsByWorld || {};
  if (byW[w] !== undefined) document.getElementById('in-cbt-trial').value = byW[w];
};
document.getElementById('btn-cbt-save').onclick = () => {
  editingCbt = false;
  const w = document.getElementById('sel-cbt-world').value || 'H';
  const tr = Math.max(1, Math.min(50, Number(document.getElementById('in-cbt-trial').value) || 50));
  document.getElementById('in-cbt-trial').value = tr;
  postAction({action: 'save_cb_trial', world: w, trial: tr});
};
document.getElementById('btn-cbt-nextday').onclick = () => {
  editingCbt = false;
  const w = document.getElementById('sel-cbt-world').value || 'H';
  const tr = Math.max(1, Math.min(50, Number(document.getElementById('in-cbt-trial').value) || 50));
  document.getElementById('in-cbt-trial').value = tr;
  postAction({action: 'set_next_day_trial', world: w, trial: tr});
};
document.getElementById('btn-cbt-arm').onclick = () => {
  editingCbt = false;
  const armed = Boolean(lastState?.cbTrial?.armed);
  if (armed) {
    postAction({action: 'disarm_cb_trial'});
  } else {
    const w = document.getElementById('sel-cbt-world').value || 'H';
    const tr = Math.max(1, Math.min(50, Number(document.getElementById('in-cbt-trial').value) || 50));
    document.getElementById('in-cbt-trial').value = tr;
    const curQueued = Array.isArray(lastState?.cbTrial?.queuedWorlds) ? [...lastState.cbTrial.queuedWorlds] : [];
    if (!curQueued.includes(w)) curQueued.push(w);
    selectedWorld = w;
    localStorage.setItem('pmcb_sel_world', w);
    postAction({action: 'arm_cb_trial', world: w, trial: tr, worlds: curQueued});
  }
};
document.getElementById('btn-ki-toggle').onclick = () => postAction({action: 'toggle_ki', world: selectedWorld});
document.getElementById('btn-enter-ki').onclick = () => postAction({action: 'enter_ki', world: selectedWorld});
document.getElementById('btn-prio-up').onclick = () => postAction({action: 'move_world_priority', world: selectedWorld, direction: 'up'});
document.getElementById('btn-prio-down').onclick = () => postAction({action: 'move_world_priority', world: selectedWorld, direction: 'down'});
function fmtCampModeLabel(mode, worldLtr) {
  const m = String(mode || 'classic').toLowerCase();
  if (m === 'vp') return `🏆 Režim oblehů (${worldLtr}): Max. body/h (až 3 pole • <80k stop)`;
  if (m === 'goods') return `📦 Režim oblehů (${worldLtr}): Šetřit surky (max 2 • <80k stop)`;
  return `🏰 Režim oblehů (${worldLtr}): 2× Polní tábor (<80k stop)`;
}
document.getElementById('btn-mode').onclick = () => postAction({action: 'update_world_profile', world: selectedWorld, patch: {fightUnmarked: !Boolean(lastState?.telemetry?.fightUnmarked)}});
document.getElementById('btn-guard-center').onclick = () => postAction({action: 'update_world_profile', world: selectedWorld, patch: {guardCenterRings: !Boolean(lastState?.telemetry?.guardCenterRings)}});
document.getElementById('btn-mark20').onclick = () => postAction({action: 'update_world_profile', world: selectedWorld, patch: {autoMarkTarget20: !Boolean(lastState?.telemetry?.autoMarkTarget20)}});
document.getElementById('btn-chat-cb').onclick = () => postAction({action: 'update_world_profile', world: selectedWorld, patch: {autoAnnounceCbChat: !Boolean(lastState?.telemetry?.autoAnnounceCbChat)}});
document.getElementById('btn-chat-now').onclick = () => postAction({action: 'announce_cb_chat_now', world: selectedWorld});
document.getElementById('btn-unl').onclick = () => postAction({action: 'update_world_profile', world: selectedWorld, patch: {ignoreLimits: !Boolean(lastState?.telemetry?.ignoreLimits)}});
document.getElementById('btn-camps').onclick = () => postAction({action: 'update_world_profile', world: selectedWorld, patch: {autoBuildCamps: !Boolean(lastState?.telemetry?.autoBuildCamps)}});
document.getElementById('btn-camp-mode').onclick = () => {
  const order = ['classic', 'vp', 'goods'];
  const cur = String(lastState?.telemetry?.campBuildMode || 'classic').toLowerCase();
  const idx = order.indexOf(cur);
  const next = order[(idx >= 0 ? idx + 1 : 1) % order.length];
  postAction({action: 'update_world_profile', world: selectedWorld, patch: {campBuildMode: next}});
};
document.getElementById('btn-panel-vis').onclick = () => postAction({action: 'update_world_profile', world: selectedWorld, patch: {panelHidden: !Boolean(lastState?.telemetry?.panelHidden ?? true)}});
document.getElementById('btn-save-lim').onclick = () => {
  editingInputs = false;
  postAction({
    action: 'update_world_profile',
    world: selectedWorld,
    patch: {
      maxPenalty: Number(document.getElementById('in-pen').value) || 20,
      maxAttrition: Number(document.getElementById('in-att').value) || 110,
      stopMargin: Number(document.getElementById('in-mar').value) || 0
    }
  });
};
document.getElementById('btn-disp-off').onclick = () => postAction({action: 'display_off'});
document.getElementById('btn-disp-on').onclick = () => postAction({action: 'display_on'});
document.querySelectorAll('[data-iv]').forEach(b => {
  b.onclick = () => postAction({action: 'set_watchdog_interval', intervalMin: Number(b.dataset.iv) || 0});
});
document.getElementById('btn-restart-foe').onclick = () => {
  if (lastState?.watchdog?.restarting) return;
  if (confirm(`Čistě zavřít a znovu otevřít Svět ${selectedWorld} v Chrome s návratem do mapy CB?`)) {
    postAction({action: 'restart_browser_now', world: selectedWorld});
  }
};

const prevWrap = document.getElementById('prev-wrap');
const prevImg = document.getElementById('preview-img');
const btnRemoteArm = document.getElementById('btn-remote-arm');
const clickNote = document.getElementById('click-note');
const tapDot = document.getElementById('tap-dot');

function syncRemoteArmUi() {
  btnRemoteArm.style.display = showPreview ? 'block' : 'none';
  clickNote.style.display = (showPreview && remoteClickArmed) ? 'block' : 'none';
  btnRemoteArm.textContent = remoteClickArmed ? '👆 Klik do PC: ZAP' : '👆 Klik do PC: VYP';
  btnRemoteArm.classList.toggle('active', remoteClickArmed);
  prevImg.classList.toggle('clickable', remoteClickArmed);
  if (showPreview && remoteClickArmed && !clickNote.textContent) {
    clickNote.textContent = 'Ťukni do náhledu pro kliknutí myší na PC (např. na uzel v KI).';
  }
}

document.getElementById('btn-prev').onclick = () => {
  showPreview = !showPreview;
  if (!showPreview) remoteClickArmed = false;
  prevWrap.style.display = showPreview ? 'block' : 'none';
  document.getElementById('btn-prev').classList.toggle('active', showPreview);
  syncRemoteArmUi();
  if (showPreview) prevImg.src = '/api/screenshot.jpg?t=' + Date.now();
};

btnRemoteArm.onclick = () => {
  remoteClickArmed = !remoteClickArmed;
  syncRemoteArmUi();
};

prevImg.addEventListener('click', async (ev) => {
  if (!showPreview || !remoteClickArmed) return;
  const rect = prevImg.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const nx = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
  const ny = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));
  tapDot.style.left = (nx * 100) + '%';
  tapDot.style.top = (ny * 100) + '%';
  tapDot.style.display = 'block';
  setTimeout(() => { tapDot.style.display = 'none'; }, 650);
  clickNote.textContent = '👆 Odesílám klik na PC...';
  const res = await postAction({action: 'remote_click', world: selectedWorld, nx, ny});
  if (res && res.x !== undefined) {
    clickNote.textContent = `👆 Kliknuto na PC: X=${res.x}, Y=${res.y}`;
  }
  setTimeout(() => { if (showPreview) prevImg.src = '/api/screenshot.jpg?t=' + Date.now(); }, 320);
  setTimeout(() => { if (showPreview) prevImg.src = '/api/screenshot.jpg?t=' + Date.now(); }, 900);
});

function renderWorldButtons(worldsArr, watchedArr) {
  const wMap = {};
  (worldsArr || []).forEach(w => wMap[w.letter] = w);
  const wSet = new Set(Array.isArray(watchedArr) ? watchedArr : []);
  document.getElementById('w-primary').innerHTML = PRIMARY_W.map(spec => {
    const rt = wMap[spec.l] || {};
    const live = Boolean(rt.online);
    const armed = Boolean(rt.f9Armed || wSet.has(spec.l));
    const sub = armed
      ? (live && rt.attrition != null ? `F9 • Osl. ${rt.attrition}` : 'F9 hlídá')
      : (live ? (rt.attrition != null ? `Osl. ${rt.attrition}` : (rt.inCbMap ? 'Mapa CB' : 'Ve městě')) : `${spec.c} • vyp`);
    const ic = armed ? '🎯' : (live ? '🟢' : '⚪');
    return `<button class="wbtn ${selectedWorld === spec.l ? 'sel' : ''} ${armed ? 'armed-w' : ''} ${(live || armed) ? 'live' : ''}" onclick="pickWorld('${spec.l}')">` +
      `${ic} Svět ${spec.l}<small>${sub}</small></button>`;
  }).join('');
  document.getElementById('w-extra').innerHTML = EXTRA_W.map(spec => {
    const rt = wMap[spec.l] || {};
    const live = Boolean(rt.online);
    const armed = Boolean(rt.f9Armed || wSet.has(spec.l));
    const ic = armed ? '🎯 ' : (live ? '🟢 ' : '');
    return `<button class="tbtn ${selectedWorld === spec.l ? 'active' : ''} ${armed ? 'armed-w' : ''}" onclick="pickWorld('${spec.l}')">${ic}${spec.l} (${spec.c})</button>`;
  }).join('');
}

async function refreshStatus() {
  try {
    const r = await fetch('/api/status?world=' + encodeURIComponent(selectedWorld), {cache: 'no-store'});
    const s = await r.json();
    lastState = s;
    if (!syncedFirst && s.activeWorld) { selectedWorld = s.activeWorld; syncedFirst = true; }
    const t = s.telemetry || {};
    const wd = s.watchdog || {};
    const ki = s.ki || {};
    const cbt = s.cbTrial || {};
    const watchedList = Array.isArray(s.watchedWorlds) ? s.watchedWorlds : (s.autoToggle && s.activeWorld ? [s.activeWorld] : []);
    const on = Boolean(s.autoToggle || watchedList.length > 0);
    const thisWatched = (typeof s.worldWatched === 'boolean') ? s.worldWatched : (watchedList.includes(selectedWorld) || (Boolean(s.autoToggle) && !Array.isArray(s.watchedWorlds)));
    const kiOn = Boolean(ki.active);
    const cbtOn = Boolean(cbt.armed);

    document.getElementById('dot').className = 'dot ' + ((on || kiOn || cbtOn) ? 'ok' : (s.foeWindowFound ? 'warn' : 'err'));
    const execSuffix = (on && s.execWorld && watchedList.length > 1) ? ` (běží ${s.execWorld})` : '';
    document.getElementById('hdr-title').textContent = `CB Dispečer • Svět ${selectedWorld}${execSuffix}`;
    renderWorldButtons(s.worlds, watchedList);

    const bAuto = document.getElementById('b-auto');
    bAuto.textContent = watchedList.length > 1
      ? `🟢 F9: ${watchedList.join(', ')}`
      : (watchedList.length === 1 ? `🟢 F9: Svět ${watchedList[0]}` : (on ? '🟢 F9: ZAPNUTO' : '⏸ F9: VYPNUTO'));
    bAuto.className = 'badge ' + (on ? 'ok' : 'warn');

    const bKi = document.getElementById('b-ki');
    bKi.textContent = kiOn ? '🟢 KI: ZAPNUTO' : '⏸ KI: VYP';
    bKi.className = 'badge ' + (kiOn ? 'ok' : '');

    const att = (t.attrition !== undefined && t.attrition !== null) ? t.attrition : '?';
    const lim = t.ignoreLimits ? '∞' : (t.maxAttrition ?? '?');
    document.getElementById('b-att').textContent = `Oslabení: ${att} / ${lim}`;

    const bSea = document.getElementById('b-season');
    if (t.seasonRemainingTxt) {
      bSea.style.display = 'inline-block';
      bSea.textContent = `🏁 ${t.seasonRemainingTxt}`;
    } else {
      bSea.style.display = 'none';
    }

    const cbtPlanned = Boolean(cbt.plannedWait);
    const cbtShortDt = String(cbt.nextRoundShortDate || '').trim();
    const seaFights = (t.seasonFights !== undefined && t.seasonFights !== null) ? ` • Kolo: ${t.seasonFights}` : '';
    const todayCamps = Number(t.sessionCampsBuilt || 0);
    const pendCamps = Number(t.pendingCampsCount || 0);
    const campsTxt = (todayCamps > 0 || pendCamps > 0) ? ` • 🏰 ${todayCamps}${pendCamps > 0 ? ' (+' + pendCamps + ')' : ''}` : '';
    const bFightsEl = document.getElementById('b-fights');
    bFightsEl.textContent = `CB dnes: ${t.sessionFights || 0}${seaFights}${campsTxt} ${showCbStats ? '▴' : '▾'}`;
    bFightsEl.classList.toggle('active-pill', showCbStats);

    const stBox = document.getElementById('cb-stats-box');
    stBox.style.display = showCbStats ? 'block' : 'none';
    if (showCbStats) {
      const rs = t.cbRoundStats || {};
      const rLbl = rs.roundLabel ? ` (${rs.roundLabel})` : '';
      const totF = (rs.totalFights !== undefined && rs.totalFights !== null) ? rs.totalFights : (t.seasonFights ?? (t.sessionFights || 0));
      const totC = (rs.totalCamps !== undefined && rs.totalCamps !== null) ? rs.totalCamps : todayCamps;
      const rk = rs.playerRank || t.playerRank;
      const rkTxt = rk ? ` • 🏆 #${rk} v cechu` : '';
      const days = Array.isArray(rs.days) ? rs.days : [];
      const rowsHtml = days.length
        ? days.map(d => `<div class="stats-row"><span><b>${d.label || d.dayKey}</b>${d.isToday ? ' (dnes)' : ''}</span><span>⚔️ <b>${d.fights || 0}</b> &nbsp;•&nbsp; 🏰 <b>${d.camps || 0}</b></span></div>`).join('')
        : `<div class="stats-row"><span><b>Dnes</b></span><span>⚔️ <b>${t.sessionFights || 0}</b> &nbsp;•&nbsp; 🏰 <b>${todayCamps}</b></span></div>`;
      stBox.innerHTML =
        `<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:5px;font-size:12.5px;font-weight:700;">` +
        `<span>📊 Statistika kola CB • Svět ${selectedWorld}${rLbl}</span></div>` +
        `<div style="font-size:12.5px;font-weight:700;color:var(--ok);margin-bottom:5px;">⚔️ Boje za CB: ${totF} &nbsp;•&nbsp; 🏰 Oblehy za CB: ${totC}${rkTxt}</div>` +
        rowsHtml;
    }
    document.getElementById('st-main').textContent = (cbtOn && !(cbtPlanned && kiOn))
      ? (cbt.note || '🎯 Čekám na start kola CB...')
      : (kiOn ? (ki.note || '⚡ KI Automat běží') : (t.statusText || s.engineNote || s.cmd));
    const winInfo = s.foeWindowFound ? (s.foeForeground ? 'Okno v popředí' : 'Okno na pozadí') : 'Okno neběží';
    const mapTxt = ki.inKiMap ? 'Mapa KI' : (s.inCbMap ? 'Mapa CB' : 'Město');
    document.getElementById('st-sub').textContent = `Svět ${selectedWorld} • ${winInfo} • ${mapTxt} • ${s.cmd}`;

    const btnF9 = document.getElementById('btn-f9');
    btnF9.textContent = thisWatched
      ? `⏸ Odebrat F9 (Svět ${selectedWorld})`
      : (on ? `▶ Přidat do F9 (Svět ${selectedWorld})` : `▶ Zapnout F9 (Svět ${selectedWorld})`);
    btnF9.classList.toggle('armed', thisWatched);
    document.getElementById('btn-enter-cb').textContent = s.inCbMap
      ? `✅ Mapa CB otevřená (Svět ${selectedWorld})`
      : `⚔️ Vstoupit do CB z města (Svět ${selectedWorld})`;

    const cbtNdBusy = Boolean(cbt.nextDayBusy);
    const cbtBusy = Boolean(cbt.busy);
    const cbtQueued = Array.isArray(cbt.queuedWorlds) && cbt.queuedWorlds.length ? cbt.queuedWorlds : [cbt.targetWorld || 'H'];
    const cbtQSet = new Set(cbtQueued);
    const cbtByW = cbt.trialsByWorld || {};
    const cbtQShort = cbtQueued.map(w => `${w}:${cbtByW[w] ?? 50}`).join(', ');
    const prioOrder = Array.isArray(s.worldPriorityOrder) && s.worldPriorityOrder.length ? s.worldPriorityOrder : ['H','A','B','C','D','E','F','G'];
    const editCbtLocked = cbtBusy || (cbtOn && !cbtPlanned);

    document.getElementById('cbt-queue-chips').innerHTML = prioOrder.map(ltr => {
      const inc = cbtQSet.has(ltr);
      const qTr = cbtByW[ltr] ?? 50;
      return `<button class="tbtn ${inc ? 'armed-w' : ''}" style="padding:6px 9px;" ${editCbtLocked ? 'disabled' : ''} onclick="toggleCbtQueueWorld('${ltr}')">${inc ? '✓ ' : ''}${ltr}:${qTr}</button>`;
    }).join('');

    const bCbtTop = document.getElementById('b-cbt');
    if (cbtOn || cbtNdBusy) {
      bCbtTop.style.display = 'inline-block';
      bCbtTop.className = 'badge ok';
      bCbtTop.textContent = cbtNdBusy
        ? `📅 Zkouška T: ${cbt.targetWorld || 'H'} (Zk. ${cbt.trial || 50})`
        : (cbtPlanned
            ? `📅 Plán CB: ${cbtQShort}${cbtShortDt ? ' • ' + cbtShortDt : ''}`
            : `🎯 Start CB: ${cbtQShort}`);
    } else {
      bCbtTop.style.display = 'none';
    }
    const selCbtW = document.getElementById('sel-cbt-world').value || cbt.targetWorld || 'H';
    const selCbtRt = (s.worlds || []).find(x => x.letter === selCbtW) || {};
    const selCbtOpen = Boolean(selCbtRt.windowOpen || selCbtRt.online);
    const ndTrVal = (cbt.nextDayTrialsByWorld || {})[selCbtW];
    const bCbtState = document.getElementById('b-cbt-state');
    bCbtState.textContent = cbtNdBusy
      ? `📅 MĚNÍM (${cbt.targetWorld || 'H'} • ${cbt.trial || 50})`
      : (cbtOn
          ? (cbtPlanned
              ? `📅 PLÁN${cbtShortDt ? ' ' + cbtShortDt : ''} (${cbtQShort})`
              : `🟢 AKTIVNÍ (${cbtQShort})`)
          : (selCbtRt.activeTrial
              ? (ndTrVal && ndTrVal !== selCbtRt.activeTrial ? `Dnes Zk. ${selCbtRt.activeTrial} → Zítra ${ndTrVal}` : `Dnes Zk. ${selCbtRt.activeTrial}`)
              : '⏸ VYPNUTO'));
    bCbtState.className = 'badge ' + ((cbtOn || cbtNdBusy) ? 'ok' : '');
    if (!editingCbt && (!cbtSyncedOnce || (cbtOn && !cbtPlanned) || cbtNdBusy)) {
      if (cbt.targetWorld) document.getElementById('sel-cbt-world').value = cbt.targetWorld;
      if (cbt.trial !== undefined) document.getElementById('in-cbt-trial').value = cbt.trial;
      cbtSyncedOnce = true;
    }
    document.getElementById('sel-cbt-world').disabled = editCbtLocked;
    document.getElementById('in-cbt-trial').disabled = editCbtLocked;
    document.getElementById('btn-cbt-save').disabled = editCbtLocked;
    const btnCbtNd = document.getElementById('btn-cbt-nextday');
    btnCbtNd.disabled = !selCbtOpen || cbtOn || cbtBusy;
    btnCbtNd.textContent = cbtNdBusy
      ? `⏳ Nastavuji Zkoušku ${cbt.trial || 50} v mapě CB (T)...`
      : (selCbtOpen ? `📅 Změnit zkoušku na další den (T • Svět ${selCbtW})` : `⚪ Svět ${selCbtW} není zapnutý (změna na další den)`);
    const btnCbtArm = document.getElementById('btn-cbt-arm');
    btnCbtArm.disabled = cbtNdBusy;
    btnCbtArm.textContent = cbtOn ? '⏹ Zrušit start CB' : `🎯 Zapnout start CB (${cbtQueued.join(', ')})`;
    btnCbtArm.classList.toggle('armed', cbtOn);
    if (cbt.note) document.getElementById('cbt-note').textContent = cbt.note;

    const btnKi = document.getElementById('btn-ki-toggle');
    btnKi.textContent = kiOn ? '⏸ Pozastavit KI (F6)' : '⚡ Zapnout KI (F6)';
    btnKi.classList.toggle('armed', kiOn);
    document.getElementById('btn-enter-ki').textContent = ki.inKiMap
      ? `✅ Mapa KI otevřená (${selectedWorld})`
      : `🌀 Vstoupit do KI (${selectedWorld})`;
    document.getElementById('b-ki-fights').textContent = `KI bojů: ${ki.sessionFights || 0}`;
    document.getElementById('b-ki-fights').className = 'badge ' + (kiOn ? 'ok' : '');
    if (ki.note) document.getElementById('ki-note').textContent = ki.note;

    const selRank = Math.max(1, prioOrder.indexOf(selectedWorld) + 1);
    document.getElementById('prof-card-title').textContent = `⚔️ Bojový profil & Priorita (Svět ${selectedWorld})`;
    document.getElementById('b-prio-rank').textContent = selectedWorld === 'H' ? '🥇 #1 (H vždy 1.)' : `🥇 Priorita #${selRank}`;
    document.getElementById('prio-order-note').textContent = `Pořadí bojů & startu CB: ${prioOrder.join(' → ')}`;
    document.getElementById('btn-prio-up').disabled = (selectedWorld === 'H' || selRank <= 2);
    document.getElementById('btn-prio-down').disabled = (selectedWorld === 'H' || selRank >= prioOrder.length);

    document.getElementById('btn-mode').textContent = t.fightUnmarked ? `🗺️ Cíl (${selectedWorld}): VŠECHNY OTEVŘENÉ` : `🎯 Cíl (${selectedWorld}): JEN TERČE`;
    const gcOn = Boolean(t.guardCenterRings);
    const btnGc = document.getElementById('btn-guard-center');
    btnGc.textContent = gcOn ? `🛡️ Střed 1–2 (${selectedWorld}): HLÍDAT` : `🛡️ Střed 1–2 (${selectedWorld}): NEHLÍDAT`;
    btnGc.classList.toggle('active', gcOn);
    const m20On = Boolean(t.autoMarkTarget20);
    const btnM20 = document.getElementById('btn-mark20');
    btnM20.textContent = m20On ? `🎯 Značit 20% (${selectedWorld}): ZAP (+ auto-odznačení)` : `🎯 Značit 20% (${selectedWorld}): VYP`;
    btnM20.classList.toggle('active', m20On);
    const chCbOn = Boolean(t.autoAnnounceCbChat);
    const btnChCb = document.getElementById('btn-chat-cb');
    btnChCb.textContent = chCbOn ? `📢 Chat CB 5m (${selectedWorld}): ZAP 🏹` : `📢 Chat CB 5m (${selectedWorld}): VYP`;
    btnChCb.classList.toggle('active', chCbOn);
    document.getElementById('btn-unl').textContent = t.ignoreLimits ? `♾️ Bez limitů (${selectedWorld}): ZAP` : `♾️ Bez limitů (${selectedWorld}): VYP`;
    document.getElementById('btn-camps').textContent = t.autoBuildCamps ? `🏰 Oblehy (${selectedWorld}): ZAP` : `🏰 Oblehy (${selectedWorld}): VYP`;
    document.getElementById('btn-camp-mode').textContent = fmtCampModeLabel(t.campBuildMode, selectedWorld);
    const pHid = (t.panelHidden !== undefined) ? Boolean(t.panelHidden) : true;
    document.getElementById('btn-panel-vis').textContent = pHid ? `👁️ Panel Štítu ve hře (${selectedWorld}): SKRYTÝ` : `👁️ Panel Štítu ve hře (${selectedWorld}): VIDITELNÝ`;
    const cbGuilds = Array.isArray(t.cbGuilds) ? t.cbGuilds : [];
    const allySet = new Set(Array.isArray(t.allyGuildIds) ? t.allyGuildIds.map(Number) : []);
    const allyChipsEl = document.getElementById('ally-guilds-chips');
    const allyHintEl = document.getElementById('ally-round-hint');
    if (!cbGuilds.length) {
      allyHintEl.textContent = 'jen toto CB';
      allyChipsEl.innerHTML = '<span class="sub">Seznam cechů se načte po otevření mapy CB (platí jen pro toto kolo CB).</span>';
    } else {
      const actAllies = cbGuilds.filter(g => allySet.has(Number(g.guildId))).length;
      allyHintEl.textContent = actAllies > 0 ? `aktivní: ${actAllies} (jen toto CB)` : 'ťukni na spojence';
      allyChipsEl.innerHTML = cbGuilds.map(g => {
        const gid = Number(g.guildId) || 0;
        const onA = allySet.has(gid);
        const nb = Array.isArray(g.neighborShorts) && g.neighborShorts.length ? ` (${g.neighborShorts.join(', ')})` : '';
        return `<button class="tbtn ${onA ? 'armed-w' : ''}" style="padding:7px 10px;" onclick="toggleWorldAlly(${gid})">${onA ? '🤝 ' : '⚪ '}${g.name}${nb}</button>`;
      }).join('');
    }
    document.getElementById('btn-save-lim').textContent = `💾 Uložit limity (Svět ${selectedWorld})`;

    if (!editingInputs || lastLimWorld !== selectedWorld) {
      if (t.maxPenalty !== undefined) document.getElementById('in-pen').value = t.maxPenalty;
      if (t.maxAttrition !== undefined) document.getElementById('in-att').value = t.maxAttrition;
      if (t.stopMargin !== undefined) document.getElementById('in-mar').value = t.stopMargin;
      lastLimWorld = selectedWorld;
    }

    const iv = Number(wd.intervalMin ?? 60);
    document.querySelectorAll('[data-iv]').forEach(b => b.classList.toggle('sel', Number(b.dataset.iv) === iv));
    const bWd = document.getElementById('b-wd');
    if (wd.restarting) {
      bWd.textContent = '🔄 Restartuji FoE';
      bWd.className = 'badge warn';
    } else if (iv <= 0) {
      bWd.textContent = '⏸ Restart: VYP';
      bWd.className = 'badge';
    } else if (!on) {
      bWd.textContent = `⏸ ${iv}m (čeká F9)`;
      bWd.className = 'badge warn';
    } else {
      bWd.textContent = `♻️ ${fmtCountdown(wd.remainingSec)}`;
      bWd.className = 'badge ok';
    }

    document.getElementById('btn-restart-foe').textContent = wd.restarting
      ? '⏳ Probíhá restart Chrome a návrat do CB...'
      : `🔄 Restartovat FoE hned (Svět ${selectedWorld} → CB)`;

    const lastPart = wd.lastRestartTxt ? ` • poslední: ${wd.lastRestartTxt}` : '';
    document.getElementById('wd-note').textContent = wd.note || (
      iv <= 0
        ? 'Automatický restart prohlížeče je vypnutý.'
        : `Interval ${iv} min (jen při F9 a 60 s klidu myši/klávesnice) • restartů: ${wd.restartCount || 0}${lastPart}`
    );

    const list = Array.isArray(t.targets) ? t.targets : [];
    document.getElementById('targets-box').innerHTML = list.length
      ? list.map(x => `<div class="trow"><span><b>${x.isFocus ? '🎯' : '⚔️'} ${x.short}${x.enemyRacing ? ' 🔥' : ''}</b> (${x.penalty}%)</span><b>${x.label}</b></div>`).join('')
      : '<div class="sub">Žádný sledovaný terč v limitu.</div>';
  } catch (_) {
    document.getElementById('st-main').textContent = 'Nelze se spojit s PC serverem (zkontroluj Wi-Fi / VPN).';
  }
}

setInterval(refreshStatus, 850);
setInterval(() => {
  if (showPreview) prevImg.src = '/api/screenshot.jpg?t=' + Date.now();
}, 1600);
refreshStatus();
</script>
</body>
</html>"""
