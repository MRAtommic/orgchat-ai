// หน้าจัดการองค์กร (view-org): บริษัท การเชื่อมต่อ ความปลอดภัย (ส่วนของคนอยู่ใน org.js)

/* ── คำขอเบิกเงิน และสิทธิ์เอกสาร ─────────────────────────── */

const orgBaht = n => `฿${Number(n || 0).toLocaleString('th-TH', { maximumFractionDigits: 2 })}`;
async function loadOrgApprovals() {
  const status = { pending: ['warn', 'รออนุมัติ'], approved: ['ok', 'อนุมัติแล้ว'], rejected: ['bad', 'ไม่อนุมัติ'] };
  await ensureOrgMembers();
  return fillBox(orgPane('approvals'), '/api/org/approvals', ({ requests = [] }) => {
    const wait = requests.filter(r => r.status === 'pending');
    return inCard(`
    <header><div><h2>คำขอเบิกเงิน</h2><small>พนักงานขอเบิกได้โดยพิมพ์ใน LINE เช่น เบิก 500 ค่าเดินทาง</small></div></header>
    ${requests.length ? numbers([['รออนุมัติ', `${wait.length} คำขอ`], ['ยอดที่รออนุมัติ', orgBaht(wait.reduce((t, r) => t + Number(r.amount || 0), 0))], ['อนุมัติแล้ว', `${requests.filter(r => r.status === 'approved').length} คำขอ`]]) : ''}
    <div class="ui-list">${requests.map(r => {
      const attCnt = Number(r.attachment_count || (r.attachments && r.attachments.length) || 0);
      const meta = [
        r.requester_name || orgName(r.requester),
        r.created_at && shortTime(r.created_at),
        attCnt > 0 && `หลักฐาน ${attCnt} ไฟล์`,
        r.approver && `พิจารณาโดย ${r.approver_name || orgName(r.approver)}`,
        r.sheet_logged && 'ลงชีตแล้ว',
      ].filter(Boolean).join(' · ');
      const actionHtml = r.status === 'pending'
        ? (r.can_decide
          ? `<button type="button" class="ui-btn danger" onclick="decideApproval(${Number(r.id)}, 'reject')">ไม่อนุมัติ</button><button type="button" class="ui-btn" onclick="decideApproval(${Number(r.id)}, 'approve')">อนุมัติ</button>`
          : `<span class="ui-tag">คำขอของคุณ · รอผู้อื่นอนุมัติ</span>`)
        : `<span class="ui-tag ${(status[r.status] || [''])[0]}">${escHtml((status[r.status] || ['', r.status])[1])}</span>`;
      return `
      <div class="ui-row wrap om-req">
        ${personAvatar(orgPerson(r.requester))}
        <span class="grow" style="cursor:pointer" onclick="openExpenseApprovalDetail(${Number(r.id)}, loadOrgApprovals)"><b>${escHtml(r.title)}</b><small>${escHtml(meta)}</small></span>
        <b class="om-money">${orgBaht(r.amount)}</b>
        <button type="button" class="ui-btn" onclick="openExpenseApprovalDetail(${Number(r.id)}, loadOrgApprovals)"><i data-lucide="${attCnt > 0 ? 'paperclip' : 'eye'}"></i>${attCnt > 0 ? `หลักฐาน (${attCnt})` : 'รายละเอียด'}</button>
        ${actionHtml}
      </div>`;
    }).join('') || '<p class="ui-empty">ยังไม่มีคำขอเบิก<small>คำขอใหม่จะมารอให้อนุมัติที่นี่</small></p>'}</div>`);
  });
}
async function decideApproval(id, decision) {
  if (await doAction(`/api/org/approvals/${id}/decide`, 'POST', { decision }, 'บันทึกแล้ว')) loadOrgApprovals();
}

let _accessDepts = [], _accessCats = [];
function _accessChipsHtml(c) {
  const isRestricted = c.visibility === 'restricted';
  const isPrivate = c.visibility === 'private';
  const chips = [];
  if (isPrivate) {
    chips.push('<em class="lock">เฉพาะผู้สร้าง/ผู้ดูแล</em>');
  } else if (isRestricted) {
    chips.push(`<em class="lock">เฉพาะคนที่เลือก (${Number(c.authorized_count || 0)} คน)</em>`);
  }
  if (c.departments && c.departments.length) {
    chips.push(...c.departments.map(d => `<em>${escHtml(d)}</em>`));
  } else if (!isPrivate && !isRestricted) {
    chips.push('<em class="all">ทุกแผนก</em>');
  }
  return chips.join('');
}
function loadOrgAccess() {
  return fillBox(orgPane('access'), '/api/org/access/categories', ({ departments = [], categories = [] }) => {
    [_accessDepts, _accessCats] = [departments, categories];
    return inCard(`
      <header><h2>สิทธิ์เอกสาร</h2></header>
      <p class="ui-muted">เลือกว่าแผนกไหนถาม AI จากเอกสารแต่ละหมวดได้ ผู้ดูแลเห็นทุกหมวด</p>
      <div class="ui-list">${categories.map(c => {
        const isLocked = c.departments.length > 0 || c.visibility === 'restricted' || c.visibility === 'private';
        return `
        <button type="button" class="ui-row om-folder" onclick="openAccessModal(${Number(c.id)})"><span class="om-ic${isLocked ? ' lock' : ''}"><i data-lucide="${isLocked ? 'folder-lock' : 'folder-open'}"></i></span><span class="grow"><b>${escHtml(c.name)}</b><span class="om-chips">${_accessChipsHtml(c)}</span></span><i data-lucide="chevron-right"></i></button>`;
      }).join('')
        || '<p class="ui-empty">ยังไม่มีหมวดในคลังความรู้<small>สร้างหมวดในคลังความรู้ก่อน แล้วกลับมาเลือกว่าแผนกไหนใช้ได้</small></p>'}</div>`);
  });
}
function openAccessModal(id) {
  const c = _accessCats.find(x => x.id === id);
  if (!c) return;
  if (!_accessDepts.length) { toast('เพิ่มแผนกก่อน', 'warning'); switchOrgTab('departments'); return; }
  const userLockNote = c.visibility === 'private'
    ? `<p class="ui-muted" style="margin-bottom:8px">หมวดนี้จำกัดสิทธิ์รายบุคคลไว้ที่คลังความรู้ด้วย (เฉพาะผู้สร้าง/ผู้ดูแล) <button type="button" class="ui-link" onclick="this.closest('.ui-modal')?.remove(); showView('kb');">จัดการในคลังความรู้</button></p>`
    : c.visibility === 'restricted'
      ? `<p class="ui-muted" style="margin-bottom:8px">หมวดนี้จำกัดสิทธิ์รายบุคคลไว้ที่คลังความรู้ด้วย (${Number(c.authorized_count || 0)} คน) <button type="button" class="ui-link" onclick="this.closest('.ui-modal')?.remove(); showView('kb');">จัดการรายชื่อในคลังความรู้</button></p>`
      : '';
  openFormModal(c.name, `${userLockNote}<p>ไม่เลือกแผนกเลย คือไม่จำกัดตามแผนก</p><div>${_accessDepts.map(d =>
    `<label class="ui-check"><input type="checkbox" name="d" value="${escHtml(d)}"${c.departments.some(x => x.toLowerCase() === d.toLowerCase()) ? ' checked' : ''}>${escHtml(d)}</label>`).join('')}</div>`,
  async f => {
    await apiSend(`/api/org/access/categories/${id}/departments`, 'POST', { departments: new FormData(f).getAll('d') });
    toast('บันทึกแล้ว', 'success');
    loadOrgAccess();
  });
}

/* ── ข้อมูลบริษัท ─────────────────────────────────────────── */

async function loadOrgBusinessProfile() {
  try {
    const { profile } = await apiSend('/api/org/profile', 'GET');
    if (!profile) return;
    [...$('orgBusinessForm').elements].forEach(el => { if (el.name && !el.name.endsWith('_url') && profile[el.name]) el.value = profile[el.name]; });
    setBizImage('logo_url', profile.logo_url);
    setBizImage('signature_url', profile.signature_url);
  } catch (e) { toast(`เปิดข้อมูลบริษัทไม่ได้: ${e.message}`, 'error'); }
  drawBizPreview();
}
// ตัวอย่างหัวเอกสาร: เปลี่ยนตามที่พิมพ์ ช่องที่ยังว่างแสดงคำบอกเป็นสีจาง
function drawBizPreview() {
  const f = $('orgBusinessForm').elements, v = k => (f[k]?.value || '').trim();
  const put = (id, text, hint) => { $(id).textContent = text || hint; $(id).classList.toggle('ph', !text); };
  put('bizPrevName', v('business_name_th'), 'ชื่อบริษัท');
  put('bizPrevEn', v('business_name_en'), '');
  put('bizPrevAddr', [v('address_line1'), v('address_line2'), v('district'), v('province'), v('zipcode')].filter(Boolean).join(' '), 'ที่อยู่บริษัท');
  const branch = { สำนักงานใหญ่: ' (สำนักงานใหญ่)', สาขา: ' (สาขา)' }[v('branch_type')] || '';
  put('bizPrevTax', [v('tax_id') && `เลขผู้เสียภาษี ${v('tax_id')}${branch}`, v('phone') && `โทร ${v('phone')}`].filter(Boolean).join(' · '), 'เลขผู้เสียภาษี · เบอร์โทร');
  const img = (id, url, alt) => { $(id).innerHTML = url ? `<img src="${_safeUrl(url)}" alt="${alt}">` : ''; };
  img('bizPrevLogo', v('logo_url'), 'โลโก้');
  if (!v('logo_url')) $('bizPrevLogo').textContent = (v('business_name_th').replace(/^(บริษัท|ห้างหุ้นส่วน(จำกัด)?|ร้าน)\s*/, '') || '?')[0];
  img('bizPrevSign', v('signature_url'), 'ลายเซ็น');
}
function setBizImage(name, url) {
  const input = $('orgBusinessForm').elements[name], img = input.previousElementSibling;
  input.value = url || '';
  if (url) img.src = _safeUrl(url);
  img.classList.toggle('hidden', !url);
  input.nextElementSibling.classList.toggle('hidden', !url);
  if (name === 'signature_url') {
    const recleanBtn = $('btnRecleanSig');
    if (recleanBtn) recleanBtn.classList.toggle('hidden', !url);
  }
  drawBizPreview();
}
async function uploadBizImage(input, name, url) {
  if (!input.files[0]) return;
  const body = new FormData();
  body.append('file', input.files[0]);
  body.append('remove_bg', 'true');
  input.value = '';
  const label = input.parentElement;
  const textNode = label && label.firstChild && label.firstChild.nodeType === 3 ? label.firstChild : null;
  const origLabel = textNode ? textNode.textContent : '';
  if (textNode) textNode.textContent = name === 'signature_url' ? 'กำลังตัดพื้นหลัง...' : 'กำลังอัปโหลด...';
  input.disabled = true;
  try {
    const data = await (await fetch(url, { method: 'POST', body })).json();
    if (!data.ok) throw new Error(data.error);
    setBizImage(name, data.url);
    toast(name === 'signature_url' ? 'ตัดพื้นหลังลายเซ็นแล้ว กด "บันทึก" เพื่อยืนยัน' : 'อัปโหลดโลโก้แล้ว กด "บันทึก" เพื่อยืนยัน', 'success');
  } catch (e) { toast(e.message || 'อัปโหลดไม่สำเร็จ', 'error'); }
  finally {
    if (textNode) textNode.textContent = origLabel;
    input.disabled = false;
  }
}
async function recleanBizSignature(btn) {
  const curUrl = ($('orgBusinessForm')?.elements?.signature_url?.value || '').trim();
  if (!curUrl) return;
  const orig = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'กำลังตัดพื้นหลัง...';
  try {
    const data = await apiSend('/api/signature/reclean', 'POST', { url: curUrl });
    if (!data.ok || !data.url) throw new Error(data.error || 'ตัดพื้นหลังไม่สำเร็จ');
    setBizImage('signature_url', data.url);
    toast('ตัดพื้นหลังลายเซ็นใหม่เรียบร้อย กด "บันทึก" เพื่อยืนยัน', 'success');
  } catch (e) {
    toast(e.message || 'ตัดพื้นหลังไม่สำเร็จ', 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
}
async function saveOrgBusinessProfile(e) {
  e.preventDefault();
  await doAction('/api/org/profile', 'POST', Object.fromEntries(new FormData(e.target)), 'บันทึกแล้ว');
}

/* ── ประกาศ ───────────────────────────────────────────────── */

const ANN_PRIORITY = { important: 'สำคัญ', update: 'อัปเดต' };
async function loadOrgAnnouncements() {
  await loadTeamUsers().catch(() => {});
  return fillBox($('orgAnnouncementList'), '/api/org/announcements', ({ announcements = [] }) => announcements.map(a => `
    <div class="ui-row om-ann">
      <span class="om-ic ${escHtml(a.priority || '')}"><i data-lucide="${{ important: 'triangle-alert', update: 'refresh-cw' }[a.priority] || 'megaphone'}"></i></span>
      <span class="grow"><b>${escHtml(a.title)}${ANN_PRIORITY[a.priority] ? `<em class="ui-tag ${a.priority === 'important' ? 'bad' : 'now'}">${ANN_PRIORITY[a.priority]}</em>` : ''}</b><span class="doc-text">${escHtml(a.content)}</span><small>${escHtml(userName(a.created_by))} · ${shortTime(a.created_at)}</small></span>
      <button type="button" class="ui-icon" onclick="deleteOrgAnnouncement(${Number(a.id)})" title="ลบ" aria-label="ลบประกาศ"><i data-lucide="trash-2"></i></button>
    </div>`).join('') || '<p class="ui-empty">ยังไม่มีประกาศ<small>ประกาศที่เพิ่มจะขึ้นหน้าแรกของทุกคน</small></p>');
}
function openAnnouncementModal() {
  openFormModal('เพิ่มประกาศ', `
    <label>หัวข้อ<input name="title" class="ui-input" required></label>
    <label>รายละเอียด<textarea name="content" class="ui-input" required></textarea></label>
    <label>ความสำคัญ<select name="priority" class="ui-input"><option value="normal">ทั่วไป</option><option value="important">สำคัญ</option><option value="update">อัปเดตระบบหรือวิธีทำงาน</option></select></label>
    <label class="ui-check"><input type="checkbox" name="send_line" value="1">ส่งเข้ากลุ่ม LINE ขององค์กรพร้อมกัน</label>`,
  async f => {
    const payload = Object.fromEntries(new FormData(f));
    payload.send_line = Boolean(f.elements.send_line?.checked);
    const res = await apiSend('/api/org/announcements', 'POST', payload);
    toast(res && res.line_sent ? 'ประกาศแล้ว และส่งเข้ากลุ่ม LINE เรียบร้อย' : 'ประกาศแล้ว', 'success');
    loadOrgAnnouncements();
  }, { ok: 'ประกาศ' });
}
async function deleteOrgAnnouncement(id) {
  if (!await showConfirm('ลบประกาศ', 'ทุกคนจะไม่เห็นประกาศนี้อีก', { type: 'danger', confirmText: 'ลบ' })) return;
  if (await doAction(`/api/org/announcements/${id}`, 'DELETE', null, 'ลบประกาศแล้ว')) loadOrgAnnouncements();
}

/* ── หมวดรายจ่าย ──────────────────────────────────────────── */

let _expenseCats = [];
const delButton = (url, what) => `<button type="button" class="ui-icon" onclick="deleteCategoryItem('${_jsq(url)}')" title="ลบ" aria-label="ลบ${escHtml(what)}"><i data-lucide="trash-2"></i></button>`;
function loadCustomCategoriesAndRules() {
  fillBox($('customCatList'), '/api/categories', ({ categories = [] }) => {
    _expenseCats = categories;
    return categories.map(c => `<div class="ui-row"><span class="om-ic"><i data-lucide="tag"></i></span><span class="grow"><b>${escHtml(c.category_name)}</b><small>${c.account_code ? `รหัสบัญชี ${escHtml(c.account_code)}` : 'ไม่มีรหัสบัญชี'}</small></span>${delButton(`/api/categories/${Number(c.id)}`, 'หมวด')}</div>`).join('')
      || `<div class="om-empty"><p>ยังไม่มีหมวดของบริษัท เลือกหมวดที่ใช้บ่อยเพิ่มได้เลย</p><div class="om-chips add">${CAT_IDEAS.map(n => `<button type="button" onclick="addCategoryIdea(this, '${_jsq(n)}')"><i data-lucide="plus"></i>${escHtml(n)}</button>`).join('')}</div></div>`;
  });
  fillBox($('aiRuleList'), '/api/category-rules', ({ rules = [] }) =>
    rules.map(r => `<div class="ui-row om-rule"><span class="om-key">${escHtml(r.keyword)}</span><i data-lucide="arrow-right"></i><span class="grow"><b>${escHtml(r.category_name)}</b></span>${delButton(`/api/category-rules/${Number(r.id)}`, 'กฎ')}</div>`).join('')
      || '<div class="om-empty"><p>ยังไม่มีกฎ ตัวอย่าง: เจอคำว่า</p><div class="om-rule demo"><span class="om-key">PTT</span><i data-lucide="arrow-right"></i><b>ค่าน้ำมัน</b></div></div>');
}
const CAT_IDEAS = ['ค่าเดินทาง', 'ค่าน้ำมัน', 'ค่าอาหารและรับรอง', 'ค่าวัสดุสำนักงาน', 'ค่าโทรศัพท์และอินเทอร์เน็ต', 'ค่าไปรษณีย์และขนส่ง'];
async function addCategoryIdea(btn, name) {
  btn.disabled = true;
  try {
    await apiSend('/api/categories', 'POST', { category_name: name });
    toast(`เพิ่มหมวด ${name} แล้ว`, 'success');
    loadCustomCategoriesAndRules();
  } catch (e) { toast(e.message, 'error'); btn.disabled = false; }
}
function openCategoryModal() {
  openFormModal('เพิ่มหมวดรายจ่าย', `
    <label>ชื่อหมวด<input name="category_name" class="ui-input" required placeholder="เช่น ค่าเดินทาง"></label>
    <label>รหัสบัญชี (ถ้ามี)<input name="account_code" class="ui-input"></label>`,
  async f => { await apiSend('/api/categories', 'POST', Object.fromEntries(new FormData(f))); loadCustomCategoriesAndRules(); });
}
function openCategoryRuleModal() {
  openFormModal('เพิ่มกฎจัดหมวด', `
    <label>ถ้าพบคำว่า<input name="keyword" class="ui-input" required placeholder="เช่น PTT"></label>
    <label>ให้ลงหมวด<input name="category_name" class="ui-input" required list="catNames"><datalist id="catNames">${_expenseCats.map(c => `<option>${escHtml(c.category_name)}</option>`).join('')}</datalist></label>`,
  async f => { await apiSend('/api/category-rules', 'POST', Object.fromEntries(new FormData(f))); loadCustomCategoriesAndRules(); });
}
async function deleteCategoryItem(url) {
  if (!await showConfirm('ลบรายการนี้', '', { type: 'danger', confirmText: 'ลบ' })) return;
  if (await doAction(url, 'DELETE', null, 'ลบแล้ว')) loadCustomCategoriesAndRules();
}

/* ── การเชื่อมต่อ ─────────────────────────────────────────── */

async function loadOrgConnections() {
  loadGoogleDriveStatus();
  const peak = await apiFetch('/api/peak/settings').catch(() => ({}));
  const peakOn = !!(peak.connect_id && peak.has_user_token);
  $('peakSettingsStatus').textContent = peakOn ? `Connect ID ${peak.connect_id}` : 'ดึงใบแจ้งหนี้มากระทบยอด';
  connState('peakState', peakOn);
  const { menus = {} } = await apiFetch('/api/org/line/richmenus').catch(() => ({}));
  const ready = Object.keys(menus).length;
  $('richMenuStatus').textContent = ready ? 'สร้างแล้ว ผู้ใช้เห็นเมนูเมื่อทักบอทครั้งถัดไป' : 'เมนูแยกตามพนักงาน หัวหน้า และผู้ดูแล';
  $('richMenuBtn').textContent = ready ? 'สร้างใหม่' : 'สร้างเมนู';
  connState('richMenuState', ready, 'สร้างแล้ว', 'ยังไม่สร้าง');
}
const connState = (id, on, yes = 'เชื่อมแล้ว', no = 'ยังไม่เชื่อม') => { $(id).textContent = on ? yes : no; $(id).classList.toggle('on', !!on); };
async function loadGoogleDriveStatus() {
  const d = await apiFetch('/api/auth/google/status').catch(() => ({}));
  const byOrg = d.effective_source === 'org';
  $('orgGoogleStatus').textContent = d.connected ? [`เชื่อมกับ ${d.email || 'Google'}`, !byOrg && 'ใช้ได้เฉพาะคุณ', byOrg && d.org?.connected_by && `โดย ${d.org.connected_by}`].filter(Boolean).join(' · ')
    : d.oauth2_available === false ? 'ระบบยังไม่ได้ตั้งค่า Google แจ้งผู้ดูแลระบบ' : 'เชื่อมครั้งเดียว ใช้ได้ทั้งบริษัท';
  connState('orgGoogleState', d.connected, 'เชื่อมแล้ว', d.oauth2_available === false ? 'ยังไม่พร้อม' : 'ยังไม่เชื่อม');
  $('orgGoogleOn').classList.toggle('hidden', !!d.connected || d.oauth2_available === false);
  $('orgGoogleOff').classList.toggle('hidden', !d.connected);
  [['orgGoogleSheet', d.spreadsheet_url], ['orgGoogleDrive', d.drive_folder_url]].forEach(([id, url]) => {
    $(id).classList.toggle('hidden', !d.connected || !url);
    if (url) $(id).href = _safeUrl(url);
  });
  if (d.connected) {
    apiFetch('/api/drive/storage-quota').then(q => {
      if (!q || !q.ok || !q.connected) return;
      const el = $('orgGoogleStatus');
      if (!el) return;
      const spaceText = q.limit_bytes == null
        ? `พื้นที่ใช้ไป ${q.usage_human} (ไม่จำกัด)`
        : `พื้นที่เหลือ ${q.remaining_human} / ${q.limit_human} (ใช้ไป ${q.used_percent}%)`;
      const warnTag = (q.status === 'full' || q.status === 'critical') ? ' ⚠️ ใกล้เต็ม!' : (q.status === 'warning' ? ' ⚠️ เหลือน้อย' : '');
      if (!el.textContent.includes('พื้นที่')) {
        el.textContent = `${el.textContent} · ${spaceText}${warnTag}`;
      }
    }).catch(() => {});
  }
}
async function disconnectOrgGoogle() {
  if (!await showConfirm('เลิกเชื่อม Google', 'ข้อมูลในชีตเดิมยังอยู่ แต่ระบบจะไม่เขียนข้อมูลใหม่ลงไป', { type: 'danger', confirmText: 'เลิกเชื่อม' })) return;
  if (await doAction('/api/auth/google/disconnect?scope=org', 'POST', null, 'เลิกเชื่อม Google แล้ว')) loadGoogleDriveStatus();
}
function openPeakModal() {
  openFormModal('เชื่อมต่อ PEAK', `
    <label>Connect ID<input name="connect_id" class="ui-input" required autocomplete="off"></label>
    <label>รหัสผ่าน<input name="password" type="password" class="ui-input" autocomplete="new-password"></label>
    <label>User Token<input name="user_token" class="ui-input" required autocomplete="off"><small>ดูได้ที่หน้า External Apps ใน PEAK</small></label>`,
  async f => {
    await apiSend('/api/peak/settings', 'POST', Object.fromEntries(new FormData(f)));
    toast('บันทึกแล้ว', 'success');
    loadOrgConnections();
  });
}
async function setupRichMenus() {
  if (!await showConfirm('สร้างเมนูใน LINE', 'เมนูใหม่จะแทนที่เมนูเดิมของ LINE OA นี้', { confirmText: 'สร้าง' })) return;
  const btn = $('richMenuBtn');
  btn.disabled = true;
  await doAction('/api/org/line/richmenus/setup', 'POST', {}, 'สร้างเมนูแล้ว');
  btn.disabled = false;
  loadOrgConnections();
}

/* ── ความปลอดภัยและการใช้งาน ──────────────────────────────── */

const LOGIN_METHODS = { password: 'รหัสผ่าน', google: 'Google', line: 'LINE', qr: 'QR' };
const TFA_RULE = { off: 'ไม่บังคับ', admins: 'บังคับผู้ดูแล', all: 'บังคับทุกคน' };

let _usageDays = 30;
async function loadOrgOverview() {
  const pane = orgPane('overview');
  if (!pane) return;
  try {
    const [ov, usage] = await Promise.all([
      apiSend('/api/org/overview', 'GET'),
      apiSend(`/api/org/usage-dashboard?days=${_usageDays}`, 'GET').catch(() => null),
    ]);
    const { members: m, two_fa: f, invites, policy: p, alerts = [] } = ov;
    let usageHtml = '';
    if (usage && usage.totals) {
      const t = usage.totals;
      const ds = usage.departments || [];
      const max = Math.max(1, ...ds.map(d => d.questions || 0));
      const noSrcTotal = ds.reduce((acc, d) => acc + Number(d.no_source_answers || 0), 0);
      const top = (title, rows, key) => rows && rows.length ? `<span class="om-top"><small>${title}</small><span class="om-chips">${rows.map(r => `<em>${escHtml(r[key])}<b>${r.count}</b></em>`).join('')}</span></span>` : '';
      usageHtml = inCard(`
        <header><h2>การใช้งาน AI จริง</h2><select class="ui-input auto" aria-label="ช่วงเวลา" onchange="_usageDays = +this.value; loadOrgOverview()">${[7, 30, 90, 365].map(d => `<option value="${d}"${d === _usageDays ? ' selected' : ''}>${d} วันล่าสุด</option>`).join('')}</select></header>
        ${numbers([
          ['คำถามทั้งหมด', t.questions],
          ['คนใช้งาน', t.active_users],
          ['ตอบจากเอกสารจริง', t.questions ? `${Math.round(100 * t.answered_with_sources / t.questions)}%` : '0%'],
          ['ยังไม่มีเอกสารอ้างอิง', noSrcTotal],
        ])}
        <h3 class="om-h3">แยกตามแผนก</h3>
        <div class="ui-list">${ds.map(d => `
          <div class="ui-row om-use"><span class="grow">
            <span class="om-use-top"><b>${escHtml(d.department)}</b><span><b>${d.questions}</b> คำถาม จาก ${d.active_users} คน</span></span>
            <span class="ui-meter"><i style="width:${Math.round(100 * d.questions / max)}%"></i></span>
            ${top('ถามบ่อย', d.top_questions, 'text')}${top('เอกสารที่ใช้ตอบ', d.top_sources, 'name')}
            <small class="om-thumbs"><i data-lucide="thumbs-up"></i>${d.thumbs_up}<i data-lucide="thumbs-down"></i>${d.thumbs_down}${d.no_source_answers ? ` · ตอบโดยไม่มีเอกสาร ${d.no_source_answers}` : ''}</small>
          </span></div>`).join('') || '<p class="ui-empty">ยังไม่มีการใช้งาน AI ในช่วงนี้</p>'}</div>`);
    }
    pane.innerHTML = `
      ${inCard(numbers([['ใช้งานอยู่', `${m.active} / ${m.total}`], ['ผู้ดูแล', m.admins], ['เปิดยืนยันสองชั้น', `<span class="${f.percent < 50 ? 'warn' : 'ok'}">${f.percent}%</span>`], ['ลิงก์เชิญที่ใช้ได้', invites.active]]))}
      ${usageHtml}
      ${inCard(`<header><h2>เข้าสู่ระบบผิดปกติใน 24 ชั่วโมง</h2></header><div class="ui-list">${alerts.map(a => `
        <div class="ui-row">${personAvatar(orgPerson(a.username))}<span class="grow"><b>${escHtml(orgName(a.username))}</b><small>${escHtml(a.last_at)}</small></span><span class="ui-tag bad">ผิด ${a.failed} ครั้ง${a.distinct_ips > 1 ? ` จาก ${a.distinct_ips} IP` : ''}</span></div>`).join('') || '<p class="ui-empty">ไม่พบความผิดปกติ</p>'}</div>`)}
      ${inCard(`<header><h2>นโยบายที่ใช้อยู่</h2><button type="button" class="ui-link" onclick="switchOrgTab('security')">แก้ไข</button></header>
        <div class="ui-kv">ยืนยันตัวตนสองชั้น<b>${TFA_RULE[f.required] || escHtml(f.required)}</b></div>
        <div class="ui-kv">ออกจากระบบเมื่อไม่ใช้งาน<b>${p.session_timeout_min} นาที</b></div>
        <div class="ui-kv">รหัสผ่านอย่างน้อย<b>${p.min_password_length} ตัว</b></div>
        <div class="ui-kv">เข้าสู่ระบบด้วย<b>${p.allowed_login_methods.map(x => LOGIN_METHODS[x] || escHtml(x)).join(', ')}</b></div>
        ${m.without_email ? `<p class="warn">${m.without_email} คนยังไม่มีอีเมล จึงกู้รหัสผ่านเองไม่ได้</p>` : ''}`)}`;
    initIcons();
  } catch (e) {
    pane.innerHTML = inCard(`<p class="ui-empty">เปิดไม่ได้: ${escHtml(e.message)}</p>`);
  }
}

let _orgPolicy = null;
async function loadOrgSecurity() {
  await fillBox(orgPane('security'), '/api/org/security/policy', ({ policy: p }) => {
    _orgPolicy = p;
    return `
      <form class="ui-card ui-form" onsubmit="saveOrgSecurityPolicy(event)">
        <h2>นโยบายความปลอดภัย</h2>
        <div class="ui-form two">
          <label>ยืนยันตัวตนสองชั้น<select name="require_2fa" class="ui-input">${Object.entries(TFA_RULE).map(([k, t]) => `<option value="${k}"${k === p.require_2fa ? ' selected' : ''}>${t}</option>`).join('')}</select></label>
          <label>ออกจากระบบเมื่อไม่ใช้งาน (นาที)<input name="session_timeout_min" type="number" min="15" max="1440" class="ui-input" required value="${p.session_timeout_min}"></label>
          <label>รหัสผ่านอย่างน้อย (ตัว)<input name="min_password_length" type="number" min="8" max="64" class="ui-input" required value="${p.min_password_length}"></label>
        </div>
        <div><b>เข้าสู่ระบบด้วย</b><div class="om-toggles">${Object.entries(LOGIN_METHODS).map(([k, t]) => `<label class="ui-check"><input type="checkbox" name="m" value="${k}"${p.allowed_login_methods.includes(k) ? ' checked' : ''}>${t}</label>`).join('')}</div></div>
        <div class="ui-actions"><button class="ui-btn main">บันทึก</button></div>
      </form>
      <div class="ui-card"><header><h2>สิทธิ์ของสมาชิก</h2></header><div class="ui-scroll" id="orgSecMembers"></div></div>`;
  });
  if (!$('orgSecMembers')) return;
  const yes = v => v ? '<span class="om-yes" title="ได้"><i data-lucide="check"></i><span class="sr-only">ได้</span></span>' : '<span class="om-no" title="ไม่ได้">–<span class="sr-only">ไม่ได้</span></span>';
  const kbBadge = m => {
    if (m.is_owner || m.can_delete_kb) return '<span class="ui-tag ok">จัดการเต็มที่</span>';
    if (m.can_edit_kb) return '<span class="ui-tag now">ดู/แก้ไข</span>';
    if (m.can_view_kb) return '<span class="ui-tag">ดูอย่างเดียว</span>';
    return '<span class="om-no">–</span>';
  };
  const perms = [
    ['can_view_financial', 'การเงิน/Drive'],
    ['can_manage_sales', 'ขาย/CRM'],
    ['can_manage_leave', 'อนุมัติลา'],
    ['can_view_leave_calendar', 'ปฏิทินวันลา'],
    ['can_manage_attendance', 'เวลาเข้างาน'],
    ['can_issue_salary_cert', 'หนังสือเงินเดือน'],
    ['can_broadcast_line', 'ประกาศ LINE'],
    ['can_manage_peak', 'PEAK'],
  ];
  fillBox($('orgSecMembers'), '/api/org/security/members', ({ members = [] }) => `<table class="ui-table">
    <tr><th>ชื่อ</th><th>ยืนยันสองชั้น</th><th>LINE</th><th>คลัง/วิกิ</th>${perms.map(([, label]) => `<th>${label}</th>`).join('')}<th></th></tr>
    ${members.map(m => `<tr><td class="om-who-td">${personAvatar(m)}<span>${escHtml(m.display_name)}<small>${memberRole(m)}${m.is_active ? '' : ' · ระงับอยู่'}</small></span></td><td class="nw">${m.totp_enabled ? `<span class="ui-tag ok">${m.totp_type === 'email' ? 'อีเมล' : 'แอป'}</span>` : '<span class="ui-tag warn">ยังไม่เปิด</span>'}</td><td class="nw">${m.line_linked ? '<span class="ui-tag ok">เชื่อมแล้ว</span>' : '<span class="om-no">–</span>'}</td><td class="nw">${kbBadge(m)}</td>${perms.map(([k]) => `<td class="nw">${yes(m.is_owner || m[k])}</td>`).join('')}<td class="nw"><button type="button" class="ui-btn ghost sm" data-username="${escHtml(m.username)}" onclick="openOrgMemberEditModal(this.dataset.username)">แก้ไข</button></td></tr>`).join('')}</table>`);
}
async function saveOrgSecurityPolicy(e) {
  e.preventDefault();
  const v = new FormData(e.target);
  const body = { require_2fa: v.get('require_2fa'), session_timeout_min: +v.get('session_timeout_min'), min_password_length: +v.get('min_password_length'), allowed_login_methods: v.getAll('m') };
  if (body.require_2fa !== 'off' && body.require_2fa !== _orgPolicy.require_2fa
    && !await showConfirm('บังคับยืนยันตัวตนสองชั้น', 'คนที่ยังไม่เปิดต้องตั้งค่าก่อนจึงจะใช้งานต่อได้ รวมถึงคุณด้วย', { confirmText: 'บังคับใช้' })) return;
  if (await doAction('/api/org/security/policy', 'POST', body, 'บันทึกแล้ว')) loadOrgSecurity();
}

const auditQuery = extra => new URLSearchParams([...[...new FormData($('auditForm'))].filter(([, v]) => v), ...Object.entries(extra)]);
const auditDetail = l => (!l.details || l.details === l.action ? '' : /^Login successful/i.test(l.details) ? (/New IP: True/i.test(l.details) ? 'จาก IP ใหม่' : '') : l.details);
async function loadOrgAudit() {
  await ensureOrgMembers();
  return fillBox($('auditResult'), `/api/org/audit?${auditQuery({ limit: 100 })}`, ({ logs, total }) => logs.length && `
    <table class="ui-table"><tr><th>เวลา</th><th>ผู้ใช้</th><th>กิจกรรม</th><th>IP</th></tr>
    ${logs.map(l => `<tr><td>${shortTime(l.time)}</td><td class="nw"><span class="om-who-td">${personAvatar(orgPerson(l.username))}${escHtml(orgName(l.username))}</span></td><td class="w">${escHtml(auditActionName(l.action))}${auditDetail(l) ? `<small>${escHtml(auditDetail(l))}</small>` : ''}</td><td class="nw">${escHtml(l.ip)}</td></tr>`).join('')}</table>
    ${total > logs.length ? `<p class="ui-muted">แสดง ${logs.length} จาก ${total} รายการ ใส่คำค้นเพื่อหารายการเก่า</p>` : ''}`);
}
function exportOrgAudit() { location.href = `/api/org/audit/export?${auditQuery({})}`; }

// องค์กรบังคับเปิดยืนยันตัวตนสองชั้น: เปิดหน้าตั้งค่าซ้ำจนกว่าจะเปิด
let _forcing2FA = false;
async function force2FASetup() {
  if (_forcing2FA) return;
  _forcing2FA = true;
  toast('บริษัทกำหนดให้เปิดยืนยันตัวตนสองชั้นก่อนใช้งานต่อ', 'warning');
  const form = await start2FASetup();
  while (form?.isConnected) await new Promise(r => setTimeout(r, 1000));
  const status = await fetch('/api/org/security/my-status').then(r => r.json()).catch(() => ({}));
  setTimeout(() => {
    _forcing2FA = false;
    if (status.must_setup_2fa) force2FASetup();
  }, 1500);
}

// เข้าสู่ระบบด้วย LINE ไม่ได้เพราะนโยบาย: เซิร์ฟเวอร์ส่งข้อความมากับ URL
const _loginBlocked = new URLSearchParams(location.search).get('login_blocked');
if (_loginBlocked) {
  setTimeout(() => toast(_loginBlocked, 'error'), 800);
  history.replaceState({}, '', '/');
}

// ───────────────────────── โมดูลที่เปิดใช้ในองค์กร ─────────────────────────
async function loadOrgModules() {
  return fillBox(orgPane('modules'), '/api/org/modules', ({ disabled_modules = [], catalog = [] }) => {
    const disabled = new Set(disabled_modules);
    const groups = [];
    const byGroup = new Map();
    for (const item of catalog) {
      if (!byGroup.has(item.group)) {
        const arr = [];
        byGroup.set(item.group, arr);
        groups.push([item.group, arr]);
      }
      byGroup.get(item.group).push(item);
    }
    return `
      <form class="ui-card ui-form" id="orgModulesForm" onsubmit="saveOrgModules(event)">
        <header>
          <div>
            <h2>โมดูลที่เปิดใช้ในองค์กร</h2>
            <small>ปิดโมดูลที่บริษัทไม่ได้ใช้เพื่อให้เมนูสะอาดขึ้น — ไม่ลบข้อมูลเดิม และเปิดกลับมาใช้ได้ทุกเมื่อ (มีผลทันทีกับสมาชิกทุกคนในองค์กร)</small>
          </div>
        </header>
        ${groups.map(([grp, items]) => `
          <fieldset class="om-sec">
            <legend>${escHtml(grp)}</legend>
            <div class="ui-list">
              ${items.map(m => `
                <label class="ui-row" style="cursor:pointer">
                  <input type="checkbox" name="enabled_module" value="${escHtml(m.id)}"${disabled.has(m.id) ? '' : ' checked'}>
                  <span class="grow"><b>${escHtml(m.label)}</b><small>${escHtml(m.desc)}</small></span>
                </label>
              `).join('')}
            </div>
          </fieldset>
        `).join('')}
        <div class="ui-actions">
          <button type="button" class="ui-btn" onclick="orgModulesForm.querySelectorAll('input[name=enabled_module]').forEach(c => c.checked = true)">เปิดทั้งหมด</button>
          <button type="submit" class="ui-btn main">บันทึกการตั้งค่าโมดูล</button>
        </div>
      </form>`;
  });
}

async function saveOrgModules(e) {
  e.preventDefault();
  const boxes = [...e.target.querySelectorAll('input[name="enabled_module"]')];
  const disabled_modules = boxes.filter(b => !b.checked).map(b => b.value);
  if (await doAction('/api/org/modules', 'POST', { disabled_modules }, 'บันทึกการตั้งค่าโมดูลแล้ว')) {
    if (typeof loadStatus === 'function') await loadStatus();
    loadOrgModules();
  }
}

// ───────────────────────── โหมดรันองค์กรอัตโนมัติ (Autopilot) ─────────────────────────
async function loadOrgAutopilot() {
  const pane = orgPane('autopilot');
  if (!pane) return;
  pane.innerHTML = `<div class="ui-card"><div class="ui-empty">กำลังโหลดตั้งค่าระบบอัตโนมัติ...</div></div>`;
  try {
    const [cfgData, prevData] = await Promise.all([
      apiFetch('/api/org/autopilot/settings'),
      apiFetch('/api/org/autopilot/weekly-digest/preview').catch(() => ({})),
    ]);
    if (!cfgData || !cfgData.ok) throw new Error((cfgData && cfgData.error) || 'โหลดไม่สำเร็จ');

    const s = cfgData.settings || {};
    const members = cfgData.members || [];
    const d = prevData.digest || null;
    const backups = new Set((s.backup_approvers || []).map(x => String(x).toLowerCase()));
    const digRecips = new Set((s.weekly_digest_recipients || []).map(x => String(x).toLowerCase()));
    const workDays = new Set(s.work_days || [1, 2, 3, 4, 5]);
    const hh = String(s.weekly_digest_hour ?? 17).padStart(2, '0');
    const mm = String(s.weekly_digest_minute ?? 30).padStart(2, '0');
    const dayOpts = [
      ['mon', 'วันจันทร์'], ['tue', 'วันอังคาร'], ['wed', 'วันพุธ'],
      ['thu', 'วันพฤหัสบดี'], ['fri', 'วันศุกร์'], ['sat', 'วันเสาร์'], ['sun', 'วันอาทิตย์'],
    ];
    const wdLabels = [[1, 'จ'], [2, 'อ'], [3, 'พ'], [4, 'พฤ'], [5, 'ศ'], [6, 'ส'], [7, 'อา']];

    const previewHtml = d ? `
      <div class="ui-card ui-stack">
        <header style="flex-wrap:wrap;gap:8px">
          <div>
            <h2>สรุปผู้บริหารรอบ 7 วันล่าสุด (ตัวอย่างสด)</h2>
            <small>${escHtml(d.period_start)} ถึง ${escHtml(d.period_end)} · อัปเดต ${escHtml(d.generated_at)}</small>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <button type="button" class="ui-btn" onclick="runOrgEscalationNow()">ตรวจคำขอค้างตอนนี้</button>
            <button type="button" class="ui-btn main" onclick="sendOrgDigestNow()">ทดสอบส่งสรุปเข้า LINE ฉัน</button>
          </div>
        </header>
        <div class="ui-nums">
          <div>เข้างานเฉลี่ย/วัน<b>${d.hr.avg_present_per_day} / ${d.hr.active_members}</b><small>มาสาย ${d.hr.late_count} ครั้ง</small></div>
          <div>คำขอค้างอนุมัติ<b>${d.total_pending_approvals}</b><small>ลา ${d.hr.pending_leaves} · เบิก ${d.finance.pending_expenses_count}</small></div>
          <div>เบิกจ่าย (7 วัน)<b>฿${Number(d.finance.approved_expenses_amount || 0).toLocaleString()}</b><small>${d.finance.approved_expenses_count} รายการ</small></div>
          <div>Kanban เลยกำหนด<b>${d.kanban.overdue_count}</b><small>ค้าง ${d.kanban.open_count} · เสร็จ ${d.kanban.done_count}</small></div>
          <div>พื้นที่ดิสก์ว่าง<b>${Number(d.system_health.disk_free_mb || 0).toLocaleString()} MB</b><small>Backup: ${escHtml(d.system_health.last_backup_at)}</small></div>
        </div>
      </div>` : '';

    pane.innerHTML = `
      ${previewHtml}
      <form class="ui-card ui-form" id="orgAutopilotForm" onsubmit="saveOrgAutopilot(event)">
        <header>
          <div>
            <h2>โหมดรันองค์กรอัตโนมัติ (Autopilot 24/7)</h2>
            <small>ให้ระบบเตือนซ้ำคำขอค้างอนุมัติ แจ้งผู้ดูแลสำรอง และส่งสรุปผู้บริหารอัตโนมัติทาง LINE & แอป</small>
          </div>
        </header>

        <fieldset class="om-sec">
          <legend>1. เตือนซ้ำคำขอค้างอนุมัติ (Pending Escalation)</legend>
          <label class="ui-row" style="cursor:pointer">
            <input type="checkbox" name="escalation_enabled"${s.escalation_enabled ? ' checked' : ''}>
            <span class="grow"><b>เปิดเตือนซ้ำคำขอค้างอัตโนมัติ</b><small>ตรวจใบลา ใบขอเบิกเงิน และคำขอแก้เวลา (ส่งเฉพาะช่วง 08:00–20:00 น. และไม่ส่งซ้ำ)</small></span>
          </label>
          <div class="ui-form two" style="margin-top:10px">
            <label>เตือนผู้อนุมัติรอบแรกเมื่อค้าง (ชม.)<input type="number" name="escalation_remind_hours" class="ui-input" min="1" max="168" value="${Number(s.escalation_remind_hours || 24)}" required></label>
            <label>ยกระดับแจ้งผู้ดูแลสำรองเมื่อค้าง (ชม.)<input type="number" name="escalation_escalate_hours" class="ui-input" min="2" max="336" value="${Number(s.escalation_escalate_hours || 48)}" required></label>
          </div>
          <label style="margin-top:10px">ผู้ดูแลสำรองที่รับแจ้งเตือนยกระดับ (Caretaker / Backup Approvers)
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px">
              ${members.map(m => `
                <label class="ui-pill" style="cursor:pointer;display:inline-flex;align-items:center;gap:6px;padding:6px 10px;border:1px solid var(--border);border-radius:8px">
                  <input type="checkbox" name="backup_approvers" value="${escHtml(m.username)}"${backups.has(String(m.username).toLowerCase()) ? ' checked' : ''}>
                  <span>${escHtml(m.display_name)}</span>
                </label>`).join('')}
            </div>
            <small>ระบบจะแจ้งเจ้าขององค์กรและผู้ดูแลระบบร่วมกับรายชื่อที่เลือกไว้ด้วยเสมอ</small>
          </label>
        </fieldset>

        <fieldset class="om-sec">
          <legend>2. สรุปผู้บริหารรายสัปดาห์ (Weekly Executive Digest)</legend>
          <label class="ui-row" style="cursor:pointer">
            <input type="checkbox" name="weekly_digest_enabled"${s.weekly_digest_enabled ? ' checked' : ''}>
            <span class="grow"><b>ส่งการ์ดสรุปรายสัปดาห์เข้า LINE อัตโนมัติ</b><small>รวมสถิติเข้างาน-ลา ยอดเบิก Kanban และสถานะดิสก์/Backup (ส่งเฉพาะผู้บริหารที่กำหนด)</small></span>
          </label>
          <div class="ui-form two" style="margin-top:10px">
            <label>วันที่ส่ง
              <select name="weekly_digest_day" class="ui-input">
                ${dayOpts.map(([v, lbl]) => `<option value="${v}"${s.weekly_digest_day === v ? ' selected' : ''}>${lbl}</option>`).join('')}
              </select>
            </label>
            <label>เวลาที่ส่ง (เวลาไทย)<input type="time" name="weekly_digest_time" class="ui-input" value="${hh}:${mm}" required></label>
          </div>
          <label style="margin-top:10px">ผู้รับสรุปรายสัปดาห์ (ไม่เลือก = ส่งให้เจ้าของและ Admin ทุกคนอัตโนมัติ)
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px">
              ${members.map(m => `
                <label class="ui-pill" style="cursor:pointer;display:inline-flex;align-items:center;gap:6px;padding:6px 10px;border:1px solid var(--border);border-radius:8px">
                  <input type="checkbox" name="weekly_digest_recipients" value="${escHtml(m.username)}"${digRecips.has(String(m.username).toLowerCase()) ? ' checked' : ''}>
                  <span>${escHtml(m.display_name)}</span>
                </label>`).join('')}
            </div>
          </label>
        </fieldset>

        <fieldset class="om-sec">
          <legend>3. วันทำงานและการแจ้งเตือนประจำวัน</legend>
          <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px">
            ${wdLabels.map(([num, lbl]) => `
              <label style="cursor:pointer;display:inline-flex;align-items:center;gap:5px;padding:6px 10px;border:1px solid var(--border);border-radius:8px">
                <input type="checkbox" name="work_days" value="${num}"${workDays.has(num) ? ' checked' : ''}>
                <span>${lbl}</span>
              </label>`).join('')}
          </div>
          <div class="ui-list">
            <label class="ui-row" style="cursor:pointer"><input type="checkbox" name="remind_clock_in"${s.remind_clock_in ? ' checked' : ''}><span class="grow"><b>เตือนลืมลงเวลาเข้างาน</b><small>แจ้งพนักงานที่ยังไม่เช็กอินหลังเวลาเข้างาน 15 นาที (ข้ามคนที่ลาอนุมัติแล้ว)</small></span></label>
            <label class="ui-row" style="cursor:pointer"><input type="checkbox" name="remind_clock_out"${s.remind_clock_out ? ' checked' : ''}><span class="grow"><b>เตือนลืมลงเวลาออกงาน</b><small>แจ้งพนักงานที่เช็กอินแล้วแต่ยังไม่เช็กเอาต์หลังเวลาเลิกงาน 15 นาที</small></span></label>
            <label class="ui-row" style="cursor:pointer"><input type="checkbox" name="remind_kanban_deadline"${s.remind_kanban_deadline ? ' checked' : ''}><span class="grow"><b>เตือนเดดไลน์งาน Kanban</b><small>เตือนงานใกล้ครบกำหนดพรุ่งนี้ ครบกำหนดวันนี้ และเลยกำหนดทุกเช้า 08:45 น.</small></span></label>
            <label class="ui-row" style="cursor:pointer"><input type="checkbox" name="remind_sales_followup"${s.remind_sales_followup ? ' checked' : ''}><span class="grow"><b>เตือนใบเสนอราคาใกล้หมดอายุ & นัดติดตาม CRM</b><small>แจ้งผู้ดูแลงานขายเมื่อใบเสนอราคาจะหมดอายุใน 3 วัน หรือถึงวันนัดติดตามดีล</small></span></label>
          </div>
        </fieldset>

        <div class="ui-actions">
          <button type="submit" class="ui-btn main">บันทึกการตั้งค่าระบบอัตโนมัติ</button>
        </div>
      </form>`;
    initIcons();
  } catch (err) {
    pane.innerHTML = `<div class="ui-card"><div class="ui-empty">${escHtml(err.message || 'โหลดไม่สำเร็จ')}</div></div>`;
  }
}

async function saveOrgAutopilot(e) {
  e.preventDefault();
  const f = e.target;
  const payload = {
    escalation_enabled: !!f.escalation_enabled.checked,
    escalation_remind_hours: Number(f.escalation_remind_hours.value || 24),
    escalation_escalate_hours: Number(f.escalation_escalate_hours.value || 48),
    backup_approvers: [...f.querySelectorAll('input[name="backup_approvers"]:checked')].map(x => x.value),
    weekly_digest_enabled: !!f.weekly_digest_enabled.checked,
    weekly_digest_day: f.weekly_digest_day.value,
    weekly_digest_time: f.weekly_digest_time.value,
    weekly_digest_recipients: [...f.querySelectorAll('input[name="weekly_digest_recipients"]:checked')].map(x => x.value),
    work_days: [...f.querySelectorAll('input[name="work_days"]:checked')].map(x => Number(x.value)),
    remind_clock_in: !!f.remind_clock_in.checked,
    remind_clock_out: !!f.remind_clock_out.checked,
    remind_kanban_deadline: !!f.remind_kanban_deadline.checked,
    remind_sales_followup: !!f.remind_sales_followup.checked,
  };
  if (await doAction('/api/org/autopilot/settings', 'POST', payload, 'บันทึกตั้งค่าระบบอัตโนมัติแล้ว')) {
    loadOrgAutopilot();
  }
}

async function sendOrgDigestNow() {
  if (await doAction('/api/org/autopilot/weekly-digest/send-now', 'POST', { send_all: false }, 'ส่งสรุปรายสัปดาห์เข้าแจ้งเตือนและ LINE ของคุณแล้ว')) {
    loadOrgAutopilot();
  }
}

async function runOrgEscalationNow() {
  try {
    const d = await apiFetch('/api/org/autopilot/escalation/run-now', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (!d || !d.ok) throw new Error((d && d.error) || 'ตรวจสอบไม่สำเร็จ');
    toast(`ตรวจคำขอค้างแล้ว: เตือนรอบแรก ${d.stage1 || 0} รายการ · ยกระดับ ${d.stage2 || 0} รายการ`, 'success');
  } catch (err) {
    toast(err.message || 'ตรวจสอบไม่สำเร็จ', 'error');
  }
}

Object.entries({
  members: loadOrgMembers, departments: loadOrgDepartments, tree: openOrgTree, leave: refreshAdminLeaves,
  attendance: loadAttendanceSettings, autopilot: loadOrgAutopilot,
  approvals: loadOrgApprovals, business: loadOrgBusinessProfile, modules: loadOrgModules, announcements: loadOrgAnnouncements,
  categories: loadCustomCategoriesAndRules, access: loadOrgAccess, connect: loadOrgConnections,
  overview: loadOrgOverview, security: loadOrgSecurity, logs: loadOrgAudit,
}).forEach(([name, load]) => { paneLoaders[`orgTabContent-${name}`] = load; });
