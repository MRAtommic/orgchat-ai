// หน้าสาธารณะ: โหมดสี ปุ่มแสดงรหัสผ่าน และการส่งฟอร์ม
// โหลดใน <head> เพื่อให้โหมดสีถูกตั้งก่อนหน้าแสดง

// กติกาเดียวกับ updateTheme() ใน core.js: localStorage 'theme' เก็บ 'light' หรือ 'dark' · ไม่มีค่า = ตามระบบ
const systemDark = matchMedia('(prefers-color-scheme: dark)');
function updateTheme() {
  const saved = localStorage.getItem('theme');
  const mode = saved === 'light' || saved === 'dark' ? saved : 'auto';
  document.documentElement.classList.toggle('dark', mode === 'dark' || (mode === 'auto' && systemDark.matches));
  document.querySelectorAll('[data-theme-set]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.themeSet === mode)));
}
updateTheme();
systemDark.addEventListener('change', updateTheme);
addEventListener('storage', updateTheme);
addEventListener('DOMContentLoaded', updateTheme);

document.addEventListener('click', e => {
  const theme = e.target.closest('[data-theme-set]');
  if (theme) {
    if (theme.dataset.themeSet === 'auto') localStorage.removeItem('theme');
    else localStorage.setItem('theme', theme.dataset.themeSet);
    updateTheme();
  }
  const eye = e.target.closest('[data-eye]');
  if (eye) {
    const show = eye.getAttribute('aria-pressed') !== 'true';
    eye.parentElement.querySelector('input').type = show ? 'text' : 'password';
    eye.setAttribute('aria-pressed', String(show));
    eye.title = show ? 'ซ่อนรหัสผ่าน' : 'แสดงรหัสผ่าน';
  }
});

const $ = id => document.getElementById(id);
const val = id => $(id).value.trim();

// หยุดการส่งฟอร์ม แสดงข้อความ และพาไปช่องที่ต้องแก้
function fail(message, fieldId) {
  throw Object.assign(new Error(message), { fieldId });
}

async function post(url, body) {
  let res;
  try {
    const { csrf_token } = await (await fetch('/api/csrf-token')).json();
    res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf_token }, body: JSON.stringify(body) });
  } catch {
    fail('เชื่อมต่อไม่ได้ ตรวจสอบอินเทอร์เน็ตแล้วลองใหม่');
  }
  const data = await res.json().catch(() => ({}));
  if (res.status === 429) fail('ลองบ่อยเกินไป รอ 1 นาทีแล้วลองใหม่');
  if (!res.ok || !data.ok) fail(data.message || data.error || 'ทำรายการไม่สำเร็จ ลองใหม่อีกครั้ง');
  return data;
}

// run คืน true เมื่อกำลังไปหน้าอื่น ปุ่มจะค้างสถานะรอไว้
function onSubmit(formId, busy, run) {
  const form = $(formId);
  if (!form) return;
  const btn = form.querySelector('.px-main'), error = form.querySelector('.px-error');
  form.addEventListener('submit', async e => {
    e.preventDefault();
    if (btn.disabled) return;
    const label = btn.textContent;
    error.hidden = true;
    form.querySelectorAll('[aria-invalid]').forEach(el => el.removeAttribute('aria-invalid'));
    btn.disabled = true;
    btn.textContent = busy;
    let leaving = false;
    try {
      leaving = await run();
    } catch (err) {
      error.lastElementChild.textContent = err.message;
      error.hidden = false;
      const field = err.fieldId && $(err.fieldId);
      if (field) { field.setAttribute('aria-invalid', 'true'); field.focus(); }
      else error.scrollIntoView({ block: 'nearest' });
    }
    if (leaving) return;
    btn.disabled = false;
    btn.textContent = label;
  });
}

// เงื่อนไขรหัสผ่านเดียวกับ validate_password_strength() ใน routes/auth.py เรียงตรงกับ <li> ใน password_rules()
const passwordRules = [/.{8}/, /[A-Z]/, /[a-z]/, /[0-9]/, /[!@#$%^&*()_+\-=[\]{};:'",.<>/?\\|]/];
document.addEventListener('input', e => {
  const list = document.querySelector(`[data-rules="${e.target.id}"]`);
  if (list) passwordRules.forEach((rule, i) => list.children[i].classList.toggle('ok', rule.test(e.target.value)));
});
function checkNewPassword(id, confirmId) {
  const missing = passwordRules.findIndex(rule => !rule.test($(id).value));
  if (missing >= 0) fail(`รหัสผ่านยังขาด: ${document.querySelector(`[data-rules="${id}"]`).children[missing].textContent}`, id);
  if ($(id).value !== $(confirmId).value) fail('รหัสผ่านสองช่องไม่ตรงกัน', confirmId);
}
