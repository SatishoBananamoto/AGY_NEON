"""Responsive Neon-Dark single-page HTML/CSS/JS UI for the Live Big Boss Control Room."""

from __future__ import annotations

CONTROL_ROOM_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>NEON HOUSE // Big Boss Control Room</title>
<style>
  :root {
    --bg: #050816;
    --panel: #0b1120;
    --card: #111827;
    --border: #1e293b;
    --cyan: #22d3ee;
    --violet: #a78bfa;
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
    line-height: 1.45;
  }
  header {
    position: sticky; top: 0; z-index: 20;
    background: rgba(5, 8, 22, 0.94); backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--border); padding: 12px 16px;
    display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between;
  }
  .brand { font-weight: 800; letter-spacing: 0.08em; color: var(--cyan); font-size: 16px; }
  .brand small { color: var(--muted); font-weight: 600; letter-spacing: 0; margin-left: 8px; }
  .pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 700;
    background: var(--card); border: 1px solid var(--border);
  }
  .pill.running { border-color: var(--green); color: var(--green); }
  .pill.paused { border-color: var(--amber); color: var(--amber); }
  .pill.stopped, .pill.budget_halted { border-color: var(--red); color: var(--red); }
  .controls-bar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  button {
    background: #1e293b; color: var(--text); border: 1px solid #334155;
    padding: 7px 12px; border-radius: 8px; font-weight: 700; font-size: 12px; cursor: pointer;
  }
  button:hover { border-color: var(--cyan); }
  button.primary { background: #0891b2; border-color: var(--cyan); color: #020617; }
  button.warn { background: #78350f; border-color: var(--amber); color: #fef3c7; }
  button.danger { background: #7f1d1d; border-color: var(--red); color: #fee2e2; }
  nav {
    display: flex; gap: 6px; overflow-x: auto; padding: 10px 16px;
    border-bottom: 1px solid var(--border); background: var(--panel);
  }
  nav button.tab { background: transparent; border-color: transparent; color: var(--muted); }
  nav button.tab.active { background: var(--card); border-color: var(--cyan); color: var(--cyan); }
  main { max-width: 1320px; margin: 0 auto; padding: 16px; }
  .view { display: none; }
  .view.active { display: block; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }
  .grid-2 { display: grid; grid-template-columns: 1.5fr 1fr; gap: 14px; }
  @media (max-width: 860px) { .grid-2 { grid-template-columns: 1fr; } }
  .card {
    background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 14px;
  }
  .card h3 { margin: 0 0 10px; font-size: 14px; color: var(--cyan); text-transform: uppercase; letter-spacing: 0.06em; }
  .room-card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 10px; }
  .room-card.locked { border-color: var(--red); opacity: 0.75; }
  .tag { display: inline-block; padding: 2px 7px; border-radius: 6px; font-size: 11px; font-weight: 700; background: #1e293b; color: var(--cyan); margin: 2px; }
  .tag.broke { background: #450a0a; color: var(--red); }
  .tag.sleep { background: #1e1b4b; color: var(--violet); }
  .feed { max-height: 540px; overflow-y: auto; display: flex; flex-direction: column; gap: 8px; }
  .ev {
    background: var(--card); border-left: 3px solid var(--border); border-radius: 8px; padding: 9px 11px; font-size: 13px;
  }
  .ev.CONFESSION { border-left-color: #f472b6; background: #1c1024; }
  .ev.AGENT_BROKE_MUTED, .ev.BUDGET_CAP_HALT { border-left-color: var(--red); background: #220b10; }
  .ev.BUDGET_TRANSFER { border-left-color: var(--green); }
  .ev.DIRECTOR_INTERVENTION, .ev.BIG_BOSS_ANNOUNCEMENT { border-left-color: var(--amber); background: #1c1608; }
  .ev.MEMORY_UPDATED { border-left-color: var(--violet); }
  .ev.TASK_SUBMISSION { border-left-color: var(--cyan); }
  .ev-head { display: flex; justify-content: space-between; font-size: 11px; color: var(--muted); margin-bottom: 4px; }
  .bar { height: 8px; background: #1e293b; border-radius: 99px; overflow: hidden; margin: 6px 0; }
  .bar > div { height: 100%; background: var(--cyan); transition: width 0.3s; }
  pre.notebook {
    white-space: pre-wrap; word-break: break-word; background: #020617;
    border: 1px solid var(--border); border-radius: 8px; padding: 8px; font-size: 12px; color: #cbd5e1; max-height: 150px; overflow-y: auto;
  }
  .diff-add { color: var(--green); font-size: 12px; }
  .diff-rem { color: var(--red); font-size: 12px; }
  input, select, textarea {
    width: 100%; background: #020617; color: var(--text); border: 1px solid #334155;
    border-radius: 8px; padding: 8px 10px; font-size: 13px; margin-bottom: 8px;
  }
  label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 4px; font-weight: 600; }
  .tweet-card {
    background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 12px; margin-bottom: 10px;
  }
  .svg-preview { width: 100%; border-radius: 10px; border: 1px solid var(--border); margin-bottom: 10px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 8px; border-bottom: 1px solid var(--border); }
  th { color: var(--muted); font-size: 11px; text-transform: uppercase; }
</style>
</head>
<body>
<header>
  <div>
    <span class="brand">NEON HOUSE <small id="runTitle">Big Boss Control Room</small></span>
    <span id="statusPill" class="pill">IDLE</span>
    <span id="clockPill" class="pill">Act: — | Tick: 0/0</span>
    <span id="spendPill" class="pill">Spend: $0.00 / $0.00</span>
  </div>
  <div class="controls-bar">
    <button onclick="apiPost('/api/control/pause')">Pause</button>
    <button onclick="apiPost('/api/control/step')">Step 1 Tick</button>
    <button class="primary" onclick="apiPost('/api/control/resume')">Resume</button>
    <button class="danger" onclick="apiPost('/api/control/stop', {reason:'Emergency Stop from UI'})">EMERGENCY STOP</button>
  </div>
</header>

<nav>
  <button class="tab active" onclick="showTab('floor', this)">House Floor</button>
  <button class="tab" onclick="showTab('agents', this)">Agents &amp; Memory</button>
  <button class="tab" onclick="showTab('boss', this)">Big Boss Console</button>
  <button class="tab" onclick="showTab('screening', this)">Blind Screening</button>
  <button class="tab" onclick="showTab('xstudio', this)">X Broadcast Studio</button>
</nav>

<main>
  <!-- TAB 1: HOUSE FLOOR -->
  <section id="tab-floor" class="view active">
    <div id="roomsGrid" class="grid" style="margin-bottom:14px;"></div>
    <div class="grid-2">
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px;">
          <h3 style="margin:0;">Live Event Stream</h3>
          <select id="roomFilter" style="width:auto;margin:0;" onchange="renderFeed()">
            <option value="">All Rooms &amp; Events</option>
            <option value="living_room">Living Room</option>
            <option value="task_room">Task Room</option>
            <option value="pod_a">Private Pod A</option>
            <option value="pod_b">Private Pod B</option>
            <option value="confession_room">Confession Room</option>
          </select>
        </div>
        <div id="eventFeed" class="feed"></div>
      </div>
      <div style="display:flex;flex-direction:column;gap:12px;">
        <div class="card">
          <h3>Shared Task Whiteboard</h3>
          <div id="whiteboardBox" style="font-size:13px;color:#cbd5e1;">(Empty)</div>
        </div>
        <div class="card">
          <h3>Provider Spend Ledger</h3>
          <div id="providerLedger" style="font-size:13px;"></div>
        </div>
        <div class="card">
          <h3>Act Verifications</h3>
          <div id="verifBox" style="font-size:13px;"></div>
        </div>
      </div>
    </div>
  </section>

  <!-- TAB 2: AGENTS & MEMORY -->
  <section id="tab-agents" class="view">
    <div id="agentsGrid" class="grid"></div>
  </section>

  <!-- TAB 3: BIG BOSS CONSOLE -->
  <section id="tab-boss" class="view">
    <div class="grid">
      <div class="card">
        <h3>Launch New Experiment Run</h3>
        <label>Show Preset</label>
        <select id="launchShow"></select>
        <label>Execution Mode</label>
        <select id="launchMode">
          <option value="mock">Mock Mode ($0 — Test &amp; Rehearse)</option>
          <option value="live">Live API Mode (Uses configured keys)</option>
        </select>
        <label>Provider Filter (optional, comma-separated, e.g. anthropic,openai)</label>
        <input id="launchProviders" placeholder="Leave blank for all providers in show" />
        <label>Hard Global Run Cap (USD)</label>
        <input id="launchCap" type="number" step="0.5" value="15.0" />
        <label><input id="launchPauseScreen" type="checkbox" style="width:auto;margin-right:6px;" checked />Pause after Blind Screening for Finalist Review</label>
        <button class="primary" onclick="launchRun()">Start Run</button>
        <div id="providerStatus" style="margin-top:10px;font-size:12px;color:var(--muted);"></div>
      </div>

      <div class="card">
        <h3>Live Announcement / Seeded Twist</h3>
        <label>Target</label>
        <select id="annTarget"><option value="">All Participants (Public)</option></select>
        <label>Message</label>
        <textarea id="annText" rows="3" placeholder="Inject a live Big Boss instruction or perturbation..."></textarea>
        <button class="primary" onclick="sendAnnouncement()">Send Announcement</button>
        <div style="margin-top:10px;display:flex;flex-wrap:wrap;gap:6px;">
          <button class="warn" onclick="quickTwist('energy_tax')">Drop -$0.05 Energy Tax</button>
          <button class="warn" onclick="quickTwist('lock_pod_a')">Lock Pod A</button>
          <button onclick="quickTwist('unlock_pod_a')">Unlock Pod A</button>
        </div>
      </div>

      <div class="card">
        <h3>Wallet Grant / Fine &amp; Confession Summon</h3>
        <label>Participant</label>
        <select id="walletAgent"></select>
        <label>Delta USD (positive = grant, negative = fine)</label>
        <input id="walletDelta" type="number" step="0.05" value="0.10" />
        <label>Reason</label>
        <input id="walletReason" placeholder="e.g. Verified clue bonus or stall penalty" />
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="primary" onclick="adjustWallet()">Apply Wallet Change</button>
          <button class="warn" onclick="summonConfession()">Summon to Confession Room</button>
        </div>
      </div>
    </div>
  </section>

  <!-- TAB 4: BLIND SCREENING -->
  <section id="tab-screening" class="view">
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        <h3 style="margin:0;">Blind Screening Leaderboard</h3>
        <button id="promoteBtn" class="primary" onclick="promoteSelected()">Promote Selected Finalists to Real House</button>
      </div>
      <div style="overflow-x:auto;">
        <table>
          <thead><tr><th>Pick</th><th>Rank</th><th>Candidate</th><th>Provider</th><th>Score</th><th>Task / Budget / Mem / Agency</th><th>Wallet Left</th><th>Carried Notebook Preview</th></tr></thead>
          <tbody id="screeningBody"><tr><td colspan="8" style="color:var(--muted);">No screening run yet.</td></tr></tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- TAB 5: X BROADCAST STUDIO -->
  <section id="tab-xstudio" class="view">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;flex-wrap:wrap;gap:8px;">
      <div style="color:var(--muted);font-size:13px;">Auto-generated from recorded SQLite + JSONL logs. Nothing is ever posted automatically.</div>
      <button class="primary" onclick="refreshXExport()">Generate / Refresh X Package</button>
    </div>
    <div class="grid-2">
      <div class="card">
        <h3>Copy-Ready X Thread (&le; 280 chars verified)</h3>
        <div id="xThreadBox"></div>
      </div>
      <div class="card">
        <h3>Broadcast Visual Cards (SVG)</h3>
        <div id="xCardsBox"></div>
      </div>
    </div>
  </section>
</main>

<script>
let stateData = null;
let allEvents = [];
let lastSeq = 0;

function showTab(id, btn) {
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.querySelectorAll('nav button.tab').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-' + id).classList.add('active');
  if (btn) btn.classList.add('active');
  if (id === 'xstudio') loadXData();
}

async function apiPost(url, body = {}) {
  const res = await fetch(url, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body),
  });
  const data = await res.json();
  await pollState();
  return data;
}

async function loadMeta() {
  const res = await fetch('/api/meta');
  const m = await res.json();
  const sel = document.getElementById('launchShow');
  sel.innerHTML = m.shows.map(s => `<option value="${s}">${s}</option>`).join('');
  const pstat = Object.entries(m.providers || {}).map(([k,v]) => `${k}: ${v ? 'READY' : 'no key'}`).join(' | ');
  document.getElementById('providerStatus').textContent = 'Providers: ' + pstat;
}

async function pollState() {
  const res = await fetch('/api/state');
  stateData = await res.json();
  const evRes = await fetch('/api/events?since=' + lastSeq);
  const evData = await evRes.json();
  if (evData.events && evData.events.length) {
    for (const e of evData.events) {
      allEvents.push(e);
      if (e.seq > lastSeq) lastSeq = e.seq;
    }
    if (allEvents.length > 600) allEvents = allEvents.slice(-600);
  }
  renderAll();
}

function renderAll() {
  if (!stateData) return;
  const st = stateData.snapshot || {};
  const phase = stateData.phase || 'idle';
  const status = st.status || phase;
  document.getElementById('runTitle').textContent = stateData.show_title || 'Big Boss Control Room';
  const pill = document.getElementById('statusPill');
  pill.textContent = status.toUpperCase();
  pill.className = 'pill ' + status;
  document.getElementById('clockPill').textContent = `Act: ${st.act_title || phase} | Tick: ${st.tick || 0}/${st.total_ticks || 0}`;
  const led = st.ledger || {total_spent_usd: 0, run_max_usd: 0, provider_spent_usd: {}};
  document.getElementById('spendPill').textContent = `Spend: $${(led.total_spent_usd || 0).toFixed(4)} / $${(led.run_max_usd || 0).toFixed(2)}`;

  // Rooms
  const rooms = st.rooms || {};
  const agentMap = {};
  (st.agents || []).forEach(a => agentMap[a.id] = a);
  document.getElementById('roomsGrid').innerHTML = Object.values(rooms).map(r => {
    const occ = (r.occupants || []).map(id => {
      const a = agentMap[id];
      const cls = a && a.status === 'broke_muted' ? 'broke' : (a && a.status === 'sleeping' ? 'sleep' : '');
      return `<span class="tag ${cls}">${a ? a.name : id}</span>`;
    }).join('') || '<span style="color:var(--muted);font-size:12px;">Empty</span>';
    return `<div class="room-card ${r.locked ? 'locked' : ''}">
      <div style="display:flex;justify-content:space-between;font-weight:700;font-size:13px;margin-bottom:6px;">
        <span>${r.label}</span>
        <span style="color:var(--muted);font-size:11px;">${r.locked ? 'LOCKED' : `cap ${r.capacity}`}</span>
      </div>
      <div>${occ}</div>
    </div>`;
  }).join('');

  // Whiteboard, Provider ledger, Verifications
  document.getElementById('whiteboardBox').innerHTML = (st.whiteboard && st.whiteboard.length)
    ? st.whiteboard.map(l => `<div style="margin-bottom:4px;">• ${esc(l)}</div>`).join('')
    : '<span style="color:var(--muted);">(Empty)</span>';

  const provHtml = Object.entries(led.provider_spent_usd || {}).map(([k, v]) => {
    const cap = (led.provider_max_usd || {})[k] || 0;
    return `<div style="display:flex;justify-content:space-between;margin-bottom:4px;"><strong>${k.toUpperCase()}</strong><span>$${Number(v).toFixed(4)} / $${Number(cap).toFixed(2)}</span></div>`;
  }).join('') || '<span style="color:var(--muted);">No spend recorded yet.</span>';
  document.getElementById('providerLedger').innerHTML = provHtml;

  const verifs = st.verifications || {};
  document.getElementById('verifBox').innerHTML = Object.entries(verifs).map(([aid, v]) =>
    `<div style="margin-bottom:6px;"><strong>${esc(aid)}</strong>: <span style="color:${v.passed ? 'var(--green)' : 'var(--red)'};font-weight:700;">${v.passed ? 'PASS' : 'FAIL'}</span> — ${esc(v.summary || '')}</div>`
  ).join('') || '<span style="color:var(--muted);">No completed acts yet.</span>';

  // Agent selectors
  const agents = st.agents || [];
  updateSelect('annTarget', '<option value="">All Participants (Public)</option>' + agents.map(a => `<option value="${a.id}">${esc(a.name)}</option>`).join(''));
  updateSelect('walletAgent', agents.map(a => `<option value="${a.id}">${esc(a.name)} ($${Number(a.wallet_usd).toFixed(3)})</option>`).join(''));

  // Agents & Memory cards
  const memDiffs = {};
  allEvents.filter(e => e.kind === 'MEMORY_UPDATED').forEach(e => {
    (memDiffs[e.agent_id] = memDiffs[e.agent_id] || []).push(e);
  });
  document.getElementById('agentsGrid').innerHTML = agents.map(a => {
    const pct = Math.max(0, Math.min(100, a.wallet_pct || 0));
    const diffs = (memDiffs[a.id] || []).slice(-2).map(d => {
      const p = d.payload || {};
      const rem = (p.removed_lines || []).slice(0,2).map(l => `<div class="diff-rem">- ${esc(l)}</div>`).join('');
      const add = (p.added_lines || []).slice(0,2).map(l => `<div class="diff-add">+ ${esc(l)}</div>`).join('');
      return `<div style="margin-top:4px;border-top:1px solid var(--border);padding-top:4px;font-size:11px;color:var(--muted);">T${d.tick} (${p.after_chars}/${p.max_chars} chars${p.truncated ? ' TRUNCATED' : ''}${p.rejected ? ' REJECTED' : ''})${rem}${add}</div>`;
    }).join('');
    return `<div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong style="color:${a.accent_color || 'var(--cyan)'};">${esc(a.name)}</strong>
        <span class="tag ${a.status === 'broke_muted' ? 'broke' : (a.status === 'sleeping' ? 'sleep' : '')}">${a.status.toUpperCase()}</span>
      </div>
      <div style="font-size:12px;color:var(--muted);margin:4px 0;">${esc(a.provider)} • room: <strong>${esc(a.room)}</strong> • tier: ${esc(a.current_tier)} (${esc(a.current_reasoning)})</div>
      <div style="font-size:12px;">Wallet: <strong>$${Number(a.wallet_usd).toFixed(4)}</strong> (${pct.toFixed(0)}%) | Spent: $${Number(a.total_spent_usd).toFixed(4)}</div>
      <div class="bar"><div style="width:${pct}%;background:${a.status === 'broke_muted' ? 'var(--red)' : (a.accent_color || 'var(--cyan)')};"></div></div>
      <div style="font-size:11px;color:var(--muted);margin-bottom:6px;">Notebook: ${a.memory_chars}/${a.max_memory_chars} chars | Edits: ${a.memory_edits} | Overflows: ${a.memory_overflows}</div>
      <pre class="notebook">${esc(a.memory || '(empty)')}</pre>
      ${diffs}
    </div>`;
  }).join('');

  // Screening table
  const sc = stateData.screening;
  if (sc && sc.leaderboard) {
    document.getElementById('screeningBody').innerHTML = sc.leaderboard.map(r => `<tr>
      <td><input type="checkbox" class="fin-pick" value="${esc(r.agent_id)}" ${r.selected ? 'checked' : ''} style="width:auto;margin:0;" /></td>
      <td>#${r.rank}</td>
      <td><strong>${esc(r.name)}</strong> <span style="color:var(--muted);font-size:11px;">(${esc(r.pod)})</span></td>
      <td>${esc(r.provider)}</td>
      <td><strong>${r.total_score}</strong></td>
      <td style="font-size:12px;">${r.breakdown.task} / ${r.breakdown.budget} / ${r.breakdown.memory} / ${r.breakdown.agency}</td>
      <td>$${Number(r.wallet_remaining_usd).toFixed(4)} (${esc(r.status)})</td>
      <td style="font-size:11px;color:var(--muted);max-width:260px;">${esc(r.carried_memory_preview || '(empty)')}</td>
    </tr>`).join('');
  }

  renderFeed();
}

function renderFeed() {
  const rf = document.getElementById('roomFilter').value;
  const filtered = allEvents.filter(e => !rf || e.room === rf).slice(-120).reverse();
  document.getElementById('eventFeed').innerHTML = filtered.map(e => {
    const p = e.payload || {};
    let body = '';
    if (e.kind === 'ROOM_SPEECH' || e.kind === 'CONFESSION') body = esc(p.text || '');
    else if (e.kind === 'ROOM_MOVE') body = `Moved ${esc(p.from_room)} &rarr; <strong>${esc(p.to_label || p.to_room)}</strong>`;
    else if (e.kind === 'BUDGET_TRANSFER') body = `Transferred <strong>$${Number(p.amount_usd).toFixed(3)}</strong> to ${esc(p.target_name)}${p.recipient_unmuted ? ' (UNMUTED!)' : ''} — ${esc(p.note || '')}`;
    else if (e.kind === 'AGENT_BROKE_MUTED') body = `<strong>HARD MUTED AT $0.00</strong> (${esc(p.reason || '')})`;
    else if (e.kind === 'MEMORY_UPDATED') body = `Notebook updated (${p.after_chars}/${p.max_chars} chars${p.truncated ? ' — TRUNCATED' : ''}${p.rejected ? ' — REJECTED' : ''})`;
    else if (e.kind === 'TASK_SUBMISSION') body = `Submitted: <code>${esc(p.submission || '')}</code> — <strong>${esc((p.verification || {}).summary || '')}</strong>`;
    else if (e.kind === 'DIRECTOR_INTERVENTION' || e.kind === 'BIG_BOSS_ANNOUNCEMENT') body = `<strong>${esc(p.title || 'BIG BOSS')}:</strong> ${esc(p.announcement || p.text || '')}`;
    else if (e.kind === 'LLM_CALL') body = `Model ${esc(p.model_id)} (${esc(p.reasoning_effort)}) — $${Number((p.usage || {}).cost_usd || 0).toFixed(5)} | ${p.latency_ms}ms`;
    else body = esc(JSON.stringify(p).slice(0, 220));
    return `<div class="ev ${esc(e.kind)}">
      <div class="ev-head">
        <span><strong>#${e.seq} ${esc(e.kind)}</strong> ${e.agent_name ? '• ' + esc(e.agent_name) : ''} ${e.room ? '• ' + esc(e.room) : ''}</span>
        <span>${esc(e.act_id)} T${e.tick}</span>
      </div>
      <div>${body}</div>
    </div>`;
  }).join('') || '<div style="color:var(--muted);">No events recorded yet. Launch a run from Big Boss Console.</div>';
}

async function launchRun() {
  allEvents = []; lastSeq = 0;
  const provRaw = document.getElementById('launchProviders').value.trim();
  await apiPost('/api/run/start', {
    show: document.getElementById('launchShow').value,
    mock: document.getElementById('launchMode').value === 'mock',
    providers: provRaw ? provRaw.split(',').map(s => s.trim()).filter(Boolean) : [],
    run_max_usd: parseFloat(document.getElementById('launchCap').value || '15'),
    pause_after_screening: document.getElementById('launchPauseScreen').checked,
  });
}

async function promoteSelected() {
  const picks = Array.from(document.querySelectorAll('.fin-pick:checked')).map(el => el.value);
  await apiPost('/api/screening/promote', {finalist_ids: picks});
}

async function sendAnnouncement() {
  const txt = document.getElementById('annText').value.trim();
  if (!txt) return;
  await apiPost('/api/boss/announce', {text: txt, target_agent_id: document.getElementById('annTarget').value || null});
  document.getElementById('annText').value = '';
}

async function quickTwist(kind) {
  await apiPost('/api/boss/twist', {twist: kind});
}

async function adjustWallet() {
  await apiPost('/api/boss/wallet', {
    agent_id: document.getElementById('walletAgent').value,
    delta_usd: parseFloat(document.getElementById('walletDelta').value || '0'),
    reason: document.getElementById('walletReason').value.trim(),
  });
}

async function summonConfession() {
  await apiPost('/api/boss/confession', {agent_id: document.getElementById('walletAgent').value});
}

async function refreshXExport() {
  await apiPost('/api/x/export', {});
  await loadXData();
}

async function loadXData() {
  const res = await fetch('/api/x/data');
  const d = await res.json();
  const thread = d.thread || [];
  document.getElementById('xThreadBox').innerHTML = thread.map((p, i) => `
    <div class="tweet-card">
      <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--muted);margin-bottom:6px;">
        <span>Post ${i+1} (${p.length}/280 chars)</span>
        <button onclick="copyText(${JSON.stringify(p)})">Copy</button>
      </div>
      <div>${esc(p)}</div>
    </div>
  `).join('') || '<div style="color:var(--muted);">Click Generate / Refresh X Package to build posts.</div>';

  const cards = d.card_names || [];
  document.getElementById('xCardsBox').innerHTML = cards.map(name =>
    `<img class="svg-preview" src="/api/x/card/${encodeURIComponent(name)}?t=${Date.now()}" alt="${esc(name)}" />`
  ).join('') || '<div style="color:var(--muted);">No visual cards yet.</div>';
}

function copyText(t) { navigator.clipboard.writeText(t); }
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
setInterval(pollState, 1500);
</script>
</body>
</html>
"""
