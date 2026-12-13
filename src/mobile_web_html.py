# STAVITEL_WIN_APP: PmCbDispecer
"""HTML a 3D SVG sablona pro mobilni webovy dispecink pres domaci VPN."""

FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<defs>
  <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="#1e3a5f"/>
    <stop offset="100%" stop-color="#0b1324"/>
  </linearGradient>
  <linearGradient id="sh" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="#06b6d4"/>
    <stop offset="100%" stop-color="#0e7490"/>
  </linearGradient>
</defs>
<rect x="4" y="4" width="56" height="56" rx="14" fill="url(#bg)" stroke="#38bdf8" stroke-width="2"/>
<polygon points="32,11 49,17 47,36 32,53 17,36 15,17" fill="#f59e0b"/>
<polygon points="32,15 45,20 43,35 32,48 21,35 19,20" fill="url(#sh)"/>
<circle cx="32" cy="31" r="7" fill="#10b981"/>
</svg>"""

MOBILE_WEB_HTML = r"""<!DOCTYPE html>
<html lang="cs">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>PM CB Dispečer</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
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
.head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  background: var(--card); border: 1px solid var(--brd); border-radius: 14px;
  padding: 10px 14px; margin-bottom: 10px;
}
.title { font-weight: 700; font-size: 16px; display: flex; align-items: center; gap: 8px; }
.dot { width: 11px; height: 11px; border-radius: 50%; background: var(--sub); display: inline-block; }
.dot.ok { background: var(--ok); box-shadow: 0 0 8px var(--ok); }
.dot.warn { background: var(--warn); }
.dot.err { background: var(--err); }
.theme-bar { display: flex; gap: 4px; }
.tbtn {
  border: 1px solid var(--brd); background: var(--inp); color: var(--sub);
  border-radius: 8px; padding: 5px 8px; font-size: 12px; font-weight: 600; cursor: pointer;
}
.tbtn.active { border-color: var(--acc); color: var(--acc); }
.card {
  background: var(--card); border: 1px solid var(--brd); border-radius: 14px;
  padding: 12px; margin-bottom: 10px;
}
.badges { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
.badge {
  font-size: 12px; font-weight: 700; padding: 4px 9px; border-radius: 999px;
  border: 1px solid var(--brd); background: var(--inp);
}
.badge.ok { border-color: var(--ok); color: var(--ok); }
.badge.warn { border-color: var(--warn); color: var(--warn); }
.badge.err { border-color: var(--err); color: var(--err); }
.status-box { font-size: 14px; font-weight: 600; line-height: 1.35; margin: 4px 0; }
.sub { font-size: 12px; color: var(--sub); }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.btn {
  width: 100%; border: 1px solid var(--brd); border-radius: 11px; padding: 12px 10px;
  font-size: 14px; font-weight: 700; cursor: pointer; background: var(--inp); color: var(--text);
}
.btn-main { background: var(--ok); color: #fff; border-color: var(--ok); font-size: 15px; }
.btn-main.armed { background: var(--warn); border-color: var(--warn); }
.btn-stop { background: var(--err); color: #fff; border-color: var(--err); }
.btn.active { border-color: var(--acc); box-shadow: inset 0 0 0 1px var(--acc); }
.trow {
  display: flex; justify-content: space-between; align-items: center;
  padding: 6px 0; border-bottom: 1px solid var(--brd); font-size: 13px;
}
.trow:last-child { border-bottom: none; }
.lim-row { display: flex; justify-content: space-between; align-items: center; margin: 6px 0; font-size: 13px; }
.inp {
  width: 86px; padding: 6px 8px; border-radius: 8px; border: 1px solid var(--brd);
  background: var(--inp); color: var(--text); font-weight: 700; text-align: right;
}
#preview-img { width: 100%; border-radius: 10px; border: 1px solid var(--brd); margin-top: 8px; display: none; }
.foot { text-align: center; font-size: 12px; color: var(--sub); padding: 8px 0 14px; }
</style>
</head>
<body>
<div class="head">
  <div class="title"><span class="dot" id="dot"></span><span id="hdr-title">PM CB Dispečer</span></div>
  <div class="theme-bar">
    <button class="tbtn" data-m="auto">Auto</button>
    <button class="tbtn" data-m="light">Den</button>
    <button class="tbtn" data-m="dark">Noc</button>
  </div>
</div>

<div class="card">
  <div class="badges">
    <span class="badge" id="b-auto">F9: VYPNUTO</span>
    <span class="badge" id="b-att">Oslabení: ?</span>
    <span class="badge" id="b-season" style="display:none"></span>
    <span class="badge" id="b-fights">Bojů: 0</span>
  </div>
  <div class="status-box" id="st-main">Načítám stav serveru...</div>
  <div class="sub" id="st-sub">—</div>
</div>

<div class="card">
  <div class="grid2" style="margin-bottom:8px;">
    <button class="btn btn-main" id="btn-f9">▶ Zapnout F9</button>
    <button class="btn btn-stop" id="btn-stop">🛑 Nouzový STOP</button>
  </div>
  <div class="grid2">
    <button class="btn" id="btn-wake">🌐 Probudit / Spustit FoE</button>
    <button class="btn" id="btn-lt">🧭 Srovnat mapu (LT)</button>
  </div>
</div>

<div class="card">
  <button class="btn" id="btn-mode" style="margin-bottom:7px;">🎯 Cíl: JEN TERČE</button>
  <div class="grid2">
    <button class="btn" id="btn-unl">♾️ Bez limitů: VYP</button>
    <button class="btn" id="btn-camps">🏰 Oblehy: VYP</button>
  </div>
</div>

<div class="card">
  <button class="btn" id="btn-prev">📺 Zobrazit živý náhled obrazovky PC</button>
  <img id="preview-img" alt="Náhled FoE">
</div>

<div class="card">
  <div style="font-weight:700;font-size:13px;margin-bottom:6px;">Sledované sektory v CB</div>
  <div id="targets-box" class="sub">Žádná telemetrie ze hry.</div>
</div>

<div class="card">
  <div style="font-weight:700;font-size:13px;margin-bottom:6px;">Limity autopilota</div>
  <div class="lim-row"><span>Max. postih sektoru (%):</span><input type="number" class="inp" id="in-pen" min="0" max="100" step="5" value="20"></div>
  <div class="lim-row"><span>Stop při oslabení:</span><input type="number" class="inp" id="in-att" min="1" max="5000" step="5" value="110"></div>
  <div class="lim-row"><span>Rezerva před zavřením:</span><input type="number" class="inp" id="in-mar" min="0" max="50" step="1" value="0"></div>
  <button class="btn" id="btn-save-lim" style="margin-top:6px;">💾 Uložit limity do hry</button>
</div>

<div class="foot">© 2026 Created by Pavel Mareš</div>

<script>
let showPreview = false;
let lastState = null;
let editingInputs = false;

function applyTheme(mode) {
  localStorage.setItem('pmcb_vpn_theme', mode);
  const dark = mode === 'dark' || (mode === 'auto' && window.matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
  document.querySelectorAll('.tbtn').forEach(b => b.classList.toggle('active', b.dataset.m === mode));
}
document.querySelectorAll('.tbtn').forEach(b => b.onclick = () => applyTheme(b.dataset.m));
window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
  if ((localStorage.getItem('pmcb_vpn_theme') || 'auto') === 'auto') applyTheme('auto');
});
applyTheme(localStorage.getItem('pmcb_vpn_theme') || 'auto');

['in-pen', 'in-att', 'in-mar'].forEach(id => {
  const el = document.getElementById(id);
  el.addEventListener('focus', () => editingInputs = true);
  el.addEventListener('blur', () => setTimeout(() => editingInputs = false, 1200));
});

async function postAction(payload) {
  try {
    await fetch('/api/action', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    await refreshStatus();
  } catch (_) {}
}

document.getElementById('btn-f9').onclick = () => postAction({action: 'toggle_auto'});
document.getElementById('btn-stop').onclick = () => postAction({action: 'emergency_stop'});
document.getElementById('btn-wake').onclick = () => postAction({action: 'wake_foe'});
document.getElementById('btn-lt').onclick = () => postAction({action: 'align_lt'});
document.getElementById('btn-mode').onclick = () => {
  const cur = Boolean(lastState?.telemetry?.fightUnmarked);
  postAction({action: 'browser_patch', patch: {fightUnmarked: !cur}});
};
document.getElementById('btn-unl').onclick = () => {
  const cur = Boolean(lastState?.telemetry?.ignoreLimits);
  postAction({action: 'browser_patch', patch: {ignoreLimits: !cur}});
};
document.getElementById('btn-camps').onclick = () => {
  const cur = Boolean(lastState?.telemetry?.autoBuildCamps);
  postAction({action: 'browser_patch', patch: {autoBuildCamps: !cur}});
};
document.getElementById('btn-save-lim').onclick = () => {
  editingInputs = false;
  postAction({
    action: 'browser_patch',
    patch: {
      maxPenalty: Number(document.getElementById('in-pen').value) || 20,
      maxAttrition: Number(document.getElementById('in-att').value) || 110,
      stopMargin: Number(document.getElementById('in-mar').value) || 0
    }
  });
};
document.getElementById('btn-prev').onclick = () => {
  showPreview = !showPreview;
  const img = document.getElementById('preview-img');
  img.style.display = showPreview ? 'block' : 'none';
  document.getElementById('btn-prev').textContent = showPreview
    ? '🙈 Skrýt živý náhled obrazovky PC'
    : '📺 Zobrazit živý náhled obrazovky PC';
  if (showPreview) img.src = '/api/screenshot.jpg?t=' + Date.now();
};

async function refreshStatus() {
  try {
    const r = await fetch('/api/status', {cache: 'no-store'});
    const s = await r.json();
    lastState = s;
    const t = s.telemetry || {};
    const on = Boolean(s.autoToggle);

    document.getElementById('dot').className = 'dot ' + (on ? 'ok' : (s.foeWindowFound ? 'warn' : 'err'));
    document.getElementById('hdr-title').textContent = t.worldLabel
      ? `PM CB Dispečer (${t.worldLabel})`
      : 'PM CB Dispečer';

    const bAuto = document.getElementById('b-auto');
    bAuto.textContent = on ? '🟢 F9: ZAPNUTO' : '⏸ F9: VYPNUTO';
    bAuto.className = 'badge ' + (on ? 'ok' : 'warn');

    const att = (t.attrition !== undefined && t.attrition !== null) ? t.attrition : '?';
    const lim = t.ignoreLimits ? '∞' : (t.maxAttrition ?? '?');
    const bAtt = document.getElementById('b-att');
    bAtt.textContent = `Oslabení: ${att} / ${lim}`;
    bAtt.className = 'badge ' + ((!t.ignoreLimits && t.maxAttrition && att >= t.maxAttrition) ? 'err' : 'ok');

    const bSea = document.getElementById('b-season');
    if (t.seasonRemainingTxt) {
      bSea.style.display = 'inline-block';
      bSea.textContent = `🏁 ${t.seasonRemainingTxt}`;
      bSea.className = 'badge ' + (t.campCutoffActive ? 'warn' : 'ok');
    } else {
      bSea.style.display = 'none';
    }

    const camps = t.sessionCampsBuilt ? ` • 🏰 ${t.sessionCampsBuilt}` : '';
    document.getElementById('b-fights').textContent = `Bojů: ${t.sessionFights || 0}${camps}`;

    document.getElementById('st-main').textContent = t.statusText || s.engineNote || s.cmd;
    const winInfo = s.foeWindowFound
      ? (s.foeForeground ? 'Okno FoE v popředí' : 'Okno FoE na pozadí (připraveno k probuzení)')
      : 'Prohlížeč s FoE neběží';
    document.getElementById('st-sub').textContent = `${winInfo} • Povel: ${s.cmd} • ${s.engineNote}`;

    const btnF9 = document.getElementById('btn-f9');
    btnF9.textContent = on ? '⏸ Pozastavit F9' : '▶ Zapnout F9';
    btnF9.classList.toggle('armed', on);

    const bMode = document.getElementById('btn-mode');
    bMode.textContent = t.fightUnmarked ? '🗺️ Cíl: VŠECHNY OTEVŘENÉ (🎯 přednost)' : '🎯 Cíl: JEN TERČE (+ ruční)';
    bMode.classList.toggle('active', Boolean(t.fightUnmarked));

    const bUnl = document.getElementById('btn-unl');
    bUnl.textContent = t.ignoreLimits ? '♾️ Bez limitů: ZAP' : '♾️ Bez limitů: VYP';
    bUnl.classList.toggle('active', Boolean(t.ignoreLimits));

    const bCamps = document.getElementById('btn-camps');
    bCamps.textContent = t.autoBuildCamps ? '🏰 Oblehy: ZAP' : '🏰 Oblehy: VYP';
    bCamps.classList.toggle('active', Boolean(t.autoBuildCamps));

    if (!editingInputs && s.bridgeOnline) {
      if (t.maxPenalty !== undefined) document.getElementById('in-pen').value = t.maxPenalty;
      if (t.maxAttrition !== undefined) document.getElementById('in-att').value = t.maxAttrition;
      if (t.stopMargin !== undefined) document.getElementById('in-mar').value = t.stopMargin;
    }

    const list = Array.isArray(t.targets) ? t.targets : [];
    const tBox = document.getElementById('targets-box');
    if (!list.length) {
      tBox.innerHTML = '<div class="sub">Žádný sledovaný terč v limitu (nebo čekám na data z CB).</div>';
    } else {
      tBox.innerHTML = list.map(x => {
        const ic = x.isFocus ? '🎯' : '⚔️';
        return `<div class="trow"><span><b>${ic} ${x.short}</b> (${x.penalty}%)</span><b>${x.label}</b></div>`;
      }).join('');
    }
  } catch (_) {
    document.getElementById('st-main').textContent = 'Nelze se spojit s PC serverem.';
  }
}

setInterval(refreshStatus, 800);
setInterval(() => {
  if (showPreview) document.getElementById('preview-img').src = '/api/screenshot.jpg?t=' + Date.now();
}, 1600);
refreshStatus();
</script>
</body>
</html>"""
