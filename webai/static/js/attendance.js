/**
 * OrgChat AI - Web Time Attendance & GPS Clock-in System
 * Handles real-time clock, GPS Geolocation, Clock-in/Clock-out, Daily Summary, and History.
 */

let attendanceOfficeConfig = null;
let currentAttendanceState = null;
let attendanceTimerInterval = null;
let userCurrentCoords = null;

const ATT_STATUS = { on_time: ['ok', 'ตรงเวลา'], late: ['bad', 'เข้าสาย'], outside_geofence: ['warn', 'นอกพื้นที่'] };
// ชั่วโมงทศนิยมเป็น ชม:นาที แบบเดียวกับ "ทำงานวันนี้" เช่น 0.83 เป็น 0:50
const attHm = hours => { const m = Math.round((Number(hours) || 0) * 60); return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}`; };

// Initialize on load / view activation
document.addEventListener('DOMContentLoaded', () => {
  if (typeof window.initAttendanceSystem === 'undefined') {
    window.initAttendanceSystem = initAttendanceSystem;
  }
});

function initAttendanceSystem() {
  startAttendanceClock();
  loadAttendanceToday();
  loadAttendanceHistory();
  loadAttendanceOrgSummary();
  loadMyAttendanceCorrections();
  tryAcquireLocationSilently();
}

/**
 * Real-time digital clock with Thai formatting
 */
function startAttendanceClock() {
  if (attendanceTimerInterval) clearInterval(attendanceTimerInterval);

  function updateClock() {
    const now = new Date();
    const timeEl = document.getElementById('attLiveClock');
    if (!timeEl) return;
    timeEl.textContent = now.toLocaleTimeString('th-TH', { hour12: false });
    document.getElementById('attLiveDate').textContent = now.toLocaleDateString('th-TH', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
    updateLiveWorkDuration();
  }

  updateClock();
  attendanceTimerInterval = setInterval(updateClock, 1000);
}

/**
 * Calculate live working duration for today
 */
function updateLiveWorkDuration() {
  const el = document.getElementById('attLiveDuration');
  const { check_in: cin, check_out: cout } = currentAttendanceState || {};
  if (!el) return;
  const ring = document.getElementById('attRing');
  const at = time => new Date().setHours(...time.split(':').map(Number));
  const minutes = !cin ? 0 : Math.max(0, Math.floor(((cout ? at(cout.check_time) : Date.now()) - at(cin.check_time)) / 60000));
  el.textContent = `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, '0')}`;
  // วงแหวนเต็มเมื่อครบ 8 ชั่วโมง
  if (ring) {
    ring.style.setProperty('--p', Math.min(100, minutes * 100 / 480).toFixed(1));
    ring.classList.toggle('zero', minutes < 1);
    ring.classList.toggle('full', minutes >= 480);
    ring.setAttribute('aria-label', `ทำงานวันนี้ ${el.textContent} ชั่วโมง จาก 8 ชั่วโมง`);
  }
}

/**
 * Fetch today's attendance record and office config
 */
async function loadAttendanceToday() {
  try {
    const res = await fetch('/api/attendance/today');
    const data = await res.json();
    if (!data.ok) return;

    currentAttendanceState = data;
    attendanceOfficeConfig = data.office;
    const { check_in: cin, check_out: cout, office } = data;
    const hhmm = r => (r.check_time || '--:--').substring(0, 5);
    const status = r => ATT_STATUS[r.status] || ATT_STATUS.outside_geofence;

    document.getElementById('attCheckInTime').textContent = cin ? hhmm(cin) : '-';
    document.getElementById('attStepIn')?.classList.toggle('on', !!cin);
    document.getElementById('attStepOut')?.classList.toggle('on', !!cout);
    const inNote = document.getElementById('attCheckInBadge');
    [inNote.className, inNote.textContent] = cin ? status(cin) : ['', office && office.work_start_time ? `ก่อน ${office.work_start_time} น.` : ''];
    document.getElementById('attCheckOutTime').textContent = cout ? hhmm(cout) : '-';
    const outNote = document.getElementById('attCheckOutBadge');
    [outNote.className, outNote.textContent] = cout && cout.status === 'outside_geofence' ? status(cout) : ['', ''];

    const clockBtn = document.getElementById('attClockBtn');
    clockBtn.textContent = !cin ? 'ลงเวลาเข้างาน' : !cout ? 'ลงเวลาเลิกงาน' : 'แก้เวลาเลิกงาน';
    clockBtn.classList.toggle('main', !cout);

    // องค์กรที่ไม่ได้ตั้งพิกัดสำนักงาน ไม่ต้องใช้ตำแหน่ง จึงไม่แสดงเรื่อง GPS
    const needsGps = !!office && office.configured !== false;
    document.getElementById('attGpsHelp').classList.toggle('hidden', !needsGps);
    if (!userCurrentCoords) document.getElementById('attGpsStatus').textContent = needsGps ? `ลงเวลาได้ในระยะ ${office.radius_meters.toLocaleString()} เมตรจากสำนักงาน` : '';
    else updateGpsDisplay(userCurrentCoords.lat, userCurrentCoords.lng);

    // แถวลงเวลาในหน้าหลัก
    // ออกแล้วบอกเวลาที่ทำงานไป ถ้าเข้าออกนาทีเดียวกันจะเห็นทันทีว่าลงเวลาผิด
    const mins = r => { const [h, m] = hhmm(r).split(':').map(Number); return h * 60 + m; };
    const worked = cin && cout ? mins(cout) - mins(cin) : null;
    document.getElementById('homeAttStatusTitle').textContent = !cin ? 'ยังไม่ได้ลงเวลาเข้างานวันนี้' : !cout ? `เข้างานแล้ว ${hhmm(cin)} น.` : `เข้า ${hhmm(cin)} น. ออก ${hhmm(cout)} น.`;
    document.getElementById('homeAttStatusSub').textContent = !cin ? '' : worked == null || isNaN(worked) ? status(cin)[1]
      : worked < 1 ? 'เวลาออกตรงกับเวลาเข้า กดแก้ได้' : `ทำงาน ${Math.floor(worked / 60)} ชม. ${worked % 60} นาที`;
    document.getElementById('homeAttActionBtnText').textContent = clockBtn.textContent;
    document.getElementById('homeAttActionBtn').classList.toggle('main', !cout);
  } catch (err) {
    console.error('[loadAttendanceToday] Error:', err);
  }
}

let _isAttendanceClocking = false;

/**
 * Handle Clock-in / Clock-out Action Button
 */
/**
 * ขอพิกัดแบบทนทาน: ลองความแม่นยำสูงก่อน (8 วิ) ถ้าไม่ทัน/ไม่ได้ (ในอาคาร สัญญาณอ่อน) ค่อยถอยไปใช้พิกัดจาก Wi-Fi/เสาสัญญาณ
 * เดิมใช้ความแม่นยำสูงอย่างเดียวและหมดเวลาใน 12 วินาที ทำให้พนักงานในตึกเช็คชื่อไม่ได้เลย
 */
function _getPositionOrSkip(onOk, onErr) {
  // องค์กรที่ยังไม่ตั้งพิกัดสำนักงาน ไม่ต้องใช้ GPS เลย (เช็คชื่อได้ทันที ไม่ต้องขอสิทธิ์ตำแหน่ง)
  if (attendanceOfficeConfig && attendanceOfficeConfig.configured === false) {
    onOk({ coords: { latitude: null, longitude: null, accuracy: null } });
    return;
  }
  _getPositionWithFallback(onOk, onErr);
}

function _getPositionWithFallback(onOk, onErr) {
  if (!navigator.geolocation) {
    onErr({ code: 0, message: 'เบราว์เซอร์ของคุณไม่รองรับระบบระบุตำแหน่ง GPS' });
    return;
  }
  navigator.geolocation.getCurrentPosition(onOk, (err) => {
    if (err && err.code === err.PERMISSION_DENIED) { onErr(err); return; }
    navigator.geolocation.getCurrentPosition(onOk, onErr, { enableHighAccuracy: false, timeout: 10000, maximumAge: 120000 });
  }, { enableHighAccuracy: true, timeout: 8000, maximumAge: 15000 });
}

async function handleClockAction() {
  if (_isAttendanceClocking) return;
  _isAttendanceClocking = true;

  const clockBtn = document.getElementById('attClockBtn');

  // Set loading state (GPS support is checked inside _getPositionWithFallback only if org requires GPS)
  if (clockBtn) clockBtn.disabled = true;
  if (clockBtn) clockBtn.textContent = 'กำลังหาตำแหน่ง';

  _getPositionOrSkip(
    async (pos) => {
      const lat = pos.coords.latitude;
      const lng = pos.coords.longitude;
      const hasGps = lat != null && lng != null;
      if (hasGps) { userCurrentCoords = { lat, lng }; updateGpsDisplay(lat, lng); }

      try {
        if (clockBtn) clockBtn.textContent = 'กำลังบันทึก';
        
        const csrfToken = window.csrf_token || (document.querySelector('meta[name="csrf-token"]') ? document.querySelector('meta[name="csrf-token"]').content : '');
        
        const res = await fetch('/api/attendance/clock', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRF-Token': csrfToken
          },
          body: JSON.stringify({
            latitude: lat,
            longitude: lng,
            address: hasGps ? `Web GPS (${lat.toFixed(4)}, ${lng.toFixed(4)})` : 'เช็คชื่อผ่านเว็บ (ไม่ใช้ GPS)',
            accuracy: pos.coords.accuracy
          })
        });

        const data = await res.json();
        if (data.ok) {
          showToast(data.message, 'success');
          loadAttendanceToday();
          loadAttendanceHistory();
          loadAttendanceOrgSummary();
        } else {
          showToast(data.error || 'เกิดข้อผิดพลาดในการบันทึกเวลา', 'error');
        }
      } catch (err) {
        console.error('[handleClockAction] Submit error:', err);
        showToast('เกิดข้อผิดพลาดในการเชื่อมต่อเซิร์ฟเวอร์', 'error');
      } finally {
        _isAttendanceClocking = false;
        if (clockBtn) clockBtn.disabled = false;
        loadAttendanceToday();
      }
    },
    (err) => {
      _isAttendanceClocking = false;
      console.warn('[handleClockAction] Geolocation error:', err);
      if (clockBtn) clockBtn.disabled = false;
      loadAttendanceToday();

      let msg = 'ไม่สามารถดึงตำแหน่ง GPS ได้';
      if (err.code === err.PERMISSION_DENIED) {
        msg = 'กรุณาอนุญาตการเข้าถึงตำแหน่ง (Location Permission) ในเบราว์เซอร์เพื่อลงเวลาทำงานค่ะ';
        showLocationPermissionGuideModal();
      } else if (err.code === err.POSITION_UNAVAILABLE) {
        msg = 'ไม่พบสัญญาณ GPS กรุณาเปิด Location Service ในอุปกรณ์ค่ะ';
      } else if (err.code === err.TIMEOUT) {
        msg = 'หมดเวลาในการค้นหาพิกัด GPS กรุณาลองใหม่อีกครั้งค่ะ';
      }
      showToast(msg, 'error');
    });
}

/**
 * Update the GPS Status Banner
 */
function updateGpsDisplay(lat, lng) {
  const el = document.getElementById('attGpsStatus');
  const office = attendanceOfficeConfig;
  if (!el || !office || office.configured === false) return;
  const dist = calculateDistance(lat, lng, office.latitude, office.longitude);
  const inside = dist <= office.radius_meters;
  el.className = inside ? 'ok' : 'warn';
  el.textContent = `${inside ? 'อยู่ในพื้นที่ลงเวลา' : 'อยู่นอกพื้นที่ลงเวลา'} ห่างสำนักงาน ${dist.toLocaleString()} เมตร`;
}

/**
 * Try to read GPS silently on page load to preview distance (only if permission is already granted)
 */
async function tryAcquireLocationSilently() {
  if (!navigator.geolocation) return;
  try {
    if (navigator.permissions && navigator.permissions.query) {
      const p = await navigator.permissions.query({ name: 'geolocation' });
      if (p.state !== 'granted') {
        // Do NOT call getCurrentPosition if not granted yet,
        // to prevent browsers from automatically suppressing or auto-blocking without a user gesture!
        return;
      }
    }
  } catch (e) {
    // Fallback for browsers that don't support permissions.query
  }

  navigator.geolocation.getCurrentPosition(
    (pos) => {
      userCurrentCoords = { lat: pos.coords.latitude, lng: pos.coords.longitude };
      updateGpsDisplay(pos.coords.latitude, pos.coords.longitude);
    },
    () => {},
    { enableHighAccuracy: false, timeout: 5000, maximumAge: 60000 }
  );
}

/**
 * Explicitly trigger the browser's native location permission prompt on user click
 */
function requestLocationPermissionPrompt() {
  if (!navigator.geolocation) {
    if (typeof showToast === 'function') showToast('เบราว์เซอร์ของคุณไม่รองรับ GPS', 'error');
    return;
  }
  
  if (typeof showToast === 'function') showToast('กำลังหาตำแหน่ง', 'info');

  navigator.geolocation.getCurrentPosition(
    (pos) => {
      const lat = pos.coords.latitude;
      const lng = pos.coords.longitude;
      userCurrentCoords = { lat, lng };
      updateGpsDisplay(lat, lng);
      closeLocationPermissionGuideModal();
      if (typeof showToast === 'function') showToast('พบตำแหน่งของคุณแล้ว', 'success');
    },
    (err) => {
      console.warn('[requestLocationPermissionPrompt] Geolocation error:', err);
      if (err.code === err.PERMISSION_DENIED) {
        if (typeof showToast === 'function') {
          showToast('เบราว์เซอร์บล็อกตำแหน่งอยู่ กรุณากดปลดบล็อกที่ไอคอนตำแหน่งด้านบนแถบ URL ค่ะ', 'warning');
        }
        showLocationPermissionGuideModal();
      } else if (err.code === err.POSITION_UNAVAILABLE) {
        if (typeof showToast === 'function') showToast('ไม่พบสัญญาณ GPS กรุณาเปิด Location ในอุปกรณ์ค่ะ', 'error');
      } else if (err.code === err.TIMEOUT) {
        if (typeof showToast === 'function') showToast('หมดเวลาค้นหาพิกัด GPS กรุณาลองใหม่ค่ะ', 'error');
      }
    },
    { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
  );
}
window.requestLocationPermissionPrompt = requestLocationPermissionPrompt;

/**
 * Haversine formula on client
 */
function calculateDistance(lat1, lon1, lat2, lon2) {
  const R = 6371000;
  const dLat = (lat2 - lat1) * Math.PI / 180;
  const dLon = (lon2 - lon1) * Math.PI / 180;
  const a = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
            Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) *
            Math.sin(dLon / 2) * Math.sin(dLon / 2);
  const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  return Math.round(R * c);
}

async function showLocationPermissionGuideModal() {
  // บอกทางแก้ให้ตรงกับสถานะสิทธิ์จริงของเบราว์เซอร์
  let permission = 'unknown';
  try { permission = (await navigator.permissions.query({ name: 'geolocation' })).state; } catch (e) { /* เบราว์เซอร์เก่าไม่มี */ }
  const steps = {
    granted: ['โหลดหน้าเว็บใหม่ แล้วลงเวลาอีกครั้ง', 'ถ้าใช้คอมพิวเตอร์ Windows เปิดการตั้งค่า เลือกความเป็นส่วนตัว แล้วเปิดบริการตำแหน่ง', 'ถ้าใช้มือถือ ปัดแถบด้านบนลงมา แล้วเปิดตำแหน่ง'],
    prompt: ['กด "ขอใช้ตำแหน่ง" ด้านล่าง', 'เลือก "อนุญาต" ในกล่องที่เบราว์เซอร์ถาม']
  }[permission] || ['กดรูปแม่กุญแจหรือรูปตั้งค่า หน้าที่อยู่เว็บด้านบน', 'เปลี่ยน "ตำแหน่ง" เป็น "อนุญาต"', 'โหลดหน้าเว็บใหม่'];

  closeLocationPermissionGuideModal();
  openInfoModal('วิธีเปิดตำแหน่ง', `
    <p>ต้องใช้ตำแหน่งเพื่อดูว่าคุณอยู่ที่สำนักงาน</p>
    <ol class="at-steps">${steps.map(s => `<li>${s}</li>`).join('')}</ol>
    <div class="ui-actions">
      <button type="button" class="ui-btn" onclick="location.reload()">โหลดหน้าเว็บใหม่</button>
      <button type="button" class="ui-btn main" onclick="requestLocationPermissionPrompt()">ขอใช้ตำแหน่ง</button>
    </div>`).id = 'attPermissionGuideModal';
}

function closeLocationPermissionGuideModal() {
  document.getElementById('attPermissionGuideModal')?.remove();
}

window.showLocationPermissionGuideModal = showLocationPermissionGuideModal;
window.closeLocationPermissionGuideModal = closeLocationPermissionGuideModal;

/**
 * Load User's Attendance History
 */
async function loadAttendanceHistory() {
  const list = document.getElementById('attHistoryTableBody');
  if (!list) return;
  try {
    const res = await fetch('/api/attendance/my-history?limit=100');
    const { daily_summary: days = [] } = await res.json();
    list.innerHTML = days.map(day => {
      const { check_in: cin, check_out: cout } = day;
      const [css, label] = cin ? ATT_STATUS[cin.status] || ATT_STATUS.outside_geofence : ['', ''];
      const d = new Date(day.date + 'T00:00');
      const info = [d.toLocaleDateString('th-TH', { month: 'short', year: '2-digit' }), day.total_hours > 0 && `ทำงาน ${attHm(day.total_hours)} ชม.`, cin && cin.distance_meters && `ห่างสำนักงาน ${Math.round(cin.distance_meters).toLocaleString()} เมตร`].filter(Boolean).join(' · ');
      return `
      <div class="ui-row at-day">
        <span class="d-tile ${d.getDay() % 6 ? '' : 'we'}"><b>${d.getDate()}</b><small>${d.toLocaleDateString('th-TH', { weekday: 'short' })}</small></span>
        <span class="grow"><b>เข้า ${cin ? cin.check_time.substring(0, 5) : '-'} · ออก ${cout ? cout.check_time.substring(0, 5) : '-'}</b><small>${info}</small></span>
        ${label && css !== 'ok' ? `<span class="ui-tag ${css}">${label}</span>` : ''}
      </div>`;
    }).join('') || '<p class="ui-empty">ยังไม่เคยลงเวลา</p>';
    drawMyMonth(days);
  } catch (err) {
    console.error('[loadAttendanceHistory] Error:', err);
    list.innerHTML = '<p class="ui-empty">โหลดประวัติไม่สำเร็จ ลองใหม่อีกครั้ง</p>';
  }
}

// สรุป 30 วันของฉัน: ตัวเลข และแท่งชั่วโมงทำงานรายวัน สีตามสถานะเข้างาน
function drawMyMonth(days) {
  const box = document.getElementById('attMyMonth');
  if (!box) return;
  const worked = days.filter(d => d.check_in);
  box.classList.toggle('hidden', !worked.length);
  if (!worked.length) return;
  const hours = worked.reduce((a, d) => a + (Number(d.total_hours) || 0), 0);
  const late = worked.filter(d => d.check_in.status === 'late').length;
  const onTime = worked.filter(d => d.check_in.status === 'on_time').length;
  document.getElementById('attMyNums').innerHTML = `<div class="ui-nums">
    <div>มาทำงาน<b>${worked.length}</b><small>วัน</small></div>
    <div>เฉลี่ยต่อวัน<b>${attHm(hours / worked.length)}</b><small>ชั่วโมง</small></div>
    <div>ตรงเวลา<b>${Math.round(onTime * 100 / worked.length)}%</b><small>เข้าสาย ${late} วัน</small></div></div>`;
  // แถบ 30 ช่อง ช่องละวัน สีตามสถานะเข้างาน วันที่ไม่ได้ลงเวลาเป็นสีจาง
  const byDate = Object.fromEntries(days.map(d => [d.date, d]));
  const cells = [];
  for (let i = 29; i >= 0; i--) {
    const t = new Date(); t.setDate(t.getDate() - i);
    const d = byDate[localDateStr(t)], h = Number(d?.total_hours) || 0;
    const st = d?.check_in ? (ATT_STATUS[d.check_in.status] || ATT_STATUS.outside_geofence) : null;
    const label = t.toLocaleDateString('th-TH', { weekday: 'short', day: 'numeric', month: 'short' });
    cells.push(`<i class="${st ? st[0] : 'off'} ${i ? '' : 'now'}" title="${label} · ${st ? `${st[1]} · ทำงาน ${attHm(h)} ชม.` : 'ไม่ได้ลงเวลา'}"></i>`);
  }
  const first = new Date(); first.setDate(first.getDate() - 29);
  document.getElementById('attMyAxis').innerHTML = `<span>${first.toLocaleDateString('th-TH', { day: 'numeric', month: 'short' })}</span><span>วันนี้</span>`;
  const bar = document.getElementById('attMyBars');
  bar.innerHTML = cells.join('');
  bar.setAttribute('aria-label', `ชั่วโมงทำงาน 30 วัน มาทำงาน ${worked.length} วัน เข้าสาย ${late} วัน`);
}

/**
 * Load Organization Summary (For Admins)
 */
async function loadAttendanceOrgSummary() {
  const card = document.getElementById('attOrgSummaryCard');
  if (!card) return;
  const canSee = !!(typeof state !== 'undefined' && (state.isSuperAdmin || state.isOrgOwner || state.canManageAttendance || state.isTeamLead));
  if (!canSee) {
    card.classList.add('hidden');
    return;
  }
  try {
    const res = await fetch('/api/attendance/org-summary');
    if (!res.ok) {
      card.classList.add('hidden');
      return;
    }
    const data = await res.json();
    if (!data.ok) {
      card.classList.add('hidden');
      return;
    }
    const titleEl = document.getElementById('attOrgSummaryTitle');
    if (titleEl) titleEl.textContent = data.scope === 'team' ? 'ทีมของฉันวันนี้' : 'ทีมวันนี้';
    card.classList.remove('hidden');
    document.getElementById('attOrgTotalMembers').textContent = data.total_members;
    document.getElementById('attOrgClockedIn').textContent = data.clocked_in_count;
    document.getElementById('attOrgNotClockedIn').textContent = data.not_clocked_in_count;
    document.getElementById('attOrgLate').textContent = data.late_count;
    // ส่วนที่เป็นศูนย์ไม่ต้องบอก ประโยคสั้นลง
    document.getElementById('attOrgRest').hidden = !data.not_clocked_in_count;
    document.getElementById('attOrgLateBox').hidden = !data.late_count;
    // หนึ่งแถวต่อคน: เวลาเข้าและออกอยู่ด้วยกัน (เดิมขึ้นแถวละครั้งที่ลงเวลา คนเดียวจึงซ้ำสองแถว)
    const people = new Map();
    (data.records || []).forEach(r => {
      const p = people.get(r.username) || { name: r.display_name || r.username };
      if (r.check_type === 'check_in') p.cin = r; else p.cout = r;
      people.set(r.username, p);
    });
    const t = r => r.check_time.substring(0, 5);
    document.getElementById('attOrgMembersList').innerHTML = [...people.values()]
      .sort((a, b) => (a.cin ? t(a.cin) : '99').localeCompare(b.cin ? t(b.cin) : '99'))
      .map(p => {
        // ป้ายแบบเดียวกับประวัติ: บอกเฉพาะที่ผิดปกติ
        const st = p.cin && p.cin.status !== 'on_time' && (ATT_STATUS[p.cin.status] || ATT_STATUS.outside_geofence);
        const tag = st ? `<span class="ui-tag ${st[0]}">${st[1]}</span>` : '';
        const far = p.cin && p.cin.distance_meters ? ` · ห่างสำนักงาน ${Math.round(p.cin.distance_meters).toLocaleString()} เมตร` : '';
        return `
      <div class="ui-row">
        <span class="ui-avatar" aria-hidden="true">${escapeHtml(window.nameInitial ? nameInitial(p.name) : p.name[0])}</span>
        <span class="grow"><b>${escapeHtml(p.name)}</b><small>เข้า ${p.cin ? t(p.cin) : '-'} · ${p.cout ? `ออก ${t(p.cout)}` : 'ยังไม่เลิกงาน'}${far}</small></span>
        ${tag}
      </div>`;
      }).join('') || '<p class="ui-empty">ยังไม่มีใครลงเวลาวันนี้</p>';
  } catch (err) {
    console.error('[loadAttendanceOrgSummary] Error:', err);
  }
}

// ============================================================================
// Organization Attendance Management (HR / Attendance Manager Pane)
// ============================================================================

let _hrAttDate = '';
let _hrAttMembers = [];

async function _attSafeJson(res) {
  const ct = (res.headers && res.headers.get('content-type')) || '';
  if (!ct.includes('application/json')) {
    throw new Error(res.status >= 500 ? 'เซิร์ฟเวอร์กำลังรีสตาร์ตหรือขัดข้องชั่วคราว กรุณาลองใหม่' : 'กรุณารีเฟรชหน้าเว็บแล้วลองอีกครั้ง');
  }
  return await res.json();
}

async function loadHrAttendancePane(dateStr) {
  const listEl = document.getElementById('attHrList');
  if (!listEl) return;
  if (!(typeof state !== 'undefined' && (state.isSuperAdmin || state.isOrgOwner || state.canManageAttendance))) {
    listEl.innerHTML = '<p class="ui-empty">คุณไม่มีสิทธิ์จัดการเวลาเข้างานของทีม</p>';
    return;
  }
  _hrAttDate = dateStr || _hrAttDate || (typeof localDateStr === 'function' ? localDateStr() : new Date().toISOString().slice(0, 10));
  const inp = document.getElementById('attHrDateInput');
  if (inp) inp.value = _hrAttDate;

  // โหลดส่วนคำขอแก้ไขเวลาและรายงานช่วงวันที่คู่ขนาน ไม่ให้ค้างถ้าส่วนรายวันสะดุด
  loadHrCorrectionRequests();
  loadHrPayrollReport();

  try {
    const res = await fetch(`/api/admin/attendance/daily?date=${encodeURIComponent(_hrAttDate)}`);
    const data = await _attSafeJson(res);
    if (!data.ok) throw new Error(data.error || 'โหลดข้อมูลไม่สำเร็จ');
    _hrAttMembers = data.members || [];
    const c = data.counts || {}, s = data.summary || {};
    const numsEl = document.getElementById('attHrNums');
    if (numsEl) {
      numsEl.innerHTML = `<div class="ui-nums">
        <div>มาแล้ว<b>${c.present ?? s.present_count ?? 0} / ${c.total ?? s.total_members ?? 0}</b><small>คน</small></div>
        <div>มาสาย<b>${c.late ?? s.late_count ?? 0}</b><small>คน</small></div>
        <div>ยังไม่ลงเวลา<b>${c.absent ?? s.absent_count ?? 0}</b><small>คน</small></div>
      </div>`;
    }
    renderHrAttendancePane();
  } catch (err) {
    listEl.innerHTML = `<p class="ui-empty">เปิดข้อมูลเวลาเข้างานไม่ได้: ${escapeHtml(err.message)}</p>`;
  }
}
window.loadHrAttendancePane = loadHrAttendancePane;

// ============================================================================
// Time Correction Requests (Employee Submit + HR Approval) & Monthly Payroll
// ============================================================================

async function loadMyAttendanceCorrections() {
  const card = document.getElementById('attMyCorrectionsCard');
  const list = document.getElementById('attMyCorrectionsList');
  if (!card || !list) return;
  try {
    const res = await fetch('/api/attendance/corrections');
    const data = await res.json();
    const items = (data && data.ok && Array.isArray(data.corrections)) ? data.corrections : [];
    if (!items.length) {
      card.classList.add('hidden');
      return;
    }
    card.classList.remove('hidden');
    const ST = { pending: ['warn', 'รออนุมัติ'], approved: ['ok', 'อนุมัติแล้ว'], rejected: ['bad', 'ไม่อนุมัติ'] };
    list.innerHTML = items.slice(0, 8).map(c => {
      const [cls, lbl] = ST[c.status] || ['', c.status];
      const times = [c.requested_check_in && `เข้า ${c.requested_check_in}`, c.requested_check_out && `ออก ${c.requested_check_out}`].filter(Boolean).join(' · ');
      const meta = [times, c.reason, c.approver_note && `หมายเหตุ: ${c.approver_note}`].filter(Boolean).join(' · ');
      return `<div class="ui-row wrap">
        <span class="grow"><b>วันที่ ${escapeHtml(c.target_date)}</b><small>${escapeHtml(meta)}</small></span>
        <span class="ui-tag ${cls}">${escapeHtml(lbl)}</span>
      </div>`;
    }).join('');
  } catch (_) {
    card.classList.add('hidden');
  }
}
window.loadMyAttendanceCorrections = loadMyAttendanceCorrections;

function openTimeCorrectionModal() {
  const today = typeof localDateStr === 'function' ? localDateStr() : new Date().toISOString().slice(0, 10);
  if (typeof openFormModal !== 'function') return;
  openFormModal('คำขอแก้ไขเวลาเข้า-ออกงาน', `
    <label>วันที่ต้องการแก้ไข<input class="ui-input" type="date" name="target_date" max="${today}" value="${today}" required></label>
    <div class="ui-form half">
      <label>เวลาเข้างาน (ถ้าแก้ไข)<input class="ui-input" type="time" name="requested_check_in"></label>
      <label>เวลาออกงาน (ถ้าแก้ไข)<input class="ui-input" type="time" name="requested_check_out"></label>
    </div>
    <label>เหตุผล<textarea class="ui-input" name="reason" rows="2" required maxlength="500" placeholder="เช่น ลืมลงเวลาออก / ออกไปพบลูกค้านอกสถานที่"></textarea></label>
    <label>แนบหลักฐานเพิ่มเติม (สูงสุด 3 ไฟล์ — รูปถ่าย / แคปหน้าจอ / PDF)
      <input class="ui-input" type="file" name="files" multiple accept="image/*,.pdf,.heic,.heif,.jfif">
    </label>
  `, async (formEl) => {
    const raw = Object.fromEntries(new FormData(formEl));
    const fd = new FormData();
    fd.append('target_date', raw.target_date || '');
    fd.append('requested_check_in', raw.requested_check_in || '');
    fd.append('requested_check_out', raw.requested_check_out || '');
    fd.append('reason', raw.reason || '');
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
    const r = await fetch('/api/attendance/corrections', { method: 'POST', headers, body: fd });
    const d = await r.json();
    if (!r.ok || !d.ok) throw new Error(d.error || 'ส่งคำขอไม่สำเร็จ');
    if (typeof toast === 'function') toast('ส่งคำขอแก้ไขเวลาแล้ว รอผู้ดูแลพิจารณา', 'success');
    loadMyAttendanceCorrections();
    if (typeof loadHomeMyRequests === 'function') loadHomeMyRequests();
  }, { ok: 'ส่งคำขอแก้ไขเวลา' });
}
window.openTimeCorrectionModal = openTimeCorrectionModal;

async function loadHrCorrectionRequests() {
  const card = document.getElementById('attHrCorrCard');
  const list = document.getElementById('attHrCorrList');
  const cnt = document.getElementById('attHrCorrCount');
  if (!card || !list) return;
  try {
    const res = await fetch('/api/attendance/corrections?scope=all&status=pending');
    const data = await res.json();
    const items = (data && data.ok && Array.isArray(data.corrections)) ? data.corrections : [];
    if (!items.length) {
      card.classList.add('hidden');
      return;
    }
    card.classList.remove('hidden');
    if (cnt) cnt.textContent = String(items.length);
    list.innerHTML = items.map(c => {
      const times = [c.requested_check_in && `เข้า ${c.requested_check_in}`, c.requested_check_out && `ออก ${c.requested_check_out}`].filter(Boolean).join(' · ');
      const filesHtml = (c.attachments || []).map(a =>
        `<a class="ui-link" href="${escapeHtml(a.url)}" target="_blank" rel="noopener" style="font-size:12px">📎 ${escapeHtml(a.name)}</a>`
      ).join(' ');
      return `<div class="ui-row wrap" style="align-items:flex-start;gap:10px">
        <span class="grow">
          <b>${escapeHtml(c.display_name || c.username)} · วันที่ ${escapeHtml(c.target_date)}</b>
          <small>${escapeHtml([times, c.reason].filter(Boolean).join(' · '))}</small>
          ${filesHtml ? `<div style="margin-top:4px;display:flex;flex-wrap:wrap;gap:8px">${filesHtml}</div>` : ''}
        </span>
        <div style="display:flex;gap:6px;flex-shrink:0">
          <button type="button" class="ui-btn" onclick="decideTimeCorrection(${c.id}, 'reject')">ไม่อนุมัติ</button>
          <button type="button" class="ui-btn main" onclick="decideTimeCorrection(${c.id}, 'approve')">อนุมัติ</button>
        </div>
      </div>`;
    }).join('');
  } catch (_) {
    card.classList.add('hidden');
  }
}
window.loadHrCorrectionRequests = loadHrCorrectionRequests;

async function decideTimeCorrection(cid, decision) {
  let note = '';
  if (decision === 'reject') {
    note = window.prompt('เหตุผลที่ไม่อนุมัติ (ไม่บังคับ):', '') || '';
  }
  try {
    const res = await apiSend(`/api/attendance/corrections/${cid}/decide`, 'POST', { decision, note });
    if (typeof toast === 'function') toast(decision === 'approve' ? 'อนุมัติและอัปเดตเวลาเข้างานแล้ว' : 'ปฏิเสธคำขอแก้ไขเวลาแล้ว', 'success');
    loadHrAttendancePane(_hrAttDate);
    if (typeof loadHomePendingApprovals === 'function') loadHomePendingApprovals();
    return res;
  } catch (err) {
    if (typeof toast === 'function') toast(err.message || 'ดำเนินการไม่สำเร็จ', 'error');
  }
}
window.decideTimeCorrection = decideTimeCorrection;

let _hrPayrollStart = '';
let _hrPayrollEnd = '';

function _isoDateLocal(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function _initHrPayrollDates() {
  const sEl = document.getElementById('attHrPayrollStart');
  const eEl = document.getElementById('attHrPayrollEnd');
  const now = new Date();
  if (!_hrPayrollStart || !_hrPayrollEnd) {
    const first = new Date(now.getFullYear(), now.getMonth(), 1);
    const last = new Date(now.getFullYear(), now.getMonth() + 1, 0);
    _hrPayrollStart = _isoDateLocal(first);
    _hrPayrollEnd = _isoDateLocal(last);
  }
  if (sEl && !sEl.value) sEl.value = _hrPayrollStart;
  if (eEl && !eEl.value) eEl.value = _hrPayrollEnd;
}

function setHrPayrollPreset(kind) {
  const now = new Date();
  let start, end;
  if (kind === 'last_month') {
    start = new Date(now.getFullYear(), now.getMonth() - 1, 1);
    end = new Date(now.getFullYear(), now.getMonth(), 0);
  } else if (kind === 'cutoff_26_25') {
    if (now.getDate() >= 26) {
      start = new Date(now.getFullYear(), now.getMonth(), 26);
      end = new Date(now.getFullYear(), now.getMonth() + 1, 25);
    } else {
      start = new Date(now.getFullYear(), now.getMonth() - 1, 26);
      end = new Date(now.getFullYear(), now.getMonth(), 25);
    }
  } else if (kind === 'last_7') {
    end = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    start = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 6);
  } else {
    start = new Date(now.getFullYear(), now.getMonth(), 1);
    end = new Date(now.getFullYear(), now.getMonth() + 1, 0);
  }
  _hrPayrollStart = _isoDateLocal(start);
  _hrPayrollEnd = _isoDateLocal(end);
  const sEl = document.getElementById('attHrPayrollStart');
  const eEl = document.getElementById('attHrPayrollEnd');
  if (sEl) sEl.value = _hrPayrollStart;
  if (eEl) eEl.value = _hrPayrollEnd;
  document.querySelectorAll('.att-range-presets button[data-preset]').forEach(b => {
    b.classList.toggle('active', b.dataset.preset === kind);
  });
  loadHrPayrollReport(_hrPayrollStart, _hrPayrollEnd);
}
window.setHrPayrollPreset = setHrPayrollPreset;

async function loadHrPayrollReport(startDate, endDate) {
  const listEl = document.getElementById('attHrPayrollList');
  const numsEl = document.getElementById('attHrPayrollNums');
  if (!listEl) return;
  _initHrPayrollDates();
  const sEl = document.getElementById('attHrPayrollStart');
  const eEl = document.getElementById('attHrPayrollEnd');
  _hrPayrollStart = startDate || (sEl && sEl.value) || _hrPayrollStart;
  _hrPayrollEnd = endDate || (eEl && eEl.value) || _hrPayrollEnd;
  if (_hrPayrollStart && _hrPayrollEnd && _hrPayrollStart > _hrPayrollEnd) {
    listEl.innerHTML = '<p class="ui-empty">วันที่เริ่มต้นต้องไม่มากกว่าวันที่สิ้นสุด</p>';
    return;
  }
  if (sEl && sEl.value !== _hrPayrollStart) sEl.value = _hrPayrollStart;
  if (eEl && eEl.value !== _hrPayrollEnd) eEl.value = _hrPayrollEnd;
  try {
    const qs = `start_date=${encodeURIComponent(_hrPayrollStart)}&end_date=${encodeURIComponent(_hrPayrollEnd)}`;
    const res = await fetch(`/api/org/attendance/payroll-report?${qs}`);
    const d = await _attSafeJson(res);
    if (!d.ok) throw new Error(d.error || 'โหลดสรุปไม่สำเร็จ');
    const t = d.totals || {};
    if (numsEl) {
      numsEl.innerHTML = `<div class="ui-nums">
        <div>วันทำงาน<b>${t.working_days_elapsed ?? 0} / ${t.working_days_in_range ?? t.working_days_in_month ?? 0}</b><small>วัน</small></div>
        <div>มาสายรวม<b>${t.late_count ?? 0}</b><small>${t.late_minutes_total ?? 0} นาที</small></div>
        <div>วันลารวม<b>${t.leave_total_days ?? 0}</b><small>วัน</small></div>
        <div>ขาดงานรวม<b>${t.absent_days ?? 0}</b><small>วัน</small></div>
      </div>`;
    }
    const emps = d.employees || [];
    listEl.innerHTML = emps.map(e => {
      const details = [
        `มา ${e.present_days} วัน (${e.work_hours_total} ชม.)`,
        e.late_count ? `สาย ${e.late_count} ครั้ง (${e.late_minutes_total} น.)` : 'ไม่สาย',
        e.leave_total_days ? `ลา ${e.leave_total_days} วัน (ป่วย ${e.leave_sick_days}/กิจ ${e.leave_personal_days}/พักร้อน ${e.leave_vacation_days})` : 'ไม่ลา',
        e.missing_checkout_days ? `ลืมออก ${e.missing_checkout_days} วัน` : '',
      ].filter(Boolean).join(' · ');
      const tag = e.absent_days > 0
        ? `<span class="ui-tag bad">ขาด ${e.absent_days} วัน</span>`
        : e.late_count > 0
          ? `<span class="ui-tag warn">สาย ${e.late_count}</span>`
          : `<span class="ui-tag ok">ปกติ</span>`;
      return `<div class="ui-row wrap">
        <span class="grow">
          <b>${escapeHtml(e.display_name)}${e.department && e.department !== '-' ? ` <small style="font-weight:400">(${escapeHtml(e.department)})</small>` : ''}</b>
          <small>${escapeHtml(details)}</small>
        </span>
        ${tag}
      </div>`;
    }).join('') || '<p class="ui-empty">ยังไม่มีข้อมูลพนักงานในช่วงวันที่นี้</p>';
  } catch (err) {
    listEl.innerHTML = `<p class="ui-empty">${escapeHtml(err.message || 'โหลดสรุปไม่ได้')}</p>`;
  }
}
window.loadHrPayrollReport = loadHrPayrollReport;

function exportHrPayroll(format, scope = 'summary') {
  _initHrPayrollDates();
  const s = document.getElementById('attHrPayrollStart')?.value || _hrPayrollStart;
  const e = document.getElementById('attHrPayrollEnd')?.value || _hrPayrollEnd;
  if (s && e && s > e) {
    if (typeof toast === 'function') toast('วันที่เริ่มต้นต้องไม่มากกว่าวันที่สิ้นสุด', 'warning');
    return;
  }
  const qs = new URLSearchParams({
    start_date: s,
    end_date: e,
    format: format || 'csv',
    scope: scope || 'summary',
  });
  location.href = `/api/org/attendance/payroll-export?${qs.toString()}`;
}
window.exportHrPayroll = exportHrPayroll;

function renderHrAttendancePane() {
  const listEl = document.getElementById('attHrList');
  if (!listEl) return;
  const q = (document.getElementById('attHrSearchInput')?.value || '').trim().toLowerCase();
  const st = (document.getElementById('attHrStatusFilter')?.value || '').trim();
  const statusOf = m => m.check_in ? (m.status || 'present') : 'absent';
  const labels = { on_time: ['ok', 'ตรงเวลา'], present: ['ok', 'มาแล้ว'], late: ['warn', 'มาสาย'], outside_geofence: ['warn', 'นอกพื้นที่'], manual_admin: ['', 'ลงเวลาโดยผู้ดูแล'], absent: ['', 'ยังไม่ลงเวลา'] };
  const rows = _hrAttMembers.filter(m =>
    (!q || [m.full_name, m.display_name, m.username, m.department, m.position].join(' ').toLowerCase().includes(q)) &&
    (!st || (st === 'in' ? !!m.check_in : statusOf(m) === st))
  );
  listEl.innerHTML = rows.map(m => {
    const [css, lbl] = labels[statusOf(m)] || ['', statusOf(m)];
    const cin = (m.check_in?.check_time || '').slice(0, 5);
    const cout = (m.check_out?.check_time || '').slice(0, 5);
    const meta = [cin && `เข้า ${cin}`, cout && `ออก ${cout}`, m.department].filter(Boolean).join(' · ');
    return `<div class="ui-row">
      <span class="grow"><b>${escapeHtml(m.full_name || m.display_name || m.username)}</b><small>${escapeHtml(meta || 'ยังไม่ลงเวลา')}</small></span>
      <span class="ui-tag ${css}">${escapeHtml(lbl)}</span>
    </div>`;
  }).join('') || '<p class="ui-empty">ไม่พบรายการ</p>';
}
window.renderHrAttendancePane = renderHrAttendancePane;

function exportHrAttendanceCsv() {
  const d = _hrAttDate || (typeof localDateStr === 'function' ? localDateStr() : new Date().toISOString().slice(0, 10));
  location.href = `/api/admin/attendance/export-csv?date=${encodeURIComponent(d)}`;
}
window.exportHrAttendanceCsv = exportHrAttendanceCsv;

function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}
