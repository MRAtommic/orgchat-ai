// --- OrgChat AI: CORE Module ---

console.log("static/app.js starting...");

// ─── State ───────────────────────────────────
const state = {
  history: [],          // [{role:'user'|'bot', text}]
  sending: false,
  apiKeySet: false,
  calendar: {
    viewDate: new Date(),
    schedules: [],
    searchQuery: '',
    categoryFilter: 'all'
  },

  groupChat: {
    messages: [],
    lastId: 0,
    isOpen: false,
    pollInterval: null,
    pendingFiles: [],
    unreadCounts: { rooms: {}, dms: {} },
    replyTo: null
  },
  feedPollInterval: null,
  currentChat: { type: null, id: null, name: null },
  chatList: { rooms: [], contacts: [] },
  isAdmin: false,
  isSuperAdmin: false,
  canViewKB: false,
  canEditKB: false,
  canDeleteKB: false,
  canViewFinancial: false,
  canManageLeave: false,
  canBroadcastLine: false,
  canManagePeak: false,
  canUseAI: true,
  canClaimExpense: true,
  hasOrg: false,
  orgId: null,
  isOrgAdmin: false,

  kbCategories: [],
  allUsers: [],
  appSettings: {},
  personas: [],
  activePersona: null,
  postViews: {},
  lastRendered: { chatList: '', messages: '', unread: '', sidebar: '' },
  theme: localStorage.getItem('theme') || 'auto',
  sidebarSearch: '',
  onlineUsers: [],      // List of usernames
  serverOffset: 0,      // ms offset (server - client)
  drive: {
    currentFolderId: 'root',
    history: [], // [{id, name}]
    isLoading: false
  }
};

// ─── DOM Refs ────────────────────────────────
let editingScheduleId = null;

const $ = (id) => {
  const el = document.getElementById(id);
  // if (!el) console.warn(`Element with ID "${id}" not found.`);
  return el;
};
window.$ = $;

// Persona Refs
const apiModal = $('apiModal');

const apiKeyInput = $('apiKeyInput');


const saveApiKeyBtn = $('saveApiKeyBtn');

const loginPasswordToggle = $('loginPasswordToggle');

const changeKeyBtn = $('changeKeyBtn');

const navSidebar = $('navSidebar');

const progressBar = $('progressBar');

const progressLabel = $('progressLabel');


const sendBtn = $('sendBtn');

const statusBadge = $('statusBadge');

const suggestions = $('suggestions');

const searchInput = $('searchInput');

const searchResults = $('searchResults');

const exportBtn = $('exportBtn');


// Theme Toggle listener (Consolidated below in Theme Management)


let currentCsvHeaders = [];

// Text Editor Refs
// Helper: Format relative time (Messenger-style)
function parseServerDate(isoStr) {
  if (!isoStr) return new Date();
  let dStr = isoStr.includes(' ') && !isoStr.includes('T') ? isoStr.replace(' ', 'T') : isoStr;
  if (!dStr.includes('Z') && !dStr.includes('+')) {
    dStr += 'Z';
  }
  const d = new Date(dStr);
  return isNaN(d.getTime()) ? new Date(isoStr) : d;
}

function formatRelativeTime(isoStr) {
  if (!isoStr) return '';
  try {
    const date = parseServerDate(isoStr);
    const now = new Date(Date.now() + (state.serverOffset || 0));
    const diffInSeconds = Math.floor((now - date) / 1000);

    if (diffInSeconds < 60) return 'เมื่อครู่';
    if (diffInSeconds < 3600) return `${Math.floor(diffInSeconds / 60)} นาทีที่แล้ว`;
    if (diffInSeconds < 86400) return `${Math.floor(diffInSeconds / 3600)} ชม. ที่แล้ว`;
    if (diffInSeconds < 604800) return `${Math.floor(diffInSeconds / 86400)} วันที่แล้ว`;

    return date.toLocaleDateString('th-TH', { day: 'numeric', month: 'short' });
  } catch (e) {
    return isoStr;
  }
}

const createGroupModal = $('createGroupModal');

const memberSelectList = $('memberSelectList');

const confirmCreateGroup = $('confirmCreateGroup');

const newGroupName = $('newGroupName');

const openCreateGroupModal = $('openCreateGroupModal');

const editGroupBtn = $('editGroupBtn');

const editGroupModal = $('editGroupModal');

const editGroupName = $('editGroupName');

const groupAvatarPreview = $('groupAvatarPreview');

const confirmEditGroup = $('confirmEditGroup');

const videoCallBtn = $('videoCallBtn');

const incomingCallModal = $('incomingCallModal');

const callerName = $('callerName');

const callerAvatar = $('callerAvatar');

const acceptCallBtn = $('acceptCallBtn');

const rejectCallBtn = $('rejectCallBtn');

const activeCallModal = $('activeCallModal');

const remoteVideo = $('remoteVideo');

const remoteAudio = $('remoteAudio');

const localVideo = $('localVideo');

const localVideoContainer = $('localVideoContainer');

const remoteAvatarFallback = $('remoteAvatarFallback');

const activeCallName = $('activeCallName');

const callDuration = $('callDuration');

const toggleMicBtn = $('toggleMicBtn');

const micIcon = $('micIcon');

const toggleCamBtn = $('toggleCamBtn');

const camIcon = $('camIcon');

const shareScreenBtn = $('shareScreenBtn');

const endCallBtn = $('endCallBtn');

// Mobile Navigation Refs
const mobileMenuBtn = $('mobileMenuBtn');

const sidebarOverlay = $('sidebarOverlay');

let myChart = null;

let currentVizData = [];

let currentVizType = 'bar';

let currentVizHeaders = [];

// Calendar Refs
const calendarMonth = $('calendarMonth');

const calendarGrid = $('calendarGrid');

const upcomingSchedules = $('upcomingSchedules');

const addScheduleBtn = $('addScheduleBtn');

const archivePastSchedulesBtn = $('archivePastSchedulesBtn');

const scheduleModal = $('scheduleModal');

const closeScheduleModal = $('closeScheduleModal');

const saveScheduleBtn = $('saveScheduleBtn');

const prevMonthBtn = $('prevMonth');

const nextMonthBtn = $('nextMonth');

const scheduleTitleInput = $('scheduleTitle');

const scheduleDateInput = $('scheduleDate');

const scheduleDescInput = $('scheduleDesc');

const scheduleTimeInput = $('scheduleTime');

const scheduleStatusInput = $('scheduleStatus');

const realtimeClock = $('realtimeClock');

// Social Feed Refs
const postInput = $('postInput');

const submitPostBtn = $('submitPostBtn');

const feedPosts = $('feedPosts');

const linkInputContainer = $('linkInputContainer');

const postLink = $('postLink');

const locationInputContainer = $('locationInputContainer');

const postLocationName = $('postLocationName');

const postLatitude = $('postLatitude');

const postLongitude = $('postLongitude');

const postAttachmentPreview = $('postAttachmentPreview');

// Daily Digest Refs
const dailyDigest = $('dailyDigest');

const digestContent = $('digestContent');

const refreshDigestBtn = $('refreshDigestBtn');

// Edit Post Modal Refs
const editPostModal = $('editPostModal');

const editPostInput = $('editPostInput');

const editPostLink = $('editPostLink');

const saveEditPostBtn = $('saveEditPostBtn');

const closeEditPostModal = $('closeEditPostModal');

let currentEditingPostId = null;

// Login Refs
const loginOverlay = $('loginOverlay');

const loginUsername = $('loginUsername');

const loginPassword = $('loginPassword');

const loginBtn = $('loginBtn');

const loginError = $('loginError');

const logoutBtn = $('logoutBtn');

const sidebarDisplayName = $('sidebarDisplayName');

// AI Productivity Refs

// ─── Lucide Init ──────────────────────────────
function initIcons() {
  try {
    if (typeof lucide !== 'undefined') {
      lucide.createIcons();
    }
  } catch (e) {
    console.warn('Lucide icons failed to init:', e);
  }
}

// ─── Toast ───────────────────────────────────
// ฐานข้อมูลเก็บเวลาเป็น UTC แบบไม่ระบุโซน ("2026-12-04 02:47:35") จึงต้องบอกเบราว์เซอร์ว่าเป็น UTC
function serverDate(ts) {
  return new Date(/^\d{4}-\d\d-\d\d \d\d:\d\d(:\d\d)?(\.\d+)?$/.test(ts) ? ts.replace(' ', 'T') + 'Z' : ts);
}

const _TOAST_ICONS = {
  success: '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><path d="m9 11 3 3L22 4"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
  warning: '<circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/>'
};

function toast(msg, type = 'info') {
  let container = document.querySelector('.toast-container');
  if (!container) {
    container = document.createElement('div');
    container.className = 'toast-container';
    container.setAttribute('role', 'status');
    document.body.appendChild(container);
  }
  const el = document.createElement('div');
  el.className = `app-toast ${type}`;
  el.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${_TOAST_ICONS[type] || _TOAST_ICONS[type === 'error' || type === 'danger' ? 'warning' : 'info']}</svg>`;
  // ไอคอนบอกประเภทแล้ว จึงตัดอีโมจินำหน้าข้อความออก
  el.append(String(msg ?? '').replace(/^[\p{Extended_Pictographic}\uFE0F\s]+/u, ''));
  el.onclick = () => el.remove();
  container.appendChild(el);
  setTimeout(() => el.remove(), 4500);
}

function hideGlobalLoading() {
  const overlay = $('globalLoadingOverlay');
  if (overlay) overlay.classList.add('hidden');
}

// ─── API Helpers ──────────────────────────────
// ── GET ที่ซ้ำกันและกำลังโหลดอยู่ → ใช้คำขอเดียวร่วมกัน (เปิดหน้าแรกเดิมยิง API ซ้ำ 2 รอบหลายตัว)
const _apiInflight = new Map();
function apiFetch(url, options = {}) {
  const method = String(options.method || 'GET').toUpperCase();
  if (method !== 'GET' || options.body || options.signal || typeof url !== 'string') return _apiFetchRaw(url, options);
  let p = _apiInflight.get(url);
  if (!p) {
    p = _apiFetchRaw(url, options).finally(() => _apiInflight.delete(url));
    _apiInflight.set(url, p);
  }
  return p.then(r => {
    if (r && typeof r === 'object' && typeof structuredClone === 'function') { try { return structuredClone(r); } catch (e) { } }
    return r;
  });
}

// GET แบบจำผลสั้นๆ สำหรับข้อมูล "อ่านอย่างเดียว" ของหน้าแรก (สรุปประจำวัน/ประกาศ/แดชบอร์ด) ที่ถูกโหลดซ้ำจากโค้ดสองทาง
const _apiGetCacheStore = new Map();
function apiGetCached(url, ttlMs = 15000) {
  const e = _apiGetCacheStore.get(url);
  if (e && Date.now() - e.t < ttlMs) return e.p.then(r => (r && typeof r === 'object' && typeof structuredClone === 'function') ? structuredClone(r) : r);
  const p = apiFetch(url);
  _apiGetCacheStore.set(url, { t: Date.now(), p });
  p.catch(() => _apiGetCacheStore.delete(url));
  return p;
}
window.apiGetCached = apiGetCached;

// fetch แบบจำผลลัพธ์ชั่วคราว (ใช้กับข้อมูลภายนอกที่เปลี่ยนช้า เช่น สภาพอากาศ) — คืน Response ที่ clone แล้ว
const _cachedFetchStore = new Map();
function cachedFetch(url, ttlMs = 600000) {
  const now = Date.now();
  let e = _cachedFetchStore.get(url);
  if (!e || now - e.t > ttlMs) {
    e = { t: now, p: fetch(url) };
    e.p.then(r => { if (!r.ok) _cachedFetchStore.delete(url); }, () => _cachedFetchStore.delete(url));
    _cachedFetchStore.set(url, e);
  }
  return e.p.then(r => r.clone());
}

async function _apiFetchRaw(url, options = {}) {
  // Ensure Content-Type is set for POST/PUT/PATCH if body is present, UNLESS it's FormData.
  if (options.body && !(options.body instanceof FormData)) {
    if (!options.headers) {
      options.headers = { 'Content-Type': 'application/json' };
    } else if (!options.headers['Content-Type']) {
      options.headers['Content-Type'] = 'application/json';
    }
  }

  const controller = new AbortController();
  const timeoutMs = options._timeout || 30000;
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  delete options._timeout;
  let res;
  try {
    res = await fetch(url, { ...options, signal: controller.signal });
  } catch (err) {
    clearTimeout(timer);
    if (err.name === 'AbortError') throw new Error('คำขอใช้เวลานานเกินไป กรุณาลองใหม่อีกครั้ง');
    throw err;
  }
  clearTimeout(timer);

  if (!res.ok) {
    const text = await res.text();
    let errData = null;
    try { errData = JSON.parse(text); } catch (e) { }
    // 401 จาก /api/login คือ "รหัสผ่านผิด" ไม่ใช่ "เซสชันหมดอายุ" ให้ส่งข้อความจากเซิร์ฟเวอร์ต่อไปแสดงที่หน้าล็อกอิน
    if (res.status === 401 && !String(url).startsWith('/api/login')) {
      if (!window._sessionExpired) {
        window._sessionExpired = true;
        // U0-2: Only show session expired toast if the user was actually logged in previously
        const wasLoggedIn = Boolean(
          window._userAuthed ||
          (typeof state !== 'undefined' && state && state.user) ||
          localStorage.getItem('orgchat_was_logged_in') === '1'
        );
        if (wasLoggedIn && !options.skipAuthToast && url !== '/api/me' && typeof toast === 'function') {
          toast('เซสชันหมดอายุแล้ว กรุณาเข้าสู่ระบบใหม่เพื่อใช้งานต่อค่ะ', 'error');
        }
        const loginOverlay = document.getElementById('loginOverlay');
        if (loginOverlay) {
          loginOverlay.classList.remove('hidden');
          loginOverlay.classList.add('flex', 'items-center', 'justify-center');
        }
      }
      throw new Error('Unauthorized');
    }
    if (res.status === 403 && errData && (errData.error === 'upgrade_required' || errData.error === 'usage_limit_reached' || errData.error === 'feature_not_available')) {
      if (typeof showUpgradePrompt === 'function') showUpgradePrompt(errData);
      throw new Error('__billing_handled__');
    }
    const errorMsg = (errData && errData.error) || text || res.statusText;
    throw new Error(errorMsg);
  }
  return await res.json();
}

// ─── AI Persona Logic ──────────────────────
async function loadPersonas() {
  try {
    const data = await apiFetch('/api/personas');
    if (data.ok) {
      state.personas = data.personas;
      renderPersonas();
    }
  } catch (e) {
    console.error('Failed to load personas:', e);
  }
}


// ─── Seen Receipts ──────────────────────────
async function recordPostView(pid) {
  if (state.postViews[pid]) return; // Already recorded in this session check
  try {
    await apiFetch(`/api/posts/${pid}/view`, { method: 'POST' });
    state.postViews[pid] = true;
  } catch (e) { }
}

const postViewObserver = new IntersectionObserver((entries) => {
  entries.forEach(entry => {
    if (entry.isIntersecting) {
      const pid = entry.target.dataset.postId;
      if (pid) recordPostView(pid);
    }
  });
}, { threshold: 0.5 });

function renderLeaderboard(topPosters) {
  const el = $('analyticsLeaderboard');
  if (!el) return;
  if (!topPosters.length) {
    el.innerHTML = '<div class="text-center py-6 text-surface-400 text-xs">ยังไม่มีข้อมูล</div>';
    return;
  }
  const medals = ['🥇', '🥈', '🥉', '4️⃣', '5️⃣'];
  el.innerHTML = topPosters.map((p, i) => `
    <div class="flex items-center justify-between px-4 py-3 rounded-2xl ${i === 0 ? 'bg-gradient-to-r from-amber-50 to-orange-50 dark:from-amber-900/20 dark:to-orange-900/20 border border-amber-200 dark:border-amber-800' : 'bg-surface-50 dark:bg-surface-800/50'} hover:scale-[1.01] transition-transform">
      <div class="flex items-center gap-3">
        <span class="text-xl w-8 text-center">${medals[i] || (i + 1)}</span>
        <div class="w-8 h-8 rounded-full bg-brand-100 dark:bg-brand-900/30 flex items-center justify-center text-brand-600 font-black text-xs shadow-sm">
          ${p.user ? p.user[0].toUpperCase() : '?'}
        </div>
        <span class="text-[11px] font-black text-surface-900 dark:text-white">${p.user}</span>
      </div>
      <div class="flex items-center gap-2">
        <div class="h-2 rounded-full bg-brand-500" style="width: ${Math.max(20, (p.count / (topPosters[0]?.count || 1)) * 80)}px; opacity: ${0.4 + (0.6 * p.count / (topPosters[0]?.count || 1))}"></div>
        <span class="text-[10px] font-black text-brand-600 dark:text-brand-400 w-8 text-right">${p.count}</span>
      </div>
    </div>
  `).join('');
}

function deleteOrgLogo() {
  resetOrgLogoUI();
  toast('ลบโลโก้เรียบร้อย กดบันทึกเพื่อบันทึกการเปลี่ยนแปลง', 'info');
}

function deleteOrgSig() {
  resetOrgSigUI();
  toast('ลบลายเซ็นเรียบร้อย กดบันทึกเพื่อบันทึกการเปลี่ยนแปลง', 'info');
}

// ─── Smart Dashboard Logic ─────────────────


/** 🌦️ Weather Integration (Open-Meteo) ───────────────────────── */
async function fetchWeather() {
  const currentTempEl = $('currentTemp');
  const weatherCondEl = $('weatherCondition');
  const rainChanceEl = $('rainChance');
  const dashFeelsLike = $('dashFeelsLike');
  const dashHumidity = $('dashHumidity');
  const dashUV = $('dashUV');
  const dashPM25 = $('dashPM25');
  const mainWeatherIcon = $('mainWeatherIcon');

  if (!currentTempEl) return;

  try {
    // Bangkok: Lat 13.75, Lon 100.51
    const weatherUrl = `https://api.open-meteo.com/v1/forecast?latitude=13.75&longitude=100.51&current=temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,uv_index&hourly=temperature_2m,precipitation_probability,weather_code,uv_index&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max&timezone=Asia%2FBangkok&forecast_days=7`;
    const aqUrl = `https://air-quality-api.open-meteo.com/v1/air-quality?latitude=13.75&longitude=100.51&current=pm2_5&timezone=Asia%2FBangkok`;

    const [weatherRes, aqRes] = await Promise.all([cachedFetch(weatherUrl), cachedFetch(aqUrl)]);
    const weatherData = await weatherRes.json();
    const aqData = await aqRes.json();

    if (weatherData.current) {
      state.weather = weatherData; // Save to global state
      state.airQuality = aqData;

      const temp = Math.round(weatherData.current.temperature_2m);
      const feelsLike = Math.round(weatherData.current.apparent_temperature);
      const humidity = weatherData.current.relative_humidity_2m;
      const wCode = weatherData.current.weather_code;
      const uv = weatherData.current.uv_index;
      const pm25 = aqData?.current?.pm2_5;

      // Update UI
      currentTempEl.textContent = `${temp}°C`;
      if (dashFeelsLike) dashFeelsLike.textContent = `${feelsLike}°C`;
      if (dashHumidity) dashHumidity.textContent = `${humidity}%`;
      if (dashUV) {
        dashUV.textContent = uv != null ? uv.toFixed(1) : '--';
        dashUV.className = `text-sm font-black ${uv > 6 ? 'text-rose-500' : uv > 3 ? 'text-amber-500' : 'text-emerald-500'}`;
      }
      if (dashPM25) {
        if (pm25 != null && !isNaN(pm25)) {
          dashPM25.textContent = Number(pm25).toFixed(1);
          dashPM25.className = `text-sm font-black ${pm25 > 50 ? 'text-rose-500' : pm25 > 25 ? 'text-amber-500' : 'text-emerald-500'}`;
        } else {
          dashPM25.textContent = '--';
        }
      }

      // Translate WMO Code
      const condition = translateWMO(wCode);
      let conditionText = condition.text;
      if (weatherData.current.precipitation > 0) {
        conditionText = `ขณะนี้มีฝน (${weatherData.current.precipitation} มม.)`;
      }
      weatherCondEl.textContent = conditionText;

      // Update Rain Chance (from first hour of forecast)
      const rainChance = weatherData.hourly.precipitation_probability[new Date().getHours()];
      rainChanceEl.innerHTML = `<i data-lucide="droplets" class="w-3 h-3"></i> โอกาสฝน ${rainChance}%`;

      // Update Icon
      if (mainWeatherIcon) {
        mainWeatherIcon.setAttribute('data-lucide', condition.icon);
        lucide.createIcons();
      }

      // Update Last Updated Time
      const lastUpdateEl = $('weatherLastUpdate');
      if (lastUpdateEl) {
        const now = new Date();
        lastUpdateEl.textContent = now.getHours().toString().padStart(2, '0') + ':' + now.getMinutes().toString().padStart(2, '0');
      }
    }
  } catch (err) {
    console.error('Weather Fetch Error:', err);
    if (weatherCondEl) weatherCondEl.textContent = 'ไม่สามารถโหลดสภาพอากาศได้';
  }
}

function translateWMO(code) {
  const mapping = {
    0: { text: 'ท้องฟ้าแจ่มใส', icon: 'sun' },
    1: { text: 'ท้องฟ้าโปร่ง', icon: 'cloud-sun' },
    2: { text: 'มีเมฆบางส่วน', icon: 'cloud-sun' },
    3: { text: 'เมฆมาก', icon: 'cloud' },
    45: { text: 'หมอกลง', icon: 'cloud-fog' },
    48: { text: 'หมอกน้ำค้างแข็ง', icon: 'cloud-fog' },
    51: { text: 'ฝนปรอยๆ', icon: 'cloud-drizzle' },
    53: { text: 'ฝนปรอยๆ', icon: 'cloud-drizzle' },
    55: { text: 'ฝนปรอยๆ หนาแน่น', icon: 'cloud-drizzle' },
    61: { text: 'ฝนตกเล็กน้อย', icon: 'cloud-rain' },
    63: { text: 'ฝนตกปานกลาง', icon: 'cloud-rain' },
    65: { text: 'ฝนตกหนัก', icon: 'cloud-rain' },
    80: { text: 'ฝนซู่เล็กน้อย', icon: 'cloud-showers' },
    81: { text: 'ฝนซู่ปานกลาง', icon: 'cloud-showers' },
    82: { text: 'ฝนซู่รุนแรง', icon: 'cloud-showers' },
    95: { text: 'พายุฝนฟ้าคะนอง', icon: 'cloud-lightning' },
  };
  return mapping[code] || { text: 'พยากรณ์อากาศ', icon: 'cloud' };
}

function showWeatherDetail() {
  const modal = $('weatherDetailModal');
  const hourlyList = $('hourlyForecastList');
  const dailyList = $('dailyForecastList');
  const detailFeelsLike = $('detailFeelsLike');
  const detailHumidity = $('detailHumidity');
  const detailUV = $('detailUV');
  const detailPM25 = $('detailPM25');

  if (!modal) return;

  // If no weather data yet, fetch it first then show
  if (!state.weather) {
    modal.classList.remove('hidden');
    modal.classList.add('flex', 'items-center', 'justify-center');
    if (hourlyList) hourlyList.innerHTML = `
      <div class="flex flex-col items-center justify-center py-10 gap-4 text-surface-400">
        <div class="w-10 h-10 border-4 border-brand-100 border-t-brand-600 rounded-full animate-spin"></div>
        <span class="text-sm font-bold">กำลังโหลดสภาพอากาศ...</span>
      </div>`;
    fetchWeather().then(() => {
      if (state.weather) showWeatherDetail();
    });
    return;
  }

  // Set Details
  if (detailFeelsLike) detailFeelsLike.textContent = `${Math.round(state.weather.current.apparent_temperature)}°C`;
  if (detailHumidity) detailHumidity.textContent = `${state.weather.current.relative_humidity_2m}%`;
  if (detailUV) detailUV.textContent = state.weather.current.uv_index.toFixed(1);
  if (detailPM25 && state.airQuality) detailPM25.textContent = state.airQuality.current.pm2_5.toFixed(1);

  // Render Hourly (Next 24h)
  if (hourlyList) {
    const hourly = state.weather.hourly;
    const nowHour = new Date().getHours();

    // Create horizontal scrollable hourly forecast
    hourlyList.classList.add('flex', 'overflow-x-auto', 'no-scrollbar', 'gap-4', 'pb-4');

    hourlyList.innerHTML = hourly.time.slice(nowHour, nowHour + 24).map((time, i) => {
      const idx = nowHour + i;
      const t = new Date(time);
      const hourStr = t.getHours().toString().padStart(2, '0') + ':00';
      const temp = Math.round(hourly.temperature_2m[idx]);
      const prob = hourly.precipitation_probability[idx];
      const cond = translateWMO(hourly.weather_code[idx]);

      return `
        <div class="flex flex-col items-center gap-2 p-4 bg-white dark:bg-surface-900 rounded-2xl border border-surface-100 dark:border-surface-800 min-w-[90px] shadow-sm">
          <span class="text-[10px] font-black text-surface-400">${hourStr}</span>
          <div class="w-10 h-10 bg-brand-50 dark:bg-brand-900/20 rounded-xl flex items-center justify-center text-brand-600 my-1">
             <i data-lucide="${cond.icon}" class="w-5 h-5"></i>
          </div>
          <span class="text-sm font-black text-surface-900 dark:text-white">${temp}°C</span>
          <div class="text-[9px] font-bold text-blue-500 flex items-center gap-1">
             <i data-lucide="droplets" class="w-2.5 h-2.5"></i> ${prob}%
          </div>
        </div>
      `;
    }).join('');
  }

  // Render Daily
  if (dailyList) {
    const daily = state.weather.daily;
    const days = ["อาทิตย์", "จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์"];

    dailyList.innerHTML = daily.time.map((time, i) => {
      const t = new Date(time);
      const dayName = i === 0 ? "วันนี้" : i === 1 ? "พรุ่งนี้" : days[t.getDay()];
      const maxTemp = Math.round(daily.temperature_2m_max[i]);
      const minTemp = Math.round(daily.temperature_2m_min[i]);
      const prob = daily.precipitation_probability_max[i];
      const cond = translateWMO(daily.weather_code[i]);

      return `
        <div class="flex items-center justify-between p-4 hover:bg-white dark:hover:bg-surface-900 rounded-2xl transition-all group">
          <div class="flex items-center gap-4 flex-1">
             <span class="text-xs font-bold text-surface-700 dark:text-surface-300 w-16">${dayName}</span>
             <div class="flex items-center gap-2 flex-1">
               <div class="text-brand-600"><i data-lucide="${cond.icon}" class="w-4 h-4"></i></div>
               <span class="text-[10px] font-bold text-surface-400 group-hover:text-surface-600 transition-colors">${cond.text}</span>
             </div>
          </div>
          <div class="flex items-center gap-4">
             <div class="text-[9px] font-bold text-blue-500 flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                <i data-lucide="droplets" class="w-2.5 h-2.5"></i> ${prob}%
             </div>
             <div class="flex items-center gap-2 text-xs font-black">
                <span class="text-surface-900 dark:text-white">${maxTemp}°</span>
                <span class="text-surface-400">${minTemp}°</span>
             </div>
          </div>
        </div>
      `;
    }).join('');
  }

  modal.classList.remove('hidden');
  modal.classList.add('flex', 'items-center', 'justify-center');
  lucide.createIcons();
}

// Alias for index.html onclick
function showView(viewId) {
  if (typeof switchView === 'function') {
    switchView(viewId);
  } else {
    console.warn(`[showView] switchView is not defined yet. Retrying in 50ms for view: ${viewId}`);
    const interval = setInterval(() => {
      if (typeof switchView === 'function') {
        clearInterval(interval);
        switchView(viewId);
      }
    }, 50);
    setTimeout(() => clearInterval(interval), 5000);
  }
}

// Placeholder/Safe wrapper for openMobileChat (defined in chat.js)
window.openMobileChat = function () {
  if (window.openMobileChat && !window.openMobileChat.isPlaceholder) {
    window.openMobileChat();
  } else {
    console.warn('openMobileChat called before initialization. Retrying in 50ms...');
    const interval = setInterval(() => {
      if (window.openMobileChat && !window.openMobileChat.isPlaceholder) {
        clearInterval(interval);
        window.openMobileChat();
      }
    }, 50);
    setTimeout(() => clearInterval(interval), 5000);
  }
};
window.openMobileChat.isPlaceholder = true;

// ─── Password Visibility Toggle ──────────────
function togglePasswordVisibility(inputId, btn) {
  const input = typeof inputId === 'string' ? document.getElementById(inputId) : inputId;
  if (!input) return;
  const isPassword = input.type === 'password';
  input.type = isPassword ? 'text' : 'password';
  if (btn) {
    btn.innerHTML = `<i data-lucide="${isPassword ? 'eye-off' : 'eye'}" class="w-4 h-4"></i>`;
    btn.setAttribute('title', isPassword ? 'ซ่อนรหัสผ่าน' : 'แสดงรหัสผ่าน');
    btn.setAttribute('aria-label', isPassword ? 'ซ่อนรหัสผ่าน' : 'แสดงรหัสผ่าน');
    if (window.lucide && typeof lucide.createIcons === 'function') {
      lucide.createIcons();
    }
  }
}
window.togglePasswordVisibility = togglePasswordVisibility;

// ─── AI Summary Logic ────────────────────────
function toggleSidebar(force) {
  const isOpen = force !== undefined ? force : !navSidebar.classList.contains('open');
  navSidebar.classList.toggle('open', isOpen);
  if (sidebarOverlay) {
    sidebarOverlay.classList.toggle('active', isOpen);
    sidebarOverlay.classList.toggle('hidden', !isOpen);
  }
}

if (mobileMenuBtn) mobileMenuBtn.onclick = () => toggleSidebar(true);

if (sidebarOverlay) sidebarOverlay.onclick = () => toggleSidebar(false);

// Auto-close mobile sidebar when switching to desktop screen size
window.addEventListener('resize', () => {
  if (window.innerWidth >= 1024) {
    if (navSidebar && navSidebar.classList.contains('open')) {
      toggleSidebar(false);
    }
  }
});

// ─── Touch Gestures for Sidebar ────────────────
let touchStartX = 0;

let touchEndX = 0;

function handleGesture() {
  if (window.innerWidth > 1024) return;
  const swipeDistance = touchStartX - touchEndX;
  const isSidebarOpen = navSidebar.classList.contains('open');

  // Swipe Left to close sidebar
  if (isSidebarOpen && swipeDistance > 70) {
    toggleSidebar(false);
  }
  // Swipe Right from edge to open sidebar
  if (!isSidebarOpen && swipeDistance < -70 && touchStartX < 50) {
    toggleSidebar(true);
  }
}

// ─── Events: Navigation ─────────────────────
document.querySelectorAll('.nav-item').forEach(btn => {
  btn.addEventListener('click', () => {
    const view = btn.dataset.view;
    if (view) showView(view);
  });
});

// ─── History Management ─────────────────────
function saveHistory() {
  // No longer saving to localStorage as we have backend persistence
  // But we still update state.history for UI performance
}

/**
 * Helper to parse special AI actions like [CALENDAR_ACTION] from text
 */
function parseAIActions(text) {
  let displayHtml = markdownToHtml(text || '');
  let calendarData = null;
  let reconcileData = null;

  if (text && text.includes('[CALENDAR_ACTION]')) {
    const match = text.match(/\[CALENDAR_ACTION\]([\s\S]*?)\[\/CALENDAR_ACTION\]/);
    if (match) {
      try {
        calendarData = JSON.parse(match[1]);
        text = text.replace(/\[CALENDAR_ACTION\][\s\S]*?\[\/CALENDAR_ACTION\]/, '').trim();
      } catch (e) {
        console.error('Calendar parse error:', e);
      }
    }
  }

  if (text && text.includes('[RECONCILE_ACTION]')) {
    const match = text.match(/\[RECONCILE_ACTION\]([\s\S]*?)\[\/RECONCILE_ACTION\]/);
    if (match) {
      try {
        reconcileData = JSON.parse(match[1]);
        text = text.replace(/\[RECONCILE_ACTION\][\s\S]*?\[\/RECONCILE_ACTION\]/, '').trim();
      } catch (e) {
        console.error('Reconcile parse error:', e);
      }
    }
  }

  displayHtml = markdownToHtml(text || '');
  return { displayHtml, calendarData, reconcileData };
}

// ─── API Key Modal ────────────────────────────
function showApiModal() {
  apiModal.classList.remove('hidden');
}

function hideApiModal() {
  apiModal.classList.add('hidden');
}

if (loginPasswordToggle) {
  loginPasswordToggle.addEventListener('click', () => {
    const pwd = $('loginPassword');
    const type = pwd.type === 'password' ? 'text' : 'password';
    pwd.type = type;
    const icon = type === 'password' ? 'eye' : 'eye-off';
    loginPasswordToggle.innerHTML = `<i data-lucide="${icon}" class="w-4 h-4"></i>`;
    initIcons();
  });
}

if (changeKeyBtn) {
  changeKeyBtn.addEventListener('click', () => {
    if (apiKeyInput) apiKeyInput.value = '';
    showApiModal();
  });
}





function debounce(fn, ms) {
  let t; return (...args) => { clearTimeout(t); t = setTimeout(() => fn.apply(this, args), ms); };
}

function markdownToHtml(text) {
  if (typeof marked === 'undefined') return text;
  // ข้อความมาจากคนอื่นหรือ AI จึงตัดโค้ดที่รันได้ออกก่อนแสดง (DOMParser ไม่รันสคริปต์)
  const doc = new DOMParser().parseFromString(marked.parse(String(text ?? '')), 'text/html');
  doc.querySelectorAll('script, style, iframe, object, embed, form, base, meta, link, svg, math').forEach(el => el.remove());
  doc.querySelectorAll('*').forEach(el => [...el.attributes].forEach(a => {
    if (/^on|^srcdoc$|^style$/i.test(a.name) || (/^(href|src|action|formaction)$/i.test(a.name) && /^\s*(javascript|vbscript|data:text)/i.test(a.value.replace(/[\x00-\x20]/g, '')))) el.removeAttribute(a.name);
  }));
  return doc.body.innerHTML;
}

// AI Vision State
state.pendingImage = null;

state.pendingMime = null;

// ─── Theme Management ───────────────────────
// localStorage 'theme' เก็บเฉพาะ 'light' หรือ 'dark' · ไม่มีค่า = ตามระบบของเครื่อง
const systemDark = window.matchMedia('(prefers-color-scheme: dark)');

function updateTheme() {
  const saved = localStorage.getItem('theme');
  state.theme = saved === 'light' || saved === 'dark' ? saved : 'auto';
  const isDark = state.theme === 'dark' || (state.theme === 'auto' && systemDark.matches);
  document.documentElement.classList.toggle('dark', isDark);
  document.querySelectorAll('[data-theme-set]').forEach(btn => {
    btn.setAttribute('aria-pressed', String(btn.dataset.themeSet === state.theme));
  });
}

function setTheme(mode) {
  if (mode === 'auto') localStorage.removeItem('theme');
  else localStorage.setItem('theme', mode);
  updateTheme();
}

function initTheme() {
  updateTheme();
}

document.addEventListener('click', e => {
  const btn = e.target.closest && e.target.closest('[data-theme-set]');
  if (!btn) return;
  const modes = ['light', 'dark', 'auto'];
  // แถบเมนูแบบย่อเห็นปุ่มเดียว กดซ้ำจึงเลื่อนไปโหมดถัดไป
  const alone = [...btn.parentElement.children].filter(b => b.offsetParent).length === 1;
  setTheme(alone ? modes[(modes.indexOf(state.theme) + 1) % 3] : btn.dataset.themeSet);
});
systemDark.addEventListener('change', updateTheme);
// เปลี่ยนธีมในแท็บอื่น แท็บนี้เปลี่ยนตาม
window.addEventListener('storage', e => { if (e.key === 'theme') updateTheme(); });

// ─── หน้าต่างถามยืนยันและแจ้งข้อความ ───────────────────
function _askDialog(title, message, { type, confirmText, cancelText } = {}, isAlert) {
  return new Promise(resolve => {
    const modal = document.createElement('div');
    const danger = type === 'danger' && !isAlert;
    // คำถามที่ย้อนไม่ได้มีไอคอนในวงสีแดงอ่อนหน้าหัวข้อ ให้เห็นก่อนอ่านว่าต้องระวัง
    const icon = danger ? (/ลบ/.test(confirmText || '') ? 'trash-2' : 'triangle-alert') : '';
    modal.className = 'ui ui-modal ask' + (icon ? ' has-ic' : '');
    modal.style.zIndex = '9600';
    modal.innerHTML = `
      <form role="alertdialog" aria-modal="true" aria-label="${escHtml(title)}">
        <header><h2>${escHtml(title)}</h2>${icon ? `<span class="ask-ic" aria-hidden="true"><i data-lucide="${icon}"></i></span>` : ''}</header>
        ${message ? `<div class="body"><p>${escHtml(message)}</p></div>` : ''}
        <footer>
          <button type="button" class="ui-btn${isAlert ? ' hidden' : ''}" data-close>${escHtml(cancelText || 'ยกเลิก')}</button>
          <button class="ui-btn main${danger ? ' danger' : ''}">${escHtml(confirmText || (isAlert ? 'ตกลง' : 'ยืนยัน'))}</button>
        </footer>
      </form>`;
    const close = ok => { modal.remove(); resolve(ok); };
    modal.querySelector('form').onsubmit = e => { e.preventDefault(); close(true); };
    modal.querySelector('[data-close]').onclick = () => close(false);
    document.body.appendChild(modal);
    if (icon) window.initIcons?.();
    modal.querySelector('.main').focus();
  });
}
window.showConfirm = (title, message, options) => _askDialog(title, message, options);
// ถามก่อนลบ แทน confirm() ของเบราว์เซอร์: if (!await askFirst('ลบงานนี้ใช่ไหม')) return;
window.askFirst = (question, ok = 'ลบ') => showConfirm(question, '', { type: 'danger', confirmText: ok });
window.showAlert = (title, message, options) => _askDialog(title, message, options, true);

// Global Toast Notification Helper — routed to unified toast system
window.showToast = function (message, type = 'info') {
  if (typeof toast === 'function') {
    return toast(message, type);
  }
};

// ═══════════════════════════════════════════════════════════════
// 🍪 PDPA & Cookie Consent Manager (Chapter 3: Ethics & PDPA)
// ═══════════════════════════════════════════════════════════════
class PDPAConsentManager {
  constructor() {
    this.storageKey = 'orgchat_pdpa_consent_v1';
    this.consent = this.loadConsent();
  }

  loadConsent() {
    try {
      const val = localStorage.getItem(this.storageKey);
      return val ? JSON.parse(val) : null;
    } catch (e) {
      return null;
    }
  }

  saveConsent(necessary = true, preferences = true, analytics = true) {
    const data = {
      necessary: true,
      preferences: Boolean(preferences),
      analytics: Boolean(analytics),
      timestamp: new Date().toISOString()
    };
    try {
      localStorage.setItem(this.storageKey, JSON.stringify(data));
      this.consent = data;
    } catch (e) { }
    this.hideBanner();
  }

  init() {
    if (!this.consent) {
      const banner = document.getElementById('pdpaConsentBanner');
      if (banner) banner.classList.remove('hidden');
    }
  }

  hideBanner() {
    const banner = document.getElementById('pdpaConsentBanner');
    if (banner) banner.classList.add('hidden');
    const modal = document.getElementById('pdpaPreferencesModal');
    if (modal) modal.classList.add('hidden');
  }

  openSettings() {
    const modal = document.getElementById('pdpaPreferencesModal');
    if (modal) {
      const prefCheck = document.getElementById('pdpaPrefCookies');
      const analCheck = document.getElementById('pdpaAnalCookies');
      // U0-3: PDPA opt-in compliance — non-essential categories default to false/unchecked
      if (prefCheck) prefCheck.checked = this.consent ? Boolean(this.consent.preferences) : false;
      if (analCheck) analCheck.checked = this.consent ? Boolean(this.consent.analytics) : false;
      modal.classList.remove('hidden');
      this.opener = document.activeElement;
      modal.querySelector('.ck-close').focus();
    }
  }

  // ปิดหน้าตั้งค่าโดยยังไม่เลือก แบนเนอร์ต้องยังอยู่
  closeSettings() {
    const modal = document.getElementById('pdpaPreferencesModal');
    if (!modal || modal.classList.contains('hidden')) return;
    modal.classList.add('hidden');
    if (this.opener) this.opener.focus();
  }
}

window.pdpaConsent = new PDPAConsentManager();
document.addEventListener('keydown', e => { if (e.key === 'Escape') window.pdpaConsent.closeSettings(); });

// ═══════════════════════════════════════════════════════════════
// ⏱️ Auto-Session Lock & Inactivity Guard (Chapter 1 & 2)
// ═══════════════════════════════════════════════════════════════
class AutoSessionLockManager {
  constructor(timeoutMs = 15 * 60 * 1000) { // 15 minutes default
    this.timeoutMs = timeoutMs;
    this.timer = null;
    this.isLocked = false;
    this.enabled = localStorage.getItem('orgchat_autolock_enabled') !== 'false';
  }

  init() {
    if (!this.enabled) return;
    const events = ['mousedown', 'mousemove', 'keydown', 'touchstart', 'scroll'];
    events.forEach(e => window.addEventListener(e, () => this.resetTimer(), { passive: true }));
    this.resetTimer();
  }

  resetTimer() {
    if (this.isLocked) return;
    if (this.timer) clearTimeout(this.timer);
    if (!this.enabled) return;

    // Only lock if user is authenticated (not on login screen)
    const loginOv = document.getElementById('loginOverlay');
    if (window._userAuthed === true && (!loginOv || loginOv.classList.contains('hidden'))) {
      this.timer = setTimeout(() => this.lockScreen(), this.timeoutMs);
    }
  }

  lockScreen() {
    this.isLocked = true;
    const lockEl = document.getElementById('screenLockOverlay');
    if (lockEl) {
      lockEl.classList.remove('hidden');
      const input = document.getElementById('lockScreenPassword');
      if (input) {
        input.value = '';
        setTimeout(() => input.focus(), 100);
      }
    }
  }

  unlock(password) {
    if (!password) {
      if (window.showToast) window.showToast('กรุณากรอกรหัสผ่านเพื่อปลดล็อก', 'error');
      return;
    }
    // Verify password against API
    fetch('/api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        username: state.username || localStorage.getItem('orgchat_username') || 'Admin',
        password: password
      })
    })
      .then(r => r.json())
      .then(d => {
        if (d.ok || d.requires_2fa) { // รหัสผ่านถูกแล้ว
          this.isLocked = false;
          const lockEl = document.getElementById('screenLockOverlay');
          if (lockEl) lockEl.classList.add('hidden');
          if (window.showToast) window.showToast('ปลดล็อกหน้าจอเรียบร้อยแล้วค่ะ', 'success');
          this.resetTimer();
        } else {
          if (window.showToast) window.showToast('รหัสผ่านไม่ถูกต้อง: ' + (d.error || ''), 'error');
        }
      })
      .catch(() => {
        if (window.showToast) window.showToast('ไม่สามารถตรวจสอบรหัสผ่านได้', 'error');
      });
  }
}

window.sessionLock = new AutoSessionLockManager();

// ═══════════════════════════════════════════════════════════════
// 🖨️ Dynamic Digital Watermarking & Screen Capture Guard
// ═══════════════════════════════════════════════════════════════

class DigitalWatermarkManager {
  constructor() {
    this.overlayId = 'enterpriseWatermarkOverlay';
    this.interval = null;
  }

  init() {
    // Only show watermark when user is logged in
    const username = state.username || localStorage.getItem('orgchat_username') || sessionStorage.getItem('username');
    if (!username) return;

    this.renderWatermark(username);

    // Periodically update timestamp every 60 seconds
    if (this.interval) clearInterval(this.interval);
    this.interval = setInterval(() => {
      this.renderWatermark(username);
    }, 60000);
  }

  renderWatermark(username) {
    let overlay = document.getElementById(this.overlayId);
    if (!overlay) {
      overlay = document.createElement('div');
      overlay.id = this.overlayId;
      document.body.appendChild(overlay);
    }

    const now = new Date();
    const dateStr = now.toLocaleDateString('th-TH', { year: 'numeric', month: 'short', day: 'numeric' });
    const timeStr = now.toLocaleTimeString('th-TH', { hour: '2-digit', minute: '2-digit' });
    const orgName = (state.currentOrg && state.currentOrg.name) || 'OrgChat Enterprise';

    // Build repeating pattern
    const itemsCount = 36;
    let itemsHtml = '';
    for (let i = 0; i < itemsCount; i++) {
      itemsHtml += `
        <div class="watermark-item">
          <span>🔒 ${username} • ${orgName}</span>
          <span style="font-size: 9px; opacity: 0.85;">${dateStr} ${timeStr} • CONFIDENTIAL</span>
        </div>
      `;
    }

    overlay.innerHTML = `<div class="watermark-pattern">${itemsHtml}</div>`;
  }
}

window.digitalWatermark = new DigitalWatermarkManager();

document.addEventListener('DOMContentLoaded', () => {
  window.pdpaConsent.init();
  window.sessionLock.init();
  window.digitalWatermark.init();
});

// ─── หน้าต่างแบบ .ui-modal: ปิดด้วย Esc หรือคลิกนอกหน้าต่าง โดยกดปุ่ม data-close ของมัน ───
let _focusBeforeModal = null;
document.addEventListener('focusin', e => { if (!e.target.closest('.ui-modal')) _focusBeforeModal = e.target; });
function closeTopModal(modal) {
  const btn = modal && modal.querySelector('[data-close]');
  if (!btn) return;
  btn.click();
  if (_focusBeforeModal) _focusBeforeModal.focus();
}
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') closeTopModal([...document.querySelectorAll('.ui-modal:not(.hidden)')].pop());
});
document.addEventListener('mousedown', e => { if (e.target.matches('.ui-modal')) closeTopModal(e.target); });
