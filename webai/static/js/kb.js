// --- OrgChat AI: KB Module ---

// File Preview Refs
// Helper: Check if can edit KB
function canEditKB() {
  if (state.isSuperAdmin || state.isOrgOwner) return true;
  return !!state.canEditKB;
}


const navItems = document.querySelectorAll('.nav-item');

const fileInput = $('fileInput');

const uploadProgress = $('uploadProgress');

const fileList = $('fileList');

const refreshFilesBtn = $('refreshFilesBtn');

const navSettings = document.getElementById("nav-settings");

const navStats = document.getElementById("nav-stats");

const navNotifications = document.getElementById("nav-notifications");

const navNotifBadge = document.getElementById("navNotifBadge");

let currentEditingFileId = null;

const groupAvatarUpload = $('groupAvatarUpload');

// Visualization Refs
const vizTypeBtns = document.querySelectorAll('.viz-type-btn');

const scheduleCatInput = $('scheduleCategory');

const postCategory = $('postCategory');


const postFileInput = $('postFileInput');

let postFiles = [];

const editPostCategory = $('editPostCategory');

// Profile Setting Refs
const attachFileBtn = $('attachFileBtn');


// ─── ดูไฟล์ในแอป ──────────────────────────────
// PDF อยู่ในกรอบ รูป ตาราง และข้อความแสดงตรงๆ ชนิดอื่นให้ดาวน์โหลด
async function openDoc(name, url, page) {
  const modal = openInfoModal(name, '<p class="ui-empty">กำลังเปิดไฟล์</p>'), body = modal.querySelector('.body');
  modal.classList.add('full');
  const link = Object.assign(document.createElement('a'), { className: 'ui-icon', href: url, download: name, title: 'ดาวน์โหลด' });
  link.setAttribute('aria-label', 'ดาวน์โหลด');
  link.innerHTML = '<i data-lucide="download"></i>';
  modal.querySelector('[data-close]').before(link);
  initIcons();
  try {
    const res = await fetch(url);
    if (!res.ok) throw new Error();
    const type = res.headers.get('content-type') || '', ext = name.split('.').pop().toLowerCase();
    if (type.startsWith('image/')) {
      const img = Object.assign(document.createElement('img'), { src: url, alt: name, onclick: () => openLightbox(url, name) });
      body.replaceChildren(img);
    } else if (type.includes('pdf')) {
      const frame = Object.assign(document.createElement('iframe'), { title: name, src: `${url}#page=${page || 1}` });
      body.replaceChildren(frame);
    } else if (ext === 'csv' || type.includes('csv')) {
      const [head = [], ...rows] = (await res.text()).split(/\r?\n/).filter(l => l.trim())
        .map(l => l.split(/,(?=(?:(?:[^"]*"){2})*[^"]*$)/).map(v => escHtml(v.trim().replace(/^"|"$/g, ''))));
      body.innerHTML = `<div class="ui-scroll"><table class="ui-table"><thead><tr>${head.map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(v => `<td>${v}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
    } else if (type.startsWith('text/')) {
      const pre = Object.assign(document.createElement('div'), { className: 'doc-text', textContent: await res.text() });
      body.replaceChildren(pre);
    } else {
      body.innerHTML = `<div class="ui-notice"><h2>เปิดไฟล์นี้ในแอปไม่ได้</h2><p>ดาวน์โหลดแล้วเปิดด้วยโปรแกรมในเครื่องของคุณ</p><a class="ui-btn main" href="${_safeUrl(url)}" download="${escHtml(name)}">ดาวน์โหลด</a></div>`;
    }
  } catch {
    body.innerHTML = '<p class="ui-empty">เปิดไฟล์ไม่ได้ ไฟล์อาจถูกลบ หรือคุณไม่มีสิทธิ์ดู</p>';
  }
}

const openFilePreview = (name, url) => openDoc(name, url);
const openPdfViewer = (fileId, name, location) => openDoc(name, `/api/kb/files/view/${fileId}`, (String(location || '').match(/(?:page|slide|หน้า|แผ่นที่)\s*(\d+)/i) || [])[1]);

function applyProfile(profile) {
  if (!profile) return;

  // Update Plan Badges & Org Info
  const plan = profile.active_plan || 'free';
  const planName = profile.plan_name || 'Free Plan';
  const orgName = profile.org_name || 'Default Organization';

  // Desktop badge
  const sidebarPlanBadge = $('sidebarPlanBadge');
  if (sidebarPlanBadge) {
    sidebarPlanBadge.textContent = planName;
    sidebarPlanBadge.classList.remove('hidden');
  }

  // Mobile badge
  const mobilePlanBadge = $('mobilePlanBadge');
  if (mobilePlanBadge) {
    mobilePlanBadge.textContent = planName;
    mobilePlanBadge.className = 'px-1.5 py-0.5 rounded text-[8px] font-extrabold uppercase tracking-wider';
    if (plan === 'free') {
      mobilePlanBadge.classList.add('bg-surface-100', 'text-surface-600', 'dark:bg-surface-800', 'dark:text-surface-400');
    } else if (plan === 'pro') {
      mobilePlanBadge.classList.add('bg-emerald-50', 'text-emerald-600', 'dark:bg-emerald-950/40', 'dark:text-emerald-400');
    } else {
      mobilePlanBadge.classList.add('bg-indigo-50', 'text-indigo-600', 'dark:bg-indigo-950/40', 'dark:text-indigo-400');
    }
    mobilePlanBadge.classList.remove('hidden');
  }

  // เมนูของแพ็กเกจ Pro: แพลนฟรีซ่อนไปเลย (ใช้ pro-off แยกจาก hidden ของสิทธิ์ผู้ใช้)
  document.querySelectorAll('[data-pro]').forEach(el => el.classList.toggle('pro-off', plan === 'free'));

  state.displayName = profile.display_name || '';

  // Update Sidebar
  if (sidebarDisplayName) sidebarDisplayName.textContent = profile.display_name || profile.username;
  const sidebarUserRoleEl = $('sidebarUserRole');
  if (sidebarUserRoleEl) {
    const isSuper = profile.is_superadmin || profile.role === 'superadmin' || (typeof state !== 'undefined' && state.isSuperAdmin);
    if (isSuper) {
      sidebarUserRoleEl.textContent = 'Super Admin';
    } else if (profile.org_role === 'admin' || profile.role === 'admin') {
      sidebarUserRoleEl.textContent = 'Admin';
    } else {
      sidebarUserRoleEl.textContent = 'Member';
    }
  }
  if (profile.avatar_url && sidebarAvatar) {
    const safeAvatar = typeof _safeUrl === 'function' ? _safeUrl(profile.avatar_url) : '';
    if (safeAvatar) {
      sidebarAvatar.innerHTML = `<img src="${safeAvatar}" class="w-full h-full object-cover">`;
    }
  }

}

async function loadProfile() {
  try {
    const data = await apiFetch('/api/profile');
    if (data.ok && data.profile) {
      applyProfile(data.profile);
    }
  } catch (e) {
    console.error('Failed to load profile:', e);
  }
}

document.addEventListener('touchstart', e => {
  touchStartX = e.changedTouches[0].screenX;
}, false);

document.addEventListener('touchend', e => {
  touchEndX = e.changedTouches[0].screenX;
  handleGesture();
}, false);

saveApiKeyBtn.addEventListener('click', async () => {
  const key = apiKeyInput.value.trim();
  if (!key) { toast('กรุณาใส่ API Key', 'error'); return; }
  saveApiKeyBtn.disabled = true;
  saveApiKeyBtn.textContent = 'กำลังตรวจสอบ...';
  try {
    const data = await apiFetch('/api/set_key', {
      method: 'POST',
      body: JSON.stringify({ api_key: key }),
    });
    if (data.ok) {
      toast('บันทึก API Key สำเร็จ', 'success');
      hideApiModal();
      await loadStatus();
      await loadFiles();
    } else {
      toast(data.error || 'เกิดข้อผิดพลาด', 'error');
    }
  } catch (err) {
    toast(err?.message || 'เกิดข้อผิดพลาดในการบันทึก API Key', 'error');
  } finally {
    saveApiKeyBtn.disabled = false;
    saveApiKeyBtn.textContent = 'ยืนยันและเริ่มต้น';
  }
});

// ─── คลังความรู้: รายการไฟล์ ──────────────────
const KB_ICONS = { csv: 'table-2', xlsx: 'table-2', pptx: 'presentation', ppt: 'presentation', png: 'image', jpg: 'image', jpeg: 'image', bmp: 'image', webp: 'image', web: 'globe' };
const KB_TYPES = ['pdf', 'csv', 'txt', 'md', 'png', 'jpg', 'jpeg', 'bmp', 'webp', 'docx', 'xlsx', 'pptx', 'ppt'];
const KB_IMAGES = ['png', 'jpg', 'jpeg', 'webp', 'bmp'];
const KB_MONEY = /บัญชี|finance|ค่าใช้จ่าย|invoice|slip|receipt|ใบเสร็จ|สลิป|รายจ่าย|expense|tax|ภาษี/i;
const kb = { cat: 'all', query: '', picked: new Set(), timer: 0, polls: 0 };

const kbCategory = id => (state.kbCategories || []).find(c => c.id == id);
const isWebFile = f => f.type === 'web' || /^https?:/.test(f.url || '');
const fileExt = f => (f.type || f.name.split('.').pop()).toLowerCase();

function formatSize(bytes) {
  if (!bytes) return '';
  return bytes < 1048576 ? `${Math.ceil(bytes / 1024)} KB` : `${(bytes / 1048576).toFixed(1)} MB`;
}

async function loadFiles(isPoll = false) {
  if (window.state && !(state.isSuperAdmin || state.isOrgOwner || state.canViewKB)) {
    state.files = [];
    return;
  }
  try {
    const [files, cats] = await Promise.all([apiFetch('/api/files'), apiFetch('/api/kb/categories')]);
    state.files = files.files || [];
    state.kbCategories = cats.categories || [];
  } catch (e) {
    fileList.innerHTML = `<p class="ui-empty">${escHtml(e.message)}</p>`;
    return;
  }
  renderKbCategories();
  if (!kb.query) renderFileList();
  renderWebsites();

  // ไฟล์ที่ AI ยังอ่านไม่เสร็จ: ดึงสถานะใหม่ทุก 3 วินาที ไม่เกิน 2 นาที
  clearTimeout(kb.timer);
  if (!state.files.some(f => f.status === 'processing')) {
    if (isPoll) toast('AI อ่านไฟล์เสร็จแล้ว ถามข้อมูลในไฟล์ได้เลย', 'success');
    kb.polls = 0;
  } else if (kb.polls++ < 40) {
    kb.timer = setTimeout(() => loadFiles(true), 3000);
  }
}

function renderKbCategories() {
  if (!/^(all|unassigned)$/.test(kb.cat) && !kbCategory(kb.cat)) kb.cat = 'all';
  const cats = state.kbCategories;
  const selCat = kbCategory(kb.cat);
  const canManageSel = !!(selCat && (canEditKB() || String(selCat.created_by || '').toLowerCase() === String(state.user || '').toLowerCase()));
  $('kbCategorySidebar').innerHTML = [['all', 'ทุกไฟล์'], ...cats.map(c => [c.id, c.name]), ['unassigned', 'ยังไม่มีหมวดหมู่']].map(([id, name]) => `
    <button type="button" class="${id == kb.cat ? 'active' : ''}" onclick="filterFilesByCategory('${id}')"
      ondragover="event.preventDefault(); this.classList.add('active')" ondragleave="this.classList.toggle('active', '${id}' == kb.cat)" ondrop="dropOnCategory(event, '${id}')">${escHtml(name)}</button>`).join('')
    + (canManageSel ? `<button type="button" class="ui-link" onclick="openKBCategorySettings('${selCat.id}')"><i data-lucide="pencil"></i>แก้ไขหมวดหมู่นี้</button>` : '')
    + (canEditKB() ? '<button type="button" class="ui-link" onclick="addKBCategory()"><i data-lucide="plus"></i>เพิ่มหมวดหมู่</button>' : '');
  const options = cats.map(c => `<option value="${c.id}">${escHtml(c.name)}</option>`).join('');
  fillKeeping($('crawlForm').elements.category_id, `<option value="">ไม่ระบุ</option>${options}`);
  fillKeeping($('summaryForm').elements.category_id, `<option value="all">ทุกหมวดหมู่</option>${options}<option value="unassigned">ยังไม่มีหมวดหมู่</option>`);
  $('kbCatBtn').classList.toggle('hidden', !canManageSel);
  $('crawlForm').classList.toggle('hidden', !canEditKB());
  $('addFileBtn').classList.toggle('hidden', !canEditKB() || !$('kbTabs').querySelector('[data-tab=files].active'));
  initIcons();
}

function fillKeeping(select, html) {
  const now = select.value;
  select.innerHTML = html;
  if ([...select.options].some(o => o.value === now)) select.value = now;
}

function filterFilesByCategory(id) {
  kb.cat = id;
  kb.query = $('kbSearchInput').value = '';
  renderKbCategories();
  renderFileList();
}

function kbFileRow(f) {
  const cat = kbCategory(f.category_id), edit = canEditKB();
  const info = [kb.cat === 'all' && cat?.name, formatSize(f.size), f.timestamp && formatRelativeTime(f.timestamp)].filter(Boolean).join(' · ');
  const status = f.status === 'processing' ? '<small class="warn">AI กำลังอ่านไฟล์</small>'
    : f.status === 'error' ? `<small class="bad" title="${escHtml(f.error)}">AI อ่านไฟล์ไม่สำเร็จ</small>`
    : f.has_placeholders ? '<small class="warn" title="เช่น 02-XXX-XXXX หรือ [ใส่ข้อมูล]">มีข้อความตัวอย่างที่ยังไม่ได้แก้</small>' : '';
  return `
    <div class="ui-row" id="file-${f.file_id}" ${edit ? `draggable="true" ondragstart="event.dataTransfer.setData('text/plain', '${f.file_id}')"` : ''}>
      ${edit ? `<input type="checkbox" aria-label="เลือก ${escHtml(f.name)}" ${kb.picked.has(f.file_id) ? 'checked' : ''} onchange="kb.picked[this.checked ? 'add' : 'delete']('${f.file_id}'); updateBulkBar()">` : ''}
      <i data-lucide="${KB_ICONS[fileExt(f)] || 'file-text'}"></i>
      <button type="button" class="grow" onclick="openPdfViewer('${f.file_id}', '${_jsq(f.name)}')"><b>${escHtml(f.name)}</b><small>${escHtml(info)}</small>${status}</button>
      <button type="button" class="ui-icon" onclick="kbFileMenu(this, '${f.file_id}')" title="จัดการไฟล์" aria-label="จัดการ ${escHtml(f.name)}"><i data-lucide="ellipsis"></i></button>
    </div>`;
}

function renderFileList() {
  const files = state.files.filter(f => kb.cat === 'all' || (kb.cat === 'unassigned' ? !f.category_id : f.category_id == kb.cat))
    .sort((a, b) => String(b.timestamp || '').localeCompare(String(a.timestamp || '')));
  kb.picked.forEach(id => { if (!files.some(f => f.file_id === id)) kb.picked.delete(id); });
  fileList.innerHTML = files.map(kbFileRow).join('') || `<p class="ui-empty">${!canEditKB() ? 'ยังไม่มีไฟล์' : 'ยังไม่มีไฟล์ กด "เพิ่มไฟล์" หรือลากไฟล์มาวางที่หน้านี้ แล้ว AI จะตอบคำถามจากไฟล์ได้'}</p>`;
  initIcons();
  updateBulkBar();
  if (window._targetHighlightFileId) highlightKbFile(window._targetHighlightFileId);
}

function kbFileMenu(btn, id) {
  const f = state.files.find(x => x.file_id === id), ext = fileExt(f), edit = canEditKB();
  openMenu(btn, [
    f.status !== 'processing' && ['sparkles', 'ให้ AI สรุปไฟล์นี้', () => scanFileWithAI(id)],
    edit && ext === 'csv' && ['table-2', 'แก้ไขตาราง', () => openCsvEditor(id)],
    edit && ['txt', 'md'].includes(ext) && ['file-pen', 'แก้ไขข้อความ', () => openTxtEditor(id)],
    edit && ['pencil', 'เปลี่ยนชื่อ', () => promptRenameFile(id, f.name)],
    edit && ['folder-input', 'ย้ายหมวดหมู่', () => moveFileToCategory(id)],
    edit && f.status !== 'processing' && ['refresh-cw', 'ให้ AI อ่านไฟล์ใหม่', () => reprocessFile(id, f.name)],
    edit && ['trash-2', 'ลบไฟล์', () => deleteFiles([id])],
  ].filter(Boolean));
}

function highlightKbFile(id) {
  if (!state.files?.some(f => f.file_id === id)) return;
  window._targetHighlightFileId = null;
  if (!$(`file-${id}`)) filterFilesByCategory('all');
  const row = $(`file-${id}`);
  row.scrollIntoView({ block: 'center' });
  row.classList.add('found');
  setTimeout(() => row.classList.remove('found'), 4000);
}

function updateBulkBar() {
  const n = kb.picked.size, bar = $('bulkActionBar');
  bar.classList.toggle('hidden', !n);
  bar.innerHTML = !n ? '' : `
    <b style="margin-right: auto">เลือกแล้ว ${n} ไฟล์</b>
    <button type="button" class="ui-btn" onclick="pickAllFiles()">เลือกทั้งหมด</button>
    ${n === 2 ? '<button type="button" class="ui-btn" onclick="compareFiles()">เปรียบเทียบ</button>' : ''}
    <button type="button" class="ui-btn" onclick="moveFileToCategory()">ย้ายหมวดหมู่</button>
    <button type="button" class="ui-btn danger" onclick="deleteFiles([...kb.picked])">ลบ</button>`;
}

function pickAllFiles() {
  const boxes = [...fileList.querySelectorAll('input[type=checkbox]')], all = boxes.every(b => b.checked);
  boxes.forEach(b => { if (b.checked === all) b.click(); });
}

async function compareFiles() {
  const [file1_id, file2_id] = kb.picked;
  const body = openInfoModal('เปรียบเทียบไฟล์', '<p class="ui-empty">AI กำลังอ่านทั้งสองไฟล์</p>').querySelector('.body');
  body.parentElement.parentElement.classList.add('wide');
  try {
    const res = await apiSend('/api/kb/compare', 'POST', { file1_id, file2_id });
    body.innerHTML = `<div class="prose">${markdownToHtml(res.comparison)}</div>`;
  } catch (e) {
    body.innerHTML = `<p class="ui-empty">เปรียบเทียบไม่สำเร็จ: ${escHtml(e.message)}</p>`;
  }
}

async function deleteFiles(ids) {
  const name = state.files.find(f => f.file_id === ids[0])?.name;
  if (!await askFirst(ids.length > 1 ? `ลบ ${ids.length} ไฟล์ออกจากคลังความรู้?` : `ลบ "${name}" ออกจากคลังความรู้?`)) return;
  try {
    for (const id of ids) await apiSend(`/api/files/${id}`, 'DELETE');
    toast('ลบแล้ว', 'success');
  } catch (e) {
    toast(`ลบไม่สำเร็จ: ${e.message}`, 'error');
  }
  loadFiles();
  loadStatus();
}

function moveFileToCategory(id) {
  const ids = id ? [id] : [...kb.picked], now = id && state.files.find(f => f.file_id === id)?.category_id;
  openFormModal('ย้ายหมวดหมู่', `<label>หมวดหมู่<select class="ui-input" name="cat"><option value="">ยังไม่มีหมวดหมู่</option>${state.kbCategories.map(c => `<option value="${c.id}" ${c.id == now ? 'selected' : ''}>${escHtml(c.name)}</option>`).join('')}</select></label>`,
    f => assignCategory(ids, f.elements.cat.value), { ok: 'ย้าย' });
}

async function assignCategory(ids, cat) {
  for (const file_id of ids) await apiSend('/api/kb/files/assign', 'POST', { file_id, category_id: cat || null });
  kb.picked.clear();
  toast('ย้ายหมวดหมู่แล้ว', 'success');
  loadFiles();
}

function promptRenameFile(id, name) {
  openNameModal('เปลี่ยนชื่อไฟล์', 'ชื่อไฟล์', name, async value => {
    await apiSend(`/api/files/${id}/rename`, 'PUT', { name: value });
    loadFiles();
  });
}

async function reprocessFile(id, name) {
  toast(`AI กำลังอ่าน "${name}" ใหม่`, 'info');
  try {
    await apiSend(`/api/files/${id}/reprocess`, 'POST');
    toast(`AI อ่าน "${name}" เสร็จแล้ว`, 'success');
  } catch (e) {
    toast(`AI อ่านไฟล์ไม่สำเร็จ: ${e.message}`, 'error');
  }
  loadFiles();
}

// ─── หมวดหมู่ ─────────────────────────────────
function dropOnCategory(e, cat) {
  e.preventDefault();
  if (e.dataTransfer.files.length) return; // ไฟล์จากเครื่อง: ให้หน้าคลังความรู้รับไปอัปโหลด
  e.stopPropagation();
  if (cat !== 'all') assignCategory([e.dataTransfer.getData('text/plain')], cat === 'unassigned' ? '' : cat).catch(err => toast(`ย้ายไม่สำเร็จ: ${err.message}`, 'error'));
  renderKbCategories();
}

function addKBCategory() {
  openNameModal('เพิ่มหมวดหมู่', 'ชื่อหมวดหมู่', '', async name => {
    await apiSend('/api/kb/categories', 'POST', { name });
    loadFiles();
  });
}

async function openKBCategorySettings(id) {
  const cat = kbCategory(id);
  if (!cat) return;
  const now = cat.visibility || 'public';
  const isOrgAdm = !!(state.isSuperAdmin || state.isOrgOwner || state.isOrgAdmin);
  const [{ users = [] }, access, deptAccess] = await Promise.all([
    apiFetch('/api/chat/users').catch(() => ({})),
    apiFetch(`/api/kb/categories/access/${id}`).catch(() => ({})),
    isOrgAdm ? apiFetch('/api/org/access/categories').catch(() => ({})) : Promise.resolve({}),
  ]);
  const allDepts = deptAccess.departments || [];
  const curDeptCat = (deptAccess.categories || []).find(c => Number(c.id) === Number(id));
  const curDepts = (curDeptCat && curDeptCat.departments) || [];
  const deptHtml = isOrgAdm && allDepts.length ? `
    <div style="margin-top:8px">
      <b>จำกัดตามแผนก (ไม่เลือกเลย = ทุกแผนก)</b>
      <div style="display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:4px">${allDepts.map(d => `
        <label class="ui-check"><input type="checkbox" name="dept" value="${escHtml(d)}"${curDepts.some(x => x.toLowerCase() === d.toLowerCase()) ? ' checked' : ''}>${escHtml(d)}</label>`).join('')}
      </div>
    </div>` : '';
  openFormModal(`แก้ไขหมวดหมู่: ${cat.name}`, `
    <label>ชื่อหมวดหมู่<input class="ui-input" name="name" required maxlength="80" value="${escHtml(cat.name)}"></label>
    <div role="radiogroup" aria-label="ใครเห็นหมวดหมู่นี้">
      <b>ใครเห็นหมวดหมู่นี้</b>
      ${[['public', 'ทุกคนที่ใช้คลังความรู้ได้'], ['private', 'เฉพาะฉันและผู้ดูแล'], ['restricted', 'เฉพาะคนที่เลือก']].map(([v, t]) => `
        <label class="ui-check"><input type="radio" name="visibility" value="${v}" ${v === now ? 'checked' : ''} onchange="this.form.querySelector('.who').classList.toggle('hidden', this.value !== 'restricted')">${t}</label>`).join('')}
    </div>
    <div class="who ${now === 'restricted' ? '' : 'hidden'}">
      <input class="ui-input" placeholder="พิมพ์เพื่อค้นหาชื่อ" aria-label="ค้นหาชื่อ" oninput="filterChecks(this)">
      <div class="ui-checks">${users.map(u => `
        <label class="ui-check"><input type="checkbox" name="user" value="${escHtml(u.username)}" ${(access.users || []).includes(u.username) ? 'checked' : ''}>${escHtml(u.display_name || u.username)}</label>`).join('')}
      </div>
    </div>
    ${deptHtml}`,
  async f => {
    const data = new FormData(f);
    const newName = (data.get('name') || '').trim();
    if (!newName) { toast('กรุณาระบุชื่อหมวดหมู่', 'error'); return false; }
    await apiSend('/api/kb/categories/settings', 'POST', { id: cat.id, name: newName, visibility: data.get('visibility'), authorized_users: data.getAll('user') });
    if (isOrgAdm && allDepts.length) {
      await apiSend(`/api/org/access/categories/${cat.id}/departments`, 'POST', { departments: data.getAll('dept') });
    }
    toast('บันทึกแล้ว', 'success');
    loadFiles();
  }, {
    removeText: 'ลบหมวดหมู่',
    remove: canEditKB() && (async () => {
      if (!await askFirst(`ลบหมวดหมู่ "${cat.name}"? ไฟล์ข้างในจะไม่ถูกลบ`)) return false;
      await apiSend(`/api/kb/categories/${cat.id}`, 'DELETE');
      loadFiles();
    }),
  });
}

// ─── แก้ไขไฟล์ CSV และข้อความ ─────────────────
async function saveKbFile(url, body) {
  try {
    await apiSend(url, 'POST', body);
    toast('บันทึกแล้ว', 'success');
  } catch (e) {
    if (!e.message.startsWith('บันทึกไฟล์สำเร็จ')) throw e;
    toast(e.message, 'warning'); // ไฟล์บันทึกแล้ว แต่ AI ยังอ่านไม่ได้
  }
  loadFiles();
}

async function openCsvEditor(id) {
  let data;
  try { data = await apiSend(`/api/csv/${id}`); } catch (e) { return toast(`เปิดไฟล์ไม่ได้: ${e.message}`, 'error'); }
  const row = r => `<tr>${data.headers.map(h => `<td contenteditable="plaintext-only">${escHtml(String(r[h] ?? ''))}</td>`).join('')}<td><button type="button" class="ui-icon" onclick="this.closest('tr').remove()" title="ลบแถว" aria-label="ลบแถว"><i data-lucide="trash-2"></i></button></td></tr>`;
  const form = openFormModal(data.name, `
    <div class="ui-scroll"><table class="ui-table edit"><thead><tr>${data.headers.map(h => `<th>${escHtml(h)}</th>`).join('')}<th></th></tr></thead><tbody>${data.data.map(row).join('')}</tbody></table></div>
    <div><button type="button" class="ui-link"><i data-lucide="plus"></i>เพิ่มแถว</button></div>`,
  async f => {
    const rows = [...f.querySelectorAll('tbody tr')].map(tr => Object.fromEntries(data.headers.map((h, i) => [h, tr.cells[i].textContent.trim()])));
    await saveKbFile(`/api/csv/${id}`, { headers: data.headers, data: rows });
  });
  form.parentElement.classList.add('full');
  form.querySelector('.body .ui-link').onclick = () => {
    form.querySelector('tbody').insertAdjacentHTML('beforeend', row({}));
    initIcons();
    form.querySelector('tbody tr:last-child td').focus();
  };
}

async function openTxtEditor(id) {
  let data;
  try { data = await apiSend(`/api/txt/${id}`); } catch (e) { return toast(`เปิดไฟล์ไม่ได้: ${e.message}`, 'error'); }
  const form = openFormModal(state.files.find(f => f.file_id === id)?.name || 'แก้ไขข้อความ', '<textarea class="ui-input" name="content" aria-label="ข้อความในไฟล์"></textarea>', async f => {
    await saveKbFile(`/api/txt/${id}`, { content: f.elements.content.value });
  });
  form.elements.content.value = data.content;
  form.parentElement.classList.add('full');
}

// ─── อัปโหลด ──────────────────────────────────
fileInput.onchange = () => { handleFiles([...fileInput.files]); fileInput.value = ''; };

refreshFilesBtn.onclick = async () => {
  if (!state.isSuperAdmin) return loadFiles(); // ตรวจหาไฟล์ใหม่บนเซิร์ฟเวอร์ได้เฉพาะผู้ดูแลระบบ
  refreshFilesBtn.disabled = true;
  try {
    const data = await apiFetch('/api/sync', { method: 'POST' });
    toast(data.results?.length ? `เพิ่มไฟล์ใหม่ ${data.results.length} ไฟล์` : 'ไม่มีไฟล์ใหม่', 'info');
  } catch (e) {
    toast(`ตรวจหาไฟล์ใหม่ไม่สำเร็จ: ${e.message}`, 'error');
  }
  refreshFilesBtn.disabled = false;
  loadFiles();
};

// ลากไฟล์จากเครื่องมาวางตรงไหนก็ได้ในหน้าคลังความรู้
{
  const view = $('view-kb'), mark = on => view.classList.toggle('dropping', on);
  const fromComputer = e => e.dataTransfer.types.includes('Files') && canEditKB();
  view.addEventListener('dragover', e => { if (fromComputer(e)) { e.preventDefault(); mark(true); } });
  view.addEventListener('dragleave', e => { if (!view.contains(e.relatedTarget)) mark(false); });
  view.addEventListener('drop', e => { mark(false); if (fromComputer(e)) { e.preventDefault(); handleFiles([...e.dataTransfer.files]); } });
}

function uploadWithProgress(form, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/upload');
    xhr.upload.onprogress = e => { if (e.lengthComputable) onProgress(Math.round(e.loaded / e.total * 100)); };
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch { /* ไม่ใช่ JSON */ }
      if (xhr.status < 300 && data.ok) return resolve(data);
      reject(new Error(xhr.status === 429 ? 'อัปโหลดถี่เกินไป รอ 1 นาทีแล้วลองใหม่' : data.message || data.error
        || (xhr.status === 413 ? 'ไฟล์รวมกันใหญ่เกิน 50 MB' : `อัปโหลดไม่สำเร็จ (${xhr.status})`)));
    };
    xhr.onerror = () => reject(new Error('อินเทอร์เน็ตขัดข้อง ลองใหม่อีกครั้ง'));
    if (window._csrfToken) xhr.setRequestHeader('X-CSRF-Token', window._csrfToken);
    xhr.send(form);
  });
}

async function handleFiles(files) {
  const ext = f => f.name.split('.').pop().toLowerCase();
  const bad = files.filter(f => !KB_TYPES.includes(ext(f))), big = files.filter(f => f.size > 50 * 1048576);
  if (bad.length) toast(`เพิ่มไม่ได้: ${bad.map(f => f.name).join(', ')} (รองรับ PDF, Word, Excel, PowerPoint, CSV, ข้อความ และรูป)`, 'error');
  if (big.length) toast(`ไฟล์ใหญ่เกิน 50 MB: ${big.map(f => f.name).join(', ')}`, 'error');
  files = files.filter(f => !bad.includes(f) && !big.includes(f));
  if (!files.length) return;

  const cat = kbCategory(kb.cat);
  if (cat && KB_MONEY.test(cat.name) && files.some(f => KB_IMAGES.includes(ext(f)))
    && await showConfirm('บันทึกเป็นรายจ่ายแทนไหม', 'รูปนี้อาจเป็นสลิปหรือใบเสร็จ', { confirmText: 'ไปหน้ารายจ่าย', cancelText: 'เก็บเป็นไฟล์' })) return showView('dashboard');

  // ตรวจพื้นที่ Google Drive คงเหลือก่อนอัปโหลดเพื่อเตือนผู้ใช้ล่วงหน้า
  try {
    const dq = state._driveQuota || (typeof loadDriveStorageQuota === 'function' ? await loadDriveStorageQuota(false) : null);
    if (dq && dq.connected && dq.limit_bytes != null) {
      const totalSize = files.reduce((sum, f) => sum + (f.size || 0), 0);
      const rem = Number(dq.remaining_bytes ?? 0);
      const fmt = typeof formatBytesTH === 'function' ? formatBytesTH : (n => `${(n / 1048576).toFixed(1)} MB`);
      if (dq.status === 'full' || (totalSize > 0 && totalSize > rem)) {
        const go = await showConfirm(
          'พื้นที่ Google Drive ไม่พอสำหรับสำรองไฟล์',
          `Google Drive เหลือเพียง ${dq.remaining_human || fmt(rem)} แต่ไฟล์ที่เลือกมีขนาดรวม ${fmt(totalSize)} — ไฟล์ยังนำเข้าคลังความรู้ได้ปกติ แต่จะไม่สามารถสำรองขึ้น Google Drive ได้ (แนะนำให้ลบไฟล์หรือล้างถังขยะใน Drive ก่อน)`,
          { confirmText: 'อัปโหลดเข้าคลังความรู้ต่อ', cancelText: 'ยกเลิก' }
        );
        if (!go) return;
      } else if (dq.status === 'critical' || dq.status === 'warning') {
        toast(dq.warning_message || `พื้นที่ Google Drive ใกล้เต็ม (เหลือ ${dq.remaining_human || fmt(rem)})`, 'warning');
      }
    }
  } catch { /* ข้ามถ้าตรวจโควต้าไม่ได้ */ }

  const form = new FormData(), label = files.length > 1 ? `${files.length} ไฟล์` : files[0].name;
  files.forEach(f => form.append('files', f));
  if (cat) form.append('category_id', cat.id);
  const progress = pct => {
    $('progressLabel').textContent = pct < 100 ? `กำลังส่ง ${label} ${pct}%` : `ส่ง ${label} แล้ว กำลังเตรียมให้ AI อ่าน`;
    $('progressBar').style.width = `${pct}%`;
  };
  progress(0);
  $('uploadProgress').classList.remove('hidden');
  try {
    const { results = [] } = await uploadWithProgress(form, progress);
    const same = results.filter(r => r.status === 'duplicate'), failed = results.filter(r => r.status === 'error');
    if (same.length) toast(`มีไฟล์นี้อยู่แล้ว: ${same.map(r => r.file).join(', ')}`, 'warning');
    if (failed.length) toast(`เพิ่มไม่สำเร็จ: ${failed.map(r => r.error || r.file).join(', ')}`, 'error');
    if (results.length > same.length + failed.length) toast('เพิ่มไฟล์แล้ว AI กำลังอ่าน', 'success');
    await loadFiles();
    loadStatus();
  } catch (e) {
    toast(e.message, 'error');
  }
  $('uploadProgress').classList.add('hidden');
}

// ─── ค้นหา ────────────────────────────────────
// เน้นคำค้น: escape ก่อนเสมอ แล้วค่อยใส่ <mark>
function markTerms(text, query) {
  const terms = query.split(/\s+/).filter(t => t.length > 1).map(t => escHtml(t).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  return terms.length ? escHtml(text).replace(new RegExp(terms.join('|'), 'gi'), '<mark>$&</mark>') : escHtml(text);
}

$('kbSearchInput').oninput = debounce(async () => {
  const q = kb.query = $('kbSearchInput').value.trim();
  if (!q) return renderFileList();
  try {
    const { results = [] } = await apiFetch(`/api/kb/search?q=${encodeURIComponent(q)}`);
    if (q !== kb.query) return;
    fileList.innerHTML = results.map(r => `
      <button type="button" class="ui-row" onclick="openPdfViewer('${_jsq(r.file_id)}', '${_jsq(r.file_name)}')">
        <i data-lucide="${KB_ICONS[r.file_type] || 'file-text'}"></i>
        <span class="grow"><b>${markTerms(r.file_name, q)}</b><small>${markTerms(r.text, q)}</small></span>
      </button>`).join('') || '<p class="ui-empty">ไม่พบไฟล์ที่เกี่ยวข้อง ลองใช้คำอื่น</p>';
    initIcons();
  } catch (e) {
    fileList.innerHTML = `<p class="ui-empty">ค้นหาไม่สำเร็จ: ${escHtml(e.message)}</p>`;
  }
}, 400);

searchInput.oninput = debounce(async () => {
  const q = searchInput.value.trim(), box = $('searchResults');
  if (q.length < 2) return box.replaceChildren();
  try {
    const { results = [] } = await apiFetch(`/api/search/global?q=${encodeURIComponent(q)}`);
    if (q !== searchInput.value.trim()) return;
    box.innerHTML = results.map(r => `
      <button type="button" class="ui-row" onclick="showView('${_jsq((r.link || '#home').replace('#', ''))}')">
        <i data-lucide="${TYPE_ICON[r.type] || 'file'}"></i>
        <span class="grow"><span class="two-lines">${markTerms(r.text || '', q)}</span><small>${escHtml([TYPE_LABEL[r.type], r.author, (r.timestamp || '').slice(0, 16)].filter(Boolean).join(' · '))}</small></span>
      </button>`).join('') || '<p class="ui-empty">ไม่พบข้อมูล ลองใช้คำอื่น</p>';
    initIcons();
  } catch (e) {
    box.innerHTML = `<p class="ui-empty">ค้นหาไม่สำเร็จ: ${escHtml(e.message)}</p>`;
  }
}, 400);

// ─── สรุปด้วย AI ──────────────────────────────
async function generateGlobalSummary() {
  const btn = $('summaryBtn');
  btn.disabled = true;
  btn.textContent = 'กำลังสรุป';
  try {
    const res = await apiSend('/api/summary/generate', 'POST', Object.fromEntries(new FormData($('summaryForm'))));
    $('summaryOutput').innerHTML = markdownToHtml(res.summary);
    $('summaryRefs').textContent = [res.keywords?.length && `คำสำคัญ: ${res.keywords.join(', ')}`, res.refs?.length && `จากไฟล์: ${res.refs.join(', ')}`].filter(Boolean).join(' · ');
    $('summaryResult').classList.remove('hidden');
  } catch (e) {
    if (e.message !== '__billing_handled__') toast(`สรุปไม่สำเร็จ: ${e.message}`, 'error');
  }
  btn.disabled = false;
  btn.textContent = 'สรุปเอกสาร';
}

// ─── แท็บ ─────────────────────────────────────
function switchKBSubTab(tab) {
  document.querySelectorAll('#kbTabs button').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  ['files', 'crawler', 'search', 'summary'].forEach(t => $(`kb-${t}`).classList.toggle('hidden', t !== tab));
  $('addFileBtn').classList.toggle('hidden', tab !== 'files' || !canEditKB());
  if (tab === 'search') searchInput.focus();
}

if (typeof chatAttachBtn !== 'undefined' && typeof chatImageInput !== 'undefined' && chatAttachBtn && chatImageInput) {
  chatAttachBtn.onclick = () => chatImageInput.click();
  chatImageInput.onchange = (e) => {
    const file = e.target.files[0];
    if (file) {
      const reader = new FileReader();
      reader.onload = (event) => {
        state.pendingImage = event.target.result;
        state.pendingMime = file.type;
        chatImageThumbnail.src = state.pendingImage;
        chatImagePreview.classList.remove('hidden');
        initIcons();
      };
      reader.readAsDataURL(file);
    }
  };
}

// ─── เว็บไซต์ที่ AI อ่าน ───────────────────────
async function handleCrawlerPreview(btn) {
  const form = $('crawlForm');
  if (!form.reportValidity()) return;
  btn.disabled = true;
  try {
    const { data } = await apiSend('/api/kb/crawl-preview', 'POST', { url: form.elements.url.value.trim() });
    openInfoModal(data.title || data.url, `
      <small>${(data.word_count || 0).toLocaleString()} คำ · ลิงก์ในเว็บ ${data.internal_links_count || 0} ลิงก์</small>
      <div class="doc-text">${escHtml(data.preview_text || 'ไม่พบข้อความในหน้านี้')}</div>`).classList.add('wide');
  } catch (e) {
    toast(`เปิดเว็บไซต์ไม่ได้: ${e.message}`, 'error');
  }
  btn.disabled = false;
}

async function handleCrawlerIngest() {
  const form = $('crawlForm'), btn = $('crawlBtn'), { url, category_id, department, max_pages } = Object.fromEntries(new FormData(form));
  if (!canEditKB()) return toast('คุณไม่มีสิทธิ์เพิ่มข้อมูลในคลังความรู้', 'error');
  btn.disabled = true;
  btn.textContent = 'AI กำลังอ่านเว็บไซต์';
  try {
    const res = await apiSend('/api/kb/crawl-ingest', 'POST', { url: url.trim(), department, category_id: category_id ? +category_id : null, max_pages: +max_pages, crawl_subpages: max_pages > 1 });
    toast(res.message || 'เพิ่มเว็บไซต์แล้ว', 'success');
    form.elements.url.value = '';
    loadFiles();
  } catch (e) {
    if (e.message !== '__billing_handled__') toast(`เพิ่มเว็บไซต์ไม่สำเร็จ: ${e.message}`, 'error');
  }
  btn.disabled = false;
  btn.textContent = 'เพิ่มเว็บไซต์';
}

function renderWebsites() {
  $('crawledWebsitesList').innerHTML = state.files.filter(isWebFile).map(f => {
    const url = f.url || f.path || '', when = f.crawled_at || f.timestamp;
    return `
      <div class="ui-row">
        <i data-lucide="globe"></i>
        <a class="grow" href="${_safeUrl(url)}" target="_blank" rel="noopener"><b>${escHtml(f.name)}</b><small>${escHtml(url)}</small>${when ? `<small>อ่านล่าสุด ${formatRelativeTime(when)}</small>` : ''}</a>
        ${canEditKB() ? `<button type="button" class="ui-icon" onclick="websiteMenu(this, '${f.file_id}')" title="จัดการเว็บไซต์" aria-label="จัดการ ${escHtml(f.name)}"><i data-lucide="ellipsis"></i></button>` : ''}
      </div>`;
  }).join('') || '<p class="ui-empty">ยังไม่มีเว็บไซต์ ใส่ลิงก์ด้านบนเพื่อเพิ่ม</p>';
  initIcons();
}

function websiteMenu(btn, id) {
  const f = state.files.find(x => x.file_id === id);
  openMenu(btn, [
    ['refresh-cw', 'อ่านข้อมูลใหม่', async () => {
      toast('AI กำลังอ่านเว็บไซต์ใหม่', 'info');
      try {
        const res = await apiSend('/api/kb/crawl-refresh', 'POST', { file_id: id, url: f.url || f.path });
        toast(res.message || 'อ่านข้อมูลใหม่แล้ว', 'success');
        loadFiles();
      } catch (e) {
        toast(`อ่านเว็บไซต์ไม่สำเร็จ: ${e.message}`, 'error');
      }
    }],
    ['trash-2', 'ลบเว็บไซต์', () => deleteFiles([id])],
  ]);
}
