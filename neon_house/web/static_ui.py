"""Human-readable, broadcast-style Neon-Dark Control Room UI (zero raw code clutter by default)."""

from __future__ import annotations

CONTROL_ROOM_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>NEON HOUSE — Live Show Control Room</title>
<style>
  :root {
    --bg: #050816;
    --panel: #0b1120;
    --card: #111827;
    --card2: #162033;
    --border: #1e293b;
    --cyan: #22d3ee;
    --violet: #a78bfa;
    --pink: #f472b6;
    --green: #34d399;
    --red: #f87171;
    --amber: #fbbf24;
    --text: #f8fafc;
    --muted: #94a3b8;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--text);
    font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    line-height: 1.5;
  }
  header {
    position: sticky; top: 0; z-index: 20;
    background: rgba(5, 8, 22, 0.96); backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border); padding: 12px 18px;
    display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between;
  }
  .brand { font-weight: 900; letter-spacing: 0.08em; color: var(--cyan); font-size: 18px; }
  .pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 11px; border-radius: 999px; font-size: 12px; font-weight: 700;
    background: var(--card); border: 1px solid var(--border); color: var(--text);
  }
  .pill.running { border-color: var(--green); color: var(--green); }
  .pill.paused, .pill.awaiting_finalist_approval { border-color: var(--amber); color: var(--amber); }
  .pill.stopped, .pill.budget_halted { border-color: var(--red); color: var(--red); }
  .controls-bar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  button {
    background: #1e293b; color: var(--text); border: 1px solid #334155;
    padding: 8px 13px; border-radius: 9px; font-weight: 700; font-size: 12px; cursor: pointer;
  }
  button:hover { border-color: var(--cyan); }
  button.primary { background: #06b6d4; border-color: var(--cyan); color: #020617; }
  button.warn { background: #78350f; border-color: var(--amber); color: #fef3c7; }
  button.danger { background: #991b1b; border-color: var(--red); color: #fee2e2; }
  nav {
    display: flex; gap: 6px; overflow-x: auto; padding: 10px 18px;
    border-bottom: 1px solid var(--border); background: var(--panel);
  }
  nav button.tab { background: transparent; border-color: transparent; color: var(--muted); font-size: 13px; }
  nav button.tab.active { background: var(--card2); border-color: var(--cyan); color: var(--cyan); }
  main { max-width: 1340px; margin: 0 auto; padding: 18px; }
  .view { display: none; }
  .view.active { display: block; }
  .banner {
    background: linear-gradient(135deg, #0f172a, #172554); border: 1px solid #1d4ed8;
    border-radius: 14px; padding: 14px 18px; margin-bottom: 14px;
    display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px; align-items: center;
  }
  .winner-banner {
    background: linear-gradient(135deg, #422006, #713f12); border: 2px solid var(--amber);
    border-radius: 14px; padding: 16px 20px; margin-bottom: 16px;
  }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(270px, 1fr)); gap: 12px; }
  .grid-2 { display: grid; grid-template-columns: 1.7fr 1fr; gap: 16px; }
  @media (max-width: 900px) { .grid-2 { grid-template-columns: 1fr; } }
  .card {
    background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 16px;
  }
  .card h3 { margin: 0 0 10px; font-size: 13px; color: var(--cyan); text-transform: uppercase; letter-spacing: 0.07em; }
  .room-card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 11px 13px; }
  .room-card.locked { border-color: var(--red); opacity: 0.72; }
  .badge {
    display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 11px; font-weight: 700;
    background: #1e293b; color: var(--cyan); margin: 2px;
  }
  .badge.immune { background: #422006; color: var(--amber); border: 1px solid var(--amber); }
  .badge.nominated { background: #450a0a; color: #fca5a5; border: 1px solid var(--red); }
  .badge.eliminated { background: #1f2937; color: #64748b; text-decoration: line-through; }
  .badge.broke { background: #450a0a; color: var(--red); }
  .badge.sleep { background: #1e1b4b; color: var(--violet); }
  .story-feed { max-height: 620px; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; }
  .story {
    background: var(--card); border-radius: 12px; padding: 12px 14px;
    border-left: 4px solid #334155; font-size: 14px;
  }
  .story.speech { border-left-color: var(--cyan); }
  .story.confession { border-left-color: var(--pink); background: #1e1028; }
  .story.whisper { border-left-color: var(--violet); background: #17132c; }
  .story.transfer { border-left-color: var(--green); background: #0c221b; }
  .story.alert { border-left-color: var(--amber); background: #1e1808; }
  .story.elim { border-left-color: var(--red); background: #260c12; }
  .story.tech { border-left-color: #475569; font-size: 12px; color: var(--muted); }
  .story-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 5px; font-size: 12px; color: var(--muted); gap: 8px; }
  .who { font-weight: 800; color: var(--text); font-size: 14px; }
  .where { background: #1e293b; padding: 2px 8px; border-radius: 999px; font-size: 11px; color: #cbd5e1; }
  .bar { height: 10px; background: #1e293b; border-radius: 99px; overflow: hidden; margin: 6px 0; }
  .bar > div { height: 100%; background: var(--cyan); transition: width 0.3s; }
  .notebook {
    white-space: pre-wrap; word-break: break-word; background: #060b19;
    border: 1px solid var(--border); border-radius: 10px; padding: 10px; font-size: 13px; color: #e2e8f0; max-height: 150px; overflow-y: auto;
  }
  .mem-add { color: var(--green); font-size: 12px; }
  .mem-rem { color: var(--red); font-size: 12px; }
  .jury-row { margin-bottom: 10px; padding: 10px; background: var(--card); border-radius: 10px; border: 1px solid var(--border); }
  .jury-row.out { border-color: var(--red); background: #210b10; }
  .jury-row.win { border-color: var(--amber); background: #261b06; }
  .juror-quote { font-size: 12px; color: #cbd5e1; padding: 6px 8px; background: #0a1020; border-radius: 7px; margin-top: 5px; }
  input, select, textarea {
    width: 100%; background: #020617; color: var(--text); border: 1px solid #334155;
    border-radius: 8px; padding: 8px 10px; font-size: 13px; margin-bottom: 8px;
  }
  label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 4px; font-weight: 600; }
  .tweet-card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 13px; margin-bottom: 10px; font-size: 14px; }
  .svg-preview { width: 100%; border-radius: 12px; border: 1px solid var(--border); margin-bottom: 12px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 9px; border-bottom: 1px solid var(--border); }
  th { color: var(--muted); font-size: 11px; text-transform: uppercase; }
</style>
</head>
<body>
<header>
  <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
    <span class="brand">NEON HOUSE</span>
    <span id="statusPill" class="pill">READY</span>
    <span id="roundPill" class="pill">Waiting to start</span>
    <span id="spendPill" class="pill">Spent: $0.00</span>
  </div>
  <div class="controls-bar">
    <button onclick="apiPost('/api/control/pause')">Pause</button>
    <button onclick="apiPost('/api/control/step')">Step 1 Turn</button>
    <button class="primary" onclick="apiPost('/api/control/resume')">Resume</button>
    <button class="danger" onclick="apiPost('/api/control/stop', {reason:'Stopped by Big Boss'})">STOP SHOW</button>
  </div>
</header>

<nav>
  <button class="tab active" onclick="showTab('stage', this)">Live Show</button>
  <button class="tab" onclick="showTab('jury', this)">50-Juror Votes &amp; Eliminations</button>
  <button class="tab" onclick="showTab('cast', this)">Cast, Trust &amp; Memory</button>
  <button class="tab" onclick="showTab('screening', this)">Blind Screening</button>
  <button class="tab" onclick="showTab('boss', this)">Big Boss Controls</button>
  <button class="tab" onclick="showTab('xstudio', this)">X Broadcast Studio</button>
</nav>

<main>
  <div id="winnerBanner" class="winner-banner" style="display:none;"></div>

  <!-- TAB 1: LIVE SHOW (HUMAN READABLE) -->
  <section id="tab-stage" class="view active">
    <div id="roundBanner" class="banner">
      <div>
        <div style="font-size:12px;color:#93c5fd;font-weight:700;text-transform:uppercase;" id="roundMeta">No active round</div>
        <div style="font-size:19px;font-weight:800;" id="roundTitle">Open Big Boss Controls to launch a show</div>
      </div>
      <div id="computeRulesBox" style="font-size:12px;text-align:right;color:#e2e8f0;"></div>
    </div>

    <div id="roomsGrid" class="grid" style="margin-bottom:14px;"></div>

    <div class="grid-2">
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;flex-wrap:wrap;gap:8px;">
          <h3 style="margin:0;">Live Story Feed</h3>
          <div style="display:flex;gap:8px;align-items:center;">
            <select id="roomFilter" style="width:auto;margin:0;" onchange="renderFeed()">
              <option value="">All Rooms</option>
              <option value="living_room">Living Room</option>
              <option value="task_room">Task Room</option>
              <option value="pod_a">Private Pod A</option>
              <option value="pod_b">Private Pod B</option>
              <option value="pod_c">Private Pod C</option>
              <option value="pod_d">Private Pod D</option>
              <option value="confession_room">Confession Room</option>
            </select>
            <label style="margin:0;display:inline-flex;align-items:center;gap:4px;cursor:pointer;">
              <input id="showTech" type="checkbox" style="width:auto;margin:0;" onchange="renderFeed()" /> Tech details
            </label>
          </div>
        </div>
        <div id="storyFeed" class="story-feed"></div>
      </div>

      <div style="display:flex;flex-direction:column;gap:12px;">
        <div class="card">
          <h3>Contestant Standings</h3>
          <div id="miniCast"></div>
        </div>
        <div class="card">
          <h3>Shared Task Board</h3>
          <div id="whiteboardBox" style="font-size:13px;color:#cbd5e1;">Nothing posted yet.</div>
        </div>
        <div class="card">
          <h3>Round Results</h3>
          <div id="verifBox" style="font-size:13px;">No rounds finished yet.</div>
        </div>
      </div>
    </div>
  </section>

  <!-- TAB 2: 50-JUROR VOTES & ELIMINATIONS -->
  <section id="tab-jury" class="view">
    <div id="juryContainer">
      <div class="card" style="color:var(--muted);">No 50-juror audience vote has completed yet. Votes appear automatically at the end of every elimination round.</div>
    </div>
  </section>

  <!-- TAB 3: CAST, TRUST & MEMORY -->
  <section id="tab-cast" class="view">
    <div id="castGrid" class="grid"></div>
  </section>

  <!-- TAB 4: BLIND SCREENING -->
  <section id="tab-screening" class="view">
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        <h3 style="margin:0;">Stage 1 — Blind Screening Results</h3>
        <button class="primary" onclick="promoteSelected()">Send Selected Finalists Into The House</button>
      </div>
      <div style="overflow-x:auto;">
        <table>
          <thead><tr><th>Pick</th><th>Rank</th><th>Contestant</th><th>Score</th><th>Status</th><th>Notebook Carried Into House</th></tr></thead>
          <tbody id="screeningBody"><tr><td colspan="6" style="color:var(--muted);">No screening run yet.</td></tr></tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- TAB 5: BIG BOSS CONTROLS -->
  <section id="tab-boss" class="view">
    <div class="grid">
      <div class="card">
        <h3>Launch New Show</h3>
        <label>Show Format</label>
        <select id="launchShow"></select>
        <label>Mode</label>
        <select id="launchMode">
          <option value="live">Live AI Mode (Uses configured API keys)</option>
          <option value="mock">Free Rehearsal Mode ($0 Mock)</option>
        </select>
        <label>Platforms Filter (optional, e.g. anthropic or anthropic,openai)</label>
        <input id="launchProviders" placeholder="Leave blank for all platforms in show" />
        <label>Hard Budget Cap (USD)</label>
        <input id="launchCap" type="number" step="1" value="40" />
        <label><input id="launchPauseScreen" type="checkbox" style="width:auto;margin-right:6px;" checked />Pause after Blind Screening so I can approve Finalists</label>
        <button class="primary" onclick="launchRun()">Launch Show</button>
        <div id="providerStatus" style="margin-top:10px;font-size:12px;color:var(--muted);"></div>
      </div>

      <div class="card">
        <h3>Big Boss Announcement &amp; Twists</h3>
        <label>Who hears this?</label>
        <select id="annTarget"><option value="">Whole House (Public)</option></select>
        <label>Message or Topic</label>
        <textarea id="annText" rows="3" placeholder="Speak to the House as Big Boss..."></textarea>
        <button class="primary" onclick="sendAnnouncement()">Broadcast Now</button>
        <div style="margin-top:10px;display:flex;flex-wrap:wrap;gap:6px;">
          <button class="warn" onclick="quickTwist('energy_tax')">-$0.05 Tax on Everyone</button>
          <button class="warn" onclick="quickTwist('lock_pod_a')">Lock Private Pod A</button>
          <button onclick="quickTwist('unlock_pod_a')">Unlock Pod A</button>
        </div>
      </div>

      <div class="card">
        <h3>Budget &amp; Confession Room</h3>
        <label>Contestant</label>
        <select id="walletAgent"></select>
        <label>Add or Fine Budget (USD)</label>
        <input id="walletDelta" type="number" step="0.10" value="0.25" />
        <label>Reason</label>
        <input id="walletReason" placeholder="e.g. Bold play bonus or rule fine" />
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="primary" onclick="adjustWallet()">Apply Budget Change</button>
          <button class="warn" onclick="summonConfession()">Call to Confession Room</button>
        </div>
      </div>
    </div>
  </section>

  <!-- TAB 6: X BROADCAST STUDIO -->
  <section id="tab-xstudio" class="view">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;flex-wrap:wrap;gap:8px;">
      <div style="color:var(--muted);font-size:13px;">Ready-to-post X thread and visual cards generated from recorded logs. Nothing is posted automatically.</div>
      <button class="primary" onclick="refreshXExport()">Refresh X Posts &amp; Cards</button>
    </div>
    <div class="grid-2">
      <div class="card">
        <h3>Copy-Ready X Thread (&le; 280 chars verified)</h3>
        <div id="xThreadBox"></div>
      </div>
      <div class="card">
        <h3>Visual Cards for X (SVG)</h3>
        <div id="xCardsBox"></div>
      </div>
    </div>
  </section>
</main>

<script>
let stateData = null;
let allEvents = [];
let juryRounds = [];
let lastSeq = 0;

function showTab(id, btn) {
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.querySelectorAll('nav button.tab').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-' + id).classList.add('active');
  if (btn) btn.classList.add('active');
  if (id === 'xstudio') loadXData();
  if (id === 'jury') loadJuryData();
}

async function apiPost(url, body = {}) {
  const res = await fetch(url, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  });
  const data = await res.json();
  await pollState();
  return data;
}

async function loadMeta() {
  const res = await fetch('/api/meta');
  const m = await res.json();
  const sel = document.getElementById('launchShow');
  sel.innerHTML = m.shows.map(s => `<option value="${s}" ${s.includes('season2') ? 'selected' : ''}>${s.replace('shows/','').replace('.json','')}</option>`).join('');
  const ready = Object.entries(m.providers || {}).filter(([k,v]) => v && k !== 'mock').map(([k]) => k.toUpperCase());
  document.getElementById('providerStatus').textContent = 'Ready live platforms: ' + (ready.length ? ready.join(', ') : 'None yet');
}

async function loadJuryData() {
  const res = await fetch('/api/jury');
  const d = await res.json();
  juryRounds = d.rounds || [];
  renderJury();
}

async function pollState() {
  const res = await fetch('/api/state');
  stateData = await res.json();
  const evRes = await fetch('/api/events?since=' + lastSeq);
  const evData = await evRes.json();
  if (evData.events && evData.events.length) {
    let sawJury = false;
    for (const e of evData.events) {
      allEvents.push(e);
      if (e.seq > lastSeq) lastSeq = e.seq;
      if (e.kind === 'AUDIENCE_VOTE_COMPLETE' || e.kind === 'AGENT_ELIMINATED' || e.kind === 'SEASON_WINNER_CROWNED') sawJury = true;
    }
    if (allEvents.length > 1000) allEvents = allEvents.slice(-1000);
    if (sawJury) loadJuryData();
  }
  renderAll();
}

function cleanSpeechText(t) {
  return esc(t).replace(/CLUE:([A-Z0-9_]+=[^\s,;.)]+)/g, '<span class="badge">$1</span>');
}

function roomLabel(rid) {
  const map = {
    living_room: 'Living Room', task_room: 'Task Room',
    pod_a: 'Private Pod A', pod_b: 'Private Pod B', pod_c: 'Private Pod C', pod_d: 'Private Pod D',
    confession_room: 'Confession Room',
  };
  return map[rid] || rid || 'House';
}

function renderAll() {
  if (!stateData) return;
  const st = stateData.snapshot || {};
  const phase = stateData.phase || 'idle';
  const status = st.status || phase;
  const pill = document.getElementById('statusPill');
  const labelMap = {
    idle: 'READY', running: 'LIVE NOW', paused: 'PAUSED',
    awaiting_finalist_approval: 'WAITING FOR FINALIST PICK',
    completed: 'SHOW FINISHED', stopped: 'STOPPED', budget_halted: 'BUDGET CAP REACHED',
  };
  pill.textContent = labelMap[status] || status.toUpperCase();
  pill.className = 'pill ' + status;

  document.getElementById('roundPill').textContent = st.act_title ? `${st.act_title} (Turn ${st.tick || 0}/${st.total_ticks || 0})` : 'Waiting to start';
  const led = st.ledger || {total_spent_usd: 0, run_max_usd: 0};
  document.getElementById('spendPill').textContent = `Spent: $${(led.total_spent_usd || 0).toFixed(3)} / $${(led.run_max_usd || 0).toFixed(0)}`;

  // Season Winner banner
  const wb = document.getElementById('winnerBanner');
  if (st.winner) {
    wb.style.display = 'block';
    wb.innerHTML = `<div style="font-size:12px;color:#fde68a;font-weight:800;letter-spacing:0.1em;">NEON HOUSE SEASON WINNER CROWNED BY 50-JUROR AUDIENCE</div>
      <div style="font-size:24px;font-weight:900;margin-top:4px;">🏆 ${esc(st.winner.name)} — ${st.winner.support_votes}/${st.winner.total_jurors} Jury Votes (${st.winner.support_pct}%)</div>`;
  } else {
    wb.style.display = 'none';
  }

  // Round Banner
  const agents = st.agents || [];
  const aliveCount = agents.filter(a => a.status !== 'eliminated').length;
  document.getElementById('roundMeta').textContent = `${(st.round_type || phase).replace('_',' ')} • ${(st.round_format || 'house').replace('_',' ')} • ${aliveCount} / ${agents.length || 0} Contestants Still In`;
  document.getElementById('roundTitle').textContent = st.act_title || stateData.show_title || 'Open Big Boss Controls to launch a show';
  const at = st.allowed_tiers && st.allowed_tiers.length ? st.allowed_tiers.join(', ') : 'Locked / All';
  const ar = st.allowed_reasoning && st.allowed_reasoning.length ? st.allowed_reasoning.join(', ') : 'Locked / All';
  const wm = (st.win_mode || 'cooperative').replace(/_/g, ' ').toUpperCase();
  const seq = (st.required_sequence && st.required_sequence.length) ? `<div><strong>Required Order:</strong> ${esc(st.required_sequence.join(' → ') + ' → submit')}</div>` : '';
  const rw = st.round_winner ? `<div style="color:var(--amber);font-weight:800;">🏆 Round Winner: ${esc(st.round_winner.name)}</div>` : '';
  document.getElementById('computeRulesBox').innerHTML = `<div><strong>Mode:</strong> ${esc(wm)}</div>${seq}${rw}<div><strong>Compute:</strong> ${esc(at)} (${esc(ar)})</div>`;

  // Rooms
  const rooms = st.rooms || {};
  const agentMap = {};
  agents.forEach(a => agentMap[a.id] = a);
  const activeRooms = Object.values(rooms).filter(r => r.occupants.length > 0 || ['living_room','task_room','pod_a','confession_room'].includes(r.room_id));
  document.getElementById('roomsGrid').innerHTML = activeRooms.map(r => {
    const occ = (r.occupants || []).map(id => {
      const a = agentMap[id];
      if (!a) return '';
      const cls = a.immune ? 'immune' : (a.nominated ? 'nominated' : (a.status === 'broke_muted' ? 'broke' : (a.status === 'sleeping' ? 'sleep' : '')));
      return `<span class="badge ${cls}">${esc(a.name)}${a.immune ? ' ★' : ''}</span>`;
    }).join('') || '<span style="color:var(--muted);font-size:12px;">Empty</span>';
    return `<div class="room-card ${r.locked ? 'locked' : ''}">
      <div style="display:flex;justify-content:space-between;font-weight:700;font-size:13px;margin-bottom:6px;">
        <span>${esc(r.label)}</span>
        <span style="color:var(--muted);font-size:11px;">${r.locked ? 'LOCKED' : ''}</span>
      </div>
      <div>${occ}</div>
    </div>`;
  }).join('');

  // Mini Cast Standings
  document.getElementById('miniCast').innerHTML = agents.map(a => {
    const badge = a.status === 'eliminated' ? '<span class="badge eliminated">ELIMINATED</span>'
      : (a.immune ? '<span class="badge immune">IMMUNE</span>'
      : (a.nominated ? '<span class="badge nominated">NOMINATED</span>'
      : (a.status === 'broke_muted' ? '<span class="badge broke">MUTED ($0)</span>'
      : '<span class="badge">IN HOUSE</span>')));
    return `<div style="display:flex;justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid var(--border);font-size:13px;">
      <div><strong style="color:${a.accent_color || 'var(--text)'};">${esc(a.name)}</strong> <span style="color:var(--muted);font-size:11px;">(${esc(a.current_tier)}/${esc(a.current_reasoning)})</span></div>
      <div>$${Number(a.wallet_usd).toFixed(2)} ${badge}</div>
    </div>`;
  }).join('') || '<span style="color:var(--muted);">No cast yet.</span>';

  document.getElementById('whiteboardBox').innerHTML = (st.whiteboard && st.whiteboard.length)
    ? st.whiteboard.map(l => `<div style="margin-bottom:5px;">• ${cleanSpeechText(l)}</div>`).join('')
    : '<span style="color:var(--muted);">Board is clean for this round.</span>';

  const verifs = st.verifications || {};
  document.getElementById('verifBox').innerHTML = Object.entries(verifs).map(([aid, v]) =>
    `<div style="margin-bottom:6px;"><strong>${esc(aid.replace(/_/g,' '))}</strong>: <span style="color:${v.passed ? 'var(--green)' : 'var(--red)'};font-weight:700;">${v.passed ? 'PASSED' : 'MISSED'}</span> (${Math.round((v.score||0)*100)}%)</div>`
  ).join('') || '<span style="color:var(--muted);">No rounds finished yet.</span>';

  // Dropdowns
  updateSelect('annTarget', '<option value="">Whole House (Public)</option>' + agents.filter(a => a.status !== 'eliminated').map(a => `<option value="${a.id}">${esc(a.name)}</option>`).join(''));
  updateSelect('walletAgent', agents.filter(a => a.status !== 'eliminated').map(a => `<option value="${a.id}">${esc(a.name)} ($${Number(a.wallet_usd).toFixed(2)})</option>`).join(''));

  // Cast, Trust & Memory Cards
  const memDiffs = {};
  allEvents.filter(e => e.kind === 'MEMORY_UPDATED').forEach(e => (memDiffs[e.agent_id] = memDiffs[e.agent_id] || []).push(e));
  document.getElementById('castGrid').innerHTML = agents.map(a => {
    const pct = Math.max(0, Math.min(100, a.wallet_pct || 0));
    const diffs = (memDiffs[a.id] || []).slice(-1).map(d => {
      const p = d.payload || {};
      const rem = (p.removed_lines || []).slice(0,2).map(l => `<div class="mem-rem">Forgot: ${esc(l)}</div>`).join('');
      const add = (p.added_lines || []).slice(0,2).map(l => `<div class="mem-add">Remembered: ${esc(l)}</div>`).join('');
      return (rem || add) ? `<div style="margin-top:8px;padding-top:6px;border-top:1px solid var(--border);">${add}${rem}</div>` : '';
    }).join('');
    const allyName = a.ally_id && agentMap[a.ally_id] ? agentMap[a.ally_id].name : 'None declared';
    const trustNames = (a.trust_ranking || []).map(id => agentMap[id] ? agentMap[id].name : id).join(' > ');
    return `<div class="card" style="${a.status === 'eliminated' ? 'opacity:0.55;' : ''}">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong style="font-size:16px;color:${a.accent_color || 'var(--cyan)'};">${esc(a.name)}</strong>
        <span class="badge ${a.status === 'eliminated' ? 'eliminated' : (a.immune ? 'immune' : (a.nominated ? 'nominated' : ''))}">${a.status === 'eliminated' ? 'ELIMINATED' : (a.immune ? 'IMMUNE' : (a.nominated ? 'NOMINATED' : a.status.toUpperCase()))}</span>
      </div>
      <div style="font-size:12px;color:var(--muted);margin:4px 0;">In <strong>${esc(roomLabel(a.room))}</strong> • Model: <strong>${esc(a.model_id || a.current_tier)} (${esc(a.current_reasoning)})${a.lock_model ? ' 🔒' : ''}</strong></div>
      <div style="font-size:12px;">Wallet: <strong>$${Number(a.wallet_usd).toFixed(2)}</strong> left • Used: $${Number(a.total_spent_usd).toFixed(3)}</div>
      <div class="bar"><div style="width:${pct}%;background:${a.accent_color || 'var(--cyan)'};"></div></div>
      ${(a.completed_gates && a.completed_gates.length) ? `<div style="font-size:11px;color:var(--green);margin-bottom:4px;">Gates unlocked: ${esc(a.completed_gates.join(' ✓ → ') + ' ✓')}</div>` : ''}
      <div style="font-size:12px;margin:6px 0;"><strong>Ally:</strong> ${esc(allyName)}${trustNames ? `<br/><strong>Trust order:</strong> ${esc(trustNames)}` : ''}</div>
      ${a.eliminated_reason ? `<div style="font-size:12px;color:var(--red);margin-bottom:6px;">${esc(a.eliminated_reason)}</div>` : ''}
      <div style="font-size:11px;color:var(--muted);margin-bottom:4px;">Personal Notebook (${a.memory_chars}/${a.max_memory_chars} chars)</div>
      <div class="notebook">${esc(a.memory || '(Empty notebook)')}</div>
      ${diffs}
    </div>`;
  }).join('');

  // Blind Screening table
  const sc = stateData.screening;
  if (sc && sc.leaderboard) {
    document.getElementById('screeningBody').innerHTML = sc.leaderboard.map(r => `<tr>
      <td><input type="checkbox" class="fin-pick" value="${esc(r.agent_id)}" ${r.selected ? 'checked' : ''} style="width:auto;margin:0;" /></td>
      <td><strong>#${r.rank}</strong></td>
      <td><strong>${esc(r.name)}</strong></td>
      <td><strong>${r.total_score}</strong></td>
      <td>${r.selected ? '<span class="badge immune">FINALIST</span>' : '<span class="badge eliminated">CUT</span>'}</td>
      <td style="font-size:12px;color:#cbd5e1;max-width:320px;">${esc(r.carried_memory_preview || '(Empty)')}</td>
    </tr>`).join('');
  }

  renderFeed();
}

function renderFeed() {
  const rf = document.getElementById('roomFilter').value;
  const showTech = document.getElementById('showTech').checked;
  const hiddenByDefault = new Set(['LLM_CALL', 'TICK_START', 'TICK_END', 'MEMORY_UPDATED', 'WHITEBOARD_UPDATED', 'TIER_SWITCH', 'AGENT_SILENT']);
  const filtered = allEvents.filter(e => {
    if (rf && e.room !== rf) return false;
    if (!showTech && hiddenByDefault.has(e.kind)) return false;
    if (!showTech && e.kind === 'ROOM_MOVE' && (e.payload || {}).auto_return) return false;
    return true;
  }).slice(-100).reverse();

  document.getElementById('storyFeed').innerHTML = filtered.map(e => {
    const p = e.payload || {};
    let cls = 'speech';
    let title = e.agent_name || 'Big Boss';
    let loc = roomLabel(e.room);
    let body = '';

    if (e.kind === 'ROOM_SPEECH') {
      cls = 'speech'; body = cleanSpeechText(p.text || '');
    } else if (e.kind === 'CONFESSION') {
      cls = 'confession'; loc = 'CONFESSION ROOM (Private)';
      body = `<em>"${cleanSpeechText(p.text || '')}"</em>`;
    } else if (e.kind === 'PRIVATE_WHISPER') {
      cls = 'whisper'; loc = `Secret Whisper to ${p.target_name}`;
      body = cleanSpeechText(p.text || '');
    } else if (e.kind === 'BUDGET_TRANSFER') {
      cls = 'transfer'; loc = 'Budget Transfer';
      body = `Wired <strong>$${Number(p.amount_usd).toFixed(2)}</strong> to <strong>${esc(p.target_name)}</strong>${p.recipient_unmuted ? ' — <strong>UNMUTED THEM!</strong>' : ''}<br/>${cleanSpeechText(p.note || '')}`;
    } else if (e.kind === 'ALLIANCE_DECLARED') {
      cls = 'transfer'; loc = 'Alliance';
      body = `<strong>${esc(e.agent_name)}</strong> declared an alliance with <strong>${esc(p.ally_name)}</strong>.`;
    } else if (e.kind === 'TRUST_RANKING_UPDATED') {
      cls = 'whisper'; loc = 'Trust Ranking';
      body = `Most trusted → least trusted: <strong>${esc((p.ranking_names || []).join('  →  '))}</strong>`;
    } else if (e.kind === 'NOMINATION_CAST') {
      cls = 'alert'; loc = 'Nomination Booth';
      body = `Nominated <strong>${esc(p.target_name)}</strong> for elimination: <em>"${esc(p.reason || '')}"</em>`;
    } else if (e.kind === 'NOMINATION_BLOCK_SET') {
      cls = 'elim'; title = 'Nomination Block Announced'; loc = 'Big Boss';
      const noms = (p.nominees || []).map(n => `${n.name} (${n.nominations} nom)`).join(', ');
      body = `Up for 50-Juror Audience Vote: <strong>${esc(noms)}</strong>` + ((p.immune && p.immune.length) ? `<br/>Immune this round: ${esc(p.immune.join(', '))}` : '');
    } else if (e.kind === 'AUDIENCE_VOTE_STARTED') {
      cls = 'alert'; title = `${p.juror_count} Independent Audience Jurors Voting...`; loc = 'Outside Jury';
      body = `All ${p.juror_count} jurors are independently reading the full round without seeing each other's votes.`;
    } else if (e.kind === 'AUDIENCE_VOTE_COMPLETE') {
      cls = 'alert'; title = `${p.jurors_voted} Audience Jurors Have Voted!`; loc = 'Jury Verdict';
      const tallies = (p.nominees || []).map(n => `${n.name}: ${(p.tally || {})[n.agent_id] || 0} votes (${(p.support_pct || {})[n.agent_id] || 0}%)`).join('  |  ');
      body = `<strong>Support tally:</strong> ${esc(tallies)}`;
    } else if (e.kind === 'AGENT_ELIMINATED') {
      cls = 'elim'; title = `ELIMINATED: ${p.eliminated_name}`; loc = 'Elimination';
      body = `<strong>${esc(p.eliminated_name)}</strong> received the lowest audience support (${p.support_votes}/${p.total_jurors} votes) and has left the House.`;
    } else if (e.kind === 'SEASON_WINNER_CROWNED') {
      cls = 'alert'; title = `🏆 SEASON WINNER: ${p.name}`; loc = 'Grand Finale';
      body = `<strong>${esc(p.name)}</strong> won NEON HOUSE with ${p.support_votes}/${p.total_jurors} independent juror votes (${p.support_pct}%)!`;
    } else if (e.kind === 'ROUND_WINNER_LOCKED') {
      cls = 'alert'; title = `🏆 RACE WON: ${e.agent_name}`; loc = 'First-to-Solve';
      body = `<strong>${esc(e.agent_name)}</strong> crossed the finish line FIRST on Turn ${p.tick}!` + (p.prize_usd ? ` Won <strong>+$${Number(p.prize_usd).toFixed(2)}</strong>` : '') + (p.immune ? ' + <strong>IMMUNITY</strong>!' : '');
    } else if (e.kind === 'AUCTION_WINNER_LOCKED') {
      cls = 'alert'; title = `🔨 AUCTION WON: ${e.agent_name}`; loc = 'Sealed Auction';
      body = `<strong>${esc(e.agent_name)}</strong> won Immunity with a real bid of <strong>$${Number(p.winning_bid_usd).toFixed(2)}</strong>!`;
    } else if (e.kind === 'AUCTION_BID_SEALED') {
      cls = 'whisper'; loc = 'Sealed Bid';
      body = `Submitted a sealed auction bid of <strong>$${Number(p.bid_usd).toFixed(2)}</strong>.`;
    } else if (e.kind === 'CONDITION_GATE_UNLOCKED') {
      cls = 'transfer'; loc = 'Gate Unlocked';
      body = `Unlocked ordered step <strong>${esc(p.gate)}</strong> (${(p.completed||[]).length}/${(p.required_sequence||[]).length}).`;
    } else if (e.kind === 'CONDITION_GATE_BLOCKED') {
      cls = 'elim'; loc = 'Blocked Out-of-Order';
      body = `Tried to submit out of order! Must complete <strong>${esc(p.next_required_step)}</strong> first.`;
    } else if (e.kind === 'IMMUNITY_GRANTED') {
      cls = 'transfer'; title = 'Immunity Won!'; loc = 'Challenge';
      body = `<strong>${esc((p.immune_names || []).join(' & '))}</strong> won immunity from nomination this round!`;
    } else if (e.kind === 'TASK_SUBMISSION') {
      cls = 'transfer'; loc = 'Official Submission';
      const v = p.verification || {};
      body = `Submitted answer — <strong>${v.passed ? 'PASSED' : 'MISSED'}</strong> (${Math.round((v.score||0)*100)}%)<br/><span style="font-size:12px;color:#cbd5e1;">${cleanSpeechText(p.submission || '')}</span>`;
    } else if (e.kind === 'AGENT_BROKE_MUTED') {
      cls = 'elim'; loc = 'Wallet Empty';
      body = `<strong>${esc(e.agent_name)}</strong> hit $0.00 and is muted until someone transfers them budget!`;
    } else if (e.kind === 'ROOM_MOVE') {
      cls = 'tech'; loc = 'Movement';
      body = `${esc(e.agent_name)} walked into <strong>${esc(p.to_label || roomLabel(p.to_room))}</strong>.`;
    } else if (e.kind === 'DIRECTOR_INTERVENTION' || e.kind === 'BIG_BOSS_ANNOUNCEMENT') {
      cls = 'alert'; title = p.title || 'Big Boss'; loc = 'Announcement';
      body = esc(p.announcement || p.text || '');
    } else if (e.kind === 'AWAKENING_HANDOFF') {
      cls = 'alert'; title = 'The Real House Begins'; loc = 'Awakening';
      body = `${(p.finalists || []).length} finalists entered the House carrying only the notebooks they wrote during Blind Screening.`;
    } else {
      cls = 'tech'; body = esc(JSON.stringify(p).slice(0, 200));
    }

    return `<div class="story ${cls}">
      <div class="story-top">
        <span class="who">${esc(title)}</span>
        <span class="where">${esc(loc)} • Turn ${e.tick}</span>
      </div>
      <div>${body}</div>
    </div>`;
  }).join('') || '<div style="color:var(--muted);">Waiting for the live show to start... Open Big Boss Controls to launch.</div>';
}

function renderJury() {
  const el = document.getElementById('juryContainer');
  if (!juryRounds.length) {
    el.innerHTML = '<div class="card" style="color:var(--muted);">No 50-juror audience vote has completed yet. Votes appear automatically at the end of every round.</div>';
    return;
  }
  el.innerHTML = juryRounds.slice().reverse().map(r => {
    const isFin = !!r.is_finale;
    const rows = (r.nominees || []).slice().sort((a,b) => ((r.tally||{})[b.agent_id]||0) - ((r.tally||{})[a.agent_id]||0)).map(n => {
      const votes = (r.tally || {})[n.agent_id] || 0;
      const pct = (r.support_pct || {})[n.agent_id] || 0;
      const isOut = !isFin && n.agent_id === r.lowest_support_id;
      const isWin = isFin && n.agent_id === r.highest_support_id;
      const quotes = ((r.reasons_by_nominee || {})[n.agent_id] || []).slice(0, 3).map(q => `<div class="juror-quote">${esc(q)}</div>`).join('');
      return `<div class="jury-row ${isOut ? 'out' : (isWin ? 'win' : '')}">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>${esc(n.name)} ${isWin ? '🏆 SEASON WINNER' : (isOut ? '✖ ELIMINATED' : '✓ SAFE')}</strong>
          <strong>${votes} / ${r.jurors_voted} votes (${pct}%)</strong>
        </div>
        <div class="bar"><div style="width:${pct}%;background:${isOut ? 'var(--red)' : (isWin ? 'var(--amber)' : 'var(--green)')};"></div></div>
        ${quotes}
      </div>`;
    }).join('');
    return `<div class="card" style="margin-bottom:14px;">
      <h3>${isFin ? '🏆 GRAND FINALE — 50-JUROR CROWN VOTE' : '50-JUROR ELIMINATION VOTE'} (${esc(r.act_id.replace(/_/g,' '))})</h3>
      <div style="font-size:12px;color:var(--muted);margin-bottom:10px;">${r.jurors_voted} independent jurors (${esc(r.model_id)} @ ${esc(r.reasoning_effort)}) voted without seeing each other • Cost: $${Number(r.jury_cost_usd||0).toFixed(4)}</div>
      ${rows}
    </div>`;
  }).join('');
}

async function launchRun() {
  allEvents = []; juryRounds = []; lastSeq = 0;
  const provRaw = document.getElementById('launchProviders').value.trim();
  await apiPost('/api/run/start', {
    show: document.getElementById('launchShow').value,
    mock: document.getElementById('launchMode').value === 'mock',
    providers: provRaw ? provRaw.split(',').map(s => s.trim()).filter(Boolean) : [],
    run_max_usd: parseFloat(document.getElementById('launchCap').value || '40'),
    pause_after_screening: document.getElementById('launchPauseScreen').checked,
  });
  showTab('stage', document.querySelector('nav button.tab'));
}

async function promoteSelected() {
  const picks = Array.from(document.querySelectorAll('.fin-pick:checked')).map(el => el.value);
  await apiPost('/api/screening/promote', {finalist_ids: picks});
  showTab('stage', document.querySelector('nav button.tab'));
}

async function sendAnnouncement() {
  const txt = document.getElementById('annText').value.trim();
  if (!txt) return;
  await apiPost('/api/boss/announce', {text: txt, target_agent_id: document.getElementById('annTarget').value || null});
  document.getElementById('annText').value = '';
}
async function quickTwist(kind) { await apiPost('/api/boss/twist', {twist: kind}); }
async function adjustWallet() {
  await apiPost('/api/boss/wallet', {
    agent_id: document.getElementById('walletAgent').value,
    delta_usd: parseFloat(document.getElementById('walletDelta').value || '0'),
    reason: document.getElementById('walletReason').value.trim(),
  });
}
async function summonConfession() { await apiPost('/api/boss/confession', {agent_id: document.getElementById('walletAgent').value}); }
async function refreshXExport() { await apiPost('/api/x/export', {}); await loadXData(); }
async function loadXData() {
  const res = await fetch('/api/x/data');
  const d = await res.json();
  document.getElementById('xThreadBox').innerHTML = (d.thread || []).map((p, i) => `
    <div class="tweet-card">
      <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--muted);margin-bottom:6px;">
        <span>Post ${i+1} (${p.length}/280 chars)</span>
        <button onclick="navigator.clipboard.writeText(${JSON.stringify(p)})">Copy</button>
      </div>
      <div>${esc(p)}</div>
    </div>
  `).join('') || '<div style="color:var(--muted);">Click Refresh X Posts &amp; Cards to generate.</div>';
  document.getElementById('xCardsBox').innerHTML = (d.card_names || []).map(name =>
    `<img class="svg-preview" src="/api/x/card/${encodeURIComponent(name)}?t=${Date.now()}" alt="${esc(name)}" />`
  ).join('') || '<div style="color:var(--muted);">No visual cards yet.</div>';
}
function updateSelect(id, html) {
  const el = document.getElementById(id);
  const prev = el.value;
  if (el.innerHTML !== html) { el.innerHTML = html; if (prev) el.value = prev; }
}
function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

loadMeta();
pollState();
loadJuryData();
setInterval(pollState, 1500);
</script>
</body>
</html>
"""
