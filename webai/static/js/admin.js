// แผงควบคุมของผู้ดูแลระบบ (view-admin)

/* ── ภาพรวม ───────────────────────────────────────────────── */

const _adminCharts = {};
function drawLines(id, labels, series) {
  _adminCharts[id]?.destroy();
  const empty = !series.some(([, data]) => data.some(Boolean)); // กราฟเส้นศูนย์ไม่บอกอะไร
  $(id).parentElement.classList.toggle('hidden', empty);
  if (empty || typeof Chart === 'undefined') return;
  const css = getComputedStyle($('view-admin')), ink = n => css.getPropertyValue(n).trim();
  const dark = document.documentElement.classList.contains('dark');
  const colors = dark ? ['#338ced', '#e76624', '#00a888'] : ['#257de0', '#f47230', '#00b894'];
  const font = { family: getComputedStyle(document.body).fontFamily, size: 13 };
  _adminCharts[id] = new Chart($(id), {
    type: 'line',
    data: { labels, datasets: series.map(([label, data], i) => ({ label, data, borderColor: colors[i], backgroundColor: colors[i], borderWidth: 2, pointRadius: 3 })) },
    options: {
      maintainAspectRatio: false, animation: false, interaction: { mode: 'index', intersect: false },
      plugins: { legend: { position: 'bottom', labels: { color: ink('--text'), font, boxWidth: 12, boxHeight: 2 } } },
      scales: {
        x: { grid: { display: false }, ticks: { color: ink('--muted'), font, maxRotation: 0 } },
        y: { beginAtZero: true, grid: { color: ink('--line') }, border: { display: false }, ticks: { color: ink('--muted'), font, precision: 0 } },
      },
    },
  });
}

// สัดส่วนคำตอบ AI ที่ได้ถูกใจ จากคนที่กดให้คะแนน
const likePct = f => { const up = f[1] || 0, all = up + (f[-1] || 0); return all ? `${Math.round(up * 100 / all)}%` : '-'; };
const dayMonth = d => new Date(`${d}T00:00`).toLocaleDateString('th-TH', { day: 'numeric', month: 'short' });
async function loadAdminOverview() {
  const get = url => apiFetch(url).catch(() => ({}));
  const [stats, sec, likes, more] = await Promise.all([get('/api/admin/dashboard/stats'), get('/api/admin/security/metrics?days=30'), get('/api/stats'), get('/api/admin/analytics')]);
  const t = sec.metrics?.totals || {}, feedback = likes.feedback || {}, a = more.stats || {};
  $('adminNums').innerHTML = numbers([
    ['ผู้ใช้', stats.total_users ?? 0], ['ถาม AI ทั้งหมด', stats.total_queries ?? 0], ['คำตอบที่ถูกใจ', likePct(feedback)],
    ['ข้อมูลในคลัง', stats.kb_size ?? 0], ['ไฟล์ที่อัปโหลด', `${stats.uploads_size_mb ?? 0} MB`]]);
  $('adminSecNums').innerHTML = numbers([['เข้าสู่ระบบ', t.total_logins || 0], ['ผิดพลาด', t.failed_logins || 0], ['บัญชีถูกล็อก', t.lockout_incidents || 0]]);

  const days = Array.from({ length: 7 }, (_, i) => { const d = new Date(); d.setDate(d.getDate() - 6 + i); return localDateStr(d); });
  const perDay = rows => days.map(d => (rows || []).find(r => r.day === d)?.count || 0);
  drawLines('activityChart', days.map(dayMonth), [['ถาม AI', perDay(a.daily_queries)], ['โพสต์', perDay(a.daily_posts)], ['แชท', perDay(a.daily_chat)]]);
  const line = sec.metrics?.timeline || [];
  drawLines('loginChart', line.map(x => dayMonth(x.date_str)), [['เข้าสู่ระบบ', line.map(x => x.logins || 0)], ['ผิดพลาด', line.map(x => x.failed_logins || 0)]]);
  await loadTeamUsers().catch(() => {});
  const posters = a.top_posters || [], most = posters[0]?.count || 1;
  $('adminPosters').innerHTML = posters.map(p => {
    const u = _teamUsers.find(x => x.username === p.user) || { display_name: p.user };
    return `<div class="ui-row ad-poster">${personAvatar(u)}<span class="grow"><b>${escHtml(u.display_name)}</b><i style="--w:${Math.round(p.count * 100 / most)}%"></i></span><span>${p.count} โพสต์</span></div>`;
  }).join('') || '<p class="ui-empty">ยังไม่มีโพสต์</p>';
}

/* ── ผู้ใช้ ────────────────────────────────────────────────── */

let _adminUsers = [];
function loadAdminUsers() {
  return fillBox($('adminUserList'), '/api/admin/users', ({ users = [] }) => {
    _adminUsers = users;
    const off = users.filter(u => !u.is_active).length;
    $('adminUserCount').textContent = `${users.length} คน${off ? ` ระงับอยู่ ${off} คน` : ''}`;
    return adminUserRows();
  });
}
function adminUserRows() {
  const q = $('adminUserSearch').value.trim().toLowerCase();
  return _adminUsers.filter(u => [u.username, u.display_name, u.department].join(' ').toLowerCase().includes(q)).map(u => `
    <button type="button" class="ui-row" onclick="openEditUserModal('${_jsq(u.username)}')">
      ${personAvatar(u)}
      <span class="grow"><b>${escHtml(u.display_name || u.username)}</b><small>${escHtml([`@${u.username}`, deptOf(u)].filter(Boolean).join(' · '))}</small></span>
      <span class="ui-tag ${u.is_active ? '' : 'bad'}">${u.is_active ? { admin: 'ผู้ดูแลระบบ', superadmin: 'Super Admin' }[u.role] || 'ผู้ใช้' : 'ระงับอยู่'}</span>
    </button>`).join('') || '<p class="ui-empty">ไม่พบผู้ใช้</p>';
}

const KB_PERMISSIONS = MEMBER_PERMISSIONS.filter(([k]) => /kb|financial/.test(k));
const LINE_COMMANDS = { report: 'สรุปรายจ่าย', links: 'ขอลิงก์ระบบ', reconcile: 'กระทบยอด', search: 'ค้นหาไฟล์', folder: 'เลือกโฟลเดอร์', leave: 'บันทึกวันลา' };
const userFields = u => `
  <label>ชื่อที่แสดง<input name="display_name" class="ui-input" value="${escHtml(u.display_name || '')}"></label>
  <label>แผนก<input name="department" class="ui-input" value="${escHtml(u.department || '')}"></label>
  <label>บทบาท<select name="role" class="ui-input"${u.username === 'Admin' ? ' disabled' : ''}><option value="user">ผู้ใช้</option><option value="admin"${u.role === 'admin' ? ' selected' : ''}>ผู้ดูแลระบบ</option></select></label>`;
const userChecks = (u, list) => list.map(([k, label]) => `<label class="ui-check"><input type="checkbox" name="${k}"${u[k] ? ' checked' : ''}>${label}</label>`).join('');

function openEditUserModal(username) {
  const u = _adminUsers.find(x => x.username === username), url = `/api/admin/users/${encodeURIComponent(username)}`;
  const lineOk = (u.line_permissions ?? Object.keys(LINE_COMMANDS).join()).split(',');
  const form = openFormModal(u.display_name || username, `
    <div class="ui-form two">${userFields(u)}<label>หมายเหตุ<input name="notes" class="ui-input" value="${escHtml(u.notes || '')}"></label></div>
    <div><b>สิทธิ์</b>
      <label class="ui-check"><input type="checkbox" name="is_active"${u.is_active ? ' checked' : ''}${username === 'Admin' ? ' disabled' : ''}>เข้าสู่ระบบได้</label>${userChecks(u, KB_PERMISSIONS)}</div>
    <div><b>สั่งงานผ่าน LINE</b><div class="look-colors">${Object.entries(LINE_COMMANDS).map(([k, t]) => `<label class="ui-check"><input type="checkbox" name="line" value="${k}"${lineOk.includes(k) ? ' checked' : ''}>${t}</label>`).join('')}</div></div>
    <div class="ui-bar"><button type="button" class="ui-btn" data-do="password">ตั้งรหัสผ่านใหม่</button>${u.line_user_id ? '<button type="button" class="ui-btn" data-do="line">เลิกเชื่อม LINE</button>' : ''}</div>`,
  async f => {
    const v = f.elements;
    await apiSend(url, 'PUT', {
      ...Object.fromEntries(['display_name', 'department', 'role', 'notes'].map(k => [k, v[k].value.trim()])),
      ...Object.fromEntries(['is_active', ...KB_PERMISSIONS.map(p => p[0])].map(k => [k, v[k].checked])),
      line_permissions: [...v.line].filter(c => c.checked).map(c => c.value).join(','),
    });
    toast('บันทึกแล้ว', 'success');
    loadAdminUsers();
  }, {
    wide: true, removeText: 'ลบผู้ใช้',
    remove: username !== 'Admin' && (async () => {
      if (!await showConfirm('ลบผู้ใช้', `ลบ ${u.display_name || username} และข้อมูลทั้งหมดของบัญชีนี้ กู้คืนไม่ได้`, { type: 'danger', confirmText: 'ลบผู้ใช้' })) return false;
      await apiSend(url, 'DELETE');
      toast('ลบผู้ใช้แล้ว', 'success');
      loadAdminUsers();
    }),
  });
  form.querySelector('.ui-bar').onclick = async e => {
    if (e.target.dataset.do === 'password') {
      openNameModal('ตั้งรหัสผ่านใหม่', 'รหัสผ่านใหม่', '', async password => {
        await apiSend(`${url}/reset-password`, 'POST', { password });
        toast('ตั้งรหัสผ่านใหม่แล้ว', 'success');
      });
    } else if (e.target.dataset.do === 'line' && await doAction(`${url}/unbind-line`, 'POST', null, 'เลิกเชื่อม LINE แล้ว')) {
      e.target.remove();
      loadAdminUsers();
    }
  };
}

function openCreateUserModal() {
  openFormModal('เพิ่มผู้ใช้', `
    <div class="ui-form two">
      <label>ชื่อผู้ใช้<input name="username" class="ui-input" required autocomplete="off" autocapitalize="none"></label>
      <label>รหัสผ่าน<input name="password" class="ui-input" required autocomplete="new-password"></label>
      ${userFields({})}
    </div>
    <div><b>สิทธิ์</b>${userChecks({}, KB_PERMISSIONS.filter(([k]) => /kb/.test(k)))}</div>`,
  async f => {
    const v = Object.fromEntries(new FormData(f));
    ['can_view_kb', 'can_edit_kb', 'can_delete_kb'].forEach(k => { v[k] = k in v; });
    await apiSend('/api/admin/users', 'POST', v);
    toast('เพิ่มผู้ใช้แล้ว', 'success');
    loadAdminUsers();
  }, { ok: 'เพิ่ม' });
}

/* ── ตรวจความปลอดภัย (Super Admin) ────────────────────────── */

async function loadSecurityCenter() {
  const get = url => apiFetch(url).catch(() => ({}));
  const [{ health: h = {} }, { blacklist = [] }, intel, { logs = [] }] = await Promise.all(
    ['health-status', 'blacklist', 'threat-intel', 'audit-logs'].map(u => get(`/api/security/${u}`)));
  $('secNums').innerHTML = numbers([['คะแนนรวม', `${h.overall_health_score ?? '-'}%`], ['บันทึกไม่ถูกแก้', `${h.log_integrity_percent ?? '-'}%`], ['เปิดยืนยันสองชั้น', `${h.mfa_adoption_percent ?? 0}%`], ['เข้าระบบผิดใน 24 ชม.', h.failed_logins_24h ?? 0]]);
  const threats = (intel.active_threat_ips || []).map(t => `<div class="ui-row"><span class="grow"><b>${escHtml(t.ip)}</b><small>น่าสงสัยใน 24 ชั่วโมง</small></span><span class="ui-tag warn">${t.incidents} ครั้ง</span></div>`);
  $('secBlocked').innerHTML = [...blacklist.map(b => `
    <div class="ui-row"><span class="grow"><b>${escHtml(b.ip_address)}</b><small>${escHtml(b.reason)}</small></span><span class="ui-tag bad">${b.violation_count} ครั้ง</span><button type="button" class="ui-btn" onclick="unblockSecurityIp('${_jsq(b.ip_address)}')">เลิกบล็อก</button></div>`), ...threats].join('') || '<p class="ui-empty">ไม่มี IP ที่ถูกบล็อกหรือน่าสงสัย</p>';
  $('secLogs').innerHTML = logs.slice(0, 15).map(l => `
    <div class="ui-row"><span class="grow"><b>${escHtml(auditActionName(l.action))}</b><small>${escHtml([l.username, l.ip_address, l.timestamp && shortTime(l.timestamp)].filter(Boolean).join(' · '))}</small></span>${l.is_verified ? '' : '<span class="ui-tag bad">ถูกแก้ไข</span>'}</div>`).join('') || '<p class="ui-empty">ยังไม่มีบันทึก</p>';
}
async function unblockSecurityIp(ip) {
  if (await doAction('/api/security/unblock-ip', 'POST', { ip_address: ip }, 'เลิกบล็อกแล้ว')) loadSecurityCenter();
}

// แต่ละการตรวจคืนข้อความผล [ปกติไหม, ข้อความ]
const SECURITY_CHECKS = {
  files: ['/api/security/verify-integrity', 'POST', d => {
    const bad = (d.files || []).filter(f => !f.valid);
    return [!bad.length, bad.length ? `พบไฟล์ถูกแก้ไข: ${bad.map(f => f.file).join(', ')}` : `ตรวจ ${d.total_scanned || 0} ไฟล์ ไม่พบไฟล์ถูกแก้ไข`];
  }],
  kb: ['/api/kb/anomalies', 'GET', d => {
    const found = [...(d.duplicates || []).map(x => x.suggestion), ...(d.anomalies || []).map(x => x.description)];
    return [!found.length, found.join(', ') || `ตรวจ ${d.total_scanned || 0} ไฟล์ ไม่พบไฟล์ซ้ำหรือเสีย`];
  }],
  users: ['/api/security/analyze-behavior', 'POST', d => {
    const a = d.analysis || {};
    return [!a.anomalies?.length, a.anomalies?.join(', ') || 'ไม่พบการใช้งานผิดปกติ'];
  }],
};
async function runSecurityCheck(btn, name) {
  const [url, method, read] = SECURITY_CHECKS[name], out = btn.previousElementSibling.lastElementChild;
  btn.disabled = true;
  out.className = '';
  out.textContent = 'กำลังตรวจ';
  try {
    const [ok, text] = read(await apiSend(url, method, method === 'POST' ? {} : undefined));
    out.className = ok ? 'ok' : 'bad';
    out.textContent = text;
  } catch (e) { out.textContent = `ตรวจไม่ได้: ${e.message}`; }
  btn.disabled = false;
}
function testPiiMasking() {
  openNameModal('ลองปิดข้อมูลส่วนตัว', 'ข้อความ เช่น เลขบัตรประชาชนหรือเบอร์โทร', '', async text => {
    const d = await apiSend('/api/security/mask-pii', 'POST', { text });
    openInfoModal('สิ่งที่ AI เห็น', `<p>${escHtml(d.masked_text)}</p><small>${d.count ? `ปิดข้อมูลส่วนตัว ${d.count} จุด` : 'ไม่พบข้อมูลส่วนตัว'}</small>`);
  }, { ok: 'ดูผล' });
}

/* ── ระบบ ─────────────────────────────────────────────────── */

async function loadAdminSettings() {
  if (!$('settingAllowUserEdit')) return;
  const [{ settings = {} }, list] = await Promise.all([apiFetch('/api/admin/settings').catch(() => ({})), apiFetch('/api/admin/whitelist').catch(() => ({}))]);
  state.appSettings = settings;
  $('settingAllowUserEdit').checked = settings.allow_user_edit === '1';
  $('settingEmailWhitelist').checked = !!list.enabled;
  $('whitelistContainer').classList.toggle('hidden', !list.enabled);
  $('whitelistEmailList').innerHTML = (list.emails || []).map(x => `
    <div class="ui-row"><span class="grow"><b>${escHtml(x.email)}</b><small>เพิ่มโดย ${escHtml(x.added_by)}</small></span><button type="button" class="ui-icon" onclick="removeWhitelistEmail('${_jsq(x.email)}')" title="ลบ" aria-label="ลบอีเมลนี้"><i data-lucide="trash-2"></i></button></div>`).join('') || '<p class="ui-empty">ยังไม่มีอีเมล จึงยังไม่มีใครเข้าด้วย Google ได้</p>';
  initIcons();
}
async function saveAdminSetting(key, value) {
  if (await doAction('/api/admin/settings', 'POST', { [key]: value }, 'บันทึกแล้ว')) state.appSettings[key] = value;
  else loadAdminSettings();
}
async function toggleEmailWhitelist(enabled) {
  await doAction('/api/admin/whitelist/toggle', 'POST', { enabled }, 'บันทึกแล้ว');
  loadAdminSettings();
}
function addWhitelistEmail() {
  openNameModal('เพิ่มอีเมล', 'อีเมล', '', async email => { await apiSend('/api/admin/whitelist', 'POST', { email }); loadAdminSettings(); }, { ok: 'เพิ่ม' });
}
async function removeWhitelistEmail(email) {
  if (!await showConfirm('ลบอีเมล', `${email} จะเข้าสู่ระบบด้วย Google ไม่ได้`, { type: 'danger', confirmText: 'ลบ' })) return;
  if (await doAction(`/api/admin/whitelist/${encodeURIComponent(email)}`, 'DELETE', null, 'ลบแล้ว')) loadAdminSettings();
}
async function adminClearAllNotifs() {
  if (!await showConfirm('ลบการแจ้งเตือนทั้งหมด', 'ลบการแจ้งเตือนของทุกคน กู้คืนไม่ได้', { type: 'danger', confirmText: 'ลบทั้งหมด' })) return;
  await doAction('/api/admin/notifications/clear_all', 'POST', null, 'ลบการแจ้งเตือนแล้ว');
  loadNotifications();
}
async function wipeKnowledgeBase() {
  if (!await showConfirm('ล้างคลังความรู้', 'ลบเอกสารทั้งหมดที่ AI ใช้ตอบ กู้คืนไม่ได้', { type: 'danger', confirmText: 'ล้างทั้งหมด' })) return;
  if (await doAction('/api/wipe', 'POST', null, 'ล้างคลังความรู้แล้ว')) loadFiles();
}

/* ── จัดการข้อความแชท ─────────────────────────────────────── */

async function openAdminChatPanel() {
  const { rooms = [], dm_pairs = [] } = await apiFetch('/api/admin/chat/overview').catch(() => ({}));
  // [ชื่อ, ที่อยู่ข้อความ, ที่อยู่ลบทีละข้อความ, ที่อยู่ลบทั้งหมด, ข้อมูลที่ส่งตอนลบทั้งหมด]
  const sources = [['แชทกับ AI', '/api/admin/chat/ai', 'ai', '/api/admin/chat/ai/clear', {}],
    ...rooms.map(r => [`กลุ่ม ${r.name}`, `/api/admin/chat/room/${r.id}`, 'room', `/api/admin/chat/room/${r.id}/clear`, {}]),
    ...dm_pairs.map(p => [`${p.user1} กับ ${p.user2}`, `/api/admin/chat/dm?${new URLSearchParams({ user1: p.user1, user2: p.user2 })}`, 'dm', '/api/admin/chat/dm/clear', { user1: p.user1, user2: p.user2 }])];
  const form = openFormModal('จัดการข้อความแชท', `
    <label>แชท<select name="from" class="ui-input">${sources.map(([t], i) => `<option value="${i}">${escHtml(t)}</option>`).join('')}</select></label><div class="ui-list"></div>`,
  async f => {
    const ids = new FormData(f).getAll('id'), kind = sources[f.elements.from.value][2];
    if (!ids.length) throw new Error('เลือกข้อความก่อน');
    if (!await showConfirm(`ลบ ${ids.length} ข้อความ`, 'กู้คืนไม่ได้', { type: 'danger', confirmText: 'ลบ' })) return false;
    for (const id of ids) await apiSend(`/api/admin/chat/${kind}/delete/${id}`, 'DELETE');
    toast('ลบแล้ว', 'success');
    load();
    return false;
  }, {
    wide: true, ok: 'ลบที่เลือก', removeText: 'ลบทั้งแชท',
    remove: async () => {
      const [name, , , url, body] = sources[form.elements.from.value];
      if (!await showConfirm('ลบทั้งแชท', `ลบทุกข้อความใน ${name} กู้คืนไม่ได้`, { type: 'danger', confirmText: 'ลบทั้งหมด' })) return false;
      await apiSend(url, 'POST', body);
      toast('ลบแล้ว', 'success');
      load();
      return false;
    },
  });
  const load = () => fillBox(form.querySelector('.ui-list'), sources[form.elements.from.value][1], ({ messages = [] }) => messages.map(m => `
    <label class="ui-row ui-check"><input type="checkbox" name="id" value="${Number(m.id)}"><span class="grow"><b>${escHtml(m.role === 'bot' ? 'AI' : m.username || m.sender)}</b><span class="two-lines">${escHtml(m.text || 'ไฟล์หรือรูป')}</span>${m.timestamp ? `<small>${shortTime(m.timestamp)}</small>` : ''}</span></label>`).join(''));
  form.elements.from.onchange = load;
  load();
}

/* ── แถบเตือนของระบบ (เช่น คีย์ Google หมดอายุ) ───────────── */

async function checkSystemAlerts() {
  if (!state.user || (!state.isSuperAdmin && !state.isOrgAdmin && !state.isAdmin)) return;
  const { alerts = [] } = await apiFetch('/api/admin/system-alerts').catch(() => ({}));
  const a = alerts.find(x => localStorage.getItem(`dismissed_alert_${x.id}`) !== 'true');
  $('systemAlertBanner')?.remove();
  if (!a) return;
  const bar = Object.assign(document.createElement('div'), { id: 'systemAlertBanner', className: 'ui' });
  bar.innerHTML = `<i data-lucide="triangle-alert"></i><span class="grow"><b>${escHtml(a.title)}</b> ${escHtml(a.message)} ${escHtml(a.hint || '')}</span><button type="button" class="ui-icon" title="ปิด" aria-label="ปิดข้อความเตือน"><i data-lucide="x"></i></button>`;
  bar.querySelector('button').onclick = () => {
    localStorage.setItem(`dismissed_alert_${a.id}`, 'true');
    bar.remove();
    apiFetch('/api/admin/dismiss-alert', { method: 'POST', body: JSON.stringify({ alert_id: a.id }) }).catch(() => {});
  };
  document.body.prepend(bar);
  initIcons();
}
setTimeout(checkSystemAlerts, 2500);

Object.assign(paneLoaders, { adminOverview: loadAdminOverview, adminUsers: loadAdminUsers, adminSecurity: loadSecurityCenter, adminSystem: loadAdminSettings });
