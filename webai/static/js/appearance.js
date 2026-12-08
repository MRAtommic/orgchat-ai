// การแสดงผลที่ผู้ใช้เลือกเอง: ฟอนต์ ขนาดตัวอักษร สี เสียง การสั่น

const FONTS = ['Prompt', 'Anuphan', 'IBM Plex Sans Thai', 'Noto Sans Thai', 'Kanit', 'Mitr', 'Athiti', 'Bai Jamjuree', 'Chakra Petch', 'Krub', 'K2D', 'Fahkwang', 'Niramit', 'Mali', 'Sarabun', 'Pridi', 'Inter'];
const FONT_SIZE_MAP = { small: ['15px', 'เล็ก'], normal: ['16px', 'ปกติ'], large: ['18px', 'ใหญ่'], xl: ['20px', 'ใหญ่มาก'] };
const ACCENTS = { blue: 'น้ำเงิน', emerald: 'เขียว', amber: 'ส้ม', rose: 'แดง', purple: 'ม่วง' };
const DEFAULT_FONT = 'Prompt';
const _loadedFonts = new Set(['Prompt']); // อยู่ใน fonts.css

let _uiPrefsTimer = null;
let _pendingUIPrefs = {};
function scheduleSyncUIPrefs(changes) {
  Object.assign(_pendingUIPrefs, changes);
  clearTimeout(_uiPrefsTimer);
  _uiPrefsTimer = setTimeout(() => {
    apiFetch('/api/profile/ui-prefs', { method: 'POST', body: JSON.stringify(_pendingUIPrefs) }).catch(e => console.warn('ui-prefs', e));
    _pendingUIPrefs = {};
  }, 500);
}

function setCustomFont(font, save = true, syncServer = true) {
  if (!FONTS.includes(font)) font = DEFAULT_FONT;
  if (!_loadedFonts.has(font)) {
    _loadedFonts.add(font);
    document.head.appendChild(Object.assign(document.createElement('link'), {
      rel: 'stylesheet',
      href: `https://fonts.googleapis.com/css2?family=${font.replace(/ /g, '+')}:wght@400;500;600&display=swap`,
    }));
  }
  const family = `'${font}', 'Prompt', sans-serif`; // Inter ไม่มีตัวอักษรไทย จึงต่อด้วย Prompt
  document.documentElement.style.setProperty('--user-font-family', family);
  document.documentElement.style.setProperty('--num', font === 'Prompt' ? '' : family);
  document.body.style.fontFamily = family;
  if (save) localStorage.setItem('custom_font_family', font);
  if (syncServer) scheduleSyncUIPrefs({ font });
  $('lookFont').value = font;
}

function setCustomFontSize(size, save = true, syncServer = true) {
  if (!FONT_SIZE_MAP[size]) size = 'normal';
  document.documentElement.style.fontSize = FONT_SIZE_MAP[size][0];
  if (save) localStorage.setItem('custom_font_size', size);
  if (syncServer) scheduleSyncUIPrefs({ size });
  $('lookSize').value = size;
}

// สีจริงอยู่ใน page.css (:root[data-accent])
function setCustomAccent(accent, save = true, syncServer = true) {
  if (!ACCENTS[accent]) accent = 'blue'; // ค่าเดิม indigo ก็เป็นสีน้ำเงิน
  document.documentElement.dataset.accent = accent;
  if (save) localStorage.setItem('custom_accent_color', accent);
  if (syncServer) scheduleSyncUIPrefs({ accent });
  const radio = document.querySelector(`#lookAccent [value="${accent}"]`);
  if (radio) radio.checked = true;
}

// ค่าจากเซิร์ฟเวอร์มาก่อน ถ้ายังไม่เคยมีให้ส่งค่าในเครื่องขึ้นไป
function syncUIPrefsFromServer(prefs) {
  if (!prefs) return;
  const { font, size, accent } = prefs;
  if (font || size || accent) {
    if (font) setCustomFont(font, true, false);
    if (size) setCustomFontSize(size, true, false);
    if (accent) setCustomAccent(accent, true, false);
    return;
  }
  const local = { font: localStorage.getItem('custom_font_family'), size: localStorage.getItem('custom_font_size'), accent: localStorage.getItem('custom_accent_color') };
  const known = Object.fromEntries(Object.entries(local).filter(([, v]) => v));
  if (Object.keys(known).length) scheduleSyncUIPrefs(known);
}

function applyLook(save) {
  const get = key => (save ? null : localStorage.getItem(key));
  setCustomFont(get('custom_font_family'), save, save);
  setCustomFontSize(get('custom_font_size'), save, save);
  setCustomAccent(get('custom_accent_color'), save, save);
}
function clearCustomUILocalStorage() {
  ['custom_font_family', 'custom_font_size', 'custom_accent_color'].forEach(k => localStorage.removeItem(k));
  applyLook(false);
}
function resetCustomUISettings() {
  applyLook(true);
  toast('กลับไปใช้ค่าเริ่มต้นแล้ว', 'success');
}

$('lookFont').innerHTML = FONTS.map(f => `<option style="font-family:'${f}'">${f}</option>`).join('');
$('lookSize').innerHTML = Object.entries(FONT_SIZE_MAP).map(([k, [, label]]) => `<option value="${k}">${label}</option>`).join('');
$('lookAccent').innerHTML = Object.entries(ACCENTS).map(([k, label]) =>
  `<label class="ui-check"><input type="radio" name="accent" value="${k}" onchange="setCustomAccent(this.value)"><i data-c="${k}"></i>${label}</label>`).join('');
applyLook(false);

[['soundFxToggle', 'soundEnabled', 'orgchat_sound_fx', () => soundEngine.playSendChime()],
  ['hapticFxToggle', 'hapticEnabled', 'orgchat_haptic_fx', () => soundEngine.triggerHaptic('success')]].forEach(([id, prop, key, demo]) => {
  $(id).checked = soundEngine[prop];
  $(id).onchange = e => {
    soundEngine[prop] = e.target.checked;
    localStorage.setItem(key, e.target.checked);
    if (e.target.checked) demo();
  };
});
