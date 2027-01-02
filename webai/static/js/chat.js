// 🛡️ CSRF Token Auto-Injector & Global Fetch Interceptor
window._csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || null;

// 🛡️ Global XSS Prevention Helper
if (typeof window.escapeHtml !== 'function') {
  window.escapeHtml = function (text) {
    if (!text) return '';
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  };
}
var escapeHtml = window.escapeHtml;

async function fetchCsrfToken() {
  try {
    const res = await originalFetch('/api/csrf-token', { credentials: 'same-origin' });
    const data = await res.json();
    if (data && data.csrf_token) {
      window._csrfToken = data.csrf_token;
      let meta = document.querySelector('meta[name="csrf-token"]');
      if (meta) meta.setAttribute('content', window._csrfToken);
    }
  } catch (e) {
    console.warn("Failed to fetch CSRF token:", e);
  }
}

const originalFetch = window.fetch;

// Fetch initial CSRF token
fetchCsrfToken();

window.fetch = async function (resource, options = {}) {
  const method = (options.method || 'GET').toUpperCase();
  if (['POST', 'PUT', 'DELETE', 'PATCH'].includes(method)) {
    if (!window._csrfToken && resource !== '/api/csrf-token') {
      await fetchCsrfToken();
    }
    if (window._csrfToken && resource !== '/api/csrf-token') {
      options.headers = options.headers || {};
      if (options.headers instanceof Headers) {
        if (!options.headers.has('X-CSRF-Token')) {
          options.headers.set('X-CSRF-Token', window._csrfToken);
        }
      } else if (!options.headers['X-CSRF-Token']) {
        options.headers['X-CSRF-Token'] = window._csrfToken;
      }
    }
  }
  let _resp = await originalFetch.call(this, resource, options);
  // Auto-recover once if session rotated (e.g. right after login) and CSRF token went stale
  if (_resp.status === 403 && resource !== '/api/csrf-token' && !options._csrfRetried) {
    try {
      const _clone = await _resp.clone().json();
      if (_clone && _clone.error === 'csrf_invalid') {
        await fetchCsrfToken();
        if (window._csrfToken) {
          const retryOpts = { ...options, _csrfRetried: true };
          retryOpts.headers = retryOpts.headers instanceof Headers
            ? new Headers(retryOpts.headers)
            : { ...(retryOpts.headers || {}) };
          if (retryOpts.headers instanceof Headers) {
            retryOpts.headers.set('X-CSRF-Token', window._csrfToken);
          } else {
            retryOpts.headers['X-CSRF-Token'] = window._csrfToken;
          }
          _resp = await originalFetch.call(this, resource, retryOpts);
        }
      } else if (_clone && _clone.error === '2fa_setup_required' && typeof window.force2FASetup === 'function') {
        window.force2FASetup();
      }
    } catch (_) { }
  }
  return _resp;
};

// ─── Socket.IO Global ──────────────────────────
let socket = null;

if (typeof io !== 'undefined') {
  socket = io();
}

// Helper: Scroll chat to bottom
// Helper: Scroll chat to bottom with intelligent threshold and animation awareness
function scrollToBottom(behavior = 'smooth', onlyIfAtBottom = false) {
  if (!chatArea) return;

  const threshold = 50;
  const isAtBottom = chatArea.scrollHeight - chatArea.scrollTop <= chatArea.clientHeight + threshold;

  if (!onlyIfAtBottom || isAtBottom) {
    // Immediate scroll (auto) to capture current state, then delayed scroll for content rendering
    chatArea.scrollTop = chatArea.scrollHeight;

    requestAnimationFrame(() => {
      setTimeout(() => {
        chatArea.scrollTo({ top: chatArea.scrollHeight, behavior: behavior });
      }, 50);
    });
  }
}

// Global Error Handler (Console logging with optional debug banner)
window.onerror = function (msg, url, line, col, error) {
  const msgStr = String(msg || '');
  // Ignore harmless browser/extension errors
  if (msgStr.includes('ResizeObserver') || msgStr.includes('Script error.') || (url && (url.includes('chrome-extension://') || url.includes('moz-extension://')))) {
    return false;
  }
  console.error("OrgChat JS Error:", msg, "at", url, ":", line);
  if (localStorage.getItem('debug_errors') === 'true') {
    document.body.insertAdjacentHTML('afterbegin', `<div style="position:fixed; top:0; left:0; width:100%; min-height:36px; background:#e53e3e; color:white; font-family:sans-serif; font-size:12px; padding:8px 12px; z-index:99999; display:flex; justify-content:space-between; align-items:center;"><span><b>JS Debug Error:</b> ${msg} (Line ${line})</span><button onclick="this.parentElement.remove()" style="background:none; border:none; color:white; font-weight:bold; cursor:pointer;">✕</button></div>`);
  }
  return false;
};

const chatArea = $('mainChat');

const msgInput = $('msgInput');

const voiceBtn = $('voiceBtn');

const clearChatBtn = $('clearChatBtn');

// ─── Multi-lingual Chat Translation System ──────────────────────
let _userTargetLang = localStorage.getItem('orgchat_target_lang') || 'th';
let _translationCache = {};

function setChatTargetLanguage(lang) {
  _userTargetLang = lang;
  localStorage.setItem('orgchat_target_lang', lang);
  toast(`เปลี่ยนภาษาเป้าหมายเป็น ${lang.toUpperCase()} เรียบร้อยแล้ว`, 'info');
}

async function translateChatMessage(btnEl) {
  const rowEl = btnEl.closest('.ai-msg, .chat-msg-row') || btnEl.closest('.msg-user') || btnEl.closest('.msg-bot') || btnEl.closest('.group\\/msg');
  if (!rowEl) return;

  const proseEl = rowEl.querySelector('.prose') || rowEl.querySelector('.msg-text') || rowEl.querySelector('.chat-bubble') || rowEl;

  // Clean text from existing translation box or html tags
  const clone = proseEl.cloneNode(true);
  const existingBox = clone.querySelector('.translation-box');
  if (existingBox) existingBox.remove();
  const text = (clone.innerText || clone.textContent || '').trim();

  // Toggle existing translation box if present
  const transBoxInDom = rowEl.querySelector('.translation-box');
  if (transBoxInDom) {
    transBoxInDom.classList.toggle('hidden');
    return;
  }

  if (!text) {
    toast('ไม่มีข้อความสำหรับแปลภาษา', 'warning');
    return;
  }

  const origHtml = btnEl.innerHTML;
  btnEl.disabled = true;
  btnEl.innerHTML = `<i data-lucide="loader-2" class="w-3.5 h-3.5 animate-spin text-brand-500"></i>`;
  if (window.lucide) lucide.createIcons();

  const cacheKey = `${_userTargetLang}:${text}`;
  let translatedText = _translationCache[cacheKey];

  if (!translatedText) {
    try {
      const res = await fetch('/api/chat/translate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: text, target_lang: _userTargetLang })
      });
      const data = await res.json();
      if (data.ok && data.translated_text) {
        translatedText = data.translated_text;
        _translationCache[cacheKey] = translatedText;
      } else {
        toast(data.error || 'ไม่สามารถแปลภาษาได้ในขณะนี้', 'error');
        btnEl.disabled = false;
        btnEl.innerHTML = origHtml;
        if (window.lucide) lucide.createIcons();
        return;
      }
    } catch (err) {
      console.error("Translation fetch error:", err);
      toast('เกิดข้อผิดพลาดในการเชื่อมต่อบริการแปลภาษา', 'error');
      btnEl.disabled = false;
      btnEl.innerHTML = origHtml;
      if (window.lucide) lucide.createIcons();
      return;
    }
  }

  btnEl.disabled = false;
  btnEl.innerHTML = origHtml;
  if (window.lucide) lucide.createIcons();

  const newTransBox = document.createElement('div');
  newTransBox.className = 'translation-box';
  newTransBox.innerHTML = `<small>คำแปล</small>${escapeHtml(translatedText)}`;

  const targetContainer = rowEl.querySelector('.chat-bubble') || rowEl.querySelector('.prose') || rowEl;
  targetContainer.appendChild(newTransBox);
}

// Global click listener delegation for translate-msg-btn
document.addEventListener('click', (e) => {
  const transBtn = e.target.closest('.translate-msg-btn');
  if (transBtn && !transBtn.onclick) {
    e.preventDefault();
    translateChatMessage(transBtn);
  }
});

// Helper: Format attachment label if no text
function formatAttachmentPreview(attachments) {
  if (!attachments) return '';
  let parsed = attachments;
  if (typeof attachments === 'string') {
    try { parsed = JSON.parse(attachments); } catch (e) { }
  }
  if (Array.isArray(parsed) && parsed.length > 0) {
    const first = parsed[0] || {};
    const type = (first.type || '').toLowerCase();
    const url = (first.url || '').toLowerCase();
    const name = first.name || '';
    if (type === 'audio' || url.includes('voice_') || /\.(webm|mp3|wav|m4a|ogg)($|\?)/i.test(url)) {
      return '🎤 ข้อความเสียง';
    } else if (type === 'image' || /\.(jpg|jpeg|png|gif|webp|bmp)($|\?)/i.test(url)) {
      return '📷 รูปภาพ';
    } else if (type === 'video' || /\.(mp4|mov|avi|mkv)($|\?)/i.test(url)) {
      return '🎥 วิดีโอ';
    } else if (name) {
      return `📎 ${name}`;
    } else {
      return '📎 ไฟล์แนบ';
    }
  }
  return '';
}

// Helper: Get preview text with sender prefix
function getChatPreview(msg, sender, attachments) {
  let displayMsg = (msg || '').trim();
  if (!displayMsg && attachments) {
    displayMsg = formatAttachmentPreview(attachments);
  }
  if (!displayMsg) return 'ยังไม่มีข้อความ';
  const currentUser = (typeof state.user === 'object' ? state.user?.username : state.user);
  const prefix = (sender && currentUser && sender.toLowerCase() === currentUser.toLowerCase()) ? 'คุณ: ' : '';
  const text = displayMsg.replace(/<[^>]*>/g, '').substring(0, 30);
  return `${prefix}${text}${displayMsg.length > 30 ? '...' : ''}`;
}

// Unified Chat Refs
const chatRoomList = $('chatRoomList');

const chatContactList = $('chatContactList');

const chatHeaderName = $('chatHeaderName');

const chatHeaderAvatar = $('chatHeaderAvatar');

const chatHeaderStatus = $('chatHeaderStatus');

const openStartDmModal = $('openStartDmModal');

const startDmModal = $('startDmModal');

const searchDmUser = $('searchDmUser');

const dmUserSelectList = $('dmUserSelectList');

const addMemberBtn = $('addMemberBtn');

const addMemberModal = $('addMemberModal');

const addMemberSelectList = $('addMemberSelectList');

const confirmAddMember = $('confirmAddMember');

// WebRTC Calling Refs
const voiceCallBtn = $('voiceCallBtn');

const loginErrorMsg = $('loginErrorMsg');

// Group Chat Refs
const groupChatModal = $('groupChatModal');

const groupChatMessages = $('groupChatMessages');

const groupChatInput = $('groupChatInput');

const sendGroupChatBtn = $('sendGroupChatBtn');

const chatFileInput = $('chatFileInput');

const chatAttachmentPreview = $('chatAttachmentPreview');

// ─── Global Loading ──────────────────────────
function showGlobalLoading(msg = 'กำลังประมวลผล กรุณารอสักครู่...') {
  const overlay = $('globalLoadingOverlay');
  const textEl = $('globalLoadingText');
  if (overlay) {
    if (textEl) textEl.textContent = msg;
    overlay.classList.remove('hidden');
  }
}

// ─── Typing Signaling Logic ──────────────────
let lastTypingTime = 0;

// ส่งสถานะ "กำลังพิมพ์" ผ่านซ็อกเก็ต (เดิมยิง POST /api/chat/typing ซึ่งเป็นเส้นทางหลอก ไม่ทำอะไร)
//  • ส่งไม่เกินทุก 2.5 วินาทีขณะพิมพ์ต่อเนื่อง  • ไม่ส่ง "หยุดพิมพ์" ถ้าเงียบ 3.5 วินาที / ส่งข้อความ / ลบจนว่าง / เปลี่ยนแชท
let _typingStopTimer = null, _typingSentFor = null;
function sendTypingSignal(cid, ctype) {
  if (!socket || !socket.connected || !cid || String(cid).toLowerCase() === 'ai-assistant') return;
  const key = ctype + ':' + cid;
  const now = Date.now();
  if (_typingSentFor !== key || now - lastTypingTime >= 2000) {
    lastTypingTime = now;
    _typingSentFor = key;
    socket.emit('user_typing', { type: ctype, id: cid });
  }
  clearTimeout(_typingStopTimer);
  _typingStopTimer = setTimeout(stopTypingSignal, 3500);
}
function stopTypingSignal() {
  clearTimeout(_typingStopTimer);
  _typingStopTimer = null;
  if (!_typingSentFor) return;
  const [ctype, ...rest] = _typingSentFor.split(':');
  const cid = rest.join(':');
  _typingSentFor = null;
  lastTypingTime = 0;
  try { if (socket && socket.connected) socket.emit('user_stopped_typing', { type: ctype, id: cid }); } catch (e) { }
}

async function pollTypingStatus() {
  // 1. Check Main Chat typing
  const mainActive = document.querySelector('#view-chat:not(.hidden)');
  if (mainActive) {
    try {
      const data = await apiFetch('/api/chat/typing?id=ai-assistant&type=dm');
      const indicator = $('mainTypingIndicator');
      if (data.typing && data.typing.length > 0) {
        $('mainTypingText').textContent = `${data.typing.join(', ')} กำลังพิมพ์...`;
        indicator.classList.remove('hidden');
      } else {
        indicator.classList.add('hidden');
      }
    } catch (e) { }
  }

  // 2. Check Unified Chat typing (Socket.IO handles real-time; only poll if disconnected)
  if (socket && socket.connected) return;
  if (state.groupChat.isOpen && state.currentChat) {
    try {
      const data = await apiFetch(`/api/chat/typing?id=${state.currentChat.id}&type=${state.currentChat.type}`);
      const indicator = $('unifiedTypingIndicator');
      if (data.typing && data.typing.length > 0) {
        $('unifiedTypingText').textContent = `${data.typing.join(', ')} กำลังพิมพ์...`;
        indicator.classList.remove('hidden');
      } else {
        indicator.classList.add('hidden');
      }
    } catch (e) { }
  }
}

// ─── WebSocket Helper Functions ───────────────────────────────
async function fetchUserStatusMap() {
  if (!state.user && !window._userAuthed) return;
  try {
    const res = await apiFetch('/api/users/status');
    if (res.ok && res.users) {
      state.userStatusMap = {};
      res.users.forEach(u => state.userStatusMap[u.username] = u);
      state.onlineUsers = res.users.filter(u => u.is_online).map(u => u.username);
      renderActiveUsersTray();
      renderChatSidebar();
      updateChatHeaderStatus();
      if ($('orgMemberList').offsetParent) renderOrgMembers();
    }
  } catch (e) { }
}

function renderActiveUsersTray() {
  const tray = $('activeUsersTray');
  if (!tray) return;

  if (!state.userStatusMap || !state.onlineUsers || state.onlineUsers.length === 0) {
    tray.classList.add('hidden');
    return;
  }

  // Find users who are online (excluding self)
  const activeUsers = Object.values(state.userStatusMap).filter(u =>
    state.onlineUsers.includes(u.username) && u.username !== state.username
  );

  if (activeUsers.length === 0) {
    tray.classList.add('hidden');
    return;
  }

  tray.classList.remove('hidden');

  tray.innerHTML = activeUsers.map(u => {
    const displayNameShort = (u.display_name || u.username).split(' ')[0];
    const safeName = escHtml(u.display_name || u.username);
    const safeAvatar = _safeUrl(u.avatar_url || '');
    const safeShort = escHtml(displayNameShort);
    return `
      <div onclick="switchChat('dm', '${_jsq(u.username)}', '${_jsq(u.display_name || u.username)}', '${_jsq(u.avatar_url || '')}')"
           class="flex flex-col items-center gap-1 cursor-pointer w-14 shrink-0 transition-transform hover:scale-105 group"
           title="ส่งข้อความหา ${safeName}">
        <div class="relative">
          <div class="w-12 h-12 rounded-full overflow-hidden border-2 border-brand-500 ring-2 ring-white dark:ring-surface-900 bg-surface-100 dark:bg-surface-800 p-0.5 group-hover:shadow-[0_0_15px_rgba(37,99,235,0.4)] transition-shadow">
             <div class="w-full h-full rounded-full overflow-hidden bg-brand-50 flex items-center justify-center text-brand-600">
               ${safeAvatar ? `<img src="${safeAvatar}" class="w-full h-full object-cover">` : `<i data-lucide="user" class="w-5 h-5"></i>`}
             </div>
          </div>
          <div class="absolute bottom-0.5 right-0.5 w-3.5 h-3.5 bg-emerald-500 border-2 border-white dark:border-surface-900 rounded-full animate-pulse shadow-sm"></div>
        </div>
        <span class="text-[10px] font-bold text-surface-600 dark:text-surface-300 w-full truncate text-center">${safeShort}</span>
      </div>
    `;
  }).join('');

  initIcons();
}

// ── Presence (สถานะออนไลน์) ─────────────────────────────────────────────
// เซิร์ฟเวอร์เป็นผู้ตัดสิน: "ออนไลน์" = มี heartbeat ภายใน ~90 วินาที (ส่งทุก 30 วินาที)
// เห็นเฉพาะคนในองค์กรเดียวกัน; event ที่เข้ามาใช้แค่เป็นสัญญาณให้โหลดสถานะใหม่
let _presenceTimer = null;
function onPresenceEvent(data) {
  if (data && data.username) {
    const set = new Set(state.onlineUsers || []);
    if (data.status === 'online') set.add(data.username); else set.delete(data.username);
    state.onlineUsers = [...set];
    renderChatSidebar();
    updateChatHeaderStatus();
  }
  clearTimeout(_presenceTimer);
  _presenceTimer = setTimeout(fetchUserStatusMap, 800);
}
function updateOnlineUsersList() { fetchUserStatusMap(); }
function _presencePing() {
  try {
    if (typeof socket !== 'undefined' && socket && socket.connected && (state.user || window._userAuthed)) {
      socket.emit('presence_ping', { room: state.currentChat ? state.currentChat.name : 'General' });
    }
  } catch (e) { }
}
(function startPresenceLoop() {
  if (window.__presenceLoop) return;
  window.__presenceLoop = true;
  setInterval(_presencePing, 30000);
  setInterval(() => { if (state.user || window._userAuthed) fetchUserStatusMap(); }, 45000);   // ผู้อื่นปิดแท็บ/เน็ตหลุด → เห็นเป็นออฟไลน์ภายใน ~2 นาที
  document.addEventListener('visibilitychange', () => { if (!document.hidden && (state.user || window._userAuthed)) { _presencePing(); fetchUserStatusMap(); } });
  window.addEventListener('online', () => { if (state.user || window._userAuthed) { _presencePing(); fetchUserStatusMap(); } });
  setTimeout(() => { if (state.user || window._userAuthed) { _presencePing(); fetchUserStatusMap(); } }, 3000);
})();

state.typingUsers = state.typingUsers || {};

// ตัวแสดงสถานะ "กำลังพิมพ์": เก็บผู้พิมพ์ต่อแชท (state.typingUsers[chatId]) พร้อมตัวนับเวลาหมดอายุ 4.5 วินาที (กันค้างถ้าสัญญาณหยุดพิมพ์หาย)
state.typingNames = state.typingNames || {};
state._typingTimers = state._typingTimers || {};

function showTypingIndicator(username, displayName, chatId) {
  if (!chatId || !username) return;
  const me = (typeof state.user === 'object' ? state.user?.username : state.user) || '';
  if (String(username).toLowerCase() === String(me).toLowerCase()) return;
  const key = String(chatId).toLowerCase();
  const uname = String(username).toLowerCase();
  state.typingUsers = state.typingUsers || {};
  if (!state.typingUsers[key]) state.typingUsers[key] = new Set();
  state.typingUsers[key].add(uname);
  state.typingNames[uname] = displayName || username;

  const tkey = key + '|' + uname;
  clearTimeout(state._typingTimers[tkey]);
  state._typingTimers[tkey] = setTimeout(() => hideTypingIndicator(uname, key), 4500);

  renderChatSidebar();
  renderTypingIndicator();
}

function hideTypingIndicator(username, chatId) {
  if (!chatId || !username) return;
  const key = String(chatId).toLowerCase();
  const uname = String(username).toLowerCase();
  clearTimeout(state._typingTimers[key + '|' + uname]);
  if (state.typingUsers && state.typingUsers[key]) {
    state.typingUsers[key].delete(uname);
    renderChatSidebar();
  }
  renderTypingIndicator();
}

// วาดแถบ "X กำลังพิมพ์..." เหนือช่องพิมพ์ของแชทที่เปิดอยู่ (ใช้ #unifiedTypingIndicator ที่มีในหน้าเว็บ พร้อมจุดเคลื่อนไหว)
function renderTypingIndicator() {
  const box = $('unifiedTypingIndicator'), text = $('unifiedTypingText');
  if (!box || !text) return;
  const cur = state.currentChat && state.currentChat.id != null ? String(state.currentChat.id).toLowerCase() : null;
  const set = cur && state.typingUsers ? state.typingUsers[cur] : null;
  const names = set ? [...set].map(u => state.typingNames[u] || u) : [];
  try { updateChatHeaderStatus(); } catch (e) { }
  if (!names.length) { box.classList.add('hidden'); return; }
  let label;
  if (names.length === 1) label = `${names[0]} กำลังพิมพ์...`;
  else if (names.length === 2) label = `${names[0]} และ ${names[1]} กำลังพิมพ์...`;
  else label = `${names[0]}, ${names[1]} และอีก ${names.length - 2} คนกำลังพิมพ์...`;
  text.textContent = label;
  const wasHidden = box.classList.contains('hidden');
  box.classList.remove('hidden');
  // ถ้าผู้ใช้อ่านอยู่ท้ายแชท ให้เลื่อนตามเพื่อไม่ให้แถบนี้ดันข้อความขึ้นจนหลุดสายตา
  if (wasHidden && typeof groupChatMessages !== 'undefined' && groupChatMessages) {
    const nearBottom = groupChatMessages.scrollHeight - groupChatMessages.scrollTop - groupChatMessages.clientHeight < 120;
    if (nearBottom) requestAnimationFrame(() => { groupChatMessages.scrollTop = groupChatMessages.scrollHeight; });
  }
}

async function sendReadSignal() {
  const chat = state.currentChat;
  if (!chat || !chat.id || !state.groupChat.messages.length) return;

  // Find the highest message ID in the current batch
  let maxId = 0;
  state.groupChat.messages.forEach(m => {
    if (m.id > maxId) {
      maxId = m.id;
    }
  });

  if (maxId === 0) return;
  // Prevent duplicate signals for same maxId
  if (state.groupChat.lastReadId === maxId) return;

  try {
    await fetch('/api/chat/read', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        type: chat.type,
        id: chat.id,
        max_id: maxId
      })
    });
    state.groupChat.lastReadId = maxId;
  } catch (e) { }
}

// Status / Init
async function loadStatus() {
  try {
    const data = await apiFetch('/api/status');
    state.apiKeySet = data.api_key_set;
    const providerName = data.provider ? data.provider.toUpperCase() : 'GEMINI';
    const q = data.quota_info || {};

    // บอกเฉพาะตอนมีปัญหา
    const noKey = !data.api_key_set && providerName === 'GEMINI';
    if (statusBadge) statusBadge.textContent = noKey ? 'ยังไม่ได้ตั้งค่า AI' : q.embedding_quota_hit ? 'วันนี้ค้นเอกสารครบโควตาแล้ว' : '';
    if (noKey) showApiModal();
    state.isAdmin = !!data.is_admin;
    state.isSuperAdmin = !!data.is_superadmin;
    state.canViewKB = !!data.can_view_kb;
    state.canEditKB = !!data.can_edit_kb;
    state.canDeleteKB = !!data.can_delete_kb;
    state.canViewFinancial = !!data.can_view_financial;
    state.canManageSales = !!data.can_manage_sales;
    state.canClaimExpense = data.can_claim_expense !== false;
    state.canManageLeave = !!data.can_manage_leave;
    state.canViewLeaveCalendar = !!data.can_view_leave_calendar;
    state.canManageAttendance = !!data.can_manage_attendance;
    state.isTeamLead = !!data.is_team_lead;
    state.canBroadcastLine = !!data.can_broadcast_line;
    state.canManagePeak = !!data.can_manage_peak;
    state.canIssueSalaryCert = !!data.can_issue_salary_cert;
    state.canUseAI = data.can_use_ai !== false;
    state.canClaimExpense = data.can_claim_expense !== false;
    state.user = data.user;
    state.username = data.user;
    if (typeof sidebarDisplayName !== 'undefined' && sidebarDisplayName && (!sidebarDisplayName.textContent || sidebarDisplayName.textContent === 'Loading...')) {
      sidebarDisplayName.textContent = data.display_name || data.user || 'User';
    }
    state.appSettings = data.app_settings || {};
    state.hasOrg = data.has_org === true;
    state.orgId = data.org_id ?? null;
    state.isOrgAdmin = data.org_role === 'admin';
    state.isOrgOwner = !!data.is_org_owner;
    state.orgPlan = data.org_plan || 'free';
    state.orgFeatures = data.org_features || {};
    state.disabledModules = new Set(Array.isArray(data.disabled_modules) ? data.disabled_modules : []);

    const noOrgEl = document.getElementById('noOrgOverlay');
    if (noOrgEl) noOrgEl.classList.toggle('hidden', state.hasOrg);

    // Calculate server offset if provided
    if (data.server_time) {
      const serverDate = parseServerDate(data.server_time);
      state.serverOffset = serverDate.getTime() - Date.now();
      console.log("⏱️ Server Clock Offset:", state.serverOffset, "ms");
    }

    toggleAdminFeatures(state.isAdmin, state.isSuperAdmin);
    if (typeof updateDynamicSuggestions === 'function') {
      const _sug = document.getElementById('suggestions');
      if (_sug && !_sug.classList.contains('hidden')) updateDynamicSuggestions();
    }

    // Join personal WebRTC / realtime notification room
    if (socket && state.user) {
      console.log("👤 Joining personal room via loadStatus:", state.user);
      socket.emit('join', { room: 'user_' + String(state.user).toLowerCase() });
    }
    window._lastStatusSyncAt = Date.now();

    // Sync UI with settings if needed
    const uploadBtn = $('uploadFilesBtn');
    if (uploadBtn) {
      if (typeof canEditKB === 'function' && canEditKB()) uploadBtn.classList.remove('hidden');
      else uploadBtn.classList.add('hidden');
    }
  } catch (e) {
    if (statusBadge) statusBadge.textContent = 'เชื่อมต่อไม่ได้';
  }
}

function toggleAdminFeatures(isAdmin, isSuperAdmin) {
  // nav-admin (แผงควบคุม): แสดงสำหรับ system admin ทุกคน
  const navAdmin = $('nav-admin');
  if (navAdmin) navAdmin.classList.toggle('hidden', !isSuperAdmin);
  const navAdminMobile = $('nav-admin-mobile');
  if (navAdminMobile) navAdminMobile.classList.toggle('hidden', !isSuperAdmin);

  // ปุ่มที่เฉพาะ superadmin เท่านั้น
  const superAdminElements = [
    changeKeyBtn,
    $('nav-reconciliation'),
    $('nav-super-admin'),
    $('nav-superadmin-mobile')
  ];
  superAdminElements.forEach(el => {
    if (el) el.classList.toggle('hidden', !isSuperAdmin);
  });

  // nav-org (จัดการองค์กร): แสดงสำหรับ org admin หรือ system admin ทั้ง Desktop และ Mobile (รองรับการสลับองค์กร/เลื่อนสิทธิ์แบบ real-time)
  const canOrgNav = !!(state.isOrgAdmin || isAdmin);
  const navOrg = $('nav-org');
  if (navOrg) navOrg.classList.toggle('hidden', !canOrgNav);
  const navOrgMobile = $('nav-org-mobile');
  if (navOrgMobile) navOrgMobile.classList.toggle('hidden', !canOrgNav);

  // หนังสือรับรองเงินเดือน: เมนูอิสระใต้หมวดงานและทีม (แสดงเฉพาะผู้มีสิทธิ์และเมื่อโมดูลเปิดใช้งาน)
  const canSalaryCert = isSuperAdmin || state.isOrgOwner || state.canIssueSalaryCert;

  // แสดงหมวด "ผู้ดูแล" หากมีสิทธิ์ใดๆ ในหมวดนี้อย่างน้อย 1 เมนู
  const navGroupAdmin = $('nav-group-admin');
  if (navGroupAdmin) {
    const showAdminGroup = isSuperAdmin || state.isOrgAdmin || state.isOrgOwner || state.canBroadcastLine;
    navGroupAdmin.classList.toggle('hidden', !showAdminGroup);
  }

  // Financial, Drive, Sales/CRM, KB/Wiki, and Receipt Replacement nav permissions (Desktop + Mobile — เคารพติ๊กจริงแม้เป็น Admin)
  const canFinancial = isSuperAdmin || state.isOrgOwner || state.canViewFinancial;
  const canSales = isSuperAdmin || state.isOrgOwner || state.canManageSales;
  const canReceiptRepl = canFinancial || state.canClaimExpense !== false;
  const canKbView = isSuperAdmin || state.isOrgOwner || state.canViewKB;
  const canKbEdit = isSuperAdmin || state.isOrgOwner || state.canEditKB;
  const canReplyAst = isSuperAdmin || state.isOrgOwner || state.canUseAI !== false;

  const _toggleBoth = (id, show) => {
    const d = $(id), m = $(`${id}-mobile`);
    if (d) d.classList.toggle('hidden', !show);
    if (m) m.classList.toggle('hidden', !show);
  };
  const _modOn = mod => !(state.disabledModules && state.disabledModules.has(mod));
  _toggleBoth('nav-salary-cert', _modOn('salary-cert'));
  _toggleBoth('nav-kanban', _modOn('kanban'));
  _toggleBoth('nav-meetings', _modOn('meetings'));
  _toggleBoth('nav-whiteboard', _modOn('whiteboard'));
  _toggleBoth('nav-kb', canKbView);
  _toggleBoth('nav-viz', canKbView && _modOn('viz'));
  _toggleBoth('nav-reply-assistant', canReplyAst && _modOn('reply-assistant'));
  _toggleBoth('nav-dashboard', canFinancial && _modOn('dashboard'));
  const canExpenseClaim = (canFinancial || state.canClaimExpense !== false) && _modOn('dashboard');
  _toggleBoth('nav-expense-claim', canExpenseClaim);
  _toggleBoth('nav-quotation', canSales && _modOn('quotation'));
  _toggleBoth('nav-crm', canSales && _modOn('crm'));
  _toggleBoth('nav-receipt-replacement', canReceiptRepl && _modOn('receipt-replacement'));
  _toggleBoth('nav-plan', isSuperAdmin || state.isOrgOwner || state.isOrgAdmin);

  const showWorkKnowGroup = canKbView || _modOn('kanban') || _modOn('meetings') || _modOn('whiteboard');
  const navWorkGroup = $('nav-group-work');
  if (navWorkGroup) navWorkGroup.classList.toggle('hidden', !showWorkKnowGroup);
  if ($('mobile-group-know-title')) $('mobile-group-know-title').classList.toggle('hidden', !showWorkKnowGroup);
  if ($('mobile-group-know')) $('mobile-group-know').classList.toggle('hidden', !showWorkKnowGroup);

  const wikiWriteBtn = $('wikiWriteBtn');
  if (wikiWriteBtn) wikiWriteBtn.classList.toggle('hidden', !canKbEdit);
  const wikiEditBtn = $('wikiEditBtn');
  if (wikiEditBtn) wikiEditBtn.classList.toggle('hidden', !canKbEdit);

  const showBizMoneyGroup = (canSales && (_modOn('crm') || _modOn('quotation')))
    || (canReplyAst && _modOn('reply-assistant'))
    || (canFinancial && _modOn('dashboard'))
    || canExpenseClaim
    || (canReceiptRepl && _modOn('receipt-replacement'));
  const navMoneyGroup = $('nav-group-money');
  if (navMoneyGroup) navMoneyGroup.classList.toggle('hidden', !showBizMoneyGroup);
  const mobMoneyTitle = $('mobile-group-money-title');
  const mobMoneyGrid = $('mobile-group-money');
  if (mobMoneyTitle) mobMoneyTitle.classList.toggle('hidden', !showBizMoneyGroup);
  if (mobMoneyGrid) mobMoneyGrid.classList.toggle('hidden', !showBizMoneyGroup);

  // ซ่อนการ์ดบนหน้าหลักให้ตรงกับสิทธิ์และโมดูลที่เปิดใช้
  const showHomeKanban = _modOn('kanban');
  if ($('homeKanbanKpi')) $('homeKanbanKpi').classList.toggle('hidden', !showHomeKanban);
  if ($('homeTasksCard')) $('homeTasksCard').classList.toggle('hidden', !showHomeKanban);
  const showHomeFinance = canFinancial && _modOn('dashboard');
  if ($('dashDriveKpi')) $('dashDriveKpi').classList.toggle('hidden', !showHomeFinance);
  if ($('homeFinanceKpi')) $('homeFinanceKpi').classList.toggle('hidden', !showHomeFinance);
  if ($('homeKbKpi')) $('homeKbKpi').classList.toggle('hidden', !canKbView);
  const recentFilesCard = $('dashRecentFiles')?.closest('.ui-card');
  if (recentFilesCard) recentFilesCard.classList.toggle('hidden', !canKbView);
  if ($('homeRecentFilesCard')) $('homeRecentFilesCard').classList.toggle('hidden', !canKbView);

  // LINE Groups & Broadcast nav permission (Desktop + Mobile + sub-tabs)
  const canLineAdmin = !!(isSuperAdmin || state.isOrgOwner || state.isOrgAdmin || isAdmin);
  const canLineBroadcast = !!(isSuperAdmin || state.isOrgOwner || state.canBroadcastLine);
  _toggleBoth('nav-line-groups', canLineAdmin || canLineBroadcast);
  if ($('lineTabGroups')) $('lineTabGroups').classList.toggle('hidden', !canLineAdmin);
  if ($('lineTabCard')) $('lineTabCard').classList.toggle('hidden', !canLineAdmin);
  if ($('lineTabBot')) $('lineTabBot').classList.toggle('hidden', !canLineAdmin);
  if ($('lineTabSend')) $('lineTabSend').classList.toggle('hidden', !(canLineAdmin || canLineBroadcast));

  // อนุมัติคำขอลา: Admin/Owner ใช้ใน "จัดการองค์กร → อนุมัติการลา" เป็นหลัก · HR ที่ไม่ใช่ Admin ยังใช้แท็บใน #view-leave ได้
  const canApproveLeave = !!(isSuperAdmin || state.isOrgOwner || state.canManageLeave);
  const canOpenOrg = !!(isSuperAdmin || state.isOrgOwner || state.isOrgAdmin || isAdmin);
  const orgLeaveTab = $('orgNavTab-leave');
  if (orgLeaveTab) orgLeaveTab.classList.toggle('hidden', !canApproveLeave);
  const showLeaveTabInLeaveView = canApproveLeave && !canOpenOrg;
  const leaveApproveTab = $('leaveApproveTab');
  if (leaveApproveTab) leaveApproveTab.classList.toggle('hidden', !showLeaveTabInLeaveView);
  const leaveApproveQuick = $('leaveApproveQuickBtn');
  if (leaveApproveQuick) leaveApproveQuick.classList.toggle('hidden', !showLeaveTabInLeaveView);
  if (!showLeaveTabInLeaveView && $('leaveApproveCard') && !$('leaveApproveCard').classList.contains('hidden')) {
    $('leaveApproveCard').classList.add('hidden');
    $('leaveMine')?.classList.remove('hidden');
  }

  // HR Attendance Management tab directly inside #view-attendance (unlocks non-admin HR with can_manage_attendance)
  const canManageAtt = !!(isSuperAdmin || state.isOrgOwner || state.canManageAttendance);
  if ($('attViewTabs')) $('attViewTabs').classList.toggle('hidden', !canManageAtt);
  if ($('attHrTab')) $('attHrTab').classList.toggle('hidden', !canManageAtt);
  if (!canManageAtt && $('attHrManageCard') && !$('attHrManageCard').classList.contains('hidden')) {
    $('attHrManageCard').classList.add('hidden');
    $('attMinePane')?.classList.remove('hidden');
  }

  // Per-org custom category manager buttons (Org Admin / Owner / SuperAdmin)
  const canManageCats = !!(isSuperAdmin || state.isOrgOwner || state.isOrgAdmin);
  const manageFeedBtn = $('manageFeedCatsBtn');
  if (manageFeedBtn) manageFeedBtn.classList.toggle('hidden', !canManageCats);
  const manageCalBtn = $('manageCalendarCatsBtn');
  if (manageCalBtn) manageCalBtn.classList.toggle('hidden', !canManageCats);

  // Leave Calendar tab permission (SuperAdmin / Owner / can_view_leave_calendar / Team Lead)
  const canLeaveCal = !!(isSuperAdmin || state.isOrgOwner || state.canViewLeaveCalendar || state.isTeamLead);
  const leaveCalTab = $('leaveCalendarTitle');
  const leaveCalCard = $('leaveCalendarCard');
  if (leaveCalTab) {
    leaveCalTab.classList.toggle('hidden', !canLeaveCal);
    if (canLeaveCal && !isSuperAdmin && !state.isOrgOwner && !state.canViewLeaveCalendar && state.isTeamLead) {
      leaveCalTab.textContent = 'ปฏิทินวันลาทีมของฉัน';
    } else if (canLeaveCal) {
      leaveCalTab.textContent = 'ปฏิทินวันลาของทีม';
    }
  }
  if (!canLeaveCal && leaveCalCard && !leaveCalCard.classList.contains('hidden')) {
    leaveCalCard.classList.add('hidden');
    const leaveMine = $('leaveMine');
    if (leaveMine) leaveMine.classList.remove('hidden');
    const mineBtn = document.querySelector('#view-leave .ui-tabs [data-pane="leaveMine"]');
    if (mineBtn) mineBtn.classList.add('active');
    if (leaveCalTab) leaveCalTab.classList.remove('active');
  }
}


function selectPersona(id) {
  state.activePersona = (state.personas || []).find(x => x.id == id) || null;
  renderPersonas();
}
window.selectPersona = selectPersona;

function renderPersonas() {
  const active = state.activePersona;
  if ($('activePersonaName')) $('activePersonaName').textContent = active ? active.name : '';
  if (!$('personaList')) return;
  $('personaList').innerHTML = [{ id: null, name: 'ทั่วไป' }, ...(state.personas || [])].map(p => {
    const on = p.id == (active ? active.id : null);
    return `<button type="button" class="ui-row ${on ? 'on' : ''}" onclick="selectPersona(${p.id === null ? null : Number(p.id)})"><span class="grow">${escHtml(p.name)}${p.description ? `<small>${escHtml(p.description)}</small>` : ''}</span>${on ? '<i data-lucide="check"></i>' : ''}</button>`;
  }).join('');
  initIcons();
}

// ป้ายชนิดไฟล์สีต่างกัน ดูปราดเดียวรู้ว่า PDF ตาราง หรือเอกสาร
function fileTile(f) {
  const ext = String(f.type || String(f.name).split('.').pop() || '').replace('.', '').toLowerCase();
  const kind = ext === 'pdf' ? 'pdf' : /^(xlsx?|csv|ods)$/.test(ext) ? 'sheet' : /^(docx?|odt|rtf)$/.test(ext) ? 'doc'
    : /^(png|jpe?g|gif|webp|heic)$/.test(ext) ? 'img' : '';
  return `<span class="ftile ${kind}" aria-hidden="true">${escHtml(ext.slice(0, 4).toUpperCase() || 'FILE')}</span>`;
}
const sizeText = b => !b ? '' : b < 1048576 ? `${Math.max(1, Math.round(b / 1024))} KB` : `${(b / 1048576).toFixed(1)} MB`;

function _formatThaiHonorific(rawName) {
  const n = String(rawName || '').trim();
  if (!n) return '';
  if (/^(คุณ|นาย|นางสาว|นาง|ดร\.|นพ\.|ทพ\.|พญ\.|ผศ\.|รศ\.|ศ\.)/.test(n)) return n;
  return `คุณ ${n}`;
}

async function loadDashboard() {
  const setText = (id, value) => { const el = $(id); if (el) el.textContent = value; };
  const setList = (id, rows, empty) => { const el = $(id); if (el) el.innerHTML = rows.join('') || `<p class="ui-empty">${empty}</p>`; };

  try {
    const data = await apiGetCached('/api/dashboard/data');
    if (data.ok) {
      const hour = new Date().getHours();
      const hello = hour < 5 || hour >= 19 ? 'สวัสดีตอนค่ำ' : hour >= 16 ? 'สวัสดีตอนเย็น' : hour < 12 ? 'สวัสดีตอนเช้า' : 'สวัสดีตอนบ่าย';
      const time = hour < 5 || hour >= 19 ? 'night' : hour < 10 ? 'morning' : hour < 16 ? '' : 'evening';
      $('sky').classList.remove('morning', 'evening', 'night');
      if (time) $('sky').classList.add(time);
      $('sky').style.setProperty('--sun', `${Math.abs(hour - 12) * 14 - 40}px`);   // เที่ยงอยู่สูงสุด
      const _greetWho = _formatThaiHonorific(state.displayName || state.username || state.user || '');
      setText('dashGreeting', _greetWho ? `${hello} ${_greetWho}` : hello);

      setText('dashDate', new Date().toLocaleDateString('th-TH', { weekday: 'long', day: 'numeric', month: 'long' }));
      setText('lunchAsk', `${hour < 10 ? 'เช้า' : hour < 15 ? 'เที่ยง' : 'เย็น'}นี้กินอะไรดี`);
      setText('dashAISummary', 'กำลังสรุปสิ่งที่ควรรู้วันนี้');
      apiGetCached('/api/dashboard/briefing')
        // ข้อความขึ้นต้นด้วย ⚠️ คือ AI ใช้งานไม่ได้ ผู้ใช้แก้เองไม่ได้ จึงไม่แสดง
        .then(b => setText('dashAISummary', b.ok && !b.briefing.startsWith('⚠') ? b.briefing : ''))
        .catch(() => setText('dashAISummary', ''));

      apiGetCached('/api/org/announcements').then(ann => {
        const latest = ann.ok && ann.announcements && ann.announcements[0];
        $('dashLatestAnnouncement')?.classList.toggle('hidden', !latest);
        if (!latest) return;
        setText('dashAnnTitle', latest.title);
        setText('dashAnnContent', latest.content);
        const when = serverDate(latest.created_at).toLocaleDateString('th-TH', { day: 'numeric', month: 'short' });
        setText('dashAnnMeta', `${latest.priority === 'important' ? 'สำคัญ · ' : ''}ประกาศโดย ${latest.created_by_name || latest.created_by} · ${when}`);
      }).catch(err => console.error('Failed to load dashboard announcement:', err));

      setText('dashStatUsers', data.stats.total_users);
      setText('dashStatFiles', data.stats.total_files);
      setText('dashStatQueries', data.stats.total_queries);
      setText('dashStatDriveFiles', data.stats.drive_files || 0);
      setText('dashStatTotalAmount', '฿' + new Intl.NumberFormat('th-TH', { maximumFractionDigits: 2 }).format(data.stats.total_amount || 0));
      // แยกตามหมวด แสดงเมื่อชี้ที่ช่องไฟล์ใน Drive
      const driveCats = Object.entries(data.drive_categories || {}).map(([name, count]) => `${name} ${Number(count)}`);
      setText('dashDriveCategoryStats', driveCats.join(' · '));
      if ($('dashDriveKpi')) $('dashDriveKpi').title = driveCats.join(', ');

      setList('dashRecentFiles', data.recent_files.map(f => `
        <button type="button" class="ui-row" onclick="showView('kb')">
          ${fileTile(f)}
          <span class="grow"><b class="clip" title="${escHtml(f.name)}">${escHtml(f.name)}</b><small>${[sizeText(f.size), f.timestamp && formatRelativeTime(f.timestamp)].filter(Boolean).join(' · ')}</small></span>
        </button>`), `<i data-lucide="folder-open"></i>ยังไม่มีเอกสารในคลัง<button type="button" class="ui-link" onclick="showView('kb')">อัปโหลดเอกสาร</button>`);

      if (data.office_location) state.officeLocation = data.office_location;
      lucide.createIcons();
    }
    loadHomePendingApprovals();
    loadHomeMyRequests();
    loadHomeMyKanbanTasks();
  } catch (e) {
    console.error('Dash Error:', e);
  }

  loadSchedules();   // ตาราง 7 วันและงานที่ยังไม่เสร็จ
  loadAttendanceToday();
  fetchWeather();
}

// ─── View Management ────────────────────────
function switchView(viewId) {
  // ── Permission guard: block unauthorized view access ──────────
  const _ADMIN_VIEWS = ['stats', 'line-manager', 'reconciliation'];
  const _SUPERADMIN_VIEWS = ['super-admin', 'admin'];

  if (viewId === 'super-admin' && !state.isSuperAdmin) {
    toast('เฉพาะ Super Admin เท่านั้น', 'error');
    return;
  }
  if (viewId === 'admin' && !state.isSuperAdmin && !state.isAdmin) {
    toast('เฉพาะผู้ดูแลระบบเท่านั้น', 'error');
    return;
  }
  if (_ADMIN_VIEWS.includes(viewId) && !state.isAdmin && !state.isOrgAdmin) {
    toast('เฉพาะ Admin เท่านั้นที่มีสิทธิ์เข้าถึงส่วนนี้', 'error');
    return;
  }
  if (viewId === 'org' && !state.isOrgAdmin && !state.isAdmin) {
    toast('เฉพาะ Admin องค์กรเท่านั้น', 'error');
    return;
  }
  if (viewId === 'line-groups' && !state.isOrgAdmin && !state.isAdmin && !state.canBroadcastLine) {
    toast('เฉพาะ Admin องค์กรหรือผู้มีสิทธิ์ส่งประกาศ LINE เท่านั้น', 'error');
    return;
  }
  if (_isModuleDisabled(viewId)) {
    toast('โมดูลนี้ถูกปิดใช้งานในองค์กรนี้ (ผู้ดูแลสามารถเปิดได้ในจัดการองค์กร → โมดูลที่เปิดใช้)', 'warning');
    if (viewId !== 'home') switchView('home');
    return;
  }
  const _hasFin = !!(state.isSuperAdmin || state.isOrgOwner || state.canViewFinancial);
  const _hasSales = !!(state.isSuperAdmin || state.isOrgOwner || state.canManageSales);
  const _hasReceiptRepl = _hasFin || state.canClaimExpense !== false;
  if (['drive', 'dashboard', 'wht'].includes(viewId) && !_hasFin) {
    toast('เฉพาะผู้ดูแลองค์กรหรือผู้มีสิทธิ์การเงินเท่านั้นที่เข้าถึงหน้านี้ได้', 'error');
    if (viewId !== 'home') switchView('home');
    return;
  }
  if (['quotation', 'crm'].includes(viewId) && !_hasSales) {
    toast('เฉพาะผู้ดูแลองค์กรหรือผู้มีสิทธิ์การขาย/ลูกค้า (CRM) เท่านั้นที่เข้าถึงหน้านี้ได้', 'error');
    if (viewId !== 'home') switchView('home');
    return;
  }
  if (viewId === 'reply-assistant' && !state.isSuperAdmin && !state.isOrgOwner && state.canUseAI === false) {
    toast('บัญชีของคุณถูกปิดสิทธิ์การใช้งาน AI ในองค์กรนี้', 'error');
    if (viewId !== 'home') switchView('home');
    return;
  }
  if (['viz', 'csv-explorer'].includes(viewId) && !(state.isSuperAdmin || state.isOrgOwner || state.canViewKB)) {
    toast('คุณไม่มีสิทธิ์เข้าถึงข้อมูลในคลังความรู้', 'error');
    if (viewId !== 'home') switchView('home');
    return;
  }
  if (viewId === 'receipt-replacement' && !_hasReceiptRepl) {
    toast('คุณไม่มีสิทธิ์เข้าถึงหน้าใบแทนใบเสร็จ', 'error');
    if (viewId !== 'home') switchView('home');
    return;
  }
  // ─────────────────────────────────────────────────────────────

  if (viewId === 'messages') { if (typeof openMobileChat === 'function') openMobileChat(); return; }
  if (viewId === 'profile') viewId = 'settings';
  if (viewId === 'line-manager') { viewId = 'line-groups'; switchLineSubTab('flex'); }
  if (viewId === 'stats' || viewId === 'security-audit') viewId = 'admin';
  if (viewId === 'csv-explorer') { viewId = 'viz'; showDvTab('table'); }

  // ── Knowledge Base Sub-tabs Delegation ──────────────────────
  if (viewId === 'search' || viewId === 'summary' || viewId === 'crawler') {
    state._delegatingKBTab = viewId;
    switchView('kb');
    state._delegatingKBTab = null;
    if (typeof switchKBSubTab === 'function') {
      switchKBSubTab(viewId);
    }
    return;
  }

  console.log("🚀 Switching view to:", viewId);
  state.currentView = viewId;
  closeMobileChat();

  // Sync URL hash
  if (window.location.hash.replace('#', '') !== viewId) {
    history.replaceState(null, null, '#' + viewId);
  }

  // Highlight active menu item
  const navItems = document.querySelectorAll('.nav-item, #nav-notifications');
  if (navItems) {
    navItems.forEach(btn => {
      btn.classList.toggle('active', btn.dataset.view === viewId);
    });
  }

  // Cross-view nav highlighting (views merged into parent hub nav item)
  const _crossNavMap = {
    'csv-explorer': 'nav-viz',
    'search': 'nav-kb', 'summary': 'nav-kb', 'crawler': 'nav-kb', 'wiki': 'nav-kb',
    'wht': 'nav-dashboard', 'drive': 'nav-dashboard',
    'admin': 'nav-super-admin', 'stats': 'nav-super-admin',
  };
  if (_crossNavMap[viewId]) {
    const _crossBtn = document.getElementById(_crossNavMap[viewId]);
    if (_crossBtn) _crossBtn.classList.add('active');
  }

  // เปิดกลุ่มเมนูที่มีหน้านี้อยู่
  const _navGroup = document.querySelector('#navSidebar .nav-item.active')?.closest('details');
  if (_navGroup) _navGroup.open = true;

  document.querySelectorAll('.view').forEach(sec => {
    const isTarget = sec.id === `view-${viewId}`;
    sec.classList.toggle('hidden', !isTarget);
    if (isTarget) {
      sec.classList.remove('animate-in', 'fade-in', 'zoom-in-95', 'duration-200');
      void sec.offsetWidth; // trigger reflow for smooth animation restart
      sec.classList.add('animate-in', 'fade-in', 'zoom-in-95', 'duration-200');
    }
  });

  // Sync mobile bottom nav active state
  document.querySelectorAll('.mobile-nav-btn[data-mobile-view]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.mobileView === viewId);
  });

  // Update mobile header title
  const _VIEW_TITLES = {
    home: 'หน้าหลัก', chat: 'AI แชท', kb: 'คลังความรู้', calendar: 'ปฏิทิน',
    feed: 'ฟีดทีม', dashboard: 'การเงินองค์กร', quotation: 'ใบเสนอราคา',
    wht: 'ภงด. WHT', 'receipt-replacement': 'ใบแทนใบเสร็จ', crm: 'CRM ลูกค้า',
    'reply-assistant': 'ช่วยตอบแชทลูกค้า',
    kanban: 'Kanban Board', meetings: 'บันทึกประชุม', viz: 'วิเคราะห์ข้อมูล',
    wiki: 'Internal Wiki', drive: 'Google Drive', search: 'ค้นหา AI',
    summary: 'สรุป AI', leave: 'ลางาน', 'salary-cert': 'หนังสือรับรองเงินเดือน', settings: 'การตั้งค่า',
    attendance: 'ลงเวลาเข้างาน',
    profile: 'โปรไฟล์', notifications: 'การแจ้งเตือน', plan: 'จัดการแพ็กเกจ',
    admin: 'แผงควบคุม', 'super-admin': 'Super Admin', whiteboard: 'ไวท์บอร์ด',
    'csv-explorer': 'CSV Explorer', stats: 'สถิติ',
  };
  const _mobileTitle = document.getElementById('mobileHeaderTitle');
  if (_mobileTitle) {
    _mobileTitle.style.opacity = '0';
    requestAnimationFrame(() => {
      _mobileTitle.textContent = _VIEW_TITLES[viewId] || 'OrgChat';
      _mobileTitle.style.opacity = '1';
    });
  }

  // 🔔 FIX: Reset currentChat if we left the chat area to allow notifications
  // This tells the system we are no longer viewing the chat window
  if (viewId !== 'dm' && viewId !== 'ai-chat') {
    if (state.currentChat && state.currentChat.id) {
      console.log("👋 Leaving chat room:", state.currentChat.id);
      stopChatPolling();
      state.lastActiveChat = { ...state.currentChat };
      state.currentChat = { type: null, id: null, name: null };
    }
  }

  // 🔔 Restore previous active chat when returning to DM if no chat is currently selected
  if (viewId === 'dm') {
    if ((!state.currentChat || !state.currentChat.id) && state.lastActiveChat && state.lastActiveChat.id) {
      const prev = state.lastActiveChat;
      setTimeout(() => {
        if (typeof switchChat === 'function') {
          switchChat(prev.type, prev.id, prev.name, prev.avatarUrl);
        }
      }, 50);
    }
  }

  if (viewId === 'home') loadDashboard();
  if (viewId === 'search') {
    if (searchInput) searchInput.focus();
  }
  if (viewId === 'notifications') loadNotifications();
  if (viewId === 'viz') initViz();
  if (viewId === 'calendar') { loadContentCategories('calendar'); loadSchedules(); }
  if (viewId === 'feed') { loadContentCategories('feed'); }
  if (viewId === 'kanban') loadKanbanBoard();
  if (viewId === 'wiki') loadWikiPages();
  if (viewId === 'dashboard') { if (typeof loadDashboardData === 'function') loadDashboardData(); }
  if (viewId === 'settings') loadMySettings();
  if (viewId === 'plan') { if (typeof initPlanView === 'function') initPlanView(); }
  if (viewId === 'admin') loadOpenPane('view-admin');
  if (viewId === 'super-admin') {
    const iframe = document.getElementById('super-admin-iframe');
    if (iframe && (iframe.src === 'about:blank' || iframe.src === '' || !iframe.getAttribute('src') || iframe.getAttribute('src') === 'about:blank')) {
      iframe.src = '/admin/super';
    }
  }
  if (viewId === 'kb') {
    if (typeof loadDriveStorageQuota === 'function' && (state.isSuperAdmin || state.isOrgOwner || state.canEditKB)) {
      loadDriveStorageQuota(false);
    }
    if (!state._delegatingKBTab && typeof switchKBSubTab === 'function') {
      switchKBSubTab('files');
    }
    loadFiles();
  }
  if (viewId === 'drive') loadDriveContents(state.drive.currentFolderId);
  if (viewId === 'whiteboard') initWhiteboard();
  if (viewId === 'leave') loadLeaveData();
  if (viewId === 'attendance') { if (typeof initAttendanceSystem === 'function') initAttendanceSystem(); }
  if (viewId === 'quotation') switchQtTab('list');
  if (viewId === 'crm') { loadCrmCustomers(); loadCrmDeals(); }
  if (viewId === 'wht') loadWhtSummary();
  if (viewId === 'meetings') loadMeetings();
  if (viewId === 'org') { loadOrgMembers(); loadOpenPane('view-org'); }
  if (viewId === 'receipt-replacement') docInit($('docReplacement'));
  if (viewId === 'salary-cert' && typeof initSalaryCertView === 'function') initSalaryCertView();
  if (viewId === 'reply-assistant') initReplyAssistantView();
  if (viewId === 'line-groups') {
    loadOpenPane('view-line-groups');
  }

  // ─── Feed Auto-Refresh ───────────────────────
  // Clear any existing feed poll interval when changing views
  if (state.feedPollInterval) {
    clearInterval(state.feedPollInterval);
    state.feedPollInterval = null;
  }
  if (viewId === 'feed') {
    loadPosts();
    loadDailyDigest();
    // Auto-refresh feed every 15 seconds so poll votes & new posts update live
    state.feedPollInterval = setInterval(() => {
      // Only refresh if feed view is still active
      if (state.currentView === 'feed' && $('loginOverlay')?.classList.contains('hidden')) {
        // กำลังอ่านหรือเขียนความเห็นอยู่ หรือกำลังใช้งานในฟีด ไม่โหลดทับ
        if (!document.querySelector('#feedPosts [id^="comments-"]:not(.hidden)')) loadPosts(state.currentFeedCategory || 'All', true);
      } else {
        clearInterval(state.feedPollInterval);
        state.feedPollInterval = null;
      }
    }, 15000);
  }

  // Auto-hide sidebar on mobile after navigation
  if (window.innerWidth < 1024) toggleSidebar(false);
}

async function loadHistory(isBackground = false) {
  if (isBackground && state.sending) return; // อย่าวาดใหม่ทับคำตอบที่กำลังพิมพ์
  try {
    const data = await apiFetch('/api/history');
    if (data.history) {
      const historyHash = JSON.stringify(data.history);
      // Skip rendering if no changes and it's a background fetch
      if (isBackground && state.lastRendered.mainHistory === historyHash) return;
      state.lastRendered.mainHistory = historyHash;

      state.history = data.history;

      if (state.history.length > 0) {
        chatArea.innerHTML = '';
        suggestions.classList.add('hidden');

        // Intelligent Scroll: Check if user is at the bottom BEFORE rendering
        const isAtBottom = chatArea.scrollHeight - chatArea.scrollTop <= chatArea.clientHeight + 50;

        state.history.forEach(msg => {
          const { displayHtml, calendarData, reconcileData } = parseAIActions(msg.text);
          const msgEl = appendMessage(msg.role, displayHtml, msg.sources || [], false, msg.id);

          if (calendarData) {
            renderCalendarActionUI(msgEl, calendarData);
          }
          if (reconcileData) {
            renderReconcileActionUI(msgEl, reconcileData);
          }
        });

        // Auto-scroll if it was a manual load OR if user was already at bottom
        if (!isBackground || isAtBottom) {
          setTimeout(() => scrollToBottom('auto', false), 50);
        }
      } else {
        showWelcome();
      }
    }
  } catch (e) {
    if (!isBackground) {
      console.error('Failed to load history:', e);
      showWelcome();
    }
  }
}

// ─── Global Search Functionality ────────────────────
const TYPE_ICON = { post: 'layout-list', schedule: 'calendar', message: 'message-square', dm: 'mail', kb: 'folder-open' };

const TYPE_LABEL = { post: 'โพสต์', schedule: 'ปฏิทิน', message: 'ข้อความกลุ่ม', dm: 'DM', kb: 'คลังข้อมูล' };

const TYPE_COLOR = {
  post: 'text-indigo-600  bg-indigo-50  dark:bg-indigo-900/20  border-indigo-100  dark:border-indigo-800',
  schedule: 'text-amber-600   bg-amber-50   dark:bg-amber-900/20   border-amber-100   dark:border-amber-800',
  message: 'text-teal-600    bg-teal-50    dark:bg-teal-900/20    border-teal-100    dark:border-teal-800',
  dm: 'text-pink-600    bg-pink-50    dark:bg-pink-900/20    border-pink-100    dark:border-pink-800',
  kb: 'text-brand-600   bg-brand-50   dark:bg-brand-900/20   border-brand-100   dark:border-brand-800',
};

// ─── Chat ─────────────────────────────────────
function showWelcome() {
  chatArea.innerHTML = `
    <div id="welcomeScreen">
      ${$('face-ok').innerHTML}
      <h2>อยากรู้อะไร ถามได้เลย</h2>
      <p class="ui-muted">AI ค้นคำตอบจากเอกสารและข้อมูลขององค์กรคุณ</p>
    </div>`;
  updateDynamicSuggestions();
  suggestions.classList.remove('hidden');
}

// แหล่งอ้างอิงมาหลังตอบเสร็จ (เฉพาะไฟล์ที่ใช้ตอบจริง): ใส่ลงในฟองคำตอบที่สร้างไว้แล้ว โดยใช้มาร์กอัปเดียวกับ appendMessage
function sourcesHtml(sources) {
  const seen = new Set();
  const files = sources.filter(s => s.type !== 'image').filter(s => {
    const key = [s.file_id, s.name || s.source, s.location].join('|');
    return !seen.has(key) && seen.add(key);
  });
  const images = sources.filter(s => s.type === 'image');
  if (!files.length && !images.length) return '';
  return `
    <details class="src-block">
      <summary>ที่มา ${files.length || ''}</summary>
      ${files.map(s => {
        const name = s.name || s.source || 'เอกสาร';
        const drive = /^https:\/\/(drive|docs)\.google\.com\//.test(s.drive_link || '') ? _safeUrl(s.drive_link) : '';
        return `
      <div class="ui-row">
        <i data-lucide="file-text"></i>
        <button type="button" class="grow" onclick="openPdfViewer('${_jsq(s.file_id)}', '${_jsq(name)}', '${_jsq(s.location)}')"><b>${escHtml(name)}</b>${s.location && s.location !== 'Document' ? `<small>${escHtml(s.location)}</small>` : ''}</button>
        ${drive ? `<a class="ui-link" href="${drive}" target="_blank" rel="noopener">เปิดใน Drive</a>` : ''}
      </div>`;
      }).join('')}
      ${images.map(s => `<img src="${_safeUrl(s.url)}" onclick="openLightbox('${_jsq(s.url)}')" alt="รูปที่ใช้ตอบ">`).join('')}
    </details>`;
}

function _attachSources(botEl, srcs) {
  if (!botEl) return;
  botEl.querySelector('.src-block')?.remove();
  botEl.querySelector('.action-panel').insertAdjacentHTML('beforebegin', sourcesHtml(srcs || []));
  initIcons();
}

// รูปประจำตัว AI: ฟองแชทหน้ายิ้มตัวเดียวกับหน้าว่างของแอป
const AI_AVATAR = `<span class="ai-ava" aria-hidden="true"><svg viewBox="0 0 160 140"><path class="body" d="M44 10h72a34 34 0 0 1 34 34v34a34 34 0 0 1-34 34H64l-26 24a4 4 0 0 1-7-3v-23.500A34 34 0 0 1 10 78V44a34 34 0 0 1 34-34Z"/><path d="M50 58q8-12 16 0M94 58q8-12 16 0M62 76q18 18 36 0"/></svg></span>`;

const _calmMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

// ใส่จุดกระพริบไว้ท้ายตัวอักษรตัวสุดท้ายของคำตอบที่กำลังพิมพ์
function _placeCaret(prose) {
  let el = prose;
  while (el.lastElementChild && !['PRE', 'TABLE', 'IMG', 'BR', 'HR'].includes(el.lastElementChild.tagName)) {
    const tail = el.lastChild;
    if (tail && tail.nodeType === 3 && tail.textContent.trim()) break;
    el = el.lastElementChild;
  }
  el.insertAdjacentHTML('beforeend', '<span class="ai-caret" aria-hidden="true"></span>');
}

function appendMessage(role, html, sources = [], scroll = true, msgId = null) {
  const isUser = role === 'user';
  const row = document.createElement('div');
  row.className = `ai-msg ${isUser ? 'me' : 'bot'}`;
  if (msgId) row.dataset.id = msgId;

  const list = sources || [];
  const images = isUser ? list.filter(s => s.type === 'image') : [];
  const places = isUser ? list.filter(s => s.type === 'location' || (s.latitude != null && s.longitude != null)) : [];
  const act = (cls, icon, label, extra = '') => `<button type="button" class="ui-icon ${cls}" ${extra} title="${label}" aria-label="${label}"><i data-lucide="${icon}"></i></button>`;

  row.innerHTML = `
    ${isUser ? '' : AI_AVATAR}
    ${images.map(s => `<img src="${_safeUrl(s.url)}" onclick="openLightbox('${_jsq(s.url)}')" alt="รูปที่แนบ">`).join('')}
    ${places.map(p => renderLocationCard(p, { isPost: false })).join('')}
    ${isUser && !html ? '' : `<div class="prose">${html}</div>`}
    ${isUser ? '' : sourcesHtml(list)}
    <div class="action-panel hidden"></div>
    <div class="acts">
      ${act('copy-msg-btn', 'copy', 'คัดลอก')}
      ${act('translate-msg-btn', 'languages', 'แปลภาษา')}
      ${isUser ? '' : act('speak-btn', 'volume-2', 'อ่านให้ฟัง') + act('fb-btn', 'thumbs-up', 'คำตอบดี', 'data-val="1"') + act('fb-btn', 'thumbs-down', 'คำตอบไม่ดี', 'data-val="-1"')}
      ${act('del-msg-btn', 'trash-2', 'ลบ')}
    </div>`;
  chatArea.appendChild(row);

  const text = () => row.querySelector('.prose')?.innerText || '';
  row.querySelector('.translate-msg-btn').onclick = e => translateChatMessage(e.currentTarget);
  row.querySelector('.copy-msg-btn').onclick = () => navigator.clipboard.writeText(text()).then(() => toast('คัดลอกแล้ว', 'success'), () => toast('คัดลอกไม่สำเร็จ', 'error'));
  row.querySelector('.del-msg-btn').onclick = () => deleteChatMessage('ai', Number(row.dataset.id), row);
  if (!isUser) row.querySelector('.speak-btn').onclick = () => speakTextThai(text());
  row.querySelectorAll('.fb-btn').forEach(btn => {
    btn.onclick = async () => {
      await fetch('/api/feedback', { method: 'POST', body: JSON.stringify({ value: Number(btn.dataset.val) }), headers: { 'Content-Type': 'application/json' } });
      row.querySelectorAll('.fb-btn').forEach(b => b.classList.toggle('on', b === btn));
      toast('ขอบคุณสำหรับความเห็น', 'success');
    };
  });

  initIcons();
  initMiniLocationMaps();
  if (scroll) scrollToBottom('auto');
  return row;
}

async function deleteChatMessage(ctype, mid, el) {
  if (!await showConfirm('ลบข้อความ', 'ต้องการลบข้อความนี้ใช่หรือไม่?', { type: 'danger', confirmText: 'ลบข้อความ' })) return;
  try {
    const res = await fetch(`/api/chat/delete/${ctype}/${mid}`, { method: 'DELETE' });
    const data = await res.json();
    if (data.ok) {
      el.classList.add('animate-out', 'fade-out', 'zoom-out-95');
      setTimeout(() => {
        el.remove();
        // If it's a re-renderable state, update it
        if (ctype === 'ai') {
          state.history = state.history.filter(m => m.id !== mid);
          if (chatArea.children.length === 0) showWelcome();
        } else {
          state.groupChat.messages = state.groupChat.messages.filter(m => m.id !== mid);
        }
      }, 300);
      toast('ลบข้อความเรียบร้อยแล้ว', 'info');
    } else {
      toast(data.error || 'ลบไม่สำเร็จ', 'error');
    }
  } catch (e) {
    toast('เกิดข้อผิดพลาดในการเชื่อมต่อ', 'error');
  }
}

async function editChatMessage(ctype, mid, row) {
  const bubble = row && row.querySelector('.chat-bubble');
  const msg = state.groupChat.messages.find(m => m.id === mid);
  if (!bubble || !msg) return;
  bubble.innerHTML = `
    <form class="edit">
      <textarea class="ui-input" rows="2" aria-label="แก้ไขข้อความ"></textarea>
      <div class="ui-actions"><button type="button" class="ui-btn">ยกเลิก</button><button class="ui-btn main">บันทึก</button></div>
    </form>`;
  const redraw = () => { state.lastRendered.messages = ''; renderChatMessages(); };
  const input = bubble.querySelector('textarea');
  input.value = msg.text;
  input.focus();
  bubble.querySelector('button').onclick = redraw;
  bubble.querySelector('form').onsubmit = async e => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    try {
      const res = await apiFetch(`/api/chat/edit/${ctype}/${mid}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) });
      if (!res.ok) throw new Error(res.error || '');
      Object.assign(msg, { text, edited_at: msg.edited_at || new Date().toISOString() });
      redraw();
    } catch (err) {
      toast('แก้ไขไม่สำเร็จ ' + err.message, 'error');
    }
  };
}

async function toggleRoomMessagePin(mid) {
  const ctype = state.currentChat.type || 'room';
  try {
    const res = await apiFetch(`/api/chat/pin/${ctype}/${mid}`, { method: 'POST' });
    if (res.ok) {
      toast('ดำเนินการปักหมุดเรียบร้อย', 'info');
      // Update local state for immediate feedback
      const msg = state.groupChat.messages.find(m => m.id === mid);
      if (msg) {
        msg.is_pinned = !msg.is_pinned;
        renderChatMessages();
      }
    } else {
      toast(res.statusText || 'ปักหมุดไม่สำเร็จ', 'error');
    }
  } catch (e) { console.error(e); }
}

// แถว "AI กำลังคิด": หน้ายิ้มขยับ จุดสามจุดเด้ง และบอกว่ากำลังทำอะไรอยู่
const THINK_STEPS = ['กำลังอ่านคำถาม', 'กำลังค้นในข้อมูลขององค์กร', 'กำลังเรียบเรียงคำตอบ'];

function showTyping() {
  removeTyping();
  const row = document.createElement('div');
  row.className = 'ai-msg bot think new';
  row.id = 'typingRow';
  row.setAttribute('role', 'status');
  row.innerHTML = `${AI_AVATAR}
    <div class="ai-think"><span class="ai-dots"><i></i><i></i><i></i></span><span class="ai-think-text">${THINK_STEPS[0]}</span></div>`;
  chatArea.appendChild(row);
  let step = 0;
  row._timer = setInterval(() => {
    if (step < THINK_STEPS.length - 1) setThinking(THINK_STEPS[++step]);
    else clearInterval(row._timer);
  }, 2400);
  scrollToBottom('auto');
}

function setThinking(text) {
  const label = $('typingRow')?.querySelector('.ai-think-text');
  if (!label || label.textContent === text) return;
  label.classList.remove('swap');
  void label.offsetWidth; // เริ่มแอนิเมชันใหม่
  label.textContent = text;
  label.classList.add('swap');
}

function removeTyping() {
  const el = $('typingRow');
  if (el) {
    clearInterval(el._timer);
    el.remove();
  }
}

const chatAttachBtn = $('chatAttachBtn');

const chatImageInput = $('chatImageInput');

const chatImagePreview = $('chatImagePreview');

const chatImageThumbnail = $('chatImageThumbnail');

const removeChatImage = $('removeChatImage');

if (removeChatImage) {
  removeChatImage.onclick = () => {
    state.pendingImage = null;
    state.pendingMime = null;
    chatImageInput.value = '';
    chatImagePreview.classList.add('hidden');
  };
}

async function sendMessage(text) {
  if (state.sending || (!text.trim() && !state.pendingImage && !state.pendingLocation)) return;
  if (!state.apiKeySet) { showApiModal(); return; }

  const welcome = $('welcomeScreen');
  if (welcome) welcome.remove();
  suggestions.classList.add('hidden');

  state.sending = true;
  sendBtn.disabled = true;
  msgInput.disabled = true;

  // Add visual indication of image or location in chat bubble if present
  let displayContext = [];
  if (state.pendingImage) {
    displayContext.push({
      type: 'image',
      url: state.pendingImage,
      name: 'Image for analysis'
    });
  }
  if (state.pendingLocation) {
    displayContext.push({
      type: 'location',
      name: state.pendingLocation.name,
      address: state.pendingLocation.address,
      latitude: state.pendingLocation.latitude,
      longitude: state.pendingLocation.longitude
    });
  }

  appendMessage('user', markdownToHtml(text), displayContext, true).classList.add('new');
  state.history.push({ role: 'user', text, sources: displayContext });
  saveHistory();

  // 🔔 Play Send Chime & Haptic
  if (window.soundEngine) {
    window.soundEngine.playSendChime();
  }

  showTyping();
  let revealFrame = 0;

  try {
    const payload = {
      message: text,
      history: state.history,
      persona_id: state.activePersona ? state.activePersona.id : null,
      image_data: state.pendingImage,
      mime_type: state.pendingMime,
      location: state.pendingLocation
    };

    // Reset pending image & location UI immediately
    if (removeChatImage) removeChatImage.click();
    clearMainChatLocation();

    const response = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    // Handle plan/usage limit responses
    if (response.status === 403) {
      const errData = await response.json().catch(() => ({}));
      removeTyping();
      if (errData.error === 'usage_limit_reached' || errData.error === 'upgrade_required' || errData.error === 'feature_not_available') {
        showUpgradePrompt(errData);
        return;
      }
      throw new Error(errData.message || 'ไม่มีสิทธิ์เข้าถึง');
    }

    if (!response.ok) throw new Error('Network response was not ok');

    const reader = response.body.getReader();
    const decoder = new TextDecoder();

    let botMsgEl = null;
    let botText = '';
    let sources = [];
    let userMsgEl = $('typingRow')?.previousElementSibling || chatArea.lastElementChild;
    let botId = null;
    let streamTruncated = false;
    let truncatedMsg = '';

    // ค่อยๆ เผยคำตอบทีละนิดให้ลื่น แม้ข้อมูลจะมาเป็นก้อน ยิ่งค้างเยอะยิ่งเร่งให้ทัน
    let shown = 0;
    const atBottom = () => chatArea.scrollHeight - chatArea.scrollTop <= chatArea.clientHeight + 80;
    const reveal = () => {
      revealFrame = 0;
      const prose = botMsgEl?.querySelector('.prose');
      if (!prose || shown >= botText.length) return;
      const follow = atBottom();
      shown = _calmMotion() ? botText.length : Math.min(botText.length, shown + Math.max(2, Math.ceil((botText.length - shown) / 14)));
      // อย่าตัดสระหรือวรรณยุกต์ไทยออกจากพยัญชนะ
      while (shown < botText.length && /[ัิ-ฺ็-๎]/.test(botText[shown])) shown++;
      prose.innerHTML = markdownToHtml(botText.slice(0, shown));
      _placeCaret(prose);
      if (follow) chatArea.scrollTop = chatArea.scrollHeight;
      if (shown < botText.length) revealFrame = requestAnimationFrame(reveal);
    };

    let buffer = '';
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      let lines = buffer.split('\n');
      buffer = lines.pop(); // Keep partial line in buffer

      for (const line of lines) {
        let trimmed = line.trim();
        if (!trimmed.startsWith('data: ')) continue;

        const jsonStr = trimmed.substring(6).trim();
        if (!jsonStr) continue;

        try {
          const data = JSON.parse(jsonStr);
          if (data.error) throw new Error(data.error);
          if (data.truncated) {
            streamTruncated = true;
            truncatedMsg = data.message || 'การเชื่อมต่อ AI ขัดข้องชั่วคราว คำตอบอาจไม่ครบ กรุณากดลองใหม่อีกครั้งค่ะ';
          }
          if (data.sources) {
            sources = data.sources;
            if (!botMsgEl && sources.length) setThinking(`เจอข้อมูล ${sources.length} ชิ้น กำลังเรียบเรียงคำตอบ`);
          }
          if (data.sources_final) { try { _attachSources(botMsgEl, sources); } catch (e) { console.warn('attach sources failed', e); } }
          if (data.user_id && userMsgEl) {
            userMsgEl.dataset.id = data.user_id;
            const lastMsg = state.history[state.history.length - 1];
            if (lastMsg && lastMsg.role === 'user') lastMsg.id = data.user_id;
          }
          if (data.bot_id) {
            botId = data.bot_id;
            if (botMsgEl) {
              botMsgEl.dataset.id = data.bot_id;
            }
          }
          if (data.content) {
            botText += data.content;

            // 🎵 Play streaming tick
            if (window.soundEngine) {
              window.soundEngine.playStreamTick();
            }

            if (!botMsgEl) {
              // แทนแถว "กำลังคิด" ด้วยฟองคำตอบตรงตำแหน่งเดิม หน้ายิ้มจึงอยู่ที่เดิม
              const wasAtBottom = atBottom();
              removeTyping();
              botMsgEl = appendMessage('bot', '', sources, false, botId);
              botMsgEl.classList.add('streaming');
              if (wasAtBottom) chatArea.scrollTop = chatArea.scrollHeight;
            }

            if (!revealFrame) revealFrame = requestAnimationFrame(reveal);
          }
        } catch (je) {
          console.warn('Chunk parse error:', je, jsonStr);
        }
      }
    }

    removeTyping();
    // รอให้ตัวอักษรที่ค้างอยู่ค่อยๆ แสดงจนครบก่อน (ถ้าแท็บถูกซ่อน ข้ามไปเลย)
    while (botMsgEl && shown < botText.length && !document.hidden) {
      if (!revealFrame) revealFrame = requestAnimationFrame(reveal);
      await new Promise(r => setTimeout(r, 32));
    }
    cancelAnimationFrame(revealFrame);
    botMsgEl?.classList.remove('streaming');

    // Display the complete bot message once streaming is done to finalize parsing (actions etc)
    if (botText) {
      // 🔔 Play Bot Completion Chime & Haptic
      if (window.soundEngine) {
        window.soundEngine.playReceiveChime();
      }

      const { displayHtml, calendarData, reconcileData } = parseAIActions(botText);

      if (botMsgEl) {
        const bubbleText = botMsgEl.querySelector('.prose');
        if (bubbleText) bubbleText.innerHTML = displayHtml;
        if (calendarData) renderCalendarActionUI(botMsgEl, calendarData);
        if (reconcileData) renderReconcileActionUI(botMsgEl, reconcileData);
        initIcons();
      } else {
        botMsgEl = appendMessage('bot', displayHtml, sources, false, botId);
        botMsgEl.classList.add('new');
        if (calendarData) renderCalendarActionUI(botMsgEl, calendarData);
        if (reconcileData) renderReconcileActionUI(botMsgEl, reconcileData);
      }

      state.history.push({ role: 'bot', text: botText, sources: sources, id: botId });
      // Keep history manageable (last 20 messages) to speed up Pi communication
      if (state.history.length > 20) {
        state.history = state.history.slice(-20);
      }
      saveHistory();

      if (streamTruncated && botMsgEl) {
        const warnRow = document.createElement('div');
        warnRow.className = 'ai-truncated-notice';
        warnRow.style.cssText = 'margin-top:8px;font-size:13px;color:var(--warn,#d97706);display:flex;align-items:center;gap:8px;flex-wrap:wrap;';
        const warnTxt = document.createElement('span');
        warnTxt.textContent = truncatedMsg || 'การเชื่อมต่อ AI ขัดข้องชั่วคราว คำตอบอาจไม่ครบ กรุณากดลองใหม่อีกครั้งค่ะ';
        const retryBtn = document.createElement('button');
        retryBtn.type = 'button';
        retryBtn.className = 'ui-btn';
        retryBtn.style.cssText = 'padding:3px 10px;font-size:12px;';
        retryBtn.textContent = 'ถามใหม่';
        retryBtn.onclick = () => sendMessage(text);
        warnRow.append(warnTxt, retryBtn);
        (botMsgEl.querySelector('.prose') || botMsgEl).appendChild(warnRow);
      }

      // 🌟 Update Dynamic Suggestion Chips based on latest interaction
      if (!streamTruncated) {
        updateDynamicSuggestions(botText, text);
      }

      // 🔊 Auto-Speak TTS if enabled
      if (_isAutoSpeakEnabled && !streamTruncated) {
        speakTextThai(botText);
      }
    }

    // Final scroll
    scrollToBottom('smooth', false);

  } catch (e) {
    removeTyping();
    let msg = e.message;
    if (msg.includes('429') || msg.toLowerCase().includes('quota')) {
      msg = 'ตอนนี้มีคนใช้ AI เยอะ รอประมาณ 1 นาทีแล้วลองใหม่';
    }
    appendMessage('bot', `<p class="bad">${escHtml(msg)}</p>`).classList.add('new');
  } finally {
    cancelAnimationFrame(revealFrame);
    chatArea.querySelectorAll('.ai-msg.streaming').forEach(el => {
      el.classList.remove('streaming');
      el.querySelector('.ai-caret')?.remove();
    });
    state.sending = false;
    sendBtn.disabled = false;
    msgInput.disabled = false;
    msgInput.focus();
    initIcons();
  }
}

/**
 * Renders an interactive confirmation panel for AI-suggested calendar events.
 */
function renderCalendarActionUI(msgEl, data) {
  const panel = msgEl.querySelector('.action-panel');
  if (!panel) return;
  panel.classList.remove('hidden');
  panel.innerHTML = `
    <div class="ui-row">
      <i data-lucide="calendar-plus"></i>
      <span class="grow"><b>${escHtml(data.title)}</b><small>${escHtml(data.date)} ${escHtml(data.time || '')}</small></span>
      <button type="button" class="ui-btn cancel-cal-btn">ไม่ใช้</button>
      <button type="button" class="ui-btn main confirm-cal-btn">เพิ่มในปฏิทิน</button>
    </div>`;
  initIcons();

  panel.querySelector('.cancel-cal-btn').onclick = () => panel.classList.add('hidden');
  panel.querySelector('.confirm-cal-btn').onclick = async e => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const res = await apiFetch('/api/schedules', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: data.title, date: data.date, time: data.time, desc: data.desc || 'บันทึกโดย AI (OrgChat)', category_id: null })
      });
      if (!res || !res.ok) throw new Error((res && res.error) || '');
      panel.innerHTML = '<p class="ok">เพิ่มในปฏิทินแล้ว</p>';
      loadSchedules();
    } catch (err) {
      toast('เพิ่มในปฏิทินไม่สำเร็จ ' + err.message, 'error');
      btn.disabled = false;
    }
  };
}

/**
 * Renders an interactive confirmation panel for Financial Reconciliation.
 * Allows user to edit fields before saving to Google Sheets.
 */
function renderReconcileActionUI(msgEl, data) {
  const panel = msgEl.querySelector('.action-panel');
  if (!panel) return;
  const [d, m, y] = (data.date || '').split('/');
  const date = y ? `${y.length === 2 ? '20' + y : y}-${m.padStart(2, '0')}-${d.padStart(2, '0')}` : data.date || '';
  const category = { Slip: 'สลิปโอนเงิน', Invoice: 'ใบเสร็จ/ใบกำกับภาษี', Receipt: 'ใบเสร็จ/ใบกำกับภาษี', Statement: 'สเตตเมนต์' }[data.category || 'Slip'] || data.category;

  panel.classList.remove('hidden');
  panel.innerHTML = `
    <form class="ui-card ui-form two">
      <h3 class="all">บันทึกค่าใช้จ่าย</h3>
      <label>วันที่<input type="date" name="date" class="ui-input" value="${escHtml(date)}"></label>
      <label>ยอดเงิน (บาท)<input type="number" step="0.01" name="net_amount" class="ui-input" value="${escHtml(data.amount || data.net_amount || '')}"></label>
      <label>ร้านค้าหรือผู้รับเงิน<input type="text" name="receiver" class="ui-input" value="${escHtml(data.merchant || data.receiver || '')}"></label>
      <label>เลขผู้เสียภาษี<input type="text" name="tax_id" class="ui-input" inputmode="numeric" value="${escHtml(data.tax_id || '')}"></label>
      <label class="all">ประเภทเอกสาร
        <select name="category" class="ui-input">${['สลิปโอนเงิน', 'ใบเสร็จ/ใบกำกับภาษี', 'สเตตเมนต์', 'อื่นๆ'].map(c => `<option ${c === category ? 'selected' : ''}>${c}</option>`).join('')}</select>
      </label>
      <div class="ui-actions all">
        <button type="button" class="ui-btn">ยกเลิก</button>
        <button class="ui-btn main">บันทึกลง Google Sheets</button>
      </div>
    </form>`;

  const form = panel.querySelector('form');
  panel.querySelector('button[type=button]').onclick = () => panel.classList.add('hidden');
  form.onsubmit = async e => {
    e.preventDefault();
    const btn = form.querySelector('.main');
    btn.disabled = true;
    try {
      const res = await apiFetch('/api/reconcile/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          extracted_data: { ...data, ...Object.fromEntries(new FormData(form)) },
          summary: data.summary || 'บันทึกโดย AI (OrgChat)',
          file_link: data.file_link || '-'
        })
      });
      if (!res || !res.ok) throw new Error((res && res.error) || '');
      panel.innerHTML = '<p class="ok">บันทึกลง Google Sheets แล้ว</p>';
    } catch (err) {
      toast('บันทึกไม่สำเร็จ ' + err.message, 'error');
      btn.disabled = false;
    }
  };
}

if (exportBtn) {
  exportBtn.addEventListener('click', () => {
    if (!state.history.length) { toast('ไม่มีประวัติให้ส่งออก', 'info'); return; }

    const lines = ["# OrgChat Conversation Export\n"];
    state.history.forEach(msg => {
      const role = msg.role === 'user' ? 'User' : 'AI';
      lines.push(`## ${role}\n${msg.text}\n`);
    });

    const content = lines.join('\n');
    const blob = new Blob([content], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `orgchat_export.md`;
    a.click();
  });
}

// Chat Export
if (exportBtn) {
  exportBtn.onclick = () => {
    if (!state.history.length) { toast('ไม่มีประวัติสนทนาให้ส่งออก', 'info'); return; }
    toast('กำลังสร้างไฟล์ส่งออก...', 'info');
    window.location.href = '/api/export';
  };
}

// ─── Input handlers ───────────────────────────
if (sendBtn && msgInput) {
  sendBtn.addEventListener('click', () => {
    const text = msgInput.value.trim();
    if (text) { msgInput.value = ''; autoResize(); sendMessage(text); }
  });
}

if (msgInput) {
  msgInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      const text = msgInput.value.trim();
      if (text) { msgInput.value = ''; autoResize(); sendMessage(text); }
    }
  });

  msgInput.addEventListener('input', (e) => {
    autoResize();

    // 🔊 Mechanical Typing Click Sound
    if (window.soundEngine) {
      window.soundEngine.playTypingClick();
    }

    const val = msgInput.value;
    const lastAt = val.lastIndexOf('@');
    if (lastAt !== -1 && lastAt >= val.length - 1) {
      // Simple mention trigger
      // toast('ใช้ @ เพื่อระบุชื่อผู้ใช้', 'info');
    }

    // (สถานะ "กำลังพิมพ์" ของแชทคนอื่นส่งจากช่อง groupChatInput — ช่องนี้คือแชท AI ไม่ต้องส่ง)
  });
}

// Mobile Viewport / Keyboard handling
if (msgInput) {
  msgInput.addEventListener('focus', () => {
    // Delay scroll to allow keyboard animation to complete
    setTimeout(() => {
      scrollToBottom('smooth');
    }, 300);
  });
}

// Visual Viewport resize handler — keeps chat input visible when mobile keyboard opens
if (window.visualViewport) {
  window.visualViewport.addEventListener('resize', () => {
    const vv = window.visualViewport;
    const chatWrap = document.getElementById('chatInputContainer');
    if (chatWrap) {
      // Push input up by the gap between layout bottom and visual viewport bottom
      const offsetBottom = window.innerHeight - vv.height - vv.offsetTop;
      chatWrap.style.paddingBottom = offsetBottom > 0 ? offsetBottom + 'px' : '';
    }
    if (state.currentView === 'chat') {
      scrollToBottom('auto', true);
    }
  });
}

function autoResize() {
  msgInput.style.height = 'auto';
  msgInput.style.height = Math.min(msgInput.scrollHeight, 120) + 'px';
}

clearChatBtn.addEventListener('click', async () => {
  if (!await askFirst('ล้างแชทนี้ใช่ไหม', 'ล้างแชท')) return;
  const data = await apiFetch('/api/history/clear', { method: 'POST' });
  if (data.ok) {
    state.history = [];
    showWelcome();
    suggestions.classList.remove('hidden');
    toast('ล้างประวัติการสนทนาเรียบร้อย', 'info');
  }
});

// ─── Dynamic AI Suggestion Chips & Smart Voice Mode ──────────────
let recognition = null;
let _isAutoSpeakEnabled = localStorage.getItem('orgchat_auto_speak') === 'true';
let _isContinuousVoiceMode = false;

// Initialize Auto-Speak Button state
function showAutoSpeakState() {
  $('autoSpeakState').textContent = _isAutoSpeakEnabled ? 'เปิดอยู่' : 'ปิดอยู่';
}
showAutoSpeakState();
$('autoSpeakBtn').addEventListener('click', () => {
  _isAutoSpeakEnabled = !_isAutoSpeakEnabled;
  localStorage.setItem('orgchat_auto_speak', _isAutoSpeakEnabled);
  if (!_isAutoSpeakEnabled && window.speechSynthesis) window.speechSynthesis.cancel();
  showAutoSpeakState();
});

/**
 * Speaks text out loud using high quality Edge-TTS with Web Speech fallback
 */
let _currentTtsAudio = null;
let _ttsSession = 0;               // เพิ่มทุกครั้งที่สั่งหยุด/เริ่มพูดใหม่ เพื่อยกเลิกคิวเสียงเก่า
let _voiceTtsWarned = false;

function _stopAllSpeech() {
  _ttsSession++;
  if (_currentTtsAudio) { try { _currentTtsAudio.pause(); } catch (e) { } _currentTtsAudio = null; }
  if ('speechSynthesis' in window) { try { window.speechSynthesis.cancel(); } catch (e) { } }
}

/** ตัดข้อความเป็นประโยคสั้นๆ (≤ maxLen) เพื่อเริ่มพูดประโยคแรกไว และดึงเสียงประโยคถัดไปล่วงหน้า */
function _splitForSpeech(text, maxLen = 150) {
  const parts = text
    .split(/(?<=[.!?…。])\s+|\n+|(?<=ค่ะ|คะ|ครับ|นะคะ|นะครับ|จ้ะ|จ้า)\s+/)
    .map(p => p.trim()).filter(Boolean);
  const out = [];
  let cur = '';
  for (const p of parts) {
    if ((cur + ' ' + p).trim().length <= maxLen) { cur = (cur + ' ' + p).trim(); continue; }
    if (cur) out.push(cur);
    if (p.length <= maxLen) { cur = p; continue; }
    // ประโยคยาวมาก: ตัดที่ช่องว่างใกล้ maxLen
    let rest = p;
    while (rest.length > maxLen) {
      let cut = rest.lastIndexOf(' ', maxLen);
      if (cut < maxLen * 0.5) cut = maxLen;
      out.push(rest.slice(0, cut).trim());
      rest = rest.slice(cut).trim();
    }
    cur = rest;
  }
  if (cur) out.push(cur);
  return out;
}

async function _fetchTtsBlob(chunk, session) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 15000);
  try {
    const res = await fetch('/api/tts', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: chunk }), signal: ctl.signal
    });
    if (!res.ok || session !== _ttsSession) return null;
    return await res.blob();
  } catch (e) {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

function _playBlob(blob, session) {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    _currentTtsAudio = audio;
    const done = (ok) => { URL.revokeObjectURL(url); if (_currentTtsAudio === audio) _currentTtsAudio = null; resolve(ok); };
    audio.onended = () => done(true);
    audio.onerror = () => done(false);
    if (session !== _ttsSession) { done(false); return; }
    audio.play().catch(() => done(false));   // บล็อก autoplay → ถือว่าเล่นไม่ได้ แล้วไปต่อที่ประโยคถัดไป/ข้อความ
  });
}

function _speakWithBrowserVoice(chunk, session) {
  return new Promise((resolve) => {
    if (!('speechSynthesis' in window)) { resolve(false); return; }
    const thai = window.speechSynthesis.getVoices().find(v => /^th/i.test(v.lang));
    if (!thai) { resolve(false); return; }         // ไม่มีเสียงไทยในเครื่อง → อย่าอ่านไทยด้วยเสียงภาษาอื่น (ฟังไม่รู้เรื่อง)
    const u = new SpeechSynthesisUtterance(chunk);
    u.lang = 'th-TH'; u.voice = thai; u.rate = 1.05;
    u.onend = () => resolve(true);
    u.onerror = () => resolve(false);
    if (session !== _ttsSession) { resolve(false); return; }
    window.speechSynthesis.speak(u);
  });
}

/**
 * พูดข้อความ: ตัดเป็นประโยค → ประโยคแรกเริ่มเล่นทันที ระหว่างเล่นดึงประโยคถัดไปล่วงหน้า (ลดการรอเสียงจาก ~5–15 วิ เหลือ ~2–3 วิ)
 * ลำดับ: Edge-TTS (เซิร์ฟเวอร์) → เสียงไทยในเบราว์เซอร์ (ถ้ามี) → ไม่พูด (แสดงเป็นข้อความอย่างเดียว)
 */
async function speakTextThai(text) {
  if (!text) return;
  _stopAllSpeech();
  const session = _ttsSession;

  const cleanText = text
    .replace(/```[\s\S]*?```/g, '')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/https?:\/\/\S+/g, '')
    .replace(/[*#_~>]/g, '')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}]/gu, '')
    .replace(/\s+/g, ' ')
    .trim();
  if (!cleanText) return;

  const chunks = _splitForSpeech(cleanText).slice(0, 8);   // ไม่เกิน ~1,000 ตัวอักษร (ตัดที่ขอบประโยค ไม่ตัดกลางคำ)

  let spoken = 0;
  let next = _fetchTtsBlob(chunks[0], session);
  for (let i = 0; i < chunks.length; i++) {
    const blob = await next;
    if (session !== _ttsSession) return;                  // ผู้ใช้สั่งหยุด/พูดใหม่แล้ว
    next = (i + 1 < chunks.length) ? _fetchTtsBlob(chunks[i + 1], session) : null;
    let ok = false;
    if (blob) ok = await _playBlob(blob, session);
    if (!ok && session === _ttsSession) ok = await _speakWithBrowserVoice(chunks[i], session);
    if (ok) spoken++;
  }
  if (session !== _ttsSession) return;

  if (!spoken && !_voiceTtsWarned) {
    _voiceTtsWarned = true;
    toast('เสียงตอบกลับใช้ไม่ได้ชั่วคราว (แสดงเป็นข้อความแทน) — ตรวจว่าเซิร์ฟเวอร์ติดตั้ง edge-tts เวอร์ชันล่าสุด', 'warning');
  }
}

/**
 * Dynamically updates the quick-action suggestion chips under the chat box
 * based on the conversation context and AI response
 */
function updateDynamicSuggestions(lastBotText = '', userQuery = '') {
  const suggestionsBox = document.getElementById('suggestions');
  if (!suggestionsBox) return;

  const dis = state.disabledModules || new Set();
  const canAtt = !!(state.canManageAttendance || state.isOrgOwner || state.isSuperAdmin);
  const canLeaveMgr = !!(state.canManageLeave || state.isOrgOwner || state.isSuperAdmin);
  const canFin = !!(state.canViewFinancial || state.isOrgOwner || state.isSuperAdmin);

  const defaultChips = [];
  if (canAtt || canLeaveMgr) {
    defaultChips.push({
      label: 'เช็กเข้างาน & ลาวันนี้',
      hint: 'ใครยังไม่เข้างาน มาสาย หรือลาบ้าง',
      icon: 'user-check',
      query: 'วันนี้ใครยังไม่เข้างาน มีใครมาสาย หรือมีใครลาบ้าง'
    });
  } else {
    defaultChips.push({
      label: 'สรุปวันนี้ของฉัน',
      hint: 'เวลาเข้างาน วันลา และนัดหมาย',
      icon: 'sun',
      query: 'สรุปเวลาเข้างาน สิทธิ์วันลา และนัดหมายวันนี้ของฉันให้หน่อย'
    });
  }

  if (!dis.has('kanban')) {
    defaultChips.push({
      label: 'งาน Kanban ค้าง/เลยกำหนด',
      hint: 'ติดตามงานที่ต้องเร่งทำ',
      icon: 'kanban',
      query: 'งาน Kanban ที่ฉันเข้าถึงได้ มีงานไหนค้างหรือเลยกำหนดบ้าง'
    });
  }

  if (canFin && !dis.has('dashboard')) {
    defaultChips.push({
      label: 'คำขอเบิกค้างอนุมัติ',
      hint: 'ยอดรอพิจารณาและภาพรวมเดือนนี้',
      icon: 'receipt',
      query: 'เดือนนี้มีใบขอเบิกเงินค้างอนุมัติกี่รายการ ยอดรวมเท่าไหร่'
    });
  } else {
    defaultChips.push({
      label: 'เช็กสถานะคำขอของฉัน',
      hint: 'ใบลาและใบขอเบิกเงินล่าสุด',
      icon: 'clipboard-check',
      query: 'เช็กสถานะใบลาและคำขอเบิกเงินล่าสุดของฉันให้หน่อย'
    });
  }

  if (defaultChips.length < 4) {
    defaultChips.push({
      label: 'สรุปไฟล์ล่าสุด',
      hint: 'ค้นหาและสรุปเอกสารในคลัง',
      icon: 'file-text',
      query: 'ช่วยสรุปไฟล์เอกสารล่าสุดในคลังความรู้'
    });
  }

  let chips = [];
  const text = (lastBotText + ' ' + userQuery).toLowerCase();

  // Smart Context Detection
  if (text.includes('ประชุม') || text.includes('นัดหมาย') || text.includes('calendar') || text.includes('ตาราง')) {
    chips = [
      { label: 'เพิ่มนัดหมายใหม่', query: 'ช่วยสร้างนัดหมายใหม่ให้หน่อย' },
      { label: 'ส่งสรุปการประชุม', query: 'ช่วยร่างสรุปประเด็นการประชุมนี้' },
      { label: 'เช็คคิวตลอดสัปดาห์', query: 'สัปดาห์นี้ฉันมีตารางงานอะไรบ้าง' },
      { label: 'แจ้งเตือนเพื่อนร่วมงาน', query: 'ร่างข้อความแจ้งเตือนผู้เข้าร่วมประชุม' }
    ];
  } else if (text.includes('สลิป') || text.includes('ใบเสร็จ') || text.includes('ภาษี') || text.includes('เงิน') || text.includes('ยอด')) {
    chips = [
      { label: 'บันทึกเข้า Google Sheets', query: 'บันทึกรายการยอดเงินนี้ลงชีตให้หน่อย' },
      { label: 'สรุปยอดรวมค่าใช้จ่าย', query: 'สรุปยอดรวมค่าใช้จ่ายเดือนนี้ให้หน่อย' },
      { label: 'เช็คหัก ณ ที่จ่าย (WHT)', query: 'ช่วยตรวจสอบอัตราหัก ณ ที่จ่ายของรายการนี้' },
      { label: 'ดูประวัติสลิป', query: 'ขอดูประวัติการอัปโหลดสลิปล่าสุด' }
    ];
  } else if (text.includes('ประกาศ') || text.includes('ข่าว') || text.includes('แจ้ง')) {
    chips = [
      { label: 'บรอดแคสต์ LINE', query: 'ช่วยตั้งเวลาบรอดแคสต์ข้อความนี้เข้า LINE องค์กร' },
      { label: 'ปรับภาษาให้เป็นทางการ', query: 'ช่วยปรับข้อความนี้ให้สุภาพและเป็นทางการมากขึ้น' },
      { label: 'ย่อให้กระชับ', query: 'ช่วยสรุปให้สั้นกระชับเหลือ 3 บรรทัด' },
      { label: 'แปลเป็นภาษาอังกฤษ', query: 'ช่วยแปลประกาศนี้เป็นภาษาอังกฤษ' }
    ];
  } else if (lastBotText.length > 50) {
    chips = [
      { label: 'อธิบายเพิ่มเติม', query: 'ช่วยขยายความและอธิบายรายละเอียดเพิ่มเติม' },
      { label: 'สรุปเป็นหัวข้อย่อย', query: 'ช่วยสรุปคำตอบข้างต้นเป็น Bullet Points สั้นๆ' },
      { label: 'ร่างเป็นอีเมล', query: 'ช่วยนำข้อมูลนี้ไปร่างเป็นอีเมลแจ้งทีมงาน' },
      { label: 'ถามคำถามอื่น', query: 'วันนี้มีอะไรที่ฉันควรรู้อีกบ้าง' }
    ];
  } else {
    chips = defaultChips;
  }

  // หน้าแชทว่างแสดงเป็นการ์ดมีไอคอนและคำอธิบาย ระหว่างคุยเหลือแค่ชื่อปุ่ม
  suggestionsBox.innerHTML = chips.map(c => `<button type="button" class="ui-btn" data-q="${escHtml(c.query)}">${c.icon ? `<i data-lucide="${c.icon}"></i>` : ''}<span><b>${escHtml(c.label)}</b>${c.hint ? `<small>${escHtml(c.hint)}</small>` : ''}</span></button>`).join('');
  suggestionsBox.querySelectorAll('button').forEach(btn => { btn.onclick = () => sendMessage(btn.dataset.q); });
  initIcons();
}

// ─── Voice Interaction (STT / SpeechRecognition) ──────────────
function getSpeechRecognition() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) return null;

  const rec = new SpeechRecognition();
  rec.lang = 'th-TH';
  rec.continuous = false;
  rec.interimResults = true;
  rec.maxAlternatives = 1;

  rec.onstart = () => {
    if (voiceBtn) {
      voiceBtn.classList.add('on');
      voiceBtn.title = 'หยุดฟัง';
    }
    toast('กำลังฟัง พูดจบแล้วจะส่งให้เอง', 'info');
  };

  rec.onend = () => {
    if (voiceBtn) {
      voiceBtn.classList.remove('on');
      voiceBtn.title = 'พูดแทนพิมพ์';
    }
  };

  rec.onresult = (event) => {
    let interimTranscript = '';
    let finalTranscript = '';
    for (let i = event.resultIndex; i < event.results.length; ++i) {
      if (event.results[i].isFinal) {
        finalTranscript += event.results[i][0].transcript;
      } else {
        interimTranscript += event.results[i][0].transcript;
      }
    }

    if (msgInput) {
      if (interimTranscript && !finalTranscript) {
        msgInput.value = interimTranscript;
        autoResize();
      } else if (finalTranscript) {
        msgInput.value = finalTranscript;
        autoResize();
        setTimeout(() => {
          const currentText = msgInput.value.trim();
          if (currentText) {
            msgInput.value = '';
            autoResize();
            sendMessage(currentText);
          }
        }, 500);
      }
    }
  };

  rec.onerror = (e) => {
    console.error('Speech Recognition Error:', e);
    if (voiceBtn) {
      voiceBtn.classList.remove('on');
      voiceBtn.title = 'พูดแทนพิมพ์';
    }
    if (e.error === 'not-allowed' || e.error === 'permission-denied') {
      toast('กรุณากดอนุญาตให้เว็บไซต์ใช้งานไมโครโฟนในเบราว์เซอร์ค่ะ', 'warning');
    } else if (e.error !== 'no-speech' && e.error !== 'aborted') {
      toast('ไม่สามารถรับข้อมูลจากไมค์ได้ (' + e.error + ')', 'error');
    }
  };

  return rec;
}

if (voiceBtn) {
  voiceBtn.onclick = async () => {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      toast('เบราว์เซอร์ของคุณไม่รองรับการสั่งงานด้วยเสียง กรุณาใช้ Google Chrome หรือ Microsoft Edge', 'error');
      return;
    }

    // Request microphone permission via getUserMedia if not yet granted
    if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        // Release stream right away so SpeechRecognition can take exclusive lock
        stream.getTracks().forEach(track => track.stop());
      } catch (err) {
        console.warn('Microphone permission not granted:', err);
        toast('กรุณากดอนุญาตให้เว็บไซต์เข้าถึงไมโครโฟน (Microphone Permission) ที่แถบ URL ด้านบนค่ะ', 'warning');
        return;
      }
    }

    try {
      if (voiceBtn.classList.contains('on')) {
        if (recognition) recognition.stop();
      } else {
        if (!recognition) {
          recognition = getSpeechRecognition();
        }
        if (recognition) {
          recognition.start();
        }
      }
    } catch (e) {
      console.warn('Recognition start retry:', e);
      try {
        recognition = getSpeechRecognition();
        if (recognition) recognition.start();
      } catch (err) {
        console.error('Failed to start voice recognition:', err);
      }
    }
  };
}

// ─── 🌐 Autonomous Browser Agent Controller ────────────────────
const browserAgentBtn = $('browserAgentBtn');
const browserAgentModal = $('browserAgentModal');
const browserTaskInput = $('browserTaskInput');
const browserTaskProgress = $('browserTaskProgress');
const browserTaskResult = $('browserTaskResult');
const startBrowserTaskBtn = $('startBrowserTaskBtn');

function openBrowserAgentModal() {
  if (browserAgentModal) browserAgentModal.classList.remove('hidden');
  if (browserTaskInput) browserTaskInput.focus();
}
window.openBrowserAgentModal = openBrowserAgentModal;

function closeBrowserAgentModal() {
  if (browserAgentModal) browserAgentModal.classList.add('hidden');
}
window.closeBrowserAgentModal = closeBrowserAgentModal;


async function runBrowserTask() {
  const taskText = (browserTaskInput ? browserTaskInput.value : '').trim();
  if (!taskText) {
    toast('พิมพ์สิ่งที่อยากหาก่อน', 'warning');
    return;
  }

  if (browserTaskProgress) browserTaskProgress.classList.remove('hidden');
  if (browserTaskResult) {
    browserTaskResult.classList.add('hidden');
    browserTaskResult.innerHTML = '';
  }
  if (startBrowserTaskBtn) startBrowserTaskBtn.disabled = true;

  try {
    const res = await fetch('/api/browser-agent/execute', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRF-Token': window.csrfToken || ''
      },
      body: JSON.stringify({ task: taskText })
    });

    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.error || 'เกิดข้อผิดพลาดในการท่องเว็บ');
    }

    browserTaskResult.innerHTML = `
      <div class="prose">${data.summary ? markdownToHtml(data.summary) : 'ไม่พบข้อมูล'}</div>
      ${(data.pages || []).map(p => `<a class="fd-link" href="${_safeUrl(p.url)}" target="_blank" rel="noopener">${p.screenshot ? `<span><img src="${_safeUrl(p.screenshot)}" alt=""></span>` : ''}<b class="grow">${escHtml(p.title || p.url)}</b></a>`).join('')}`;
    browserTaskResult.classList.remove('hidden');
  } catch (err) {
    toast('ค้นหาไม่สำเร็จ ' + err.message, 'error');
  } finally {
    if (browserTaskProgress) browserTaskProgress.classList.add('hidden');
    if (startBrowserTaskBtn) startBrowserTaskBtn.disabled = false;
  }
}
window.runBrowserTask = runBrowserTask;

if (browserAgentBtn) {
  browserAgentBtn.onclick = openBrowserAgentModal;
}

// ─── คุยกับ AI ด้วยเสียง ─────────────────────────────────────
// ฟัง > คิด > พูด วนไปจนวางสาย · แตะวงกลมระหว่าง AI พูดเพื่อพูดแทรก
let voiceCall = null;
const micErrors = {
  'not-allowed': 'ไมค์ถูกบล็อก กดไอคอนข้างชื่อเว็บ อนุญาตไมค์ แล้วแตะวงกลม',
  'service-not-allowed': 'เบราว์เซอร์นี้ฟังเสียงไม่ได้ ลองใช้ Chrome หรือ Edge',
  'audio-capture': 'ไม่พบไมค์ เสียบไมค์แล้วแตะวงกลม',
  'network': 'ต้องต่ออินเทอร์เน็ตเพื่อฟังเสียง ตรวจสอบแล้วแตะวงกลม',
  'language-not-supported': 'เบราว์เซอร์นี้ฟังภาษาไทยไม่ได้ ลองใช้ Chrome หรือ Edge',
};

// state: listening | thinking | speaking | off
function setVoiceCall(state, text) {
  voiceCall.state = state;
  $('realTimeVoiceModal').dataset.state = state;
  $('voiceCallStatusText').textContent = text;
}

function startRealTimeCall() {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) return toast(micErrors['service-not-allowed'], 'error');

  const call = voiceCall = { mic: new Recognition(), history: [], muted: false };
  const started = Date.now(), two = n => String(Math.floor(n)).padStart(2, '0');
  const tick = () => { const s = (Date.now() - started) / 1000; $('callDurationTimer').textContent = `${two(s / 60)}:${two(s % 60)}`; };
  call.timer = setInterval(tick, 1000);
  tick();

  Object.assign(call.mic, { lang: 'th-TH', interimResults: true });
  call.mic.onresult = e => {
    if (voiceCall !== call || call.state !== 'listening') return;
    const results = [...e.results], said = results.map(r => r[0].transcript).join('').trim();
    $('voiceTranscriptText').textContent = said;
    if (said.length > 1 && results.every(r => r.isFinal)) answerVoiceCall(said);
  };
  call.mic.onerror = e => { if (voiceCall === call && micErrors[e.error]) setVoiceCall('off', micErrors[e.error]); };
  // เบราว์เซอร์หยุดฟังเองเมื่อเงียบ จึงต้องเริ่มฟังใหม่
  call.mic.onend = () => setTimeout(() => { if (voiceCall === call && call.state === 'listening') listenVoiceCall(); }, 350);

  $('voiceTranscriptText').textContent = '';
  $('toggleMuteCallBtn').setAttribute('aria-pressed', 'false');
  $('realTimeVoiceModal').classList.remove('hidden');
  $('voiceOrb').focus();
  listenVoiceCall();
}

function listenVoiceCall() {
  if (voiceCall.muted) return setVoiceCall('off', 'ปิดไมค์อยู่');
  setVoiceCall('listening', 'กำลังฟัง พูดได้เลย');
  try { voiceCall.mic.start(); } catch { /* ฟังอยู่แล้ว */ }
}

async function answerVoiceCall(text) {
  const call = voiceCall;
  setVoiceCall('thinking', 'กำลังคิด');
  call.mic.abort();
  let answer;
  try {
    answer = (await apiFetch('/api/chat', { method: 'POST', body: JSON.stringify({ message: text, history: call.history, voice_mode: true }) })).response;
  } catch (e) {
    if (voiceCall === call && e.message === '__billing_handled__') return endRealTimeCall();
  }
  if (voiceCall !== call) return;
  $('voiceTranscriptText').textContent = answer || 'AI ตอบไม่ได้ในตอนนี้ ลองพูดใหม่อีกครั้ง';
  if (answer) {
    call.history = [...call.history, { role: 'user', text }, { role: 'bot', text: answer }].slice(-10);
    setVoiceCall('speaking', 'แตะวงกลมเพื่อพูดแทรก');
    await speakTextThai(answer);
    if (voiceCall !== call || call.state !== 'speaking') return;
  }
  listenVoiceCall();
}

function tapVoiceCall() {
  if (voiceCall.state === 'thinking') return;
  _stopAllSpeech();
  if (voiceCall.muted) return toggleMuteCall();
  listenVoiceCall();
}

function toggleMuteCall() {
  voiceCall.muted = !voiceCall.muted;
  $('toggleMuteCallBtn').setAttribute('aria-pressed', String(voiceCall.muted));
  if (['listening', 'off'].includes(voiceCall.state)) {
    listenVoiceCall();
    if (voiceCall.muted) voiceCall.mic.abort();
  }
}

function endRealTimeCall() {
  const call = voiceCall;
  voiceCall = null;
  clearInterval(call?.timer);
  call?.mic.abort();
  _stopAllSpeech();
  $('realTimeVoiceModal').classList.add('hidden');
}

$('realTimeCallBtn').onclick = startRealTimeCall;

// ─── Bootstrap ────────────────────────────────
(async () => {
  initTheme();
  initIcons();
  showWelcome();
  msgInput.focus();

  // ─── Global Background Poller ─────────────────────────────────
  // Runs every 30 seconds as fallback — ข้ามถ้าไม่ได้ login อยู่ หรือ initAppContent ลงทะเบียนแล้ว
  setInterval(async () => {
    if (!state.user || state._pollRegistered || document.hidden) return;

    // 1. Refresh Notification badge count silently
    try {
      const nData = await apiFetch('/api/notifications');
      if (nData && nData.unread_count !== undefined) {
        const unread = Number(nData.unread_count || 0);
        _applyNotifCountToBadges(unread);
        state.notifUnread = unread;
      }
    } catch (e) { /* silent */ }

    // 2. Refresh chat unread counts (เฉพาะเมื่อ initAppContent ยังไม่ได้ register interval ซ้ำ)
    if (!state._chatPollRegistered) {
      try {
        await loadUnreadCounts();
      } catch (e) { /* silent */ }
    }

  }, 30000);
})();

// ─── Social Feed Logic ─────────────────────────
async function loadDailyDigest() {
  if (!dailyDigest) return;
  dailyDigest.classList.remove('hidden');
  digestContent.textContent = 'กำลังสรุป';
  try {
    const data = await apiFetch('/api/feed/summarize', { method: 'POST' });
    digestContent.textContent = data.summary || '';
    // ข้อความขึ้นต้นด้วย ⚠️ คือ AI ใช้งานไม่ได้ ผู้ใช้แก้เองไม่ได้ จึงไม่แสดง
    dailyDigest.classList.toggle('hidden', !data.ok || !data.summary || data.summary.startsWith('⚠'));
  } catch (e) {
    console.warn('Digest load failed:', e);
    dailyDigest.classList.add('hidden');
  }
}

if (refreshDigestBtn) {
  refreshDigestBtn.onclick = (e) => {
    e.stopPropagation();
    loadDailyDigest();
  }
}

async function loadPosts(category = 'All', isBackground = false) {
  state.currentFeedCategory = category; // Track active filter for auto-refresh
  if (isBackground) {
    const feedEl = $('feedPosts');
    if (feedEl && (
      feedEl.querySelector('[id^="comments-"]:not(.hidden)') ||
      feedEl.contains(document.activeElement) ||
      Array.from(feedEl.querySelectorAll('[id^="rpicker-"]')).some(p => p.style.display === 'block')
    )) {
      return;
    }
  }
  try {
    if (!Array.isArray(_contentCategoriesCache.feed) || _contentCategoriesCache.orgId !== state.orgId) {
      await loadContentCategories('feed');
    }
    const data = await apiFetch(`/api/posts?category=${encodeURIComponent(category)}`);
    const nextPosts = data.posts || [];
    const feedHash = JSON.stringify(nextPosts);
    if (isBackground && state.lastRendered && state.lastRendered.feedHash === feedHash) {
      return; // ข้อมูลไม่เปลี่ยน — ไม่ล้าง DOM ทับปุ่ม/คอมเมนต์
    }
    if (state.lastRendered) state.lastRendered.feedHash = feedHash;
    state.feedPosts = nextPosts; // Store in state for easy access during edit
    renderPosts(state.feedPosts);
  } catch (e) {
    console.error('Failed to load posts:', e);
    // ออกจากระบบแล้ว (หน้า login เปิดอยู่) ไม่ต้องแจ้ง
    if (!isBackground && $('loginOverlay')?.classList.contains('hidden')) toast('ไม่สามารถโหลดโพสต์ได้', 'error');
  }
}

// ─── Clean Standard Social Reactions ──────────────────────────────
const REACTION_CONFIG = {
  like: {
    emoji: '👍',
    label: 'ถูกใจ',
  },
  love: {
    emoji: '❤️',
    label: 'รักเลย',
  },
  celebrate: {
    emoji: '👏',
    label: 'ยอดเยี่ยม',
  },
  haha: {
    emoji: '😆',
    label: 'ฮาเลย',
  },
  wow: {
    emoji: '😮',
    label: 'ว้าว',
  },
  sad: {
    emoji: '😢',
    label: 'เศร้า',
  },
  // Legacy / fallback support for previously reacted posts
  angry: { emoji: '😡', label: 'โกรธ' },
  support: { emoji: '🤝', label: 'ร่วมมือ' },
  insightful: { emoji: '💡', label: 'ไอเดียดี' },
  target: { emoji: '🎯', label: 'ตรงเป้า' },
  rocket: { emoji: '🚀', label: 'ลุยเลย' },
  thankyou: { emoji: '🙏', label: 'ขอบคุณ' }
};

// 6 Core Classic Reactions (Natural, familiar, no AI-slop)
const FORMAL_REACTIONS = [
  ['like', '👍', 'ถูกใจ', 'ถูกใจ'],
  ['love', '❤️', 'รักเลย', 'รักเลย'],
  ['celebrate', '👏', 'ยอดเยี่ยม', 'ยอดเยี่ยม'],
  ['haha', '😆', 'ฮาเลย', 'ฮาเลย'],
  ['wow', '😮', 'ว้าว', 'ว้าว'],
  ['sad', '😢', 'เศร้า', 'เศร้า']
];

const FEED_CATEGORIES = { General: 'ทั่วไป', Meeting: 'ประชุม', Event: 'กิจกรรม', Task: 'งาน', Holiday: 'วันหยุด', Announcement: 'ประกาศ' };
const _contentCategoriesCache = { feed: null, calendar: null, orgId: null };
const _CONTENT_CAT_COLOR_PRESETS = ['#3b82f6', '#8b5cf6', '#10b981', '#f59e0b', '#ef4444', '#ec4899', '#06b6d4', '#64748b'];

function _safeHexColor(c, fallback = '#3b82f6') {
  return /^#[0-9a-fA-F]{6}$/.test(String(c || '').trim()) ? String(c).trim() : fallback;
}

function getCategoryMeta(scope, slug) {
  const list = _contentCategoriesCache[scope] || [];
  const found = list.find(c => c.slug === slug);
  if (found) return found;
  return { slug, label: FEED_CATEGORIES[slug] || slug || '', color: null, is_system: false, is_default: false };
}

function getCategoryLabel(scope, slug) {
  return getCategoryMeta(scope, slug).label || FEED_CATEGORIES[slug] || slug || '';
}

function _customCatChipStyle(scope, slug) {
  if (['Meeting', 'Task', 'Event', 'Holiday', 'General'].includes(slug)) return '';
  const meta = getCategoryMeta(scope, slug);
  if (!meta.color) return '';
  const hex = _safeHexColor(meta.color);
  return ` style="border-left:3px solid ${hex};background:color-mix(in srgb, ${hex} 18%, var(--card));"`;
}

function _syncCategorySelect(selectEl, cats, fallbackSlug) {
  if (!selectEl || !cats.length) return;
  const prev = selectEl.value;
  selectEl.innerHTML = cats.map(c => `<option value="${escHtml(c.slug)}">${escHtml(c.label)}</option>`).join('');
  if (prev && cats.some(c => c.slug === prev)) {
    selectEl.value = prev;
  } else {
    const def = cats.find(c => c.is_default) || cats.find(c => c.slug === fallbackSlug) || cats[0];
    if (def) selectEl.value = def.slug;
  }
}

function renderContentCategoryUI(scope) {
  const cats = _contentCategoriesCache[scope] || [];
  if (!cats.length) return;
  cats.forEach(c => { FEED_CATEGORIES[c.slug] = c.label; });

  if (scope === 'feed') {
    const wrap = $('feedFilters');
    if (wrap) {
      const activeBtn = wrap.querySelector('.active');
      const curCat = activeBtn ? activeBtn.dataset.cat : 'All';
      const nextCat = (curCat === 'All' || cats.some(c => c.slug === curCat)) ? curCat : 'All';
      wrap.innerHTML = `<button type="button" data-cat="All" class="${nextCat === 'All' ? 'active' : ''}">ทั้งหมด</button>`
        + cats.map(c => `<button type="button" data-cat="${escHtml(c.slug)}" class="${nextCat === c.slug ? 'active' : ''}">${escHtml(c.label)}</button>`).join('');
    }
    _syncCategorySelect($('postCategory'), cats, 'General');
    _syncCategorySelect($('editPostCategory'), cats, 'General');
  } else if (scope === 'calendar') {
    const wrap = $('calendarFilters');
    if (wrap) {
      const curCat = state.calendar.categoryFilter || 'all';
      const nextCat = (curCat === 'all' || cats.some(c => c.slug === curCat)) ? curCat : 'all';
      state.calendar.categoryFilter = nextCat;
      wrap.innerHTML = `<button type="button" data-cat="all" class="${nextCat === 'all' ? 'active' : ''}">ทั้งหมด</button>`
        + cats.map(c => `<button type="button" data-cat="${escHtml(c.slug)}" class="${nextCat === c.slug ? 'active' : ''}">${escHtml(c.label)}</button>`).join('');
    }
    _syncCategorySelect($('scheduleCategory'), cats, 'Event');
  }
}

async function loadContentCategories(scope, force = false) {
  if (!['feed', 'calendar'].includes(scope)) return [];
  if (_contentCategoriesCache.orgId !== state.orgId) {
    _contentCategoriesCache.feed = null;
    _contentCategoriesCache.calendar = null;
    _contentCategoriesCache.orgId = state.orgId;
  }
  if (!force && Array.isArray(_contentCategoriesCache[scope])) {
    renderContentCategoryUI(scope);
    return _contentCategoriesCache[scope];
  }
  try {
    const res = await apiFetch(`/api/content-categories?scope=${encodeURIComponent(scope)}`);
    if (res && res.ok && Array.isArray(res.categories)) {
      _contentCategoriesCache[scope] = res.categories;
      renderContentCategoryUI(scope);
      return res.categories;
    }
  } catch (e) {
    console.warn('loadContentCategories failed:', scope, e);
  }
  return _contentCategoriesCache[scope] || [];
}
window.loadContentCategories = loadContentCategories;

async function openContentCategoryManager(scope) {
  const isFeed = scope === 'feed';
  const title = isFeed ? 'จัดการหมวดหมู่ฟีดทีม' : 'จัดการหมวดหมู่ปฏิทิน';
  const unit = isFeed ? 'โพสต์' : 'รายการ';
  const cats = await loadContentCategories(scope, true);

  let existing = $('contentCatManagerModal');
  if (existing) existing.remove();

  const modal = document.createElement('div');
  modal.id = 'contentCatManagerModal';
  modal.className = 'ui ui-modal';
  modal.innerHTML = `
    <div role="dialog" aria-modal="true" aria-labelledby="ccmTitle" style="max-width:560px">
      <header>
        <h2 id="ccmTitle">${escHtml(title)}</h2>
        <button type="button" class="ui-icon" id="ccmCloseBtn" title="ปิด" aria-label="ปิด"><i data-lucide="x"></i></button>
      </header>
      <div class="body ui-form">
        <p class="ui-muted" style="margin:0;font-size:.875rem">หมวดหมู่ใช้เฉพาะภายในองค์กรของคุณเท่านั้น หากลบหมวดหมู่ที่มีข้อมูลอยู่ ระบบจะย้ายรายการทั้งหมดไปยังหมวดหมู่ปลายทางให้อัตโนมัติโดยไม่ลบข้อมูล</p>
        <div id="ccmList" class="ui-list"></div>
        <hr style="border:0;border-top:1px solid var(--line);margin:8px 0">
        <form id="ccmAddForm" class="ui-form">
          <b>เพิ่มหมวดหมู่ใหม่</b>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
            <input type="text" id="ccmNewLabel" class="ui-input" style="flex:1;min-width:160px" maxlength="40" placeholder="เช่น ประกาศด่วน, นัดลูกค้า, อบรม" required>
            <input type="color" id="ccmNewColor" value="#3b82f6" title="เลือกสี" style="width:40px;height:38px;border:1px solid var(--field-line);border-radius:8px;padding:2px;background:transparent;cursor:pointer">
            <button type="submit" class="ui-btn main">เพิ่ม</button>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap" id="ccmSwatches">
            ${_CONTENT_CAT_COLOR_PRESETS.map(c => `<button type="button" data-color="${c}" title="${c}" style="width:22px;height:22px;border-radius:50%;border:2px solid var(--card);background:${c};cursor:pointer"></button>`).join('')}
          </div>
        </form>
      </div>
    </div>`;
  document.body.appendChild(modal);

  const closeModal = () => modal.remove();
  $('ccmCloseBtn').onclick = closeModal;
  modal.addEventListener('click', e => { if (e.target === modal) closeModal(); });
  $('ccmSwatches').onclick = e => {
    const b = e.target.closest('button[data-color]');
    if (b) $('ccmNewColor').value = b.dataset.color;
  };

  const renderList = (items) => {
    const listEl = $('ccmList');
    if (!listEl) return;
    listEl.innerHTML = items.map(c => {
      const hex = _safeHexColor(c.color);
      const locked = !!(c.is_system || c.is_default);
      return `
        <div class="ui-row" data-cat-id="${Number(c.id)}" style="gap:10px;align-items:center">
          <span style="width:12px;height:12px;border-radius:50%;background:${hex};flex:none"></span>
          <span class="grow">
            <b>${escHtml(c.label)}</b>
            <small style="margin-left:6px;color:var(--muted)">${Number(c.item_count || 0)} ${unit}${c.is_default ? ' · หมวดเริ่มต้น' : c.is_system ? ' · หมวดระบบ' : ''}</small>
          </span>
          <button type="button" class="ui-icon" data-act="edit" data-id="${Number(c.id)}" title="แก้ไขชื่อ/สี" aria-label="แก้ไข"><i data-lucide="pencil"></i></button>
          ${locked ? '<span class="ui-tag" title="หมวดระบบไม่สามารถลบได้">ล็อก</span>' : `<button type="button" class="ui-icon" data-act="delete" data-id="${Number(c.id)}" title="ลบหมวดหมู่" aria-label="ลบ"><i data-lucide="trash-2"></i></button>`}
        </div>`;
    }).join('') || '<p class="ui-empty">ยังไม่มีหมวดหมู่</p>';
    initIcons();
  };

  const refreshAfterMutation = async () => {
    const updated = await loadContentCategories(scope, true);
    renderList(updated);
    if (isFeed) {
      const activeBtn = document.querySelector('#feedFilters .active');
      await loadPosts(activeBtn ? activeBtn.dataset.cat : 'All');
    } else {
      await loadSchedules();
    }
  };

  renderList(cats);

  $('ccmAddForm').onsubmit = async (e) => {
    e.preventDefault();
    const label = $('ccmNewLabel').value.trim();
    const color = $('ccmNewColor').value;
    if (!label) return;
    try {
      const res = await apiFetch('/api/content-categories', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scope, label, color })
      });
      if (!res.ok) throw new Error(res.error || 'เพิ่มหมวดหมู่ไม่สำเร็จ');
      $('ccmNewLabel').value = '';
      toast(`เพิ่มหมวดหมู่ "${label}" แล้ว`, 'success');
      await refreshAfterMutation();
    } catch (err) {
      toast(err.message || 'เพิ่มหมวดหมู่ไม่สำเร็จ', 'error');
    }
  };

  $('ccmList').onclick = async (e) => {
    const btn = e.target.closest('button[data-act]');
    if (!btn) return;
    const catId = Number(btn.dataset.id);
    const items = _contentCategoriesCache[scope] || [];
    const target = items.find(c => Number(c.id) === catId);
    if (!target) return;

    if (btn.dataset.act === 'edit') {
      const editModal = document.createElement('div');
      editModal.className = 'ui ui-modal';
      editModal.innerHTML = `
        <div role="dialog" aria-modal="true" style="max-width:420px">
          <header><h2>แก้ไขหมวดหมู่</h2><button type="button" class="ui-icon" data-close aria-label="ปิด"><i data-lucide="x"></i></button></header>
          <form class="body ui-form" id="ccmEditForm">
            <label>ชื่อหมวดหมู่<input type="text" name="label" class="ui-input" maxlength="40" value="${escHtml(target.label)}" required></label>
            <label>สีหมวดหมู่<input type="color" name="color" value="${_safeHexColor(target.color)}" style="width:56px;height:36px;border:1px solid var(--field-line);border-radius:8px;padding:2px;background:transparent"></label>
            <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:8px">
              <button type="button" class="ui-btn" data-close>ยกเลิก</button>
              <button type="submit" class="ui-btn main">บันทึก</button>
            </div>
          </form>
        </div>`;
      document.body.appendChild(editModal);
      initIcons();
      editModal.querySelectorAll('[data-close]').forEach(el => { el.onclick = () => editModal.remove(); });
      editModal.querySelector('#ccmEditForm').onsubmit = async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.target);
        try {
          const res = await apiFetch(`/api/content-categories/${catId}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ label: String(fd.get('label') || '').trim(), color: String(fd.get('color') || '#3b82f6') })
          });
          if (!res.ok) throw new Error(res.error || 'บันทึกไม่สำเร็จ');
          editModal.remove();
          toast('บันทึกการแก้ไขหมวดหมู่แล้ว', 'success');
          await refreshAfterMutation();
        } catch (err) {
          toast(err.message || 'บันทึกไม่สำเร็จ', 'error');
        }
      };
      return;
    }

    if (btn.dataset.act === 'delete') {
      const others = items.filter(c => Number(c.id) !== catId);
      const defTarget = others.find(c => c.is_default) || others[0];
      if (!defTarget) {
        toast('ไม่สามารถลบหมวดหมู่สุดท้ายได้', 'error');
        return;
      }
      if (Number(target.item_count || 0) > 0) {
        const delModal = document.createElement('div');
        delModal.className = 'ui ui-modal';
        delModal.innerHTML = `
          <div role="dialog" aria-modal="true" style="max-width:440px">
            <header><h2>ลบหมวดหมู่ "${escHtml(target.label)}"</h2><button type="button" class="ui-icon" data-close aria-label="ปิด"><i data-lucide="x"></i></button></header>
            <form class="body ui-form" id="ccmDelForm">
              <p style="margin:0">หมวดหมู่นี้มี <b>${Number(target.item_count)} ${unit}</b> อยู่ กรุณาเลือกหมวดหมู่ปลายทางเพื่อย้ายรายการทั้งหมดก่อนลบ (ข้อมูลทั้งหมดจะยังอยู่ครบ)</p>
              <label>ย้าย ${unit} ทั้งหมดไปที่
                <select name="reassign_to" class="ui-input">
                  ${others.map(o => `<option value="${escHtml(o.slug)}"${o.slug === defTarget.slug ? ' selected' : ''}>${escHtml(o.label)}</option>`).join('')}
                </select>
              </label>
              <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:8px">
                <button type="button" class="ui-btn" data-close>ยกเลิก</button>
                <button type="submit" class="ui-btn main" style="background:var(--error,#ef4444)">ย้ายรายการและลบหมวดหมู่</button>
              </div>
            </form>
          </div>`;
        document.body.appendChild(delModal);
        initIcons();
        delModal.querySelectorAll('[data-close]').forEach(el => { el.onclick = () => delModal.remove(); });
        delModal.querySelector('#ccmDelForm').onsubmit = async (ev) => {
          ev.preventDefault();
          const reassign_to = new FormData(ev.target).get('reassign_to');
          try {
            const res = await apiFetch(`/api/content-categories/${catId}`, {
              method: 'DELETE',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ reassign_to })
            });
            if (!res.ok) throw new Error(res.error || 'ลบไม่สำเร็จ');
            delModal.remove();
            toast(`ลบ "${target.label}" และย้าย ${res.moved_count} ${unit} ไปยัง "${res.reassigned_label}" แล้ว`, 'success');
            await refreshAfterMutation();
          } catch (err) {
            toast(err.message || 'ลบหมวดหมู่ไม่สำเร็จ', 'error');
          }
        };
      } else {
        if (!await showConfirm('ลบหมวดหมู่', `ต้องการลบหมวดหมู่ "${target.label}" ใช่หรือไม่?`, { type: 'danger', confirmText: 'ลบ' })) return;
        try {
          const res = await apiFetch(`/api/content-categories/${catId}`, {
            method: 'DELETE',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ reassign_to: defTarget.slug })
          });
          if (!res.ok) throw new Error(res.error || 'ลบไม่สำเร็จ');
          toast(`ลบหมวดหมู่ "${target.label}" แล้ว`, 'success');
          await refreshAfterMutation();
        } catch (err) {
          toast(err.message || 'ลบหมวดหมู่ไม่สำเร็จ', 'error');
        }
      }
    }
  };
}
window.openContentCategoryManager = openContentCategoryManager;
// ข้อความใต้หัวข้อตอนฟีดว่าง บอกว่าหมวดนั้นไว้โพสต์อะไร
const FEED_EMPTY_HINTS = {
  All: 'แชร์ข่าว รูป หรือเรื่องที่อยากบอกทีม ทุกคนในองค์กรจะเห็นที่นี่',
  General: 'เรื่องทั่วไปที่อยากให้ทุกคนรู้ เช่น ข่าวบริษัท ของฝาก หรือคำขอบคุณ',
  Meeting: 'นัดประชุมหรือสรุปผลประชุมให้ทีมอ่านย้อนหลังได้',
  Event: 'ชวนทีมร่วมกิจกรรม งานเลี้ยง หรือกีฬาสี',
  Holiday: 'แจ้งวันหยุดหรือวันลาให้ทีมรู้ล่วงหน้า',
};

function renderPosts(posts) {
  if (!posts.length) {
    // ฟีดว่าง: ฟองยิ้ม บอกว่าโพสต์ไว้ทำอะไร และปุ่มพาไปช่องเขียนโพสต์
    const cat = document.querySelector('#feedFilters .active');
    const key = cat ? cat.dataset.cat : 'All';
    const inCat = key !== 'All' ? `ในหมวด${cat.textContent.trim()}` : '';
    const hint = FEED_EMPTY_HINTS[key] || FEED_EMPTY_HINTS.All;
    feedPosts.innerHTML = `<div class="ui-card ui-notice feed-empty">${$('face-ok').innerHTML}
      <h2>ยังไม่มีโพสต์${inCat}</h2><p>${hint}</p>
      <button type="button" class="ui-btn" onclick="$('postInput').focus()"><i data-lucide="pen-line"></i>เขียนโพสต์</button></div>`;
    initIcons();
    return;
  }
  const me = typeof state.user === 'object' ? state.user?.username : state.user;

  feedPosts.innerHTML = posts.map(p => {
    const link = _safeUrl(p.link || (p.content ? (p.content.match(/https?:\/\/[^\s<>"']+/i) || [])[0] : ''));
    const files = p.attachments || [];
    const isImage = f => f.type?.startsWith('image/') || /\.(jpg|jpeg|png|gif|webp)$/i.test(f.path);
    const images = files.filter(isImage);
    const pinned = !!p.is_pinned;

    return `
    <article class="ui-card post-card" data-post-id="${p.id}">
      <div class="fd-top">
        <span class="ui-avatar">${faceHtml(p.avatar_url, p.display_name || p.author)}</span>
        <span class="grow">
          <b>${escHtml(p.display_name || p.author)}</b>
          <small>${serverDate(p.timestamp).toLocaleString('th-TH', { dateStyle: 'medium', timeStyle: 'short' })} · ${escHtml(getCategoryLabel('feed', p.category))}${pinned ? ' · ปักหมุด' : ''}</small>
        </span>
        <button type="button" class="ui-icon ${pinned ? 'on' : ''}" onclick="togglePin(${p.id})" title="${pinned ? 'เลิกปักหมุด' : 'ปักหมุด'}" aria-label="${pinned ? 'เลิกปักหมุด' : 'ปักหมุด'}"><i data-lucide="pin"></i></button>
        ${p.author === me || state.isAdmin ? `
        <button type="button" class="ui-icon" onclick="editPost(${p.id})" title="แก้ไข" aria-label="แก้ไขโพสต์"><i data-lucide="pencil"></i></button>
        <button type="button" class="ui-icon" onclick="deletePost(${p.id})" title="ลบ" aria-label="ลบโพสต์"><i data-lucide="trash-2"></i></button>` : ''}
      </div>

      <div class="fd-text" id="post-content-${p.id}">${highlightMentions(p.content)}</div>

      ${p.location_name || (p.latitude && p.longitude) ? renderLocationCard({ name: p.location_name, latitude: p.latitude, longitude: p.longitude, address: p.location_name }, { isPost: true }) : ''}

      ${p.poll ? `
      <div class="fd-poll">
        <b>${escHtml(p.poll.question)}</b>
        ${p.poll.options.map(opt => {
          const percent = p.poll.total_votes > 0 ? Math.round((opt.votes / p.poll.total_votes) * 100) : 0;
          return `
        <button type="button" onclick="voteInPoll(${p.poll.id}, ${opt.id})" title="${escHtml(opt.voters.map(v => v.name).join(', ') || 'ยังไม่มีคนเลือก')}" style="--p:${percent}%">
          <span class="grow">${escHtml(opt.text)}</span><small>${opt.votes} คน · ${percent}%</small>
        </button>`;
        }).join('')}
        <small>ตอบแล้ว ${p.poll.total_votes} คน</small>
      </div>` : ''}

      ${p.summary ? `
      <div class="fd-sum ${p.hideSummary ? 'hidden' : ''}" id="summary-${p.id}"><small>สรุปโดย AI</small>${escHtml(p.summary)}</div>` : ''}

      ${images.length ? `
      <div class="fd-imgs ${images.length === 1 ? 'one' : ''}">${images.map(f => `
        <button type="button" onclick="openLightbox('${_jsq(f.path)}', '${_jsq(f.name)}')"><img src="${_safeUrl(f.path)}" alt="${escHtml(f.name)}" loading="lazy"></button>`).join('')}
      </div>` : ''}
      ${files.filter(f => !isImage(f)).map(f => `
      <div class="ui-row">
        <i data-lucide="file-text"></i><span class="grow clip">${escHtml(f.name)}</span>
        <button type="button" class="ui-link" onclick="openFilePreview('${_jsq(f.name)}', '${_jsq(f.path)}', '${_jsq(f.type)}')">เปิดดู</button>
        <a class="ui-icon" href="${_safeUrl(f.path)}" download="${escHtml(f.name)}" title="ดาวน์โหลด" aria-label="ดาวน์โหลด ${escHtml(f.name)}"><i data-lucide="download"></i></a>
      </div>`).join('')}

      ${link ? `
      <a class="fd-link" id="link-preview-${p.id}" href="${link}" target="_blank" rel="noopener">
        <span id="lp-img-${p.id}" class="hidden"></span>
        <span class="grow"><b id="lp-title-${p.id}">${escHtml(link)}</b><small id="lp-desc-${p.id}"></small><small>${escHtml(link.split('/')[2] || '')}</small></span>
      </a>` : ''}

      <div class="fd-acts">
        <span class="fd-react" id="reaction-wrap-${p.id}" onmouseenter="showReactionPicker(${p.id})" onmouseleave="hideReactionPickerDelayed(${p.id})">
          <button type="button" class="ui-act reaction-trigger" data-pid="${p.id}" onclick="handleReactionTriggerClick(${p.id}, event)">
            <span id="my-reaction-icon-${p.id}"><i data-lucide="thumbs-up"></i></span><span id="react-label-${p.id}">ถูกใจ</span>
          </button>
          <span class="reaction-picker" id="rpicker-${p.id}" style="display:none">
            <span>${FORMAL_REACTIONS.map(([key, emoji, label]) => `<button type="button" class="reaction-btn" data-reaction="${key}" data-pid="${p.id}" onclick="setReaction(${p.id}, '${key}')" title="${label}" aria-label="${label}">${emoji}</button>`).join('')}</span>
          </span>
        </span>
        <button type="button" class="ui-act ${p.likes > 0 ? '' : 'hidden'}" id="reaction-counts-${p.id}" onclick="openReactionsModal(${p.id})" title="ดูว่าใครกดบ้าง">${p.likes || 0} คน</button>
        <button type="button" class="ui-act" onclick="toggleComments(${p.id})"><i data-lucide="message-circle"></i>ความเห็น <span id="comment-count-${p.id}">${p.comments || ''}</span></button>
        <button type="button" class="ui-act" onclick="summarizePost(${p.id}, this)"><i data-lucide="sparkles"></i>สรุป</button>
        <button type="button" class="ui-act seen" id="seen-receipts-${p.id}" onclick="showSeenByModal(${p.id})">อ่านแล้ว <span id="seen-count-${p.id}">0</span></button>
      </div>

      <div id="comments-${p.id}" class="hidden">
        <div id="comment-list-${p.id}"></div>
        <form class="fd-extra" onsubmit="event.preventDefault(); submitComment(${p.id})">
          <input type="text" id="comment-input-${p.id}" class="ui-input" placeholder="เขียนความเห็น" aria-label="เขียนความเห็น">
          <button class="ui-btn">ส่ง</button>
        </form>
      </div>
    </article>`;
  }).join('');
  initIcons();
  initMiniLocationMaps();

  posts.forEach(p => {
    if (p.link) fetchLinkPreview(p.id, p.link);
    loadPostReactions(p.id);
    loadSeenCount(p.id);
    const el = document.querySelector(`.post-card[data-post-id="${p.id}"]`);
    if (el) postViewObserver.observe(el);
  });
}

function loadSeenCount(pid) {
  apiFetch(`/api/posts/${pid}/views`).then(data => {
    if (data.ok) {
      const el = $(`seen-count-${pid}`);
      if (el) el.textContent = data.views.length;
      state.postViewsData = state.postViewsData || {};
      state.postViewsData[pid] = data.views;
    }
  }).catch(() => { });
}

// หน้าต่างแสดงข้อมูลอย่างเดียว ปิดแล้วลบทิ้ง
function openInfoModal(title, html) {
  const modal = document.createElement('div');
  modal.className = 'ui ui-modal';
  modal.innerHTML = `
    <div role="dialog" aria-modal="true" aria-label="${escHtml(title)}">
      <header><h2>${escHtml(title)}</h2><button type="button" class="ui-icon" data-close title="ปิด" aria-label="ปิด"><i data-lucide="x"></i></button></header>
      <div class="body ui-list">${html}</div>
    </div>`;
  modal.querySelector('[data-close]').onclick = () => modal.remove();
  document.body.appendChild(modal);
  initIcons();
  return modal;
}

function showSeenByModal(pid) {
  const views = (state.postViewsData || {})[pid] || [];
  if (!views.length) { toast('ยังไม่มีคนอ่านโพสต์นี้', 'info'); return; }
  openInfoModal(`อ่านแล้ว ${views.length} คน`, views.map(v => `
    <div class="ui-row">
      <span class="ui-avatar">${v.avatar ? `<img src="${_safeUrl(v.avatar)}" alt="">` : escHtml(nameInitial(v.display_name))}</span>
      <b class="grow">${escHtml(v.display_name)}</b>
      <small>${serverDate(v.time).toLocaleString('th-TH', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}</small>
    </div>`).join(''));
}

async function fetchLinkPreview(pid, url) {
  try {
    const data = await apiFetch(`/api/link-preview?url=${encodeURIComponent(url)}`);
    if (data.ok) {
      const titleEl = $(`lp-title-${pid}`);
      const descEl = $(`lp-desc-${pid}`);
      const imgCont = $(`lp-img-${pid}`);
      if (titleEl && data.title) titleEl.textContent = data.title;
      if (descEl && data.description) descEl.textContent = data.description;
      if (imgCont && data.image) {
        imgCont.innerHTML = `<img src="${_safeUrl(data.image)}" class="w-full h-full object-cover">`;
        imgCont.classList.remove('hidden', 'animate-pulse');
      }
    }
  } catch (e) {
    console.warn('Preview failed:', url, e);
    const imgCont = $(`lp-img-${pid}`);
    if (imgCont) imgCont.classList.remove('animate-pulse');
  }
}

function togglePollComposer(show = null) {
  const comp = $('pollComposer');
  comp.classList.toggle('hidden', show === null ? undefined : !show);
  if (comp.classList.contains('hidden')) return;
  while ($('pollOptionsContainer').children.length < 2) addPollOption();
  $('pollQuestion').focus();
}

function addPollOption() {
  const container = $('pollOptionsContainer');
  const count = container.querySelectorAll('.poll-option-input').length + 1;
  const div = document.createElement('div');
  div.className = 'fd-extra';
  div.innerHTML = `
    <input type="text" class="ui-input poll-option-input" placeholder="ตัวเลือกที่ ${count}" aria-label="ตัวเลือกที่ ${count}">
    <button type="button" class="ui-icon" onclick="this.parentElement.remove()" title="เอาตัวเลือกออก" aria-label="เอาตัวเลือกออก"><i data-lucide="x"></i></button>`;
  container.appendChild(div);
  initIcons();
}

// ─── Google Maps Location Picker System ────────────────────────
let _mapPickerTarget = 'composer'; // 'composer' | 'editPost'
let _googleMapInstance = null;
let _googleMapMarker = null;
let _googleMapTileLayer = null;
let _googleMapStyle = 'm'; // 'm' = Roadmap, 'y' = Hybrid Satellite
let _searchedPlacesCache = [];
let _currentPickedLocation = {
  lat: 13.7563,
  lng: 100.5018,
  name: 'กรุงเทพมหานคร',
  address: 'กรุงเทพมหานคร ประเทศไทย'
};

function getGooglePinIcon() {
  if (typeof L === 'undefined') return null;
  return L.divIcon({
    className: 'custom-google-pin',
    html: `
      <div style="position:relative; width:34px; height:44px; cursor:grab;">
        <svg viewBox="0 0 384 512" style="width:34px; height:44px; filter: drop-shadow(0 4px 6px rgba(0,0,0,0.35)); fill: #EA4335;">
          <path d="M172.268 501.67C26.97 291.031 0 269.413 0 192 0 85.961 85.961 0 192 0s192 85.961 192 192c0 77.413-26.97 99.031-172.268 309.67-9.535 13.774-29.93 13.773-39.464 0z"/>
          <circle cx="192" cy="192" r="70" fill="#ffffff" />
        </svg>
        <div style="position:absolute; width:12px; height:4px; background:rgba(0,0,0,0.25); border-radius:50%; bottom:-2px; left:11px; filter:blur(1px);"></div>
      </div>
    `,
    iconSize: [34, 44],
    iconAnchor: [17, 42],
    popupAnchor: [0, -40]
  });
}

function renderLocationCard(loc, options = {}) {
  if (!loc) return '';
  const name = loc.name || loc.location_name || 'ตำแหน่งบนแผนที่';
  const lat = parseFloat(loc.latitude ?? loc.lat), lng = parseFloat(loc.longitude ?? loc.lng);
  const hasMap = !isNaN(lat) && !isNaN(lng);
  const spot = hasMap ? `${lat.toFixed(5)},${lng.toFixed(5)}` : encodeURIComponent(name);
  const mapUrl = `https://www.google.com/maps/search/?api=1&query=${spot}`;
  return `
    <div class="place${options.isPost ? ' wide' : ''}">
      ${hasMap ? `<a class="place-map" href="${mapUrl}" target="_blank" rel="noopener noreferrer" title="เปิดใน Google Maps" aria-label="เปิด ${escHtml(name)} ใน Google Maps"><span class="js-mini-location-map" data-lat="${lat}" data-lng="${lng}"></span></a>` : ''}
      <div class="place-info">
        <a href="${mapUrl}" target="_blank" rel="noopener noreferrer"><b>${escHtml(name)}</b>${loc.address && loc.address !== name ? `<small>${escHtml(loc.address)}</small>` : ''}</a>
        <a class="ui-btn" href="https://www.google.com/maps/dir/?api=1&destination=${spot}" target="_blank" rel="noopener noreferrer"><i data-lucide="navigation"></i>นำทาง</a>
      </div>
    </div>`;
}
window.renderLocationCard = renderLocationCard;

function initMiniLocationMaps() {
  if (typeof L === 'undefined') return;
  const els = document.querySelectorAll('.js-mini-location-map:not([data-initialized="true"])');
  if (!els.length) return;

  els.forEach(el => {
    el.setAttribute('data-initialized', 'true');
    const lat = parseFloat(el.getAttribute('data-lat'));
    const lng = parseFloat(el.getAttribute('data-lng'));
    if (isNaN(lat) || isNaN(lng)) return;

    try {
      const mini = L.map(el, {
        center: [lat, lng],
        zoom: 15,
        zoomControl: false,
        attributionControl: false,
        dragging: false,
        touchZoom: false,
        scrollWheelZoom: false,
        doubleClickZoom: false,
        boxZoom: false,
        keyboard: false
      });

      L.tileLayer('https://mt{s}.google.com/vt/lyrs=m&x={x}&y={y}&z={z}', {
        subdomains: ['0', '1', '2', '3'],
        maxZoom: 20
      }).addTo(mini);

      const pinIcon = getGooglePinIcon();
      if (pinIcon) {
        L.marker([lat, lng], { icon: pinIcon, interactive: false }).addTo(mini);
      }

      el._leafletMiniMap = mini;
      setTimeout(() => {
        try { mini.invalidateSize(); } catch (_) {}
      }, 150);
    } catch (err) {
      console.warn('initMiniLocationMaps error:', err);
    }
  });
  if (window.lucide) lucide.createIcons();
}
window.initMiniLocationMaps = initMiniLocationMaps;

window.openGoogleMapPickerModal = function (target = 'composer') {
  _mapPickerTarget = target;
  const modal = $('googleMapPickerModal');
  if (!modal) return;

  modal.classList.remove('hidden');

  // Determine starting coordinates
  let startLat = 13.7563;
  let startLng = 100.5018;
  let initialName = '';

  if (target === 'composer') {
    const latVal = $('postLatitude') ? $('postLatitude').value : '';
    const lngVal = $('postLongitude') ? $('postLongitude').value : '';
    const nameVal = $('postLocationName') ? $('postLocationName').value : '';
    if (latVal && lngVal && !isNaN(latVal) && !isNaN(lngVal)) {
      startLat = parseFloat(latVal);
      startLng = parseFloat(lngVal);
      initialName = nameVal;
    }
  } else if (target === 'editPost') {
    const latVal = $('editPostLat') ? $('editPostLat').value : '';
    const lngVal = $('editPostLng') ? $('editPostLng').value : '';
    const nameVal = $('editPostLocation') ? $('editPostLocation').value : '';
    if (latVal && lngVal && !isNaN(latVal) && !isNaN(lngVal)) {
      startLat = parseFloat(latVal);
      startLng = parseFloat(lngVal);
      initialName = nameVal;
    }
  } else if (target === 'groupChat') {
    if (state.groupChat && state.groupChat.pendingLocation) {
      startLat = parseFloat(state.groupChat.pendingLocation.latitude);
      startLng = parseFloat(state.groupChat.pendingLocation.longitude);
      initialName = state.groupChat.pendingLocation.name || '';
    }
  } else if (target === 'mainChat') {
    if (state.pendingLocation) {
      startLat = parseFloat(state.pendingLocation.latitude);
      startLng = parseFloat(state.pendingLocation.longitude);
      initialName = state.pendingLocation.name || '';
    }
  }

  $('mapSearchInput').value = '';
  $('mapSearchResults').classList.add('hidden');

  // Initialize or re-center map
  setTimeout(() => {
    initOrUpdateGoogleMap(startLat, startLng, initialName);
  }, 100);

  if (window.lucide) lucide.createIcons();
};

window.closeGoogleMapPickerModal = function () {
  const modal = $('googleMapPickerModal');
  if (modal) {
    modal.classList.add('hidden');
  }
};

function initOrUpdateGoogleMap(lat, lng, existingName = '') {
  if (typeof L === 'undefined') {
    console.error('Leaflet library not loaded');
    toast('ไม่สามารถโหลดระบบแผนที่ได้ กรุณารีเฟรชหน้าเว็บ', 'error');
    return;
  }

  const mapCanvas = $('googleMapCanvas');
  if (!mapCanvas) return;

  if (!_googleMapInstance) {
    _googleMapInstance = L.map('googleMapCanvas', {
      center: [lat, lng],
      zoom: 15,
      zoomControl: false
    });

    const tileUrl = `https://mt{s}.google.com/vt/lyrs=${_googleMapStyle}&x={x}&y={y}&z={z}`;
    _googleMapTileLayer = L.tileLayer(tileUrl, {
      subdomains: ['0', '1', '2', '3'],
      maxZoom: 20,
      attribution: '&copy; Google Maps'
    }).addTo(_googleMapInstance);

    const pinIcon = getGooglePinIcon();
    _googleMapMarker = L.marker([lat, lng], {
      draggable: true,
      icon: pinIcon
    }).addTo(_googleMapInstance);

    // Map click drops marker
    _googleMapInstance.on('click', (e) => {
      updateMapPin(e.latlng.lat, e.latlng.lng, true);
    });

    // Marker drag updates position & address
    _googleMapMarker.on('dragend', (e) => {
      const pos = e.target.getLatLng();
      updateMapPin(pos.lat, pos.lng, true);
    });

    $('mapSearchInput').addEventListener('input', e => { if (!e.target.value) $('mapSearchResults').classList.add('hidden'); });
  } else {
    _googleMapInstance.invalidateSize();
    _googleMapInstance.setView([lat, lng], 15);
    _googleMapMarker.setLatLng([lat, lng]);
  }

  if (existingName) {
    updateMapPin(lat, lng, false);
    if ($('mapSelectedPlaceName')) $('mapSelectedPlaceName').value = existingName;
    if ($('mapSelectedAddress')) $('mapSelectedAddress').textContent = existingName;
  } else {
    updateMapPin(lat, lng, true);
  }
}

function updateMapPin(lat, lng, fetchAddress = true) {
  const flat = Number(Number(lat).toFixed(5));
  const flng = Number(Number(lng).toFixed(5));
  _currentPickedLocation.lat = flat;
  _currentPickedLocation.lng = flng;

  if (_googleMapMarker) {
    _googleMapMarker.setLatLng([flat, flng]);
  }

  const coordsEl = $('mapSelectedCoords');
  if (coordsEl) coordsEl.textContent = `${flat}, ${flng}`;

  if (fetchAddress) {
    reverseGeocodeMapLocation(flat, flng);
  }
}

let _reverseGeocodeDebounce = null;
async function reverseGeocodeMapLocation(lat, lng) {
  clearTimeout(_reverseGeocodeDebounce);
  const addrEl = $('mapSelectedAddress');
  const nameEl = $('mapSelectedPlaceName');
  if (addrEl) addrEl.textContent = 'กำลังค้นหาชื่อสถานที่...';

  _reverseGeocodeDebounce = setTimeout(async () => {
    try {
      const res = await apiFetch(`/api/maps/reverse?lat=${lat}&lng=${lng}`);
      if (res && res.ok) {
        const name = res.name || `พิกัด (${lat}, ${lng})`;
        const addr = res.display_name || name;
        _currentPickedLocation.name = name;
        _currentPickedLocation.address = addr;
        if (nameEl) nameEl.value = name;
        if (addrEl) addrEl.textContent = addr;
      } else {
        const fallbackName = `พิกัด (${lat}, ${lng})`;
        _currentPickedLocation.name = fallbackName;
        _currentPickedLocation.address = fallbackName;
        if (nameEl) nameEl.value = fallbackName;
        if (addrEl) addrEl.textContent = fallbackName;
      }
    } catch (e) {
      console.warn('[reverseGeocodeMapLocation] error:', e);
      const fallbackName = `พิกัด (${lat}, ${lng})`;
      _currentPickedLocation.name = fallbackName;
      _currentPickedLocation.address = fallbackName;
      if (nameEl) nameEl.value = fallbackName;
      if (addrEl) addrEl.textContent = fallbackName;
    }
  }, 250);
}

window.searchPlacesOnMap = async function () {
  const input = $('mapSearchInput');
  const query = input ? input.value.trim() : '';
  if (!query) {
    toast('กรุณาระบุสถานที่ที่ต้องการค้นหา', 'warning');
    return;
  }

  const btn = $('mapSearchBtn');
  const resultsContainer = $('mapSearchResults');
  if (btn) btn.disabled = true;

  try {
    const res = await apiFetch(`/api/maps/search?q=${encodeURIComponent(query)}`);
    if (!resultsContainer) return;

    if (res && res.ok && Array.isArray(res.results) && res.results.length > 0) {
      _searchedPlacesCache = res.results;
      resultsContainer.innerHTML = res.results.map((item, idx) => `
        <button type="button" class="ui-row" onclick="selectSearchedPlaceByIndex(${idx})"><span class="grow"><b>${escapeHtml(item.name || '')}</b><small>${escapeHtml(item.display_name || '')}</small></span></button>`).join('');
      resultsContainer.classList.remove('hidden');
      if (window.lucide) lucide.createIcons();
    } else {
      resultsContainer.innerHTML = `<p class="ui-empty">ไม่พบ "${escapeHtml(query)}"</p>`;
      resultsContainer.classList.remove('hidden');
    }
  } catch (e) {
    toast('ค้นหาสถานที่ล้มเหลว: ' + e.message, 'error');
  } finally {
    if (btn) btn.disabled = false;
  }
};

window.selectSearchedPlaceByIndex = function (idx) {
  const item = _searchedPlacesCache[idx];
  if (!item) return;
  selectSearchedPlace(item.lat, item.lng, item.name, item.display_name);
};

window.selectSearchedPlace = function (lat, lng, name, address) {
  _currentPickedLocation.lat = lat;
  _currentPickedLocation.lng = lng;
  _currentPickedLocation.name = name;
  _currentPickedLocation.address = address || name;

  if (_googleMapInstance) {
    _googleMapInstance.flyTo([lat, lng], 16, { animate: true, duration: 1.0 });
  }
  updateMapPin(lat, lng, false);

  const nameEl = $('mapSelectedPlaceName');
  if (nameEl) nameEl.value = name;
  const addrEl = $('mapSelectedAddress');
  if (addrEl) addrEl.textContent = address || name;

  const resultsContainer = $('mapSearchResults');
  if (resultsContainer) resultsContainer.classList.add('hidden');
};

window.mapZoomIn = function () {
  if (_googleMapInstance) _googleMapInstance.zoomIn();
};

window.mapZoomOut = function () {
  if (_googleMapInstance) _googleMapInstance.zoomOut();
};

window.mapCenterOnCurrentGps = function () {
  if (!navigator.geolocation) {
    toast('เบราว์เซอร์ของคุณไม่รองรับการดึงพิกัด GPS', 'error');
    return;
  }
  const btn = $('mapMyGpsBtn');
  if (btn) btn.disabled = true;

  navigator.geolocation.getCurrentPosition(
    (pos) => {
      const lat = Number(pos.coords.latitude.toFixed(5));
      const lng = Number(pos.coords.longitude.toFixed(5));
      if (_googleMapInstance) {
        _googleMapInstance.flyTo([lat, lng], 16, { animate: true, duration: 1.0 });
      }
      updateMapPin(lat, lng, true);
      if (btn) btn.disabled = false;
      toast(`ระบุพิกัด GPS ของคุณสำเร็จ (${lat}, ${lng})`, 'success');
    },
    (err) => {
      if (btn) btn.disabled = false;
      let msg = 'ไม่สามารถดึงพิกัด GPS ได้';
      if (err.code === 1) msg = 'กรุณาอนุญาตการเข้าถึงตำแหน่ง (Location Permission) ในเบราว์เซอร์';
      else if (err.code === 2) msg = 'สัญญาณ GPS ขาดหาย';
      else if (err.code === 3) msg = 'การค้นหาพิกัด GPS หมดเวลา';
      toast(msg, 'warning');
    },
    { enableHighAccuracy: true, timeout: 10000, maximumAge: 30000 }
  );
};

window.toggleMapTileStyle = function () {
  _googleMapStyle = (_googleMapStyle === 'm') ? 'y' : 'm';
  $('mapStyleToggleBtn').textContent = _googleMapStyle === 'y' ? 'แผนที่' : 'ดาวเทียม';

  if (_googleMapInstance && _googleMapTileLayer) {
    _googleMapInstance.removeLayer(_googleMapTileLayer);
    const tileUrl = `https://mt{s}.google.com/vt/lyrs=${_googleMapStyle}&x={x}&y={y}&z={z}`;
    _googleMapTileLayer = L.tileLayer(tileUrl, {
      subdomains: ['0', '1', '2', '3'],
      maxZoom: 20,
      attribution: '&copy; Google Maps'
    }).addTo(_googleMapInstance);
  }
};

window.confirmGoogleMapLocation = function () {
  const nameInput = $('mapSelectedPlaceName');
  const chosenName = (nameInput && nameInput.value.trim()) || _currentPickedLocation.name || 'พิกัด Google Maps';
  const lat = _currentPickedLocation.lat;
  const lng = _currentPickedLocation.lng;
  const address = _currentPickedLocation.address || chosenName;

  if (!lat || !lng) {
    toast('กรุณาเลือกตำแหน่งบนแผนที่ก่อนกดยืนยัน', 'warning');
    return;
  }

  if (_mapPickerTarget === 'composer') {
    if ($('postLocationName')) $('postLocationName').value = chosenName;
    if ($('postLatitude')) $('postLatitude').value = lat;
    if ($('postLongitude')) $('postLongitude').value = lng;

    const locBadgeTitle = $('locationBadgeTitle');
    if (locBadgeTitle) locBadgeTitle.textContent = chosenName;
    const locBadgeSubtitle = $('locationBadgeSubtitle');
    if (locBadgeSubtitle) locBadgeSubtitle.textContent = address;

    const locContainer = $('locationInputContainer');
    if (locContainer) {
      locContainer.classList.remove('hidden');
      locContainer.classList.add('flex');
    }
    toast(`แนบพิกัด Google Maps "${chosenName}" แล้ว`, 'success');
  } else if (_mapPickerTarget === 'editPost') {
    if ($('editPostLocation')) $('editPostLocation').value = chosenName;
    if ($('editPostLat')) $('editPostLat').value = lat;
    if ($('editPostLng')) $('editPostLng').value = lng;
    const coordsText = $('editPostCoordsText');
    if (coordsText) coordsText.textContent = `พิกัด: ${lat}, ${lng}`;
    toast(`อัปเดตพิกัด "${chosenName}" แล้ว`, 'success');
  } else if (_mapPickerTarget === 'groupChat') {
    if (!state.groupChat) state.groupChat = {};
    state.groupChat.pendingLocation = {
      name: chosenName,
      address,
      latitude: lat,
      longitude: lng
    };
    renderChatAttachmentPreview();
    toast(`แนบพิกัด Google Maps "${chosenName}" ในแชทแล้ว`, 'success');
  } else if (_mapPickerTarget === 'mainChat') {
    state.pendingLocation = {
      name: chosenName,
      address,
      latitude: lat,
      longitude: lng
    };
    const prev = $('mainChatLocationPreview');
    if (prev) {
      prev.classList.remove('hidden');
      prev.classList.add('flex');
    }
    const nameEl = $('mainChatLocationName');
    if (nameEl) nameEl.textContent = chosenName;
    const coordsEl = $('mainChatLocationCoords');
    if (coordsEl) coordsEl.textContent = `${lat}, ${lng} • ${address}`;
    toast(`แนบพิกัด Google Maps "${chosenName}" สำหรับถาม AI แล้ว`, 'success');
  }

  closeGoogleMapPickerModal();
  if (window.lucide) lucide.createIcons();
};

window.clearMainChatLocation = function () {
  state.pendingLocation = null;
  const prev = $('mainChatLocationPreview');
  if (prev) {
    prev.classList.add('hidden');
    prev.classList.remove('flex');
  }
};

window.clearGroupChatLocation = function () {
  if (state.groupChat) state.groupChat.pendingLocation = null;
  renderChatAttachmentPreview();
  if (window.lucide) lucide.createIcons();
};

window.clearPostLocation = function () {
  const locContainer = $('locationInputContainer');
  if (locContainer) {
    locContainer.classList.add('hidden');
    locContainer.classList.remove('flex');
  }
  if ($('postLocationName')) $('postLocationName').value = '';
  if ($('postLatitude')) $('postLatitude').value = '';
  if ($('postLongitude')) $('postLongitude').value = '';
  if ($('locationBadgeTitle')) $('locationBadgeTitle').textContent = '';
  if ($('locationBadgeSubtitle')) $('locationBadgeSubtitle').textContent = '';
};

window.clearEditPostLocation = function () {
  if ($('editPostLocation')) $('editPostLocation').value = '';
  if ($('editPostLat')) $('editPostLat').value = '';
  if ($('editPostLng')) $('editPostLng').value = '';
  if ($('editPostCoordsText')) $('editPostCoordsText').textContent = '';
};

let _isSubmittingPost = false;
submitPostBtn.onclick = async () => {
  if (_isSubmittingPost) return;
  _isSubmittingPost = true;

  const content = postInput.value.trim();
  const category = postCategory.value;
  const link = postLink.value.trim();

  const pollComp = $('pollComposer');
  const isPollActive = pollComp && !pollComp.classList.contains('hidden');
  const pollQuestion = isPollActive ? $('pollQuestion').value.trim() : '';

  const locationName = $('postLocationName') ? $('postLocationName').value.trim() : '';
  const latitude = $('postLatitude') ? $('postLatitude').value.trim() : '';
  const longitude = $('postLongitude') ? $('postLongitude').value.trim() : '';

  if (!content && !link && postFiles.length === 0 && !pollQuestion && !locationName && !latitude) {
    _isSubmittingPost = false;
    return toast('กรุณาใส่ข้อความ ลิงก์ โพลล์ แนบไฟล์ หรือแชร์พิกัดอย่างใดอย่างหนึ่ง', 'warning');
  }

  submitPostBtn.disabled = true;
  submitPostBtn.textContent = 'กำลังส่ง...';

  const formData = new FormData();
  formData.append('content', content);
  formData.append('category', category);
  formData.append('link', link);
  formData.append('author', state.user?.username || state.user || 'Current User');

  if (locationName) formData.append('location_name', locationName);
  if (latitude) formData.append('latitude', latitude);
  if (longitude) formData.append('longitude', longitude);

  postFiles.forEach(file => {
    formData.append('files', file);
  });

  // Collect poll data
  if (isPollActive) {
    const question = pollQuestion;
    const optionInputs = document.querySelectorAll('.poll-option-input');
    const options = Array.from(optionInputs).map(i => i.value.trim()).filter(v => v);

    if (question && options.length >= 2) {
      formData.append('poll_question', question);
      formData.append('poll_options', JSON.stringify(options));
    }
  }

  try {
    const res = await fetch('/api/posts', {
      method: 'POST',
      body: formData
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error);

    postInput.value = '';
    postLink.value = '';
    linkInputContainer.classList.add('hidden');
    clearPostLocation();

    // Clear poll
    if (pollComp) {
      pollComp.classList.add('hidden');
      $('pollQuestion').value = '';
      $('pollOptionsContainer').innerHTML = '';
    }

    postFiles = [];
    renderPostAttachments();
    toast('โพสต์สำเร็จแล้ว', 'success');
    loadPosts();
  } catch (e) {
    toast('โพสต์ล้มเหลว: ' + e.message, 'error');
  } finally {
    _isSubmittingPost = false;
    submitPostBtn.disabled = false;
    submitPostBtn.textContent = 'โพสต์';
  }
};

// --- Attachment Handling ---
postFileInput.onchange = () => {
  const files = Array.from(postFileInput.files);
  postFiles = [...postFiles, ...files];
  renderPostAttachments();
  postFileInput.value = ''; // Reset input
};

function renderPostAttachments() {
  postAttachmentPreview.innerHTML = postFiles.map((f, i) => `
    <div class="fd-extra"><i data-lucide="file-text"></i><span class="grow clip">${escHtml(f.name)}</span>
      <button type="button" class="ui-icon" onclick="removePostFile(${i})" title="เอาไฟล์ออก" aria-label="เอาไฟล์ ${escHtml(f.name)} ออก"><i data-lucide="x"></i></button></div>`).join('');
  initIcons();
}

function removePostFile(index) {
  postFiles.splice(index, 1);
  renderPostAttachments();
}

// --- Post Actions ---
async function voteInPoll(pollId, optionId) {
  try {
    const res = await fetch(`/api/polls/${pollId}/vote`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ option_id: optionId })
    });
    const data = await res.json();
    if (data.ok) {
      toast('ลงคะแนนสำเร็จ', 'success');
      loadPosts(); // Refresh feed to show updated vote counts
    } else {
      toast(data.error || 'ลงคะแนนไม่สำเร็จ', 'error');
    }
  } catch (e) {
    toast('เกิดข้อผิดพลาด: ' + e.message, 'error');
  }
}

async function togglePin(pid) {
  try {
    await apiFetch(`/api/posts/${pid}/pin`, { method: 'POST' });
    loadPosts();
  } catch (e) { console.error(e); }
}

async function deletePost(pid) {
  if (!await showConfirm('ลบโพสต์ถาวร', 'ยืนยัน: คุณต้องการลบโพสต์นี้ถาวรใช่หรือไม่?', { type: 'danger', confirmText: 'ลบโพสต์' })) return;
  toast('กำลังลบโพสต์...', 'info');

  try {
    const res = await fetch(`/api/posts/${pid}`, { method: 'DELETE' });
    const data = await res.json();
    if (data.ok) {
      toast('ลบโพสต์สำเร็จแล้ว', 'success');
      loadPosts();
    } else {
      throw new Error(data.error);
    }
  } catch (e) {
    toast('ลบไม่สำเร็จ: ' + e.message, 'error');
  }
}

function editPost(pid) {
  const p = state.feedPosts.find(x => x.id === pid);
  if (!p) return;

  currentEditingPostId = pid;
  editPostInput.value = p.content;
  editPostLink.value = p.link || '';
  editPostCategory.value = p.category || 'General';

  if ($('editPostLocation')) $('editPostLocation').value = p.location_name || '';
  if ($('editPostLat')) $('editPostLat').value = p.latitude != null ? p.latitude : '';
  if ($('editPostLng')) $('editPostLng').value = p.longitude != null ? p.longitude : '';
  if ($('editPostCoordsText')) {
    $('editPostCoordsText').textContent = (p.latitude != null && p.longitude != null) ? `พิกัด: ${p.latitude}, ${p.longitude}` : '';
  }

  editPostModal.classList.remove('hidden');
  editPostModal.classList.add('flex', 'items-center', 'justify-center');
  initIcons();
  editPostInput.focus();
}

closeEditPostModal.onclick = () => {
  editPostModal.classList.add('hidden');
  editPostModal.classList.remove('flex', 'items-center', 'justify-center');
  currentEditingPostId = null;
};

saveEditPostBtn.onclick = async () => {
  const content = editPostInput.value.trim();
  const link = editPostLink.value.trim();
  const category = editPostCategory.value;
  const location_name = $('editPostLocation') ? $('editPostLocation').value.trim() : '';
  const latitude = $('editPostLat') ? $('editPostLat').value.trim() : null;
  const longitude = $('editPostLng') ? $('editPostLng').value.trim() : null;

  if (!content || !currentEditingPostId) return;

  saveEditPostBtn.disabled = true;
  saveEditPostBtn.textContent = 'กำลังบันทึก';
  initIcons();

  try {
    const res = await apiFetch(`/api/posts/${currentEditingPostId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content, link, category, location_name, latitude, longitude })
    });
    if (!res.ok) throw new Error(res.error);

    toast('แก้ไขโพสต์สำเร็จ', 'success');
    editPostModal.classList.add('hidden');
    editPostModal.classList.remove('flex', 'items-center', 'justify-center');
    loadPosts();
  } catch (e) {
    toast('แก้ไขไม่สำเร็จ: ' + e.message, 'error');
  } finally {
    saveEditPostBtn.disabled = false;
    saveEditPostBtn.textContent = 'บันทึก';
    initIcons();
  }
};

async function likePost(pid) {
  try {
    const data = await apiFetch(`/api/posts/${pid}/like`, { method: 'POST' });
    if (data.ok) loadPosts();
  } catch (e) { console.error(e); }
}

async function toggleComments(pid) {
  if ($(`comments-${pid}`).classList.toggle('hidden')) return;
  initMentionInput(`comment-input-${pid}`);
  await loadComments(pid);
}

async function loadComments(pid) {
  const list = $(`comment-list-${pid}`);
  if (!list) return;
  try {
    const { comments = [] } = await apiFetch(`/api/posts/${pid}/comments`);
    const me = typeof state.user === 'object' ? state.user?.username : state.user;
    $(`comment-count-${pid}`).textContent = comments.length || '';
    list.innerHTML = comments.map(c => `
      <div class="ui-row">
        <span class="ui-avatar">${faceHtml(c.avatar_url, c.display_name || c.author)}</span>
        <span class="grow"><b>${escHtml(c.display_name || c.author)}</b><span>${highlightMentions(c.content)}</span><small>${serverDate(c.timestamp).toLocaleString('th-TH', { dateStyle: 'medium', timeStyle: 'short' })}</small></span>
        ${c.author === me || state.isAdmin ? `<button type="button" class="ui-icon" onclick="deleteComment(${pid}, ${c.id})" title="ลบ" aria-label="ลบความเห็น"><i data-lucide="trash-2"></i></button>` : ''}
      </div>`).join('');
    initIcons();
  } catch (e) {
    list.innerHTML = '<p class="ui-empty">โหลดความเห็นไม่สำเร็จ ลองใหม่อีกครั้ง</p>';
  }
}

const _submittingComments = new Set();
async function submitComment(pid) {
  if (_submittingComments.has(pid)) return;
  const input = $(`comment-input-${pid}`);
  const content = input ? input.value.trim() : '';
  if (!content) return;

  _submittingComments.add(pid);
  try {
    await apiFetch(`/api/posts/${pid}/comments`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content, author: typeof state.user === 'object' ? state.user?.username : (state.user || 'Current User') })
    });
    input.value = '';
    await loadComments(pid);
  } catch (e) {
    toast('ส่งความเห็นไม่สำเร็จ ลองใหม่อีกครั้ง', 'error');
  } finally {
    _submittingComments.delete(pid);
  }
}

async function deleteComment(pid, cid) {
  if (!await askFirst('ลบความเห็นนี้ใช่ไหม')) return;
  try {
    const res = await apiFetch(`/api/posts/${pid}/comments/${cid}`, { method: 'DELETE' });
    if (!res.ok) throw new Error(res.error || '');
    await loadComments(pid);
  } catch (e) {
    toast('ลบความเห็นไม่สำเร็จ ' + e.message, 'error');
  }
}

// ─── @Mention Autocomplete ───────────────────────────────────────────────
function escapeHTML(str) {
  if (!str) return '';
  return str.replace(/[&<>'"]/g,
    tag => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      "'": '&#39;',
      '"': '&quot;'
    }[tag] || tag)
  );
}

function highlightMentions(text) {
  if (!text) return '';
  return escapeHTML(text).replace(/@(\w+)/g, '<span class="mention-tag">@$1</span>');
}

async function fetchUserSuggestions(prefix, userFn = null) {
  try {
    let users;
    if (userFn) {
      users = await userFn();
    } else {
      const data = await apiFetch('/api/chat/users');
      if (!data.ok) return [];
      users = data.users || [];
    }
    return users.filter(u =>
      (u.username || '').toLowerCase().startsWith(prefix.toLowerCase()) ||
      (u.display_name || '').toLowerCase().startsWith(prefix.toLowerCase())
    ).slice(0, 6);
  } catch { return []; }
}

// Returns members of the CURRENT chat context (room members or DM partner)
async function fetchChatContextUsers() {
  const chat = state.currentChat;
  if (!chat) return [];
  if (chat.type === 'dm') {
    // DM: just the other person + current user (so they can @themselves too)
    const profile = await apiFetch('/api/chat/users');
    const all = profile.ok ? profile.users || [] : [];
    return all.filter(u => u.username.toLowerCase() === chat.id.toLowerCase());
  }
  // Room: fetch actual members from the new endpoint
  try {
    const data = await apiFetch(`/api/chat/rooms/${chat.id}/members`);
    if (data.ok) return data.users || [];
  } catch { }
  return [];
}

// พิมพ์ @ แล้วเลือกชื่อ ใช้ลูกศรกับ Enter ได้
function initMentionInput(inputId, userFn = null) {
  const input = $(inputId);
  if (!input || input._mentionInitialized) return;
  input._mentionInitialized = true;

  const list = Object.assign(document.createElement('div'), { className: 'ui ui-menu mentions', hidden: true });
  list.setAttribute('role', 'listbox');
  const wrap = Object.assign(document.createElement('div'), { className: 'mention-wrap relative flex-1 w-full flex items-center' });
  input.before(wrap);
  wrap.append(input, list);

  let timer = null;
  const close = () => { clearTimeout(timer); list.hidden = true; };
  const select = row => [...list.children].forEach(r => r.setAttribute('aria-selected', String(r === row)));
  const typed = () => input.value.slice(0, input.selectionStart).match(/(?:^|\s)@(\S*)$/);

  function pick(row) {
    const end = input.selectionStart, start = end - typed()[1].length;
    input.setRangeText(`${row.dataset.username} `, start, end, 'end');
    input.focus();
    close();
  }

  input.addEventListener('input', () => {
    clearTimeout(timer);
    const word = typed();
    if (!word) return close();
    timer = setTimeout(async () => {
      const users = await fetchUserSuggestions(word[1], userFn);
      if (!users.length || typed()?.[1] !== word[1]) return close();
      list.innerHTML = users.map(u => `
        <button type="button" class="ui-row" role="option" tabindex="-1" data-username="${escHtml(u.username)}">
          <span class="ui-avatar">${u.avatar_url ? `<img src="${_safeUrl(u.avatar_url)}" alt="">` : escHtml(nameInitial(u.display_name || u.username))}</span>
          <span class="grow"><b class="clip">${escHtml(u.display_name || u.username)}</b><small class="clip">@${escHtml(u.username)}</small></span>
        </button>`).join('');
      [...list.children].forEach(row => { row.onmousedown = e => { e.preventDefault(); pick(row); }; });
      select(list.firstElementChild);
      list.hidden = false;
    }, 200);
  });
  input.addEventListener('blur', close);

  // capture: ต้องมาก่อนปุ่ม Enter ที่ใช้ส่งข้อความ
  input.addEventListener('keydown', e => {
    if (list.hidden) return;
    const now = list.querySelector('[aria-selected=true]');
    if (e.key === 'ArrowDown') select(now.nextElementSibling || list.firstElementChild);
    else if (e.key === 'ArrowUp') select(now.previousElementSibling || list.lastElementChild);
    else if (e.key === 'Enter' || e.key === 'Tab') pick(now);
    else if (e.key === 'Escape') close();
    else return;
    e.preventDefault();
    e.stopImmediatePropagation();
  }, true);
}

async function summarizePost(pid, btn) {
  const p = state.feedPosts.find(x => x.id === pid);
  if (p && p.summary) {
    toggleSummary(pid);
    return;
  }

  const originalHtml = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = '<i class="animate-spin" data-lucide="loader-2"></i>';
  initIcons();

  try {
    const data = await apiFetch(`/api/posts/${pid}/summarize`, { method: 'POST' });
    if (data.ok) {
      toast('AI สรุปข้อความสำเร็จ', 'success');
      loadPosts();
    } else {
      throw new Error(data.error);
    }
  } catch (e) {
    toast('AI สรุปล้มเหลว: ' + e.message, 'error');
  } finally {
    btn.disabled = false;
    btn.innerHTML = originalHtml;
    initIcons();
  }
}


// State to track current user's reaction per post
const myReactions = {}; // { postId: reactionType | null }
const _pickerTimers = {}; // { [pid]: { timer: number, animTimer: number } }

function clearPickerTimers(pid) {
  if (_pickerTimers[pid]) {
    if (_pickerTimers[pid].timer) clearTimeout(_pickerTimers[pid].timer);
    if (_pickerTimers[pid].animTimer) clearTimeout(_pickerTimers[pid].animTimer);
    delete _pickerTimers[pid];
  }
}

function showReactionPicker(pid) {
  clearPickerTimers(pid);
  const el = document.getElementById(`rpicker-${pid}`);
  if (!el) return;
  el.style.display = 'block';
  // Force reflow for reliable transition
  void el.offsetHeight;
  el.style.opacity = '1';
  el.style.transform = 'translateY(0) scale(1)';
}

function hideReactionPicker(pid, immediate = false) {
  clearPickerTimers(pid);
  const el = document.getElementById(`rpicker-${pid}`);
  if (!el) return;
  if (immediate) {
    el.style.opacity = '0';
    el.style.transform = 'translateY(6px) scale(0.95)';
    el.style.display = 'none';
    return;
  }
  el.style.opacity = '0';
  el.style.transform = 'translateY(6px) scale(0.95)';
  const animTimer = setTimeout(() => {
    if (el) el.style.display = 'none';
    delete _pickerTimers[pid];
  }, 180);
  _pickerTimers[pid] = { timer: null, animTimer };
}

function hideReactionPickerDelayed(pid) {
  clearPickerTimers(pid);
  const timer = setTimeout(() => {
    hideReactionPicker(pid, false);
  }, 350); // Comfortable 350ms grace period so it never vanishes accidentally
  _pickerTimers[pid] = { timer, animTimer: null };
}

function handleReactionTriggerClick(pid, e) {
  if (e) e.stopPropagation();
  const current = myReactions[pid];
  if (current) {
    // Already reacted -> click removes reaction (unlike)
    setReaction(pid, current);
    hideReactionPicker(pid, true);
  } else {
    // Not reacted yet -> set 'like' AND open dock briefly so user can pick another reaction if desired
    setReaction(pid, 'like');
    showReactionPicker(pid);
    // Auto-hide after 1.8s unless user hovers over dock
    const timer = setTimeout(() => {
      hideReactionPicker(pid, false);
    }, 1800);
    _pickerTimers[pid] = { timer, animTimer: null };
  }
}

async function setReaction(pid, reaction) {
  hideReactionPicker(pid, true); // Instantly close reaction dock
  try {
    const res = await fetch(`/api/posts/${pid}/react`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reaction })
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error);

    myReactions[pid] = data.reacted ? data.reaction : null;
    updateReactionUI(pid, data.counts, data.total, myReactions[pid]);
  } catch (e) {
    console.error('Reaction error:', e);
    toast('ไม่สามารถกด Reaction ได้', 'error');
  }
}

function quickReact(pid, defaultReaction) {
  const current = myReactions[pid];
  setReaction(pid, current || defaultReaction);
}

function updateReactionUI(pid, counts, total, myReaction) {
  const cfg = myReaction ? REACTION_CONFIG[myReaction] : null;
  const iconEl = document.getElementById(`my-reaction-icon-${pid}`);
  if (!iconEl) return;

  iconEl.innerHTML = cfg ? cfg.emoji : '<i data-lucide="thumbs-up"></i>';
  if (!cfg) initIcons();
  document.getElementById(`react-label-${pid}`).textContent = cfg ? cfg.label : 'ถูกใจ';
  document.querySelector(`.reaction-trigger[data-pid="${pid}"]`)?.classList.toggle('on', !!cfg);

  const countsEl = document.getElementById(`reaction-counts-${pid}`);
  const top = Object.entries(counts || {}).filter(([, c]) => c > 0).sort((a, b) => b[1] - a[1]).slice(0, 3);
  countsEl.classList.toggle('hidden', !total);
  countsEl.textContent = `${top.map(([type]) => REACTION_CONFIG[type]?.emoji || '👍').join('')} ${total} คน`;

  document.querySelectorAll(`.reaction-btn[data-pid="${pid}"]`).forEach(btn => btn.classList.toggle('on', btn.dataset.reaction === myReaction));
}

// Close open reaction picker docks on outside click
document.addEventListener('click', (e) => {
  if (!e.target.closest('.reaction-picker') && !e.target.closest('.reaction-trigger')) {
    document.querySelectorAll('.reaction-picker').forEach(el => {
      if (el.style.display !== 'none') {
        const pid = el.id.replace('rpicker-', '');
        hideReactionPicker(pid, true);
      }
    });
  }
});

async function openReactionsModal(pid) {
  try {
    const res = await fetch(`/api/posts/${pid}/reactions`);
    const data = await res.json();
    if (!data.ok) throw new Error();
    myReactions[pid] = data.my_reaction;

    const tabs = Object.entries(data.counts).filter(([type]) => REACTION_CONFIG[type]);
    const modal = openInfoModal(`กดถูกใจ ${data.total} คน`, `
      <div class="ui-tabs">
        <button type="button" class="active" onclick="switchReactionTab('all', this)">ทั้งหมด</button>
        ${tabs.map(([type, count]) => `<button type="button" onclick="switchReactionTab('${type}', this)">${REACTION_CONFIG[type].emoji} ${count}</button>`).join('')}
      </div>
      <div class="ui-list">${renderReactionsList(data.reactions || [], 'all')}</div>`);
    modal._reactions = data.reactions || [];
  } catch (e) {
    toast('โหลดรายชื่อไม่สำเร็จ ลองใหม่อีกครั้ง', 'error');
  }
}

function renderReactionsList(reactions, filterKey) {
  return reactions.filter(r => filterKey === 'all' || r.reaction === filterKey).map(r => {
    const cfg = REACTION_CONFIG[r.reaction] || REACTION_CONFIG.like;
    return `
      <div class="ui-row">
        <span class="ui-avatar">${_safeUrl(r.avatar_url) ? `<img src="${_safeUrl(r.avatar_url)}" alt="">` : escHtml(nameInitial(r.display_name))}</span>
        <b class="grow">${escHtml(r.display_name)}</b><span title="${escHtml(cfg.label)}">${cfg.emoji}</span>
      </div>`;
  }).join('') || '<p class="ui-empty">ยังไม่มีใครกด</p>';
}

function switchReactionTab(key, btn) {
  const modal = btn.closest('.ui-modal');
  btn.parentElement.querySelectorAll('button').forEach(b => b.classList.toggle('active', b === btn));
  modal.querySelector('.ui-list').innerHTML = renderReactionsList(modal._reactions || [], key);
}

// Load initial reaction state when posts are rendered
async function loadPostReactions(pid) {
  try {
    const res = await fetch(`/api/posts/${pid}/reactions`);
    const data = await res.json();
    if (!data.ok) return;
    myReactions[pid] = data.my_reaction;
    updateReactionUI(pid, data.counts, data.total, data.my_reaction);
  } catch (e) { /* silent */ }
}

if ($('feedFilters')) {
  $('feedFilters').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-cat]');
    if (!btn) return;
    $('feedFilters').querySelectorAll('button').forEach(b => b.classList.toggle('active', b === btn));
    // เขียนโพสต์ในหมวดที่เปิดดูอยู่ ถ้าช่องยังว่าง
    if (btn.dataset.cat !== 'All' && postCategory && !postInput.value.trim()) postCategory.value = btn.dataset.cat;
    loadPosts(btn.dataset.cat);
  });
}

function _syncSocketPresence() {
  try {
    if (!socket || !socket.connected || !state.user) return;
    const me = (typeof state.user === 'object' ? state.user?.username : state.user) || '';
    if (!me) return;
    socket.emit('join', { room: 'user_' + me.toLowerCase() });
    socket.emit('join', { room: 'dm_' + me.toLowerCase() });
    if (state.currentView === 'whiteboard') {
      socket.emit('join_whiteboard');
    }
    socket.emit('user_online', {
      room: state.currentChat ? state.currentChat.name : 'General',
      room_id: state.currentChat?.id || 1,
      type: state.currentChat?.type || 'room',
      username: me
    });
    socket.emit('webrtc_ready');
  } catch (e) { }
}

/* ─── Web Sockets & Theme Initialization ─── */
function initSocket() {
  if (!socket) return;
  if (socket._orgchatBound) {
    _syncSocketPresence();
    return;
  }
  socket._orgchatBound = true;

  socket.on('connect', () => {
    console.log("✅ Socket connected!");
    _hideConnBanner();
    _syncSocketPresence();
  });

  if (socket.connected) {
    _hideConnBanner();
    _syncSocketPresence();
  }

  socket.on('disconnect', (reason) => {
    console.warn("⚠️ Socket disconnected:", reason);
    if (reason === 'io client disconnect') return;
    // Socket.IO v4 ไม่ต่อใหม่อัตโนมัติเมื่อฝั่งเซิร์ฟเวอร์ตัดสาย (เช่น รีสตาร์ตเซิร์ฟเวอร์)
    if (reason === 'io server disconnect') {
      setTimeout(() => {
        try { if (socket && !socket.connected) socket.connect(); } catch (_) {}
      }, 1000);
    }
    if (!document.hidden) _scheduleConnBanner();
  });

  // Socket.IO v4 ส่ง reconnect_attempt / reconnect บน Manager (socket.io) ไม่ใช่บน socket โดยตรง
  if (socket.io && typeof socket.io.on === 'function') {
    socket.io.on('reconnect_attempt', (n) => {
      const el = document.getElementById('_connBanner');
      if (el) {
        const sp = el.querySelector('span');
        const txt = `การเชื่อมต่อขาดหาย กำลังต่อใหม่ (${n})...`;
        if (sp) sp.textContent = txt;
        else el.textContent = txt;
      }
    });

    socket.io.on('reconnect', () => {
      const hadBanner = !!document.getElementById('_connBanner');
      _hideConnBanner();
      if (hadBanner) toast('เชื่อมต่อสำเร็จแล้วค่ะ', 'success');
    });
  }

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      _cancelConnBannerTimer();
      return;
    }
    if (socket && !socket.connected) {
      try { socket.connect(); } catch (_) {}
      _scheduleConnBanner();
    } else {
      _hideConnBanner();
    }
  });

  window.addEventListener('online', () => {
    if (socket && !socket.connected) {
      try { socket.connect(); } catch (_) {}
    }
  });

  socket.on('new_message', (data) => {
    try {
      const _cid = data.type === 'dm' ? data.sender : data.room_id;
      if (data.sender && _cid != null) hideTypingIndicator(data.sender, _cid);
    } catch (e) { }
    // Determine if this message is for the currently OPEN and VISIBLE chat
    const isCurrentChat = state.currentChat && state.currentChat.id && (
      (data.type === 'room' && String(data.room_id) === String(state.currentChat.id)) ||
      (data.type === 'dm' && (String(data.sender_id) === String(state.currentChat.id) || String(data.recipient) === String(state.currentChat.id)))
    );
    const isVisible = isCurrentChat && state.groupChat.isOpen && !groupChatModal.classList.contains('hidden');
    const currentUser = (typeof state.user === 'object' ? state.user?.username : state.user);

    if (isVisible) {
      const mine = data.sender === currentUser;
      if (mine) {
        // ส่งจากอีกแท็บ/อุปกรณ์ของเรา (หรือซ็อกเก็ตมาก่อนคำตอบ POST) → ถอดข้อความ "กำลังส่ง" ที่ซ้ำกันออกก่อน
        state.groupChat.messages = (state.groupChat.messages || []).filter(x => !(x._pending && x.text === data.text));
      }
      if (data.id != null && _chatAppendIfNew(_chatMsgFromPayload(data))) {
        renderChatMessages(true);
        if (!mine) {
          window._lastSocketMsgPingAt = Date.now();
          window.soundEngine?.playMessagePing?.();
          try { sendReadSignal(); } catch (e) { }
        }
      }
      _chatScheduleReconcile(mine ? 2500 : 1500);
      loadChatList();
    } else {
      // Message is for another chat or we are not looking at the chat modal
      if (String(data.sender || '').toLowerCase() !== String(currentUser || '').toLowerCase()) {
        window._lastSocketMsgPingAt = Date.now();
        window.soundEngine?.playMessagePing?.();
        if (data.text && data.text.includes('[RECONCILE_ACTION]')) {
          toast('มีค่าใช้จ่ายใหม่จาก LINE ให้ตรวจสอบ กรุณาเปิดแอปเพื่อยืนยัน', 'info');
        }
        console.log("🔔 New message in background, showing notification...");
        loadUnreadCounts();
        loadChatList();
      } else {
        // If it's our own message, we should still refresh the list to see it
        loadChatList();
      }
    }
  });

  // Listen for user status updates (online/offline)
  socket.on('user_status_updated', (data) => onPresenceEvent(data));

  // Listen for typing indicators
  socket.on('user_typing', (data) => {
    showTypingIndicator(data.username, data.display_name || data.username, data.chat_id ?? data.room_id);
  });

  socket.on('user_stopped_typing', (data) => {
    hideTypingIndicator(data.username, data.chat_id ?? data.room_id);
  });

  // Listen for read receipts
  socket.on('message_read_receipt', (data) => {
    console.log("✅ Message Read Receipt:", data);
    if (data.message_id) {
      updateMessageReadStatus(data.message_id, data.read_by_count, data.read_receipts);
    }
  });

  socket.on('error', (data) => {
    console.error("❌ Socket Error:", data);
  });

  // Listen for read updates from others
  socket.on('read_update', (data) => {
    const isCurrentChat = state.currentChat && state.currentChat.id && (
      (data.type === 'room' && String(data.id) === String(state.currentChat.id)) ||
      (data.type === 'dm' && String(data.id) === String(state.currentChat.id))
    );
    if (isCurrentChat) {
      // Refresh current chat to show updated read receipts
      loadChatMessages(false, true);
    }
  });

  // Listen for local scan status updates
  socket.on('local_scan_status', (data) => {
    console.log("📂 Local Scan Status Received:", data);
    if (data.ok) {
      toast(data.message, 'success');
    } else {
      toast(data.message, 'error');
    }
  });

  // Real-time permission / role / team-lead sync (takes effect immediately without manual page reload)
  let _permSyncTimer = null;
  socket.on('permissions_updated', (data) => {
    if (data && data.org_id && state.orgId && Number(data.org_id) !== Number(state.orgId)) return;
    if (_permSyncTimer) clearTimeout(_permSyncTimer);
    _permSyncTimer = setTimeout(async () => {
      _permSyncTimer = null;
      await applyRealtimePermissionSync(true);
    }, 180);
  });

  // WebRTC Signaling — handled by initWebRTCSignaling() at bottom of file

}

const _VIEW_TO_MODULE = {
  'salary-cert': 'salary-cert',
  kanban: 'kanban', meetings: 'meetings', whiteboard: 'whiteboard',
  crm: 'crm', quotation: 'quotation', 'reply-assistant': 'reply-assistant',
  dashboard: 'dashboard', wht: 'dashboard', drive: 'dashboard',
  'receipt-replacement': 'receipt-replacement',
  viz: 'viz', 'csv-explorer': 'viz',
};
function _isModuleDisabled(viewId) {
  const mod = _VIEW_TO_MODULE[viewId];
  return !!(mod && state.disabledModules && state.disabledModules.has(mod));
}

function _isCurrentViewStillAllowed() {
  const v = state.currentView;
  if (!v) return true;
  if (_isModuleDisabled(v)) return false;
  const full = !!(state.isSuperAdmin || state.isOrgOwner);
  if (v === 'dashboard' || v === 'wht' || v === 'drive') return full || !!state.canViewFinancial;
  if (v === 'quotation' || v === 'crm') return full || !!state.canManageSales;
  if (v === 'salary-cert') return true;
  if (v === 'viz' || v === 'kb' || v === 'wiki') return full || !!state.canViewKB;
  if (v === 'plan') return full || !!state.isOrgAdmin;
  if (v === 'org') return full || !!state.isOrgAdmin || !!state.isAdmin;
  if (v === 'line-groups') return full || !!state.isOrgAdmin || !!state.isAdmin || !!state.canBroadcastLine;
  if (v === 'admin' || v === 'super-admin' || v === 'reconciliation') return !!state.isSuperAdmin;
  return true;
}

const _LEAVE_TH_MAP = {
  sick: 'ลาป่วย', personal: 'ลากิจ', annual: 'ลาพักร้อน', vacation: 'ลาพักร้อน',
  maternity: 'ลาคลอด', ordination: 'ลาบวช', military: 'ลารับราชการทหาร', other: 'ลาอื่นๆ'
};
function _leaveTypeTh(raw) {
  const k = String(raw || '').trim().toLowerCase();
  return _LEAVE_TH_MAP[k] || raw || 'ลางาน';
}

async function loadHomePendingApprovals() {
  const card = $('homePendingApprovalsCard');
  const list = $('homePendingApprovalsList');
  const badge = $('homePendingApprovalsBadge');
  if (!card || !list) return;
  try {
    const d = await apiFetch('/api/home/pending-approvals');
    if (!d || !d.ok || !d.show || !d.total_count) {
      card.classList.add('hidden');
      return;
    }
    card.classList.remove('hidden');
    if (badge) {
      const parts = [];
      if (d.leave_count > 0) parts.push(`ลางาน ${d.leave_count}`);
      if (d.expense_count > 0) parts.push(`เบิกเงิน ${d.expense_count}`);
      if (d.correction_count > 0) parts.push(`แก้เวลา ${d.correction_count}`);
      badge.textContent = parts.length ? `· ${parts.join(' · ')}` : '';
    }
    const canOpenOrg = !!(state.isSuperAdmin || state.isOrgOwner || state.isOrgAdmin || state.isAdmin);
    const rows = [];
    (d.leaves || []).slice(0, 4).forEach(l => {
      const range = l.end_date && l.end_date !== l.start_date ? `${l.start_date} – ${l.end_date}` : (l.start_date || '');
      const onClick = canOpenOrg
        ? "showView('org'); if (typeof switchOrgTab === 'function') switchOrgTab('leave');"
        : "showView('leave'); if (typeof showPane === 'function') showPane('leaveApproveCard'); if (typeof loadLeaveApprovePane === 'function') loadLeaveApprovePane();";
      rows.push(`
        <button type="button" class="ui-row" onclick="${onClick}">
          <span class="kp-ic g-work"><i data-lucide="calendar-off"></i></span>
          <span class="grow">
            <b>${escHtml(l.display_name)} · ${escHtml(_leaveTypeTh(l.leave_type))}</b>
            <small>${escHtml([range, l.reason].filter(Boolean).join(' · '))}</small>
          </span>
          <span class="ui-tag warn">รออนุมัติลา</span>
        </button>`);
    });
    (d.expenses || []).slice(0, 4).forEach(ex => {
      const amt = '฿' + new Intl.NumberFormat('th-TH', { maximumFractionDigits: 2 }).format(ex.amount || 0);
      const who = ex.requester_name || ex.requester || '';
      const subParts = [`ขอเบิกโดย ${who}`];
      if (Number(ex.attachment_count) > 0) subParts.push(`หลักฐาน ${Number(ex.attachment_count)} ไฟล์`);
      rows.push(`
        <button type="button" class="ui-row" onclick="openExpenseApprovalDetail(${Number(ex.id)}, () => { loadHomePendingApprovals(); loadHomeMyRequests(); })">
          <span class="kp-ic g-money"><i data-lucide="wallet"></i></span>
          <span class="grow">
            <b>${escHtml(ex.title)} (${escHtml(amt)})</b>
            <small>${escHtml(subParts.join(' · '))}</small>
          </span>
          <span class="ui-tag warn">รออนุมัติเบิก</span>
        </button>`);
    });
    (d.corrections || []).slice(0, 4).forEach(co => {
      const times = [co.requested_check_in && `เข้า ${co.requested_check_in}`, co.requested_check_out && `ออก ${co.requested_check_out}`].filter(Boolean).join(' · ');
      rows.push(`
        <button type="button" class="ui-row" onclick="showView('attendance'); if (typeof showPane === 'function') showPane('attHrManageCard'); if (typeof loadHrAttendancePane === 'function') loadHrAttendancePane();">
          <span class="kp-ic g-work"><i data-lucide="clock-arrow-up"></i></span>
          <span class="grow">
            <b>${escHtml(co.display_name || co.username)} · แก้เวลา ${escHtml(co.target_date)}</b>
            <small>${escHtml([times, co.reason].filter(Boolean).join(' · '))}</small>
          </span>
          <span class="ui-tag warn">รออนุมัติแก้เวลา</span>
        </button>`);
    });
    list.innerHTML = rows.join('');
    if (typeof initIcons === 'function') initIcons();
  } catch {
    card.classList.add('hidden');
  }
}

async function loadHomeMyRequests() {
  const card = $('homeMyRequestsCard');
  const list = $('homeMyRequestsList');
  const badge = $('homeMyRequestsBadge');
  if (!card || !list) return;
  try {
    const d = await apiFetch('/api/home/my-requests');
    const items = (d && d.ok && Array.isArray(d.items)) ? d.items : [];
    if (!d || !d.ok || !d.show || !items.length) {
      card.classList.add('hidden');
      return;
    }
    card.classList.remove('hidden');
    if (badge) {
      badge.textContent = d.pending_count > 0 ? `· รออนุมัติ ${d.pending_count}` : `· ${items.length} รายการ`;
    }
    const STATUS_MAP = {
      pending: ['warn', 'รออนุมัติ'],
      approved: ['ok', 'อนุมัติแล้ว'],
      paid: ['ok', 'โอนเงินแล้ว'],
      rejected: ['bad', 'ไม่อนุมัติ'],
      cancelled: ['', 'ยกเลิกแล้ว'],
    };
    list.innerHTML = items.map(it => {
      const [tagCls, tagLbl] = STATUS_MAP[it.status] || ['', it.status || ''];
      if (it.kind === 'time_correction') {
        const metaParts = [it.reason];
        if (it.status !== 'pending' && it.approver_name) metaParts.push(`โดย ${it.approver_name}`);
        if (it.note) metaParts.push(it.note);
        return `
          <button type="button" class="ui-row wrap" onclick="showView('attendance')">
            <span class="kp-ic g-work"><i data-lucide="clock-arrow-up"></i></span>
            <span class="grow">
              <b>${escHtml(it.title || 'คำขอแก้ไขเวลา')}</b>
              <small>${escHtml(metaParts.filter(Boolean).join(' · '))}</small>
            </span>
            <span class="ui-tag ${tagCls}">${escHtml(tagLbl)}</span>
          </button>`;
      }
      if (it.kind === 'leave') {
        const ltLabel = _leaveTypeTh(it.leave_type);
        const range = it.end_date && it.end_date !== it.start_date ? `${it.start_date} – ${it.end_date}` : (it.start_date || '');
        const metaParts = [range];
        if (it.status !== 'pending' && it.approver_name) metaParts.push(`โดย ${it.approver_name}`);
        if (it.note) metaParts.push(it.note);
        else if (it.reason) metaParts.push(it.reason);
        return `
          <button type="button" class="ui-row wrap" onclick="showView('leave')">
            <span class="kp-ic g-work"><i data-lucide="calendar-off"></i></span>
            <span class="grow">
              <b>${escHtml(ltLabel)}</b>
              <small>${escHtml(metaParts.filter(Boolean).join(' · '))}</small>
            </span>
            <span class="ui-tag ${tagCls}">${escHtml(tagLbl)}</span>
          </button>`;
      }
      const amt = '฿' + new Intl.NumberFormat('th-TH', { maximumFractionDigits: 2 }).format(it.amount || 0);
      const metaParts = ['คำขอเบิกเงิน'];
      if (Number(it.attachment_count) > 0) metaParts.push(`หลักฐาน ${Number(it.attachment_count)} ไฟล์`);
      if (it.status !== 'pending' && it.approver_name) metaParts.push(`โดย ${it.approver_name}`);
      if (it.note) metaParts.push(it.note);
      return `
        <button type="button" class="ui-row wrap" onclick="openExpenseApprovalDetail(${Number(it.id)}, loadHomeMyRequests)">
          <span class="kp-ic g-money"><i data-lucide="wallet"></i></span>
          <span class="grow">
            <b>${escHtml(it.title)} (${escHtml(amt)})</b>
            <small>${escHtml(metaParts.filter(Boolean).join(' · '))}</small>
          </span>
          <span class="ui-tag ${tagCls}">${escHtml(tagLbl)}</span>
        </button>`;
    }).join('');
    if (typeof initIcons === 'function') initIcons();
  } catch {
    card.classList.add('hidden');
  }
}

function _fmtApprovalFileSize(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(n < 10 * 1024 ? 1 : 0)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function _openApprovalImageLightbox(url, name) {
  const box = document.createElement('div');
  box.className = 'ui ui-modal wide exp-lightbox';
  box.innerHTML = `
    <div role="dialog" aria-modal="true" aria-label="${escHtml(name || 'ดูรูปหลักฐาน')}" class="exp-lightbox-dialog">
      <header>
        <h2 class="exp-lightbox-title">${escHtml(name || 'รูปหลักฐาน')}</h2>
        <div class="exp-lightbox-acts">
          <a class="ui-btn" href="${escHtml(url)}?download=1" download="${escHtml(name || 'receipt')}"><i data-lucide="download"></i><span>ดาวน์โหลด</span></a>
          <a class="ui-btn" href="${escHtml(url)}" target="_blank" rel="noopener"><i data-lucide="external-link"></i><span>แท็บใหม่</span></a>
          <button type="button" class="ui-icon" data-close aria-label="ปิด"><i data-lucide="x"></i></button>
        </div>
      </header>
      <div class="body exp-lightbox-body">
        <img src="${escHtml(url)}" alt="${escHtml(name || 'หลักฐาน')}">
      </div>
    </div>`;
  const close = () => { document.removeEventListener('keydown', onKey); box.remove(); };
  const onKey = (e) => { if (e.key === 'Escape') close(); };
  box.addEventListener('click', (e) => { if (e.target === box) close(); });
  box.querySelector('[data-close]').onclick = close;
  document.addEventListener('keydown', onKey);
  document.body.appendChild(box);
  if (typeof initIcons === 'function') initIcons();
}

function openExpenseClaimModal() {
  if (_isModuleDisabled('dashboard')) {
    toast('องค์กรนี้ปิดใช้งานโมดูลการเงินและเบิกเงิน', 'warning');
    return;
  }
  const MAX_FILES = 5;
  const MAX_BYTES = 10 * 1024 * 1024;
  const ALLOWED_RE = /\.(jpe?g|jfif|png|webp|gif|bmp|heic|heif|pdf|docx?|xlsx?|csv|txt)$/i;
  const selectedFiles = [];
  const previewUrls = new Map();

  const form = openFormModal('ส่งคำขอเบิกเงิน', `
    <label>รายการที่ขอเบิก<input class="ui-input" name="title" required maxlength="120" placeholder="เช่น ค่าเดินทางพบลูกค้า, ค่าอุปกรณ์สำนักงาน"></label>
    <label>จำนวนเงิน (บาท)<input class="ui-input" name="amount" type="number" inputmode="decimal" step="0.01" min="0.01" max="10000000" required placeholder="0.00"></label>
    <label>รายละเอียด / เลขที่ใบเสร็จ (ถ้ามี)<textarea class="ui-input" name="detail" rows="3" maxlength="500" placeholder="ระบุวันที่ ชื่อร้าน หรือหมายเหตุเพิ่มเติมให้ฝ่ายการเงินพิจารณา"></textarea></label>
    <div class="exp-att-field">
      <div class="exp-att-head">
        <span>หลักฐานประกอบการเบิก</span>
        <small id="expAttCounter">0 / ${MAX_FILES} ไฟล์</small>
      </div>
      <input type="file" id="expClaimFileInput" multiple accept="image/*,.pdf,.doc,.docx,.xls,.xlsx,.csv,.txt" style="display:none">
      <button type="button" id="expClaimAddFileBtn" class="exp-dropzone">
        <span class="exp-dz-title"><i data-lucide="paperclip"></i>แนบใบเสร็จ / สลิป / เอกสาร</span>
        <small>รองรับรูปภาพ (JPG, PNG, WebP, HEIC), PDF, Word, Excel · สูงสุด ${MAX_FILES} ไฟล์</small>
      </button>
      <div id="expClaimFileList" class="exp-file-list"></div>
    </div>`,
  async f => {
    const title = (f.elements.title?.value || '').trim();
    const amount = parseFloat(f.elements.amount?.value);
    const detail = (f.elements.detail?.value || '').trim();
    if (!title) throw new Error('กรุณาระบุรายการที่ขอเบิก');
    if (!amount || amount <= 0) throw new Error('กรุณาระบุจำนวนเงินมากกว่า 0 บาท');
    const fd = new FormData();
    fd.append('title', title);
    fd.append('amount', String(amount));
    fd.append('detail', detail);
    selectedFiles.forEach(file => fd.append('files', file, file.name || 'receipt.jpg'));
    const res = await apiFetch('/api/org/approvals', { method: 'POST', body: fd });
    if (res && res.ok === false) throw new Error(res.error || res.message || 'ส่งคำขอเบิกเงินไม่สำเร็จ');
    previewUrls.forEach(u => { try { URL.revokeObjectURL(u); } catch {} });
    previewUrls.clear();
    toast(selectedFiles.length
      ? `ส่งคำขอเบิกเงินพร้อมหลักฐาน ${selectedFiles.length} ไฟล์แล้ว รอฝ่ายการเงินอนุมัติ`
      : 'ส่งคำขอเบิกเงินแล้ว รอฝ่ายการเงินอนุมัติ', 'success');
    loadHomeMyRequests();
    loadHomePendingApprovals();
    if (typeof loadExpApprovalsTab === 'function' && state.currentView === 'dashboard' && typeof expTab !== 'undefined' && expTab === 'approvals') {
      loadExpApprovalsTab();
    }
  }, { ok: 'ส่งคำขอเบิก' });

  const fileInput = form.querySelector('#expClaimFileInput');
  const addBtn = form.querySelector('#expClaimAddFileBtn');
  const listEl = form.querySelector('#expClaimFileList');
  const counterEl = form.querySelector('#expAttCounter');

  const cleanupUrls = () => {
    previewUrls.forEach(u => { try { URL.revokeObjectURL(u); } catch {} });
    previewUrls.clear();
  };
  form.querySelector('[data-close]')?.addEventListener('click', cleanupUrls);

  const renderFiles = () => {
    if (counterEl) counterEl.textContent = `${selectedFiles.length} / ${MAX_FILES} ไฟล์`;
    if (addBtn) addBtn.disabled = selectedFiles.length >= MAX_FILES;
    if (!listEl) return;
    if (!selectedFiles.length) {
      listEl.innerHTML = '';
      return;
    }
    listEl.innerHTML = selectedFiles.map((file, idx) => {
      const isImg = /^image\//i.test(file.type) || /\.(jpe?g|jfif|png|webp|gif|bmp)$/i.test(file.name);
      let thumb = `<span class="exp-file-ic"><i data-lucide="file-text"></i></span>`;
      if (isImg) {
        let u = previewUrls.get(file);
        if (!u) { u = URL.createObjectURL(file); previewUrls.set(file, u); }
        thumb = `<img class="exp-file-thumb" src="${u}" alt="">`;
      }
      return `
        <div class="exp-file-item">
          ${thumb}
          <div class="exp-file-meta">
            <b>${escHtml(file.name || 'รูปหลักฐาน')}</b>
            <small>${escHtml(_fmtApprovalFileSize(file.size))}</small>
          </div>
          <button type="button" class="ui-icon" data-rm-idx="${idx}" title="ลบไฟล์นี้" aria-label="ลบไฟล์นี้"><i data-lucide="x"></i></button>
        </div>`;
    }).join('');
    listEl.querySelectorAll('[data-rm-idx]').forEach(btn => {
      btn.onclick = () => {
        const idx = Number(btn.dataset.rmIdx);
        const [removed] = selectedFiles.splice(idx, 1);
        if (removed && previewUrls.has(removed)) {
          try { URL.revokeObjectURL(previewUrls.get(removed)); } catch {}
          previewUrls.delete(removed);
        }
        renderFiles();
      };
    });
    if (typeof initIcons === 'function') initIcons();
  };

  if (addBtn && fileInput) {
    addBtn.onclick = () => { if (selectedFiles.length < MAX_FILES) fileInput.click(); };
    fileInput.onchange = () => {
      const incoming = Array.from(fileInput.files || []);
      fileInput.value = '';
      for (const file of incoming) {
        if (selectedFiles.length >= MAX_FILES) {
          toast(`แนบหลักฐานได้สูงสุด ${MAX_FILES} ไฟล์ต่อคำขอ`, 'warning');
          break;
        }
        const isImgMime = /^image\//i.test(file.type || '');
        if (!isImgMime && !ALLOWED_RE.test(file.name || '')) {
          toast(`ไฟล์ ${file.name} ไม่รองรับ (รองรับรูปภาพ, PDF, Word, Excel, CSV, TXT)`, 'warning');
          continue;
        }
        if (file.size <= 0) {
          toast(`ไฟล์ ${file.name} ว่างเปล่า`, 'warning');
          continue;
        }
        if (file.size > MAX_BYTES) {
          toast(`ไฟล์ ${file.name} มีขนาดเกิน 10 MB`, 'warning');
          continue;
        }
        if (selectedFiles.some(x => x.name === file.name && x.size === file.size)) continue;
        selectedFiles.push(file);
      }
      renderFiles();
    };
  }
}
window.openExpenseClaimModal = openExpenseClaimModal;

async function openExpenseApprovalDetail(reqId, onUpdated) {
  if (!reqId) return;
  let data;
  try {
    data = await apiFetch(`/api/org/approvals/${Number(reqId)}`);
    if (!data || data.ok === false || !data.request) {
      toast((data && (data.error || data.message)) || 'ไม่สามารถเปิดรายละเอียดคำขอเบิกเงินได้', 'error');
      return;
    }
  } catch (e) {
    toast(e.message || 'ไม่สามารถเปิดรายละเอียดคำขอเบิกเงินได้', 'error');
    return;
  }

  const r = data.request;
  const stMap = { pending: ['warn', 'รออนุมัติ'], approved: ['ok', 'อนุมัติแล้ว · รอโอน'], paid: ['ok', 'โอนเงินแล้ว'], rejected: ['bad', 'ไม่อนุมัติ'] };
  const [tagCls, tagLbl] = stMap[r.status] || ['', r.status || ''];
  const payoutAtts = Array.isArray(r.payout_attachments) ? r.payout_attachments : [];
  const payoutImgs = payoutAtts.filter(a => a.is_image);
  const payoutDocs = payoutAtts.filter(a => !a.is_image);
  const payerLabel = r.paid_by_name || r.paid_by || '';
  const payoutMethodMap = { transfer: 'โอนบัญชีธนาคาร', promptpay: 'พร้อมเพย์', cash: 'เงินสด' };
  const amtFmt = `฿${Number(r.amount || 0).toLocaleString('th-TH', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const fmtDt = ts => {
    if (!ts) return '';
    try {
      const d = typeof serverDate === 'function' ? serverDate(ts) : new Date(ts);
      return isNaN(d) ? ts : d.toLocaleString('th-TH', { day: 'numeric', month: 'short', year: '2-digit', hour: '2-digit', minute: '2-digit' });
    } catch { return ts; }
  };
  const atts = Array.isArray(r.attachments) ? r.attachments : [];
  const imgAtts = atts.filter(a => a.is_image);
  const docAtts = atts.filter(a => !a.is_image);

  const imgGridHtml = imgAtts.length ? `
    <div class="exp-att-grid">
      ${imgAtts.map((a, i) => `
        <div class="exp-att-card">
          <button type="button" class="exp-att-preview" data-preview-img="${i}" title="แตะเพื่อขยายดูรูปเต็ม">
            <img src="${escHtml(a.url)}" alt="${escHtml(a.name)}" loading="lazy">
          </button>
          <div class="exp-att-cap">
            <div>
              <b title="${escHtml(a.name)}">${escHtml(a.name)}</b>
              <small>${escHtml(_fmtApprovalFileSize(a.size))}</small>
            </div>
            <a class="ui-icon" href="${escHtml(a.url)}?download=1" download="${escHtml(a.name)}" title="ดาวน์โหลด"><i data-lucide="download"></i></a>
          </div>
        </div>`).join('')}
    </div>` : '';

  const docListHtml = docAtts.length ? `
    <div class="exp-file-list">
      ${docAtts.map(a => `
        <div class="exp-file-item">
          <span class="exp-file-ic"><i data-lucide="file-text"></i></span>
          <div class="exp-file-meta">
            <b title="${escHtml(a.name)}">${escHtml(a.name)}</b>
            <small>${escHtml(_fmtApprovalFileSize(a.size))}</small>
          </div>
          <div class="exp-file-acts">
            ${a.is_pdf ? `<a class="ui-btn" href="${escHtml(a.url)}" target="_blank" rel="noopener"><i data-lucide="external-link"></i>เปิดดู</a>` : ''}
            <a class="ui-btn" href="${escHtml(a.url)}?download=1" download="${escHtml(a.name)}"><i data-lucide="download"></i>โหลด</a>
          </div>
        </div>`).join('')}
    </div>` : '';

  const requesterLabel = r.requester_name && r.requester_name !== r.requester
    ? `${r.requester_name} (${r.requester})`
    : (r.requester_name || r.requester || '-');
  const approverLabel = r.approver_name || r.approver || '';
  const isOwnPending = r.status === 'pending' && !r.can_decide && state.user && String(r.requester || '').toLowerCase() === String(state.user).toLowerCase();

  const modal = document.createElement('div');
  modal.className = 'ui ui-modal wide';
  modal.innerHTML = `
    <div role="dialog" aria-modal="true" aria-label="รายละเอียดคำขอเบิกเงิน" class="exp-detail-dialog">
      <header>
        <div class="exp-detail-title">
          <h2>คำขอเบิกเงิน</h2>
          <span class="ui-tag ${tagCls}">${escHtml(tagLbl)}</span>
        </div>
        <button type="button" class="ui-icon" data-close aria-label="ปิด"><i data-lucide="x"></i></button>
      </header>
      <div class="body exp-detail-body">
        <div class="exp-detail-hero">
          <div class="exp-detail-main">
            <h3>${escHtml(r.title || 'คำขอเบิกเงิน')}</h3>
            <p class="exp-detail-meta">
              <span>ผู้ขอเบิก: <b>${escHtml(requesterLabel)}</b></span>
              ${r.created_at ? `<span>ยื่นเมื่อ ${escHtml(fmtDt(r.created_at))}</span>` : ''}
            </p>
          </div>
          <div class="exp-detail-amt">
            <small>ยอดขอเบิก</small>
            <strong>${escHtml(amtFmt)}</strong>
          </div>
        </div>

        ${r.detail ? `
          <div class="exp-detail-sec">
            <small class="exp-sec-lbl">รายละเอียด / เลขที่ใบเสร็จ</small>
            <div class="exp-detail-note-box">${escHtml(r.detail)}</div>
          </div>` : ''}

        <div class="exp-detail-sec">
          <small class="exp-sec-lbl"><i data-lucide="paperclip"></i>หลักฐานแนบ (${atts.length} ไฟล์)</small>
          ${atts.length
            ? `${imgGridHtml}${docListHtml}`
            : '<p class="ui-empty" style="margin:0;padding:14px">ไม่มีไฟล์หลักฐานแนบมากับคำขอนี้</p>'}
        </div>

        ${(approverLabel || r.note || r.sheet_logged) ? `
          <div class="exp-detail-note-box exp-decision-info">
            ${approverLabel ? `<div>พิจารณาโดย: <b>${escHtml(approverLabel)}</b>${r.decided_at ? ` · ${escHtml(fmtDt(r.decided_at))}` : ''}</div>` : ''}
            ${r.note ? `<div>หมายเหตุ: ${escHtml(r.note)}</div>` : ''}
            ${r.sheet_logged ? `<div class="exp-muted">บันทึกลง Google Sheets แล้ว</div>` : ''}
          </div>` : ''}

        ${r.status === 'paid' ? `
          <div class="exp-detail-sec">
            <small class="exp-sec-lbl"><i data-lucide="banknote"></i>หลักฐานการโอนเงินคืน</small>
            <div class="exp-detail-note-box exp-decision-info">
              <div>โอนคืนโดย: <b>${escHtml(payerLabel || '-')}</b>${r.paid_at ? ` · ${escHtml(fmtDt(r.paid_at))}` : ''}</div>
              ${r.payout_method ? `<div>ช่องทาง: ${escHtml(payoutMethodMap[r.payout_method] || r.payout_method)}</div>` : ''}
              ${r.payout_note ? `<div>หมายเหตุการโอน: ${escHtml(r.payout_note)}</div>` : ''}
              ${r.expense_logged ? `<div class="exp-muted">บันทึกเข้าบัญชีรายจ่ายองค์กรอัตโนมัติแล้ว</div>` : ''}
            </div>
            ${payoutImgs.length ? `
              <div class="exp-att-grid" style="margin-top:8px">
                ${payoutImgs.map((a, i) => `
                  <div class="exp-att-card">
                    <button type="button" class="exp-att-preview" data-payout-img="${i}" title="แตะเพื่อขยายดูสลิปโอน">
                      <img src="${escHtml(a.url)}" alt="${escHtml(a.name)}" loading="lazy">
                    </button>
                    <div class="exp-att-cap">
                      <div><b>${escHtml(a.name)}</b><small>${escHtml(_fmtApprovalFileSize(a.size))}</small></div>
                      <a class="ui-icon" href="${escHtml(a.url)}?download=1" download="${escHtml(a.name)}" title="ดาวน์โหลด"><i data-lucide="download"></i></a>
                    </div>
                  </div>`).join('')}
              </div>` : ''}
            ${payoutDocs.length ? `
              <div class="exp-file-list" style="margin-top:8px">
                ${payoutDocs.map(a => `
                  <div class="exp-file-item">
                    <span class="exp-file-ic"><i data-lucide="file-text"></i></span>
                    <div class="exp-file-meta"><b>${escHtml(a.name)}</b><small>${escHtml(_fmtApprovalFileSize(a.size))}</small></div>
                    <div class="exp-file-acts"><a class="ui-btn" href="${escHtml(a.url)}?download=1" download="${escHtml(a.name)}">โหลด</a></div>
                  </div>`).join('')}
              </div>` : ''}
          </div>` : ''}

        ${r.can_decide ? `
          <div class="exp-detail-sec">
            <label class="exp-sec-lbl" for="expDetailDecideNote">หมายเหตุประกอบการพิจารณา (ไม่บังคับ)</label>
            <input type="text" id="expDetailDecideNote" class="ui-input" maxlength="300" placeholder="เช่น ตรวจสอบใบเสร็จถูกต้องแล้ว / ขอใบกำกับภาษีเพิ่ม">
          </div>` : ''}
      </div>
      <footer class="exp-detail-foot">
        ${isOwnPending ? '<span class="exp-muted">คำขอของคุณ · รอผู้มีสิทธิ์ท่านอื่นพิจารณา</span>' : ''}
        ${r.can_decide
          ? `<button type="button" class="ui-btn danger" data-decide="reject">ไม่อนุมัติ</button><button type="button" class="ui-btn main" data-decide="approve">อนุมัติ</button>`
          : r.can_mark_paid
            ? `<button type="button" class="ui-btn" data-close>ปิด</button><button type="button" class="ui-btn main" data-mark-paid><i data-lucide="banknote"></i>ยืนยันโอนเงินคืน + แนบสลิป</button>`
            : `<button type="button" class="ui-btn" data-close>ปิด</button>`}
      </footer>
    </div>`;

  const close = () => { document.removeEventListener('keydown', onKey); modal.remove(); };
  const onKey = (e) => { if (e.key === 'Escape') close(); };
  modal.addEventListener('click', (e) => { if (e.target === modal) close(); });
  modal.querySelectorAll('[data-close]').forEach(b => { b.onclick = close; });
  modal.querySelectorAll('[data-preview-img]').forEach(btn => {
    btn.onclick = () => {
      const att = imgAtts[Number(btn.dataset.previewImg)];
      if (att) _openApprovalImageLightbox(att.url, att.name);
    };
  });
  modal.querySelectorAll('[data-payout-img]').forEach(btn => {
    btn.onclick = () => {
      const att = payoutImgs[Number(btn.dataset.payoutImg)];
      if (att) _openApprovalImageLightbox(att.url, att.name);
    };
  });
  const markPaidBtn = modal.querySelector('[data-mark-paid]');
  if (markPaidBtn) {
    markPaidBtn.onclick = () => {
      close();
      openExpensePayoutModal(Number(r.id), onUpdated);
    };
  }
  modal.querySelectorAll('[data-decide]').forEach(btn => {
    btn.onclick = async () => {
      const decision = btn.dataset.decide;
      const note = (modal.querySelector('#expDetailDecideNote')?.value || '').trim();
      modal.querySelectorAll('[data-decide]').forEach(b => { b.disabled = true; });
      try {
        await apiSend(`/api/org/approvals/${Number(r.id)}/decide`, 'POST', { decision, note });
        toast(decision === 'approve' ? 'อนุมัติคำขอเบิกเงินแล้ว' : 'บันทึกไม่อนุมัติคำขอแล้ว', 'success');
        close();
        loadHomePendingApprovals();
        loadHomeMyRequests();
        if (typeof onUpdated === 'function') onUpdated();
      } catch (e) {
        toast(e.message || 'บันทึกไม่สำเร็จ', 'error');
        modal.querySelectorAll('[data-decide]').forEach(b => { b.disabled = false; });
      }
    };
  });
  document.addEventListener('keydown', onKey);
  document.body.appendChild(modal);
  if (typeof initIcons === 'function') initIcons();
}
window.openExpenseApprovalDetail = openExpenseApprovalDetail;

function openExpensePayoutModal(reqId, onUpdated) {
  if (!reqId || typeof openFormModal !== 'function') return;
  openFormModal('ยืนยันโอนเงินคืน + แนบสลิป', `
    <label>ช่องทางการโอน
      <select class="ui-input" name="payout_method">
        <option value="transfer">โอนบัญชีธนาคาร</option>
        <option value="promptpay">พร้อมเพย์ (PromptPay)</option>
        <option value="cash">เงินสด</option>
      </select>
    </label>
    <label>แนบสลิปโอนเงินคืน (สูงสุด 3 ไฟล์ — รองรับรูปภาพจากแอปธนาคาร & PDF)
      <input class="ui-input" type="file" name="files" multiple accept="image/*,.pdf,.heic,.heif,.jfif">
    </label>
    <label>หมายเหตุ (ไม่บังคับ)
      <input class="ui-input" name="payout_note" maxlength="300" placeholder="เช่น โอนเข้าบัญชี กสิกรไทย เรียบร้อยแล้ว">
    </label>
    <label class="ui-row" style="cursor:pointer;margin-top:6px">
      <input type="checkbox" name="log_to_expenses" value="1" checked>
      <span class="grow"><b>บันทึกลงบัญชีรายจ่ายองค์กรอัตโนมัติ</b><small>ลงรายการในระบบเอกสารรายจ่ายครั้งเดียว (กันบันทึกซ้ำ)</small></span>
    </label>
  `, async (formEl) => {
    const raw = Object.fromEntries(new FormData(formEl));
    const fd = new FormData();
    fd.append('payout_method', raw.payout_method || 'transfer');
    fd.append('payout_note', raw.payout_note || '');
    const logCb = formEl.querySelector('input[name="log_to_expenses"]');
    fd.append('log_to_expenses', (logCb ? logCb.checked : true) ? 'true' : 'false');
    const fileInput = formEl.querySelector('input[type="file"][name="files"]');
    if (fileInput && fileInput.files) {
      [...fileInput.files].slice(0, 3).forEach(f => fd.append('files', f));
    }
    const headers = {};
    if (typeof window._csrfToken === 'string' && window._csrfToken) headers['X-CSRF-Token'] = window._csrfToken;
    else if (typeof getCsrfToken === 'function') {
      const tk = await getCsrfToken();
      if (tk) headers['X-CSRF-Token'] = tk;
    }
    const r = await fetch(`/api/org/approvals/${Number(reqId)}/mark-paid`, { method: 'POST', headers, body: fd });
    const d = await r.json();
    if (!r.ok || !d.ok) throw new Error(d.error || 'บันทึกการโอนไม่สำเร็จ');
    toast('บันทึกโอนเงินคืนและแจ้งพนักงานเรียบร้อยแล้ว', 'success');
    loadHomePendingApprovals();
    loadHomeMyRequests();
    if (typeof onUpdated === 'function') onUpdated();
  }, { ok: 'ยืนยันโอนเงินคืน' });
}
window.openExpensePayoutModal = openExpensePayoutModal;

async function loadHomeMyKanbanTasks() {
  if (_isModuleDisabled('kanban')) {
    state.homeKanbanTasks = [];
    renderHomeTaskList();
    return;
  }
  try {
    const d = await apiFetch('/api/home/my-tasks');
    state.homeKanbanTasks = (d && d.ok && Array.isArray(d.kanban_cards)) ? d.kanban_cards : [];
    renderHomeTaskList();
  } catch {
    state.homeKanbanTasks = [];
  }
}

function renderHomeTaskList() {
  const box = $('dashTaskList');
  if (!box) return;
  const today = localDateStr();
  const tasks = (state.calendar.schedules || []).filter(s => s.category === 'Task' && s.date >= today);
  const openCal = tasks.filter(s => s.status !== 'done');
  const openKanban = _isModuleDisabled('kanban') ? [] : (state.homeKanbanTasks || []);
  const calHtml = openCal.map(t => `
    <div class="ui-row wrap">
      <label class="ui-check grow"><input type="checkbox" onchange="toggleScheduleStatus(${Number(t.id)})"><span class="grow">${escHtml(t.title)}</span></label>
      <span class="ui-tag ${t.date < today ? 'bad' : t.date === today ? 'now' : ''}">${t.date < today ? 'เลยกำหนด' : t.date === today ? 'วันนี้' : new Date(t.date + 'T00:00').toLocaleDateString('th-TH', { day: 'numeric', month: 'short' })}</span>
    </div>`);
  const kbHtml = openKanban.map(k => {
    const dueTag = k.due_date
      ? `<span class="ui-tag ${k.due_date < today ? 'bad' : k.due_date === today ? 'now' : ''}">${k.due_date < today ? 'เลยกำหนด' : k.due_date === today ? 'วันนี้' : new Date(k.due_date + 'T00:00').toLocaleDateString('th-TH', { day: 'numeric', month: 'short' })}</span>`
      : '';
    return `
      <button type="button" class="ui-row wrap" onclick="showView('kanban')">
        <span class="kp-ic g-work"><i data-lucide="kanban"></i></span>
        <span class="grow"><b>${escHtml(k.title)}</b><small>Kanban · ${escHtml(k.column_name)}</small></span>
        ${dueTag}
      </button>`;
  });
  box.innerHTML = [...calHtml, ...kbHtml].join('') || `<p class="ui-empty"><i data-lucide="list-checks"></i>ไม่มีงานค้าง<button type="button" class="ui-link" onclick="openAddModal(localDateStr()); $('scheduleCategory').value = 'Task'">เพิ่มงาน</button></p>`;
  initIcons();
}

async function applyRealtimePermissionSync(showNotice = false) {
  try {
    if (typeof window.invalidateMySettingsCache === 'function') window.invalidateMySettingsCache();
    await loadStatus();
    // Refresh currently open sensitive widgets/views immediately
    if (state.currentView === 'home') {
      loadHomePendingApprovals();
      loadHomeMyRequests();
      loadHomeMyKanbanTasks();
    } else if (state.currentView === 'settings' && typeof loadMySettings === 'function') {
      loadMySettings(true);
    } else if (state.currentView === 'attendance' && typeof loadAttendanceOrgSummary === 'function') {
      loadAttendanceOrgSummary();
    } else if (state.currentView === 'leave') {
      if (typeof canSeeTeamLeaveCalendar === 'function' && canSeeTeamLeaveCalendar()) {
        const calCard = $('leaveCalendarCard');
        if (calCard && !calCard.classList.contains('hidden')) loadTeamLeaveCalendar();
      }
    }
    if (!_isCurrentViewStillAllowed()) {
      showView('home');
      toast('สิทธิ์การเข้าถึงหน้านี้ถูกปรับเปลี่ยน ระบบพากลับหน้าหลักแล้วค่ะ', 'warning');
    } else if (showNotice) {
      toast('สิทธิ์การใช้งานของคุณถูกอัปเดตแล้วค่ะ', 'info');
    }
  } catch (e) {
    console.warn('applyRealtimePermissionSync failed:', e);
  }
}

// Fallback sync when user switches back to this browser tab (covers brief disconnects)
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && state.user && (Date.now() - (window._lastStatusSyncAt || 0) > 15000)) {
    applyRealtimePermissionSync(false);
  }
});

// ─── Task To-Do List Logic ────────────────────────────
let _todoFilter = 'all';

function setTodoFilter(f) {
  _todoFilter = f;
  document.querySelectorAll('#todoTabs button').forEach(btn => btn.classList.toggle('active', btn.dataset.filter === f));
  renderTodoList();
}

function renderTodoList() {
  const el = $('todoList');
  if (!el) return;
  const today = localDateStr();
  const all = (state.calendar.schedules || []).filter(s => s.category === 'Task' && s.date >= today);
  const search = $('todoSearch');
  search.parentElement.classList.toggle('hidden', all.length < 8);
  $('todoTabs')?.classList.toggle('hidden', !all.length);   // ยังไม่มีงานเลย ไม่ต้องมีแท็บกรอง
  const q = search.value.trim().toLowerCase();

  const tasks = all.filter(t => (_todoFilter === 'all' || (t.status === 'done') === (_todoFilter === 'done')) && t.title.toLowerCase().includes(q));
  el.innerHTML = tasks.map(t => `
    <div class="ui-row">
      <label class="ui-check grow"><input type="checkbox" ${t.status === 'done' ? 'checked' : ''} onchange="toggleScheduleStatus(${t.id})"><span class="grow ${t.status === 'done' ? 'done' : ''}">${escHtml(t.title)}</span></label>
      <button type="button" class="ui-icon" onclick="editSchedule(${t.id})" title="แก้ไข" aria-label="แก้ไข ${escHtml(t.title)}"><i data-lucide="pencil"></i></button>
      <button type="button" class="ui-icon" onclick="deleteSchedule(${t.id})" title="ลบ" aria-label="ลบ ${escHtml(t.title)}"><i data-lucide="trash-2"></i></button>
    </div>`).join('') || `<p class="ui-empty">${_todoFilter === 'done' ? 'ยังไม่มีงานที่เสร็จ' : 'ไม่มีงานค้าง'}</p>`;
  initIcons();
}

async function addTodoTask() {
  const title = $('todoInput').value.trim();
  if (!title) return;
  try {
    await apiFetch('/api/schedules', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title, date: localDateStr(), category: 'Task', status: 'todo', desc: '', time: '',
        is_public: false, target_departments: '', target_users: ''
      })
    });
    $('todoInput').value = '';
    await loadSchedules();
  } catch (e) {
    toast('เพิ่มงานไม่สำเร็จ ลองใหม่อีกครั้ง', 'error');
  }
}

// ─── Calendar Logic ──────────────────────────────
// ─── Local Date Helper (Prevents UTC 00:00–07:00 date lag in Thailand) ─────
function localDateStr(d = new Date()) {
  const dt = (d instanceof Date) ? d : new Date(d);
  if (isNaN(dt.getTime())) return '';
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, '0');
  const day = String(dt.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

// ─── Schedule & Day Detail Modal Helpers (Centering Guarantee) ──────────────
function openScheduleModal() {
  scheduleModal?.classList.remove('hidden');
}

function closeScheduleModalAction() {
  scheduleModal?.classList.add('hidden');
}

let currentDayDetailDateStr = null;

function closeDayDetailModalAction() {
  $('dayDetailModal')?.classList.add('hidden');
  currentDayDetailDateStr = null;
}

function openDayDetailModal(dateStr, highlightId = null) {
  if (!dateStr) return;
  currentDayDetailDateStr = dateStr;
  $('dayDetailModalTitle').textContent = new Date(dateStr + 'T00:00').toLocaleDateString('th-TH', { weekday: 'long', day: 'numeric', month: 'long' });
  const holiday = THAI_HOLIDAYS[dateStr];
  $('dayDetailHolidayBadge').textContent = holiday || '';
  $('dayDetailHolidayBadge').classList.toggle('hidden', !holiday);
  $('dayDetailAddBtn').onclick = () => { closeDayDetailModalAction(); openAddModal(dateStr); };
  $('closeDayDetailModal').onclick = closeDayDetailModalAction;
  renderDayDetailContent(dateStr, highlightId);
  $('dayDetailModal').classList.remove('hidden');
}

function renderDayDetailContent(dateStr, highlightId = null) {
  const today = localDateStr();
  const items = (state.calendar.schedules || []).filter(s => s.date === dateStr).sort((a, b) => (a.time || '').localeCompare(b.time || ''));
  $('dayDetailList').innerHTML = items.map(s => {
    const id = Number(s.id);
    const done = s.status === 'done';
    const info = [s.time && `${s.time} น.`, getCategoryLabel('calendar', s.category), s.display_name || s.owner, s.is_public && 'ทุกคนเห็น'].filter(Boolean).map(escHtml).join(' · ');
    return `
    <div class="ui-row" id="dayScheduleItem-${id}">
      <span class="grow">
        <b class="${done ? 'done' : ''}">${escHtml(s.title)}</b>
        ${s.desc ? `<span style="white-space:pre-wrap">${escHtml(s.desc)}</span>` : ''}
        <small>${info}${!done && s.date < today ? ' · <span class="bad">เลยกำหนด</span>' : ''}</small>
      </span>
      <button type="button" class="ui-icon ${done ? 'on' : ''}" onclick="toggleScheduleStatus(${id})" title="${done ? 'ยังไม่เสร็จ' : 'เสร็จแล้ว'}" aria-label="${done ? 'ทำเป็นยังไม่เสร็จ' : 'ทำเป็นเสร็จแล้ว'}"><i data-lucide="check"></i></button>
      ${s.owner === state.username || state.isAdmin || state.isOrgAdmin ? `
      <button type="button" class="ui-icon" onclick="closeDayDetailModalAction(); editSchedule(${id})" title="แก้ไข" aria-label="แก้ไข"><i data-lucide="pencil"></i></button>
      <button type="button" class="ui-icon" onclick="deleteSchedule(${id})" title="ลบ" aria-label="ลบ"><i data-lucide="trash-2"></i></button>` : ''}
    </div>`;
  }).join('') || '<p class="ui-empty">ยังไม่มีกิจกรรม</p>';
  initIcons();
  if (highlightId) document.getElementById(`dayScheduleItem-${Number(highlightId)}`)?.scrollIntoView({ block: 'nearest' });
}

async function loadSchedules() {
  try {
    if (!Array.isArray(_contentCategoriesCache.calendar) || _contentCategoriesCache.orgId !== state.orgId) {
      await loadContentCategories('calendar');
    }
    const data = await apiFetch('/api/schedules');
    state.calendar.schedules = data.schedules || [];
    renderCalendar();
    renderUpcoming();
    renderTodoList();
    renderHomeWeek();
    if (currentDayDetailDateStr) renderDayDetailContent(currentDayDetailDateStr);
  } catch (e) {
    console.error('Failed to load schedules:', e);
  }
}

// ตารางหนึ่งเดือน ใช้ร่วมกันทั้งปฏิทินกิจกรรมและปฏิทินวันลา (month เริ่มที่ 0)
function monthGridHtml(year, month, dayHtml) {
  const today = localDateStr();
  const heads = ['อา.', 'จ.', 'อ.', 'พ.', 'พฤ.', 'ศ.', 'ส.'].map(d => `<small>${d}</small>`).join('');
  const blanks = '<span class="day"></span>'.repeat(new Date(year, month, 1).getDay());
  const days = Array.from({ length: new Date(year, month + 1, 0).getDate() }, (_, i) => {
    const date = localDateStr(new Date(year, month, i + 1));
    const we = new Date(year, month, i + 1).getDay() % 6 ? '' : 'we';
    return `<button type="button" class="day ${date === today ? 'today' : date < today ? 'past' : ''} ${we}" data-date="${date}"><span class="num">${i + 1}</span>${dayHtml(date)}</button>`;
  }).join('');
  const used = new Date(year, month, 1).getDay() + new Date(year, month + 1, 0).getDate();
  return heads + blanks + days + '<span class="day"></span>'.repeat((7 - used % 7) % 7);
}

function renderCalendar() {
  const date = state.calendar.viewDate;
  const q = (state.calendar.searchQuery || '').toLowerCase();
  const cat = state.calendar.categoryFilter || 'all';
  const shown = (state.calendar.schedules || []).filter(s => (cat === 'all' || s.category === cat) && `${s.title || ''} ${s.desc || ''}`.toLowerCase().includes(q));

  calendarMonth.textContent = new Intl.DateTimeFormat('th-TH', { month: 'long', year: 'numeric' }).format(date);
  // ปุ่ม "วันนี้" โผล่เฉพาะตอนดูเดือนอื่นอยู่
  const now = new Date();
  if ($('calTodayBtn')) $('calTodayBtn').hidden = date.getFullYear() === now.getFullYear() && date.getMonth() === now.getMonth();
  calendarGrid.innerHTML = monthGridHtml(date.getFullYear(), date.getMonth(), day => {
    const holiday = THAI_HOLIDAYS[day];
    const items = shown.filter(s => s.date === day);
    return (holiday ? `<span class="ev Holiday">${escHtml(holiday)}</span>` : '')
      + items.slice(0, 2).map(s => `<span class="ev ${escHtml(s.category)} ${s.status === 'done' ? 'done' : ''}"${_customCatChipStyle('calendar', s.category)} data-id="${Number(s.id)}" title="${escHtml(s.title)}">${escHtml(s.title)}</span>`).join('')
      + (items.length > 2 ? `<small>อีก ${items.length - 2}</small>` : '');
  });
  calendarGrid.onclick = openClickedDay;
}

function openClickedDay(e) {
  const day = e.target.closest('button.day');
  if (!day) return;
  if (day.querySelector('.ev')) openDayDetailModal(day.dataset.date, e.target.dataset.id);
  else openAddModal(day.dataset.date);
}

// หน้าหลัก: 7 วันนับจากวันนี้ และงานที่ยังไม่เสร็จ
// นัดแต่ละประเภทใช้สีหมวดเมนู (แฟ้มสี): ประชุมฟ้า งานเขียว กิจกรรมม่วง
const EV_GROUP = { Meeting: 'g-main', Task: 'g-work', Event: 'g-know' };
function renderHomeWeek() {
  const all = state.calendar.schedules || [];
  const today = localDateStr();
  $('dashWeek').innerHTML = Array.from({ length: 7 }, (_, i) => {
    const d = new Date();
    d.setDate(d.getDate() + i);
    const date = localDateStr(d);
    const holiday = THAI_HOLIDAYS[date];
    const items = all.filter(s => s.date === date).sort((a, b) => (a.time || '').localeCompare(b.time || ''));
    return `<button type="button" class="day ${i ? '' : 'today'} ${d.getDay() % 6 ? '' : 'we'}" data-date="${date}">
      <span class="when">${i ? d.toLocaleDateString('th-TH', { weekday: 'short' }) : 'วันนี้'}<b>${d.getDate()}</b></span>
      <span class="evs">${holiday ? `<span class="ev Holiday">${escHtml(holiday)}</span>` : ''}${items.slice(0, holiday ? 2 : 3).map(s => `
      <span class="ev ${escHtml(s.category)} ${EV_GROUP[s.category] || ''} ${s.status === 'done' ? 'done' : ''}"${_customCatChipStyle('calendar', s.category)} data-id="${Number(s.id)}" title="${escHtml(s.title)}">${s.time ? `${escHtml(s.time)} ` : ''}${escHtml(s.title)}</span>`).join('')}
      ${items.length > (holiday ? 2 : 3) ? `<small>อีก ${items.length - (holiday ? 2 : 3)} รายการ</small>` : ''}</span></button>`;
  }).join('');
  $('dashWeek').onclick = openClickedDay;

  // ตัวเลขงานเสร็จด้านบนนับจากรายการเดียวกับการ์ดงาน จึงไม่ขัดกัน
  const tasks = all.filter(s => s.category === 'Task');
  const tasksDone = tasks.filter(s => s.status === 'done').length;
  $('dashStatCompletion').textContent = tasks.length ? tasksDone : '-';
  $('dashStatCompletionOf').textContent = tasks.length ? `จาก ${tasks.length} งาน` : 'ยังไม่มีงาน';
  renderHomeTaskList();
}

// เร็วๆ นี้: นัดและกิจกรรมที่ยังไม่ถึง รวมวันหยุดใน 45 วันข้างหน้า แต่ละแถวมีป้ายวันที่
function renderUpcoming() {
  const today = localDateStr();
  const until = new Date(); until.setDate(until.getDate() + 45);
  const holidays = Object.entries(THAI_HOLIDAYS || {})
    .filter(([date]) => date >= today && date <= localDateStr(until))
    .map(([date, title]) => ({ date, title, category: 'Holiday', time: '' }));
  upcomingSchedules.innerHTML = [...(state.calendar.schedules || []).filter(s => s.date >= today && s.category !== 'Task'), ...holidays]
    .sort((a, b) => `${a.date}${a.time || ''}`.localeCompare(`${b.date}${b.time || ''}`))
    .slice(0, 8)
    .map(s => {
      const d = new Date(s.date + 'T00:00');
      const when = s.date === today ? 'วันนี้' : d.toLocaleDateString('th-TH', { weekday: 'long' });
      return `
    <button type="button" class="ui-row cal-up" onclick="openDayDetailModal('${_jsq(s.date)}'${s.id ? `, ${Number(s.id)}` : ''})">
      <span class="d-tile ${s.category === 'Holiday' ? 'hol' : ''}"><b>${d.getDate()}</b><small>${d.toLocaleDateString('th-TH', { month: 'short' })}</small></span>
      <span class="grow"><b class="clip">${escHtml(s.title)}</b><small>${when}${s.time ? ` · ${escHtml(s.time)} น.` : s.category === 'Holiday' ? ' · วันหยุด' : ''}</small></span>
    </button>`;
    }).join('') || '<p class="ui-empty">ยังไม่มีกิจกรรม</p>';
}

function goCalendarToday() {
  state.calendar.viewDate = new Date();
  renderCalendar();
}
window.goCalendarToday = goCalendarToday;

async function deleteSchedule(id) {
  if (!await askFirst('ลบนัดหมายนี้ใช่ไหม')) return;
  try {
    const res = await apiFetch(`/api/schedules/${id}`, { method: 'DELETE' });
    if (res.ok) {
      toast('ลบนัดหมายเรียบร้อยแล้ว', 'info');
      await loadSchedules();
      if (currentDayDetailDateStr) renderDayDetailContent(currentDayDetailDateStr);
    }
  } catch (e) {
    toast('ล้มเหลว: ' + e.message, 'error');
  }
}

async function toggleScheduleStatus(id) {
  try {
    const res = await apiFetch(`/api/schedules/${id}/toggle`, { method: 'POST' });
    if (res.ok) {
      toast('อัปเดตสถานะแล้ว', 'success');
      await loadSchedules();
      if (currentDayDetailDateStr) renderDayDetailContent(currentDayDetailDateStr);
    }
  } catch (e) {
    toast('ล้มเหลว: ' + e.message, 'error');
  }
}

async function clearPastSchedules() {
  if (!await askFirst('ลบนัดหมายที่ผ่านมาแล้วทั้งหมดใช่ไหม')) return;
  try {
    const res = await apiFetch('/api/schedules/clear-past', { method: 'DELETE' });
    if (res.ok) {
      toast('ลบกิจกรรมที่ผ่านมาเรียบร้อยแล้ว', 'info');
      await loadSchedules();
      if (currentDayDetailDateStr) renderDayDetailContent(currentDayDetailDateStr);
    }
  } catch (e) {
    toast('ล้มเหลว: ' + e.message, 'error');
  }
}

function openAddModal(dateStr = null) {
  editingScheduleId = null;
  scheduleTitleInput.value = '';
  scheduleDescInput.value = '';
  scheduleDateInput.value = dateStr || scheduleDateInput.value || localDateStr();
  scheduleStatusInput.value = 'todo';
  $('scheduleModalTitle').textContent = 'เพิ่มกิจกรรม';
  saveScheduleBtn.textContent = 'เพิ่มกิจกรรม';
  setScheduleVisibility('me');
  openScheduleModal();
  scheduleTitleInput.focus();
}

function editSchedule(id) {
  const s = state.calendar.schedules.find(x => x.id === id);
  if (!s) return;
  editingScheduleId = id;
  scheduleTitleInput.value = s.title;
  scheduleDateInput.value = s.date;
  scheduleTimeInput.value = s.time || '09:00';
  scheduleDescInput.value = s.desc || '';
  scheduleCatInput.value = s.category || 'Event';
  scheduleStatusInput.value = s.status || 'todo';
  $('scheduleModalTitle').textContent = 'แก้ไขกิจกรรม';
  saveScheduleBtn.textContent = 'บันทึก';
  setScheduleVisibility(s.is_public ? 'all' : s.target_departments || s.target_users ? 'some' : 'me', s.target_departments, s.target_users);
  openScheduleModal();
  scheduleTitleInput.focus();
}

async function setScheduleVisibility(value, departments = '', users = '') {
  const box = $('scheduleVisibilitySection');
  $('scheduleVisibility').value = value;
  box.classList.toggle('hidden', value !== 'some');
  box.innerHTML = value === 'some' ? '<p class="ui-empty">กำลังโหลด</p>' : '';
  if (value !== 'some') return;
  // เก็บค่าที่เลือกไว้ตั้งแต่ก่อนโหลดรายชื่อ ถ้าโหลดไม่สำเร็จแล้วกดบันทึก สิทธิ์เดิมจะไม่หาย
  box.dataset.departments = departments || '';
  box.dataset.users = users || '';
  try {
    const [d, u] = await Promise.all([apiFetch('/api/departments'), apiFetch('/api/users/list')]);
    const list = (name, title, items, chosen) => {
      const on = new Set((chosen || '').split(',').map(x => x.trim()));
      return items.length ? `<h3>${title}</h3>` + items.map(([v, label]) => `<label class="ui-check"><input type="checkbox" name="${name}" value="${escHtml(v)}" ${on.has(v) ? 'checked' : ''}>${escHtml(label)}</label>`).join('') : '';
    };
    if ($('scheduleVisibility').value !== 'some') return;
    box.innerHTML = list('departments', 'แผนก', (d.departments || []).map(x => [x, x]), departments)
      + list('users', 'คน', (u.users || []).map(x => [x.username, x.display_name || x.username]), users);
    box.onchange = () => ['departments', 'users'].forEach(name => {
      box.dataset[name] = [...box.querySelectorAll(`[name=${name}]:checked`)].map(i => i.value).join(',');
    });
  } catch (e) {
    box.innerHTML = '<p class="ui-empty">โหลดรายชื่อไม่สำเร็จ ลองเลือกใหม่อีกครั้ง</p>';
  }
}

prevMonthBtn.onclick = () => {
  state.calendar.viewDate.setMonth(state.calendar.viewDate.getMonth() - 1);
  renderCalendar();
};

nextMonthBtn.onclick = () => {
  state.calendar.viewDate.setMonth(state.calendar.viewDate.getMonth() + 1);
  renderCalendar();
};

addScheduleBtn.onclick = () => openAddModal();

if (archivePastSchedulesBtn) {
  archivePastSchedulesBtn.onclick = async () => {
    const today = localDateStr();
    const pastCount = (state.calendar.schedules || []).filter(s => s.date < today).length;
    if (!await showConfirm(`เก็บนัดหมายที่ผ่านมาแล้ว ${pastCount} รายการเข้ากรุใช่ไหม`, '', { confirmText: 'เก็บเข้ากรุ' })) return;
    try {
      const res = await apiFetch('/api/schedules/archive-past', { method: 'POST' });
      if (res.ok) {
        toast('เก็บเข้ากรุเรียบร้อยแล้ว', 'success');
        await loadSchedules();
        if (currentDayDetailDateStr) renderDayDetailContent(currentDayDetailDateStr);
        if (state.currentView === 'home') await loadDashboard();
      }
    } catch (e) {
      toast('ผิดพลาด: ' + e.message, 'error');
    }
  };
}

closeScheduleModal.onclick = closeScheduleModalAction;

saveScheduleBtn.onclick = async () => {
  const title = scheduleTitleInput.value.trim();
  const date = scheduleDateInput.value;
  const time = scheduleTimeInput.value;
  const desc = scheduleDescInput.value.trim();
  const category = scheduleCatInput.value;
  const status = scheduleStatusInput ? scheduleStatusInput.value : 'todo';

  if (!title || !date) {
    toast('กรุณากรอกหัวข้อและวันที่', 'error');
    return;
  }

  saveScheduleBtn.disabled = true;
  const saveLabel = saveScheduleBtn.textContent;
  saveScheduleBtn.textContent = 'กำลังบันทึก';

  try {
    const method = editingScheduleId ? 'PUT' : 'POST';
    const url = editingScheduleId ? `/api/schedules/${editingScheduleId}` : '/api/schedules';
    const visibility = $('scheduleVisibility').value;
    const is_public = visibility === 'all' ? 1 : 0;
    const share = $('scheduleVisibilitySection').dataset;
    const target_departments = visibility === 'some' ? share.departments : '';
    const target_users = visibility === 'some' ? share.users : '';

    const res = await apiFetch(url, {
      method: method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, date, time, desc, category, is_public, status, target_departments, target_users })
    });

    if (res.ok) {
      toast(editingScheduleId ? 'แก้ไขนัดหมายสำเร็จ!' : 'เพิ่มนัดหมายสำเร็จ!', 'success');
      if (res.warning) toast(res.warning, 'warning');
      closeScheduleModalAction();
      scheduleTitleInput.value = '';
      scheduleDescInput.value = '';
      editingScheduleId = null;
      await loadSchedules();
      if (currentDayDetailDateStr) renderDayDetailContent(currentDayDetailDateStr);
    } else {
      throw new Error(res.error || 'บันทึกล้มเหลว');
    }
  } catch (e) {
    console.error('Save schedule failed:', e);
    toast('Error: ' + e.message, 'error');
  } finally {
    saveScheduleBtn.disabled = false;
    saveScheduleBtn.textContent = saveLabel;
  }
};

// --- Calendar Toolbar Listeners ---
if ($('calendarSearchInput')) {
  $('calendarSearchInput').oninput = (e) => {
    state.calendar.searchQuery = e.target.value;
    renderCalendar();
  };
}

if ($('calendarFilters')) {
  $('calendarFilters').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-cat]');
    if (!btn) return;
    $('calendarFilters').querySelectorAll('button').forEach(b => b.classList.toggle('active', b === btn));
    state.calendar.categoryFilter = btn.dataset.cat;
    renderCalendar();
  });
}

if ($('exportCalendarBtn')) {
  $('exportCalendarBtn').onclick = () => exportToICS();
}

function exportToICS() {
  const schedules = state.calendar.schedules;
  if (!schedules || schedules.length === 0) {
    toast('ไม่มีข้อมูลสำหรับส่งออก', 'info');
    return;
  }

  let icsLines = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//OrgChat//Calendar//TH',
    'CALSCALE:GREGORIAN',
    'METHOD:PUBLISH'
  ];

  schedules.forEach(s => {
    const cleanDate = (s.date || '').replace(/-/g, '');
    const cleanTime = (s.time || '09:00').replace(/:/g, '') + '00';
    const stamp = new Date().toISOString().replace(/[-:]/g, '').split('.')[0] + 'Z';

    icsLines.push('BEGIN:VEVENT');
    icsLines.push(`UID:sch-${s.id}-${stamp}`);
    icsLines.push(`DTSTAMP:${stamp}`);
    icsLines.push(`SUMMARY:${s.title}`);
    icsLines.push(`DESCRIPTION:${(s.description || '').replace(/\n/g, '\\n')}`);
    icsLines.push(`DTSTART:${cleanDate}T${cleanTime}`);
    icsLines.push(`DURATION:PT1H`);
    icsLines.push(`CATEGORIES:${s.category}`);
    icsLines.push('END:VEVENT');
  });

  icsLines.push('END:VCALENDAR');

  const blob = new Blob([icsLines.join('\r\n')], { type: 'text/calendar;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `calendar_export_${new Date().toISOString().split('T')[0]}.ics`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
  toast('ส่งออกไฟล์ .ics เรียบร้อยแล้ว', 'success');
}

// ─── Calendar & Detail Modal Global Listeners & Window Exports ─────
window.openDayDetailModal = openDayDetailModal;
window.closeDayDetailModalAction = closeDayDetailModalAction;
window.renderDayDetailContent = renderDayDetailContent;
window.localDateStr = localDateStr;
window.openScheduleModal = openScheduleModal;
window.closeScheduleModalAction = closeScheduleModalAction;
window.editSchedule = editSchedule;
window.deleteSchedule = deleteSchedule;
window.toggleScheduleStatus = toggleScheduleStatus;
window.openAddModal = openAddModal;

const UI_VERSION = '1.10.0-STABLE';

async function checkServerVersion() {
  try {
    const data = await apiFetch('/api/version');
    console.log('📡 Server version:', data.version);
    if (data.version !== UI_VERSION) {
      console.warn('⚠️ Server version mismatch! Expected:', UI_VERSION, 'Got:', data.version);
      toast('โปรดปิดระบบและรันไฟล์ update_and_restart.bat เพื่อรีเฟรชข้อมูล', 'warning');
    }
  } catch (e) {
    console.warn('⚠️ Could not check server version:', e);
  }
}

function _escapeOrgHtml(str) {
  return String(str || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function _orgRoleLabelTh(role) {
  const r = String(role || '').toLowerCase();
  if (r === 'owner') return 'เจ้าขององค์กร';
  if (r === 'admin') return 'ผู้ดูแล';
  return 'สมาชิก';
}

function renderOrgSwitcher(orgs, currentOrgId, currentOrgName) {
  const list = Array.isArray(orgs) ? orgs : [];
  const activeOrg = list.find(o => Number(o.id) === Number(currentOrgId)) || list[0] || null;
  const label = currentOrgName || (activeOrg ? activeOrg.name : 'OrgChat');
  const activeInitial = (label || 'O').trim().charAt(0).toUpperCase();

  const sbNameEl = document.getElementById('sidebarOrgName');
  if (sbNameEl) {
    sbNameEl.textContent = label;
    sbNameEl.title = label;
  }
  const sbBtnEl = document.getElementById('orgSwitcherBtn');
  if (sbBtnEl) sbBtnEl.title = label ? `${label} — สลับหรือสร้างองค์กร` : 'สลับหรือสร้างองค์กร';
  const mobNameEl = document.getElementById('mobileOrgName');
  if (mobNameEl) {
    mobNameEl.textContent = label;
    mobNameEl.title = label;
  }
  const mobMenuNameEl = document.getElementById('mobileMenuOrgName');
  if (mobMenuNameEl) mobMenuNameEl.textContent = label;
  const mobMenuAvEl = document.getElementById('mobileMenuOrgAvatar');
  if (mobMenuAvEl) mobMenuAvEl.textContent = activeInitial;
  const mobMenuMetaEl = document.getElementById('mobileMenuOrgMeta');
  if (mobMenuMetaEl) {
    const roleTh = activeOrg ? _orgRoleLabelTh(activeOrg.role) : '';
    const suffix = list.length > 1 ? `สลับองค์กร (${list.length})` : 'แตะเพื่อสลับองค์กร';
    mobMenuMetaEl.textContent = roleTh ? `${roleTh} · ${suffix}` : suffix;
  }
  const countEl = document.getElementById('orgSwitcherCount');
  if (countEl) countEl.textContent = list.length > 0 ? String(list.length) : '';

  const listEl = document.getElementById('orgSwitcherList');
  if (!listEl) return;
  if (!list.length) {
    listEl.innerHTML = '<div style="padding:10px 12px;font-size:13px;color:var(--muted)">ยังไม่มีองค์กร</div>';
    return;
  }

  listEl.innerHTML = list.map(o => {
    const isActive = Number(o.id) === Number(currentOrgId);
    const initial = (o.name || 'O').trim().charAt(0).toUpperCase();
    const roleLabel = _orgRoleLabelTh(o.role);
    return `
      <button type="button" class="sb-org-item ${isActive ? 'active' : ''}" onclick="selectOrganization(${Number(o.id)})">
        <span class="sb-org-avatar">${_escapeOrgHtml(initial)}</span>
        <span class="sb-org-meta">
          <b>${_escapeOrgHtml(o.name)}</b>
          <small>${roleLabel}</small>
        </span>
        ${isActive ? '<span class="sb-org-check-wrap"><i data-lucide="check" class="sb-org-check"></i></span>' : ''}
      </button>
    `;
  }).join('');
  if (typeof initIcons === 'function') initIcons();
}

function showOrgSelectionPanel(orgs, accountLabel) {
  const list = Array.isArray(orgs) ? orgs : [];
  const loginForm = document.getElementById('loginFormBody');
  const qrModal = document.getElementById('qrLoginModal');
  const panel = document.getElementById('orgSelectPanel');
  const listEl = document.getElementById('orgSelectList');
  const accEl = document.getElementById('orgSelectAccountLabel');
  if (!panel || !listEl) return;

  if (loginForm) loginForm.classList.add('hidden');
  if (qrModal) qrModal.classList.add('hidden');
  panel.classList.remove('hidden');
  if (loginOverlay) {
    loginOverlay.classList.remove('hidden');
    loginOverlay.classList.add('flex', 'items-center', 'justify-center');
  }
  if (accEl) {
    accEl.textContent = accountLabel
      ? `เข้าสู่ระบบด้วย ${accountLabel} — เลือกองค์กรที่ต้องการใช้งาน`
      : 'เลือกพื้นที่ทำงานที่ต้องการเข้าสู่ระบบ';
  }

  listEl.innerHTML = list.map(o => {
    const initial = (o.name || 'O').trim().charAt(0).toUpperCase();
    const roleLabel = o.role === 'admin' ? 'ผู้ดูแล (Admin)' : 'สมาชิก (Member)';
    return `
      <button type="button" class="lx-org-card" role="listitem" onclick="selectOrganization(${Number(o.id)})">
        <span class="lx-org-badge-ic">${_escapeOrgHtml(initial)}</span>
        <span class="lx-org-info">
          <b>${_escapeOrgHtml(o.name)}</b>
          <small>${roleLabel}</small>
        </span>
        <i data-lucide="chevron-right" class="lx-org-arrow"></i>
      </button>
    `;
  }).join('');
  if (typeof initIcons === 'function') initIcons();
}

async function _getFreshCsrfHeaders() {
  const headers = { 'Content-Type': 'application/json' };
  await fetchCsrfToken();
  if (window._csrfToken) headers['X-CSRF-Token'] = window._csrfToken;
  return headers;
}

async function selectOrganization(orgId) {
  if (!orgId) return;
  try {
    const menu = document.getElementById('orgSwitcherMenu');
    if (menu && typeof menu.hidePopover === 'function') {
      try { menu.hidePopover(); } catch (_) {}
    }
    const headers = await _getFreshCsrfHeaders();
    const res = await fetch(`/api/org/switch/${Number(orgId)}`, {
      method: 'POST',
      headers,
      credentials: 'same-origin',
    });
    const data = await res.json();
    if (!data.ok) {
      if (typeof toast === 'function') toast(data.message || data.error || 'ไม่สามารถสลับองค์กรได้', 'error');
      return;
    }
    if (typeof toast === 'function') toast(`กำลังเข้าสู่องค์กร ${data.org_name || ''}...`, 'success');
    if (typeof socket !== 'undefined' && socket && typeof socket.disconnect === 'function') {
      try { socket.disconnect(); } catch (_) {}
    }
    window.location.href = '/';
  } catch (e) {
    if (typeof toast === 'function') toast('เกิดข้อผิดพลาดในการสลับองค์กร', 'error');
  }
}

function openCreateOrgModal() {
  const modal = document.getElementById('createOrgModal');
  const input = document.getElementById('newOrgNameInput');
  const err = document.getElementById('createOrgError');
  if (!modal) return;
  if (err) { err.textContent = ''; err.classList.add('hidden'); }
  if (input) input.value = '';
  modal.classList.remove('hidden');
  setTimeout(() => input && input.focus(), 50);
  if (typeof initIcons === 'function') initIcons();
}

function closeCreateOrgModal() {
  const modal = document.getElementById('createOrgModal');
  if (modal) modal.classList.add('hidden');
}

async function submitCreateOrgModal() {
  const input = document.getElementById('newOrgNameInput');
  const err = document.getElementById('createOrgError');
  const btn = document.getElementById('submitCreateOrgBtn');
  const orgName = (input?.value || '').trim();
  if (!orgName) {
    if (err) { err.textContent = 'กรุณากรอกชื่อองค์กร'; err.classList.remove('hidden'); }
    return;
  }
  if (err) err.classList.add('hidden');
  if (btn) { btn.disabled = true; btn.textContent = 'กำลังสร้าง...'; }
  try {
    const res = await fetch('/api/org/create-for-user', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ org_name: orgName })
    });
    const data = await res.json();
    if (!data.ok) {
      if (err) { err.textContent = data.error || 'ไม่สามารถสร้างองค์กรได้'; err.classList.remove('hidden'); }
      return;
    }
    closeCreateOrgModal();
    if (typeof toast === 'function') toast(`สร้างองค์กร "${data.org_name || orgName}" เรียบร้อยแล้ว`, 'success');
    window.location.href = '/';
  } catch (e) {
    if (err) { err.textContent = 'เกิดข้อผิดพลาดในการเชื่อมต่อ'; err.classList.remove('hidden'); }
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = 'สร้างองค์กร'; }
  }
}

async function logoutFromOrgPicker() {
  try {
    const headers = await _getFreshCsrfHeaders();
    await fetch('/api/logout', { method: 'POST', headers, credentials: 'same-origin' });
  } catch (_) {}
  window.location.href = '/';
}

window.renderOrgSwitcher = renderOrgSwitcher;
window.showOrgSelectionPanel = showOrgSelectionPanel;
window.selectOrganization = selectOrganization;
window.openCreateOrgModal = openCreateOrgModal;
window.closeCreateOrgModal = closeCreateOrgModal;
window.submitCreateOrgModal = submitCreateOrgModal;
window.logoutFromOrgPicker = logoutFromOrgPicker;

async function checkAuth() {
  try {
    const data = await apiFetch('/api/me');
    if (data.ok && data.user) {
      state.user = data.user;
      state.username = data.user;
      window._userAuthed = true;
      localStorage.setItem('orgchat_was_logged_in', '1');
      state.isSuperAdmin = !!(data.is_superadmin || data.profile?.is_superadmin || data.profile?.role === 'superadmin');
      state.isAdmin = data.profile?.role === 'admin' || data.profile?.role === 'superadmin' || state.isSuperAdmin || data.user === 'Admin';
      state.canEditKB = !!data.profile?.can_edit_kb;
      state.hasOrg = data.has_org === true;
      state.orgId = data.org_id ?? null;
      state.orgName = data.org_name || data.profile?.org_name || 'OrgChat';
      state.orgs = Array.isArray(data.orgs) ? data.orgs : [];
      state.isOrgAdmin = data.org_role === 'admin';
      renderOrgSwitcher(state.orgs, state.orgId, state.orgName);
      applyProfile(data.profile);
      if (typeof window.syncUIPrefsFromServer === 'function' && data.ui_prefs !== undefined) {
        window.syncUIPrefsFromServer(data.ui_prefs);
      }
      window._sessionExpired = false;

      // หากผู้ใช้อยู่ ≥ 2 องค์กรและเพิ่ง Login ผ่าน (ยังไม่ได้เลือกองค์กร) → แสดงการ์ดเลือกองค์กร
      if (data.pending_org_select && state.orgs.length >= 2) {
        showOrgSelectionPanel(state.orgs, data.email || data.user);
        return false;
      }

      loginOverlay.classList.add('hidden');

      const noOrgEl = document.getElementById('noOrgOverlay');
      if (noOrgEl) {
        if (!state.hasOrg) {
          noOrgEl.classList.remove('hidden');
        } else {
          noOrgEl.classList.add('hidden');
        }
      }

      if (state.isOrgAdmin || state.isAdmin) {
        loadOrgMembers();
      }
      if (typeof window.maybeAutoStartOnboarding === 'function') {
        window.maybeAutoStartOnboarding();
      }

      return true;
    }
  } catch (e) {
    console.log('User not authed');
  }
  loginOverlay.classList.remove('hidden');
  loginOverlay.classList.add('flex', 'items-center', 'justify-center');
  // ถ้า redirect มาจาก session timeout / UA mismatch / session revoked → แจ้งสาเหตุชัดเจน
  const _spParam = new URLSearchParams(window.location.search);
  if (_spParam.get('session_expired') === '1') {
    history.replaceState({}, '', '/');
    showLoginError('เซสชันหมดอายุค่ะ กรุณาเข้าสู่ระบบใหม่');
  } else if (_spParam.get('session_invalid') === '1') {
    history.replaceState({}, '', '/');
    showLoginError('เซสชันถูกยกเลิกเนื่องจากอุปกรณ์หรือโหมดเบราว์เซอร์เปลี่ยน (เช่น เปิด/ปิดโหมดจำลองมือถือใน F12) กรุณาเข้าสู่ระบบใหม่');
  } else if (_spParam.get('session_revoked') === '1') {
    history.replaceState({}, '', '/');
    showLoginError('สิทธิ์หรือรหัสผ่านมีการเปลี่ยนแปลง กรุณาเข้าสู่ระบบใหม่');
  }
  return false;
}

loginBtn.onclick = async () => {
  const username = loginUsername.value.trim();
  const password = loginPassword.value.trim();

  if (!username || !password) {
    showLoginError('กรุณากรอกชื่อผู้ใช้และรหัสผ่าน');
    return;
  }

  loginBtn.disabled = true;
  loginBtn.innerHTML = '<i class="animate-spin" data-lucide="loader-2"></i> กำลังเข้าสู่ระบบ...';
  initIcons();
  loginError.classList.add('hidden');

  try {
    const res = await fetch('/api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });
    const data = await res.json();

    if (data.requires_2fa || data.require_2fa) {
      handle2FAChallenge(data.pre_auth_token, data.totp_type, { hasEmail: data.has_email, emailMasked: data.email_masked });
      loginBtn.disabled = false;
      loginBtn.innerHTML = 'เข้าสู่ระบบ';
      return;
    }

    if (data.ok) {
      state.user = data.user;
      state.username = typeof data.user === 'object' ? data.user.username : data.user;

      // ยังไม่มี org → ไปหน้า onboarding เพื่อสร้าง/เข้าร่วมองค์กร
      if (!data.has_org) {
        window.location.href = '/onboarding';
        return;
      }
      // มี ≥ 2 องค์กร → แสดงการ์ดเลือกองค์กรต่อในหน้า Login ทันที
      if (data.requires_org_selection && Array.isArray(data.orgs) && data.orgs.length >= 2) {
        window._sessionExpired = false;
        showOrgSelectionPanel(data.orgs, data.email || state.username);
        return;
      }
      window._sessionExpired = false;
      loginOverlay.classList.add('hidden');
      const _welcomeName = _formatThaiHonorific(data.display_name || (data.user && data.user.display_name) || state.displayName || state.username);
      toast(`ยินดีต้อนรับ${_welcomeName ? ' ' + _welcomeName : ''}`, 'success');

      // Notify backend that user is online
      if (socket) {
        socket.emit('user_online', {
          room: 'General',
          username: state.username
        });
      }

      setTimeout(() => {
        if (window.location.pathname === '/onboarding' || window.location.pathname === '/login') {
          window.location.href = '/';
        } else {
          window.location.reload();
        }
      }, 500);
      return;
    } else {
      showLoginError(data.error || 'การเข้าสู่ระบบล้มเหลว');
    }
  } catch (e) {
    showLoginError('เกิดข้อผิดพลาดในการเชื่อมต่อ');
  } finally {
    loginBtn.disabled = false;
    loginBtn.innerHTML = 'เข้าสู่ระบบ';
    initIcons();
  }
};

async function handleGoogleLogin(response) {
  window.handleGoogleLogin = handleGoogleLogin;
  if (!response.credential) return;

  loginBtn.disabled = true;
  loginBtn.innerHTML = '<i class="animate-spin" data-lucide="loader-2"></i> กำลังเข้าสู่ระบบ...';
  initIcons();
  loginError.classList.add('hidden');

  try {
    const res = await fetch('/api/login/google', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ credential: response.credential })
    });
    const data = await res.json();

    if (data.requires_2fa || data.require_2fa) {
      if (data.pre_auth_token && typeof handle2FAChallenge === 'function') {
        handle2FAChallenge(data.pre_auth_token, data.totp_type, { hasEmail: data.has_email, emailMasked: data.email_masked });
      } else {
        loginError.textContent = 'บัญชีนี้เปิดยืนยันตัวตน 2 ชั้น กรุณาลองเข้าสู่ระบบใหม่อีกครั้ง';
        loginError.classList.remove('hidden');
      }
      loginBtn.disabled = false;
      loginBtn.innerHTML = 'เข้าสู่ระบบ';
      initIcons();
      return;
    }

    if (data.ok) {
      state.user = data.user;
      state.username = typeof data.user === 'object' ? data.user.username : data.user;

      // ยังไม่มี org → ไปหน้า onboarding
      if (!data.has_org && !data.org_role) {
        window.location.href = '/onboarding';
        return;
      }
      // มี ≥ 2 องค์กร → แสดงการ์ดเลือกองค์กรต่อในหน้า Login ทันที
      if (data.requires_org_selection && Array.isArray(data.orgs) && data.orgs.length >= 2) {
        window._sessionExpired = false;
        showOrgSelectionPanel(data.orgs, data.email || state.username);
        loginBtn.disabled = false;
        loginBtn.innerHTML = 'เข้าสู่ระบบ';
        initIcons();
        return;
      }
      window._sessionExpired = false;
      loginOverlay.classList.add('hidden');
      const _welcomeName = _formatThaiHonorific(data.display_name || (data.user && data.user.display_name) || state.displayName || state.username);
      toast(`ยินดีต้อนรับ${_welcomeName ? ' ' + _welcomeName : ''}`, 'success');

      if (socket) {
        socket.emit('user_online', {
          room: 'General',
          username: state.username
        });
      }

      setTimeout(() => {
        if (window.location.pathname === '/onboarding') {
          window.location.href = '/';
        } else {
          window.location.reload();
        }
      }, 500);
      return;
    } else {
      showLoginError(data.error || 'การเข้าสู่ระบบล้มเหลว');
      loginBtn.disabled = false;
      loginBtn.innerHTML = 'เข้าสู่ระบบ';
      initIcons();
    }
  } catch (e) {
    showLoginError('เกิดข้อผิดพลาดในการเชื่อมต่อ');
    loginBtn.disabled = false;
    loginBtn.innerHTML = 'เข้าสู่ระบบ';
    initIcons();
  }
}

// Google Sign-In is initialized once in index.html (guarded by window._googleSignInInitialized)
if (typeof window.initGoogleSignIn === 'function' && !window._googleSignInInitialized) {
  window.initGoogleSignIn();
}

function showLoginError(msg) {
  loginErrorMsg.textContent = msg;
  loginError.classList.remove('hidden');
}

async function logout() {
  try {
    localStorage.removeItem('orgchat_was_logged_in');
    window._userAuthed = false;
    state.user = null;
    if (typeof window.clearCustomUILocalStorage === 'function') {
      window.clearCustomUILocalStorage();
    }
    const res = await fetch('/api/logout', { method: 'POST' });
    if (res.ok) {
      window.location.href = '/';
    }
  } catch (e) {
    if (typeof toast === 'function') {
      toast('ออกจากระบบไม่สำเร็จ', 'error');
    } else {
      alert('ออกจากระบบไม่สำเร็จ');
    }
  }
}
window.logout = logout;

if (logoutBtn) {
  logoutBtn.onclick = logout;
}

// ─── Unified & Private Chat Logic ────────────────
async function loadChatList() {
  try {
    const data = await apiFetch('/api/chat/list');
    if (data && data.ok) {
      state.chatList = { rooms: data.rooms, contacts: data.contacts };
      renderChatSidebar();
    }
  } catch (e) {
    console.error('Failed to load chat list:', e);
  }
  // รายชื่อคนในองค์กร ไว้แสดงใต้แชท ให้กดเริ่มคุยได้เลย (โหลดครั้งเดียว)
  if (!state.chatUsers) {
    try {
      const u = await apiFetch('/api/chat/users');
      state.chatUsers = (u.users || []).filter(p => p.username && p.username.toLowerCase() !== 'ai-assistant');
      renderChatSidebar();
      renderChatEmpty();
    } catch (e) { /* ไม่มีรายชื่อก็ยังใช้แชทได้ */ }
  }
}

// ── Per-chat last-seen message ID tracker (persistent across polls)
const _lastSeenMsgId = { rooms: {}, dms: {} };

async function loadUnreadCounts() {
  try {
    const data = await apiFetch('/api/chat/unread');
    if (data && data.ok) {
      // ✅ FIX 1: Deep-copy prevCounts BEFORE any mutation to avoid reference sharing
      const prevCounts = {
        rooms: { ...(state.groupChat.unreadCounts?.rooms || {}) },
        dms: { ...(state.groupChat.unreadCounts?.dms || {}) }
      };
      const newCounts = data.unread;

      // Sync Fix: If a chat is currently open AND THE MODAL IS ACTUALLY VISIBLE, 
      // force its unread count to 0 locally so it doesn't "jump" back.
      // If the modal is hidden, keep the count so the red dot stays visible.
      const isModalVisible = groupChatModal && !groupChatModal.classList.contains('hidden');
      if (state.groupChat.isOpen && isModalVisible && state.currentChat.id) {
        if (state.currentChat.type === 'room') {
          if (newCounts.rooms) newCounts.rooms[state.currentChat.id] = 0;
        } else {
          if (newCounts.dms) newCounts.dms[state.currentChat.id] = 0;
        }
      }

      state.groupChat.unreadCounts = newCounts;
      updateGlobalChatBadge();
      renderChatSidebar();

      // Seen-toast keys tracking (no clear here, handled by lastSeenMsgId)

      // Show toast for EACH room/dm that has new messages
      const toastPromises = [];

      for (const [roomId, count] of Object.entries(newCounts.rooms || {})) {
        if (count === 0) {
          // AUTO-CLEANUP: If count is 0, remove any stale toasts for this room
          document.querySelectorAll(`.chat-notification-toast[data-chat-key="room-${roomId}"]`).forEach(el => el.remove());
          continue;
        }
        const prev = (prevCounts.rooms || {})[roomId] || 0;
        const newMsgCount = count - prev;
        if (newMsgCount <= 0) continue;

        const isActive = state.groupChat.isOpen
          && state.currentChat.type === 'room'
          && String(state.currentChat.id) === String(roomId)
          && !groupChatModal.classList.contains('hidden');
        if (isActive) continue;

        const room = state.chatList.rooms?.find(r => String(r.id) === String(roomId));
        const chatName = room ? room.name : 'ห้องกลุ่ม';

        // Fetch last few messages (PEEK ONLY: don't mark as read!)
        toastPromises.push(
          apiFetch(`/api/chat/messages/room/${roomId}?peek=1`)
            .then(msgData => {
              if (msgData?.ok && msgData.messages?.length > 0) {
                const newMessages = msgData.messages.slice(-Math.min(newMsgCount, 3));
                newMessages.forEach((msg, idx) => {
                  const msgKey = `room:${roomId}:${msg.id || msg.timestamp}`;
                  if (_lastSeenMsgId.rooms[roomId] === msgKey) return;
                  if (idx === newMessages.length - 1) _lastSeenMsgId.rooms[roomId] = msgKey;

                  queueChatToast({
                    type: 'room',
                    id: roomId,
                    chatName,
                    sender: msg.display_name || msg.username,
                    preview: (msg.text && msg.text.trim()) || formatAttachmentPreview(msg.attachments) || '',
                    count: count // total unread for this chat
                  });
                });
              }
            })
            .catch(() => { })
        );
      }

      for (const [dmId, count] of Object.entries(newCounts.dms || {})) {
        if (count === 0) {
          // AUTO-CLEANUP: If count is 0, remove any stale toasts for this DM
          document.querySelectorAll(`.chat-notification-toast[data-chat-key="dm-${dmId}"]`).forEach(el => el.remove());
          continue;
        }
        const prev = (prevCounts.dms || {})[dmId] || 0;
        const newMsgCount = count - prev;
        if (newMsgCount <= 0) continue;

        const isActive = state.groupChat.isOpen
          && state.currentChat.type === 'dm'
          && String(state.currentChat.id) === String(dmId)
          && !groupChatModal.classList.contains('hidden');
        if (isActive) continue;

        const contact = state.chatList.contacts?.find(c => String(c.id) === String(dmId));
        const chatName = contact ? contact.name : 'ข้อความส่วนตัว';

        // Fetch last few messages (PEEK ONLY!)
        toastPromises.push(
          apiFetch(`/api/chat/messages/dm/${dmId}?peek=1`)
            .then(msgData => {
              if (msgData?.ok && msgData.messages?.length > 0) {
                const newMessages = msgData.messages.slice(-Math.min(newMsgCount, 3));
                newMessages.forEach((msg, idx) => {
                  const msgKey = `dm:${dmId}:${msg.id || msg.timestamp}`;
                  if (_lastSeenMsgId.dms[dmId] === msgKey) return;
                  if (idx === newMessages.length - 1) _lastSeenMsgId.dms[dmId] = msgKey;

                  queueChatToast({
                    type: 'dm',
                    id: dmId,
                    chatName,
                    sender: msg.display_name || msg.username,
                    preview: (msg.text && msg.text.trim()) || formatAttachmentPreview(msg.attachments) || '',
                    count: count
                  });
                });
              }
            })
            .catch(() => { })
        );
      }

      if (toastPromises.length > 0) await Promise.all(toastPromises);
    }
  } catch (e) {
    console.error('Unread poll failure:', e);
  }
}

function updateGlobalChatBadge() {
  const badge = document.getElementById('groupChatBadge');
  const sidebarBadge = document.getElementById('sidebarChatBadge');
  const mobileBadge = document.getElementById('mobileChatBadge');
  const mobileNotif = document.getElementById('mobileNotifBadge');
  if (!badge && !sidebarBadge && !mobileBadge) return;

  let totalChat = 0;
  if (state.groupChat && state.groupChat.unreadCounts) {
    Object.values(state.groupChat.unreadCounts.rooms).forEach(c => totalChat += c);
    Object.values(state.groupChat.unreadCounts.dms).forEach(c => totalChat += c);
  }

  const displayTotal = totalChat > 99 ? '99+' : totalChat;

  [badge, sidebarBadge, mobileBadge].forEach(el => {
    if (el) {
      if (totalChat > 0) {
        el.textContent = displayTotal;
        el.classList.remove('hidden');
        el.classList.add('flex', 'items-center', 'justify-center');
      } else {
        el.classList.add('hidden');
      }
    }
  });
}

function chatAvatarHtml(url, type, name) {
  if (type !== 'room' && name && !_safeUrl(url)) return escHtml(nameInitial(name));
  return _safeUrl(url) ? `<img src="${_safeUrl(url)}" alt="">` : `<i data-lucide="${type === 'room' ? 'users' : 'user'}"></i>`;
}

function renderChatSidebar() {
  const listEl = $('chatRoomList');
  if (!listEl) return;
  const unreadOf = i => (i.type === 'room' ? state.groupChat.unreadCounts.rooms : state.groupChat.unreadCounts.dms)[i.id] || 0;
  const isActive = i => state.currentChat.type === i.type && state.currentChat.id == i.id;
  const q = state.sidebarSearch;

  const chats = [...state.chatList.rooms.map(r => ({ ...r, type: 'room' })), ...state.chatList.contacts.map(c => ({ ...c, type: 'dm' }))];
  listEl.innerHTML = chats
    .filter(i => !q || i.name.toLowerCase().includes(q) || (i.last_msg || '').toLowerCase().includes(q))
    .sort((a, b) => (b.last_time ? new Date(b.last_time) : 0) - (a.last_time ? new Date(a.last_time) : 0))
    .map(i => {
      const unread = isActive(i) ? 0 : unreadOf(i);
      const typing = state.typingUsers?.[String(i.id).toLowerCase()]?.size > 0;
      const online = i.type === 'dm' && state.onlineUsers.includes(i.username || i.id);
      return `
      <button type="button" class="tm-item ${isActive(i) ? 'active' : ''} ${unread ? 'unread' : ''}" onclick="switchChat('${_jsq(i.type)}', '${_jsq(i.id)}', '${_jsq(i.name)}', '${_jsq(i.avatar_url)}')">
        <span class="ui-avatar ${online ? 'online' : ''}" ${online ? 'title="ออนไลน์"' : ''}>${chatAvatarHtml(i.avatar_url, i.type, i.name)}</span>
        <span class="grow"><b class="clip">${escHtml(i.name)}</b><small class="clip ${typing ? 'tm-typing-lbl' : ''}">${typing ? 'กำลังพิมพ์...' : getChatPreview(i.last_msg, i.last_sender, i.last_attachments)}</small></span>
        <span class="side"><small>${i.last_time ? formatRelativeTime(i.last_time) : ''}</small>${unread ? `<span class="sb-count">${unread > 99 ? '99+' : unread}</span>` : ''}</span>
      </button>`;
    }).join('') + chatPeopleHtml(q);
  if (!listEl.children.length) listEl.innerHTML = `<p class="ui-empty">${q ? 'ไม่พบแชทนี้' : 'ยังไม่มีแชท'}</p>`;
  initIcons();
}

// คนที่ยังไม่เคยคุยด้วย: แสดงเมื่อค้นชื่อ หรือเมื่อยังมีแชทส่วนตัวไม่กี่ห้อง
function chatPeopleHtml(q) {
  const known = new Set(state.chatList.contacts.map(c => String(c.id).toLowerCase()));
  const nameOf = p => p.display_name || p.username;
  let people = (state.chatUsers || []).filter(p => !known.has(p.username.toLowerCase()));
  if (q) people = people.filter(p => nameOf(p).toLowerCase().includes(q) || p.username.toLowerCase().includes(q));
  else if (state.chatList.contacts.length >= 6) return '';
  if (!people.length) return '';
  const max = q ? 20 : 8;
  const more = people.length - max;
  return `<p class="tm-sec">เพื่อนร่วมงาน</p>` + people.slice(0, max).map(p => {
    const online = state.onlineUsers.includes(p.username);
    const dept = p.department && p.department !== 'General' ? p.department : '';
    return `<button type="button" class="tm-item" onclick="startPrivateChat('${_jsq(p.username)}', '${_jsq(nameOf(p))}')">
        <span class="ui-avatar ${online ? 'online' : ''}" ${online ? 'title="ออนไลน์"' : ''}>${chatAvatarHtml(p.avatar_url, 'dm', nameOf(p))}</span>
        <span class="grow"><b class="clip">${escHtml(nameOf(p))}</b>${dept ? `<small class="clip">${escHtml(dept)}</small>` : ''}</span>
      </button>`;
  }).join('') + (more > 0 ? `<button type="button" class="ui-link tm-more" onclick="openStartDm()">ดูทั้งหมด ${more + max} คน</button>` : '');
}

function setReply(msgId, username, text) {
  state.groupChat.replyTo = { id: msgId, username, text };
  $('replyToUser').textContent = username;
  $('replyToText').textContent = text;
  $('replyPreview').classList.remove('hidden');
  groupChatInput.focus();
}

function cancelReply() {
  state.groupChat.replyTo = null;
  $('replyPreview').classList.add('hidden');
}

async function switchChat(type, id, name, avatarUrl) {
  stopTypingSignal();
  state.currentChat = { type, id, name, avatarUrl };
  setTimeout(() => { try { renderTypingIndicator(); } catch (e) { } }, 0);
  updateChatHeaderStatus();

  if (socket) {
    socket.emit('join', { room: type === 'room' ? `room_${id}` : `dm_${id}` });
    const me = typeof state.user === 'object' ? state.user?.username : state.user;
    if (me) socket.emit('join', { room: `dm_${me}` });
    socket.emit('user_online', { room: name || 'General', room_id: id, type, username: state.username });
  }

  showTeamChat();
  groupChatModal.classList.add('chat-open');

  state.lastRendered.messages = ''; // บังคับวาดข้อความใหม่
  groupChatMessages.innerHTML = '<p class="ui-empty">กำลังโหลด</p>';
  chatHeaderName.textContent = name;
  chatHeaderAvatar.innerHTML = chatAvatarHtml(avatarUrl, type, name);
  $('chatInputFooter').classList.remove('hidden');

  const isRoom = type === 'room';
  const room = isRoom && state.chatList.rooms.find(r => r.id == id);
  const canManage = isRoom && (state.isAdmin || (room && room.owner === state.user));
  const canCall = type === 'dm' && id !== 'ai-assistant';
  [['viewMembersBtn', isRoom], ['addMemberBtn', canManage], ['editGroupBtn', canManage], ['deleteGroupBtn', isRoom && state.isAdmin], ['voiceCallBtn', canCall], ['videoCallBtn', canCall]]
    .forEach(([btn, show]) => $(btn).classList.toggle('hidden', !show));

  renderChatSidebar();
  await loadChatMessages(true);
  initIcons();
  startChatPolling();
}

async function loadChatMessages(shouldScroll = false, isPeek = false) {
  if (!state.currentChat.id) return;
  try {
    const { type, id } = state.currentChat;
    // Use peek=1 for background polls if we don't want to mark as read
    const url = `/api/chat/messages/${type}/${id}${isPeek ? '?peek=1' : ''}`;
    const data = await apiFetch(url);
    if (data && data.ok) {
      state.groupChat.messages = data.messages;
      state.groupChat.lastReads = data.last_reads || [];
      renderChatMessages(shouldScroll);

      // ONLY delete unread count if we are NOT peeking
      if (!isPeek) {
        if (type === 'room') delete state.groupChat.unreadCounts.rooms[id];
        else delete state.groupChat.unreadCounts.dms[id];
        updateGlobalChatBadge();
        renderChatSidebar(); // Refresh sidebar to remove blue dot
        // Mark as read on server
        sendReadSignal();
      }
    }
  } catch (e) {
    console.error('Chat load error:', e);
    if (!isPeek) {
      groupChatMessages.innerHTML = `<div class="text-center py-20 text-red-500 text-xs font-bold uppercase tracking-widest">โหลดข้อความไม่สำเร็จ</div>`;
    }
  }
}

function startChatPolling() {
  stopChatPolling();
  // Adaptive polling: 30s when real-time WebSocket is active, 8s when disconnected (R4)
  const getInterval = () => (window.socket && window.socket.connected ? 30000 : 8000);
  const tick = () => {
    if (state.currentChat.id) {
      const isModalVisible = groupChatModal && !groupChatModal.classList.contains('hidden');
      loadChatMessages(false, !isModalVisible);
    }
    state.groupChat.pollInterval = setTimeout(tick, getInterval());
  };
  state.groupChat.pollInterval = setTimeout(tick, getInterval());
}

function stopChatPolling() {
  if (state.groupChat.pollInterval) {
    clearTimeout(state.groupChat.pollInterval);
    clearInterval(state.groupChat.pollInterval);
    state.groupChat.pollInterval = null;
  }
}

function renderChatMessages(shouldScroll = false) {
  if (!groupChatMessages) return;
  const messages = state.groupChat.messages;
  const hash = JSON.stringify(messages);
  if (state.lastRendered.messages === hash) return;
  state.lastRendered.messages = hash;

  const isAtBottom = groupChatMessages.scrollHeight - groupChatMessages.scrollTop <= groupChatMessages.clientHeight + 50;
  const me = String((typeof state.user === 'object' ? state.user?.username : state.user) || '').toLowerCase();
  const isDm = state.currentChat.type === 'dm';
  const canPin = state.isAdmin || isDm;

  const pinned = messages.filter(m => m.is_pinned);
  $('pinnedMessagesContainer').classList.toggle('hidden', !pinned.length);
  $('pinnedMessagesList').innerHTML = pinned.map(m => `
    <div class="fd-extra"><i data-lucide="pin"></i><button type="button" class="grow clip" onclick="scrollToMessage(${m.id})">${escHtml(m.text || 'ไฟล์แนบ')}</button>
      ${canPin ? `<button type="button" class="ui-icon" onclick="toggleRoomMessagePin(${m.id})" title="เลิกปักหมุด" aria-label="เลิกปักหมุด"><i data-lucide="x"></i></button>` : ''}</div>`).join('');

  const mine = m => String(m.username).toLowerCase() === me;
  const lastRead = isDm && [...messages].reverse().find(m => mine(m) && m.is_read);
  const isImage = a => a.type === 'image' || /\.(png|jpe?g|gif|webp)$/i.test(a.name || '');
  const isPlace = a => a.type === 'location' || (a.latitude != null && a.longitude != null);
  const isAudio = a => a.type === 'audio' || /^voice_|\.(mp3|wav|m4a|webm)$/i.test(a.name || '');
  const act = (icon, label, js) => `<button type="button" class="ui-icon" onclick="${js}" title="${label}" aria-label="${label}"><i data-lucide="${icon}"></i></button>`;

  groupChatMessages.innerHTML = messages.map((m, i) => {
    const isMe = mine(m);
    const isBot = m.username === 'AI-Assistant';
    const name = m.display_name || m.username;
    const time = parseServerDate(m.timestamp);
    const prev = messages[i - 1];
    const newDay = !prev || parseServerDate(prev.timestamp).toDateString() !== time.toDateString();
    const first = newDay || prev.username !== m.username;
    const readers = (state.groupChat.lastReads || []).filter(r => !isDm && r.max_id === m.id && r.username.toLowerCase() !== me).map(r => r.display_name || r.username);
    const type = state.currentChat.type;

    return `
    ${newDay ? `<p class="tm-day">${time.toLocaleDateString('th-TH', { weekday: 'long', day: 'numeric', month: 'long' })}</p>` : ''}
    <div class="tm-msg ${isMe ? 'me' : ''} ${first ? 'first' : ''} ${m._pending ? 'pending' : ''}" id="msg-row-${m.id}" tabindex="0">
      ${isMe ? '' : `<span class="ui-avatar">${first ? chatAvatarHtml(m.avatar_url, 'dm', name) : ''}</span>`}
      <div class="box">
        ${first && !isMe ? `<small>${escHtml(name)}</small>` : ''}
        ${m.reply_to_id ? `<button type="button" class="quote" onclick="scrollToMessage(${m.reply_to_id})"><small>ตอบ ${escHtml(m.reply_sender || '')}</small><span class="clip">${escHtml(m.reply_text || 'ข้อความถูกลบ')}</span></button>` : ''}
        ${m.text ? `<div class="chat-bubble"><span class="txt">${highlightMentions(m.text)}</span></div><div id="preview-${m.id}"></div>` : ''}
        ${(m.attachments || []).map(a => {
          if (isPlace(a)) return renderLocationCard(a, { isPost: false });
          const url = _safeUrl(a.url);
          return isImage(a) ? `<button type="button" class="pic" onclick="openLightbox('${_jsq(url)}')"><img src="${url}" alt="${escHtml(a.name || 'รูป')}" loading="lazy"></button>`
            : isAudio(a) ? `<audio controls preload="metadata" src="${url}"></audio>`
            : `<a class="fd-link" href="${url}" target="_blank" rel="noopener"><i data-lucide="file-text"></i><span class="grow">${escHtml(a.name)}</span></a>`;
        }).join('')}
        <div class="action-panel hidden"></div>
        <small class="when">${time.toLocaleTimeString('th-TH', { hour: '2-digit', minute: '2-digit' })}${m.edited_at ? ' · แก้ไขแล้ว' : ''}${lastRead && lastRead.id === m.id ? ' · อ่านแล้ว' : ''}${readers.length ? ` · <span title="${escHtml(readers.join(', '))}">อ่านแล้ว ${readers.length} คน</span>` : ''}</small>
        ${m.id > 0 ? `<div class="acts">
          ${isBot ? '' : act('reply', 'ตอบ', `setReply(${m.id}, '${_jsq(name)}', '${_jsq(m.text)}')`)}
          ${canPin ? act('pin', m.is_pinned ? 'เลิกปักหมุด' : 'ปักหมุด', `toggleRoomMessagePin(${m.id})`) : ''}
          ${m.text && !(state.disabledModules && state.disabledModules.has('kanban')) ? act('kanban', 'สร้างงาน Kanban', `openChatToKanbanModal('${type}', ${m.id})`) : ''}
          ${!isMe && !isBot && m.text ? act('calendar-plus', 'ให้ AI หางานในข้อความนี้', `extractActionItems(${m.id})`) : ''}
          ${isMe ? act('pencil', 'แก้ไข', `editChatMessage('${type}', ${m.id}, this.closest('.tm-msg'))`) + act('trash-2', 'ลบ', `deleteChatMessage('${type}', ${m.id}, this.closest('.tm-msg'))`) : ''}
        </div>` : ''}
      </div>
    </div>`;
  }).join('') || '<p class="ui-empty">ยังไม่มีข้อความ เริ่มทักได้เลย</p>';
  initIcons();
  initMiniLocationMaps();

  messages.forEach(m => {
    const url = (m.text || '').match(/https?:\/\/[^\s]+/);
    if (url) renderLinkPreview(url[0], m.id);
    if (/\[(RECONCILE|CALENDAR)_ACTION\]/.test(m.text || '')) {
      const row = $(`msg-row-${m.id}`);
      const { calendarData, reconcileData } = parseAIActions(m.text);
      if (calendarData) renderCalendarActionUI(row, calendarData);
      if (reconcileData) renderReconcileActionUI(row, reconcileData);
    }
  });

  if (shouldScroll || isAtBottom) groupChatMessages.scrollTop = groupChatMessages.scrollHeight;
}

function scrollToMessage(id) {
  const el = $(`msg-row-${id}`);
  if (!el) { toast('ไม่พบข้อความนี้ อาจอยู่ไกลเกินไป', 'info'); return; }
  el.scrollIntoView({ block: 'center' });
  el.focus();
}

async function openChatToKanbanModal(sourceType, msgId) {
  const msg = (state.groupChat && state.groupChat.messages || []).find(x => Number(x.id) === Number(msgId));
  const rawText = String((msg && msg.text) || '').trim();
  const defaultTitle = (rawText.split('\n')[0] || 'งานจากแชททีม').trim().slice(0, 120);
  try {
    const [bData, uData] = await Promise.all([
      apiFetch('/api/kanban/boards'),
      apiFetch('/api/users/list').catch(() => ({})),
    ]);
    const boards = (bData && bData.boards) || [];
    const users = (uData && uData.users) || (Array.isArray(uData) ? uData : []);
    if (!boards.length) {
      toast('ยังไม่มีโปรเจกต์ Kanban ที่เข้าถึงได้', 'warning');
      return;
    }
    const boardOpts = boards.map(b => `<option value="${b.id}">${escHtml(b.title)}${b.visibility === 'members' ? ' (ส่วนตัว)' : ''}</option>`).join('');
    const userOpts = `<option value="">-- ยังไม่ระบุ --</option>` + (Array.isArray(users) ? users.map(u => {
      const uname = u.username || u;
      const dname = u.display_name || uname;
      return `<option value="${escHtml(uname)}">${escHtml(dname)}</option>`;
    }).join('') : '');

    openFormModal('สร้างงาน Kanban จากข้อความแชท', `
      <label>ชื่องาน<input class="ui-input" name="title" required maxlength="200" value="${escHtml(defaultTitle)}"></label>
      <div class="ui-form half">
        <label>โปรเจกต์ / บอร์ด<select class="ui-input" name="board_id">${boardOpts}</select></label>
        <label>ผู้รับผิดชอบ<select class="ui-input" name="assignee">${userOpts}</select></label>
      </div>
      <div class="ui-form half">
        <label>กำหนดส่ง<input class="ui-input" type="date" name="due_date"></label>
        <label>ความสำคัญ
          <select class="ui-input" name="priority">
            <option value="medium" selected>ปกติ</option>
            <option value="high">สำคัญมาก</option>
            <option value="low">ไม่ด่วน</option>
          </select>
        </label>
      </div>
      <label>รายละเอียดเพิ่มเติม<textarea class="ui-input" name="description" rows="2" placeholder="ระบบจะแนบข้อความต้นทางให้อัตโนมัติ"></textarea></label>
    `, async (formEl) => {
      const v = Object.fromEntries(new FormData(formEl));
      const res = await apiSend('/api/kanban/from-message', 'POST', {
        source_type: sourceType === 'dm' ? 'dm' : 'room',
        message_id: Number(msgId),
        board_id: Number(v.board_id),
        title: v.title,
        assignee: v.assignee || '',
        due_date: v.due_date || '',
        priority: v.priority || 'medium',
        description: v.description || '',
      });
      if (!res || res.ok === false) throw new Error((res && res.error) || 'สร้างงานไม่สำเร็จ');
      toast('สร้างงานเข้า Kanban แล้ว' + (v.assignee ? ' พร้อมแจ้งเตือนผู้รับผิดชอบ' : ''), 'success');
      if (typeof loadHomeMyKanbanTasks === 'function') loadHomeMyKanbanTasks();
    }, { ok: 'สร้างการ์ดงาน' });
  } catch (e) {
    toast(e.message || 'เปิดหน้าต่างสร้างงานไม่สำเร็จ', 'error');
  }
}

function updateChatBadge() {
  const badge = document.getElementById('groupChatBadge');
  if (!badge) return;
  const count = state.groupChat.unreadCount;
  if (count > 0) {
    badge.textContent = count > 99 ? '99+' : count;
    badge.classList.remove('hidden');
  } else {
    badge.classList.add('hidden');
  }
}

// ── Chat Toast Queue ──────────────────────────────────────────
// Tracks seen messages to prevent showing duplicate toasts for same message
const _chatToastQueue = [];
// ✅ FIX 3: _seenToastKeys is now cleared at the start of each poll cycle (in loadUnreadCounts)
const _seenToastKeys = new Set();
let _chatToastTimer = null;

function queueChatToast(data) {
  // ✅ FIX 2: Better dedup key — includes type + chatName + sender + preview
  // This prevents different chats with same preview text from being merged
  const key = `${data.type}:${data.id}:${data.sender}:${(data.preview || '').slice(0, 40)}`; // Use id for key
  if (_seenToastKeys.has(key)) return; // skip duplicate within same poll cycle
  _seenToastKeys.add(key);

  _chatToastQueue.push(data);
  if (!_chatToastTimer) {
    _chatToastTimer = setTimeout(_showNextToast, 300); // slight debounce to batch
  }
}

function _showNextToast() {
  _chatToastTimer = null;
  if (_chatToastQueue.length === 0) return;

  // Show each toast individually with stagger — no collapsing into 1
  const toShow = [..._chatToastQueue];
  _chatToastQueue.length = 0;

  toShow.forEach((toastData, i) => {
    setTimeout(() => showChatToast(toastData, i), i * 400);
  });
}

function showChatToast({ type = 'room', id = null, chatName = 'ข้อความใหม่', sender = '', preview = '', count = 1 } = {}, stackIndex = 0) {
  const chatKey = `${type}-${id}`;
  let el = document.querySelector(`.chat-notification-toast[data-chat-key="${chatKey}"]`);

  // เล่นเสียงแจ้งเตือนเมื่อมีโทสต์ข้อความเข้าใหม่ (ข้ามถ้า socket.on('new_message') เพิ่งดังไปแล้วไม่เกิน 2.5 วินาที)
  if (Date.now() - (window._lastSocketMsgPingAt || 0) > 2500) {
    window.soundEngine?.playMessagePing?.();
  }

  if (!el) {
    const peerItem = type === 'room'
      ? (state.chatList?.rooms || []).find(r => String(r.id) === String(id))
      : (state.chatList?.contacts || []).find(c => String(c.id).toLowerCase() === String(id).toLowerCase());
    const avUrl = peerItem?.avatar_url || state.contactProfiles?.[sender]?.avatar_url || '';
    const avHtml = chatAvatarHtml(avUrl, type, sender || chatName);

    el = document.createElement('div');
    el.className = 'chat-notification-toast';
    el.dataset.chatKey = chatKey;
    el.setAttribute('role', 'status');
    el.style.setProperty('--i', document.querySelectorAll('.chat-notification-toast').length);
    el.innerHTML = `
      <button type="button" class="ct-open"><span class="ct-av">${avHtml}</span><span class="ct-txt"><span class="ct-head"><span class="ct-dot" aria-hidden="true"></span><b></b></span><small></small></span></button>
      <button type="button" class="ct-close" title="ปิด" aria-label="ปิด"><i data-lucide="x"></i></button>`;
    document.body.appendChild(el);
    lucide.createIcons();

    // แสดงข้อความแม้ผู้ใช้อยู่ในแอปอื่น
    if (window.Notification?.permission === 'granted') {
      showSystemNotification(sender || chatName, preview || 'แตะเพื่อตอบกลับ', '#chat');
    }

    el.querySelector('.ct-close').onclick = () => el.remove();
    el.querySelector('.ct-open').onclick = () => {
      el.remove();
      switchChat(type === 'room' ? 'room' : 'dm', id, chatName);
    };
  }

  el.querySelector('b').textContent = chatName + (count > 1 ? ` (${count})` : '');
  el.querySelector('.ct-txt small').textContent = (sender && sender !== chatName ? `${sender}: ` : '') + (preview || 'มีข้อความใหม่');
  clearTimeout(el._dismissTimer);
  el._dismissTimer = setTimeout(() => el.remove(), 6000);
}

let lightboxState = {
  zoom: 1.0,
  minZoom: 0.5,
  maxZoom: 5.0,
  panX: 0,
  panY: 0,
  isDragging: false,
  startX: 0,
  startY: 0
};

function updateLightboxTransform() {
  const img = $('lightboxImage');
  const levelText = $('lightboxZoomLevel');
  if (!img) return;
  img.style.transform = `translate(${lightboxState.panX}px, ${lightboxState.panY}px) scale(${lightboxState.zoom})`;
  img.style.cursor = lightboxState.zoom > 1 ? (lightboxState.isDragging ? 'grabbing' : 'grab') : 'zoom-in';
  if (levelText) {
    levelText.textContent = `${Math.round(lightboxState.zoom * 100)}%`;
  }
}

function lightboxZoom(delta) {
  let newZoom = Math.round((lightboxState.zoom + delta) * 100) / 100;
  if (newZoom < lightboxState.minZoom) newZoom = lightboxState.minZoom;
  if (newZoom > lightboxState.maxZoom) newZoom = lightboxState.maxZoom;
  lightboxState.zoom = newZoom;
  if (lightboxState.zoom <= 1) {
    lightboxState.panX = 0;
    lightboxState.panY = 0;
  }
  updateLightboxTransform();
}

function lightboxResetZoom() {
  lightboxState.zoom = 1.0;
  lightboxState.panX = 0;
  lightboxState.panY = 0;
  updateLightboxTransform();
}

function initLightboxEvents() {
  const lightbox = $('imageLightbox');
  const img = $('lightboxImage');
  if (!lightbox || !img || lightbox._eventsInitialized) return;
  lightbox._eventsInitialized = true;

  // Wheel zoom
  lightbox.addEventListener('wheel', (e) => {
    e.preventDefault();
    const delta = e.deltaY < 0 ? 0.2 : -0.2;
    lightboxZoom(delta);
  }, { passive: false });

  // Double click to toggle 1x / 2.5x
  img.addEventListener('dblclick', (e) => {
    e.preventDefault();
    if (lightboxState.zoom > 1.2) {
      lightboxResetZoom();
    } else {
      lightboxState.zoom = 2.5;
      updateLightboxTransform();
    }
  });

  // Drag to pan
  img.addEventListener('mousedown', (e) => {
    if (lightboxState.zoom <= 1) return;
    e.preventDefault();
    lightboxState.isDragging = true;
    lightboxState.startX = e.clientX - lightboxState.panX;
    lightboxState.startY = e.clientY - lightboxState.panY;
    updateLightboxTransform();
  });

  window.addEventListener('mousemove', (e) => {
    if (!lightboxState.isDragging) return;
    lightboxState.panX = e.clientX - lightboxState.startX;
    lightboxState.panY = e.clientY - lightboxState.startY;
    updateLightboxTransform();
  });

  window.addEventListener('mouseup', () => {
    if (lightboxState.isDragging) {
      lightboxState.isDragging = false;
      updateLightboxTransform();
    }
  });

  // Keyboard navigation (+, -, 0)
  window.addEventListener('keydown', (e) => {
    if (!lightbox || lightbox.classList.contains('hidden')) return;
    if (e.key === '+' || e.key === '=') {
      lightboxZoom(0.25);
    } else if (e.key === '-' || e.key === '_') {
      lightboxZoom(-0.25);
    } else if (e.key === '0') {
      lightboxResetZoom();
    }
  });

  // Touch pinch-to-zoom & touch drag for mobile devices
  let initialPinchDist = 0;
  let initialTouchZoom = 1;
  lightbox.addEventListener('touchstart', (e) => {
    if (e.touches.length === 2) {
      initialPinchDist = Math.hypot(
        e.touches[0].clientX - e.touches[1].clientX,
        e.touches[0].clientY - e.touches[1].clientY
      );
      initialTouchZoom = lightboxState.zoom;
    } else if (e.touches.length === 1 && lightboxState.zoom > 1) {
      lightboxState.isDragging = true;
      lightboxState.startX = e.touches[0].clientX - lightboxState.panX;
      lightboxState.startY = e.touches[0].clientY - lightboxState.panY;
    }
  }, { passive: true });

  lightbox.addEventListener('touchmove', (e) => {
    if (e.touches.length === 2 && initialPinchDist > 0) {
      const dist = Math.hypot(
        e.touches[0].clientX - e.touches[1].clientX,
        e.touches[0].clientY - e.touches[1].clientY
      );
      const factor = dist / initialPinchDist;
      let newZ = Math.min(Math.max(initialTouchZoom * factor, lightboxState.minZoom), lightboxState.maxZoom);
      lightboxState.zoom = Math.round(newZ * 100) / 100;
      updateLightboxTransform();
    } else if (e.touches.length === 1 && lightboxState.isDragging) {
      lightboxState.panX = e.touches[0].clientX - lightboxState.startX;
      lightboxState.panY = e.touches[0].clientY - lightboxState.startY;
      updateLightboxTransform();
    }
  }, { passive: true });

  lightbox.addEventListener('touchend', () => {
    lightboxState.isDragging = false;
    initialPinchDist = 0;
  }, { passive: true });
}

function openLightbox(url, name) {
  const viewer = $('imageLightbox'), file = name || url.split('/').pop().split('?')[0] || 'รูปภาพ';
  $('lightboxImage').src = url;
  $('lightboxImage').alt = $('lightboxTitle').textContent = file;
  Object.assign($('lightboxDownload'), { href: url, download: file });
  lightboxResetZoom();
  initLightboxEvents();
  document.body.append(viewer);   // ให้อยู่บนหน้าต่างอื่นที่เปิดค้างไว้
  viewer.classList.remove('hidden');
  initIcons();
}

function closeLightbox() {
  $('imageLightbox').classList.add('hidden');
}

function renderChatAttachmentPreview() {
  const { pendingFiles: files = [], pendingLocation: loc } = state.groupChat;
  const row = (icon, label, js) => `<div class="fd-extra"><i data-lucide="${icon}"></i><span class="grow clip">${escHtml(label)}</span><button type="button" class="ui-icon" onclick="${js}" title="เอาออก" aria-label="เอา ${escHtml(label)} ออก"><i data-lucide="x"></i></button></div>`;
  chatAttachmentPreview.classList.toggle('hidden', !files.length && !loc);
  chatAttachmentPreview.innerHTML = (loc ? row('map-pin', loc.name || 'ตำแหน่ง', 'clearGroupChatLocation()') : '')
    + files.map((f, i) => row(f.type.startsWith('image/') ? 'image' : f.type.startsWith('audio/') ? 'mic' : 'file-text', f.name.startsWith('voice_') ? 'ข้อความเสียง' : f.name, `removeChatAttachment(${i})`)).join('');
  initIcons();
}

function removeChatAttachment(idx) {
  state.groupChat.pendingFiles.splice(idx, 1);
  renderChatAttachmentPreview();
}

// ─── ส่ง/รับข้อความให้เร็ว ────────────────────────────────────────
// • ส่ง: ข้อความข้อความล้วนขึ้นในหน้าจอทันทีที่กด (optimistic) ไม่รอเซิร์ฟเวอร์ตอบ + ดึงรายการใหม่อีกรอบ (เดิมต้องรอ POST แล้วรอ GET)
// • รับ: ข้อความจากซ็อกเก็ตถูกเพิ่มเข้าหน้าจอเลยจากข้อมูลที่ส่งมา (เดิมต้องยิง GET ดึงทั้งแชทใหม่) แล้วค่อย "ตรวจซ้ำ" เบาๆ ภายหลัง
function _chatMsgFromPayload(d) {
  return {
    id: d.id, username: d.sender || d.username, text: d.text || '', timestamp: d.timestamp || new Date().toISOString(),
    display_name: d.display_name || d.sender || d.username, avatar_url: d.avatar_url || null,
    attachments: (d.attachments && d.attachments.length) ? d.attachments : null,
    is_pinned: false, reply_to_id: d.reply_to_id || null, reply_text: d.reply_text || null, reply_sender: d.reply_sender || null, read_count: 0
  };
}
function _chatAppendIfNew(m) {
  const list = state.groupChat.messages || (state.groupChat.messages = []);
  if (m.id != null && list.some(x => x.id === m.id)) return false;
  list.push(m);
  return true;
}
function _chatScheduleReconcile(ms = 1500) {
  clearTimeout(window.__chatReconcile);
  window.__chatReconcile = setTimeout(() => { try { loadChatMessages(false); } catch (e) { } }, ms);   // ตรวจซ้ำ + ทำเครื่องหมายอ่านแล้ว
}

async function sendUnifiedMessage() {
  const text = groupChatInput.value.trim();
  const fileCount = (state.groupChat.pendingFiles || []).length;
  const hasLoc = Boolean(state.groupChat && state.groupChat.pendingLocation);

  if (!text && fileCount === 0 && !hasLoc) return;

  stopTypingSignal();
  let tmpId = null;
  sendGroupChatBtn.disabled = true;
  const originalFiles = [...state.groupChat.pendingFiles];
  const originalLoc = state.groupChat.pendingLocation;
  groupChatInput.value = '';
  state.groupChat.pendingFiles = [];
  state.groupChat.pendingLocation = null;
  renderChatAttachmentPreview();

  try {
    let finalType = state.currentChat.type;
    let finalId = state.currentChat.id;
    let finalMsg = text;

    // Command parsing: /chat @username "message"
    if (text.startsWith('/chat @')) {
      const parts = text.split(' ');
      if (parts.length >= 2) {
        const target = parts[0].substring(7); // @username
        const msg = parts.slice(1).join(' ');
        if (target && msg) {
          finalType = 'dm';
          finalId = target;
          finalMsg = msg;
          toast(`ส่งข้อความส่วนตัวไปยัง @${target}`, 'success');
        }
      }
    }

    const formData = new FormData();
    formData.append('type', finalType);
    formData.append('id', finalId);
    formData.append('message', finalMsg);
    if (state.groupChat.replyTo) {
      formData.append('reply_to_id', state.groupChat.replyTo.id);
    }
    if (originalLoc) {
      formData.append('location_data', JSON.stringify(originalLoc));
    }
    originalFiles.forEach(f => {
      // 🎙️ EXTRA CHECK: If file is from our recorder (named voice_*.webm), mark as audio blobl property
      // though f.type is usually correct, we can also use a custom property if needed.
      formData.append('files', f);
    });

    // ข้อความล้วน (ไม่มีไฟล์/พิกัด) และส่งในแชทที่เปิดอยู่ → ขึ้นหน้าจอทันที (สถานะ "กำลังส่ง" จางๆ) แล้วค่อยแทนที่ด้วยของจริง
    if (!originalFiles.length && !originalLoc && finalType === state.currentChat.type && String(finalId) === String(state.currentChat.id)) {
      const me = (typeof state.user === 'object' ? state.user?.username : state.user);
      tmpId = -Date.now();
      const rt = state.groupChat.replyTo;
      state.groupChat.messages = (state.groupChat.messages || []).concat([{
        id: tmpId, username: me, display_name: ($('sidebarDisplayName') && $('sidebarDisplayName').textContent.trim()) || me, avatar_url: null,
        text: finalMsg, timestamp: new Date().toISOString(), attachments: null, is_pinned: false,
        reply_to_id: rt ? rt.id : null, reply_text: rt ? rt.text : null, reply_sender: rt ? rt.username : null, read_count: 0, _pending: true
      }]);
      renderChatMessages(true);
    }

    const res = await fetch('/api/chat/send', {
      method: 'POST',
      body: formData
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error);

    if (tmpId != null) {
      // แทนที่ข้อความ "กำลังส่ง" ด้วยรหัสจริง (ถ้าซ็อกเก็ตส่งของจริงมาแล้ว ให้แค่ลบอันชั่วคราว)
      const cur = state.groupChat.messages || [];
      const tmp = cur.find(x => x.id === tmpId);
      const haveReal = cur.some(x => x.id === data.message_id);
      state.groupChat.messages = cur.filter(x => x.id !== tmpId);
      if (tmp && !haveReal) state.groupChat.messages.push(Object.assign({}, tmp, { id: data.message_id, _pending: false }));
      tmpId = null;
      renderChatMessages(true);
    }
    cancelReply();
    loadChatMessages(true);
    if (state.currentChat.type === 'dm') loadChatList(); // Refresh contacts list if new
  } catch (e) {
    if (tmpId != null) {                       // ส่งไม่สำเร็จ → เอาข้อความชั่วคราวออก
      state.groupChat.messages = (state.groupChat.messages || []).filter(x => x.id !== tmpId);
      tmpId = null;
      renderChatMessages(false);
    }
    toast('ส่งข้อความไม่สำเร็จ: ' + e.message, 'error');
    groupChatInput.value = text;
    state.groupChat.pendingFiles = originalFiles;
    state.groupChat.pendingLocation = originalLoc;
    renderChatAttachmentPreview();
  } finally {
    sendGroupChatBtn.disabled = false;
    groupChatInput.focus();
  }
}

// ─── Group Creation Logic ────────────────────
async function loadPeopleChecklist(el, name) {
  el.innerHTML = '<p class="ui-empty">กำลังโหลด</p>';
  try {
    const { users = [] } = await apiFetch('/api/chat/users');
    el.innerHTML = users.filter(u => u.username !== 'AI-Assistant').map(u => `<label class="ui-check pick"><input type="checkbox" name="${name}" value="${escHtml(u.username)}"><span class="ui-avatar">${chatAvatarHtml(u.avatar_url, 'dm', u.display_name || u.username)}</span><span class="grow clip">${escHtml(u.display_name || u.username)}</span></label>`).join('');
    initIcons();
  } catch (e) {
    el.innerHTML = '<p class="ui-empty">โหลดรายชื่อไม่สำเร็จ ลองใหม่อีกครั้ง</p>';
  }
}

async function openCreateGroup() {
  startDmModal.classList.add('hidden');
  createGroupModal.classList.remove('hidden');
  loadPeopleChecklist(memberSelectList, 'member');
  newGroupName.focus();
}

async function handleCreateGroup() {
  const name = newGroupName.value.trim();
  if (!name) return toast('ใส่ชื่อกลุ่มก่อน', 'error');
  confirmCreateGroup.disabled = true;
  try {
    const members = [...memberSelectList.querySelectorAll('input:checked')].map(i => i.value);
    const res = await fetch('/api/groups/create', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, members }) });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error);
    createGroupModal.classList.add('hidden');
    newGroupName.value = '';
    loadChatList();
    switchChat('room', data.room_id, name);
  } catch (e) {
    toast('สร้างกลุ่มไม่สำเร็จ ' + (e.message || ''), 'error');
  } finally {
    confirmCreateGroup.disabled = false;
  }
}

async function openAddMemberModal() {
  if (state.currentChat?.type !== 'room') return;
  addMemberModal.classList.remove('hidden');
  loadPeopleChecklist(addMemberSelectList, 'newMember');
}

async function handleAddMembers() {
  const members = [...addMemberSelectList.querySelectorAll('input:checked')].map(i => i.value);
  if (!members.length) return toast('เลือกอย่างน้อย 1 คน', 'warning');
  confirmAddMember.disabled = true;
  try {
    const res = await fetch(`/api/groups/${state.currentChat.id}/members`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ members }) });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error);
    addMemberModal.classList.add('hidden');
    toast('เพิ่มสมาชิกแล้ว', 'success');
  } catch (e) {
    toast('เพิ่มสมาชิกไม่สำเร็จ ' + (e.message || ''), 'error');
  } finally {
    confirmAddMember.disabled = false;
  }
}

// 👤 Start DM Logic
let allUsersForDm = [];

async function openStartDm() {
  startDmModal.classList.remove('hidden');
  dmUserSelectList.innerHTML = '<p class="ui-empty">กำลังโหลด</p>';
  searchDmUser.value = '';
  searchDmUser.focus();
  try {
    const data = await apiFetch('/api/chat/users');
    allUsersForDm = data.users || [];
    renderDmUserList(allUsersForDm);
  } catch (e) {
    dmUserSelectList.innerHTML = '<p class="ui-empty">โหลดรายชื่อไม่สำเร็จ ลองใหม่อีกครั้ง</p>';
  }
}

function renderDmUserList(users) {
  dmUserSelectList.innerHTML = users.map(u => `
    <button type="button" class="ui-row" onclick="startPrivateChat('${_jsq(u.username)}', '${_jsq(u.display_name || u.username)}')">
      <span class="ui-avatar">${chatAvatarHtml(u.avatar_url, 'dm', u.display_name || u.username)}</span><b class="grow">${escHtml(u.display_name || u.username)}</b>
    </button>`).join('') || '<p class="ui-empty">ไม่พบชื่อนี้</p>';
  initIcons();
}

function startPrivateChat(username, displayName) {
  startDmModal.classList.add('hidden');
  switchChat('dm', username, displayName);
}

if (searchDmUser) {
  searchDmUser.oninput = (e) => {
    const query = e.target.value.toLowerCase().trim();
    const filtered = allUsersForDm.filter(u =>
      u.username.toLowerCase().includes(query) ||
      (u.display_name && u.display_name.toLowerCase().includes(query))
    );
    renderDmUserList(filtered);
  };
}


// ─── Initialization ────────────────────────
async function initAppContent() {
  console.log("🎮 Loading app content...");
  // 1. Hide the login overlay
  const overlay = $('loginOverlay');
  if (overlay) {
    overlay.classList.add('hidden');
  }

  try {
    // 2. Sequential load of dashboard services
    await loadStatus(); // Set state.isAdmin and toggle features
    if (typeof loadProfile === 'function') {
      loadProfile(); // Immediate profile sync on load
    }
    // เดิม: await ต่อกันทีละตัว (เปิดแอปช้า = ผลรวมของทุกคำขอ) และถ้าตัวใดล้ม (เช่น ไม่มีสิทธิ์คลังข้อมูล → 403)
    // ตัวที่เหลือจะไม่ถูกโหลดเลย. ตอนนี้: ยิงพร้อมกัน (ช้าเท่าตัวที่ช้าสุด) และความล้มเหลวของตัวหนึ่งไม่กระทบตัวอื่น
    const _run = (fn, name) => {
      try { return Promise.resolve(fn()).catch(e => console.warn('[init] ' + name + ' failed:', e && e.message || e)); }
      catch (e) { console.warn('[init] ' + name + ' failed:', e && e.message || e); return Promise.resolve(); }
    };
    await Promise.all([
      _run(loadNotifications, 'notifications'),
      // loadUnreadCounts ใช้รายชื่อห้องจาก state.chatList (ชื่อห้องในแจ้งเตือน) → ต้องรันต่อจาก loadChatList ในสายเดียวกัน
      _run(async () => { await loadChatList(); await loadUnreadCounts(); }, 'chat'),
      _run(loadHistory, 'history'),
      _run(loadFiles, 'files'),
      _run(loadSchedules, 'schedules'),
      _run(loadPersonas, 'personas'),
      _run(loadDashboard, 'dashboard'),
    ]);

    console.log("✅ App Content Loaded.");

    // 3. Final UI cleanup
    initIcons();

    // Switch to a view only if the user has NOT navigated away while loading.
    if (typeof switchView === 'function' && !state.currentView) {
      const _sp = new URLSearchParams(window.location.search);
      const targetView = _sp.get('view');
      if (targetView && document.getElementById('view-' + targetView)) {
        switchView(targetView);
      } else {
        switchView('home');
      }
    }
  } catch (e) {
    console.error("Content Load Failure:", e);
  }
}

// Reset Chat Right Panel to Clean Empty State
function resetChatToEmptyState() {
  state.currentChat = { type: null, id: null, name: null };
  state.lastRendered.messages = '';
  stopChatPolling();
  groupChatModal.classList.remove('chat-open');
  groupChatInput.value = '';
  state.groupChat.pendingFiles = [];
  state.groupChat.pendingLocation = null;
  cancelReply();
  renderChatAttachmentPreview();
  ['chatInputFooter', 'pinnedMessagesContainer', 'unifiedTypingIndicator'].forEach(id => $(id).classList.add('hidden'));
  renderChatEmpty();
}

// ยังไม่ได้เลือกแชท ถ้าองค์กรยังมีคนเดียว ชวนเชิญทีมแทนปุ่มเริ่มแชท
function renderChatEmpty() {
  if (state.currentChat.id) return;
  const alone = state.chatUsers && !state.chatUsers.length;
  const canInvite = state.isOrgAdmin || state.isAdmin;
  groupChatMessages.innerHTML = `<div class="ui-notice tm-empty">${$('face-ok').innerHTML}` + (alone
    ? `<h2>ยังไม่มีเพื่อนร่วมงานในองค์กร</h2><p>${canInvite ? 'เชิญทีมเข้ามา แล้วคุยกันได้ทั้งแบบกลุ่มและส่วนตัว' : 'ขอให้ผู้ดูแลเชิญเพื่อนร่วมงานเข้าองค์กร แล้วคุยกันได้ที่นี่'}</p>
      ${canInvite ? '<button type="button" class="ui-btn main" onclick="showInviteMemberModal()"><i data-lucide="user-plus"></i>เชิญสมาชิก</button>' : ''}</div>`
    : `<h2>คุยกับทีมได้ที่นี่</h2><p>เลือกแชททางซ้าย หรือกดชื่อเพื่อนร่วมงานเพื่อเริ่มคุยเป็นการส่วนตัว</p>
      <button type="button" class="ui-btn main" onclick="openStartDm()"><i data-lucide="square-pen"></i>เริ่มแชทใหม่</button></div>`);
  initIcons();
}
window.resetChatToEmptyState = resetChatToEmptyState;

// Mobile & Desktop Chat Management
// ข้อความทีมเป็นหน้าหนึ่งใน <main> วางทับหน้าที่เปิดอยู่ ปิดเองเมื่อไปหน้าอื่น (ดู switchView)
function showTeamChat() {
  state.groupChat.isOpen = true;
  groupChatModal.classList.remove('hidden');
  document.body.classList.add('team-chat-open');
  if (window.location.hash !== '#messages') {
    history.replaceState(null, null, '#messages');
  }
  document.querySelectorAll('.nav-item.active, .mobile-nav-btn.active').forEach(el => el.classList.remove('active'));
  ['nav-messages', 'mobileMessagesBtn'].forEach(id => $(id)?.classList.add('active'));
  document.querySelectorAll('.chat-notification-toast').forEach(el => el.remove());
}

function openMobileChat() {
  showTeamChat();
  resetChatToEmptyState();
  loadChatList();
  loadUnreadCounts();
}
window.openMobileChat = openMobileChat;

function backToChatList() {
  openMobileChat();
}
window.backToChatList = backToChatList;

function closeMobileChat() {
  if (groupChatModal.classList.contains('hidden')) return;
  state.groupChat.isOpen = false;
  groupChatModal.classList.add('hidden');
  document.body.classList.remove('team-chat-open');
  ['nav-messages', 'mobileMessagesBtn'].forEach(id => $(id)?.classList.remove('active'));
  if (window.location.hash === '#messages' || window.location.hash === '#team-chat') {
    history.replaceState(null, null, '#' + (state.currentView || 'home'));
  }
  resetChatToEmptyState();
}
window.closeMobileChat = closeMobileChat;

document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  if (!state.groupChat?.isOpen) return;
  if (document.querySelector('.ui-modal:not(.hidden), #cmdPaletteOverlay:not(.hidden)')) return;
  closeMobileChat();
});

if (attachFileBtn) {
  attachFileBtn.onclick = () => {
    if (chatFileInput) chatFileInput.click();
  };
}

if (chatFileInput) {
  chatFileInput.onchange = (e) => {
    const files = Array.from(e.target.files);
    state.groupChat.pendingFiles = [...state.groupChat.pendingFiles, ...files];
    renderChatAttachmentPreview();
    e.target.value = '';
  };
}

if (sendGroupChatBtn) sendGroupChatBtn.onclick = sendUnifiedMessage;
if (groupChatInput) {
  groupChatInput.addEventListener('input', () => {
    if (!state.currentChat || !state.currentChat.id) return;
    if (groupChatInput.value.trim().length === 0) stopTypingSignal();
    else sendTypingSignal(state.currentChat.id, state.currentChat.type);
  });
  groupChatInput.addEventListener('blur', () => stopTypingSignal());
  groupChatInput.onkeydown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendUnifiedMessage();
    } else {
      // Send typing signal for unified chat
      if (state.currentChat) {
        sendTypingSignal(state.currentChat.id, state.currentChat.type);
      }
    }
  };
}
// ─── Chat Drag & Drop ────────────────────────
if (groupChatMessages) {
  const dropOverlay = $('chatDropOverlay');

  groupChatMessages.addEventListener('dragover', (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (dropOverlay) dropOverlay.classList.remove('hidden');
  });

  groupChatMessages.addEventListener('dragleave', (e) => {
    e.preventDefault();
    e.stopPropagation();
    // Only hide if we actually left the container
    if (e.relatedTarget === null || !groupChatMessages.contains(e.relatedTarget)) {
      if (dropOverlay) dropOverlay.classList.add('hidden');
    }
  });

  groupChatMessages.addEventListener('drop', (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (dropOverlay) dropOverlay.classList.add('hidden');

    const files = Array.from(e.dataTransfer.files);
    if (files.length > 0) {
      state.groupChat.pendingFiles = [...state.groupChat.pendingFiles, ...files];
      renderChatAttachmentPreview();
      toast(`เพิ่ม ${files.length} ไฟล์ลงในรายการรอส่งแล้ว`, 'info');
    }
  });
}

if (openCreateGroupModal) openCreateGroupModal.onclick = openCreateGroup;
if (confirmCreateGroup) confirmCreateGroup.onclick = handleCreateGroup;
if (openStartDmModal) openStartDmModal.onclick = openStartDm;
window.openStartDm = openStartDm;
if (addMemberBtn) addMemberBtn.onclick = openAddMemberModal;
if (confirmAddMember) confirmAddMember.onclick = handleAddMembers;
if (editGroupBtn) editGroupBtn.onclick = openEditGroupModal;

async function deleteGroup() {
  const { type, id, name } = state.currentChat || {};
  if (type !== 'room' || !id) return;
  if (!await showConfirm('ลบกลุ่ม', `ลบกลุ่ม "${name}" ใช่ไหม ข้อความทั้งหมดจะหายและกู้คืนไม่ได้`, { type: 'danger', confirmText: 'ลบกลุ่ม' })) return;
  try {
    const data = await apiFetch(`/api/groups/${id}`, { method: 'DELETE' });
    if (!data.ok) throw new Error(data.error || '');
    toast('ลบกลุ่มแล้ว', 'success');
    openMobileChat();
  } catch (e) {
    toast('ลบกลุ่มไม่สำเร็จ ' + e.message, 'error');
  }
}

const deleteGroupBtn = $('deleteGroupBtn');
if (deleteGroupBtn) deleteGroupBtn.onclick = deleteGroup;

const viewMembersBtn = $('viewMembersBtn');
if (viewMembersBtn) viewMembersBtn.onclick = openRoomMembersPanel;

async function openRoomMembersPanel() {
  const { type, id } = state.currentChat || {};
  if (type !== 'room' || !id) return;
  try {
    const { users = [] } = await apiFetch(`/api/chat/rooms/${id}/members`);
    openInfoModal(`สมาชิก ${users.length} คน`, users.map(m => `
      <div class="ui-row">
        <span class="ui-avatar">${chatAvatarHtml(m.avatar_url, 'dm', m.display_name || m.username)}</span><b class="grow">${escHtml(m.display_name || m.username)}</b>
        ${state.isAdmin ? `<button type="button" class="ui-icon" onclick="removeMemberFromRoom(${Number(id)}, '${_jsq(m.username)}', this.parentElement)" title="เอาออกจากกลุ่ม" aria-label="เอาออกจากกลุ่ม"><i data-lucide="user-minus"></i></button>` : ''}
      </div>`).join(''));
  } catch (e) {
    toast('โหลดสมาชิกไม่สำเร็จ ลองใหม่อีกครั้ง', 'error');
  }
}

async function removeMemberFromRoom(roomId, username, rowEl) {
  if (!await askFirst(`เอา ${username} ออกจากกลุ่มใช่ไหม`, 'เอาออก')) return;
  try {
    const data = await apiFetch(`/api/groups/${roomId}/members/${username}`, { method: 'DELETE' });
    if (!data.ok) throw new Error(data.error || '');
    rowEl.remove();
  } catch (e) {
    toast('เอาออกไม่สำเร็จ ' + e.message, 'error');
  }
}

if (confirmEditGroup) confirmEditGroup.onclick = handleEditGroup;

if (groupAvatarUpload) {
  groupAvatarUpload.onchange = (e) => {
    const file = e.target.files[0];
    if (file) {
      const reader = new FileReader();
      reader.onload = (ev) => {
        if (groupAvatarPreview) {
          groupAvatarPreview.innerHTML = `<img src="${ev.target.result}" class="w-full h-full object-cover">`;
        }
      };
      reader.readAsDataURL(file);
    }
  };
}

function openEditGroupModal() {
  if (state.currentChat?.type !== 'room') return;
  editGroupName.value = state.currentChat.name;
  groupAvatarUpload.value = '';
  groupAvatarPreview.innerHTML = chatAvatarHtml(state.currentChat.avatarUrl, 'room');
  editGroupModal.classList.remove('hidden');
  initIcons();
}

async function handleEditGroup() {
  if (state.currentChat?.type !== 'room') return;
  const name = editGroupName.value.trim();
  if (!name) return toast('ใส่ชื่อกลุ่มก่อน', 'error');
  confirmEditGroup.disabled = true;

  const formData = new FormData();
  formData.append('name', name);
  if (groupAvatarUpload.files[0]) formData.append('avatar', groupAvatarUpload.files[0]);
  try {
    const res = await fetch(`/api/groups/${state.currentChat.id}/profile`, { method: 'POST', body: formData });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error);
    editGroupModal.classList.add('hidden');
    loadChatList();
    state.currentChat.name = name;
    if (data.avatar_url) state.currentChat.avatarUrl = data.avatar_url;
    chatHeaderName.textContent = name;
    chatHeaderAvatar.innerHTML = chatAvatarHtml(state.currentChat.avatarUrl, 'room');
    initIcons();
  } catch (e) {
    toast('บันทึกไม่สำเร็จ ' + (e.message || ''), 'error');
  } finally {
    confirmEditGroup.disabled = false;
  }
}

async function init() {
  console.log("🚀 Initializing Application v" + UI_VERSION);
  initTheme();
  initIcons();

  const authed = await checkAuth();
  if (authed) {
    initSocket();
    _syncSocketPresence();
    checkCallButtonsVisibility();
    const _icParams = new URLSearchParams(window.location.search);
    const _icCaller = _icParams.get('incoming_call');
    if (_icCaller) {
      try {
        _icParams.delete('incoming_call');
        const _qs = _icParams.toString();
        history.replaceState({}, '', window.location.pathname + (_qs ? '?' + _qs : '') + window.location.hash);
      } catch (e) { }
      setTimeout(() => {
        if (!rtcState.pc && document.getElementById('incomingCallModal')?.classList.contains('hidden')) {
          startPrivateChat(_icCaller, userName(_icCaller));
        }
      }, 1500);
    }
  }
  checkServerVersion();

  if (authed) {
    await initAppContent();
    requestPushPermission();
    setTimeout(maybeShowPushBanner, 4000);

    // Init @mention autocomplete for always-visible text inputs
    if (postInput) initMentionInput('postInput');  // Social feed: all users
    if (groupChatInput) initMentionInput('groupChatInput', fetchChatContextUsers);  // Chat: room members only

    // ป้องกัน interval ซ้ำซ้อน — register เพียงครั้งเดียว
    if (!state._pollRegistered) {
      state._pollRegistered = true;
      state._chatPollRegistered = true;

      // Notification Polling (Polite 30s interval, skipped when tab is in background)
      loadNotifications();
      setInterval(() => {
        if (!document.hidden) loadNotifications();
      }, 30000);

      // Unified Chat Load & Polling (15s interval, skipped when tab is in background)
      loadChatList();
      loadUnreadCounts();
      setInterval(() => {
        if (document.hidden) return;
        loadUnreadCounts();
        if (state.groupChat.isOpen) {
          const isModalHidden = groupChatModal && groupChatModal.classList.contains('hidden');
          loadChatMessages(false, isModalHidden);
        }
      }, 15000);

      // Re-sync state cleanly on window focus instead of continuous 4s DOM-trashing polling
      window.addEventListener('focus', () => {
        const activeView = document.querySelector('.view:not(.hidden)');
        if (activeView && activeView.id === 'view-chat' && !state.sending) {
          loadHistory(true);
        }
        loadNotifications();
        loadUnreadCounts();
      });

      // Typing Status Polling (Only as fallback when Socket.IO is disconnected)
      setInterval(() => {
        if (!document.hidden && (!socket || !socket.connected)) {
          pollTypingStatus();
        }
      }, 15000);
    }

    // Listen for main chat typing
    if (msgInput) {
      msgInput.addEventListener('input', () => {
        sendTypingSignal('ai-assistant', 'dm');
      });
    }

    // ─── Chat Sidebar Filters & Search ───
    const sidebarSearchInput = $('chatSearchInput');
    if (sidebarSearchInput) {
      sidebarSearchInput.addEventListener('input', (e) => {
        state.sidebarSearch = e.target.value.toLowerCase();
        renderChatSidebar();
      });
    }

    // Fullscreen/Minimize Sidebar logic (Optional functionality enhancement)
    const fsSidebarBtn = $('fullscreenChatSidebar');
    if (fsSidebarBtn) {
      fsSidebarBtn.onclick = () => {
        const modal = $('groupChatModal');
        if (modal) {
          const isFull = modal.classList.contains('w-full');
          if (isFull) {
            modal.classList.remove('w-full', 'h-full', 'bottom-0', 'right-0');
            modal.classList.add('bottom-24', 'right-6', 'w-[800px]', 'h-[600px]');
            fsSidebarBtn.innerHTML = '<i data-lucide="maximize-2" class="w-4 h-4"></i>';
          } else {
            modal.classList.add('w-full', 'h-full', 'bottom-0', 'right-0');
            modal.classList.remove('bottom-24', 'right-6', 'w-[800px]', 'h-[600px]');
            fsSidebarBtn.innerHTML = '<i data-lucide="minimize-2" class="w-4 h-4"></i>';
          }
          initIcons();
        }
      };
    }
  }

  // Real-time Clock (always runs if element exists)
  if (realtimeClock) {
    setInterval(() => {
      const now = new Date();
      realtimeClock.textContent = now.toLocaleTimeString('th-TH', { hour12: false });
    }, 1000);
  }

  // Handle Google OAuth return
  const _urlParams = new URLSearchParams(window.location.search);
  if (_urlParams.has('google_connected') || _urlParams.has('google_cancelled') || _urlParams.has('google_error')) {
    history.replaceState({}, '', window.location.pathname + window.location.hash);

    // Explicitly hide login overlay in case it rendered before session sync
    const _loginOv = document.getElementById('loginOverlay');
    if (_loginOv) _loginOv.classList.add('hidden');

    // Ensure sidebar overlay is dismissed
    const _sbOverlay = document.getElementById('sidebarOverlay');
    if (_sbOverlay) {
      _sbOverlay.classList.remove('active');
      _sbOverlay.classList.add('hidden');
    }

    if (_urlParams.get('google_connected') === '1') {
      toast('เชื่อมต่อ Google สำเร็จ!', 'success');
      if (typeof loadGoogleDriveStatus === 'function') loadGoogleDriveStatus();
      if (window.location.hash === '#admin' || window.location.hash === '#org') {
        switchView('org');
        switchOrgTab('connect');
      }
    } else if (_urlParams.get('google_cancelled') === '1') {
      toast('ยกเลิกการเชื่อมต่อ Google แล้วค่ะ', 'info');
      if (typeof loadGoogleDriveStatus === 'function') loadGoogleDriveStatus();
    } else if (_urlParams.has('google_error')) {
      const gErr = _urlParams.get('google_error');
      let msg = 'เชื่อมต่อ Google ไม่สำเร็จ กรุณาลองใหม่อีกครั้ง';
      if (gErr === 'not_configured') msg = 'ระบบ Google OAuth ยังไม่ได้เปิดใช้งาน กรุณาติดต่อผู้ดูแลระบบค่ะ';
      else if (gErr === 'login_required') msg = 'กรุณาเข้าสู่ระบบก่อนเชื่อมต่อบัญชี Google ค่ะ';
      else if (gErr === 'oauth_start_failed') msg = 'ไม่สามารถเริ่มต้นการเชื่อมต่อ Google ได้ กรุณาลองใหม่อีกครั้งค่ะ';
      else if (gErr === 'invalid_state') msg = 'เซสชันการเชื่อมต่อหมดอายุ กรุณาลองใหม่อีกครั้งค่ะ';
      else if (gErr === 'callback_failed') msg = 'การยืนยันตัวตนกับ Google ล้มเหลว กรุณาลองใหม่อีกครั้งค่ะ';
      else if (gErr === 'admin_required') msg = 'เฉพาะ Admin เท่านั้นที่เชื่อมต่อ Google ระดับองค์กรได้ค่ะ';
      else if (gErr === 'upgrade_required') msg = 'การเชื่อมต่อ Google Sheets ต้องการ Plan Pro ขึ้นไปค่ะ';
      else if (gErr === 'oauth_denied') msg = 'การเชื่อมต่อถูกปฏิเสธโดย Google ค่ะ';
      toast(msg, 'error');
      if (typeof loadGoogleDriveStatus === 'function') loadGoogleDriveStatus();
    }
  }
}

// --- Notifications Logic (Badge + Sound Ping; list rendering is in loadNotifications below) ---

function _notifAppViewId(n) {
  const type = String(n?.type || '').toLowerCase();
  const title = String(n?.title || '');
  const link = String(n?.link || '').toLowerCase();
  if (type.includes('leave') || link.includes('#leave') || link.includes('#org-leave') || /คำขอลา|ลาหยุด|อนุมัติลา|ลาป่วย|ลากิจ|ลาพักร้อน/.test(title)) return 'leave';
  if (type.includes('attendance') || link.includes('#attendance') || /แก้ไขเวลา|ลงเวลา|เช็กอิน|เช็กเอาท์/.test(title)) return 'attendance';
  if (type.includes('salary_cert') || link.includes('#salary-cert') || /รับรองเงินเดือน/.test(title)) return 'salary-cert';
  if (type === 'kanban' || link.includes('#kanban') || /กระดานงาน|มอบหมายงาน|กำหนดส่งงาน|เสร็จสมบูรณ์|kanban/i.test(title)) return 'kanban';
  if (type.includes('expense') || type === 'invoice' || type === 'quotation' || link.includes('#dashboard') || /เบิกเงิน|โอนเงินคืน|ใบแจ้งหนี้|ใบเสนอราคา|รับชำระเงิน/.test(title)) return 'dashboard';
  if (type === 'crm' || link.includes('#crm') || /ติดตามลูกค้า|crm/i.test(title)) return 'crm';
  if (type === 'post' || type === 'comment' || type === 'like' || type === 'mention' || type === 'social' || link.includes('#feed') || /โพสต์ใหม่|ฟีด|ความคิดเห็น|ถูกใจ|แท็กคุณ|พูดถึงคุณ/.test(title)) return 'feed';
  if (type === 'wiki' || link.includes('#kb') || link.includes('#wiki') || title.includes('คลังความรู้')) return 'kb';
  if (type === 'member' || type === 'role' || link.includes('#org') || /สมาชิกใหม่|เปลี่ยนแปลงสิทธิ์|ตำแหน่ง/.test(title)) return 'org';
  return null;
}

function _setTileBadge(tileId, count) {
  const tile = document.getElementById(tileId);
  if (!tile) return;
  let b = tile.querySelector(':scope > .mm-badge');
  if (count > 0) {
    if (!b) {
      b = document.createElement('span');
      b.className = 'mm-badge';
      b.setAttribute('aria-hidden', 'true');
      tile.appendChild(b);
    }
    b.textContent = count > 99 ? '99+' : String(count);
    b.classList.remove('hidden');
  } else if (b) {
    b.classList.add('hidden');
  }
}

function _applyNotifCountToBadges(unreadCount, perAppCounts = null) {
  const displayCount = unreadCount > 99 ? '99+' : String(unreadCount);
  const ids = ['navNotifBadge', 'mobileNotifBadge', 'homeNotifBadge', 'mobileHeaderNotifBadge'];
  ids.forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    if (unreadCount > 0) {
      el.textContent = displayCount;
      el.classList.remove('hidden');
    } else {
      el.classList.add('hidden');
    }
  });
  _setTileBadge('nav-notifications-mobile', unreadCount);
  if (perAppCounts) {
    const appTileMap = {
      leave: 'nav-leave-mobile',
      attendance: 'nav-attendance-mobile',
      'salary-cert': 'nav-salary-cert-mobile',
      kanban: 'nav-kanban-mobile',
      dashboard: 'nav-dashboard-mobile',
      crm: 'nav-crm-mobile',
      feed: 'nav-feed-mobile',
      kb: 'nav-kb-mobile',
      org: 'nav-org-mobile',
    };
    Object.entries(appTileMap).forEach(([view, tileId]) => {
      _setTileBadge(tileId, perAppCounts[view] || 0);
    });
  }
}

function updateNotifBadge(notifs) {
  const unreadItems = (notifs || []).filter(n => !n.is_read);
  const unreadCount = unreadItems.length;
  if (typeof window._prevNotifUnreadCount === 'number' && unreadCount > window._prevNotifUnreadCount) {
    if (Date.now() - (window._lastSocketMsgPingAt || 0) > 2500) {
      window.soundEngine?.playMessagePing?.();
    }
  }
  window._prevNotifUnreadCount = unreadCount;
  state.notifUnread = unreadCount;

  const perApp = {};
  unreadItems.forEach(n => {
    const v = _notifAppViewId(n);
    if (v) perApp[v] = (perApp[v] || 0) + 1;
  });
  _applyNotifCountToBadges(unreadCount, perApp);
}

function formatTimeAgo(timestamp) {
  const now = new Date();
  const then = new Date(timestamp);
  const diff = Math.floor((now - then) / 1000);

  if (diff < 60) return "Just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return then.toLocaleDateString();
}

const markAllReadBtn = document.getElementById("markAllReadBtn");
if (markAllReadBtn) markAllReadBtn.onclick = markAllNotificationsRead;

// Trigger init
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}

function toggleSummary(pid) {
  const p = state.feedPosts.find(x => x.id === pid);
  if (p) {
    p.hideSummary = !p.hideSummary;
    renderPosts(state.feedPosts);
  }
}

// 🏠 Home Dashboard AI Feed
async function renderHomeDashboard() {
  const nameSpan = $('dash-user-name');
  if (nameSpan && state.user) nameSpan.textContent = state.user.display_name || state.user.username;

  const greetTextEl = $('dashGreetingText');
  if (greetTextEl) {
    const hour = new Date().getHours();
    if (hour >= 5 && hour < 12) greetTextEl.textContent = 'สวัสดียามเช้า';
    else if (hour >= 12 && hour < 17) greetTextEl.textContent = 'สวัสดียามบ่าย';
    else if (hour >= 17 && hour < 21) greetTextEl.textContent = 'สวัสดียามเย็น';
    else greetTextEl.textContent = 'สวัสดียามค่ำ';
  }

  const content = $('home-digest-content');
  if (content) {
    try {
      // เดิมเรียก /api/summary ที่ไม่มีอยู่จริง (404 ทุกครั้ง) → ใช้ briefing ที่มีจริง
      const _b = await apiGetCached('/api/dashboard/briefing');
      const sumData = { summary: _b && _b.ok ? _b.briefing : '' };
      if (sumData && sumData.summary) {
        content.innerHTML = markdownToHtml(sumData.summary);
      } else {
        content.innerHTML = '<p class="italic text-surface-400">ยังไม่มีข้อมูลสรุปใหม่สำหรับวันนี้ ลองอัปโหลดไฟล์เพิ่มในคลังความรู้สิ!</p>';
      }
    } catch (e) {
      content.innerHTML = '<p class="text-xs text-red-500">โหลดสรุปไม่สำเร็จ</p>';
    }
  }

  // Load stats
  try {
    const schedules = await apiFetch('/api/schedules');
    const activeTasks = (schedules.schedules || schedules.items || []).filter(t => t.status === 'todo' || t.status === 'in_progress');
    const countEl = $('dash-kanban-count');
    if (countEl) countEl.innerHTML = `${activeTasks.length} <span class="text-sm font-medium text-surface-500">งาน</span>`;
  } catch (e) { }

  initIcons();
}

// 🎙️ AI Voice Feedback
// Version 9809 speak() function removed in favor of Unified Engine at 3546

// 📄 AI Smart Scan (OCR/Summarize)
async function scanFileWithAI(fileId) {
  toast('กำลังส่งคำสั่งสแกนไฟล์ไปยัง AI...', 'info');
  showView('chat');

  // Set tab to AI
  const tabBtn = document.querySelector('.chat-tab-btn[data-tab="ai"]');
  if (tabBtn) tabBtn.click();

  const msg = `ช่วยสรุปเนื้อหาและดึงข้อมูลสำคัญจากไฟล์ ID: ${fileId} ออกมาที สรุปเป็นหัวข้อสั้นๆ เข้าใจง่าย`;
  setTimeout(() => {
    sendMessage(msg);
  }, 500);
}

// ─── PWA Install Logic ──────────────────────
let deferredPrompt;
const installBtn = document.getElementById('installAppBtn');
const pwaSection = document.getElementById('pwaInstallSection');

window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  deferredPrompt = e;
  if (pwaSection) pwaSection.classList.remove('hidden');
});

if (installBtn) {
  installBtn.addEventListener('click', (e) => {
    if (!deferredPrompt) {
      // If prompt is not available (e.g., iOS or Already Installed or not HTTPS)
      const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent) && !window.MSStream;
      if (isIOS) {
        toast('สำหรับ iPhone: กดปุ่ม "แชร์" (Share) แล้วเลือก "เพิ่มลงหน้าจอโฮม" (Add to Home Screen)', 'info');
      } else {
        toast('กรุณากดปุ่ม 3 จุดที่มุมบราวเซอร์ แล้วเลือก "ติดตั้งแอป" หรือ "เพิ่มลงหน้าจอโฮม"', 'info');
      }
      return;
    }
    deferredPrompt.prompt();
    deferredPrompt.userChoice.then((choiceResult) => {
      if (choiceResult.outcome === 'accepted') {
        console.log('User accepted the A2HS prompt');
      }
      deferredPrompt = null;
      if (pwaSection) pwaSection.classList.add('hidden');
    });
  });
}

window.addEventListener('appinstalled', (event) => {
  toast('ติดตั้งแอปสำเร็จ!', 'success');
});

// ✅ Explicitly call on init
setTimeout(initSystemNotifications, 2000);

function urlBase64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - base64String.length % 4) % 4);
  const base64 = (base64String + padding)
    .replace(/\-/g, '+')
    .replace(/_/g, '/');
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; ++i) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

// ─── Browser System Notification Bridge ──────
async function initSystemNotifications() {
  const btn = $('requestNotifBtn'), testBtn = $('testNotifBtn'), statusText = $('notifStatusText');
  if (!('Notification' in window)) {
    statusText.textContent = 'เบราว์เซอร์นี้ส่งแจ้งเตือนไม่ได้';
    btn.classList.add('hidden');
    return;
  }

  const updateUI = () => {
    const on = Notification.permission === 'granted';
    statusText.textContent = on ? 'เปิดอยู่' : Notification.permission === 'denied' ? 'เบราว์เซอร์ปิดกั้นไว้ เปิดได้ที่ไอคอนหน้าที่อยู่เว็บ' : 'ปิดอยู่';
    btn.classList.toggle('hidden', on);
    testBtn.classList.toggle('hidden', !on);
  };
  updateUI();
  if (Notification.permission === 'granted') subscribeUserToPush();

  btn.onclick = async () => {
    const permission = await Notification.requestPermission();
    updateUI();
    if (permission === 'granted') subscribeUserToPush();
    else if (!isSecureContext) toast('เปิดแจ้งเตือนได้เฉพาะเว็บที่เป็น HTTPS', 'error');
  };
  testBtn.onclick = () => showSystemNotification('OrgChat', 'แจ้งเตือนใช้งานได้แล้ว');
}

function showSystemNotification(title, body, url = '/') {
  if (Notification.permission !== 'granted') return;

  // We primarily use the Service Worker to show notifications 
  // because it's the only way they appear reliably when the app is in background/closed
  if (navigator.serviceWorker && navigator.serviceWorker.ready) {
    navigator.serviceWorker.ready.then(registration => {
      registration.showNotification(title, {
        body: body,
        icon: '/static/icon-192.png',
        badge: '/static/icon-192.png',
        vibrate: [200, 100, 200],
        tag: 'orgchat-msg-' + Date.now(), // Unique tag to ensure multiple notifications show
        renotify: true,
        requireInteraction: false, // Don't block the screen forever
        data: { url: url }
      });
    });
  } else {
    // Fallback if SW is not ready
    try {
      new Notification(title, {
        body: body,
        icon: '/static/icon-192.png',
        tag: 'orgchat-fallback'
      });
    } catch (e) {
      console.warn("Notification API failed:", e);
    }
  }
}

// Ensure init runs on load
document.addEventListener('DOMContentLoaded', initSystemNotifications);


// Integrate with the main toast function to show system notifications as well
const originalToast = window.toast;
window.toast = function (msg, type = 'info') {
  if (typeof originalToast === 'function') {
    originalToast(msg, type);
  }
  // Send to system notification if app is hidden (user is in another app or screen locked)
  if (document.visibilityState === 'hidden' && Notification.permission === 'granted') {
    showSystemNotification('OrgChat Update', msg);
  }
};

// ─── Real-time, Theme & AI Features ──────────────────

async function extractActionItems(messageId) {
  const text = state.groupChat.messages.find(m => m.id === messageId)?.text;
  try {
    const data = await apiFetch('/api/ai/extract-tasks', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) });
    if (!data.ok || !data.tasks.length) { toast('ไม่พบงานในข้อความนี้', 'info'); return; }
    openAddModal();
    scheduleCatInput.value = 'Task';
    scheduleTitleInput.value = data.tasks[0].title;
    scheduleDescInput.value = data.tasks.map(t => [t.title, t.description].filter(Boolean).join(': ')).join('\n');
  } catch (e) {
    toast('หางานในข้อความไม่สำเร็จ ลองใหม่อีกครั้ง', 'error');
  }
}

async function renderLinkPreview(url, messageId) {
  try {
    const data = await (await fetch(`/api/link-preview?url=${encodeURIComponent(url)}`)).json();
    const box = $(`preview-${messageId}`);
    if (!data.ok || !box) return;
    box.innerHTML = `
      <a class="fd-link" href="${_safeUrl(data.url)}" target="_blank" rel="noopener">
        ${data.image ? `<span><img src="${_safeUrl(data.image)}" alt="" onerror="this.parentElement.remove()"></span>` : ''}
        <span class="grow"><b>${escHtml(data.title || url)}</b><small>${escHtml(new URL(data.url).hostname)}</small></span>
      </a>`;
  } catch (e) { }
}

// Initializations on load
document.addEventListener('DOMContentLoaded', () => {
  updateTheme();
  initSocket();
  checkCallButtonsVisibility();
});

// ══════════════════════════════════════════════════
// 📞 WebRTC — Old system removed. See "WebRTC Call Engine" section below (~line 10360+)
// ══════════════════════════════════════════════════

// Show call buttons only in DM mode
function checkCallButtonsVisibility() {
  if (!voiceCallBtn || !videoCallBtn) return;
  if (state.currentChat.type === 'dm' && state.currentChat.id !== 'ai-assistant') {
    voiceCallBtn.classList.remove('hidden');
    videoCallBtn.classList.remove('hidden');
  } else {
    voiceCallBtn.classList.add('hidden');
    videoCallBtn.classList.add('hidden');
  }
}

// Call function inside openDM or when chat view updates
const _originalOpenDm = window.openDm;
if (typeof openDm !== 'undefined') {
  window.openDm = function (...args) {
    _originalOpenDm.apply(this, args);
    setTimeout(checkCallButtonsVisibility, 100);
  };
}


document.addEventListener('DOMContentLoaded', () => {
  // Initialize call button visibility when DOM is ready
  checkCallButtonsVisibility();
});

// Helper for relative time

// Helper to escape HTML
function escHtml(str) {
  if (!str) return '';
  return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// ใส่ค่าลงใน onclick="fn('...')" อย่างปลอดภัย: escape เป็นสตริง JS ก่อน (\ ' ขึ้นบรรทัด) แล้วค่อย escape เป็น HTML attribute
// (ลำดับสำคัญ: ถ้า escape HTML อย่างเดียว เบราว์เซอร์จะแปลง &#39; กลับเป็น ' ก่อนรัน JS แล้วหลุดออกจากสตริง)
// URL ที่ปลอดภัยสำหรับใส่ใน src/href/onclick: อนุญาตเฉพาะ http(s)://, พาธในเว็บ (/...), blob:, รูป data: base64 — อย่างอื่น (เช่น javascript:) ถูกทิ้ง
// และเข้ารหัสอักขระที่หลุดออกจาก attribute ได้ (" ' < > ` \ ช่องว่าง)
function _safeUrl(u) {
  const s = String(u == null ? '' : u).trim();
  if (!/^(https?:\/\/|\/(?!\/)|blob:|data:image\/(png|jpe?g|gif|webp);base64,)/i.test(s)) return '';
  return s.replace(/["'<>`\\\s]/g, c => '%' + c.charCodeAt(0).toString(16).toUpperCase().padStart(2, '0'));
}

// ตัวอักษรแรกของชื่อสำหรับรูปวงกลม: ข้ามคำนำหน้าและสระนำ (เ แ โ ใ ไ) ให้ได้พยัญชนะต้น
function nameInitial(name) {
  const s = String(name || '').trim().replace(/^(คุณ|นางสาว|นาง|นาย|ดร\.|ทพ\.|นพ\.)\s*/, '').replace(/^[เแโใไ]/, '');
  return s ? s[0].toUpperCase() : '?';
}
// ข้างในรูปวงกลม: รูปถ้ามี ไม่มีก็ใช้ตัวอักษรแรกของชื่อ
function faceHtml(url, name) {
  return _safeUrl(url) ? `<img src="${_safeUrl(url)}" alt="">` : escHtml(nameInitial(name));
}

function _jsq(v) {
  const s = String(v == null ? '' : v).replace(/\\/g, '\\\\').replace(/'/g, "\\'").replace(/\r?\n/g, ' ').replace(/<\/(script)/gi, '<\\/$1');
  return escHtml(s);
}


// ─── NOTIFICATIONS MODULE (Hallmark Anti-AI-Slop Revamp) ───────────────────
let _notifCache = [];
let _activeNotifFilter = 'all';

function getNotifMeta(n) {
  const type = (n.type || '').toLowerCase();
  const title = n.title || '';
  const [category, icon] =
    type.includes('leave') || /คำขอลา|ลาหยุด|อนุมัติลา|ลาป่วย|ลากิจ|ลาพักร้อน/.test(title) ? ['requests', 'umbrella']
      : type.includes('expense') || /เบิกเงิน|โอนเงินคืน/.test(title) ? ['requests', 'wallet']
      : type.includes('attendance') || /แก้ไขเวลา|ลงเวลา|เช็กอิน|เช็กเอาท์/.test(title) ? ['requests', 'clock']
      : type.includes('salary_cert') || /รับรองเงินเดือน/.test(title) ? ['requests', 'badge-check']
      : type === 'kanban' || /กระดานงาน|มอบหมายงาน|กำหนดส่งงาน|เสร็จสมบูรณ์|kanban/i.test(title) ? ['work', 'square-kanban']
      : type === 'calendar' || /กำหนดการ|กิจกรรมใหม่/.test(title) ? ['work', 'calendar']
      : type === 'invoice' || type === 'quotation' || /ใบแจ้งหนี้|ใบเสนอราคา|รับชำระเงิน/.test(title) ? ['work', 'receipt']
      : type === 'crm' || /ติดตามลูกค้า|crm/i.test(title) ? ['work', 'contact']
      : type === 'post' || /โพสต์ใหม่|ฟีด/.test(title) ? ['feed', 'newspaper']
      : type === 'comment' || /ความคิดเห็น|ตอบกลับ/.test(title) ? ['feed', 'message-circle']
      : type === 'like' || /ถูกใจ|ความรู้สึก/.test(title) ? ['feed', 'thumbs-up']
      : type === 'mention' || /แท็กคุณ|พูดถึงคุณ|mention/i.test(title) ? ['feed', 'at-sign']
      : type === 'social' ? ['feed', 'newspaper']
      : type === 'member' || /สมาชิกใหม่/.test(title) ? ['system', 'user-plus']
      : type === 'role' || /เปลี่ยนแปลงสิทธิ์|ตำแหน่ง/.test(title) ? ['system', 'shield']
      : type === 'broadcast' || title.includes('ประกาศ') ? ['system', 'megaphone']
      : type === 'wiki' || title.includes('คลังความรู้') ? ['system', 'book-open']
      : ['system', 'bell'];
  return { category, icon };
}

function setNotificationFilter(filterKey) {
  _activeNotifFilter = filterKey;
  document.querySelectorAll('#notifFilterBar button').forEach(btn => btn.classList.toggle('active', btn.dataset.filter === filterKey));
  renderNotificationsList();
}

function renderNotificationsList() {
  const container = $('notificationsContainer');
  if (!container) return;

  const notifs = _notifCache || [];
  const unread = notifs.filter(n => !n.is_read).length;
  $('pillCountUnread').textContent = unread || '';
  $('notifReadAllBtn').classList.toggle('hidden', !unread);
  $('notifClearBtn').classList.toggle('hidden', !notifs.length);

  const shown = notifs.filter(n => _activeNotifFilter === 'all' || (_activeNotifFilter === 'unread' ? !n.is_read : getNotifMeta(n).category === _activeNotifFilter));
  if (!shown.length) {
    container.innerHTML = `<p class="ui-empty">${_activeNotifFilter === 'unread' ? 'อ่านครบแล้ว' : 'ยังไม่มีการแจ้งเตือน'}</p>`;
    return;
  }

  const today = new Date().setHours(0, 0, 0, 0);
  const dayOf = n => {
    const t = serverDate(n.timestamp).getTime() || 0;
    return t >= today ? 'วันนี้' : t >= today - 86400000 ? 'เมื่อวาน' : 'ก่อนหน้านี้';
  };
  container.innerHTML = ['วันนี้', 'เมื่อวาน', 'ก่อนหน้านี้'].map(day => {
    const items = shown.filter(n => dayOf(n) === day);
    return items.length && `
      <section class="ui-card">
        <header><h2>${day}</h2></header>
        ${items.map(n => `
        <div class="ui-row ${n.is_read ? 'read' : ''}">
          <i data-lucide="${getNotifMeta(n).icon}"></i>
          <button type="button" class="grow" onclick="handleNotificationClick(${n.id}, '${_jsq(n.link)}', ${n.is_read})"><b>${escHtml(n.title)}</b><span>${escHtml(n.message)}</span><small>${formatRelativeTime(n.timestamp)}</small></button>
          ${n.is_read
            ? `<button type="button" class="ui-icon" onclick="deleteNotificationSingle(${n.id})" title="ลบ" aria-label="ลบการแจ้งเตือน"><i data-lucide="x"></i></button>`
            : `<button type="button" class="ui-icon" onclick="markNotificationRead(${n.id})" title="อ่านแล้ว" aria-label="ทำเป็นอ่านแล้ว"><i data-lucide="check"></i></button>`}
        </div>`).join('')}
      </section>`;
  }).filter(Boolean).join('');
  initIcons();
}

async function loadNotifications() {
  const container = $('notificationsContainer');
  if (!container && !$('notificationsList')) return;

  try {
    const res = await apiFetch('/api/notifications');
    _notifCache = res.notifications || [];

    updateNotifBadge(_notifCache);
    renderNotificationsList();
  } catch (err) {
    if (err && (err.status === 401 || (err.message && err.message.toLowerCase().includes('unauthorized')))) {
      return;
    }
    console.error('Error load notifications:', err);
    if (container) {
      container.innerHTML = '<p class="text-red-500 text-sm text-center py-4 font-medium">ไม่สามารถดึงข้อมูลการแจ้งเตือนได้</p>';
    }
  }
}

async function handleNotificationClick(id, link, isRead) {
  if (!isRead) await markNotificationRead(id, true);
  if (link && link !== 'None' && link !== 'undefined') {
    if (link.startsWith('#')) {
      window.location.hash = link;
    } else if (link.startsWith('/')) {
      window.location.href = link;
    } else {
      window.open(link, '_blank');
    }
  }
}

async function markNotificationRead(id, reload = true) {
  try {
    await apiFetch(`/api/notifications/${id}/read`, { method: 'POST' });
    const item = _notifCache.find(n => n.id === id);
    if (item) item.is_read = 1;
    if (typeof updateNotifBadge === 'function') updateNotifBadge(_notifCache);
    if (reload) renderNotificationsList();
  } catch (e) {
    console.error(e);
  }
}

async function readAllNotifications() {
  try {
    await apiFetch('/api/notifications/read_all', { method: 'POST' });
    _notifCache.forEach(n => n.is_read = 1);
    if (typeof updateNotifBadge === 'function') updateNotifBadge(_notifCache);
    renderNotificationsList();
  } catch (e) {
    console.error(e);
  }
}

async function deleteNotificationSingle(id) {
  try {
    await apiFetch(`/api/notifications/${id}`, { method: 'DELETE' });
    _notifCache = _notifCache.filter(n => n.id !== id);
    if (typeof updateNotifBadge === 'function') updateNotifBadge(_notifCache);
    renderNotificationsList();
  } catch (e) {
    console.error(e);
  }
}

async function clearAllNotifications() {
  if (!await askFirst('ลบการแจ้งเตือนทั้งหมดใช่ไหม')) return;
  try {
    await apiFetch('/api/notifications/delete_all', { method: 'DELETE' });
    _notifCache = [];
    if (typeof updateNotifBadge === 'function') updateNotifBadge(_notifCache);
    renderNotificationsList();
  } catch (e) {
    console.error(e);
  }
}

// 🎙️ VOICE MESSAGE & AUDIO PLAYER LOGIC
let mediaRecorder;
let audioChunks = [];
let recordingInterval;
let recordingStartTime;
let audioContext;
let analyser;
let dataArray;
let animationId;

// ── RECORDING LOGIC ──────────────────────────────────────────
window.toggleRecording = async function () {
  console.log('Toggle recording called, state:', mediaRecorder ? mediaRecorder.state : 'idle');
  if (mediaRecorder && mediaRecorder.state === 'recording') {
    stopVoiceRecording();
  } else {
    startVoiceRecording();
  }
};

async function startVoiceRecording() {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });

    // Setup Web Audio for Visualizer
    audioContext = new (window.AudioContext || window.webkitAudioContext)();
    const source = audioContext.createMediaStreamSource(stream);
    analyser = audioContext.createAnalyser();
    analyser.fftSize = 64; // Smaller FFT for simple wave
    source.connect(analyser);
    dataArray = new Uint8Array(analyser.frequencyBinCount);

    mediaRecorder = new MediaRecorder(stream);
    audioChunks = [];

    mediaRecorder.ondataavailable = (e) => {
      if (e.data.size > 0) audioChunks.push(e.data);
    };

    mediaRecorder.onstop = async () => {
      const audioBlob = new Blob(audioChunks, { type: 'audio/webm' });
      const file = new File([audioBlob], `voice_${Date.now()}.webm`, { type: 'audio/webm' });
      state.groupChat.pendingFiles.push(file);
      renderChatAttachmentPreview();
    };

    mediaRecorder.start();
    recordingStartTime = Date.now();

    // UI Updates
    const recUI = document.getElementById('recordingUI');
    const inputMain = document.getElementById('groupChatInput');
    if (recUI) recUI.classList.remove('hidden');
    if (inputMain) inputMain.classList.add('hidden');

    recordingInterval = setInterval(updateRecordingTimer, 100);
    drawRecordingWave();
  } catch (err) {
    console.error('Recording error:', err);
    toast('ไม่สามารถเข้าถึงไมโครโฟนได้', 'error');
  }
}

function drawRecordingWave() {
  const canvas = document.getElementById('recordingVisualizer');
  if (!canvas || !analyser) return;
  const ctx = canvas.getContext('2d');

  const draw = () => {
    if (!mediaRecorder || mediaRecorder.state !== 'recording') return;
    animationId = requestAnimationFrame(draw);

    analyser.getByteFrequencyData(dataArray);

    ctx.clearRect(0, 0, canvas.width, canvas.height);

    const barWidth = 3;
    const gap = 2;
    const barCount = Math.floor(canvas.width / (barWidth + gap));

    ctx.fillStyle = '#2563eb'; // Brand Color

    for (let i = 0; i < barCount; i++) {
      // Use middle frequencies for a more "voice-like" feel
      const freqIndex = Math.floor(i * (dataArray.length / barCount));
      const val = dataArray[freqIndex] || 0;
      const percent = val / 255;
      const height = Math.max(2, canvas.height * percent);
      const y = (canvas.height - height) / 2;

      // Draw rounded rectangle
      ctx.beginPath();
      ctx.roundRect(i * (barWidth + gap), y, barWidth, height, 1.5);
      ctx.fill();
    }
  };
  draw();
}

function stopVoiceRecording() {
  if (mediaRecorder && mediaRecorder.state === 'recording') {
    mediaRecorder.stop();
    mediaRecorder.stream.getTracks().forEach(track => track.stop());
  }
  if (audioContext) {
    audioContext.close();
    audioContext = null;
  }
  cancelAnimationFrame(animationId);
  clearInterval(recordingInterval);

  const recUI = document.getElementById('recordingUI');
  const inputMain = document.getElementById('groupChatInput');
  if (recUI) recUI.classList.add('hidden');
  if (inputMain) inputMain.classList.remove('hidden');
}

function updateRecordingTimer() {
  const timer = document.getElementById('recordingTimer');
  if (!timer) return;
  const elapsed = Date.now() - recordingStartTime;
  const seconds = Math.floor(elapsed / 1000);
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  timer.textContent = `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
}

window.cancelVoiceRecording = function () {
  if (mediaRecorder && mediaRecorder.state === 'recording') {
    mediaRecorder.onstop = null; // Prevent file creation
    mediaRecorder.stop();
    mediaRecorder.stream.getTracks().forEach(track => track.stop());
  }
  if (audioContext) {
    audioContext.close();
    audioContext = null;
  }
  cancelAnimationFrame(animationId);
  clearInterval(recordingInterval);
  audioChunks = [];

  const recUI = document.getElementById('recordingUI');
  const inputMain = document.getElementById('groupChatInput');
  if (recUI) recUI.classList.add('hidden');
  if (inputMain) inputMain.classList.remove('hidden');
  toast('ยกเลิกการบันทึกแล้ว', 'info');
};

// 🪐 GLOBAL EVENT DELEGATION FOR VOICE MESSAGING
document.addEventListener('click', (e) => {
  const vBtn = e.target.closest('#groupVoiceBtn');
  if (vBtn) {
    e.preventDefault();
    console.log('Voice button clicked via delegation');
    if (typeof window.toggleRecording === 'function') window.toggleRecording();
    return;
  }

  // Cancel recording button
  const cBtn = e.target.closest('#cancelRecordingBtn');
  if (cBtn) {
    e.preventDefault();
    if (typeof window.cancelVoiceRecording === 'function') window.cancelVoiceRecording();
    return;
  }
});

// Ensure functions are definitely available globally
window.startVoiceRecording = startVoiceRecording;
window.stopVoiceRecording = stopVoiceRecording;
window.updateRecordingTimer = updateRecordingTimer;

// 🎨 WHITEBOARD IMPLEMENTATION (Real-time Collaborative + Shapes)
let wbCanvas, wbCtx, wbOverlay, wbOverlayCtx;
let wbInitialized = false;
let isDrawing = false;
let startX = 0, startY = 0, lastX = 0, lastY = 0;
// ธีมจริงที่แสดงอยู่ (state.theme อาจเป็น 'auto' ตามระบบ จึงดูจากคลาส .dark ที่ใช้งานจริง)
function wbIsDark() { return document.documentElement.classList.contains('dark') || (state.theme === 'auto' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches); }
let wbColor = 'auto'; // 'auto' = สีหมึกที่ตัดกับพื้นตามธีม (ดำบนพื้นสว่าง / ขาวบนพื้นมืด)
let wbBrushSize = 3;
let wbTool = 'pencil';
let wbCursors = {}; // { username: { x, y, color } }

function initWhiteboard() {
  if (wbInitialized) {
    resizeWhiteboard();
    if (socket) socket.emit('join_whiteboard');
    return;
  }

  wbCanvas = $('whiteboardCanvas');
  wbOverlay = $('whiteboardOverlay');
  if (!wbCanvas || !wbOverlay) return;

  wbCtx = wbCanvas.getContext('2d');
  wbOverlayCtx = wbOverlay.getContext('2d');

  setTimeout(resizeWhiteboard, 50);
  window.addEventListener('resize', resizeWhiteboard);

  const getPos = (e) => {
    const rect = wbOverlay.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    return [x, y];
  };

  const onDown = (e) => {
    isDrawing = true;
    [startX, startY] = getPos(e);
    [lastX, lastY] = [startX, startY];
  };

  const onMove = (e) => {
    const [x, y] = getPos(e);

    // Broadcast cursor position (throttled + normalized)
    if (socket && (!window._lastCursorSync || Date.now() - window._lastCursorSync > 50)) {
      socket.emit('whiteboard_cursor', {
        x: x / wbCanvas.width,
        y: y / wbCanvas.height,
        color: wbColor
      });
      window._lastCursorSync = Date.now();
    }

    if (!isDrawing) return;
    const color = wbTool === 'eraser' ? 'eraser' : wbColor;

    if (wbTool === 'pencil' || wbTool === 'eraser') {
      renderShape(wbCtx, 'line', lastX, lastY, x, y, color, wbBrushSize);
      if (socket) {
        socket.emit('draw', {
          type: 'line',
          x0: lastX / wbCanvas.width, y0: lastY / wbCanvas.height,
          x1: x / wbCanvas.width, y1: y / wbCanvas.height,
          color, size: wbBrushSize
        });
      }
      [lastX, lastY] = [x, y];
    } else {
      drawCursors(); // Draw cursors first
      renderShape(wbOverlayCtx, wbTool, startX, startY, x, y, color, wbBrushSize);
    }
  };

  const onUp = (e) => {
    if (!isDrawing) return;
    isDrawing = false;

    const [x, y] = getPos(e);

    if (wbTool === 'text') {
      openNameModal('เพิ่มข้อความบนกระดาน', 'ข้อความ', '', text => {
        renderShape(wbCtx, 'text', x, y, 0, 0, wbColor, wbBrushSize, text);
        if (socket) {
          socket.emit('draw', {
            type: 'text',
            x0: x / wbCanvas.width, y0: y / wbCanvas.height,
            x1: 0, y1: 0,
            color: wbColor, size: wbBrushSize, text: text
          });
        }
      }, { ok: 'เพิ่ม' });
      drawCursors();
      return;
    }

    if (wbTool !== 'pencil' && wbTool !== 'eraser') {
      renderShape(wbCtx, wbTool, startX, startY, x, y, wbColor, wbBrushSize);
      drawCursors(); // Clear preview and redraw cursors
      if (socket) {
        socket.emit('draw', {
          type: wbTool,
          x0: startX / wbCanvas.width, y0: startY / wbCanvas.height,
          x1: x / wbCanvas.width, y1: y / wbCanvas.height,
          color: wbColor, size: wbBrushSize
        });
      }
    }
  };

  wbOverlay.addEventListener('mousedown', onDown);
  wbOverlay.addEventListener('mousemove', onMove);
  wbOverlay.addEventListener('mouseup', onUp);
  wbOverlay.addEventListener('mouseout', () => {
    isDrawing = false;
    if (wbOverlayCtx) wbOverlayCtx.clearRect(0, 0, wbOverlay.width, wbOverlay.height);
  });

  wbOverlay.addEventListener('touchstart', (e) => { e.preventDefault(); onDown(e.touches[0]); }, { passive: false });
  wbOverlay.addEventListener('touchmove', (e) => { e.preventDefault(); onMove(e.touches[0]); }, { passive: false });
  wbOverlay.addEventListener('touchend', (e) => { e.preventDefault(); onUp(e.changedTouches[0] || e.touches[0]); }, { passive: false });

  const sizeInput = $('brushSize');
  if (sizeInput) {
    sizeInput.oninput = (e) => {
      wbBrushSize = e.target.value;
    };
  }

  if (socket) {
    socket.emit('join_whiteboard');

    socket.off('wb_cursor_update');
    socket.on('wb_cursor_update', (data) => {
      if (data.username === state.user) return;
      wbCursors[data.username] = {
        x: data.x,
        y: data.y,
        color: data.color,
        lastUpdate: Date.now()
      };
      drawCursors();
    });

    socket.off('draw_update');
    socket.on('draw_update', (data) => {
      console.log("Remote draw:", data);
      renderShape(wbCtx, data.type,
        data.x0 * wbCanvas.width, data.y0 * wbCanvas.height,
        data.x1 * wbCanvas.width, data.y1 * wbCanvas.height,
        data.color, data.size, data.text);
    });
    socket.off('whiteboard_cleared');
    socket.on('whiteboard_cleared', () => {
      console.log("Remote clear");
      clearWhiteboardLocal(false);
    });
  }

  wbInitialized = true;
  lucide.createIcons();

  // Cleanup old cursors
  setInterval(() => {
    const now = Date.now();
    let changed = false;
    for (const user in wbCursors) {
      if (now - wbCursors[user].lastUpdate > 3000) {
        delete wbCursors[user];
        changed = true;
      }
    }
    if (changed) drawCursors();
  }, 1000);
}

function drawCursors() {
  if (!wbOverlayCtx || !wbCanvas) return;
  wbOverlayCtx.clearRect(0, 0, wbOverlay.width, wbOverlay.height);

  for (const user in wbCursors) {
    const c = wbCursors[user];
    const x = c.x * wbCanvas.width;
    const y = c.y * wbCanvas.height;

    wbOverlayCtx.fillStyle = (c.color === 'auto' || c.color === '#000000') ? '#3b82f6' : c.color;
    wbOverlayCtx.beginPath();
    wbOverlayCtx.arc(x, y, 5, 0, Math.PI * 2);
    wbOverlayCtx.fill();

    wbOverlayCtx.font = 'bold 12px sans-serif';
    wbOverlayCtx.shadowBlur = 4;
    wbOverlayCtx.shadowColor = 'rgba(0,0,0,0.5)';
    wbOverlayCtx.fillText(user, x + 10, y + 5);
    wbOverlayCtx.shadowBlur = 0;
  }
}

function resizeWhiteboard() {
  const container = $('whiteboardContainer');
  if (!container || !wbCanvas) return;
  const w = container.clientWidth;
  const h = container.clientHeight;
  if (w === 0 || h === 0) return;
  let tempImage = null;
  if (wbCanvas.width > 0 && wbCanvas.height > 0) tempImage = wbCanvas.toDataURL();
  wbCanvas.width = w;
  wbCanvas.height = h;
  wbOverlay.width = w;
  wbOverlay.height = h;
  if (tempImage) {
    const img = new Image();
    img.onload = () => wbCtx.drawImage(img, 0, 0);
    img.src = tempImage;
  }
  wbCtx.lineJoin = 'round';
  wbCtx.lineCap = 'round';
}

function renderShape(ctx, type, x0, y0, x1, y1, color, size, text = '') {
  if (!ctx) return;
  // สี 'auto' (และดำเดิม #000000 จากไคลเอนต์รุ่นเก่า) → เลือกให้ตัดกับพื้นกระดานของธีมปัจจุบัน ไม่งั้นหมึกดำบนพื้นมืดจะมองไม่เห็น
  if (color === 'auto' || color === '#000000') color = wbIsDark() ? '#f8fafc' : '#0f172a';
  // ยางลบลบหมึกจริง จึงใช้ได้ทั้งธีมสว่างและมืด (ไคลเอนต์รุ่นเก่าส่งสีพื้นมาแทน)
  ctx.globalCompositeOperation = ['eraser', '#0a0a0a', '#ffffff'].includes(color) ? 'destination-out' : 'source-over';
  ctx.beginPath();
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  const weight = parseInt(size);
  ctx.lineWidth = weight;
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';

  if (type === 'line') {
    ctx.moveTo(x0, y0);
    ctx.lineTo(x1, y1);
  } else if (type === 'rect') {
    ctx.strokeRect(x0, y0, x1 - x0, y1 - y0);
  } else if (type === 'circle') {
    const radius = Math.sqrt(Math.pow(x1 - x0, 2) + Math.pow(y1 - y0, 2));
    if (radius > 0) ctx.arc(x0, y0, radius, 0, 2 * Math.PI);
  } else if (type === 'text') {
    const fontSize = Math.max(12, weight * 5);
    ctx.font = `bold ${fontSize}px sans-serif`;
    ctx.textBaseline = 'top';
    ctx.fillText(text, x0, y0);
    return;
  }
  ctx.stroke();
  ctx.closePath();

  // Redraw cursors if on overlay
  if (ctx === wbOverlayCtx) {
    for (const user in wbCursors) {
      const c = wbCursors[user];
      ctx.fillStyle = (c.color === 'auto' || c.color === '#000000') ? '#3b82f6' : c.color;
      ctx.beginPath();
      ctx.arc(c.x, c.y, 4, 0, Math.PI * 2);
      ctx.fill();
      ctx.font = 'bold 10px sans-serif';
      ctx.fillText(user, c.x + 8, c.y + 4);
    }
  }
}

function setWhiteboardTool(tool) {
  wbTool = tool;
  document.querySelectorAll('.wb-tool-btn').forEach(b => b.classList.toggle('on', b.id === `tool-${tool}`));
}

function setWhiteboardColor(color, el) {
  wbColor = color;
  if (wbTool === 'eraser') setWhiteboardTool('pencil');
  document.querySelectorAll('.wb-color-btn').forEach(b => b.classList.toggle('on', b === el));
}

function clearWhiteboardLocal(broadcast = true) {
  if (!wbCanvas) return;
  wbCtx.clearRect(0, 0, wbCanvas.width, wbCanvas.height);
  if (wbOverlayCtx) wbOverlayCtx.clearRect(0, 0, wbOverlay.width, wbOverlay.height);
  if (broadcast && socket) {
    socket.emit('clear_whiteboard');
    toast('ล้างกระดานแล้ว', 'info');
  }
}

function downloadWhiteboard() {
  if (!wbCanvas) return;
  const tempCanvas = document.createElement('canvas');
  tempCanvas.width = wbCanvas.width;
  tempCanvas.height = wbCanvas.height;
  const tempCtx = tempCanvas.getContext('2d');
  tempCtx.fillStyle = wbIsDark() ? '#191c22' : '#ffffff';
  tempCtx.fillRect(0, 0, tempCanvas.width, tempCanvas.height);
  tempCtx.drawImage(wbCanvas, 0, 0);
  const link = document.createElement('a');
  link.download = `whiteboard-${Date.now()}.png`;
  link.href = tempCanvas.toDataURL('image/png');
  link.click();
  toast('บันทึกรูปภาพสำเร็จ', 'success');
}

window.initWhiteboard = initWhiteboard;
window.setWhiteboardTool = setWhiteboardTool;
window.setWhiteboardColor = setWhiteboardColor;
window.clearWhiteboardLocal = clearWhiteboardLocal;
window.downloadWhiteboard = downloadWhiteboard;


// ═══════════════════════════════════════════════════
// 📞 WebRTC Call Engine — Full Implementation
// ═══════════════════════════════════════════════════

// Helper — ดึง username string เสมอ ไม่ว่า state.user จะเป็น string หรือ object
function _rtcMyUsername() {
  return typeof state.user === 'object' ? (state.user?.username || '') : (state.user || '');
}

const rtcState = {
  pc: null,                 // RTCPeerConnection
  localStream: null,        // MediaStream (local)
  remoteStream: null,       // MediaStream (remote)
  callType: 'audio',        // 'audio' | 'video'
  isCaller: false,
  remoteUser: null,         // username of the other party
  isMicMuted: false,
  isCamOff: false,
  isSpeakerMuted: false,
  callTimer: null,
  callStartTime: null,
  callTimeout: null,        // timeout สำหรับ no-answer 30s
  ringtoneCtx: null,
  ringtoneInterval: null,   // interval สำหรับ repeat ringtone
  ringtoneNodes: [],
  pendingOffer: null,       // store offer before acceptCall
  pendingIceCandidates: [], // queue ICE candidates before PC is ready
};

// ICE Servers (STUN + TURN fallback)
const ICE_SERVERS = {
  iceServers: [
    { urls: 'stun:stun.l.google.com:19302' },
    { urls: 'stun:stun1.l.google.com:19302' },
    { urls: 'stun:stun2.l.google.com:19302' },
    // Free TURN from open relay (for NAT traversal in LAN/VPN)
    {
      urls: 'turn:openrelay.metered.ca:80',
      username: 'openrelayproject',
      credential: 'openrelayproject'
    },
    {
      urls: 'turn:openrelay.metered.ca:443',
      username: 'openrelayproject',
      credential: 'openrelayproject'
    },
    {
      urls: 'turn:openrelay.metered.ca:443?transport=tcp',
      username: 'openrelayproject',
      credential: 'openrelayproject'
    },
  ]
};

// รายการ STUN/TURN มาจากเซิร์ฟเวอร์ (/api/webrtc/ice) — รหัส TURN ไม่ฝังในหน้าเว็บ; ใช้ ICE_SERVERS ข้างบนเป็นทางสำรองเมื่อดึงไม่ได้
let _rtcIceCache = null;
async function getRtcConfig() {
  const now = Date.now();
  if (_rtcIceCache && now - _rtcIceCache.t < 20 * 60 * 1000) return _rtcIceCache.cfg;
  try {
    const r = await apiFetch('/api/webrtc/ice');
    if (r && r.ok && Array.isArray(r.iceServers) && r.iceServers.length) {
      rtcState.turnConfigured = !!r.turn_configured;
      _rtcIceCache = { t: now, cfg: { iceServers: r.iceServers } };
      return _rtcIceCache.cfg;
    }
  } catch (e) { console.warn('⚠️ ดึง ICE servers ไม่ได้ ใช้ค่าสำรอง:', e && e.message || e); }
  return ICE_SERVERS;
}

// ─── Ringtone Engine (Web Audio API) ─────────────────────────
function startRingtone(callerLabel = '') {
  try {
    stopRingtone();
    let ctx = null;
    if (window.soundEngine) {
      window.soundEngine._initCtx();
      ctx = window.soundEngine.ctx;
      rtcState._ringtoneSharedCtx = true;
    }
    if (!ctx) {
      ctx = new (window.AudioContext || window.webkitAudioContext)();
      rtcState._ringtoneSharedCtx = false;
    }
    rtcState.ringtoneCtx = ctx;

    // Flash tab title so caller gets noticed even across desktop tabs
    rtcState._origTitle = document.title;
    let _blink = false;
    const _callTitle = callerLabel ? `📞 ${callerLabel} โทรเข้า...` : '📞 มีสายโทรเข้า...';
    rtcState._ringTitleInterval = setInterval(() => {
      _blink = !_blink;
      document.title = _blink ? _callTitle : (rtcState._origTitle || 'OrgChat AI');
    }, 1000);
    document.title = _callTitle;

    // 🔓 Resume context immediately if suspended
    if (ctx.state === 'suspended') {
      ctx.resume().catch(e => console.warn("Ringtone context resume failed:", e));
    }

    const limiter = ctx.createDynamicsCompressor();
    limiter.threshold.value = -14;
    limiter.knee.value = 18;
    limiter.ratio.value = 8;
    limiter.attack.value = 0.002;
    limiter.release.value = 0.15;
    limiter.connect(ctx.destination);

    function playBeep() {
      if (!rtcState.ringtoneCtx) return;
      if (rtcState.ringtoneCtx.state === 'suspended') {
        rtcState.ringtoneCtx.resume().catch(() => { });
      }
      if (navigator.vibrate) {
        try { navigator.vibrate([400, 150, 400]); } catch (e) { }
      }
      // Loud, crisp dual-harmonic ring pattern (passes through limiter so it's loud without clipping)
      [523.25, 783.99].forEach((freq, i) => {
        const start = ctx.currentTime + i * 0.21;
        const mainOsc = ctx.createOscillator();
        const harmonicOsc = ctx.createOscillator();
        const gain = ctx.createGain();
        mainOsc.type = 'triangle';
        harmonicOsc.type = 'sine';
        mainOsc.frequency.value = freq;
        harmonicOsc.frequency.value = freq * 2;
        mainOsc.connect(gain);
        harmonicOsc.connect(gain);
        gain.connect(limiter);
        gain.gain.setValueAtTime(0.001, start);
        gain.gain.linearRampToValueAtTime(0.75, start + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, start + 0.2);
        mainOsc.start(start);
        harmonicOsc.start(start);
        mainOsc.stop(start + 0.22);
        harmonicOsc.stop(start + 0.22);
        rtcState.ringtoneNodes.push(mainOsc, harmonicOsc);
      });
    }

    playBeep();
    // Repeat every 1.9s
    rtcState.ringtoneInterval = setInterval(() => {
      if (rtcState.ringtoneCtx) playBeep();
    }, 1900);
  } catch (e) {
    console.warn('Ringtone error:', e);
  }
}

function stopRingtone() {
  if (rtcState.ringtoneInterval) {
    clearInterval(rtcState.ringtoneInterval);
    rtcState.ringtoneInterval = null;
  }
  if (rtcState._ringTitleInterval) {
    clearInterval(rtcState._ringTitleInterval);
    rtcState._ringTitleInterval = null;
  }
  if (rtcState._origTitle) {
    document.title = rtcState._origTitle;
    rtcState._origTitle = null;
  }
  // หยุดทุกโน้ตที่กำลังดังอยู่ทันที (สำคัญเมื่อใช้ AudioContext ร่วมกับ soundEngine)
  (rtcState.ringtoneNodes || []).forEach(n => {
    try { n.stop(0); } catch (e) { }
    try { n.disconnect(); } catch (e) { }
  });
  rtcState.ringtoneNodes = [];
  if (navigator.vibrate) {
    try { navigator.vibrate(0); } catch (e) { }
  }
  try {
    if ('serviceWorker' in navigator && navigator.serviceWorker.controller) {
      navigator.serviceWorker.ready.then(reg =>
        reg.getNotifications({ tag: 'incoming_call' }).then(ns => ns.forEach(n => n.close()))
      ).catch(() => { });
    }
  } catch (e) { }
  try {
    if (rtcState.ringtoneCtx) {
      if (!rtcState._ringtoneSharedCtx && rtcState.ringtoneCtx.state !== 'closed') {
        rtcState.ringtoneCtx.close();
      }
      rtcState.ringtoneCtx = null;
    }
  } catch (e) { }
  rtcState._ringtoneSharedCtx = false;
}

// ─── Create PeerConnection ────────────────────────────────────
async function createPC() {
  if (rtcState.pc) {
    rtcState.pc.close();
    rtcState.pc = null;
  }
  console.log('🏗️ Creating RTCPeerConnection with expanded ICE servers...');
  const pc = new RTCPeerConnection(await getRtcConfig());
  rtcState.pc = pc;

  // Add local tracks to peer connection
  if (rtcState.localStream) {
    rtcState.localStream.getTracks().forEach(track => {
      pc.addTrack(track, rtcState.localStream);
    });
    console.log(`📤 Added ${rtcState.localStream.getTracks().length} local tracks`);
  }

  // On remote track
  pc.ontrack = (event) => {
    console.log('📡 Remote track received:', event.track.kind);
    const remoteAudio = document.getElementById('remoteAudio');
    const remoteVideo = document.getElementById('remoteVideo');

    let stream = event.streams[0];
    if (!stream) {
      console.log('💡 No stream in event, using rtcState.remoteStream');
      if (!rtcState.remoteStream) rtcState.remoteStream = new MediaStream();
      rtcState.remoteStream.addTrack(event.track);
      stream = rtcState.remoteStream;
    } else {
      rtcState.remoteStream = stream;
    }

    if (event.track.kind === 'audio' && remoteAudio) {
      remoteAudio.srcObject = stream;
      remoteAudio.muted = false;
      remoteAudio.volume = 1.0;
      _rtcBuildPlayback(stream, remoteAudio);
      remoteAudio.play()
        .then(() => console.log("🔊 Remote audio playing successfully"))
        .catch(e => {
          console.warn('🔇 Audio autoplay blocked, waiting for interaction...', e);
          document.addEventListener('click', () => remoteAudio.play(), { once: true });
        });
    }
    if (event.track.kind === 'video' && remoteVideo) {
      // วิดีโอเล่นแบบ "ปิดเสียง" เสมอ — เสียงเล่นผ่าน remoteAudio (เดิมเล่นซ้ำสองตัว + วิดีโอไม่ปิดเสียงทำให้เบราว์เซอร์บล็อก autoplay)
      remoteVideo.muted = true;
      remoteVideo.srcObject = new MediaStream([event.track]);
      const _showRemoteVideo = (on) => {
        remoteVideo.classList.toggle('hidden', !on);
        document.getElementById('remoteAvatarFallback')?.classList.toggle('hidden', !!on);
        if (on) _scheduleCallHudAutoHide();
        else { clearTimeout(rtcState.hudTimer); document.getElementById('activeCallModal')?.classList.remove('hud-hidden'); }
      };
      // สายเสียงมีแทร็กวิดีโอว่างรออยู่ (muted) → แสดงรูปโปรไฟล์จนกว่าจะมีภาพจริงเข้ามา (เปิดกล้อง/แชร์จอ)
      _showRemoteVideo(!event.track.muted);
      event.track.onunmute = () => _showRemoteVideo(true);
      event.track.onmute = () => _showRemoteVideo(false);
      remoteVideo.onloadedmetadata = () => {
        _showRemoteVideo(true);
        const wide = remoteVideo.videoWidth > remoteVideo.videoHeight * 1.25;
        if (!remoteVideo.dataset.fitManual && wide) {
          remoteVideo.dataset.screen = '1';
          remoteVideo.classList.add('object-contain');
          remoteVideo.classList.remove('object-cover', 'opacity-80');
        }
        _autoRotateForLandscapeMedia(remoteVideo.dataset.screen === '1' || wide);
      };
      remoteVideo.oncanplay = () => _showRemoteVideo(true);
      remoteVideo.play().catch(e => console.warn('📹 Remote video play failed:', e));
    }
  };

  // On ICE candidate
  pc.onicecandidate = (event) => {
    if (event.candidate && socket && rtcState.remoteUser) {
      socket.emit('webrtc_signal', {
        target: rtcState.remoteUser,
        sender: _rtcMyUsername(), // Added explicit sender
        type: 'ice',
        payload: event.candidate
      });
    }
  };

  // Connection state monitoring
  pc.onconnectionstatechange = () => {
    console.log('🔗 Connection state:', pc.connectionState);
    clearTimeout(rtcState.disconnectTimer);
    if (pc.connectionState === 'connected') {
      if (!rtcState.timerStarted) { rtcState.timerStarted = true; startCallTimer(); toast('เชื่อมต่อสำเร็จ!', 'success'); }
      stopRingtone(); // STOP RINGING ON CONNECTION SUCCESS
      if (!rtcState.isCamOff && rtcState.localStream && rtcState.localStream.getVideoTracks().some(t => t.enabled)) {
        _rtcSignalMedia(true);
      }
    } else if (pc.connectionState === 'disconnected') {
      // 'disconnected' มักเป็นแค่สัญญาณสะดุดชั่วคราว (สลับ Wi-Fi/4G, สัญญาณอ่อน) และกลับมาเองได้ — เดิมตัดสายทันที
      rtcState.disconnectTimer = setTimeout(() => {
        if (rtcState.pc === pc && pc.connectionState !== 'connected') handleCallEnded('สัญญาณขาดหาย');
      }, 8000);
    } else if (pc.connectionState === 'failed') {
      const hint = rtcState.turnConfigured === false
        ? 'เชื่อมต่อไม่สำเร็จ — เครือข่ายของสองฝั่งอาจบล็อกการเชื่อมต่อตรง (ผู้ดูแลระบบต้องตั้งค่า TURN server ดูคู่มือ webrtc_ice.py)'
        : 'เชื่อมต่อไม่สำเร็จ ลองโทรใหม่อีกครั้ง';
      handleCallEnded(hint);
    } else if (pc.connectionState === 'closed') {
      handleCallEnded('');
    }
  };

  pc.oniceconnectionstatechange = () => {
    console.log('🧊 ICE state:', pc.iceConnectionState);
  };

  // (ห้าม flush ICE ที่ค้างคิวตรงนี้: ยังไม่มี remoteDescription → addIceCandidate ล้มและตัวเลือกถูกทิ้งหมด. ให้เรียก flushPendingIce() หลัง setRemoteDescription)
  return pc;
}

// ส่งตัวเลือก ICE ที่มาถึงก่อนเวลา (ก่อนมี remoteDescription) เข้า pc — เรียกหลัง setRemoteDescription ทั้งฝั่งผู้โทรและผู้รับ
async function flushPendingIce(pc) {
  const list = rtcState.pendingIceCandidates || [];
  rtcState.pendingIceCandidates = [];
  if (list.length) console.log(`📥 Flushing ${list.length} pending ICE candidates`);
  for (const c of list) {
    try { await pc.addIceCandidate(new RTCIceCandidate(c)); } catch (e) { console.warn('⚠️ addIceCandidate (flush) failed:', e && e.message || e); }
  }
}

// บอกอีกฝั่งว่าตอนนี้เรา "ส่งภาพ" อยู่ไหม — เบราว์เซอร์ไม่แจ้งฝั่งรับเมื่อเราหยุดส่ง (ภาพสุดท้ายจะค้างจอ)
function _rtcSignalMedia(videoOn, isScreen) {
  try {
    if (socket && rtcState.remoteUser) {
      socket.emit('webrtc_signal', { target: rtcState.remoteUser, sender: _rtcMyUsername(), type: 'media', payload: { video: !!videoOn, screen: !!(videoOn && isScreen) } });
    }
  } catch (e) { }
}

// วิธีแสดงภาพของอีกฝั่ง: กล้อง = เต็มจอ (cover, ตัดขอบ) / แชร์หน้าจอ = พอดีทั้งภาพ (contain, มีแถบดำ — ภาพหน้าจอคอม 16:9 บนมือถือแนวตั้งเดิมถูกตัดเหลือแค่แถบกลางจอ)
// แตะที่ภาพเพื่อสลับโหมดเองได้ + รองรับปุ่มหมุนดูแนวนอน / หมุนมือถืออัตโนมัติ
function _syncCallRotateBtn() {
  const modal = document.getElementById('activeCallModal');
  const btn = document.getElementById('rotateCallVideoBtn');
  if (!modal || !btn) return;
  const cssRot = modal.classList.contains('is-landscape-rot');
  const physLand = window.matchMedia && window.matchMedia('(orientation: landscape)').matches;
  const isLand = cssRot || physLand;
  btn.setAttribute('aria-pressed', String(cssRot));
  const lbl = btn.querySelector('span');
  if (lbl) lbl.textContent = cssRot ? 'กลับแนวตั้ง' : (physLand ? 'แนวนอนแล้ว' : 'หมุนแนวนอน');
  btn.title = isLand ? 'สลับกลับแนวตั้ง' : 'หมุนภาพแชร์จอเป็นแนวนอนให้เห็นชัด';
  const localBox = document.getElementById('localVideoContainer');
  const localVisible = !!(localBox && !localBox.classList.contains('hidden'));
  modal.classList.toggle('has-local-video', localVisible);
  document.getElementById('swapCallViewBtn')?.classList.toggle('hidden', !localVisible);
  const switchBtn = document.getElementById('switchCamBtn');
  if (switchBtn) {
    switchBtn.classList.toggle('hidden', !localVisible || !!rtcState.sharingScreen);
    const swLbl = switchBtn.querySelector('span');
    if (swLbl) swLbl.textContent = rtcState.facingMode === 'environment' ? 'กล้องหน้า' : 'กล้องหลัง';
  }
  document.getElementById('sysAudioCallBtn')?.classList.toggle('hidden', !rtcState.sharingScreen);
  _syncScreenAudioUI();
  if (_isCallVideoStageActive() && !modal.classList.contains('hud-hidden') && !rtcState.hudTimer) {
    _scheduleCallHudAutoHide();
  }
}

function _autoRotateForLandscapeMedia(isLandscapeMedia) {
  const modal = document.getElementById('activeCallModal');
  if (!modal || modal.classList.contains('hidden')) return;
  if (!isLandscapeMedia || rtcState.manualPortrait) return;
  const isMobilePortrait = window.innerWidth <= 900 && window.innerHeight > window.innerWidth;
  if (isMobilePortrait && !modal.classList.contains('is-landscape-rot')) {
    modal.classList.add('is-landscape-rot');
    _syncCallRotateBtn();
  }
}

function toggleCallLandscape() {
  const modal = document.getElementById('activeCallModal');
  const rv = document.getElementById('remoteVideo');
  if (!modal) return;

  const isCssRot = modal.classList.contains('is-landscape-rot');
  const isPhysLand = window.matchMedia && window.matchMedia('(orientation: landscape)').matches;

  if (isCssRot) {
    // กลับจากโหมดหมุน 90° ตามความต้องการของผู้ใช้
    rtcState.manualPortrait = true;
    modal.classList.remove('is-landscape-rot');
    try { if (screen.orientation?.unlock) screen.orientation.unlock(); } catch (e) { }
    try { if (document.fullscreenElement) document.exitFullscreen().catch(() => { }); } catch (e) { }
    _syncCallRotateBtn();
    return;
  }

  if (isPhysLand) {
    // มือถืออยู่ในแนวนอนจริงอยู่แล้ว → ซ่อน/แสดง HUD
    try { if (screen.orientation?.unlock) screen.orientation.unlock(); } catch (e) { }
    try { if (document.fullscreenElement) document.exitFullscreen().catch(() => { }); } catch (e) { }
    toggleCallHud();
    _syncCallRotateBtn();
    return;
  }

  // มือถือยังเป็นแนวตั้ง → หมุนภาพ 90° เป็นแนวนอนเต็มจอทันที (ใช้ได้แม้เครื่องเปิด Portrait Lock / บน iPhone)
  rtcState.manualPortrait = false;
  modal.classList.add('is-landscape-rot');
  if (rv) {
    rv.classList.add('object-contain');
    rv.classList.remove('object-cover');
  }
  _syncCallRotateBtn();

  // เสริม: ถ้าเบราว์เซอร์รองรับ Fullscreen + Orientation Lock (เช่น Android Chrome) ให้หมุนจอจริงตามด้วย
  try {
    if (modal.requestFullscreen && screen.orientation?.lock) {
      modal.requestFullscreen().then(() => {
        return screen.orientation.lock('landscape').then(() => {
          if (window.matchMedia('(orientation: landscape)').matches) {
            modal.classList.remove('is-landscape-rot');
            _syncCallRotateBtn();
          }
        });
      }).catch(() => { /* fallback ใช้ CSS 90° ที่เปิดไว้แล้ว */ });
    }
  } catch (e) { }
}

function _isCallVideoStageActive() {
  const modal = document.getElementById('activeCallModal');
  if (!modal || modal.classList.contains('hidden')) return false;
  const rv = document.getElementById('remoteVideo');
  const remoteOn = !!(rv && !rv.classList.contains('hidden'));
  return remoteOn || modal.classList.contains('is-swapped') || modal.classList.contains('has-local-video');
}

function _scheduleCallHudAutoHide(delayMs = 5000) {
  clearTimeout(rtcState.hudTimer);
  const modal = document.getElementById('activeCallModal');
  if (!modal || modal.classList.contains('hidden')) return;
  if (!_isCallVideoStageActive()) {
    modal.classList.remove('hud-hidden');
    return;
  }
  // ถ้าเปิดแผงตั้งค่าเสียงอยู่ ยังไม่ซ่อนอัตโนมัติจนกว่าจะปิดหรือหยุดใช้งาน
  const volOpen = !document.getElementById('callVolumePanel')?.classList.contains('hidden');
  rtcState.hudTimer = setTimeout(() => {
    const m = document.getElementById('activeCallModal');
    if (m && !m.classList.contains('hidden') && _isCallVideoStageActive()) {
      document.getElementById('callVolumePanel')?.classList.add('hidden');
      toggleCallHud(true);
    }
  }, volOpen ? 8000 : delayMs);
}

function toggleCallHud(forceHidden) {
  const modal = document.getElementById('activeCallModal');
  const btn = document.getElementById('hideCallHudBtn');
  if (!modal) return;
  const hidden = typeof forceHidden === 'boolean' ? forceHidden : !modal.classList.contains('hud-hidden');
  modal.classList.toggle('hud-hidden', hidden);
  if (btn) {
    btn.setAttribute('aria-pressed', String(hidden));
    const ic = btn.querySelector('i, svg');
    if (ic) { ic.setAttribute('data-lucide', hidden ? 'minimize-2' : 'maximize-2'); initIcons(); }
  }
  if (!hidden) _scheduleCallHudAutoHide();
  else clearTimeout(rtcState.hudTimer);
}

if (typeof window !== 'undefined' && !window.__callOrientListener) {
  window.__callOrientListener = true;
  const _onOrientChange = () => {
    const modal = document.getElementById('activeCallModal');
    if (!modal || modal.classList.contains('hidden')) return;
    const isPhysLand = window.matchMedia && window.matchMedia('(orientation: landscape)').matches;
    if (isPhysLand && modal.classList.contains('is-landscape-rot')) {
      // ผู้ใช้หมุนมือถือเป็นแนวนอนจริงแล้ว → ปลดการหมุนจำลอง CSS ออกอัตโนมัติ (ไม่หมุนซ้อน 180°)
      modal.classList.remove('is-landscape-rot');
    }
    _syncCallRotateBtn();
  };
  window.addEventListener('orientationchange', _onOrientChange);
  window.addEventListener('resize', _onOrientChange);
}

function toggleCallViewSwap(forceState) {
  const modal = document.getElementById('activeCallModal');
  if (!modal) return;
  const localBox = document.getElementById('localVideoContainer');
  const localVisible = localBox && !localBox.classList.contains('hidden');
  const next = typeof forceState === 'boolean' ? forceState : !modal.classList.contains('is-swapped');
  if (next && !localVisible) return;
  modal.classList.toggle('is-swapped', next);
  const swapBtn = document.getElementById('swapCallViewBtn');
  if (swapBtn) swapBtn.setAttribute('aria-pressed', String(next));
  _syncCallRotateBtn();
}

function _initCallStageTapHandlers() {
  if (window.__callStageTapBound) return;
  window.__callStageTapBound = true;
  const modal = document.getElementById('activeCallModal');
  if (modal) {
    // Capture: หากปุ่มกำลังซ่อนอยู่ การแตะที่ใดก็ได้ 1 ครั้งจะเรียกไอคอนกลับมาอย่างเดียว (กันกดโดนปุ่มข้างใต้โดยไม่ตั้งใจ)
    modal.addEventListener('click', (e) => {
      if (modal.classList.contains('hidden') || !_isCallVideoStageActive()) return;
      if (modal.classList.contains('hud-hidden')) {
        e.stopPropagation();
        e.preventDefault();
        toggleCallHud(false);
      }
    }, true);
    // Bubble: แตะปุ่ม → รีเซ็ตเวลานับถอยหลัง / แตะพื้นที่วิดีโอว่าง → ซ่อนไอคอนทันที
    modal.addEventListener('click', (e) => {
      if (modal.classList.contains('hidden') || modal.classList.contains('hud-hidden') || !_isCallVideoStageActive()) return;
      if (e.target.closest('.call-bar, #callViewTools, #callTopInfo')) {
        _scheduleCallHudAutoHide();
        return;
      }
      toggleCallHud(true);
    });
  }
  document.getElementById('localVideoContainer')?.addEventListener('click', (e) => {
    const m = document.getElementById('activeCallModal');
    if (!m || m.classList.contains('is-swapped') || m.classList.contains('hud-hidden')) return;
    e.stopPropagation();
    toggleCallViewSwap(true);
    _scheduleCallHudAutoHide();
  });
  document.getElementById('remoteAvatarFallback')?.addEventListener('click', (e) => {
    const m = document.getElementById('activeCallModal');
    if (!m || !m.classList.contains('is-swapped') || m.classList.contains('hud-hidden')) return;
    e.stopPropagation();
    toggleCallViewSwap(false);
    _scheduleCallHudAutoHide();
  });
}
if (typeof document !== 'undefined') _initCallStageTapHandlers();

function _rtcSetRemoteFit(isScreen) {
  const rv = document.getElementById('remoteVideo');
  if (!rv) return;
  rv.dataset.screen = isScreen ? '1' : '';
  delete rv.dataset.fitManual;
  rv.classList.toggle('object-contain', !!isScreen);
  rv.classList.toggle('object-cover', !isScreen);
  rv.classList.toggle('opacity-80', !isScreen);   // ภาพหน้าจอต้องคมเต็มที่ ไม่หรี่
  if (!rv.dataset.fitTap) {
    rv.dataset.fitTap = '1';
    rv.style.cursor = 'pointer';
    rv.addEventListener('click', (e) => {
      const modal = document.getElementById('activeCallModal');
      if (modal && modal.classList.contains('is-swapped')) {
        // เมื่ออีกฝั่งย่ออยู่เป็นกรอบเล็กด้านบน การแตะจะสลับอีกฝั่งกลับเป็นจอใหญ่
        e.stopPropagation();
        toggleCallViewSwap(false);
        _scheduleCallHudAutoHide();
      }
    });
  }
  _syncCallRotateBtn();
  _scheduleCallHudAutoHide();
  if (isScreen) _autoRotateForLandscapeMedia(true);
}

// ตัวส่งวิดีโอของสายนี้ — มีเสมอ (แม้เป็นสายเสียง) เพื่อให้เปิดกล้อง/แชร์จอกลางสายได้ด้วย replaceTrack โดยไม่ต้องเจรจาใหม่
function _rtcVideoSender() {
  const pc = rtcState.pc;
  if (!pc) return null;
  const tr = pc.getTransceivers().find(x =>
    (x.receiver && x.receiver.track && x.receiver.track.kind === 'video') ||
    (x.sender && x.sender.track && x.sender.track.kind === 'video')
  );
  return tr ? tr.sender : null;
}

// ─── Get User Media ───────────────────────────────────────────
async function getLocalMedia(withVideo = false) {
  const constraints = {
    audio: {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true      // ปรับความดังเสียงพูดของเราให้สม่ำเสมอ (ไมค์เบา → อีกฝั่งได้ยินเบา)
    },
    video: withVideo ? {
      width: { ideal: 1280 },
      height: { ideal: 720 },
      facingMode: 'user'
    } : false
  };

  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    // เบราว์เซอร์เปิดไมค์/กล้องได้เฉพาะหน้า https:// หรือ localhost — เปิดผ่าน http://192.168.x.x จะใช้ไม่ได้
    toast('เปิดไมโครโฟน/กล้องไม่ได้: ต้องเข้าเว็บผ่าน https:// (เช่น openchat.sbs) หรือ localhost เท่านั้น', 'error');
    throw new Error('mediaDevices unavailable (insecure context)');
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia(constraints);
    rtcState.localStream = stream;

    const localVideo = document.getElementById('localVideo');
    const localVideoContainer = document.getElementById('localVideoContainer');
    if (withVideo && localVideo && localVideoContainer) {
      localVideo.srcObject = stream;
      localVideoContainer.classList.remove('hidden');
    }
    return stream;
  } catch (err) {
    console.error('❌ Media error:', err);
    if (err.name === 'NotAllowedError') {
      toast('กรุณาอนุญาตการเข้าถึงไมโครโฟน/กล้องในเบราว์เซอร์', 'error');
    } else if (err.name === 'NotFoundError') {
      toast('ไม่พบไมโครโฟนหรือกล้องในอุปกรณ์นี้', 'error');
    } else {
      toast(`ไม่สามารถเข้าถึงสื่อได้: ${err.message}`, 'error');
    }
    throw err;
  }
}

// ─── Initiate Call (Caller side) ─────────────────────────────
async function initiateCall(withVideo = false) {
  if (!state.currentChat || state.currentChat.type !== 'dm') {
    console.warn('⚠️ Not in a DM chat, currentChat:', state.currentChat);
    toast('สามารถโทรได้เฉพาะกับ Direct Message เท่านั้น', 'error');
    return;
  }
  if (rtcState.pc) {
    toast('กำลังมีสายโทรอยู่แล้ว', 'error');
    return;
  }

  // ใช้ id (username) ไม่ใช่ name (display name) — signaling ใช้ username เป็น room key
  const targetUser = state.currentChat.id;
  const myUsername = typeof state.user === 'object' ? state.user?.username : state.user;
  console.log('🎯 Target user identified:', targetUser, '| me:', myUsername);

  if (targetUser === 'ai-assistant') {
    toast('ไม่สามารถโทรหา AI Assistant ได้', 'error');
    return;
  }

  if (!targetUser || targetUser === myUsername) {
    toast('ไม่พบผู้รับสาย หรือไม่สามารถโทรหาตัวเองได้', 'error');
    return;
  }

  rtcState.isCaller = true;
  rtcState.remoteUser = targetUser;
  rtcState.callType = withVideo ? 'video' : 'audio';
  rtcState.pendingIceCandidates = [];

  try {
    console.log('📸 Requesting local media...');
    await getLocalMedia(withVideo);
    console.log('✅ Local media captured');

    showActiveCallUI(targetUser, withVideo);
    const pc = await createPC();
    if (!withVideo) pc.addTransceiver('video', { direction: 'sendrecv' });   // ช่องวิดีโอว่าง สำหรับเปิดกล้อง/แชร์จอกลางสาย
    console.log('🏗️ PeerConnection created, creating offer...');

    // Create and send offer
    const offer = await pc.createOffer({
      offerToReceiveAudio: true,
      offerToReceiveVideo: true   /* รับวิดีโอเสมอ แม้เป็นสายเสียง — เพื่อให้อีกฝั่งเปิดกล้อง/แชร์จอกลางสายได้ */
    });
    await pc.setLocalDescription(offer);

    // Signal offer to target
    socket.emit('webrtc_signal', {
      target: targetUser,
      sender: _rtcMyUsername(),
      type: 'offer',
      payload: offer,
      callType: rtcState.callType
    });

    toast(`กำลังโทรหา ${targetUser}...`, 'info');
    console.log(`📞 Calling ${targetUser} (${rtcState.callType})`);

    // Timeout if no answer after 30s
    rtcState.callTimeout = setTimeout(() => {
      if (rtcState.pc && rtcState.pc.connectionState !== 'connected') {
        handleCallEnded('ไม่มีการตอบรับ');
      }
    }, 30000);

  } catch (err) {
    console.error('❌ initiateCall error:', err);
    cleanupCall();
  }
}

// ─── Show Incoming Call UI ────────────────────────────────────
function callPerson(username) {
  const p = state.contactProfiles?.[username] || {}, name = p.display_name || userName(username);
  return { name, face: p.avatar_url ? `<img src="${escHtml(p.avatar_url)}" alt="">` : escHtml((name[0] || '').toUpperCase()) };
}

function showIncomingCallUI(callerUsername, callType = 'audio') {
  const modal = document.getElementById('incomingCallModal');
  const { name, face } = callPerson(callerUsername);
  $('callerName').textContent = name;
  $('callerAvatar').innerHTML = face;
  $('callerCallType').textContent = callType === 'video' ? 'วิดีโอคอล' : 'โทรเข้ามา';

  if (modal) modal.classList.remove('hidden');
  initIcons();
  startRingtone(name);
  if (document.hidden && window.Notification?.permission === 'granted') {
    showSystemNotification(`${name} กำลังโทรหาคุณ`, callType === 'video' ? 'วิดีโอคอล — แตะเพื่อรับสาย' : 'สายโทรเข้า — แตะเพื่อรับสาย', `/?incoming_call=${encodeURIComponent(callerUsername)}`);
  }
}

// ─── Show Active Call UI ──────────────────────────────────────
function showActiveCallUI(remoteUser, withVideo = false) {
  const modal = document.getElementById('activeCallModal');
  const { name, face } = callPerson(remoteUser);
  $('activeCallName').textContent = $('activeCallNameMobile').textContent = name;
  $('activeCallAvatar').innerHTML = face;

  const localVideoContainer = document.getElementById('localVideoContainer');
  if (localVideoContainer) {
    if (withVideo) localVideoContainer.classList.remove('hidden');
    else localVideoContainer.classList.add('hidden');
  }

  if (modal) {
    modal.classList.remove('hud-hidden', 'is-hidden');
    modal.classList.remove('hidden');
  }
  initIcons();
  _syncCallRotateBtn();
  if (withVideo) _scheduleCallHudAutoHide();
}

// ─── Accept Call (Callee side) ────────────────────────────────
async function acceptCall() {
  stopRingtone();
  const modal = document.getElementById('incomingCallModal');
  if (modal) modal.classList.add('hidden');

  // Audio unlock trick for browsers
  const remoteAudio = document.getElementById('remoteAudio');
  if (rtcState.ringtoneCtx && rtcState.ringtoneCtx.state === 'suspended') {
    rtcState.ringtoneCtx.resume();
  }
  if (remoteAudio) {
    remoteAudio.muted = false;
    remoteAudio.play().catch(() => {
      console.log("Waiting for user gesture to play audio...");
      document.addEventListener('click', () => { remoteAudio.play(); }, { once: true });
    });
  }
  if (!rtcState.pendingOffer || !rtcState.remoteUser) {
    toast('ไม่พบข้อมูลสาย', 'error');
    return;
  }

  const withVideo = rtcState.callType === 'video';

  try {
    await getLocalMedia(withVideo);
    showActiveCallUI(rtcState.remoteUser, withVideo);

    const pc = await createPC();

    // Set remote description (the offer)
    await pc.setRemoteDescription(new RTCSessionDescription(rtcState.pendingOffer));
    rtcState.pendingOffer = null;
    // สายเสียง: ให้ช่องวิดีโอเป็น sendrecv ด้วย เพื่อให้ฝั่งนี้เปิดกล้อง/แชร์จอกลางสายได้
    pc.getTransceivers().forEach(tr => {
      if (tr.receiver && tr.receiver.track && tr.receiver.track.kind === 'video' && !(tr.sender && tr.sender.track)) {
        try { tr.direction = 'sendrecv'; } catch (e) { }
      }
    });
    await flushPendingIce(pc);

    // Create answer
    const answer = await pc.createAnswer();
    await pc.setLocalDescription(answer);

    // Send answer to caller
    socket.emit('webrtc_signal', {
      target: rtcState.remoteUser,
      sender: _rtcMyUsername(),
      type: 'answer',
      payload: answer
    });

    console.log(`✅ Call accepted, answer sent to ${rtcState.remoteUser}`);

    await flushPendingIce(pc);

  } catch (err) {
    console.error('❌ acceptCall error:', err);
    toast('ไม่สามารถรับสายได้: ' + err.message, 'error');
    cleanupCall();
  }
}

// ─── Reject Call ──────────────────────────────────────────────
function rejectCall() {
  stopRingtone();
  const modal = document.getElementById('incomingCallModal');
  if (modal) modal.classList.add('hidden');

  if (rtcState.remoteUser && socket) {
    socket.emit('webrtc_signal', {
      target: rtcState.remoteUser,
      sender: _rtcMyUsername(),
      type: 'reject',
      payload: null
    });
  }
  cleanupCall();
  toast('ปฏิเสธสายแล้ว', 'info');
}

// ─── End Call ─────────────────────────────────────────────────
function endCall() {
  if (rtcState.remoteUser && socket) {
    socket.emit('webrtc_signal', {
      target: rtcState.remoteUser,
      sender: _rtcMyUsername(),
      type: 'end',
      payload: null
    });
  }
  handleCallEnded('วางสายแล้ว');
}

// ─── Handle Call Ended (both ends) ───────────────────────────
function handleCallEnded(reason = '') {
  stopCallTimer();
  stopRingtone();
  cleanupCall();
  if (reason) toast(`📵 ${reason}`, 'info');
}

// ─── Cleanup All Call State ───────────────────────────────────
function cleanupCall() {
  clearTimeout(rtcState.disconnectTimer);
  clearTimeout(rtcState.hudTimer);
  _cleanupScreenAudioMix(false);
  try { rtcState.playSrc && rtcState.playSrc.disconnect(); rtcState.gainNode && rtcState.gainNode.disconnect(); } catch (e) { }
  rtcState.playSrc = null; rtcState.gainNode = null; rtcState.analyser = null;
  document.getElementById('callVolumePanel')?.classList.add('hidden');
  if (rtcState.screenStream) { try { rtcState.screenStream.getTracks().forEach(tr => tr.stop()); } catch (e) { } rtcState.screenStream = null; }
  rtcState.sharingScreen = false;
  rtcState.timerStarted = false;
  rtcState.manualPortrait = false;
  rtcState.facingMode = 'user';
  // Clear timeout
  if (rtcState.callTimeout) {
    clearTimeout(rtcState.callTimeout);
    rtcState.callTimeout = null;
  }

  // Stop local stream tracks
  if (rtcState.localStream) {
    rtcState.localStream.getTracks().forEach(t => t.stop());
    rtcState.localStream = null;
  }

  // Close peer connection
  if (rtcState.pc) {
    rtcState.pc.close();
    rtcState.pc = null;
  }

  rtcState.remoteStream = null;
  rtcState.isCaller = false;
  rtcState.remoteUser = null;
  rtcState.pendingOffer = null;
  rtcState.pendingIceCandidates = [];
  rtcState.isMicMuted = false;
  rtcState.isCamOff = false;
  rtcState.isSpeakerMuted = false;

  // Hide modals
  const activeModal = document.getElementById('activeCallModal');
  const incomingModal = document.getElementById('incomingCallModal');
  if (activeModal) {
    activeModal.classList.remove('is-landscape-rot', 'hud-hidden', 'is-swapped', 'has-local-video');
    activeModal.classList.add('hidden');
  }
  if (incomingModal) incomingModal.classList.add('hidden');
  try { if (screen.orientation?.unlock) screen.orientation.unlock(); } catch (e) { }
  try { if (document.fullscreenElement) document.exitFullscreen().catch(() => { }); } catch (e) { }

  // Clear video elements
  const remoteVideo = document.getElementById('remoteVideo');
  const localVideo = document.getElementById('localVideo');
  const remoteAudio = document.getElementById('remoteAudio');
  if (remoteVideo) { remoteVideo.srcObject = null; remoteVideo.classList.add('hidden'); delete remoteVideo.dataset.screen; }
  if (localVideo) localVideo.srcObject = null;
  if (remoteAudio) remoteAudio.srcObject = null;
  const localVC = document.getElementById('localVideoContainer');
  if (localVC) localVC.classList.add('hidden'), localVC.classList.remove('is-screen', 'is-rear');

  // Reset timer
  const durEl = document.getElementById('callDuration');
  const durMoEl = document.getElementById('callDurationMobile');
  if (durEl) durEl.textContent = '00:00';
  if (durMoEl) durMoEl.textContent = '00:00';

  // Reset icons
  const micIcon = document.getElementById('micIcon');
  const camIcon = document.getElementById('camIcon');
  if (micIcon) micIcon.setAttribute('data-lucide', 'mic');
  if (camIcon) camIcon.setAttribute('data-lucide', 'video');
  document.querySelectorAll('#activeCallModal [aria-pressed]').forEach(b => b.removeAttribute('aria-pressed'));

  console.log('🧹 Call cleaned up.');
}

// ─── Call Timer ───────────────────────────────────────────────
function startCallTimer() {
  rtcState.callStartTime = Date.now();
  rtcState.callTimer = setInterval(() => {
    const elapsed = Math.floor((Date.now() - rtcState.callStartTime) / 1000);
    const mm = String(Math.floor(elapsed / 60)).padStart(2, '0');
    const ss = String(elapsed % 60).padStart(2, '0');
    const display = `${mm}:${ss}`;
    const durEl = document.getElementById('callDuration');
    const durMoEl = document.getElementById('callDurationMobile');
    if (durEl) durEl.textContent = display;
    if (durMoEl) durMoEl.textContent = display;
  }, 1000);
}

function stopCallTimer() {
  if (rtcState.callTimer) {
    clearInterval(rtcState.callTimer);
    rtcState.callTimer = null;
  }
}

// ─── Toggle Controls ──────────────────────────────────────────
function _setCallBtnIcon(btnId, iconId, iconName) {
  const btn = document.getElementById(btnId);
  const old = document.getElementById(iconId) || btn?.querySelector('svg, i');
  if (!old) return;
  const fresh = document.createElement('i');
  fresh.id = iconId;
  fresh.setAttribute('data-lucide', iconName);
  old.replaceWith(fresh);
  initIcons();
}

function toggleMic() {
  if (!rtcState.localStream) return;
  rtcState.isMicMuted = !rtcState.isMicMuted;
  rtcState.localStream.getAudioTracks().forEach(t => {
    t.enabled = !rtcState.isMicMuted;
  });
  if (rtcState._micGain) rtcState._micGain.gain.value = rtcState.isMicMuted ? 0 : 1;
  _setCallBtnIcon('toggleMicBtn', 'micIcon', rtcState.isMicMuted ? 'mic-off' : 'mic');
  const toggleMicBtn = document.getElementById('toggleMicBtn');
  if (toggleMicBtn) toggleMicBtn.setAttribute('aria-pressed', String(rtcState.isMicMuted));
  toast(rtcState.isMicMuted ? 'ปิดไมโครโฟน' : 'เปิดไมโครโฟน', 'info');
}

async function toggleCam() {
  if (!rtcState.pc) return;
  if (rtcState.sharingScreen) {
    toast('กรุณากดปุ่ม "แชร์จอ" เพื่อหยุดแชร์หน้าจอก่อนสลับกล้อง', 'info');
    return;
  }
  const toggleCamBtn = document.getElementById('toggleCamBtn');
  const setUi = (off) => {
    _setCallBtnIcon('toggleCamBtn', 'camIcon', off ? 'video-off' : 'video');
    if (toggleCamBtn) toggleCamBtn.setAttribute('aria-pressed', String(off));
  };
  let cam = rtcState.localStream ? rtcState.localStream.getVideoTracks()[0] : null;
  if (!cam) {
    // เปิดกล้อง (จำค่าหน้า/หลังล่าสุดไว้) แล้วส่งผ่านช่องวิดีโอของสาย
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { toast('เปิดกล้องไม่ได้: ต้องเข้าเว็บผ่าน https:// หรือ localhost', 'error'); return; }
    try {
      const facing = rtcState.facingMode || 'user';
      const s = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: { ideal: facing } } });
      cam = s.getVideoTracks()[0];
    } catch (e) {
      toast(e && e.name === 'NotAllowedError' ? 'ไม่ได้อนุญาตให้ใช้กล้อง' : 'ไม่พบกล้อง หรือเปิดกล้องไม่ได้', 'error');
      return;
    }
    const sender = _rtcVideoSender();
    if (!sender) { cam.stop(); toast('สายนี้เปิดกล้องกลางสายไม่ได้ ลองวางสายแล้วโทรแบบวิดีโอ', 'error'); return; }
    await sender.replaceTrack(cam);
    if (!rtcState.localStream) rtcState.localStream = new MediaStream();
    rtcState.localStream.addTrack(cam);
    rtcState.callType = 'video';
    rtcState.isCamOff = false;
    const lv = document.getElementById('localVideo');
    if (lv) lv.srcObject = rtcState.localStream;
    const lvc = document.getElementById('localVideoContainer');
    if (lvc) { lvc.classList.remove('hidden', 'is-screen'); lvc.classList.toggle('is-rear', rtcState.facingMode === 'environment'); }
    setUi(false);
    _syncCallRotateBtn();
    _scheduleCallHudAutoHide();
    _rtcSignalMedia(true);
    toast('เปิดกล้องแล้ว', 'info');
    return;
  }

  // ปิดกล้องจริง: หยุด hardware กล้อง + ถอด track ออก (ไฟกล้อง/จุดเขียวดับทันที)
  try { cam.stop(); } catch (e) { }
  try { rtcState.localStream.removeTrack(cam); } catch (e) { }
  const sender = _rtcVideoSender();
  if (sender) { try { await sender.replaceTrack(null); } catch (e) { } }
  rtcState.isCamOff = true;
  setUi(true);
  const lvc = document.getElementById('localVideoContainer');
  if (lvc) lvc.classList.add('hidden');
  if (document.getElementById('activeCallModal')?.classList.contains('is-swapped')) {
    toggleCallViewSwap(false);
  }
  _syncCallRotateBtn();
  _rtcSignalMedia(false);
  toast('ปิดกล้องแล้ว', 'info');
}

async function switchCallCamera(targetFacing) {
  if (!rtcState.pc || rtcState.sharingScreen) return;
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    toast('เปิดกล้องไม่ได้: ต้องเข้าเว็บผ่าน https:// เท่านั้น', 'error');
    return;
  }
  const prevFacing = rtcState.facingMode || 'user';
  const nextFacing = targetFacing || (prevFacing === 'environment' ? 'user' : 'environment');
  const prevTrack = rtcState.localStream ? rtcState.localStream.getVideoTracks()[0] : null;
  const prevDeviceId = prevTrack?.getSettings?.().deviceId || '';

  // มือถือส่วนใหญ่เปิดกล้องหน้าและกล้องหลังพร้อมกันไม่ได้ → ต้องปิดกล้องเดิมก่อนเปิดอีกด้าน
  if (rtcState.localStream) {
    rtcState.localStream.getVideoTracks().forEach(t => { try { t.stop(); rtcState.localStream.removeTrack(t); } catch (e) { } });
  }
  await new Promise(r => setTimeout(r, 60));

  let newCam = null;
  const openWith = (videoConstraint) => navigator.mediaDevices.getUserMedia({ video: videoConstraint }).then(s => s.getVideoTracks()[0]);
  try {
    newCam = await openWith({ width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: { exact: nextFacing } });
  } catch (e1) {
    // ถ้า exact ไม่ผ่าน ลองหาจาก deviceId ของกล้องอีกตัว (เช่น คอมหรือมือถือบางรุ่น)
    try {
      const devs = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'videoinput');
      const other = devs.find(d => d.deviceId && d.deviceId !== prevDeviceId);
      if (other) {
        newCam = await openWith({ deviceId: { exact: other.deviceId }, width: { ideal: 1280 }, height: { ideal: 720 } });
      }
    } catch (e2) { }
    if (!newCam) {
      try {
        newCam = await openWith({ width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: { ideal: nextFacing } });
      } catch (e3) {
        // คืนกล้องเดิมถ้าเปิดอีกด้านไม่ได้จริง ๆ
        try { newCam = await openWith({ facingMode: prevFacing }); } catch (e4) { }
        if (!newCam) { toast('ไม่สามารถสลับกล้องได้ (อุปกรณ์อาจมีกล้องเดียว)', 'error'); return; }
        toast('อุปกรณ์นี้มีกล้องเดียว หรือกำลังถูกใช้งานอยู่', 'info');
        rtcState.facingMode = prevFacing;
      }
    }
  }

  const sender = _rtcVideoSender();
  if (!sender) { newCam.stop(); return; }
  await sender.replaceTrack(newCam);
  if (!rtcState.localStream) rtcState.localStream = new MediaStream();
  rtcState.localStream.addTrack(newCam);
  const actualFacing = newCam.getSettings?.().facingMode || nextFacing;
  rtcState.facingMode = (actualFacing === 'environment' || nextFacing === 'environment') ? 'environment' : 'user';
  rtcState.isCamOff = false;
  rtcState.callType = 'video';
  const lv = document.getElementById('localVideo');
  if (lv) lv.srcObject = rtcState.localStream;
  const lvc = document.getElementById('localVideoContainer');
  if (lvc) { lvc.classList.remove('hidden', 'is-screen'); lvc.classList.toggle('is-rear', rtcState.facingMode === 'environment'); }
  _setCallBtnIcon('toggleCamBtn', 'camIcon', 'video');
  document.getElementById('toggleCamBtn')?.setAttribute('aria-pressed', 'false');
  _syncCallRotateBtn();
  _scheduleCallHudAutoHide();
  _rtcSignalMedia(true);
  toast(rtcState.facingMode === 'environment' ? 'สลับเป็นกล้องหลังแล้ว' : 'สลับเป็นกล้องหน้าแล้ว', 'info');
}

// ─── ความดังเสียงสาย & เสียงระบบแชร์หน้าจอ ──────────────────
const _CALL_GAIN_KEY = 'orgchat_call_gain';
const _SCREEN_AUDIO_KEY = 'orgchat_screen_audio';

function isScreenShareAudioEnabled() {
  try { return localStorage.getItem(_SCREEN_AUDIO_KEY) !== 'false'; } catch (e) { return true; }
}
function _syncScreenAudioUI() {
  const on = isScreenShareAudioEnabled();
  ['screenShareAudioToggle', 'settingsScreenAudioToggle'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.checked = on;
  });
  const pill = document.getElementById('sysAudioCallBtn');
  if (pill) {
    pill.setAttribute('aria-pressed', String(on));
    const lbl = pill.querySelector('span');
    if (lbl) lbl.textContent = on ? 'เสียงจอ: เปิด' : 'เสียงจอ: ปิด';
    const ic = pill.querySelector('i, svg');
    if (ic) { ic.setAttribute('data-lucide', on ? 'volume-2' : 'volume-x'); initIcons(); }
  }
}
function setScreenShareAudio(enabled) {
  const on = !!enabled;
  try { localStorage.setItem(_SCREEN_AUDIO_KEY, on ? 'true' : 'false'); } catch (e) { }
  _syncScreenAudioUI();
  if (rtcState.sharingScreen) {
    if (rtcState._sysAudioGain) {
      rtcState._sysAudioGain.gain.value = on ? 1 : 0;
      toast(on ? 'เปิดส่งเสียงระบบของหน้าจอแล้ว' : 'ปิดเสียงระบบของหน้าจอแล้ว', 'info');
    } else if (on) {
      toast('บันทึกแล้ว — กดหยุดแชร์แล้วแชร์ใหม่พร้อมติ๊ก "แชร์เสียงระบบ/แท็บ"', 'info');
    }
  }
}
if (typeof document !== 'undefined') setTimeout(_syncScreenAudioUI, 0);

function _rtcAudioSender() {
  const pc = rtcState.pc;
  if (!pc) return null;
  const tr = pc.getTransceivers().find(x =>
    (x.sender && x.sender.track && x.sender.track.kind === 'audio') ||
    (x.receiver && x.receiver.track && x.receiver.track.kind === 'audio')
  );
  return tr ? tr.sender : null;
}

function _cleanupScreenAudioMix(restoreMic = true) {
  try {
    if (restoreMic && rtcState._origMicTrack && rtcState._origMicTrack.readyState === 'live') {
      const aSender = _rtcAudioSender();
      if (aSender) aSender.replaceTrack(rtcState._origMicTrack).catch(() => { });
      rtcState._origMicTrack.enabled = !rtcState.isMicMuted;
    }
  } catch (e) { }
  try { rtcState._mixCtx && rtcState._mixCtx.state !== 'closed' && rtcState._mixCtx.close(); } catch (e) { }
  rtcState._mixCtx = null;
  rtcState._micGain = null;
  rtcState._sysAudioGain = null;
  rtcState._origMicTrack = null;
}

function _rtcLoadGain() {
  try { const v = parseFloat(localStorage.getItem(_CALL_GAIN_KEY)); if (v >= 1 && v <= 6) return v; } catch (e) { }
  return 2.5;   // ค่าเริ่มต้นดังคมชัด 250%
}
function _rtcApplyGain() {
  if (rtcState.gainNode) rtcState.gainNode.gain.value = rtcState.isSpeakerMuted ? 0 : (rtcState.gain || 2.5);
}
function _rtcBuildPlayback(stream, audioEl) {
  try {
    if (rtcState.gain == null) rtcState.gain = _rtcLoadGain();
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) throw new Error('no AudioContext');
    if (!rtcState.playCtx || rtcState.playCtx.state === 'closed') rtcState.playCtx = new AC();
    const ctx = rtcState.playCtx;
    try { rtcState.playSrc && rtcState.playSrc.disconnect(); rtcState.gainNode && rtcState.gainNode.disconnect(); } catch (e) { }
    const src = ctx.createMediaStreamSource(stream);
    const gain = ctx.createGain();
    const comp = ctx.createDynamicsCompressor();
    comp.threshold.value = -14; comp.knee.value = 18; comp.ratio.value = 8; comp.attack.value = 0.002; comp.release.value = 0.16;
    const analyser = ctx.createAnalyser(); analyser.fftSize = 512;
    src.connect(gain); gain.connect(comp); comp.connect(analyser); analyser.connect(ctx.destination);
    rtcState.playSrc = src; rtcState.gainNode = gain; rtcState.analyser = analyser;
    _rtcApplyGain();
    audioEl.muted = true;             // เสียงออกทางกราฟ ไม่ใช่ element
    if (ctx.state === 'suspended') ctx.resume().catch(() => { });
    if (rtcState.outputId && ctx.setSinkId) ctx.setSinkId(rtcState.outputId).catch(() => { });
    _rtcSyncVolumePanel();
  } catch (e) {
    console.warn('🔈 ขยายเสียงไม่ได้ ใช้การเล่นปกติ:', e && e.message || e);
    rtcState.gainNode = null;
    audioEl.muted = !!rtcState.isSpeakerMuted;
    audioEl.volume = 1.0;
  }
}
function _rtcSyncVolumePanel() {
  const pct = Math.round((rtcState.gain || _rtcLoadGain()) * 100);
  const sl = document.getElementById('callGainSlider'), lb = document.getElementById('callGainLabel'), mb = document.getElementById('callMuteBtn');
  if (sl) sl.value = String(pct);
  if (lb) lb.textContent = pct + '%';
  if (mb) mb.textContent = rtcState.isSpeakerMuted ? 'เปิดเสียงอีกฝั่ง' : 'ปิดเสียงอีกฝั่ง';
  const icon = document.getElementById('speakerIcon');
  if (icon) { icon.setAttribute('data-lucide', rtcState.isSpeakerMuted ? 'volume-x' : (pct > 200 ? 'volume-2' : 'volume-1')); initIcons(); }
}
function setCallGain(pct) {
  const g = Math.max(1, Math.min(6, Number(pct) / 100 || 1));
  rtcState.gain = g;
  try { localStorage.setItem(_CALL_GAIN_KEY, String(g)); } catch (e) { }
  if (rtcState.isSpeakerMuted) rtcState.isSpeakerMuted = false;
  _rtcApplyGain();
  _rtcSyncVolumePanel();
}
function muteSpeaker() {
  rtcState.isSpeakerMuted = !rtcState.isSpeakerMuted;
  const ra = document.getElementById('remoteAudio');
  if (!rtcState.gainNode && ra) ra.muted = rtcState.isSpeakerMuted;   // กรณีกราฟไม่ทำงาน (fallback)
  _rtcApplyGain();
  _rtcSyncVolumePanel();
  toast(rtcState.isSpeakerMuted ? 'ปิดเสียงอีกฝั่ง' : 'เปิดเสียงอีกฝั่ง', 'info');
}
async function _rtcPopulateOutputs() {
  const row = document.getElementById('callOutputRow'), sel = document.getElementById('callOutputSelect');
  if (!row || !sel) return;
  try {
    if (!(rtcState.playCtx && rtcState.playCtx.setSinkId) || !navigator.mediaDevices?.enumerateDevices) { row.classList.add('hidden'); return; }
    const outs = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'audiooutput');
    if (outs.length < 2) { row.classList.add('hidden'); return; }
    sel.innerHTML = outs.map(d => `<option value="${escHtml(d.deviceId)}">${escHtml(d.label || 'ช่องเสียงออก')}</option>`).join('');
    if (rtcState.outputId) sel.value = rtcState.outputId;
    row.classList.remove('hidden');
  } catch (e) { row.classList.add('hidden'); }
}
async function setCallOutput(id) {
  try {
    rtcState.outputId = id;
    if (rtcState.playCtx && rtcState.playCtx.setSinkId) await rtcState.playCtx.setSinkId(id);
  } catch (e) { toast('เปลี่ยนช่องเสียงออกไม่ได้', 'error'); }
}

function toggleSpeaker() {
  const panel = document.getElementById('callVolumePanel');
  if (!panel) { muteSpeaker(); return; }
  const open = panel.classList.contains('hidden');
  panel.classList.toggle('hidden', !open);
  if (open) { _rtcSyncVolumePanel(); _rtcPopulateOutputs(); }
}

async function shareScreen() {
  if (!rtcState.pc) return;
  if (rtcState.sharingScreen) { await rtcState.stopShare(); return; }   // กดซ้ำ = หยุดแชร์

  const getDisplay = (navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia)
    ? navigator.mediaDevices.getDisplayMedia.bind(navigator.mediaDevices)
    : (navigator.getDisplayMedia ? navigator.getDisplayMedia.bind(navigator) : null);

  if (!getDisplay) {
    const ua = navigator.userAgent || '';
    const isInApp = /Line|FBAN|FBAV|Instagram|MicroMessenger/i.test(ua);
    const isMobile = /Android|iPhone|iPad|iPod/i.test(ua);
    if (isInApp) {
      toast('แอป LINE/เบราว์เซอร์ในแอปไม่รองรับการแชร์หน้าจอ — กรุณาเปิดลิงก์นี้ใน Chrome หรือ Safari แทน', 'error');
      return;
    }
    if (isMobile) {
      await showAlert(
        'เบราว์เซอร์มือถือนี้ยังไม่รองรับการแชร์หน้าจอ',
        'Chrome / เบราว์เซอร์บนมือถือรุ่นนี้ปิดระบบแชร์หน้าจอไว้ (สามารถใช้คอมพิวเตอร์เพื่อแชร์จอ หรือกดปุ่ม "กล้อง" แล้วสลับเป็นกล้องหลังได้ครับ)',
        { confirmText: 'เข้าใจแล้ว' }
      );
      return;
    }
    toast('เบราว์เซอร์นี้ไม่รองรับการแชร์หน้าจอ (หรือต้องเข้าผ่าน https://)', 'error');
    return;
  }

  const withSysAudio = isScreenShareAudioEnabled();
  let screenStream;
  try {
    try {
      screenStream = await getDisplay({
        video: true,
        audio: withSysAudio ? { echoCancellation: false, noiseSuppression: false, autoGainControl: false } : false
      });
    } catch (firstErr) {
      if (firstErr && (firstErr.name === 'TypeError' || firstErr.name === 'OverconstrainedError')) {
        screenStream = await getDisplay({ video: true });
      } else {
        throw firstErr;
      }
    }
  } catch (e) {
    if (e.name === 'NotAllowedError') toast('ไม่ได้อนุญาตให้แชร์หน้าจอ', 'info');
    else if (e.name !== 'AbortError') toast('เบราว์เซอร์มือถือรุ่นนี้ยังไม่รองรับการแชร์หน้าจอ: ' + (e.message || e.name), 'error');
    return;
  }

  const screenTrack = screenStream.getVideoTracks()[0];
  let sender = _rtcVideoSender();
  if (!sender && rtcState.pc) {
    try {
      const tr = rtcState.pc.addTransceiver(screenTrack, { direction: 'sendonly', streams: [screenStream] });
      sender = tr.sender;
    } catch (e) {
      screenTrack.stop();
      toast('สายนี้แชร์หน้าจอไม่ได้ ลองวางสายแล้วโทรใหม่', 'error');
      return;
    }
  }
  const prevTrack = sender.track || null;           // กล้องเดิม (ถ้ามี) เพื่อสลับกลับเมื่อหยุดแชร์
  try {
    if (sender.track !== screenTrack) await sender.replaceTrack(screenTrack);
  } catch (e) {
    screenTrack.stop();
    toast('ส่งภาพหน้าจอไม่สำเร็จ: ' + (e.message || e.name), 'error');
    return;
  }

  // ผสมเสียงระบบ (จากแท็บ/หน้าจอ) เข้ากับไมค์เดิมผ่าน Web Audio เพื่อให้ได้ยินทั้งเสียงพูดและเสียงระบบ
  _cleanupScreenAudioMix(false);
  const sysAudioTrack = withSysAudio ? screenStream.getAudioTracks()[0] : null;
  const aSender = _rtcAudioSender();
  if (sysAudioTrack && aSender) {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      const mixCtx = new AC();
      const dest = mixCtx.createMediaStreamDestination();
      const micTrack = rtcState.localStream ? rtcState.localStream.getAudioTracks()[0] : null;
      if (micTrack) {
        const micSrc = mixCtx.createMediaStreamSource(new MediaStream([micTrack]));
        const micGain = mixCtx.createGain();
        micGain.gain.value = rtcState.isMicMuted ? 0 : 1;
        micSrc.connect(micGain);
        micGain.connect(dest);
        rtcState._micGain = micGain;
        rtcState._origMicTrack = micTrack;
      }
      const sysSrc = mixCtx.createMediaStreamSource(new MediaStream([sysAudioTrack]));
      const sysGain = mixCtx.createGain();
      sysGain.gain.value = 1;
      sysSrc.connect(sysGain);
      sysGain.connect(dest);
      rtcState._sysAudioGain = sysGain;
      rtcState._mixCtx = mixCtx;
      if (mixCtx.state === 'suspended') mixCtx.resume().catch(() => { });
      const mixedTrack = dest.stream.getAudioTracks()[0];
      if (mixedTrack) await aSender.replaceTrack(mixedTrack);
    } catch (e) {
      console.warn('🔊 Mix system audio failed:', e);
    }
  } else if (withSysAudio && !sysAudioTrack) {
    toast('แชร์จอแล้ว (เบราว์เซอร์ไม่ได้ส่งเสียงระบบ — ต้องติ๊ก "แชร์เสียงแท็บ/ระบบ" ตอนเลือกหน้าจอ)', 'info');
  }

  rtcState.sharingScreen = true;
  rtcState.screenStream = screenStream;
  _rtcSignalMedia(true, true);
  const localVideo = document.getElementById('localVideo');
  const lvc = document.getElementById('localVideoContainer');
  if (localVideo) {
    localVideo.srcObject = screenStream;
    if (lvc) { lvc.classList.add('is-screen'); lvc.classList.remove('hidden', 'is-rear'); }
  }
  _syncCallRotateBtn();
  _scheduleCallHudAutoHide();
  const btn = document.getElementById('shareScreenBtn');
  btn?.setAttribute('aria-pressed', 'true');

  // หยุดแชร์: เรียกได้ทั้งจากปุ่ม (track.stop() ไม่ยิงอีเวนต์ 'ended' จึงต้องเรียกตรงๆ) และจากแถบ "หยุดแชร์" ของเบราว์เซอร์ (ยิง 'ended')
  const stopShare = async () => {
    if (!rtcState.sharingScreen) return;
    rtcState.sharingScreen = false;
    _cleanupScreenAudioMix(true);
    try { screenStream.getTracks().forEach(tr => tr.stop()); } catch (e) { }
    rtcState.screenStream = null;
    btn?.setAttribute('aria-pressed', 'false');
    if (lvc) lvc.classList.remove('is-screen');
    document.getElementById('activeCallModal')?.classList.remove('is-swapped');
    document.getElementById('swapCallViewBtn')?.setAttribute('aria-pressed', 'false');
    if (!rtcState.pc) { _syncCallRotateBtn(); return; }
    const camLive = !!(prevTrack && prevTrack.readyState === 'live');
    try { await sender.replaceTrack(camLive ? prevTrack : null); } catch (e) { }
    _rtcSignalMedia(camLive && !rtcState.isCamOff);
    if (localVideo) {
      if (camLive && rtcState.localStream) localVideo.srcObject = rtcState.localStream;
      else if (lvc) lvc.classList.add('hidden');
    }
    _syncCallRotateBtn();
    toast('หยุดแชร์หน้าจอแล้ว', 'info');
  };
  rtcState.stopShare = stopShare;
  screenTrack.onended = stopShare;
  toast('กำลังแชร์หน้าจอ (กดปุ่มอีกครั้งเพื่อหยุด)', 'success');
}

// ─── Socket WebRTC Signal Handler ────────────────────────────
function initWebRTCSignaling() {
  if (!socket) {
    console.warn('⚠️ Socket not available for WebRTC signaling');
    return;
  }
  if (socket._rtcBound) return;
  socket._rtcBound = true;

  socket.on('webrtc_signal', async (data) => {
    const { type, payload, sender, callType } = data;
    console.log(`📡 WebRTC signal [${type}] from ${sender}`);

    switch (type) {
      case 'offer':
        // Incoming call
        if (rtcState.pc) {
          // Already in a call — reject automatically
          socket.emit('webrtc_signal', {
            target: sender, sender: _rtcMyUsername(), type: 'busy', payload: null
          });
          return;
        }
        // ยืนยันกลับไปยังเซิร์ฟเวอร์ทันทีว่าเครื่องผู้รับได้รับสายแล้ว (หยุดการส่ง LINE ซ้ำ)
        try {
          socket.emit('webrtc_signal', { target: sender, sender: _rtcMyUsername(), type: 'ringing', payload: null });
        } catch (e) { }
        rtcState.isCaller = false;
        rtcState.remoteUser = sender;
        rtcState.callType = callType || 'audio';
        rtcState.pendingOffer = payload;
        rtcState.pendingIceCandidates = [];
        showIncomingCallUI(sender, rtcState.callType);
        break;

      case 'ringing':
        ['callDuration', 'callDurationMobile'].forEach(id => {
          const el = document.getElementById(id);
          if (el && (el.textContent === '00:00' || el.textContent.startsWith('กำลังโทร'))) {
            el.textContent = 'กำลังเรียกสาย...';
          }
        });
        break;

      case 'answer':
        // Our call was answered
        if (!rtcState.pc) return;
        try {
          await rtcState.pc.setRemoteDescription(new RTCSessionDescription(payload));
          console.log('✅ Remote answer set.');
          if (rtcState.callTimeout) clearTimeout(rtcState.callTimeout);
          await flushPendingIce(rtcState.pc);
        } catch (e) {
          console.error('❌ setRemoteDescription (answer) error:', e);
        }
        break;

      case 'ice':
        // ICE candidate from remote
        if (rtcState.pc && rtcState.pc.remoteDescription) {
          try {
            await rtcState.pc.addIceCandidate(new RTCIceCandidate(payload));
          } catch (e) {
            console.warn('⚠️ addIceCandidate failed:', e);
          }
        } else {
          // Not ready yet — queue it
          rtcState.pendingIceCandidates.push(payload);
        }
        break;

      case 'reject':
        handleCallEnded(`${sender} ปฏิเสธสาย`);
        break;

      case 'end':
        handleCallEnded(`${sender} วางสายแล้ว`);
        break;

      case 'busy':
        handleCallEnded(`${sender} กำลังคุยสายอื่นอยู่`);
        break;

      case 'call_dismissed':
        stopRingtone();
        if (!rtcState.pc) cleanupCall();
        break;

      case 'media': {
        // อีกฝั่งเปิด/ปิดภาพ → สลับระหว่างวิดีโอ กับรูปโปรไฟล์
        const on = !!(payload && payload.video);
        document.getElementById('remoteVideo')?.classList.toggle('hidden', !on);
        document.getElementById('remoteAvatarFallback')?.classList.toggle('hidden', on);
        _rtcSetRemoteFit(on && !!(payload && payload.screen));
        break;
      }

      case 'ringing_offline': {
        // ผู้รับยังไม่ได้เปิดแอป: เซิร์ฟเวอร์ส่งแจ้งเตือนสายเข้า (push) ให้แล้วและเก็บสายไว้ — ไม่ตัดสาย รอจนเขาเปิดแอปแล้วรับ (สูงสุด ~45 วินาที)
        const ttl = (payload && payload.ttl) || 45;
        const notified = !!(payload && payload.notified), viaLine = !!(payload && payload.line);
        const reached = notified || viaLine;
        toast(reached
          ? `กำลังโทรหา ${sender} — ส่งแจ้งเตือนสายเข้าไปที่เครื่องเขาแล้ว${notified && viaLine ? ' (แจ้งเตือนในเครื่อง + LINE)' : (viaLine ? ' (ทาง LINE)' : '')} รอเขากดรับ...`
          : `${sender} ยังไม่ได้เปิดแอปและยังไม่ได้เปิดรับแจ้งเตือน — บอกให้เขากดปุ่ม "เปิดการแจ้งเตือน" ในแอป สายจะดังเมื่อเขาเปิดแอป กำลังรอ...`, reached ? 'info' : 'error');
        ['callDuration', 'callDurationMobile'].forEach(id => { const el = document.getElementById(id); if (el) el.textContent = reached ? 'กำลังโทร… ส่งแจ้งเตือนถึงผู้รับแล้ว' : 'ผู้รับยังไม่ได้เปิดรับแจ้งเตือน…'; });
        if (rtcState.callTimeout) clearTimeout(rtcState.callTimeout);
        rtcState.callTimeout = setTimeout(() => {
          if (rtcState.pc && rtcState.pc.connectionState !== 'connected') handleCallEnded('ไม่มีการตอบรับ — ผู้รับจะเห็นเป็นสายที่ไม่ได้รับ');
        }, (ttl + 5) * 1000);
        break;
      }

      case 'unavailable':
        // ผู้รับไม่ได้เปิดแอปอยู่ (เซิร์ฟเวอร์ส่งแจ้งเตือนให้แล้ว แต่สายนี้ต่อไม่ได้เพราะเขายังไม่ได้ฟังสัญญาณ)
        handleCallEnded(`${sender} ไม่ได้ออนไลน์อยู่ — ส่งแจ้งเตือนให้แล้ว ลองโทรใหม่เมื่อเขาเปิดแอป`);
        break;
    }
  });

  // บอกเซิร์ฟเวอร์ว่า "พร้อมรับสายแล้ว" — ทั้งตอนนี้ และทุกครั้งที่เชื่อมต่อใหม่ (สายที่โทรมาตอนยังไม่ได้เปิดแอปจะถูกส่งหลังจุดนี้)
  const _announceReady = () => { try { socket.emit('webrtc_ready'); } catch (e) { } };
  if (socket.connected) _announceReady();
  socket.on('connect', _announceReady);
  console.log('✅ WebRTC signaling handler registered.');
}

// ─── Expose global functions ──────────────────────────────────
window.initiateCall = initiateCall;
window.acceptCall = acceptCall;
window.rejectCall = rejectCall;
window.endCall = endCall;
window.toggleMic = toggleMic;
window.toggleCam = toggleCam;
window.toggleSpeaker = toggleSpeaker;
window.shareScreen = shareScreen;
window.toggleCallLandscape = toggleCallLandscape;
window.toggleCallHud = toggleCallHud;
window.toggleCallViewSwap = toggleCallViewSwap;
window.switchCallCamera = switchCallCamera;
window.isScreenShareAudioEnabled = isScreenShareAudioEnabled;
window.setScreenShareAudio = setScreenShareAudio;

// ─── Wire up call buttons ─────────────────────────────────────
if (voiceCallBtn) voiceCallBtn.addEventListener('click', () => initiateCall(false));
if (videoCallBtn) videoCallBtn.addEventListener('click', () => initiateCall(true));

// ─── Initialize WebRTC after socket is ready ─────────────────
// Wait until socket and user are available
(function waitForSocket() {
  const initSocketListeners = (s) => {
    initWebRTCSignaling();

    // 🟢 Handle User Status Updates
    // (ตัวรับ 'user_status_updated' รวมไว้ที่ initSocket แล้ว — ตัวเดิมตรงนี้เคยล้างรายชื่อออนไลน์ทิ้งทุกครั้ง)

    // Handle incoming messages to update status if needed
    s.on('new_message', () => {
      // Optional: refresh user status if message received
    });

    // Initial check-in
    const currentUser = (typeof state.user === 'object' ? state.user?.username : state.user);
    if (currentUser) {
      s.emit('user_online', {
        username: currentUser,
        room: state.currentChat?.name || 'General',
        room_id: state.currentChat?.id || 1,
        type: state.currentChat?.type || 'room'
      });
    }
  };

  if (socket) {
    initSocketListeners(socket);
    initSocket();
  } else {
    // Socket loaded via CDN might be delayed
    setTimeout(() => {
      if (typeof io !== 'undefined' && !socket) {
        socket = io();
      }
      if (socket) {
        initSocketListeners(socket);
        initSocket();
      }
    }, 2000);
  }
})();

/**
 * 🟢 Update the "Online/Offline" indicator in the current chat header
 */
function updateChatHeaderStatus() {
  const { type, id, name } = state.currentChat || {};
  if (!id || !chatHeaderStatus) return;
  const typingSet = state.typingUsers?.[String(id).toLowerCase()];
  if (typingSet && typingSet.size > 0) {
    const names = [...typingSet].map(u => state.typingNames[u] || u);
    chatHeaderStatus.textContent = type === 'room' ? `${names[0]} กำลังพิมพ์...` : 'กำลังพิมพ์...';
    chatHeaderStatus.classList.add('tm-typing-lbl');
    return;
  }
  chatHeaderStatus.classList.remove('tm-typing-lbl');
  const last = state.userStatusMap?.[id]?.last_activity;
  chatHeaderStatus.textContent = type === 'room' ? ''
    : state.onlineUsers.includes(id) || state.onlineUsers.includes(name) ? 'ออนไลน์'
    : last ? `ใช้งานล่าสุด ${formatRelativeTime(last)}` : '';
}

// ─── Browser Push Notifications ─────────────────────────────────────
function urlB64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - base64String.length % 4) % 4);
  const base64 = (base64String + padding).replace(/\-/g, '+').replace(/_/g, '/');
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; ++i) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

// ─── แจ้งเตือน (push): สายเข้า/ข้อความแม้ไม่ได้เปิดแอป ───────────────────
// เดิม: ขอสิทธิ์ตอนเปิดแอปโดยผู้ใช้ไม่ได้กดอะไร → Chrome มือถือ/iPhone เมินคำขอ ผู้ใช้เลยไม่เคยเห็นป๊อปอัปให้อนุญาต
//       และถ้าเบราว์เซอร์เคยสมัครไว้แล้วจะไม่ส่งการสมัครให้เซิร์ฟเวอร์อีก (ล็อกอินคนละบัญชีบนเครื่องเดียวกัน = บัญชีใหม่ไม่ได้รับ push เลย)
// ตอนนี้: สมัครกับเซิร์ฟเวอร์ใหม่ "ทุกครั้ง" ที่เปิดแอปถ้าได้รับอนุญาตแล้ว และแสดงแถบให้กดเปิดการแจ้งเตือนเอง (การกดคือ user gesture ที่เบราว์เซอร์ยอมรับ)
function _pushSupported() {
  return ('serviceWorker' in navigator) && ('PushManager' in window) && ('Notification' in window);
}

async function requestPushPermission() {
  if (!_pushSupported()) return;
  if (Notification.permission === 'granted') subscribeUserToPush();
}

async function subscribeUserToPush() {
  try {
    if (!window.VAPID_PUBLIC_KEY || !window._userAuthed) return false;
    const registration = await navigator.serviceWorker.ready;
    let subscription = await registration.pushManager.getSubscription();
    if (!subscription) {
      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlB64ToUint8Array(window.VAPID_PUBLIC_KEY)
      });
      console.log('🟢 Push Notifications Subscribed');
    }
    // ส่งให้เซิร์ฟเวอร์ทุกครั้ง (บันทึกแบบไม่ซ้ำ): บัญชีนี้ต้องมีอุปกรณ์นี้ในรายการเสมอ
    const r = await apiFetch('/api/notifications/subscribe', { method: 'POST', body: JSON.stringify({ subscription }) });
    return !!(r && r.ok);
  } catch (err) {
    console.error('❌ Failed to subscribe to Push Notifications:', err);
    return false;
  }
}

async function enablePushNow() {
  const banner = document.getElementById('pushBanner');
  try {
    if (!_pushSupported()) { toast('เบราว์เซอร์นี้ไม่รองรับการแจ้งเตือน (iPhone: เพิ่มเว็บไว้ที่หน้าจอโฮมก่อน)', 'info'); return; }
    let perm = Notification.permission;
    if (perm === 'default') perm = await Notification.requestPermission();   // ถูกเรียกจากการกดปุ่ม → เบราว์เซอร์ยอมให้ขึ้นป๊อปอัป
    if (perm !== 'granted') { toast('ยังไม่ได้อนุญาตการแจ้งเตือน — กดไอคอนแม่กุญแจข้างชื่อเว็บ แล้วเลือก "อนุญาต" การแจ้งเตือน', 'error'); return; }
    const ok = await subscribeUserToPush();
    if (ok) {
      try {
        const reg = await navigator.serviceWorker.ready;
        reg.showNotification('เปิดการแจ้งเตือนแล้ว ✅', { body: 'จากนี้จะได้รับสายเข้าและข้อความแม้ไม่ได้เปิดแอป', icon: '/static/icon-192.png', tag: 'push_enabled' });
      } catch (e) { }
      toast('เปิดการแจ้งเตือนเรียบร้อย', 'success');
      banner && banner.remove();
    } else {
      toast('สมัครรับแจ้งเตือนไม่สำเร็จ ลองใหม่อีกครั้ง', 'error');
    }
  } catch (e) {
    toast('เปิดการแจ้งเตือนไม่สำเร็จ: ' + (e && e.message || e), 'error');
  }
}

async function maybeShowPushBanner() {
  try {
    if (document.getElementById('pushBanner') || !state.user) return;
    const st = await apiFetch('/api/notifications/subscribed');
    if (!st || !st.ok || !st.server_ready) return;                      // เซิร์ฟเวอร์ยังไม่ตั้งกุญแจ VAPID → ไม่มีอะไรให้เปิด
    if (_pushSupported() && Notification.permission === 'granted') {
      if (!st.count) subscribeUserToPush();                               // อนุญาตแล้วแต่เซิร์ฟเวอร์ยังไม่มีรายการ → สมัครเงียบๆ
      return;
    }
    let dismissed = 0;
    try { dismissed = parseInt(localStorage.getItem('orgchat_push_banner_dismissed') || '0', 10) || 0; } catch (e) { }
    if (Date.now() - dismissed < 3 * 24 * 3600 * 1000) return;
    const blocked = _pushSupported() && Notification.permission === 'denied';
    const el = document.createElement('div');
    el.id = 'pushBanner';
    el.className = 'ui';
    el.innerHTML = `
      <i data-lucide="bell-ring"></i>
      <div><b>ไม่พลาดสายเข้าและข้อความ</b>
        <small>${blocked ? 'เบราว์เซอร์บล็อกการแจ้งเตือนไว้ กดไอคอนข้างชื่อเว็บแล้วเลือกอนุญาต' : _pushSupported() ? 'รับแจ้งเตือนได้แม้ปิดแอปอยู่' : 'บน iPhone ให้เพิ่มเว็บนี้ไว้ที่หน้าจอโฮม แล้วเปิดจากไอคอนนั้น'}</small></div>
      ${blocked || !_pushSupported() ? '' : '<button type="button" class="ui-btn main" onclick="enablePushNow()">เปิดแจ้งเตือน</button>'}
      <button type="button" class="ui-icon" title="ปิด" aria-label="ปิด"><i data-lucide="x"></i></button>`;
    el.querySelector('.ui-icon').onclick = () => {
      try { localStorage.setItem('orgchat_push_banner_dismissed', String(Date.now())); } catch (e) { }
      el.remove();
    };
    document.body.appendChild(el);
    initIcons();
  } catch (e) { }
}

// QR Code Login State
let _qrInstance = null;
let _qrCountdownInterval = null;
let _qrPollInterval = null;

// failed = true: QR ใช้ไม่ได้แล้ว ให้แสดงปุ่มสร้างใหม่แทนเวลานับถอยหลัง
function setQRStatus(text, failed = false) {
  $('qrLoginModal')?.classList.toggle('is-failed', failed);
  if ($('qrStatusText')) $('qrStatusText').textContent = text;
  if (failed) {
    clearInterval(_qrPollInterval);
    clearInterval(_qrCountdownInterval);
  }
}

async function showQRLogin() {
  const loginForm = document.getElementById('loginFormBody');
  const qrModal = $('qrLoginModal');
  const loginFooter = $('loginFooter');
  if (!loginForm || !qrModal) return;

  loginForm.classList.add('hidden');
  if (loginFooter) loginFooter.classList.add('hidden');
  qrModal.classList.remove('hidden');
  setQRStatus('รอการสแกน...');
  if ($('qrCountdown')) $('qrCountdown').textContent = '5:00';

  // Generate QR token
  try {
    const res = await fetch('/api/qr/generate', { method: 'POST' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
      const errMsg = data.error || (res.status === 429 ? 'จำกัดจำนวนการสร้าง QR Code กรุณารอสักครู่' : 'ไม่สามารถสร้าง QR Code ได้');
      setQRStatus(errMsg, true);
      return;
    }

    const token = data.token;
    const qrUrl = `${window.location.origin}/qr-login/${token}`;
    const canvas = $('qrCodeCanvas');

    // Clear previous QR
    // สร้างรูปในเครื่องเท่านั้น ห้ามส่งลิงก์นี้ให้เว็บอื่นสร้าง เพราะมีโทเคนเข้าสู่ระบบ
    canvas.innerHTML = '';
    _qrInstance = new QRCode(canvas, {
      text: qrUrl,
      width: 200,
      height: 200,
      colorDark: '#1b1f27',
      colorLight: '#ffffff',
      correctLevel: QRCode.CorrectLevel.M
    });

    // Start countdown (5 minutes)
    let remaining = 300;
    const countdownEl = $('qrCountdown');

    if (_qrCountdownInterval) clearInterval(_qrCountdownInterval);
    _qrCountdownInterval = setInterval(() => {
      remaining--;
      const m = Math.floor(remaining / 60);
      const s = (remaining % 60).toString().padStart(2, '0');
      if (countdownEl) countdownEl.textContent = `${m}:${s}`;
      if (remaining <= 0) setQRStatus('QR หมดอายุแล้ว', true);
    }, 1000);

    // Start polling
    if (_qrPollInterval) clearInterval(_qrPollInterval);
    _qrPollInterval = setInterval(async () => {
      try {
        const pollRes = await fetch(`/api/qr/poll/${token}`);
        const pollData = await pollRes.json();

        if (pollData.ok && pollData.status === 'approved') {
          // SUCCESS!
          if (_qrPollInterval) clearInterval(_qrPollInterval);
          if (_qrCountdownInterval) clearInterval(_qrCountdownInterval);

          setQRStatus('อนุมัติแล้ว กำลังเข้าสู่ระบบ...');

          state.user = pollData.user;
          state.username = pollData.user;

          setTimeout(() => {
            if (!pollData.org_role) {
              window.location.href = '/onboarding';
              return;
            }
            $('loginOverlay').classList.add('hidden');
            const _qrName = _formatThaiHonorific(pollData.display_name || pollData.user);
      toast(`ยินดีต้อนรับ${_qrName ? ' ' + _qrName : ''} (QR Login)`, 'success');
            initAppContent();
            loadNotifications();
            loadChatList();
            loadUnreadCounts();
          }, 1000);
        } else if (!pollData.ok) {
          // 403 = องค์กรไม่อนุญาตให้เข้าด้วย QR ส่วนที่เหลือคือ token หมดอายุ
          setQRStatus(pollRes.status === 403 && pollData.error ? pollData.error : 'QR หมดอายุแล้ว', true);
        }
      } catch (e) {
        console.error('QR Poll error:', e);
      }
    }, 2000);

  } catch (e) {
    console.error('QR Login Error:', e);
    setQRStatus('ไม่สามารถสร้าง QR Code ได้', true);
  }

  lucide.createIcons();
}

function hideQRLogin() {
  const loginForm = document.getElementById('loginFormBody');
  const qrModal = $('qrLoginModal');
  const loginFooter = $('loginFooter');

  if (loginForm) loginForm.classList.remove('hidden');
  if (qrModal) qrModal.classList.add('hidden');
  if (loginFooter) loginFooter.classList.remove('hidden');

  // Cleanup
  if (_qrPollInterval) clearInterval(_qrPollInterval);
  if (_qrCountdownInterval) clearInterval(_qrCountdownInterval);
}

// ─── QR Code Scanner (Camera) ─────────────────────────────
let _html5QrScanner = null;

function openQRScanner() {
  $('qrScannerModal').classList.remove('hidden');
  _html5QrScanner = new Html5Qrcode('qrScannerView');
  _html5QrScanner.start({ facingMode: 'environment' }, { fps: 10, qrbox: { width: 250, height: 250 }, aspectRatio: 1 }, text => {
    closeQRScanner();
    if (text.includes('/qr-login/')) location.href = text;
    else toast('QR นี้ใช้ไม่ได้ ให้สแกน QR ที่หน้าเข้าสู่ระบบของ OrgChat', 'error');
  }, () => { /* ยังไม่เจอ QR */ }).catch(() => {
    _html5QrScanner = null;
    $('qrScannerModal').classList.add('hidden');
    toast('เปิดกล้องไม่ได้ อนุญาตให้ใช้กล้องในเบราว์เซอร์ก่อน', 'error');
  });
}

function closeQRScanner() {
  $('qrScannerModal').classList.add('hidden');
  const scanner = _html5QrScanner;
  _html5QrScanner = null;
  if (scanner) scanner.stop().then(() => scanner.clear()).catch(console.error);
}

// ─── Leave Management ─────────────────────────────────────

let _currentCalendarYear = new Date().getFullYear();
let _currentCalendarMonth = new Date().getMonth() + 1; // 1-12

function canSeeTeamLeaveCalendar() {
  return !!(state.isSuperAdmin || state.isOrgOwner || state.canViewLeaveCalendar || state.isTeamLead);
}

let _leaveApproveCache = [];
async function loadLeaveApprovePane() {
  const listEl = $('leaveApproveList');
  if (!listEl) return;
  if (!(state.isSuperAdmin || state.isOrgOwner || state.canManageLeave)) {
    listEl.innerHTML = '<p class="ui-empty">คุณไม่มีสิทธิ์อนุมัติคำขอลา</p>';
    return;
  }
  try {
    const res = await apiFetch('/api/admin/leave/all');
    if (!res.ok) throw new Error(res.error || 'โหลดข้อมูลไม่สำเร็จ');
    _leaveApproveCache = res.leaves || [];
    const pendingCnt = _leaveApproveCache.filter(l => l.status === 'pending').length;
    if ($('leaveApproveBadge')) $('leaveApproveBadge').textContent = pendingCnt ? `(${pendingCnt})` : '';
    renderLeaveApprovePane();
  } catch (e) {
    listEl.innerHTML = `<p class="ui-empty">เปิดคำขอลาไม่ได้: ${escHtml(e.message)}</p>`;
  }
}
window.loadLeaveApprovePane = loadLeaveApprovePane;

function renderLeaveApprovePane() {
  const listEl = $('leaveApproveList');
  if (!listEl) return;
  const st = ($('leaveApproveStatusFilter')?.value || '').trim();
  const q = ($('leaveApproveSearch')?.value || '').trim().toLowerCase();
  const items = _leaveApproveCache.filter(l =>
    (!st || l.status === st) &&
    (!q || [l.display_name, l.username, l.reason, l.department, l.type].join(' ').toLowerCase().includes(q))
  );
  const fmtD = s => s ? new Date(`${s}T00:00`).toLocaleDateString('th-TH', { day: 'numeric', month: 'short' }) : '';
  const myUser = String(state.user || state.username || '').toLowerCase();
  listEl.innerHTML = items.map(l => {
    const isSelf = String(l.username || '').toLowerCase() === myUser;
    return `
    <div class="ui-row wrap">
      <span class="grow">
        <b>${escHtml(l.display_name || l.username)} <span class="ui-tag">${escHtml(leaveTypeName(l.type))}</span></b>
        <small>${fmtD(l.start_date)}${l.end_date && l.end_date !== l.start_date ? ` – ${fmtD(l.end_date)}` : ''}${l.duration_days ? ` (${l.duration_days} วัน)` : ''}${l.department ? ` · ${escHtml(l.department)}` : ''}</small>
        ${l.reason ? `<small>${escHtml(l.reason)}</small>` : ''}
      </span>
      ${l.status === 'pending' ? (isSelf
        ? `<span class="ui-tag">คำขอของคุณ · รอผู้อื่นอนุมัติ</span>`
        : `<button type="button" class="ui-btn danger" onclick="decideLeaveFromPane(${Number(l.id)}, 'rejected')">ไม่อนุมัติ</button>
        <button type="button" class="ui-btn main" onclick="decideLeaveFromPane(${Number(l.id)}, 'approved')">อนุมัติ</button>`)
      : `<span class="ui-tag ${l.status === 'approved' ? 'ok' : 'bad'}">${l.status === 'approved' ? 'อนุมัติแล้ว' : 'ไม่อนุมัติ'}</span>`}
    </div>`;
  }).join('') || '<p class="ui-empty">ไม่พบคำขอลาที่ตรงกับเงื่อนไข</p>';
}
window.renderLeaveApprovePane = renderLeaveApprovePane;

async function decideLeaveFromPane(id, status) {
  if (status === 'rejected' && !await showConfirm('ไม่อนุมัติการลา', 'พนักงานจะได้รับแจ้งเตือน', { confirmText: 'ไม่อนุมัติ', type: 'danger' })) return;
  try {
    const res = await apiFetch('/api/admin/leave/status', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id, status })
    });
    if (!res.ok) throw new Error(res.error || 'บันทึกไม่สำเร็จ');
    toast('บันทึกผลพิจารณาแล้ว', 'success');
    await loadLeaveApprovePane();
    if (canSeeTeamLeaveCalendar()) loadTeamLeaveCalendar();
  } catch (e) {
    toast(e.message || 'บันทึกไม่สำเร็จ', 'error');
  }
}
window.decideLeaveFromPane = decideLeaveFromPane;

async function loadLeaveData() {
  await loadMyLeaves();
  if (canSeeTeamLeaveCalendar()) {
    await loadTeamLeaveCalendar();
  }
  if (state.isSuperAdmin || state.isOrgOwner || state.canManageLeave) {
    loadLeaveApprovePane();
  }
  initLeaveForm();
}

async function changeTeamCalendarMonth(delta) {
  _currentCalendarMonth += delta;
  if (_currentCalendarMonth < 1) {
    _currentCalendarMonth = 12;
    _currentCalendarYear -= 1;
  } else if (_currentCalendarMonth > 12) {
    _currentCalendarMonth = 1;
    _currentCalendarYear += 1;
  }
  await loadTeamLeaveCalendar();
}

function renderTeamLeaveGrid(events, isAdmin, scope) {
  const grid = $('teamLeaveCalendarGrid');
  if (!grid) return;
  const titleEl = $('leaveCalendarTitle');
  if (titleEl) {
    titleEl.textContent = scope === 'team' ? 'ปฏิทินวันลาทีมของฉัน' : 'ปฏิทินวันลาของทีม';
  }
  const onDay = day => events.filter(e => e.status !== 'rejected' && day >= e.start_date && day <= (e.end_date || e.start_date));
  const who = e => isAdmin ? e.display_name || e.username : leaveTypeName(e.type);
  grid.innerHTML = monthGridHtml(_currentCalendarYear, _currentCalendarMonth - 1, day => {
    const items = onDay(day);
    return items.slice(0, 2).map(e => `<span class="ev ${e.status === 'pending' ? 'wait' : ''}">${escHtml(who(e))}</span>`).join('') + (items.length > 2 ? `<small>อีก ${items.length - 2}</small>` : '');
  });
  grid.onclick = e => {
    const day = e.target.closest('button.day');
    if (!day || !onDay(day.dataset.date).length) return;
    openInfoModal(`ลาวันที่ ${new Date(day.dataset.date + 'T00:00').toLocaleDateString('th-TH', { day: 'numeric', month: 'long' })}`, onDay(day.dataset.date).map(l => leaveRowHtml(l, l.display_name || l.username)).join(''));
  };
}

async function loadTeamLeaveCalendar() {
  if (!canSeeTeamLeaveCalendar()) {
    const grid = $('teamLeaveCalendarGrid');
    if (grid) grid.innerHTML = '<p class="ui-empty">คุณไม่มีสิทธิ์ดูปฏิทินวันลาของทีม</p>';
    return;
  }
  const month = `${_currentCalendarYear}-${String(_currentCalendarMonth).padStart(2, '0')}`;
  $('teamCalendarMonthLabel').textContent = new Date(_currentCalendarYear, _currentCalendarMonth - 1).toLocaleDateString('th-TH', { month: 'long', year: 'numeric' });
  try {
    const res = await apiFetch(`/api/leave/team-calendar?month=${month}`);
    if (!res.ok) throw new Error(res.error);
    renderTeamLeaveGrid(res.events || [], !!res.is_admin, res.scope || 'org');
  } catch (e) {
    const msg = (e && e.message && e.message.includes('ไม่มีสิทธิ์')) ? e.message : 'โหลดปฏิทินไม่สำเร็จ ลองใหม่อีกครั้ง';
    $('teamLeaveCalendarGrid').innerHTML = `<p class="ui-empty">${escHtml(msg)}</p>`;
  }
}

let _leaveFormInitialized = false;
function initLeaveForm() {
  if (_leaveFormInitialized) return;
  const form = $('leaveRequestForm');
  if (form) {
    form.onsubmit = async (e) => {
      e.preventDefault();
      const lType = $('leaveType').value;
      const sDate = $('leaveStartDate').value;
      const eDate = $('leaveEndDate').value;
      const reason = $('leaveReason').value;

      if (!sDate || !eDate) {
        toast("กรุณาระบุวันที่เริ่มและสิ้นสุด", "error");
        return;
      }

      const submitBtn = form.querySelector('button[type="submit"]') || form.querySelector('.btn-primary');
      if (submitBtn) {
        if (submitBtn.disabled) return;
        submitBtn.disabled = true;
        submitBtn.dataset.origText = submitBtn.textContent;
        submitBtn.textContent = "กำลังส่ง";
      }

      try {
        const res = await fetch('/api/leave/request', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ type: lType, start_date: sDate, end_date: eDate, reason: reason })
        });
        const data = await res.json();
        if (data.ok) {
          toast("ส่งคำขอลาแล้ว", "success");
          form.reset();
          loadMyLeaves();
          loadTeamLeaveCalendar();
        } else {
          toast(data.error || "เกิดข้อผิดพลาด", "error");
        }
      } catch (err) {
        console.error(err);
        toast("ไม่สามารถติดต่อเซิร์ฟเวอร์ได้", "error");
      } finally {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = submitBtn.dataset.origText || "ส่งคำขอลา";
        }
      }
    };
    _leaveFormInitialized = true;
  }
}

async function loadMyLeaves() {
  const list = $('leaveHistoryList');
  if (!list) return;

  try {
    const [leavesRes, balanceRes] = await Promise.all([
      fetch('/api/leave/my').then(r => r.json()).catch(() => ({ ok: false })),
      fetch('/api/leave/balance').then(r => r.json()).catch(() => ({ ok: false }))
    ]);

    if (leavesRes.ok) {
      renderLeaveHistory(leavesRes.leaves);
    }
    if (balanceRes.ok && balanceRes.balance) {
      updateLeaveQuotaDashboard(balanceRes.balance);
    }
  } catch (err) {
    console.error(err);
  }
}

function updateLeaveQuotaDashboard(balance) {
  if (!balance || !balance.quotas) return;
  $('leaveQuotaYear').textContent = (balance.year || new Date().getFullYear()) + 543;
  for (const [key, item] of Object.entries(balance.quotas)) {
    if (!$(`${key}Remaining`)) continue;
    $(`${key}Remaining`).textContent = item.remaining;
    $(`${key}Max`).textContent = item.max;
  }
}

const LEAVE_TYPES = { sick: 'ลาป่วย', personal: 'ลากิจ', vacation: 'ลาพักร้อน', military: 'ลาเกณฑ์ทหาร', maternity: 'ลาคลอด', other: 'ลาอื่นๆ' };
const leaveTypeName = type => LEAVE_TYPES[String(type || 'other').toLowerCase()] || type;

function leaveRowHtml(l, name = '') {
  const d = s => new Date(s + 'T00:00').toLocaleDateString('th-TH', { day: 'numeric', month: 'short', year: '2-digit' });
  const [css, status] = { approved: ['ok', 'อนุมัติแล้ว'], rejected: ['bad', 'ไม่อนุมัติ'] }[l.status] || ['warn', 'รออนุมัติ'];
  return `
    <div class="ui-row">
      <span class="grow"><b>${escHtml(name ? `${name} · ${leaveTypeName(l.type)}` : leaveTypeName(l.type))}</b><span>${d(l.start_date)}${l.end_date && l.end_date !== l.start_date ? ' ถึง ' + d(l.end_date) : ''}</span>${l.reason ? `<small>${escHtml(l.reason)}</small>` : ''}</span>
      <span class="ui-tag ${css}">${status}</span>
      <button type="button" class="ui-icon" onclick="openLeaveComments(${Number(l.id)})" title="ข้อความ" aria-label="ข้อความเรื่องการลานี้"><i data-lucide="message-circle"></i></button>
    </div>`;
}

function renderLeaveHistory(leaves) {
  $('leaveHistoryList').innerHTML = leaves.map(l => leaveRowHtml(l)).join('') || '<p class="ui-empty">ยังไม่เคยขอลา</p>';
  initIcons();
}

// ─── Leave Comment System ─────────────────────────────

async function openLeaveComments(leaveId) {
  const modal = $('leaveCommentModal');
  const list = $('leaveCommentList');
  const inputId = $('leaveCommentId');

  if (!modal || !list || !inputId) return;

  inputId.value = leaveId;
  list.innerHTML = '<p class="ui-empty">กำลังโหลด</p>';
  modal.classList.remove('hidden');

  try {
    const res = await fetch(`/api/leave/comments/${leaveId}`);
    const data = await res.json();
    if (data.ok) {
      renderLeaveComments(data.comments);
    }
  } catch (err) {
    console.error(err);
    list.innerHTML = '<p class="ui-empty">โหลดข้อความไม่สำเร็จ ลองใหม่อีกครั้ง</p>';
  }
}

function renderLeaveComments(comments) {
  const list = $('leaveCommentList');
  list.innerHTML = comments.map(c => `
    <div class="ui-row"><span class="grow"><b>${escHtml(c.display_name || c.username)}</b><span>${escHtml(c.comment)}</span><small>${serverDate(c.timestamp).toLocaleString('th-TH', { dateStyle: 'medium', timeStyle: 'short' })}</small></span></div>`).join('') || '<p class="ui-empty">ยังไม่มีข้อความ</p>';
  list.scrollTop = list.scrollHeight;
}

// Initialize Comment Form
(function initCommentForm() {
  const form = $('leaveCommentForm');
  if (form) {
    form.onsubmit = async (e) => {
      e.preventDefault();
      const lid = $('leaveCommentId').value;
      const comment = $('leaveCommentInput').value.trim();
      if (!lid || !comment) return;

      try {
        const res = await fetch('/api/leave/comment', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ leave_id: lid, comment: comment })
        });
        const data = await res.json();
        if (data.ok) {
          $('leaveCommentInput').value = '';
          openLeaveComments(lid); // Refresh
        }
      } catch (err) {
        console.error(err);
        toast("ส่งข้อความล้มเหลว", "error");
      }
    };
  }
})();

window.changeTeamCalendarMonth = changeTeamCalendarMonth;
window.loadTeamLeaveCalendar = loadTeamLeaveCalendar;

document.addEventListener('DOMContentLoaded', () => {
  // ─── Authentication Logic ───────────────────
  const loginBtn = $('loginBtn');
  if (loginBtn) loginBtn.onclick = initAuth;
  // Resume 2FA challenge redirected from LINE / Google / join_org flow
  if (window._pending2FA && window._pending2FA.pre_auth_token && typeof handle2FAChallenge === 'function') {
    const _p2fa = window._pending2FA;
    window._pending2FA = null;
    handle2FAChallenge(_p2fa.pre_auth_token, _p2fa.totp_type, { hasEmail: _p2fa.has_email, emailMasked: _p2fa.email_masked });
    if (window.location.search.includes('require_2fa=')) {
      const _u = new URL(window.location.href);
      _u.searchParams.delete('require_2fa');
      history.replaceState(null, '', _u.pathname + _u.search + _u.hash);
    }
    return;
  }
  // พิมพ์ได้ทันทีบนคอม ส่วนจอสัมผัสไม่โฟกัส เพราะคีย์บอร์ดจะเด้งมาบังฟอร์ม
  if (!loginOverlay.classList.contains('hidden') && document.activeElement === document.body && matchMedia('(pointer: fine)').matches) {
    loginUsername.focus({ preventScroll: true });
  }

});

async function initAuth() {
  const userEl = $('loginUsername');
  const passEl = $('loginPassword');
  const btn = $('loginBtn');
  const errorEl = $('loginError');

  if (!userEl || !passEl || !btn) return;

  const username = userEl.value.trim();
  const password = passEl.value.trim();

  if (!username || !password) {
    showLoginError(username ? 'กรุณากรอกรหัสผ่าน' : password ? 'กรุณากรอกชื่อผู้ใช้' : 'กรุณากรอกชื่อผู้ใช้และรหัสผ่าน');
    (username ? passEl : userEl).focus();
    return;
  }

  const originalText = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<i data-lucide="loader-2" class="w-5 h-5 animate-spin inline-block mr-2"></i> กำลังตรวจสอบ...`;
  if (errorEl) errorEl.classList.add('hidden');

  try {
    const data = await apiFetch('/api/login', {
      method: 'POST',
      body: JSON.stringify({ username, password })
    });

    if (data.requires_2fa || data.require_2fa) {
      handle2FAChallenge(data.pre_auth_token, data.totp_type, { hasEmail: data.has_email, emailMasked: data.email_masked });
      btn.disabled = false;
      btn.innerHTML = originalText;
      return;
    }

    if (data.ok) {
      state.user = data.user;
      state.username = (typeof data.user === 'object') ? data.user.username : data.user;

      if (!data.has_org) {
        window.location.href = '/onboarding';
        return;
      }
      if (data.requires_org_selection && Array.isArray(data.orgs) && data.orgs.length >= 2) {
        showOrgSelectionPanel(data.orgs, data.email || state.username);
        btn.disabled = false;
        btn.innerHTML = originalText;
        return;
      }

      const _welcomeName = _formatThaiHonorific(data.display_name || (data.user && data.user.display_name) || state.displayName || state.username);
      toast(`ยินดีต้อนรับ${_welcomeName ? ' ' + _welcomeName : ''}`, 'success');

      // Reload page so browser receives and attaches all session cookies cleanly
      setTimeout(() => {
        if (window.location.pathname === '/onboarding') {
          window.location.href = '/';
        } else {
          window.location.reload();
        }
      }, 500);
    } else {
      showLoginError(data.error || 'ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง');
    }
  } catch (e) {
    console.error('Login error:', e);
    // ข้อความจากเซิร์ฟเวอร์ (เช่น รหัสผ่านไม่ถูกต้อง = HTTP 401) ให้แสดงตรง ๆ ส่วนข้อผิดพลาดเครือข่ายใช้ข้อความทั่วไป
    const _em = (e && e.message && !/failed to fetch|networkerror|load failed/i.test(e.message)) ? e.message : 'การเชื่อมต่อล้มเหลว กรุณาลองใหม่อีกครั้ง';
    showLoginError(_em);
  } finally {
    btn.disabled = false;
    btn.innerHTML = originalText;
    lucide.createIcons();
  }
}


// ─── Smart Dashboard Utilities [NEW] ────────────────

// Weather Intelligence (uses Organization's pinned office coordinates when configured)
async function fetchWeather() {
  try {
    const loc = state.officeLocation;
    const lat = (loc && loc.configured && loc.lat != null) ? Number(loc.lat) : 13.7563;
    const lon = (loc && loc.configured && loc.lng != null) ? Number(loc.lng) : 100.5018;
    const locLabel = (loc && loc.configured && loc.label) ? loc.label : 'กรุงเทพมหานคร';
    if ($('weatherLocLabel')) $('weatherLocLabel').textContent = `· ${locLabel}`;
    if ($('weatherTitle')) $('weatherTitle').textContent = `พยากรณ์อากาศ ${locLabel}`;

    const weatherUrl = `https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&current=temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,uv_index&hourly=temperature_2m,weather_code&daily=weather_code,temperature_2m_max,temperature_2m_min&timezone=Asia%2FBangkok&forecast_days=7`;
    const aqUrl = `https://air-quality-api.open-meteo.com/v1/air-quality?latitude=${lat}&longitude=${lon}&current=pm2_5,us_aqi&timezone=Asia%2FBangkok`;

    const [wRes, aqRes] = await Promise.allSettled([cachedFetch(weatherUrl), cachedFetch(aqUrl)]);

    let data = null;
    if (wRes.status === 'fulfilled' && wRes.value.ok) {
      data = await wRes.value.json();
    }

    let aqData = null;
    if (aqRes.status === 'fulfilled' && aqRes.value.ok) {
      try {
        aqData = await aqRes.value.json();
      } catch (_) { }
    }

    if (data && data.current) {
      const temp = Math.round(data.current.temperature_2m);
      const feels = Math.round(data.current.apparent_temperature);
      const humidity = data.current.relative_humidity_2m;
      const rain = data.current.precipitation;
      const uv = data.current.uv_index;
      const code = data.current.weather_code;

      // Update Dashboard Card
      if ($('currentTemp')) $('currentTemp').textContent = `${temp}°C`;
      if ($('dashFeelsLike')) $('dashFeelsLike').textContent = `${feels}°C`;
      if ($('dashHumidity')) $('dashHumidity').textContent = `${humidity}%`;
      if ($('dashUV')) {
        $('dashUV').textContent = uv != null ? uv.toFixed(1) : '--';
        $('dashUV').className = uv > 6 ? 'bad' : uv > 3 ? 'warn' : 'ok';
      }
      if ($('rainChance')) $('rainChance').textContent = `${rain} มม.`;

      // Update PM 2.5
      const pm25El = $('dashPM25');
      if (pm25El) {
        const pmVal = aqData?.current?.pm2_5;
        if (pmVal != null && !isNaN(pmVal)) {
          pm25El.textContent = Number(pmVal).toFixed(1);
          pm25El.className = pmVal > 50 ? 'bad' : pmVal > 25 ? 'warn' : 'ok';
        } else {
          pm25El.textContent = '--';
        }
      }

      const condition = getWeatherCondition(code);
      if ($('weatherCondition')) $('weatherCondition').textContent = condition;
      if ($('sky')) {
        $('sky').classList.toggle('rain', code >= 51);
        $('sky').classList.toggle('clear', code === 0);
      }

      const now = new Date();
      if ($('weatherLastUpdate')) $('weatherLastUpdate').textContent = `${now.getHours().toString().padStart(2, '0')}:${now.getMinutes().toString().padStart(2, '0')}`;

      // Store globally for detail modal
      window._weatherData = data;
      window._airQualityData = aqData;
      if (typeof state !== 'undefined') {
        state.weather = data;
        state.airQuality = aqData;
      }

      if (typeof lucide !== 'undefined') lucide.createIcons();
    }
  } catch (err) {
    console.error('Weather fetch error:', err);
  }
}

function getWeatherCondition(code) {
  const map = {
    0: 'ท้องฟ้าแจ่มใส', 1: 'เมฆบางส่วน', 2: 'เมฆเป็นส่วนมาก', 3: 'เมฆครึ้ม',
    45: 'หมอกลง', 48: 'หมอกน้ำค้างแข็ง',
    51: 'ฝนปรอยๆ เบาๆ', 53: 'ฝนปรอยๆ ปานกลาง', 55: 'ฝนปรอยๆ หนาแน่น',
    61: 'ฝนตกเล็กน้อย', 63: 'ฝนตกปานกลาง', 65: 'ฝนตกหนัก',
    80: 'ฝนโปรยปรายเล็กน้อย', 81: 'ฝนโปรยปรายรุนแรง',
    95: 'พายุฝนฟ้าคะนอง'
  };
  return map[code] || 'อากาศแปรปรวน';
}

function showWeatherDetail() {
  const modal = $('weatherDetailModal');
  if (!modal) return;
  const d = window._weatherData;
  if (!d) {
    fetchWeather().then(() => { if (window._weatherData) showWeatherDetail(); });
    return;
  }
  modal.classList.remove('hidden');

  for (const [to, from] of [['detailFeelsLike', 'dashFeelsLike'], ['detailHumidity', 'dashHumidity'], ['detailUV', 'dashUV'], ['detailPM25', 'dashPM25']]) {
    if ($(to) && $(from)) {
      $(to).textContent = $(from).textContent;
      $(to).className = $(from).className;
    }
  }

  const thisHour = new Date().getHours();
  if ($('hourlyForecastList') && d.hourly?.time) {
    $('hourlyForecastList').innerHTML = d.hourly.time.slice(0, 24).map((t, i) => {
      const hour = new Date(t).getHours();
      return hour < thisHour ? '' : `
        <div><small>${hour === thisHour ? 'ตอนนี้' : hour + ':00'}</small><i data-lucide="${getWeatherIcon(d.hourly.weather_code[i])}"></i><b>${Math.round(d.hourly.temperature_2m[i])}°</b></div>`;
    }).join('');
  }

  if ($('dailyForecastList') && d.daily?.time) {
    $('dailyForecastList').innerHTML = d.daily.time.map((t, i) => `
      <div class="ui-row">
        <i data-lucide="${getWeatherIcon(d.daily.weather_code[i])}"></i>
        <span class="grow"><b>${i ? new Date(t).toLocaleDateString('th-TH', { weekday: 'long' }) : 'วันนี้'}</b><small>${getWeatherCondition(d.daily.weather_code[i])}</small></span>
        <span>${Math.round(d.daily.temperature_2m_min[i])}° ถึง <b>${Math.round(d.daily.temperature_2m_max[i])}°</b></span>
      </div>`).join('');
  }

  if (typeof lucide !== 'undefined') lucide.createIcons();
}

function getWeatherIcon(code) {
  if (code === 0) return 'sun';
  if (code <= 3) return 'cloud-sun';
  if (code <= 48) return 'cloud';
  if (code <= 65) return 'cloud-rain';
  if (code <= 82) return 'cloud-drizzle';
  return 'cloud-lightning';
}

// Lunch Randomizer Logic
async function openLunchModal() {
  $('lunchModal')?.classList.remove('hidden');
  loadLunchPlaces();
}

async function loadLunchPlaces() {
  try {
    const data = await apiFetch('/api/lunch/all');
    if (data.ok) {
      state.lunchPlaces = data.places;
      renderLunchList();
    }
  } catch (e) {
    console.error('loadLunchPlaces error:', e);
  }
}

function renderLunchList() {
  const container = $('lunchPlaceList');
  if (!container || !state.lunchPlaces) return;
  container.innerHTML = state.lunchPlaces.map(p => `
    <div class="ui-row">
      <span class="grow"><b>${escHtml(p.name)}</b><small>${escHtml(p.type || 'ทั่วไป')}</small></span>
      <button type="button" class="ui-icon" onclick="deleteLunchPlace(${p.id})" title="ลบร้านนี้" aria-label="ลบร้าน ${escHtml(p.name)}"><i data-lucide="trash-2"></i></button>
    </div>`).join('') || '<p class="ui-empty">ยังไม่มีร้าน</p>';
  lucide.createIcons();
}

async function rollLunch() {
  const btn = $('lunchRollBtn'), card = $('lunchCard'), name = $('dashLunchPlaceName'), placeType = $('dashLunchPlaceType');
  if (!btn || !card || !name) return;
  btn.disabled = true;
  card.classList.remove('landed');
  card.classList.add('rolling');
  if (placeType) placeType.textContent = '';
  let timer;
  try {
    if (!state.lunchPlaces) await loadLunchPlaces();
    const names = (state.lunchPlaces || []).map(p => p.name);
    let i = 0;
    if (names.length > 1) timer = setInterval(() => { name.textContent = names[i++ % names.length]; }, 90);
    const [data] = await Promise.all([apiFetch('/api/lunch/random'), new Promise(r => setTimeout(r, 900))]);
    if (!data.ok || !data.place) throw new Error('no place');
    clearInterval(timer);
    name.textContent = data.place.name;
    if (placeType) placeType.textContent = [data.place.type, data.place.location].filter(Boolean).join(' · ');
    btn.textContent = 'สุ่มใหม่';
    card.classList.add('landed');
  } catch (e) {
    toast('สุ่มร้านไม่สำเร็จ ลองใหม่อีกครั้ง', 'error');
  }
  clearInterval(timer);
  card.classList.remove('rolling');
  btn.disabled = false;
}

function addLunchPlacePrompt() {
  openFormModal('เพิ่มร้าน', `
    <label>ชื่อร้าน<input class="ui-input" name="name" required autocomplete="off"></label>
    <label>ประเภทอาหาร<input class="ui-input" name="type" placeholder="เช่น ตามสั่ง ก๋วยเตี๋ยว" autocomplete="off"></label>`,
  async f => {
    await apiSend('/api/lunch/add', 'POST', { name: f.elements.name.value.trim(), type: f.elements.type.value.trim() || 'อาหารทั่วไป' });
    loadLunchPlaces();
  }, { ok: 'เพิ่ม' });
}

async function deleteLunchPlace(id) {
  if (!await askFirst('ลบร้านนี้ใช่ไหม')) return;
  try {
    const res = await apiFetch(`/api/lunch/delete/${id}`, { method: 'DELETE' });
    if (res.ok) {
      toast('ลบร้านอาหารเรียบร้อยแล้ว', 'info');
      loadLunchPlaces();
    }
  } catch (e) {
    toast('ลบไม่สำเร็จครับ (ต้องการสิทธิ์ Admin)', 'error');
  }
}

// --- Window Exports ---
window.rollLunch = rollLunch;
window.openLunchModal = openLunchModal;
window.addLunchPlacePrompt = addLunchPlacePrompt;
window.deleteLunchPlace = deleteLunchPlace;
window.showWeatherDetail = showWeatherDetail;
window.fetchWeather = fetchWeather;

// New Admin Exports
window.selectPersona = selectPersona;

// ═══════════════════════════════════════════════════════════════
// ─── ชวนอัปเกรด: บันได 3 ขั้นบอกว่าอยู่ขั้นไหนและต้องขึ้นไปขั้นไหน ───
function showUpgradePrompt({ error, message, current_plan = 'free', required_plan, used, limit }) {
  $('upgradeModal')?.remove();
  const plans = ['free', 'pro', 'business'], names = ['Free', 'Pro', 'Ultra'];
  const now = Math.max(0, plans.indexOf(current_plan));
  const next = Math.max(now + 1, plans.indexOf(required_plan));
  const full = error === 'usage_limit_reached';
  const text = full ? `เดือนนี้ใช้ครบ${limit ? ` ${Number(limit).toLocaleString()} ครั้ง` : 'โควตา'}แล้ว${next < 3 ? ' อัปเกรดเพื่อใช้ต่อได้ทันที' : ''}`
    : new DOMParser().parseFromString(message || 'อัปเกรดเพื่อใช้งานส่วนนี้', 'text/html').body.textContent;

  const modal = Object.assign(document.createElement('div'), { id: 'upgradeModal', className: 'ui ui-modal ask' });
  modal.innerHTML = `
    <div role="dialog" aria-modal="true" aria-labelledby="upgradeTitle">
      <div class="up-steps" aria-hidden="true">${names.map((n, i) => `<span class="${i === now ? 'now' : i === next ? 'next' : ''}"><em>${i === now ? 'ตอนนี้' : ''}</em><b>${n}</b></span>`).join('')}</div>
      <header><h2 id="upgradeTitle">${full ? 'ใช้ครบโควตาแล้ว' : next < 3 ? `ส่วนนี้อยู่ในแพ็กเกจ ${names[next]}` : 'แพ็กเกจนี้ยังใช้ส่วนนี้ไม่ได้'}</h2></header>
      <p class="body">${escHtml(text)}</p>
      <footer><button type="button" class="ui-btn" data-close>ไว้ก่อน</button><button type="button" class="ui-btn main">ดูแพ็กเกจ</button></footer>
    </div>`;
  modal.querySelector('[data-close]').onclick = () => modal.remove();
  modal.querySelector('.main').onclick = () => { modal.remove(); showView('plan'); };
  document.body.append(modal);
  modal.querySelector('.main').focus();

  sendBtn.disabled = msgInput.disabled = state.sending = false;
}

// ─── แถบบอกว่าเน็ตหลุด (หน่วง 3.5 วิ เพื่อไม่ให้กระพริบตอนสลับสัญญาณหรือปลุกหน้าจอมือถือ) ───
let _connBannerTimer = null;
function _cancelConnBannerTimer() {
  if (_connBannerTimer) {
    clearTimeout(_connBannerTimer);
    _connBannerTimer = null;
  }
}
function _scheduleConnBanner() {
  _cancelConnBannerTimer();
  _connBannerTimer = setTimeout(() => {
    _connBannerTimer = null;
    if (!document.hidden && socket && !socket.connected) _showConnBanner();
  }, 3500);
}
function _showConnBanner() {
  if ($('_connBanner')) return;
  document.body.prepend(Object.assign(document.createElement('div'), { id: '_connBanner', role: 'status', textContent: 'การเชื่อมต่อขาดหาย กำลังต่อใหม่' }));
}
function _hideConnBanner() {
  _cancelConnBannerTimer();
  $('_connBanner')?.remove();
}




window.showQRLogin = showQRLogin;
window.hideQRLogin = hideQRLogin;
window.openQRScanner = openQRScanner;
if (typeof closeQRScanner === 'function') window.closeQRScanner = closeQRScanner;

document.addEventListener('DOMContentLoaded', () => {
  // 🌐 Hash Routing Support (e.g. #admin, #plan, #super-admin, #line-groups, #kb?file_id=...)
  function handleHashRoute() {
    const raw = window.location.hash.replace(/^#/, '').trim();
    let view = raw;
    let fileId = new URLSearchParams(window.location.search).get('file_id');

    if (raw.includes('?')) {
      const parts = raw.split('?');
      view = parts[0];
      const hashParams = new URLSearchParams(parts[1]);
      if (hashParams.get('file_id')) {
        fileId = hashParams.get('file_id');
      }
    }

    if (fileId) {
      window._targetHighlightFileId = fileId;
    }

    let _scrollToFlex = false;
    let _orgSubTab = null;
    let _openTeamChat = false;
    if (view === 'messages' || view === 'team-chat') {
      view = 'home';
      _openTeamChat = true;
    } else if (view === 'flex-card' || view === 'flex-designer' || view === 'flex' || view === 'line-card' || view === 'line-manager') {
      view = 'line-groups';
      _scrollToFlex = true;
    } else if (/^post-\d+$/.test(view)) {
      view = 'feed';
    } else if (view.startsWith('view=')) {
      view = view.slice(5);
    } else if (view === 'org-announcements') {
      view = 'org';
      _orgSubTab = 'announcements';
    } else if (view === 'org-leave') {
      view = 'org';
      _orgSubTab = 'leave';
    }

    // Never strand user on a blank page if hash doesn't match an existing #view-* section
    if (view && !document.getElementById(`view-${view}`)) {
      view = 'home';
    }

    if (view) {
      setTimeout(() => {
        if (typeof switchView === 'function') {
          switchView(view);
        }
        if (_openTeamChat && typeof openMobileChat === 'function') {
          setTimeout(() => openMobileChat(), 120);
        }
        if (_orgSubTab && typeof switchOrgTab === 'function') {
          setTimeout(() => switchOrgTab(_orgSubTab), 300);
        }
        if (_scrollToFlex) {
          setTimeout(() => {
            switchLineSubTab('flex');
          }, 300);
        }
        if (fileId && typeof highlightKbFile === 'function') {
          setTimeout(() => highlightKbFile(fileId), 600);
        }
      }, 250);
    }
  }
  handleHashRoute();
  window.addEventListener('hashchange', handleHashRoute);
});



window.handleGoogleLogin = handleGoogleLogin;
