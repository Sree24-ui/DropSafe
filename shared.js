/* ═══════════════════════════════════════════════════════════
   DropSafe — Shared JS v3 (admin + nurse auth, nav, toasts)
   ═══════════════════════════════════════════════════════════ */

// ── SESSION ─────────────────────────────────────────────────────
const DS = {
  getSession() {
    try { return JSON.parse(sessionStorage.getItem('ds_session')); } catch { return null; }
  },
  saveSession(data) { sessionStorage.setItem('ds_session', JSON.stringify(data)); },
  clearSession()    { sessionStorage.removeItem('ds_session'); },
  token()  { return this.getSession()?.token || null; },
  role()   { return this.getSession()?.role  || null; },
  isAdmin(){ return this.role() === 'admin'; },
  isNurse(){ return this.role() === 'nurse'; },

  headers() {
    const t = this.token();
    return { 'Content-Type':'application/json', ...(t ? {'Authorization':`Bearer ${t}`} : {}) };
  },

  requireAuth() {
    if (!this.getSession()) { window.location.href = '/login'; return false; }
    return true;
  },
  requireAdmin() {
    const s = this.getSession();
    if (!s) { window.location.href = '/login'; return false; }
    if (s.role !== 'admin') { window.location.href = '/dashboard'; return false; }
    return true;
  },
  requireGuest() {
    if (this.getSession()) { window.location.href = '/dashboard'; return false; }
    return true;
  },
  logout() { this.clearSession(); window.location.href = '/login'; },

  async api(path, options = {}) {
    const res = await fetch(path, {
      headers: this.headers(),
      ...options,
      body: options.body ? JSON.stringify(options.body) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  },
};

// ── NAV ─────────────────────────────────────────────────────────
function renderNav(activePage) {
  const session    = DS.getSession();
  const isLoggedIn = !!session;
  const isAdmin    = session?.role === 'admin';
  const isNurse    = session?.role === 'nurse';
  const initials   = session
    ? ((session.first_name || session.name || '').charAt(0) +
       (session.last_name  || '').charAt(0)).toUpperCase()
    : '';
  const displayName = session?.hospital_name || session?.name || '';

  const navLinks = isLoggedIn ? `
    <a href="/dashboard" class="nav-link ${activePage==='dashboard'?'active':''}">
      <span class="nav-icon">📊</span> Dashboard
    </a>
    <a href="/devices" class="nav-link ${activePage==='devices'?'active':''}">
      <span class="nav-icon">📡</span> Devices
    </a>
    ${isAdmin ? `<a href="/nurses" class="nav-link ${activePage==='nurses'?'active':''}">
      <span class="nav-icon">👩‍⚕️</span> Nurses
    </a>` : ''}
    ${isNurse ? `<a href="/handover" class="nav-link ${activePage==='handover'?'active':''}">
      <span class="nav-icon">🔄</span> Handover
    </a>` : ''}
    ${isAdmin ? `<a href="/settings" class="nav-link ${activePage==='settings'?'active':''}">
      <span class="nav-icon">⚙️</span> Settings
    </a>` : ''}
  ` : `
    <a href="/#features" class="nav-link">Features</a>
    <a href="/#how" class="nav-link">How it works</a>
    <a href="/#pricing" class="nav-link">Pricing</a>
  `;

  const rolePill = isLoggedIn ? `
    <span style="font-family:var(--font-mono);font-size:10px;padding:3px 9px;border-radius:100px;
      background:${isAdmin ? 'rgba(0,113,188,0.08)' : 'rgba(0,150,90,0.08)'};
      color:${isAdmin ? 'var(--accent2)' : 'var(--ok)'};
      border:1px solid ${isAdmin ? 'rgba(0,113,188,0.2)' : 'rgba(0,150,90,0.2)'};
      letter-spacing:1px;text-transform:uppercase;font-weight:600;">
      ${isAdmin ? 'Admin' : 'Nurse' + (session.pin ? ' · #'+session.pin : '')}
    </span>` : '';

  const navRight = isLoggedIn ? `
    <div class="live-badge"><div class="live-dot"></div>LIVE</div>
    ${rolePill}
    <span class="nav-hospital">${displayName}</span>
    <div class="nav-avatar" tabindex="0">
      ${initials || (isNurse ? '👩' : '🏥')}
      <div class="nav-menu-dropdown">
        ${isAdmin ? `<a href="/settings" class="nav-dropdown-item">⚙️ &nbsp;Settings</a>` : ''}
        ${isAdmin ? `<a href="/nurses"   class="nav-dropdown-item">👩‍⚕️ &nbsp;Nurse Panel</a>` : ''}
        ${isNurse ? `<a href="/dashboard" class="nav-dropdown-item">🔄 &nbsp;My Beds</a>` : ''}
        <div class="nav-dropdown-divider"></div>
        <div class="nav-dropdown-item danger" onclick="DS.logout()">↩ &nbsp;Sign out</div>
      </div>
    </div>
  ` : `
    <a href="/login"    class="btn btn-ghost btn-sm">Sign in</a>
    <a href="/register" class="btn btn-primary btn-sm">Get started</a>
  `;

  const el = document.getElementById('nav');
  if (el) el.innerHTML = `
    <a href="/" class="nav-brand">
      <div class="nav-logo-icon">💧</div>
      <span class="nav-brand-name">DropSafe</span>
    </a>
    <div class="nav-links">${navLinks}</div>
    <div class="nav-right">${navRight}</div>
  `;
}

// ── TOASTS ───────────────────────────────────────────────────────
function _initToasts() {
  if (!document.getElementById('toast-container')) {
    const el = document.createElement('div');
    el.id = 'toast-container';
    document.body.appendChild(el);
  }
}

function showToast(type, title, body, duration = 5000) {
  _initToasts();
  const icons = { danger:'🚨', ok:'✅', warning:'⚠️', info:'ℹ️' };
  const t = document.createElement('div');
  t.className = `toast toast-${type}`;
  t.innerHTML = `
    <div class="toast-icon">${icons[type]||'ℹ️'}</div>
    <div>
      <div class="toast-title">${title}</div>
      <div class="toast-body">${body}</div>
    </div>`;
  t.onclick = () => t.remove();
  document.getElementById('toast-container').appendChild(t);
  setTimeout(() => { t.style.opacity='0'; t.style.transform='translateY(8px)'; t.style.transition='all 0.3s'; }, duration-300);
  setTimeout(() => t.remove(), duration);
}

// ── FORM UTILS ───────────────────────────────────────────────────
function showMsg(id, type, text) {
  const el = document.getElementById(id);
  if (!el) return;
  el.className = `msg-box show msg-${type}`;
  el.innerHTML = `<span>${type==='error'?'⚠':'✓'}</span> ${text}`;
}
function hideMsg(id) { const el=document.getElementById(id); if(el) el.className='msg-box'; }

function setLoading(btn, state) {
  if (!btn) return;
  btn.classList.toggle('btn-loading', state);
  btn.disabled = state;
}

function togglePw(inputId, btn) {
  const input = document.getElementById(inputId);
  if (!input) return;
  input.type = input.type === 'password' ? 'text' : 'password';
  btn.textContent = input.type === 'password' ? '👁' : '🙈';
}

function checkPwStrength(pw, barsId, labelId) {
  const bars  = document.querySelectorAll(`#${barsId} .pw-bar`);
  const label = document.getElementById(labelId);
  if (!bars.length) return;
  let score = 0;
  if (pw.length >= 8)           score++;
  if (/[A-Z]/.test(pw))         score++;
  if (/[0-9]/.test(pw))         score++;
  if (/[^A-Za-z0-9]/.test(pw)) score++;
  const cls    = ['','weak','medium','strong','strong'];
  const labels = ['','Weak','Fair','Good','Strong'];
  const colors = ['','var(--danger)','var(--warn)','var(--warn)','var(--ok)'];
  bars.forEach((b,i) => { b.className='pw-bar'; if(i<score) b.classList.add(cls[score]); });
  if (label) { label.textContent=pw.length>0?labels[score]:''; label.style.color=colors[score]; }
}

function startClock(elId) {
  const el = document.getElementById(elId);
  if (!el) return;
  const tick = () => el.textContent = new Date().toLocaleTimeString('en-IN',{hour12:false});
  tick(); setInterval(tick, 1000);
}

// ── DEMO FALLBACK ACCOUNTS ────────────────────────────────────────
const DEMO_ADMIN_ACCOUNTS = {
  'demo@cityhospital.com': {
    password:'demo1234', token:'demo-token-001', role:'admin',
    hospital_name:'City General Hospital', facility_type:'govt_hospital',
    first_name:'Admin', last_name:'Demo', email:'demo@cityhospital.com', city:'Pune',
  },
  'admin@ramaimc.in': {
    password:'admin1234', token:'demo-token-002', role:'admin',
    hospital_name:'Ram AI Medical Centre', facility_type:'pvt_hospital',
    first_name:'Admin', last_name:'Ram', email:'admin@ramaimc.in', city:'Mumbai',
  },
};

const DEMO_NURSE_ACCOUNTS = {
  'priya@cityhospital.com': {
    password:'nurse123', token:'nurse-token-001', role:'nurse', pin:'11111',
    name:'Priya Sharma', hospital_token:'demo-token-001',
    hospital_name:'City General Hospital', assigned_beds:['BED_01','BED_02'], status:'available',
  },
  'anita@cityhospital.com': {
    password:'nurse123', token:'nurse-token-002', role:'nurse', pin:'22222',
    name:'Anita Desai', hospital_token:'demo-token-001',
    hospital_name:'City General Hospital', assigned_beds:['BED_03','BED_04'], status:'busy',
  },
};

// Demo beds per hospital token
const DEMO_BEDS = {
  'demo-token-001': [
    {bed_id:'BED_01',ward:'ICU-A', weight_grams:481,pct_remaining:96.2,status:'OK',      online:true, assigned_nurse:'Priya Sharma', assigned_nurse_status:'available'},
    {bed_id:'BED_02',ward:'ICU-A', weight_grams:213,pct_remaining:42.6,status:'OK',      online:true, assigned_nurse:'Priya Sharma', assigned_nurse_status:'available'},
    {bed_id:'BED_03',ward:'Ward-B',weight_grams:37, pct_remaining:7.4, status:'LOW',     online:true, assigned_nurse:'Anita Desai',  assigned_nurse_status:'busy',
     active_alert:{bed_id:'BED_03',pct:7.4,status:'LOW',resolved:false,created_at:new Date().toISOString()}},
    {bed_id:'BED_04',ward:'Ward-B',weight_grams:14, pct_remaining:2.8, status:'CRITICAL',online:true, assigned_nurse:'Anita Desai',  assigned_nurse_status:'busy',
     active_alert:{bed_id:'BED_04',pct:2.8,status:'CRITICAL',resolved:false,created_at:new Date().toISOString()}},
    {bed_id:'BED_05',ward:'Ward-C',weight_grams:302,pct_remaining:60.4,status:'OK',      online:true, assigned_nurse:'Kavya Nair',   assigned_nurse_status:'available'},
  ],
  'demo-token-002': [
    {bed_id:'BED_01',ward:'OPD',    weight_grams:320,pct_remaining:64.0,status:'OK',      online:true, assigned_nurse:null},
    {bed_id:'BED_02',ward:'OPD',    weight_grams:155,pct_remaining:31.0,status:'OK',      online:true, assigned_nurse:null},
    {bed_id:'BED_03',ward:'Surgery',weight_grams:22, pct_remaining:4.4, status:'CRITICAL',online:true, assigned_nurse:null,
     active_alert:{bed_id:'BED_03',pct:4.4,status:'CRITICAL',resolved:false,created_at:new Date().toISOString()}},
  ],
};

// Simulate demo bed decay
let _demoDecayInit = false;
function _startDemoDecay(htok) {
  if (_demoDecayInit) return; _demoDecayInit = true;
  setInterval(() => {
    const beds = DEMO_BEDS[htok];
    if (!beds) return;
    beds.forEach(b => {
      if (!b.online) return;
      b.weight_grams  = Math.max(0, b.weight_grams - Math.random()*1.5);
      b.pct_remaining = parseFloat(((b.weight_grams/500)*100).toFixed(1));
      b.status = b.pct_remaining>10 ? 'OK' : b.pct_remaining>5 ? 'LOW' : 'CRITICAL';
      if (b.status !== 'OK') {
        if (!b.active_alert || b.active_alert.resolved) {
          b.active_alert = {bed_id:b.bed_id,pct:b.pct_remaining,status:b.status,resolved:false,created_at:new Date().toISOString()};
        }
      }
    });
  }, 3000);
}
