// หน้า LINE (view-line-groups): กลุ่ม ประกาศ การ์ด และการตั้งค่าบอท

const LINE_PANES = { groups: 'lineGroups', broadcast: 'lineSend', flex: 'lineCard', settings: 'lineBot' };
const switchLineSubTab = tab => showPane(LINE_PANES[tab] || 'lineGroups'); // ชื่อเดิมที่ลิงก์เก่ายังใช้

/* ── กลุ่ม ────────────────────────────────────────────────── */

let _lineGroups = [];
let _driveFolders = [];

const groupName = g => g.line_real_name || g.group_name || 'กลุ่มที่ไม่มีชื่อ';

// หัวหน้า: จำนวนกลุ่ม กลุ่มที่ AI ตอบอยู่ และไอดีบอทที่กดเพิ่มเพื่อนได้
// ยังไม่มีกลุ่มไม่ต้องโชว์เลขศูนย์ หน้ากลุ่มบอกเองว่ายังไม่มี
function drawLineStats(n, on) {
  const bot = $('view-line-groups').dataset.bot;
  $('lineStats').innerHTML = (n ? `
    <span><b>${n}</b><small>กลุ่ม</small></span>
    <span><b>${on}</b><small>AI ตอบอยู่</small></span>` : '')
    + (bot ? `<a href="https://line.me/R/ti/p/${encodeURIComponent(bot)}" target="_blank" rel="noopener" title="เพิ่มบอทเป็นเพื่อนใน LINE"><i data-lucide="user-plus"></i><span>${escHtml(bot)}<small>เพิ่มเพื่อน</small></span></a>` : '');
  $('lineStats').classList.toggle('hidden', !n && !bot);
}

async function loadLineGroups() {
  // Non-admin members who only have can_broadcast_line should jump straight to the Broadcast tab
  if (!(state.isAdmin || state.isOrgAdmin || state.isSuperAdmin) && state.canBroadcastLine) {
    if (typeof switchLineSubTab === 'function') switchLineSubTab('broadcast');
    return;
  }
  const folders = apiFetch('/api/google/folders').catch(() => ({}));
  _driveFolders = (await folders).folders || [];
  return fillBox($('lineGroupList'), '/api/org/line/groups', ({ groups = [] }) => {
    _lineGroups = groups;
    $('lineGroupHead').classList.toggle('hidden', !groups.length);
    $('lineGroupCount').textContent = groups.length ? ` (${groups.length})` : '';
    const on = groups.filter(g => g.bot_enabled !== 0).length;
    drawLineStats(groups.length, on);
    $('lineSendTo').textContent = `ส่งถึงทุกคนที่เชื่อม LINE กับ OrgChat${on ? ` และ ${on} กลุ่มที่ AI ตอบอยู่` : ''}`;
    return groups.map((g, i) => {
      const folder = g.default_folder_id && (_driveFolders.find(f => f.id === g.default_folder_id)?.name || g.default_folder_name || 'โฟลเดอร์ที่เลือกไว้');
      const off = g.bot_enabled === 0;
      return `
      <button type="button" class="ui-row ln-group" onclick="openLineGroup(${i})">
        ${personAvatar({ avatar_url: g.line_picture_url, display_name: groupName(g) })}
        <span class="grow"><b>${escHtml(groupName(g))}</b><small><i data-lucide="${folder ? 'folder' : 'folder-search'}"></i>${folder ? `เก็บไฟล์ที่ ${escHtml(folder)}` : 'ถามโฟลเดอร์ทุกครั้งที่มีคนส่งไฟล์'}</small></span>
        <span class="ln-state${off ? '' : ' ok'}">${off ? 'AI ปิดอยู่' : 'AI ตอบอยู่'}</span>
        <i data-lucide="chevron-right"></i>
      </button>`;
    }).join('') || lineIntro();
  });
}

// ยังไม่มีกลุ่ม: บอกว่าเชื่อมแล้วได้อะไร พร้อมตัวอย่างกลุ่มที่ AI ตอบ แล้วเริ่มได้จากปุ่มเดียว
const lineIntro = () => $('lineIntroTpl').innerHTML;

const folderField = (id, name) => `
  <label>โฟลเดอร์เก็บไฟล์ใน Google Drive
    <select name="folder" class="ui-input"><option value="">ถามทุกครั้งที่ส่งไฟล์</option>
      ${id && !_driveFolders.some(f => f.id === id) ? `<option value="${escHtml(id)}" selected>${escHtml(name || 'โฟลเดอร์ที่เลือกไว้')}</option>` : ''}
      ${_driveFolders.map(f => `<option value="${escHtml(f.id)}"${f.id === id ? ' selected' : ''}>${escHtml(f.name)}</option>`).join('')}
    </select></label>`;

const saveLineGroup = (id, f, on) => {
  const folder = f.elements.folder;
  return apiSend(`/api/org/line/groups/${encodeURIComponent(id)}`, 'PUT', {
    group_name: f.elements.name.value.trim(), default_folder_id: folder.value,
    default_folder_name: folder.value ? folder.selectedOptions[0].text : '', bot_enabled: on ? 1 : 0,
  });
};

function openLineGroup(i) {
  const g = _lineGroups[i];
  openFormModal(groupName(g), `
    <label>ชื่อที่แสดงใน OrgChat<input name="name" class="ui-input" value="${escHtml(g.group_name || '')}"></label>
    ${folderField(g.default_folder_id, g.default_folder_name)}
    <label class="ui-check"><input type="checkbox" name="bot"${g.bot_enabled === 0 ? '' : ' checked'}>ให้ AI ตอบในกลุ่มนี้และส่งประกาศเข้ากลุ่ม</label>`,
  async f => {
    await saveLineGroup(g.group_id, f, f.elements.bot.checked);
    toast('บันทึกแล้ว', 'success');
    loadLineGroups();
  }, {
    removeText: 'เลิกเชื่อมกลุ่ม',
    remove: async () => {
      if (!await showConfirm('เลิกเชื่อมกลุ่ม', `AI จะไม่ตอบและไม่เก็บไฟล์จาก ${groupName(g)} อีก`, { type: 'danger', confirmText: 'เลิกเชื่อม' })) return false;
      await apiSend(`/api/org/line/groups/${encodeURIComponent(g.group_id)}`, 'DELETE');
      toast('เลิกเชื่อมกลุ่มแล้ว', 'success');
      loadLineGroups();
    },
  });
}

function openAddLineGroup() {
  const bot = $('view-line-groups').dataset.bot;
  openFormModal('เพิ่มกลุ่ม LINE', `
    <ol class="ui-steps">
      <li>${bot ? `<a class="ui-link" href="https://line.me/R/ti/p/${encodeURIComponent(bot)}" target="_blank" rel="noopener">เพิ่มเพื่อนบอท ${escHtml(bot)}</a> แล้วเชิญเข้ากลุ่ม` : 'เชิญบอทเข้ากลุ่ม'}</li>
      <li>พิมพ์ <b>/groupid</b> ในกลุ่ม</li>
      <li>คัดลอกรหัสที่บอทตอบมาใส่ในช่องนี้</li>
    </ol>
    ${bot ? `<img class="line-qr" src="https://qr-official.line.me/sid/L/${encodeURIComponent(bot.replace('@', ''))}.png" alt="QR เพิ่มเพื่อนบอท" onerror="this.remove()">` : ''}
    <label>รหัสกลุ่ม<input name="id" class="ui-input" required pattern="\\s*[CRU][a-fA-F0-9]{32}\\s*" title="ขึ้นต้นด้วย C ตามด้วยตัวอักษรและตัวเลข 32 ตัว" placeholder="C1234567890abcdef" autocomplete="off"></label>
    <label>ชื่อที่แสดงใน OrgChat<input name="name" class="ui-input" placeholder="เช่น ฝ่ายบัญชี"></label>
    ${folderField('')}`,
  async f => {
    const id = f.elements.id.value.trim();
    await apiSend('/api/org/line/register-group', 'POST', { group_id: id, group_name: f.elements.name.value.trim() });
    if (f.elements.folder.value) await saveLineGroup(id, f, true);
    toast('เพิ่มกลุ่มแล้ว', 'success');
    loadLineGroups();
  }, { ok: 'เพิ่มกลุ่ม' });
}

async function syncLineGroupNames(btn) {
  btn.disabled = true;
  try {
    const { results } = await apiSend('/api/org/line/sync-group-names', 'POST');
    const lost = results.filter(r => !r.ok).length;
    toast(`อัปเดตชื่อ ${results.length - lost} กลุ่มแล้ว${lost ? ` หาไม่พบ ${lost} กลุ่ม` : ''}`, lost ? 'info' : 'success');
    loadLineGroups();
  } catch (e) { toast(e.message, 'error'); }
  btn.disabled = false;
}

/* ── ประกาศ ───────────────────────────────────────────────── */

// ส่งเลย หรือ ตั้งเวลา: ช่องเวลาโผล่เมื่อเลือกตั้งเวลา และปุ่มเปลี่ยนคำตาม
function lineTiming() {
  const f = document.querySelector('#lineSend form').elements, later = f.timing.value === 'later';
  $('lineWhenField').classList.toggle('hidden', !later);
  f.when.required = later;
  if (later) {
    f.when.min = new Date(Date.now() + 6e4 - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 16);
    f.when.focus();
  } else f.when.value = '';
  $('lineSendBtn').lastElementChild.textContent = later ? 'ตั้งเวลาส่ง' : 'ส่งประกาศ';
}

function drawLineNews() {
  const text = document.querySelector('#lineSend form').elements.text.value.trim();
  $('lineNewsText').textContent = text || 'ข้อความของคุณจะแสดงตรงนี้';
  $('lineNewsText').classList.toggle('ln-ph', !text);
}

async function sendLineBroadcast(e) {
  e.preventDefault();
  const form = e.target, btn = form.querySelector('.main');
  const text = form.elements.text.value.trim(), when = form.elements.when.value;
  const ask = when ? `ส่งวันที่ ${new Date(when).toLocaleString('th-TH', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' })}` : 'ทุกคนที่เชื่อม LINE กับองค์กรจะได้รับทันที';
  if (!await showConfirm('ส่งประกาศ', ask, { confirmText: when ? 'ตั้งเวลา' : 'ส่ง' })) return;
  btn.disabled = true;
  try {
    const res = await apiFetch('/api/admin/line/broadcast', { method: 'POST', body: JSON.stringify({ text, schedule_time: when || null }) });
    if (res.success === false) throw new Error(res.error);
    toast(when ? 'ตั้งเวลาแล้ว' : 'กำลังส่งประกาศ', 'success');
    form.reset();
    lineTiming();
    drawLineNews();
    setTimeout(refreshBroadcastHistory, when ? 0 : 2000);
  } catch (err) {
    if (err.message !== '__billing_handled__') toast(err.message, 'error');
  }
  btn.disabled = false;
}

const SEND_STATUS = { success: ['ok', 'ส่งแล้ว'], failed: ['bad', 'ส่งไม่สำเร็จ'], pending: ['warn', 'รอส่ง'] };
const refreshBroadcastHistory = () => {
  drawLineNews();
  return fillBox($('broadcastHistoryList'), '/api/admin/line/broadcast-history', ({ history = [] }) => history.map(h => {
    const [css, label] = SEND_STATUS[String(h.status).toLowerCase()] || ['', escHtml(h.status)];
    // เวลาที่ตั้งไว้เป็นเวลาไทยอยู่แล้ว ต่างจาก timestamp ที่เป็น UTC
    const time = h.scheduled_at ? `ตั้งเวลา ${shortTime(h.scheduled_at.replace(' ', 'T'))}` : shortTime(h.timestamp);
    return `<div class="ui-row ln-sent"><span class="ln-ic ${css}"><i data-lucide="${css === 'warn' ? 'clock' : 'megaphone'}"></i></span><span class="grow"><span class="ln-msg">${escHtml(h.text || h.message)}</span><small>${escHtml(userName(h.username))} · ${time}</small></span><span class="ln-state ${css}">${label}</span></div>`;
  }).join('') || '<p class="ui-empty">ยังไม่เคยส่งประกาศ</p>');
};

/* ── การ์ดข่าวที่ส่งเข้า LINE ─────────────────────────────── */

// [สีหลัก, สีหัวการ์ดประกาศ, พื้นป้าย, ตัวอักษรป้าย, สีหลักโพสต์, สีหัวการ์ดโพสต์]
const CARD_COLORS = {
  น้ำเงิน: ['#2563EB', '#1B2838', '#EFF6FF', '#2563EB', '#7C3AED', '#7C3AED'],
  ม่วง: ['#7C3AED', '#2E1065', '#F5F3FF', '#7C3AED', '#8B5CF6', '#581C87'],
  เขียว: ['#059669', '#064E3B', '#ECFDF5', '#059669', '#10B981', '#047857'],
  ส้ม: ['#D97706', '#451A03', '#FFFBEB', '#D97706', '#F59E0B', '#78350F'],
  แดง: ['#E11D48', '#4C0519', '#FFF1F2', '#E11D48', '#F43F5E', '#881337'],
  ดำ: ['#3B82F6', '#0F172A', '#1E293B', '#60A5FA', '#6366F1', '#18181B'],
};
const CARD_KEYS = ['primary_color', 'header_bg', 'badge_bg', 'badge_color', 'feed_primary_color', 'feed_header_bg'];

async function loadFlexSettings() {
  $('lineCardPresets').innerHTML ||= Object.entries(CARD_COLORS).map(([name, c]) =>
    `<button type="button" onclick="applyFlexPreset('${name}')" style="--a:${c[1]};--b:${c[0]}"><i aria-hidden="true"></i>${name}</button>`).join('');
  try {
    const { settings } = await apiSend('/api/org/flex-settings', 'GET');
    for (const input of $('lineCardForm').elements) if (settings[input.name] != null) input.value = settings[input.name];
    drawLineCard();
  } catch (e) { toast(`เปิดการ์ดไม่ได้: ${e.message}`, 'error'); }
}

function applyFlexPreset(name) {
  if (!name) return;
  CARD_KEYS.forEach((k, i) => { $('lineCardForm').elements[k].value = CARD_COLORS[name][i].toLowerCase(); });
  drawLineCard();
}

function drawLineCard() {
  const f = $('lineCardForm').elements, feed = f.kind.value === 'feed', v = k => f[(feed ? 'feed_' : '') + k].value;
  $('lineCardForm').querySelectorAll('[data-kind]').forEach(b => b.classList.toggle('hidden', b.dataset.kind !== f.kind.value));
  $('lineCardForm').querySelectorAll('.ln-color').forEach(l => { l.querySelector('small').textContent = l.firstElementChild.value.toUpperCase(); });
  const badge = feed ? ['#F5F3FF', v('primary_color'), 'FEED'] : [f.badge_bg.value, f.badge_color.value, 'GENERAL'];
  $('lineCardPreview').innerHTML = `
    <div class="top" style="background:${v('header_bg')}"><span>${escHtml(v('header_icon'))}</span><span><b>${escHtml(v('header_title'))}</b><small>${escHtml(v('header_sub'))}</small></span></div>
    <div>
      <em style="background:${badge[0]};color:${badge[1]}">${badge[2]}</em>
      <b>ประชุมทีมประจำเดือน</b>
      <p>วันศุกร์ 10:00 น. ห้องประชุมใหญ่</p>
      <span class="btn" style="background:${v('primary_color')};color:#fff">ดูรูปภาพขนาดเต็ม</span>
      <span class="btn">${escHtml(f.portal_button_text.value)}</span>
    </div>`;
}

async function saveFlexSettings(e) {
  e.preventDefault();
  const body = Object.fromEntries(new FormData(e.target));
  delete body.kind;
  await doAction('/api/org/flex-settings', 'POST', { ...body, card_style: 'modern' }, 'บันทึกการ์ดแล้ว');
}

async function resetFlexSettings() {
  if (!await showConfirm('กลับไปใช้ค่าเริ่มต้น', 'สีและข้อความบนการ์ดจะกลับเป็นแบบเดิมของ OrgChat', { confirmText: 'ใช้ค่าเริ่มต้น' })) return;
  if (await doAction('/api/org/flex-settings/reset', 'POST', null, 'กลับเป็นค่าเริ่มต้นแล้ว')) loadFlexSettings();
}

/* ── ตั้งค่าบอท ────────────────────────────────────────────── */

let _botKeys = {};
let _linePersona = 'default';

async function openLineSettings() {
  const f = $('lineKeysForm').elements;
  try {
    const [{ config }, keys] = await Promise.all([apiSend('/api/admin/line/settings', 'GET'), apiSend('/api/org/line/channel-config', 'GET')]);
    _botKeys = keys;
    _linePersona = String(config.selected_persona_id || 'default');
    f.bot_id.value = keys.bot_basic_id || '';
    f.token.value = keys.channel_access_token_masked;
    f.secret.value = keys.channel_secret_masked;
    const id = keys.has_custom_keys ? keys.bot_basic_id : $('view-line-groups').dataset.bot;
    $('lineBotKind').textContent = keys.has_custom_keys ? 'ใช้บอทขององค์กร' : 'ใช้บอทกลางของ OrgChat';
    $('lineBotIdText').textContent = id || '';
    $('lineBotFriend').classList.toggle('hidden', !id);
    if (id) $('lineBotFriend').href = `https://line.me/R/ti/p/${encodeURIComponent(id)}`;
    const qr = $('lineBotQr'), qrSrc = id && `https://qr-official.line.me/sid/L/${encodeURIComponent(id.replace('@', ''))}.png`;
    if (qrSrc && qr.getAttribute('src') !== qrSrc) qr.src = qrSrc;
    qr.classList.toggle('hidden', !id || qr.dataset.bad === qrSrc);
    $('btnResetLineBot').classList.toggle('hidden', !keys.has_custom_keys);
    $('lineWebhookUrlText').textContent = `${location.origin}/api/line/webhook`;
  } catch (e) { toast(`เปิดการตั้งค่าไม่ได้: ${e.message}`, 'error'); }
  return loadAdminPersonas();
}

// ช่องที่ไม่ได้แก้ส่งเป็นค่าว่าง เซิร์ฟเวอร์จะใช้ค่าเดิม (ที่แสดงเป็นแบบซ่อนบางส่วน)
const botKeys = f => ({
  channel_access_token: f.token.value === _botKeys.channel_access_token_masked ? '' : f.token.value.trim(),
  channel_secret: f.secret.value === _botKeys.channel_secret_masked ? '' : f.secret.value.trim(),
  bot_basic_id: f.bot_id.value.trim(),
});

// เลือกบุคลิกแล้วบันทึกทันที
async function saveLineSettings(e) {
  e.preventDefault();
  const radios = e.target.elements.persona, id = radios.value;
  try {
    await apiSend('/api/admin/line/settings', 'POST', { selected_persona_id: id });
    _linePersona = id;
    toast('เปลี่ยนบุคลิกแล้ว', 'success');
  } catch (err) {
    toast(err.message, 'error');
    radios.value = _linePersona;
  }
}

async function saveLineKeys(e) {
  e.preventDefault();
  const keys = botKeys(e.target.elements);
  if (!keys.channel_access_token && !keys.channel_secret && keys.bot_basic_id === (_botKeys.bot_basic_id || '')) return toast('ยังไม่ได้แก้อะไร', 'info');
  try {
    await apiSend('/api/org/line/channel-config', 'POST', { ...keys, is_active: 1 });
    toast('บันทึกบอทแล้ว', 'success');
    openLineSettings();
  } catch (err) { toast(err.message, 'error'); }
}

async function testOrgLineConnection(btn) {
  const f = $('lineKeysForm').elements;
  btn.disabled = true;
  try {
    const { bot_info: bot } = await apiSend('/api/org/line/channel-config/test', 'POST', { channel_access_token: botKeys(f).channel_access_token });
    toast(`เชื่อมต่อกับ ${bot.displayName} ได้`, 'success');
    if (!f.bot_id.value) f.bot_id.value = bot.basicId || '';
  } catch (e) { toast(e.message, 'error'); }
  btn.disabled = false;
}

async function resetOrgLineBot() {
  if (!await showConfirm('กลับไปใช้บอทกลาง', 'ระบบจะลบรหัสบอทขององค์กร', { type: 'danger', confirmText: 'ใช้บอทกลาง' })) return;
  if (await doAction('/api/org/line/channel-config', 'DELETE', null, 'ใช้บอทกลางแล้ว')) openLineSettings();
}

/* ── บุคลิกของ AI ─────────────────────────────────────────── */

let _adminPersonas = [];

// เลือกได้ทีละบุคลิก ปุ่มดินสอเปิดแก้ (บุคลิกของระบบเปิดดูได้อย่างเดียว)
const personaRow = (id, avatar, name, about, i) => {
  const look = i != null && _adminPersonas[i].created_by === 'System' && !state.isSuperAdmin ? 'ดู' : 'แก้';
  return `
  <div class="ui-row ln-persona">
    <label class="grow"><input type="radio" name="persona" value="${escHtml(id)}"${id === _linePersona ? ' checked' : ''}>${avatar}
      <span class="ln-pt"><b>${escHtml(name)}</b><small>${escHtml(about)}</small></span><em>ใช้อยู่</em></label>
    ${i == null ? '' : `<button type="button" class="ui-icon" onclick="openPersona(${i})" title="${look}บุคลิก ${escHtml(name)}" aria-label="${look}บุคลิก ${escHtml(name)}"><i data-lucide="${look === 'ดู' ? 'eye' : 'pencil'}"></i></button>`}
  </div>`;
};
const loadAdminPersonas = () => fillBox($('adminPersonaList'), '/api/admin/personas', ({ personas = [] }) => {
  _adminPersonas = personas;
  return personaRow('default', '<span class="ui-avatar ln-default"><i data-lucide="sparkles"></i></span>', 'ค่าเริ่มต้น', 'บุคลิกพื้นฐานของ OrgChat')
    + personas.map((p, i) => personaRow(String(p.id), personAvatar({ avatar_url: p.avatar_url, display_name: p.name }), p.name, p.description || '', i)).join('');
});

function openPersona(i) {
  const p = _adminPersonas[i] || {};
  if (p.created_by === 'System' && !state.isSuperAdmin) {
    openInfoModal(p.name, `<p>${escHtml(p.description || '')}</p><p class="doc-text">${escHtml(p.system_prompt || '')}</p><small>บุคลิกของระบบ แก้ไม่ได้</small>`);
    return;
  }
  const url = `/api/admin/personas${p.id ? `/${p.id}` : ''}`;
  openFormModal(p.id ? p.name : 'เพิ่มบุคลิก', `
    <label>ชื่อ<input name="name" class="ui-input" required value="${escHtml(p.name || '')}" placeholder="เช่น ผู้ช่วยบัญชี"></label>
    <label>คำอธิบายสั้น<input name="description" class="ui-input" value="${escHtml(p.description || '')}"></label>
    <label>AI ต้องทำอะไร และตอบแบบไหน<textarea name="prompt" class="ui-input" rows="7" required>${escHtml(p.system_prompt || '')}</textarea></label>
    <div class="ln-pic">
      <span class="ui-avatar">${p.avatar_url ? `<img src="${_safeUrl(p.avatar_url)}" alt="">` : '<i data-lucide="user"></i>'}</span>
      <span class="grow"><b>รูปโปรไฟล์</b><small>ไม่ใส่ก็ได้</small></span>
      <span class="ln-pic-acts">
        <label class="ui-btn"><input type="file" accept="image/*" class="sr-only" onchange="pickPersonaPic(this)">${p.avatar_url ? 'เปลี่ยนรูป' : 'เลือกรูป'}</label>
        <button type="button" class="ui-link${p.avatar_url ? '' : ' hidden'}" onclick="dropPersonaPic(this)">ลบรูป</button>
      </span>
      <input type="hidden" name="icon" value="${escHtml(p.avatar_url || '')}">
    </div>`,
  async f => {
    const pic = f.querySelector('.ln-pic input[type=file]');
    if (pic._blob) {
      const body = new FormData();
      body.append('file', pic._blob, `persona.${pic._blob.type.split('/')[1]}`);
      const res = await apiFetch('/api/org/upload-logo', { method: 'POST', body });
      if (!res.ok) throw new Error(res.error || 'อัปโหลดรูปไม่สำเร็จ');
      f.elements.icon.value = res.url;
    }
    await apiSend(url, p.id ? 'PUT' : 'POST', Object.fromEntries(new FormData(f)));
    toast('บันทึกแล้ว', 'success');
    openLineSettings();
  }, {
    remove: p.id && (async () => {
      if (!await showConfirm('ลบบุคลิก', p.name, { type: 'danger', confirmText: 'ลบ' })) return false;
      await apiSend(url, 'DELETE');
      toast('ลบแล้ว', 'success');
      openLineSettings();
    }),
  });
}

Object.assign(paneLoaders, { lineGroups: loadLineGroups, lineSend: refreshBroadcastHistory, lineCard: loadFlexSettings, lineBot: openLineSettings });

// รูปบุคลิก: ตัดตรงกลางเป็นสี่เหลี่ยม ย่อเหลือ 256 px แล้วค่อยอัปโหลดตอนกดบันทึก
async function pickPersonaPic(input) {
  const file = input.files[0];
  if (!file) return;
  const box = input.closest('.ln-pic');
  try {
    if (!file.type.startsWith('image/')) throw new Error('ไฟล์นี้ไม่ใช่รูป เลือกไฟล์ PNG หรือ JPG');
    const img = await createImageBitmap(file);
    const side = Math.min(img.width, img.height), canvas = document.createElement('canvas');
    canvas.width = canvas.height = 256;
    canvas.getContext('2d').drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, 256, 256);
    input._blob = await new Promise(r => canvas.toBlob(r, 'image/webp', 0.9));
    box.querySelector('.ui-avatar').innerHTML = `<img src="${URL.createObjectURL(input._blob)}" alt="">`;
    input.parentElement.lastChild.textContent = 'เปลี่ยนรูป';
    box.querySelector('button').classList.remove('hidden');
  } catch (e) {
    toast(e.message.startsWith('ไฟล์') ? e.message : 'เปิดรูปนี้ไม่ได้ ลองรูปอื่น', 'error');
  }
  input.value = '';
}

function dropPersonaPic(btn) {
  const box = btn.closest('.ln-pic'), input = box.querySelector('input[type=file]');
  input._blob = null;
  box.querySelector('[name=icon]').value = '';
  box.querySelector('.ui-avatar').innerHTML = '<i data-lucide="user"></i>';
  input.parentElement.lastChild.textContent = 'เลือกรูป';
  btn.classList.add('hidden');
  initIcons();
}
