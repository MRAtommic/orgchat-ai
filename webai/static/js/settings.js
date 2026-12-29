// หน้าการตั้งค่า: โปรไฟล์ ความปลอดภัย บัญชีที่เชื่อม (การแสดงผลอยู่ใน appearance.js)

/* ── แท็บแบบหลายส่วน: <button data-pane="id ของส่วน"> ─────────── */

const paneLoaders = {}; // { id ของส่วน: ฟังก์ชันโหลดข้อมูลเมื่อเปิด }
function showPane(id) {
  const btn = document.querySelector(`[data-pane="${id}"]`);
  if (!btn) return;
  btn.parentElement.querySelectorAll('[data-pane]').forEach(b => {
    b.classList.toggle('active', b === btn);
    b.setAttribute('aria-pressed', b === btn);
    $(b.dataset.pane).classList.toggle('hidden', b !== btn);
  });
  btn.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  if (paneLoaders[id]) paneLoaders[id]();
}
// เปิดหน้า: โหลดข้อมูลของแท็บที่เลือกค้างไว้
function loadOpenPane(viewId) {
  const btn = document.querySelector(`#${viewId} [data-pane].active`);
  if (btn && paneLoaders[btn.dataset.pane]) paneLoaders[btn.dataset.pane]();
}
document.addEventListener('click', e => {
  const btn = e.target.closest && e.target.closest('[data-pane]');
  if (btn) showPane(btn.dataset.pane);
});

/* ── โปรไฟล์ ──────────────────────────────────────────────── */

const MY_PERMISSIONS = [
  ['can_use_ai', 'คุยกับ AI'],
  ['can_view_kb', 'ดูคลังความรู้และวิกิ'],
  ['can_edit_kb', 'เพิ่มและแก้ไฟล์ในคลังความรู้/วิกิ'],
  ['can_delete_kb', 'ลบไฟล์ในคลังความรู้/วิกิ'],
  ['can_claim_expense', 'ขอเบิกเงินและใบแทนใบเสร็จ'],
  ['can_view_financial', 'การเงิน บัญชี และ Drive เอกสารการเงิน'],
  ['can_manage_sales', 'ใบเสนอราคาและลูกค้า (CRM)'],
  ['can_manage_leave', 'อนุมัติการลา'],
  ['can_view_leave_calendar', 'ดูปฏิทินวันลาของทีม'],
  ['can_manage_attendance', 'ดูและจัดการเวลาเข้างาน'],
  ['can_issue_salary_cert', 'ออกหนังสือรับรองเงินเดือน'],
  ['can_broadcast_line', 'ส่งประกาศทาง LINE'],
  ['can_manage_peak', 'เชื่อมต่อบัญชี PEAK'],
];
let _mySettingsCache = null;
window.invalidateMySettingsCache = () => { _mySettingsCache = null; };

async function loadMySettings(force = false) {
  check2FAStatus();
  if (!_mySettingsCache || force) {
    try {
      _mySettingsCache = await apiSend('/api/user/my-settings', 'GET');
    } catch (e) {
      toast(`เปิดการตั้งค่าไม่ได้: ${e.message}`, 'error');
      return;
    }
    $('myDisplayNameInput').value = _mySettingsCache.display_name || '';
    $('myNotesInput').value = _mySettingsCache.notes || '';
  }
  _renderMySettings(_mySettingsCache);
}

function _renderMySettings(d) {
  const avatar = $('mySettingsAvatar');
  avatar.textContent = (d.display_name || d.username || '?')[0];
  if (d.avatar_url) avatar.innerHTML = `<img src="${_safeUrl(d.avatar_url)}" alt="">`;
  $('mySettingsUsernameLabel').textContent = d.display_name || d.username;
  $('mySettingsHandleLabel').textContent = `@${d.username}`;
  $('myPermissionsList').innerHTML = MY_PERMISSIONS.map(([key, label]) => {
    const can = !!(d[key] || state.isSuperAdmin || state.isOrgOwner);
    return `<div class="ui-row"><span class="grow">${label}</span><span class="ui-tag ${can ? 'ok' : ''}">${can ? 'ใช้ได้' : 'ใช้ไม่ได้'}</span></div>`;
  }).join('');

  const show = (id, on) => $(id).classList.toggle('hidden', !on);
  $('myGoogleStatusText').textContent = d.google_email ? `เชื่อมกับ ${d.google_email}` : 'เข้าสู่ระบบด้วย Google โดยไม่ต้องใช้รหัสผ่าน';
  show('btnMyBindGoogle', !d.google_email);
  show('btnMyUnbindGoogle', d.google_email);
  $('myLineLoginStatusText').textContent = d.line_login_id ? 'เชื่อมแล้ว' : 'กดปุ่ม LINE ที่หน้าเข้าสู่ระบบได้เลย';
  show('btnMyBindLineWeb', !d.line_login_id);
  $('myLineBotStatusText').textContent = d.line_user_id ? 'เชื่อมแล้ว' : 'ข่าวบริษัท เอกสารที่ต้องอนุมัติ และสรุปทุกเช้า';
  show('btnMyBindLine', !d.line_user_id);
  show('btnTestBriefing', d.line_user_id);
  show('btnMyUnbindLine', d.line_user_id || d.line_login_id);
  show('myLineBannerAlert', !d.line_user_id && !d.line_login_id);
}

async function saveMyProfile(e) {
  e.preventDefault();
  const btn = e.target.querySelector('.main');
  const display_name = $('myDisplayNameInput').value.trim(), notes = $('myNotesInput').value;
  btn.disabled = true;
  try {
    const { profile } = await apiSend('/api/profile/update', 'POST', { display_name });
    if (notes !== ((_mySettingsCache && _mySettingsCache.notes) || '')) await apiSend('/api/user/update-notes', 'POST', { notes });
    if (_mySettingsCache) {
      Object.assign(_mySettingsCache, { display_name, notes });
      _renderMySettings(_mySettingsCache);
    }
    applyProfile(profile);
    toast('บันทึกแล้ว', 'success');
  } catch (err) { toast(err.message, 'error'); }
  btn.disabled = false;
}

async function uploadMyAvatar(input) {
  if (!input.files[0]) return;
  const body = new FormData();
  body.append('avatar', input.files[0]);
  input.value = '';
  try {
    const data = await (await fetch('/api/profile/update', { method: 'POST', body })).json();
    if (!data.ok) throw new Error(data.error);
    applyProfile(data.profile);
    if (_mySettingsCache) {
      _mySettingsCache.avatar_url = data.profile.avatar_url;
      _renderMySettings(_mySettingsCache);
    }
    toast('เปลี่ยนรูปแล้ว', 'success');
  } catch (e) { toast(e.message || 'เปลี่ยนรูปไม่สำเร็จ', 'error'); }
}

async function changeMyPassword(e) {
  e.preventDefault();
  try {
    await apiSend('/api/user/change-password', 'POST', { current_password: $('myCurrentPw').value, new_password: $('myNewPw').value.trim() });
    e.target.reset();
    $('myCurrentPw').type = $('myNewPw').type = 'password';
    toast('เปลี่ยนรหัสผ่านแล้ว', 'success');
  } catch (err) { toast(err.message, 'error'); }
}

/* ── บัญชีที่เชื่อม ────────────────────────────────────────── */

async function unbindMyLine() {
  if (!await showConfirm('ยกเลิกการเชื่อมกับ LINE', 'คุณจะไม่ได้รับแจ้งเตือนทาง LINE และเข้าสู่ระบบด้วย LINE ไม่ได้', { type: 'danger', confirmText: 'ยกเลิกการเชื่อม', cancelText: 'ไม่ยกเลิก' })) return;
  try {
    await apiSend('/api/user/unbind-line', 'POST');
    if (_mySettingsCache) {
      Object.assign(_mySettingsCache, { line_user_id: '', line_login_id: '' });
      _renderMySettings(_mySettingsCache);
    }
    toast('ยกเลิกการเชื่อมกับ LINE แล้ว', 'success');
  } catch (e) { toast(e.message, 'error'); }
}

async function unbindMyGoogle() {
  if (!await showConfirm('ยกเลิกการเชื่อมกับ Google', 'คุณจะเข้าสู่ระบบด้วย Google ไม่ได้จนกว่าจะเชื่อมใหม่', { type: 'danger', confirmText: 'ยกเลิกการเชื่อม', cancelText: 'ไม่ยกเลิก' })) return;
  try {
    await apiSend('/api/user/unbind-google', 'POST');
    if (_mySettingsCache) {
      _mySettingsCache.google_email = '';
      _renderMySettings(_mySettingsCache);
    }
    toast('ยกเลิกการเชื่อมกับ Google แล้ว', 'success');
  } catch (e) { toast(e.message, 'error'); }
}

function bindMyGoogleAccount() {
  if (!/\.apps\.googleusercontent\.com$/.test(window.GOOGLE_CLIENT_ID || '')) {
    toast('ระบบยังไม่ได้ตั้งค่า Google แจ้งผู้ดูแลระบบ', 'error');
    return;
  }
  if (!window.google?.accounts?.id) {
    toast('เปิด Google ไม่ได้ ปิดตัวบล็อกโฆษณาแล้วลองใหม่', 'error');
    return;
  }
  let modal;
  google.accounts.id.initialize({
    client_id: window.GOOGLE_CLIENT_ID,
    callback: async res => {
      modal?.remove();
      if (!res?.credential) return;
      try {
        const data = await apiSend('/api/user/bind-google', 'POST', { credential: res.credential });
        if (_mySettingsCache) {
          _mySettingsCache.google_email = data.google_email;
          _renderMySettings(_mySettingsCache);
        }
        toast('เชื่อมกับ Google แล้ว', 'success');
      } catch (e) { toast(e.message, 'error'); }
    },
  });
  google.accounts.id.prompt(n => {
    if (!(n.isNotDisplayed() || n.isSkippedMoment() || n.isDismissedMoment()) || modal) return;
    modal = openInfoModal('เชื่อมกับ Google', '<div class="ui-notice"></div>');
    google.accounts.id.renderButton(modal.querySelector('.ui-notice'), { theme: 'outline', size: 'large', text: 'continue_with', width: 240 });
  });
}

function openUserLineBindModal() {
  $('userDirectLineToken').value = '';
  $('userLineBindModal').classList.remove('hidden');
  $('userDirectLineToken').focus();
}

// รับเฉพาะรหัสที่บอทออกให้ ไม่รับ LINE User ID เพราะจะผูกไอดีของคนอื่นได้
async function submitDirectLineBind() {
  const token = $('userDirectLineToken').value.trim(), btn = $('btnSubmitDirectLine');
  const send = async confirm_move => (await fetch('/api/user/bind-line-direct', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token, confirm_move }) })).json();
  btn.disabled = true;
  try {
    let data = await send(false);
    if (data.needs_confirm) {
      if (!await showConfirm('ย้าย LINE มาที่บัญชีนี้', `LINE นี้เชื่อมกับบัญชี "${data.owner}" อยู่ ถ้าย้ายมา บัญชีนั้นจะเข้าสู่ระบบด้วย LINE นี้ไม่ได้`, { confirmText: 'ย้ายมา' })) return;
      data = await send(true);
    }
    if (!data.ok) throw new Error(data.error || 'เชื่อมไม่สำเร็จ ตรวจรหัสอีกครั้ง');
    $('userLineBindModal').classList.add('hidden');
    toast('เชื่อมกับ LINE แล้ว', 'success');
    if (_mySettingsCache) {
      _mySettingsCache.line_user_id = data.line_user_id || 'linked';
      _renderMySettings(_mySettingsCache);
    }
  } catch (e) {
    toast(e.message, 'error');
  } finally { btn.disabled = false; }
}

async function testMorningBriefing() {
  const btn = $('btnTestBriefing');
  btn.disabled = true;
  try {
    await apiSend('/api/admin/briefing/trigger', 'POST');
    toast('ส่งสรุปเข้า LINE แล้ว', 'success');
  } catch (e) { toast(e.message === 'internal_error' ? 'ส่งไม่สำเร็จ ลองใหม่อีกครั้ง' : e.message, 'error'); }
  btn.disabled = false;
}

/* ── ยืนยันตัวตนสองชั้น ────────────────────────────────────── */

let currentPreAuthToken = null;

async function check2FAStatus() {
  if (!state.user) return;
  try {
    const data = await apiSend('/api/2fa/status', 'GET');
    $('totpStatusBadge').textContent = !data.enabled ? 'ถามรหัสอีกครั้งทุกครั้งที่เข้าสู่ระบบ'
      : data.type === 'email' ? 'เปิดอยู่ รับรหัสทางอีเมล' : 'เปิดอยู่ ใช้รหัสจากแอปยืนยันตัวตน';
    $('totpOn').classList.toggle('hidden', data.enabled);
    $('totpOff').classList.toggle('hidden', !data.enabled);
  } catch (e) { console.warn('2FA status', e); }
}

async function start2FASetup() {
  let data;
  try { data = await apiSend('/api/2fa/setup', 'POST'); } catch (e) { toast(e.message, 'error'); return; }
  const form = openFormModal('ยืนยันตัวตนสองชั้น', `
    <div class="ui-tabs">
      <button type="button" class="active" data-pane="tfaApp">แอปยืนยันตัวตน</button>
      <button type="button" data-pane="tfaEmail">อีเมล</button>
    </div>
    <div id="tfaApp" class="ui-stack">
      <p>สแกนด้วย Google Authenticator หรือ Microsoft Authenticator</p>
      <img class="qr" src="${data.qr_code}" alt="QR สำหรับแอปยืนยันตัวตน">
      <small>สแกนไม่ได้ ให้พิมพ์รหัสนี้ในแอป: <b>${escHtml(data.secret)}</b></small>
    </div>
    <div id="tfaEmail" class="ui-stack hidden">
      ${data.email ? `<p>ส่งรหัสไปที่ ${escHtml(data.email)}</p><div><button type="button" class="ui-btn" onclick="send2FAEmailOTP()">ส่งรหัส</button></div>`
        : '<p>บัญชีของคุณยังไม่มีอีเมล ใช้แอปยืนยันตัวตนแทน</p>'}
    </div>
    <label>รหัส 6 หลัก<input class="ui-input" name="code" required maxlength="6" inputmode="numeric" autocomplete="one-time-code"></label>`,
  async f => {
    const type = $('tfaEmail').classList.contains('hidden') ? 'authenticator' : 'email';
    const res = await apiSend('/api/2fa/enable', 'POST', { code: f.elements.code.value.trim(), type });
    check2FAStatus();
    toast('เปิดยืนยันตัวตนสองชั้นแล้ว', 'success');
    if (res.backup_codes?.length) {
      openInfoModal('เก็บรหัสสำรองไว้', `<p>ถ้ามือถือหายหรือเปิดอีเมลไม่ได้ ใช้รหัสเหล่านี้เข้าสู่ระบบ ใช้ได้รหัสละครั้ง และจะไม่แสดงอีก</p>
        <div class="codes">${res.backup_codes.map(c => `<code>${escHtml(c)}</code>`).join('')}</div>
        <button type="button" class="ui-btn" onclick="navigator.clipboard.writeText([...this.previousElementSibling.children].map(c => c.textContent).join('\\n')).then(() => toast('คัดลอกแล้ว', 'success'))">คัดลอกทั้งหมด</button>`);
    }
  }, { ok: 'เปิดใช้' });
  form.elements.code.focus();
  return form;
}

function disable2FA() {
  openFormModal('ปิดยืนยันตัวตนสองชั้น', `
    <label>รหัสผ่าน<input type="password" class="ui-input" name="password" autocomplete="current-password"></label>
    <label>รหัสจากแอปยืนยันตัวตน<input class="ui-input" name="code" autocomplete="one-time-code"><small>กรอกเฉพาะบัญชีที่ไม่มีรหัสผ่าน เช่น เข้าด้วย Google หรือ LINE</small></label>`,
  async f => {
    await apiSend('/api/2fa/disable', 'POST', { password: f.elements.password.value, code: f.elements.code.value });
    check2FAStatus();
    toast('ปิดยืนยันตัวตนสองชั้นแล้ว', 'success');
  }, { ok: 'ปิดใช้' });
}

async function send2FAEmailOTP(isLoginVerify = false) {
  const btn = $('btnVerifyResendEmailOTP'), label = $('btnVerifyResendEmailOTPLabel'), err = $('totpVerifyError');
  if (isLoginVerify) btn.disabled = true;
  try {
    const res = await fetch('/api/2fa/send-email-otp', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(isLoginVerify ? { pre_auth_token: currentPreAuthToken } : {}) });
    const data = await res.json().catch(() => ({}));
    if (!data.ok) throw new Error(data.error || 'ส่งรหัสไม่สำเร็จ');
    if (!isLoginVerify) { toast('ส่งรหัสไปที่อีเมลแล้ว', 'success'); return; }
    err.classList.add('hidden');
    $('totpVerifyHint').textContent = 'ส่งรหัสไปที่อีเมลแล้ว รหัสใช้ได้ 5 นาที';
    $('totpVerifyCodeInput').focus();
    let left = 30;
    const tick = () => {
      label.textContent = left > 0 ? `ส่งรหัสอีกครั้งได้ใน ${left} วินาที` : 'ส่งรหัสอีกครั้ง';
      if (left-- > 0) setTimeout(tick, 1000); else btn.disabled = false;
    };
    tick();
  } catch (e) {
    if (!isLoginVerify) { toast(e.message, 'error'); return; }
    err.textContent = e.message;
    err.classList.remove('hidden');
    btn.disabled = false;
  }
}

// หน้าเข้าสู่ระบบเรียกเมื่อบัญชีเปิดยืนยันตัวตนสองชั้น
function handle2FAChallenge(preAuthToken, totpType, { hasEmail, emailMasked } = {}) {
  currentPreAuthToken = preAuthToken;
  const byEmail = totpType === 'email';
  $('totpVerifyCodeInput').value = '';
  $('totpVerifyError').classList.add('hidden');
  $('totpVerifyHint').textContent = byEmail ? 'กำลังส่งรหัสไปที่อีเมลของคุณ' : 'กรอกรหัส 6 หลักจากแอปยืนยันตัวตน หรือรหัสสำรอง';
  $('btnSendVerifyEmailOTPContainer').classList.toggle('hidden', !byEmail && !hasEmail);
  $('btnVerifyResendEmailOTPLabel').textContent = `ส่งรหัสไปที่อีเมล ${emailMasked || ''}`;
  document.body.append($('totpVerifyModal')); // ให้อยู่เหนือหน้าเข้าสู่ระบบ
  $('totpVerifyModal').classList.remove('hidden');
  $('totpVerifyCodeInput').focus();
  if (byEmail) send2FAEmailOTP(true);
}

async function submit2FAVerify() {
  const err = $('totpVerifyError');
  try {
    const res = await fetch('/api/2fa/verify', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pre_auth_token: currentPreAuthToken, code: $('totpVerifyCodeInput').value.trim() }) });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || 'รหัสไม่ถูกต้อง');
    location.reload();
  } catch (e) {
    err.textContent = e.message;
    err.classList.remove('hidden');
  }
}

function cancel2FAVerify() {
  currentPreAuthToken = null;
  $('totpVerifyModal').classList.add('hidden');
}
