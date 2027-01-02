// หน้าจัดการองค์กร (view-org): สมาชิก แผนก การลา เวลาเข้างาน (ส่วนของบริษัทอยู่ใน org_company.js)
// แต่ละหมวดโหลดเมื่อเปิด ดู paneLoaders ใน settings.js

let _orgMembersCache = [];
let _orgDepartmentsCache = [];
let _orgMembersLoaded = false;

const orgPane = name => $(`orgTabContent-${name}`);
const ORG_TAB_ALIAS = { google: 'connect', peak: 'connect', lifecycle: 'members' }; // ชื่อเดิมที่ลิงก์เก่ายังใช้
function switchOrgTab(tab) {
  // แท็บการเงินที่ย้ายไปรวมกับหน้าการเงินองค์กรแล้ว — redirect อย่างปลอดภัยไม่ให้ลิงก์เก่าพัง
  if (tab === 'approvals' || tab === 'categories') {
    showView('dashboard');
    if (typeof switchTab === 'function') switchTab(tab === 'approvals' ? 'approvals' : 'expense_cats');
    return;
  }
  showPane(`orgTabContent-${ORG_TAB_ALIAS[tab] || tab}`);
}

// โหลดข้อมูลแล้ววาดลงกล่อง ถ้าโหลดไม่ได้บอกเหตุผลในกล่องนั้น
async function fillBox(box, url, render) {
  const card = box.matches('.ui-stack') ? inCard : x => x;
  try {
    box.innerHTML = render(await apiSend(url, 'GET')) || card('<p class="ui-empty">ยังไม่มีรายการ</p>');
    initIcons();
  } catch (e) {
    box.innerHTML = card(`<p class="ui-empty">เปิดไม่ได้: ${escHtml(e.message)}</p>`);
  }
}
const inCard = html => `<div class="ui-card">${html}</div>`;
// คนจากชื่อผู้ใช้: ใช้ข้อมูลสมาชิกถ้ามี ไม่มีก็ใช้ชื่อที่แสดงจากรายชื่อทีม
const orgPerson = u => _orgMembersCache.find(m => m.username.toLowerCase() === String(u || '').toLowerCase())
  || { username: u || '', display_name: (typeof userName === 'function' && userName(u)) || u || '' };
const orgName = u => { const m = orgPerson(u); return m.display_name || m.username; };
const ensureOrgMembers = () => (_orgMembersLoaded ? Promise.resolve() : loadOrgMembers().catch(() => {}));
const safeColor = c => (/^#[0-9a-f]{3,8}$/i.test(c || '') ? c : '#2563eb');
// รูปคนซ้อนกัน เกินจำนวนบอกเป็น +n
const avatarStack = (people, max = 4) => people.length ? `<span class="om-stack" aria-hidden="true">${people.slice(0, max).map(m => personAvatar(m)).join('')}${people.length > max ? `<i>+${people.length - max}</i>` : ''}</span>` : '';
const deptOf = m => (m.department === 'General' ? '' : m.department); // General คือยังไม่ได้ตั้งแผนก
const numbers = items => `<div class="ui-nums">${items.map(([label, value]) => `<div><small>${label}</small><b>${value}</b></div>`).join('')}</div>`;
const optionList = (first, values, selected) => `<option value="">${first}</option>${values.map(v => `<option${v === selected ? ' selected' : ''}>${escHtml(v)}</option>`).join('')}`;
const distinct = (rows, key) => [...new Set(rows.map(r => (r[key] || '').trim()).filter(Boolean))].sort();
const keepSelect = (id, first, values) => { $(id).innerHTML = optionList(first, values, $(id).value); };
const shortTime = ts => serverDate(ts).toLocaleString('th-TH', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const personAvatar = (m, css = '') => `<span class="ui-avatar ${css}">${m.avatar_url ? `<img src="${_safeUrl(m.avatar_url)}" alt="" referrerpolicy="no-referrer">` : escHtml(nameInitial(m.display_name || m.full_name || m.username))}</span>`;

function downloadCsv(name, rows) {
  // เติม ' หน้าสูตร กัน Excel รันข้อความที่คนอื่นพิมพ์มา
  const cell = v => `"${String(v ?? '').replace(/^([=+\-@])/, "'$1").replace(/"/g, '""')}"`;
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob(['﻿' + rows.map(r => r.map(cell).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

// ทำรายการแล้วแจ้งผล คืนคำตอบเมื่อสำเร็จ
async function doAction(url, method, body, done) {
  try {
    const res = await apiSend(url, method, body);
    toast(done, 'success');
    return res;
  } catch (e) {
    if (e.message !== '__billing_handled__') toast(e.message, 'error');
  }
}

/* ── สมาชิก ───────────────────────────────────────────────── */

async function loadOrgMembers() {
  try {
    const data = await apiSend('/api/org/me', 'GET');
    _orgMembersCache = data.members || [];
    _orgMembersLoaded = true;
    if (data.org?.name) $('orgPanelName').textContent = data.org.name;
    keepSelect('orgFilterDept', 'ทุกแผนก', distinct(_orgMembersCache, 'department'));
    renderOrgMembers();
    renderOrgTree();
    const q = await apiFetch('/api/org/quota');
    if (q.ok) {
      _orgQuota = q;
      $('orgQuotaUsageText').textContent = `แพ็กเกจ ${q.plan_display}`;
      drawOrgSeats();
      renderOrgMembers();
    }
  } catch (e) {
    $('orgMemberList').innerHTML = `<p class="ui-empty">เปิดรายชื่อไม่ได้: ${escHtml(e.message)}</p>`;
  }
}

const memberRole = m => m.is_owner ? 'เจ้าของ' : m.role === 'admin' ? 'ผู้ดูแล' : 'สมาชิก';
const ROLE_ICON = { เจ้าของ: 'crown', ผู้ดูแล: 'shield' };
let _orgQuota = null;
const seatsFull = () => _orgQuota && !_orgQuota.is_unlimited && _orgQuota.member_count >= _orgQuota.max_users;

// ที่นั่งในแพ็กเกจ: แถบใช้ไปกี่คน เต็มแล้วบอกทางเพิ่มที่นั่ง
function drawOrgSeats() {
  const q = _orgQuota, box = $('orgSeats');
  box.classList.toggle('hidden', !q || q.is_unlimited);
  if (!q || q.is_unlimited) return;
  const full = seatsFull();
  box.classList.toggle('full', full);
  box.innerHTML = `
    <span>ใช้ไป <b>${q.member_count}</b> จาก ${q.max_users} ที่นั่ง</span>
    <span class="om-meter" role="meter" aria-label="ที่นั่งที่ใช้" aria-valuemin="0" aria-valuemax="${q.max_users}" aria-valuenow="${q.member_count}"><i style="width:${Math.min(100, q.member_count / q.max_users * 100)}%"></i></span>
    ${full ? '<button type="button" class="ui-link" onclick="showView(\'plan\')">เพิ่มที่นั่ง</button>' : ''}`;
}

const joinedOn = ts => ts ? serverDate(ts).toLocaleDateString('th-TH', { day: 'numeric', month: 'short', year: '2-digit' }) : '';

function renderOrgMembers() {
  const q = $('orgMemberSearch').value.trim().toLowerCase(), dept = $('orgFilterDept').value, role = $('orgFilterRole').value;
  const list = _orgMembersCache.filter(m =>
    [m.username, m.display_name, m.email, m.position].join(' ').toLowerCase().includes(q)
    && (!dept || (m.department || '').trim() === dept)
    && (!role || role === (m.is_owner ? 'owner' : m.role === 'admin' ? 'admin' : 'member')));
  $('orgMemberCount').textContent = _orgMembersCache.length ? ` ${_orgMembersCache.length} คน` : '';
  // แถวละคน: ชื่อกับอีเมล ตำแหน่งกับแผนก วันที่เข้าร่วม บทบาท และเมนู (จอเล็กเหลือชื่อ บทบาท และเมนู)
  $('orgMemberList').innerHTML = list.map(m => {
    const me = m.username === state.username, name = m.display_name || m.username;
    const online = me || (state.onlineUsers || []).includes(m.username);
    const role = m.is_active === false ? 'ระงับอยู่' : memberRole(m);
    const job = [m.position, deptOf(m)].filter(Boolean);
    return `
      <div class="ui-row om-row">
        <button type="button" class="om-who" onclick="openOrgMemberEditModal('${_jsq(m.username)}')">
          ${personAvatar(m, online ? 'online' : '')}
          <span><b>${escHtml(name)}${me ? '<em>คุณ</em>' : ''}</b><small>${escHtml(m.email || `@${m.username}`)}</small></span>
        </button>
        <span class="om-job">${job.length ? `<b>${escHtml(job[0])}</b>${job[1] ? `<small>${escHtml(job[1])}</small>` : ''}` : '<small>ยังไม่ระบุ</small>'}</span>
        <small class="om-date">${joinedOn(m.joined_at)}</small>
        <span class="om-role ${m.is_active === false ? 'bad' : m.is_owner ? 'own' : m.role === 'admin' ? 'adm' : ''}">${ROLE_ICON[role] ? `<i data-lucide="${ROLE_ICON[role]}"></i>` : ''}${role}</span>
        <button type="button" class="ui-icon" onclick="openOrgMemberMenu(this, '${_jsq(m.username)}')" title="จัดการ" aria-label="จัดการ ${escHtml(name)}"><i data-lucide="ellipsis-vertical"></i></button>
      </div>`;
  }).join('') || '<p class="ui-empty">ไม่พบสมาชิก</p>';
  // มีแค่คนเดียว: ชวนเชิญทีม หรือบอกว่าต้องเพิ่มที่นั่งก่อน
  if (_orgMembersCache.length === 1 && list.length === 1) $('orgMemberList').insertAdjacentHTML('beforeend', `
    <div class="om-alone">
      <span class="om-ghosts" aria-hidden="true"><i></i><i></i><i></i></span>
      <span><b>ยังมีแค่คุณคนเดียว</b><small>${seatsFull()
        ? `แพ็กเกจ ${escHtml(_orgQuota.plan_display)} มี ${_orgQuota.max_users} ที่นั่ง เพิ่มที่นั่งก่อนแล้วเชิญทีมได้เลย`
        : 'กดเชิญสมาชิกด้านบน ส่งคำเชิญได้ทั้งอีเมล ลิงก์ และ QR'}</small></span>
    </div>`);
  initIcons();
}

const findMember = username => _orgMembersCache.find(m => m.username === username);

function openOrgMemberMenu(btn, username) {
  const m = findMember(username), me = username === state.username;
  const iOwn = findMember(state.username)?.is_owner;
  openMenu(btn, [
    ['pencil', 'แก้ไข', () => openOrgMemberEditModal(username)],
    ['key-round', 'ตั้งรหัสผ่านใหม่', () => openMemberPassword(username)],
    ...(iOwn && !me && m.role === 'admin' ? [['crown', 'โอนความเป็นเจ้าของ', () => transferOrgOwnership(m)]] : []),
    ...(!me && !m.is_owner ? [['log-out', 'พนักงานลาออก', () => openOffboard(m)], ['trash-2', 'ลบบัญชี', () => removeOrgMember(m)]] : []),
  ]);
}

const MEMBER_PERMISSIONS = [
  ['can_view_kb', 'ดูคลังความรู้และวิกิ'], ['can_edit_kb', 'เพิ่มและแก้ไฟล์ในคลังความรู้/วิกิ'], ['can_delete_kb', 'ลบไฟล์ในคลังความรู้/วิกิ'],
  ['can_view_financial', 'การเงิน บัญชี และ Drive เอกสารการเงิน'], ['can_manage_sales', 'ใบเสนอราคาและลูกค้า (CRM)'], ['can_manage_leave', 'อนุมัติการลา'], ['can_view_leave_calendar', 'ดูปฏิทินวันลาของทีม'], ['can_manage_attendance', 'ดูและจัดการเวลาเข้างาน'], ['can_issue_salary_cert', 'ออกหนังสือรับรองเงินเดือน'], ['can_broadcast_line', 'ส่งประกาศทาง LINE'], ['can_manage_peak', 'เชื่อมต่อบัญชี PEAK'],
];

const PERM_GROUPS = [
  {
    title: 'งานบุคคล (HR)',
    items: [
      ['can_manage_leave', 'อนุมัติการลา'],
      ['can_view_leave_calendar', 'ดูปฏิทินวันลาทั้งองค์กร'],
      ['can_manage_attendance', 'ดูและจัดการเวลาเข้างานทีม'],
      ['can_issue_salary_cert', 'ออกหนังสือรับรองเงินเดือน'],
    ],
  },
  {
    title: 'การเงินและงานขาย',
    items: [
      ['can_view_financial', 'การเงิน บัญชี และ Drive เอกสารการเงิน'],
      ['can_manage_sales', 'ใบเสนอราคาและลูกค้า (CRM)'],
      ['can_manage_peak', 'เชื่อมต่อบัญชี PEAK'],
    ],
  },
  {
    title: 'การสื่อสาร',
    items: [
      ['can_broadcast_line', 'ส่งประกาศทาง LINE'],
    ],
  },
];

const KB_LEVELS = [
  ['none', 'ไม่มีสิทธิ์เข้าหน้าคลัง/วิกิ (ยังถาม AI เอกสารสาธารณะได้)'],
  ['view', 'ดูอย่างเดียว (คลังความรู้ + วิกิ + วิเคราะห์ข้อมูล)'],
  ['edit', 'ดู + อัปโหลดและแก้ไขเอกสาร/วิกิ'],
  ['manage', 'จัดการทั้งหมด (รวมลบเอกสาร/วิกิ)'],
];

function _kbLevelFromObj(obj) {
  if (!obj) return 'none';
  if (obj.is_owner || obj.can_delete_kb) return 'manage';
  if (obj.can_edit_kb) return 'edit';
  if (obj.can_view_kb) return 'view';
  return 'none';
}

function _kbPermsFromLevel(level) {
  return {
    can_view_kb: level === 'view' || level === 'edit' || level === 'manage',
    can_edit_kb: level === 'edit' || level === 'manage',
    can_delete_kb: level === 'manage',
  };
}

// คนที่เป็นหัวหน้าของ username ได้ (ไม่ใช่ตัวเองและไม่ใช่ลูกทีมของตัวเอง)
function possibleManagers(username) {
  const boss = Object.fromEntries(_orgMembersCache.map(m => [m.username.toLowerCase(), (m.manager_username || '').trim().toLowerCase()]));
  return _orgMembersCache.filter(m => {
    const seen = new Set();
    for (let u = m.username.toLowerCase(); u && !seen.has(u); u = boss[u]) {
      if (u === username.toLowerCase()) return false;
      seen.add(u);
    }
    return true;
  });
}

const peopleOptions = (first, people, selected = '') => `<option value="">${first}</option>${people.map(m =>
  `<option value="${escHtml(m.username)}"${m.username.toLowerCase() === selected.toLowerCase() ? ' selected' : ''}>${escHtml(m.display_name || m.username)}</option>`).join('')}`;

async function openOrgMemberEditModal(username) {
  await ensureOrgMembers();
  const m = findMember(username);
  if (!m) return toast('ไม่พบข้อมูลสมาชิก', 'error');
  if (!_orgDepartmentsCache.length) _orgDepartmentsCache = (await apiFetch('/api/org/departments').catch(() => ({}))).departments || [];
  const depts = [...new Set([..._orgDepartmentsCache.map(d => d.department_name), ...distinct(_orgMembersCache, 'department')])];
  const url = `/api/org/members/${encodeURIComponent(username)}`;
  const kbLevel = _kbLevelFromObj(m);
  const groupedPermsHtml = `
    <label>คลังความรู้และวิกิองค์กร
      <select name="kb_level" class="ui-input"${m.is_owner ? ' disabled' : ''}>
        ${KB_LEVELS.map(([val, lbl]) => `<option value="${val}"${kbLevel === val ? ' selected' : ''}>${lbl}</option>`).join('')}
      </select>
    </label>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin-top:8px">
      ${PERM_GROUPS.map(g => `
        <div style="padding:10px 12px;border:1px solid var(--line,rgba(255,255,255,.08));border-radius:10px">
          <b style="display:block;margin-bottom:6px;font-size:.875rem">${g.title}</b>
          ${g.items.map(([k, label]) => `<label class="ui-check"><input type="checkbox" name="${k}"${(m.is_owner || m[k]) ? ' checked' : ''}${m.is_owner ? ' disabled' : ''}>${label}</label>`).join('')}
        </div>`).join('')}
    </div>
    <details style="margin-top:8px">
      <summary style="cursor:pointer;font-size:.875rem;color:var(--muted,#94a3b8)">สิทธิ์พื้นฐาน (เปิดอยู่เป็นค่าเริ่มต้น)</summary>
      <div style="padding-top:6px;display:flex;flex-wrap:wrap;gap:6px 16px">
        <label class="ui-check"><input type="checkbox" name="can_use_ai"${(m.is_owner || m.can_use_ai !== false) ? ' checked' : ''}${m.is_owner ? ' disabled' : ''}>คุยกับ AI และช่วยตอบลูกค้า</label>
        <label class="ui-check"><input type="checkbox" name="can_claim_expense"${(m.is_owner || m.can_claim_expense !== false) ? ' checked' : ''}${m.is_owner ? ' disabled' : ''}>ขอเบิกเงินและออกใบแทนใบเสร็จ</label>
      </div>
    </details>`;
  const form = openFormModal(m.display_name || username, `
    <div class="ui-form two">
      <label>ชื่อที่แสดง<input name="display_name" class="ui-input" value="${escHtml(m.display_name || '')}"></label>
      <label>ตำแหน่ง<input name="position" class="ui-input" value="${escHtml(m.position || '')}"></label>
      <label>แผนก<input name="department" class="ui-input" list="orgDepts" value="${escHtml(m.department || '')}"><datalist id="orgDepts">${depts.map(d => `<option>${escHtml(d)}</option>`).join('')}</datalist></label>
      <label>หัวหน้า<select name="manager" class="ui-input">${peopleOptions('ไม่มี', possibleManagers(username), m.manager_username || '')}</select></label>
      <label>บทบาท<select name="role" class="ui-input"${m.is_owner ? ' disabled' : ''}><option value="member">สมาชิก</option><option value="admin"${m.role === 'admin' ? ' selected' : ''}>ผู้ดูแลองค์กร</option></select></label>
      <label>หมายเหตุ<input name="notes" class="ui-input" value="${escHtml(m.notes || '')}"></label>
    </div>
    <div>
      <b>สิทธิ์การใช้งาน</b>
      ${m.is_owner ? '<small style="display:block;color:var(--muted,#94a3b8);margin-bottom:6px">เจ้าขององค์กรมีสิทธิ์ครบทุกฟังก์ชันโดยอัตโนมัติ</small>' : '<small style="display:block;color:var(--muted,#94a3b8);margin-bottom:6px">ระบบบังคับสิทธิ์จริงตามที่ตั้งไว้ และมีผลทันทีโดยไม่ต้องรีเฟรชหน้าเว็บ</small>'}
      ${groupedPermsHtml}
    </div>
    ${(state.isAdmin || state.isOrgAdmin) ? `<div><b>บัญชี</b><label class="ui-check"><input type="checkbox" name="is_active"${m.is_active === false ? '' : ' checked'}>เข้าสู่ระบบได้</label></div>` : ''}`,
  async f => {
    const v = f.elements;
    if (!m.is_owner && v.role.value !== m.role) await apiSend(`${url}/role`, 'POST', { role: v.role.value });
    const kbPerms = m.is_owner ? _kbPermsFromLevel('manage') : _kbPermsFromLevel(v.kb_level?.value || 'none');
    const nonKbPerms = Object.fromEntries(
      PERM_GROUPS.flatMap(g => g.items).map(([k]) => [k, m.is_owner ? true : !!(v[k]?.checked)])
    );
    await apiSend(`${url}/permissions`, 'PUT', {
      ...Object.fromEntries(['display_name', 'position', 'department', 'notes'].map(k => [k, v[k].value.trim()])),
      ...kbPerms,
      ...nonKbPerms,
      can_use_ai: m.is_owner ? true : !!(v.can_use_ai?.checked),
      can_claim_expense: m.is_owner ? true : !!(v.can_claim_expense?.checked),
      ...(v.is_active && { is_active: v.is_active.checked }),
    });
    if (v.manager.value !== (m.manager_username || '')) await apiSend(`${url}/manager`, 'POST', { manager_username: v.manager.value });
    toast('บันทึกแล้ว', 'success');
    await loadOrgMembers();
    if ($('orgSecMembers') && typeof loadOrgSecurity === 'function') loadOrgSecurity();
  }, { wide: true });

  if (form && !m.is_owner) {
    const v = form.elements;
    // เมื่อเปลี่ยนบทบาทเป็น ผู้ดูแลองค์กร → เลือกสิทธิ์พื้นฐาน Admin ให้ครบอัตโนมัติ (สามารถเอาบางช่องออกก่อนบันทึกได้)
    v.role?.addEventListener('change', () => {
      if (v.role.value === 'admin') {
        if (v.kb_level) v.kb_level.value = 'manage';
        PERM_GROUPS.flatMap(g => g.items).forEach(([k]) => { if (v[k]) v[k].checked = true; });
        toast('เลือกสิทธิ์พื้นฐานของผู้ดูแลองค์กรให้แล้ว สามารถเอาติ๊กบางช่องออกได้', 'info');
      }
    });
  }
}

function openMemberPassword(username) {
  openFormModal('ตั้งรหัสผ่านใหม่', `
    <p>แจ้งรหัสนี้ให้ ${escHtml(findMember(username)?.display_name || username)} แล้วให้เปลี่ยนเองภายหลัง</p>
    <label>รหัสผ่านใหม่<input name="password" class="ui-input" required autocomplete="new-password"></label>`,
  async f => {
    await apiSend(`/api/org/members/${encodeURIComponent(username)}/reset-password`, 'POST', { password: f.elements.password.value });
    toast('ตั้งรหัสผ่านใหม่แล้ว', 'success');
  });
}

async function transferOrgOwnership(m) {
  if (!await showConfirm('โอนความเป็นเจ้าของ', `${m.display_name || m.username} จะเป็นเจ้าขององค์กรแทนคุณ ส่วนคุณจะเป็นผู้ดูแล`, { type: 'danger', confirmText: 'โอน' })) return;
  if (await doAction('/api/org/transfer-ownership', 'POST', { new_owner: m.username }, 'โอนความเป็นเจ้าของแล้ว')) loadOrgMembers();
}

function openOffboard(m) {
  openFormModal('พนักงานลาออก', `
    <p>ระบบจะระงับบัญชีของ ${escHtml(m.display_name || m.username)} ออกจากระบบทุกเครื่อง และเลิกเชื่อม LINE</p>
    <label>โอนลูกทีมให้<select name="to" class="ui-input">${peopleOptions('ไม่โอน', _orgMembersCache.filter(x => x !== m && x.is_active !== false))}</select></label>
    <label class="ui-check"><input type="checkbox" name="remove">นำออกจากองค์กรด้วย</label>`,
  async f => {
    await apiSend(`/api/org/members/${encodeURIComponent(m.username)}/offboard`, 'POST', { reassign_to: f.elements.to.value, remove_from_org: f.elements.remove.checked });
    toast('ดำเนินการลาออกแล้ว', 'success');
    loadOrgMembers();
  }, { ok: 'ดำเนินการ' });
}

async function removeOrgMember(m) {
  if (!await showConfirm('ลบบัญชี', `ลบ ${m.display_name || m.username} และข้อมูลของบัญชีนี้ กู้คืนไม่ได้`, { type: 'danger', confirmText: 'ลบบัญชี' })) return;
  if (await doAction(`/api/org/members/${encodeURIComponent(m.username)}`, 'DELETE', null, 'ลบบัญชีแล้ว')) loadOrgMembers();
}

function openOrgMembersMenu(btn) {
  openMenu(btn, [
    ['download', 'ดาวน์โหลดรายชื่อ CSV', () => { location.href = '/api/org/members/export-csv'; }],
    ['upload', 'นำเข้าสมาชิกจาก CSV', openMemberImport],
    ['link', 'ลิงก์เชิญที่สร้างไว้', openInviteLinks],
  ]);
}

/* ── เชิญสมาชิก ───────────────────────────────────────────── */

const INVITE_OK = { invEmail: 'ส่งคำเชิญ', invLink: 'สร้างลิงก์', invNew: 'สร้างบัญชี', invOld: 'เพิ่ม' };

function showInviteMemberModal() {
  const iOwn = !!(state.isSuperAdmin || state.isOrgOwner || findMember(state.username)?.is_owner);
  const myPermMap = {
    can_view_kb: state.canViewKB,
    can_edit_kb: state.canEditKB,
    can_delete_kb: state.canDeleteKB,
    can_view_financial: state.canViewFinancial,
    can_manage_sales: state.canManageSales,
    can_manage_leave: state.canManageLeave,
    can_view_leave_calendar: state.canViewLeaveCalendar,
    can_manage_attendance: state.canManageAttendance,
    can_issue_salary_cert: state.canIssueSalaryCert,
    can_broadcast_line: state.canBroadcastLine,
    can_manage_peak: state.canManagePeak,
  };
  const canGrant = k => iOwn || !!myPermMap[k];

  const form = openFormModal('เชิญสมาชิก', `
    <div id="invEmail" class="ui-form">
      <label>อีเมล<textarea name="emails" class="ui-input" placeholder="a@company.com"></textarea><small>หลายคนให้ขึ้นบรรทัดใหม่ คนที่ได้รับเชิญเข้าสู่ระบบด้วย Google ได้ทันทีพร้อมสิทธิ์ที่ตั้งไว้ด้านล่าง</small></label>
    </div>
    <div id="invLink" class="ui-form hidden">
      <div class="ui-form two">
        <label>ลิงก์ใช้ได้<select name="days" class="ui-input"><option value="1">1 วัน</option><option value="7" selected>7 วัน</option><option value="30">30 วัน</option></select></label>
        <label>จำกัดจำนวนคนที่ใช้ลิงก์นี้ได้
          <select name="max_uses_preset" class="ui-input">
            <option value="0" selected>ไม่จำกัดจำนวนคน</option>
            <option value="1">1 คน (ใช้ครั้งเดียว)</option>
            <option value="5">สูงสุด 5 คน</option>
            <option value="10">สูงสุด 10 คน</option>
            <option value="25">สูงสุด 25 คน</option>
            <option value="custom">กำหนดจำนวนเอง...</option>
          </select>
        </label>
        <label id="invMaxUsesCustomWrap" class="hidden">จำนวนคนสูงสุด (1–500)<input type="number" name="max_uses_custom" class="ui-input" min="1" max="500" value="5"></label>
        <label>แผนก<input name="department" class="ui-input" placeholder="เช่น ขาย, บัญชี, บุคคล"></label>
      </div>
      <div id="invLinkResult"></div>
    </div>
    <div id="invNew" class="ui-form hidden">
      <label>ชื่อผู้ใช้<input name="new_username" class="ui-input" autocomplete="off" autocapitalize="none"></label>
      <label>รหัสผ่าน<input name="password" class="ui-input" autocomplete="new-password"></label>
      <label>ชื่อที่แสดง<input name="display_name" class="ui-input"></label>
    </div>
    <div id="invOld" class="ui-form hidden"><label>ชื่อผู้ใช้<input name="username" class="ui-input" autocomplete="off" autocapitalize="none"></label></div>
    <label>บทบาท<select name="role" class="ui-input"><option value="member">สมาชิก</option>${iOwn ? '<option value="admin">ผู้ดูแลองค์กร</option>' : ''}</select></label>
    <div>
      <b>สิทธิ์ที่จะได้รับทันทีเมื่อเข้าร่วม</b>
      <small style="display:block;color:var(--muted,#94a3b8);margin-bottom:6px">ตั้งค่าสิทธิ์รอไว้ได้เลย (เลือก "ผู้ดูแลองค์กร" จะเลือกสิทธิ์พื้นฐานครบให้ และสามารถเอาบางช่องออกได้)</small>
      <label style="margin-bottom:8px;display:block">คลังความรู้และวิกิองค์กร
        <select name="perm_kb_level" class="ui-input">
          <option value="none">ไม่มีสิทธิ์เข้าหน้าคลัง/วิกิ</option>
          ${canGrant('can_view_kb') ? '<option value="view">ดูอย่างเดียว (คลัง + วิกิ + วิเคราะห์ข้อมูล)</option>' : ''}
          ${canGrant('can_edit_kb') ? '<option value="edit">ดู + อัปโหลดและแก้ไขเอกสาร/วิกิ</option>' : ''}
          ${canGrant('can_delete_kb') ? '<option value="manage">จัดการทั้งหมด (รวมลบเอกสาร/วิกิ)</option>' : ''}
        </select>
      </label>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:8px 12px">
        ${PERM_GROUPS.map(g => `
          <div>
            <small style="display:block;font-weight:600;margin-bottom:4px;color:var(--muted,#94a3b8)">${g.title}</small>
            ${g.items.map(([k, label]) => `<label class="ui-check"${canGrant(k) ? '' : ' style="opacity:.45" title="คุณไม่มีสิทธิ์นี้จึงไม่สามารถแจกให้ผู้อื่นได้"'}><input type="checkbox" name="perm_${k}"${canGrant(k) ? '' : ' disabled'}>${label}</label>`).join('')}
          </div>`).join('')}
      </div>
    </div>`,
  async f => {
    const el = f.elements;
    const v = Object.fromEntries(new FormData(f)), pane = f.querySelector('.ui-tabs .active').dataset.pane;
    const need = (value, message) => { if (!value.trim()) throw new Error(message); return value.trim(); };
    const permissions = {
      ..._kbPermsFromLevel(el.perm_kb_level?.value || 'none'),
      ...Object.fromEntries(PERM_GROUPS.flatMap(g => g.items).map(([k]) => [k, !!(el[`perm_${k}`]?.checked)])),
    };
    const role = el.role.value;

    if (pane === 'invLink') {
      const preset = el.max_uses_preset.value;
      const max_uses = preset === 'custom' ? Math.max(1, Math.min(500, parseInt(el.max_uses_custom.value, 10) || 1)) : parseInt(preset, 10) || 0;
      const { invite_url, max_uses: savedMax, expires_days } = await apiSend('/api/org/invite-token', 'POST', {
        role, department: v.department.trim(), expires_days: +v.days, max_uses, permissions,
      });
      const limitLabel = savedMax > 0 ? `ใช้ได้สูงสุด ${savedMax} คน` : 'ไม่จำกัดจำนวนคน';
      const permNames = MEMBER_PERMISSIONS.filter(([k]) => permissions[k]).map(([, l]) => l);
      // สร้าง QR ในเครื่อง เพราะลิงก์มีโทเคนเชิญ
      $('invLinkResult').innerHTML = `
        <div class="qr"></div>
        <p class="ui-muted" style="margin:6px 0">${escHtml(limitLabel)} · หมดอายุใน ${expires_days} วัน${permNames.length ? `<br>สิทธิ์: ${escHtml(permNames.join(', '))}` : ''}</p>
        <label>ลิงก์<input class="ui-input" readonly value="${escHtml(invite_url)}" onclick="this.select()"></label>`;
      const qrEl = $('invLinkResult').querySelector('.qr');
      if (qrEl && typeof QRCode !== 'undefined') {
        new QRCode(qrEl, { text: invite_url, width: 200, height: 200 });
      }
      $('invLinkResult').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      navigator.clipboard.writeText(invite_url).then(() => toast('คัดลอกลิงก์แล้ว', 'success'), () => {});
      return false;
    }
    if (pane === 'invEmail') {
      const emails = need(v.emails, 'กรอกอีเมลก่อน').split(/[\s,;]+/).filter(Boolean);
      const failed = [];
      for (const email of emails) {
        try { await apiSend('/api/org/invite-email', 'POST', { email, role, permissions }); } catch (e) { failed.push(`${email}: ${e.message}`); }
      }
      if (failed.length < emails.length) toast(`ส่งคำเชิญแล้ว ${emails.length - failed.length} คน`, 'success');
      if (failed.length) throw new Error(failed.join(', '));
    } else if (pane === 'invNew') {
      await apiSend('/api/org/members', 'POST', {
        username: need(v.new_username, 'กรอกชื่อผู้ใช้ก่อน'),
        password: need(v.password, 'กรอกรหัสผ่านก่อน'),
        display_name: v.display_name.trim(),
        role,
        permissions,
      });
      toast('สร้างบัญชีแล้ว', 'success');
    } else {
      await apiSend('/api/org/invite', 'POST', { username: need(v.username, 'กรอกชื่อผู้ใช้ก่อน'), role, permissions });
      toast('เพิ่มเข้าองค์กรแล้ว', 'success');
    }
    loadOrgMembers();
  }, { ok: INVITE_OK.invEmail, wide: true });

  // วางแถบเลือกช่องทางเชิญไว้นอก .body (ใต้หัวหน้าต่างตรงๆ) เพื่อไม่ให้ถูกเลื่อนหายหรือยุบตัวใน grid
  const bodyEl = form.querySelector('.body');
  const tabsEl = document.createElement('div');
  tabsEl.className = 'ui-tabs';
  tabsEl.style.cssText = 'flex:none;flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;padding:0 24px 12px;border-bottom:1px solid var(--line,rgba(255,255,255,.08))';
  tabsEl.innerHTML = `
    <button type="button" class="active" data-pane="invEmail">อีเมล</button>
    <button type="button" data-pane="invLink">ลิงก์และ QR</button>
    <button type="button" data-pane="invNew">สร้างบัญชีให้</button>
    <button type="button" data-pane="invOld">มีบัญชีแล้ว</button>`;
  form.insertBefore(tabsEl, bodyEl);
  if (bodyEl) {
    bodyEl.style.paddingTop = '16px';
    bodyEl.scrollTop = 0;
  }
  tabsEl.onclick = e => {
    const btn = e.target.closest('[data-pane]');
    if (!btn) return;
    form.querySelector('footer .main').textContent = INVITE_OK[btn.dataset.pane];
    if (bodyEl) bodyEl.scrollTop = 0;
  };
  const el = form.elements;
  el.max_uses_preset?.addEventListener('change', () => {
    $('invMaxUsesCustomWrap')?.classList.toggle('hidden', el.max_uses_preset.value !== 'custom');
  });
  // Auto-preset สิทธิ์พื้นฐานเมื่อสลับบทบาท
  el.role?.addEventListener('change', () => {
    const isAdm = el.role.value === 'admin';
    if (el.perm_kb_level) {
      const opts = [...el.perm_kb_level.options].map(o => o.value);
      el.perm_kb_level.value = isAdm ? (opts.includes('manage') ? 'manage' : opts[opts.length - 1]) : 'none';
    }
    PERM_GROUPS.flatMap(g => g.items).forEach(([k]) => {
      const box = el[`perm_${k}`];
      if (box && !box.disabled) box.checked = isAdm;
    });
  });
}

async function openInviteLinks() {
  try {
    const { invites = [] } = await apiSend('/api/org/invites', 'GET');
    const status = { active: ['ok', 'ใช้ได้'], expired: ['', 'หมดอายุ'], used_up: ['', 'ใช้ครบแล้ว'] };
    const permShort = Object.fromEntries(MEMBER_PERMISSIONS);
    const fmtPerms = p => {
      if (!p || typeof p !== 'object') return '';
      const names = Object.entries(p).filter(([, v]) => v).map(([k]) => permShort[k] || k);
      return names.length ? `สิทธิ์: ${names.join(', ')}` : '';
    };
    const modal = openInfoModal('ลิงก์เชิญ', invites.map(i => `
      <div class="ui-row">
        <span class="grow"><b>${escHtml(i.token_short)}</b><small>${[
          i.role === 'admin' ? 'ผู้ดูแล' : 'สมาชิก',
          i.department && escHtml(i.department),
          i.max_uses > 0 ? `ใช้แล้ว ${i.used_count} / ${i.max_uses} คน` : `ใช้แล้ว ${i.used_count} คน (ไม่จำกัด)`,
          i.expires_at && `ถึง ${escHtml(i.expires_at)}`,
          fmtPerms(i.permissions) && escHtml(fmtPerms(i.permissions)),
        ].filter(Boolean).join(' · ')}</small></span>
        <span class="ui-tag ${status[i.status][0]}">${status[i.status][1]}</span>
        <button type="button" class="ui-btn danger" data-token="${escHtml(i.token)}">ยกเลิก</button>
      </div>`).join('') || '<p class="ui-empty">ยังไม่มีลิงก์เชิญ</p>');
    modal.addEventListener('click', async e => {
      const token = e.target.dataset.token;
      if (token && await doAction(`/api/org/invites/${encodeURIComponent(token)}`, 'DELETE', null, 'ยกเลิกลิงก์แล้ว')) e.target.closest('.ui-row').remove();
    });
  } catch (e) { toast(e.message, 'error'); }
}

const IMPORT_SAMPLE = [['username', 'email', 'display_name', 'department', 'role'], ['somchai', 'somchai@example.com', 'สมชาย ใจดี', 'ขาย', 'member']];
function openMemberImport() {
  openFormModal('นำเข้าสมาชิกจาก CSV', `
    <p>ครั้งละไม่เกิน 200 คน ระบบตั้งรหัสผ่านชั่วคราวให้</p>
    <div><button type="button" class="ui-link" onclick="downloadCsv('members.csv', IMPORT_SAMPLE)">ดาวน์โหลดไฟล์ตัวอย่าง</button></div>
    <label>ไฟล์ CSV<input type="file" name="file" class="ui-input file" accept=".csv,text/csv" required></label>`,
  async f => {
    const res = await apiSend('/api/org/members/import', 'POST', { csv: await f.elements.file.files[0].text() });
    loadOrgMembers();
    const modal = openInfoModal(`สร้างแล้ว ${res.created} คน ข้าม ${res.skipped} คน`, `
      <p>รหัสผ่านชั่วคราวจะไม่แสดงอีก ดาวน์โหลดเก็บไว้ก่อนปิด</p>
      <div class="ui-scroll"><table class="ui-table"><tr><th>ชื่อผู้ใช้</th><th>ผล</th><th>รหัสผ่าน</th></tr>${res.report.map(r => `<tr><td>${escHtml(r.username)}</td><td>${escHtml(r.status)}</td><td>${escHtml(r.temp_password || '')}</td></tr>`).join('')}</table></div>
      <button type="button" class="ui-btn">ดาวน์โหลด</button>`);
    modal.querySelector('.body .ui-btn').onclick = () => downloadCsv('import_report.csv', [['username', 'email', 'status', 'temp_password'], ...res.report.map(r => [r.username, r.email, r.status, r.temp_password])]);
  }, { ok: 'นำเข้า' });
}

/* ── แผนกและผังองค์กร ─────────────────────────────────────── */

// แผนก: ช่องสีของแผนกพร้อมอักษรแรก หัวหน้า และรูปคนในแผนก
async function loadOrgDepartments() {
  await ensureOrgMembers();
  return fillBox($('orgDepartmentsGrid'), '/api/org/departments', data => {
    _orgDepartmentsCache = data.departments || [];
    return _orgDepartmentsCache.map(d => {
      const people = _orgMembersCache.filter(m => (m.department || '').trim().toLowerCase() === (d.department_name || '').trim().toLowerCase());
      const head = d.head_display_name || (d.head_username && orgName(d.head_username));
      return `
      <button type="button" class="ui-row om-dept" style="--c:${safeColor(d.color)}" onclick="openDeptModal(${Number(d.id)})">
        <span class="om-tile" aria-hidden="true">${escHtml((d.department_name || '?')[0])}</span>
        <span class="grow"><b>${escHtml(d.department_name)}</b><small>${escHtml([head ? `หัวหน้า ${head}` : 'ยังไม่มีหัวหน้า', d.description].filter(Boolean).join(' · '))}</small></span>
        ${avatarStack(people, 3)}
        <small class="om-n">${d.member_count || 0} คน</small>
      </button>`;
    }).join('') + (_orgDepartmentsCache.length <= 1 ? `
      <div class="om-alone om-hint"><span class="om-ic"><i data-lucide="lightbulb"></i></span><span><b>แยกแผนกให้ทีม</b><small>เช่น ฝ่ายขาย บัญชี ไอที แล้วกรองรายชื่อ ตั้งหัวหน้า และกำหนดว่าแผนกไหนถาม AI จากเอกสารหมวดไหนได้</small></span></div>` : '');
  });
}

function openDeptModal(id) {
  const d = _orgDepartmentsCache.find(x => x.id === id) || {};
  const after = message => { toast(message, 'success'); loadOrgDepartments(); loadOrgMembers(); };
  openFormModal(id ? 'แก้ไขแผนก' : 'เพิ่มแผนก', `
    <label>ชื่อแผนก<input name="name" class="ui-input" required value="${escHtml(d.department_name || '')}"></label>
    <label>หัวหน้าแผนก<select name="head_username" class="ui-input">${peopleOptions('ไม่มี', _orgMembersCache, d.head_username || '')}</select></label>
    <label>รายละเอียด<input name="description" class="ui-input" value="${escHtml(d.description || '')}"></label>
    <label>สี<input type="color" name="color" class="ui-input color" value="${escHtml(d.color || '#2563eb')}"></label>`,
  async f => {
    const v = Object.fromEntries(new FormData(f));
    await apiSend(`/api/org/departments${id ? `/${id}` : ''}`, id ? 'PUT' : 'POST', { ...v, department_name: v.name });
    after('บันทึกแล้ว');
  }, {
    remove: id && (async () => {
      if (!await showConfirm('ลบแผนก', `ลบแผนก ${d.department_name}`, { type: 'danger', confirmText: 'ลบ' })) return false;
      await apiSend(`/api/org/departments/${id}`, 'DELETE');
      after('ลบแผนกแล้ว');
    }),
  });
}

function renderOrgTree() {
  const byName = Object.fromEntries(_orgMembersCache.map(m => [m.username.toLowerCase(), m]));
  const kids = {}, roots = [];
  _orgMembersCache.forEach(m => {
    const boss = (m.manager_username || '').trim().toLowerCase();
    if (byName[boss] && byName[boss] !== m) (kids[boss] ||= []).push(m); else roots.push(m);
  });
  const node = m => {
    const team = kids[m.username.toLowerCase()];
    return `
      <li>
        <button type="button" class="ui-row" data-find="${escHtml([m.display_name, m.username, m.position, m.department].join(' ').toLowerCase())}" onclick="openOrgMemberEditModal('${_jsq(m.username)}')">
          ${personAvatar(m)}<span class="grow"><b>${escHtml(m.display_name || m.username)}</b><small>${escHtml([m.position, deptOf(m)].filter(Boolean).join(' · ') || memberRole(m))}</small></span>
          ${team ? `<span class="om-team"><i data-lucide="users"></i>${team.length}</span>` : ''}
        </button>
        ${team ? `<ul>${team.map(node).join('')}</ul>` : ''}
      </li>`;
  };
  $('orgTree').innerHTML = `<ul class="tree">${roots.map(node).join('')}</ul>`
    + (Object.keys(kids).length ? '' : `<div class="om-alone om-hint"><span class="om-ic"><i data-lucide="network"></i></span><span><b>ผังจะเรียงตามสายงาน</b><small>ตั้งหัวหน้าให้แต่ละคนในหน้าสมาชิก แล้วผังจะต่อกันเป็นทีมให้เอง</small></span></div>`);
  initIcons();
}
async function openOrgTree() {
  if (!_orgDepartmentsCache.length) await loadOrgDepartments();
  if (!_orgMembersLoaded) await loadOrgMembers(); else renderOrgTree();
}
function searchOrgTreeNode(text) {
  const q = text.trim().toLowerCase(), all = [...document.querySelectorAll('#orgTree [data-find]')];
  all.forEach(el => el.classList.toggle('found', !!q && el.dataset.find.includes(q)));
  all.find(el => el.classList.contains('found'))?.scrollIntoView({ block: 'center' });
}

/* ── การลา ────────────────────────────────────────────────── */

let _adminLeavesList = [];
const _selectedLeaveIds = new Set();

async function refreshAdminLeaves() {
  await ensureOrgMembers();
  try {
    _adminLeavesList = (await apiSend('/api/admin/leave/all', 'GET')).leaves || [];
    _adminLeavesList.forEach(l => { l.dept = l.department || l.dept_name || ''; l.typeName = leaveTypeName(l.type); });
    _selectedLeaveIds.clear();
    keepSelect('adminLeaveDeptFilter', 'ทุกแผนก', distinct(_adminLeavesList, 'dept'));
    keepSelect('adminLeaveTypeFilter', 'ทุกประเภท', distinct(_adminLeavesList, 'typeName'));
    renderAdminLeaves();
  } catch (e) {
    $('adminLeaveList').innerHTML = `<p class="ui-empty">เปิดคำขอลาไม่ได้: ${escHtml(e.message)}</p>`;
  }
}

function renderAdminLeaves() {
  const q = $('adminLeaveSearchInput').value.trim().toLowerCase();
  const [status, type, dept] = ['Status', 'Type', 'Dept'].map(k => $(`adminLeave${k}Filter`).value);
  const myUser = String(state.user || state.username || '').toLowerCase();
  const isSelfLeave = l => String(l.username || '').toLowerCase() === myUser;
  const list = _adminLeavesList.filter(l => (!status || l.status === status) && (!type || l.typeName === type)
    && (!dept || l.dept === dept) && [l.display_name, l.username, l.reason, l.approved_by].join(' ').toLowerCase().includes(q));
  const waiting = _adminLeavesList.filter(l => l.status === 'pending' && !isSelfLeave(l)), many = waiting.length > 1;
  $('adminLeaveBatchBar').classList.toggle('hidden', !many);
  $('masterLeaveCheckbox').checked = many && waiting.every(l => _selectedLeaveIds.has(l.id));
  const day = s => new Date(`${s}T00:00`).toLocaleDateString('th-TH', { day: 'numeric', month: 'short' });
  $('adminLeaveWait').textContent = waiting.length ? `รออนุมัติ ${waiting.length}` : '';
  // ช่องติ๊กมีที่ไว้ทุกแถว แถวที่ไม่ต้องเลือกเป็นช่องว่าง ชื่อจึงตรงกันทุกแถว
  $('adminLeaveList').innerHTML = list.map(l => {
    const isSelf = isSelfLeave(l);
    return `
    <div class="ui-row wrap om-leave">
      ${many ? (l.status === 'pending' && !isSelf ? `<input type="checkbox" aria-label="เลือกคำขอนี้" onchange="toggleSelectLeave(${l.id}, this.checked)"${_selectedLeaveIds.has(l.id) ? ' checked' : ''}>` : '<span class="om-cbx"></span>') : ''}
      ${personAvatar(orgPerson(l.username).avatar_url ? orgPerson(l.username) : { display_name: l.display_name || l.username })}
      <span class="grow">
        <b>${escHtml(l.display_name || orgName(l.username))}<em class="om-type">${escHtml(l.typeName)}</em></b>
        <span>${day(l.start_date)}${l.end_date && l.end_date !== l.start_date ? ` ถึง ${day(l.end_date)}` : ''}${l.duration_days ? ` · ${l.duration_days} วัน` : ''}</span>
        ${l.reason ? `<small>${escHtml(l.reason)}</small>` : ''}
      </span>
      <button type="button" class="ui-icon" onclick="openLeaveComments(${l.id})" title="ข้อความ" aria-label="ข้อความเรื่องการลานี้"><i data-lucide="message-circle"></i></button>
      ${l.status === 'pending' ? (isSelf
        ? `<span class="ui-tag">คำขอของคุณ · รอผู้อื่นอนุมัติ</span>`
        : `<button type="button" class="ui-btn danger" onclick="adminSetLeaveStatus(${l.id}, 'rejected')">ไม่อนุมัติ</button>
        <button type="button" class="ui-btn" onclick="adminSetLeaveStatus(${l.id}, 'approved')">อนุมัติ</button>`)
    : `<span class="side"><span class="ui-tag ${l.status === 'approved' ? 'ok' : 'bad'}">${l.status === 'approved' ? 'อนุมัติแล้ว' : 'ไม่อนุมัติ'}</span>${l.approved_by ? `<small>โดย ${escHtml(orgName(l.approved_by))}</small>` : ''}</span>`}
    </div>`;
  }).join('') || (_adminLeavesList.length ? '<p class="ui-empty">ไม่พบคำขอที่ตรงกับตัวกรอง</p>'
    : '<p class="ui-empty">ยังไม่มีคำขอลา<small>พนักงานขอลาได้จากเมนูการลา คำขอจะมารอให้อนุมัติที่นี่</small></p>');
  initIcons();
}

function toggleSelectLeave(id, on) {
  _selectedLeaveIds[on ? 'add' : 'delete'](id);
  renderAdminLeaves();
}
function toggleSelectAllLeaves(on) {
  _selectedLeaveIds.clear();
  const myUser = String(state.user || state.username || '').toLowerCase();
  if (on) _adminLeavesList.forEach(l => { if (l.status === 'pending' && String(l.username || '').toLowerCase() !== myUser) _selectedLeaveIds.add(l.id); });
  renderAdminLeaves();
}

async function adminSetLeaveStatus(id, status) {
  if (status === 'rejected' && !await showConfirm('ไม่อนุมัติการลา', 'พนักงานจะได้รับแจ้งเตือน', { confirmText: 'ไม่อนุมัติ', type: 'danger' })) return;
  if (await doAction('/api/admin/leave/status', 'POST', { id, status }, 'บันทึกแล้ว')) refreshAdminLeaves();
}
async function adminBatchSetLeaveStatus(status) {
  const ids = [..._selectedLeaveIds], word = status === 'approved' ? 'อนุมัติ' : 'ไม่อนุมัติ';
  if (!ids.length) { toast('เลือกคำขอก่อน', 'warning'); return; }
  if (!await showConfirm(`${word} ${ids.length} คำขอ`, 'พนักงานที่เลือกจะได้รับแจ้งเตือน', { confirmText: word })) return;
  if (await doAction('/api/admin/leave/batch-status', 'POST', { ids, status }, 'บันทึกแล้ว')) refreshAdminLeaves();
}
function exportAdminLeavesToCsv() {
  downloadCsv(`leave_${localDateStr()}.csv`, [['ชื่อ', 'ชื่อผู้ใช้', 'แผนก', 'ประเภท', 'เริ่ม', 'ถึง', 'จำนวนวัน', 'เหตุผล', 'สถานะ', 'ผู้พิจารณา'],
    ..._adminLeavesList.map(l => [l.display_name, l.username, l.dept, l.typeName, l.start_date, l.end_date, l.duration_days, l.reason, l.status, l.approved_by])]);
}

/* ── เวลาเข้างาน ──────────────────────────────────────────── */

let _orgAttDate = '';
let _orgAttList = [];
const ATT_LABEL = { on_time: ['ok', 'ตรงเวลา'], present: ['ok', 'มาแล้ว'], late: ['warn', 'มาสาย'], outside_geofence: ['warn', 'นอกพื้นที่'], manual_admin: ['', 'ผู้ดูแลลงให้'], absent: ['', 'ยังไม่ลงเวลา'] };

async function loadOrgAttendance(date = _orgAttDate) {
  if (!$('orgAttDateInput') || !$('orgAttList')) return;
  _orgAttDate = date || localDateStr();
  $('orgAttDateInput').value = _orgAttDate;
  try {
    const data = await apiSend(`/api/admin/attendance/daily?date=${_orgAttDate}`, 'GET');
    _orgAttList = data.members || [];
    const c = data.counts || {}, s = data.summary || {};
    $('orgAttNums').innerHTML = numbers([['มาแล้ว', `${c.present ?? s.present_count ?? 0} / ${c.total ?? s.total_members ?? 0}`], ['มาสาย', c.late ?? s.late_count ?? 0], ['ยังไม่ลงเวลา', c.absent ?? s.absent_count ?? 0]]);
    keepSelect('orgAttDeptFilter', 'ทุกแผนก', distinct(_orgAttList, 'department'));
    renderOrgAttendance();
  } catch (e) {
    $('orgAttList').innerHTML = `<p class="ui-empty">เปิดเวลาเข้างานไม่ได้: ${escHtml(e.message)}</p>`;
  }
}
function setOrgAttDateOffset(days) {
  const d = new Date(`${_orgAttDate}T00:00`);
  d.setDate(d.getDate() + days);
  loadOrgAttendance(localDateStr(d));
}

const hhmm = rec => (rec?.check_time || '').slice(0, 5);
const attStatus = m => m.check_in ? m.status || 'present' : 'absent';

function renderOrgAttendance() {
  const q = $('orgAttSearchInput').value.trim().toLowerCase(), status = $('orgAttStatusFilter').value, dept = $('orgAttDeptFilter').value;
  const list = _orgAttList.filter(m => [m.full_name, m.display_name, m.username, m.position].join(' ').toLowerCase().includes(q)
    && (!dept || m.department === dept) && (!status || (status === 'in' ? !!m.check_in : attStatus(m) === status)));
  $('orgAttList').innerHTML = list.map(m => {
    const [css, label] = ATT_LABEL[attStatus(m)] || ['', attStatus(m)];
    const time = [hhmm(m.check_in) && `เข้า ${hhmm(m.check_in)}`, hhmm(m.check_out) && `ออก ${hhmm(m.check_out)}`, m.check_in?.note].filter(Boolean);
    return `
      <button type="button" class="ui-row" onclick="openOrgAttendanceModal('${_jsq(m.username)}')">
        ${personAvatar(m)}
        <span class="grow"><b>${escHtml(m.full_name || m.display_name || m.username)}</b><small>${escHtml((time.length ? time : [m.position, deptOf(m)].filter(Boolean)).join(' · '))}</small></span>
        <span class="ui-tag ${css}">${label}</span>
      </button>`;
  }).join('') || '<p class="ui-empty">ไม่พบรายการ</p>';
}

function openOrgAttendanceModal(username) {
  const m = _orgAttList.find(x => x.username === username), date = _orgAttDate;
  const options = [['manual_admin', 'ผู้ดูแลลงให้'], ['on_time', 'ตรงเวลา'], ['late', 'มาสาย']];
  openFormModal(m.full_name || m.display_name || username, `
    <p>${new Date(`${date}T00:00`).toLocaleDateString('th-TH', { dateStyle: 'full' })}</p>
    <div class="ui-form half">
      <label>เวลาเข้า<input type="time" name="in" class="ui-input" required value="${hhmm(m.check_in) || '08:30'}"></label>
      <label>เวลาออก<input type="time" name="out" class="ui-input" value="${hhmm(m.check_out)}"></label>
    </div>
    <label>สถานะ<select name="status" class="ui-input">${options.map(([v, t]) => `<option value="${v}"${v === m.check_in?.status ? ' selected' : ''}>${t}</option>`).join('')}</select></label>
    <label>หมายเหตุ<input name="note" class="ui-input" placeholder="เช่น ลืมลงเวลา" value="${escHtml(m.check_in?.note || '')}"></label>`,
  async f => {
    const v = f.elements;
    await apiSend('/api/admin/attendance/record', 'POST', { username, date, check_in_time: v.in.value, check_out_time: v.out.value || null, status: v.status.value, note: v.note.value });
    toast('บันทึกแล้ว', 'success');
    loadOrgAttendance();
  }, {
    remove: m.check_in && (async () => {
      if (!await showConfirm('ลบเวลาเข้างาน', 'ลบเวลาเข้าและออกของวันนี้', { type: 'danger', confirmText: 'ลบ' })) return false;
      await apiSend('/api/admin/attendance/delete', 'POST', { username, date });
      toast('ลบแล้ว', 'success');
      loadOrgAttendance();
    }),
  });
}

function exportOrgAttendanceCSV() {
  downloadCsv(`attendance_${_orgAttDate}.csv`, [['ชื่อ', 'ชื่อผู้ใช้', 'อีเมล', 'แผนก', 'ตำแหน่ง', 'วันที่', 'เข้า', 'ออก', 'ชั่วโมง', 'สถานะ', 'ระยะห่าง (เมตร)', 'หมายเหตุ'],
    ..._orgAttList.map(m => [m.full_name || m.display_name, m.username, m.email, m.department, m.position, _orgAttDate, hhmm(m.check_in), hhmm(m.check_out), m.total_hours || m.work_duration_hours, (ATT_LABEL[attStatus(m)] || [])[1], m.check_in?.distance_meters, m.check_in?.note])]);
}

function loadAttendanceSummary() {
  if (!$('attSumMonth') || !$('attSummary')) return Promise.resolve();
  $('attSumMonth').value ||= localDateStr().slice(0, 7);
  return fillBox($('attSummary'), `/api/org/attendance/summary?month=${$('attSumMonth').value}`, ({ totals: t, employees, days }) => `
    ${numbers([['ลงเวลา', `${t.people} / ${t.members} คน`], ['ตรงเวลา', `${t.on_time_pct}%`], ['มาสาย', `${t.late} ครั้ง`], ['นอกพื้นที่', `${t.outside} ครั้ง`], ['ทำงานรวม', `${t.hours} ชม.`]])}
    ${employees.length ? `<div class="ui-scroll"><table class="ui-table"><tr><th>ชื่อ</th><th class="n">มา (วัน)</th><th class="n">ตรงเวลา</th><th class="n">สาย</th><th class="n">นอกพื้นที่</th><th class="n">ชั่วโมง</th></tr>
      ${employees.map(e => `<tr><td>${escHtml(findMember(e.username)?.display_name || e.username)}</td>${['days', 'on_time', 'late', 'outside', 'hours'].map(k => `<td class="n">${e[k]}</td>`).join('')}</tr>`).join('')}</table></div>
      <details><summary>ดูทีละวัน</summary><div class="ui-scroll"><table class="ui-table"><tr><th>วันที่</th><th class="n">มาทำงาน</th><th class="n">สาย</th><th class="n">นอกพื้นที่</th></tr>
      ${[...days].reverse().map(d => `<tr><td>${shortDate(d.date)}</td><td class="n">${d.present}</td><td class="n">${d.late}</td><td class="n">${d.outside}</td></tr>`).join('')}</table></div></details>` : '<p class="ui-empty">เดือนนี้ยังไม่มีการลงเวลา</p>'}`);
}

let _attMap = null, _attPin = null, _attCircle = null;

async function loadAttendanceSettings() {
  const form = $('attSettings'), v = form.elements;
  let s;
  try { s = (await apiSend('/api/org/attendance/settings', 'GET')).settings; } catch (e) { form.classList.add('hidden'); return; }
  v.office_lat.value = s.office_lat ?? '';
  v.office_lng.value = s.office_lng ?? '';
  v.radius_m.value = Math.round(s.radius_m);
  v.work_start.value = `${String(s.work_start_h).padStart(2, '0')}:${String(s.work_start_m).padStart(2, '0')}`;
  if (v.work_end) v.work_end.value = `${String(s.work_end_h ?? 18).padStart(2, '0')}:${String(s.work_end_m ?? 0).padStart(2, '0')}`;
  $('attSettingsHint').textContent = s.configured ? 'ลงเวลานอกรัศมีนี้ ระบบจะบันทึกว่านอกพื้นที่' : 'ยังไม่ได้ปักหมุดที่ทำงาน ตอนนี้ลงเวลาจากที่ไหนก็ได้';
  if (!window.L) { $('attCfgMap').classList.add('hidden'); return; }
  if (!_attMap) {
    _attMap = L.map('attCfgMap');
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '© OpenStreetMap' }).addTo(_attMap);
    _attMap.on('click', e => setOffice(e.latlng.lat, e.latlng.lng, false));
    v.radius_m.oninput = () => _attCircle?.setRadius(+v.radius_m.value || 200);
    v.office_lat.onchange = v.office_lng.onchange = () => { if (v.office_lat.value && v.office_lng.value) setOffice(+v.office_lat.value, +v.office_lng.value); };
    $('attMapSearch').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); searchOffice(e.target.value.trim()); } };
    $('attMapSearch').onpaste = e => setTimeout(() => { const c = coordsFrom(e.target.value); if (c) setOffice(...c); });
  }
  _attMap.setView(s.configured ? [s.office_lat, s.office_lng] : [13.7563, 100.5018], s.configured ? 17 : 11);
  if (s.configured) setOffice(s.office_lat, s.office_lng);
  setTimeout(() => _attMap.invalidateSize(), 200);
}

// อ่านพิกัดจากลิงก์ Google Maps หรือข้อความ "lat, lng"
function coordsFrom(text) {
  const m = [/!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)/, /@(-?\d+\.\d+),\s*(-?\d+\.\d+)/, /[?&](?:q|ll|query|center)=(-?\d+\.\d+)(?:,|%2C)\s*(-?\d+\.\d+)/, /^\s*(-?\d+\.\d+)\s*[, ]\s*(-?\d+\.\d+)\s*$/].map(r => text.match(r)).find(Boolean);
  return m && Math.abs(m[1]) <= 90 && Math.abs(m[2]) <= 180 ? [+m[1], +m[2]] : null;
}
async function searchOffice(text) {
  const c = coordsFrom(text);
  if (c) { setOffice(...c); return; }
  const hit = text && (await apiFetch(`/api/maps/search?q=${encodeURIComponent(text)}`).catch(() => ({}))).results?.[0];
  if (hit) setOffice(+hit.lat, +hit.lng); else toast('ไม่พบสถานที่นี้ ลองพิมพ์ให้ละเอียดขึ้น หรือกดบนแผนที่', 'warning');
}
function setOffice(lat, lng, move = true) {
  const v = $('attSettings').elements;
  v.office_lat.value = lat.toFixed(6);
  v.office_lng.value = lng.toFixed(6);
  $('attMapGoogle').href = `https://www.google.com/maps?q=${lat},${lng}`;
  $('attMapGoogle').classList.remove('hidden');
  if (!_attMap) return;
  if (!_attPin) {
    _attPin = L.marker([lat, lng], { draggable: true }).addTo(_attMap);
    _attPin.on('dragend', () => setOffice(_attPin.getLatLng().lat, _attPin.getLatLng().lng, false));
    _attCircle = L.circle([lat, lng], { color: '#2563eb', weight: 2, fillOpacity: .12 }).addTo(_attMap);
  }
  _attPin.setLatLng([lat, lng]);
  _attCircle.setLatLng([lat, lng]).setRadius(+v.radius_m.value || 200);
  if (move) _attMap.setView([lat, lng], Math.max(_attMap.getZoom(), 17));
}
function useMyLocationForOffice() {
  navigator.geolocation.getCurrentPosition(p => setOffice(p.coords.latitude, p.coords.longitude),
    () => toast('หาตำแหน่งไม่ได้ อนุญาตให้ใช้ตำแหน่งในเบราว์เซอร์ก่อน', 'error'), { enableHighAccuracy: true, timeout: 12000 });
}
async function saveAttendanceSettings(e) {
  e.preventDefault();
  if (await doAction('/api/org/attendance/settings', 'POST', Object.fromEntries(new FormData(e.target)), 'บันทึกแล้ว')) loadAttendanceSettings();
}

// รายการว่างในหน้าจัดการองค์กร: ใส่ไอคอนของหมวดนั้นไว้เหนือข้อความ
const ORG_EMPTY_ICON = { members: 'users', departments: 'layers', tree: 'network', leave: 'calendar-off', attendance: 'clock', approvals: 'receipt', announcements: 'megaphone', categories: 'tags', access: 'folder-lock', usage: 'sparkles', overview: 'shield-check', logs: 'history' };
new MutationObserver(() => {
  const fresh = [...document.querySelectorAll('#view-org .ui-empty:not(.deco)')];
  if (!fresh.length) return;
  fresh.forEach(p => {
    const pane = p.closest('[id^="orgTabContent-"]')?.id.replace('orgTabContent-', '');
    p.classList.add('deco');
    p.insertAdjacentHTML('afterbegin', `<span class="om-empty-ic" aria-hidden="true"><i data-lucide="${ORG_EMPTY_ICON[pane] || 'inbox'}"></i></span>`);
  });
  initIcons();
}).observe(document.getElementById('view-org'), { childList: true, subtree: true });
