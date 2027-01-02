// ─── Dashboard Formatters & Icons ───
const IC={
  bot:'<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="10" x="3" y="11" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/></svg>',
  book:'<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>',
  cal:'<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="4" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>',
  money:'<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="20" height="12" x="2" y="6" rx="2"/><circle cx="12" cy="12" r="2"/><path d="M6 12h.01M18 12h.01"/></svg>',
  msg:'<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>',
  cog:'<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>',
  play:'<svg xmlns="http://www.w3.org/2000/svg" width="11" height="11" viewBox="0 0 24 24" fill="currentColor" stroke="none"><polygon points="5 3 19 12 5 21 5 3"/></svg>',
  chev:'<svg xmlns="http://www.w3.org/2000/svg" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>',
  check:'<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>',
};

// ── ทัวร์แนะนำระบบแบบมืออาชีพ (Interactive Guided Tour พาเปิดหน้าจริงทีละขั้น) ──
function _buildTourSteps() {
  const isMob = window.innerWidth < 1024;
  const canAdmin = !!(window.state && (state.isAdmin || state.isSuperAdmin || state.isOrgAdmin || state.canIssueSalaryCert));
  const steps = [
    {
      title: 'ยินดีต้อนรับสู่ OrgChat AI',
      text: 'ระบบจะพาคุณดูจุดสำคัญทั้งหมดทีละขั้น ตั้งแต่การสลับองค์กร เชื่อมต่อ LINE เปิดล็อก 2 ชั้น ไปจนถึงการอ่านเอกสารและใช้งานฟีเจอร์หลัก (ใช้เวลาประมาณ 1 นาที)',
      tip: 'คุณสามารถกดข้ามหรือเปิดดูซ้ำได้ทุกเมื่อ พร้อมดาวน์โหลดหนังสือคู่มือ PDF ฉบับเต็มได้ใน "ศูนย์ช่วยเหลือ"',
    },
    {
      title: '1. สลับองค์กร / สร้างองค์กรใหม่',
      text: isMob
        ? 'บนมือถือแตะที่ชื่อองค์กรตรงแถบด้านบนสุด หรือเปิดเมนู "เพิ่มเติม" มุมขวาล่าง เพื่อสลับระหว่างหลายองค์กรหรือสร้างองค์กรใหม่ด้วยอีเมลเดิม'
        : 'คลิกที่ชื่อองค์กรมุมซ้ายบน เพื่อสลับพื้นที่ทำงานระหว่างหลายบริษัท (ข้อมูลและสิทธิ์แยกขาดกัน 100%) หรือกด "+ สร้างองค์กรใหม่" ได้ทันที',
      target: isMob ? '#mobileOrgSwitcherBtn' : '#orgSwitcherBtn',
      action: () => { if (typeof showView === 'function') showView('home'); },
    },
    {
      title: '2. เชื่อมต่อบัญชี LINE ส่วนตัว',
      text: 'เข้ามาที่ "การตั้งค่า → แท็บ บัญชีที่เชื่อม" เพื่อเชื่อมต่อ 2 ส่วน: (1) "รับแจ้งเตือนทาง LINE" สำหรับรับการ์ดอนุมัติลา/นัดประชุมและส่งสลิปผ่านบอท และ (2) "เข้าสู่ระบบด้วย LINE" สำหรับล็อกอินครั้งถัดไปในคลิกเดียว',
      tip: 'วิธีเชื่อมบอท: กด "เชื่อมต่อ" ที่รับแจ้งเตือนทาง LINE → ทักบอท @905gsngi พิมพ์ "ผูกบัญชี" → นำรหัส 8 ตัวมากรอก',
      target: '#btnMyBindLine',
      action: () => {
        if (typeof showView === 'function') showView('settings');
        if (typeof showPane === 'function') showPane('setConnect');
        else { const tab = document.querySelector('#view-settings [data-pane="setConnect"]'); if (tab) tab.click(); }
      },
    },
    {
      title: '3. เปิดล็อก 2 ชั้น (2FA) และความปลอดภัย',
      text: 'ที่แท็บ "ความปลอดภัย" แนะนำให้เปิดการยืนยันตัวตนสองชั้น (2FA) ผ่านแอป Authenticator หรือรหัส OTP ทางอีเมล เพื่อปกป้องข้อมูลองค์กรและบัญชีของคุณ',
      tip: 'อย่าลืมเก็บรหัสสำรอง (Backup Codes) ไว้เผื่อกรณีเปลี่ยนมือถือ',
      target: '#view-settings [data-pane="setSecurity"]',
      action: () => {
        if (typeof showView === 'function') showView('settings');
        if (typeof showPane === 'function') showPane('setSecurity');
        else { const tab = document.querySelector('#view-settings [data-pane="setSecurity"]'); if (tab) tab.click(); }
      },
    },
    {
      title: '4. อ่านและค้นหาเอกสารในคลังความรู้',
      text: 'เอกสารระเบียบ นโยบาย คู่มือ และไฟล์งานทั้งหมดของบริษัทอยู่ที่ "คลังความรู้" สามารถเลือกตามหมวดหมู่ ค้นหา เปิดอ่าน หรือดาวน์โหลดได้ทันที',
      tip: 'ไฟล์ที่อัปโหลดในคลังความรู้จะถูกเชื่อมกับ AI ขององค์กรอัตโนมัติ',
      target: isMob ? '#mobileMoreBtn' : '#nav-kb',
      action: () => { if (typeof showView === 'function') showView('kb'); },
    },
    {
      title: '5. แชทกับ AI ประจำองค์กร',
      text: 'พิมพ์ถามเรื่องงาน นโยบายบริษัท หรือให้ AI ช่วยสรุปเอกสารเป็นภาษาไทยได้เลย AI จะอ้างอิงข้อมูลจากคลังความรู้ขององค์กรปัจจุบันเท่านั้น',
      target: isMob ? '#mobileBottomNav [data-mobile-view="chat"]' : '#nav-chat',
      action: () => { if (typeof showView === 'function') showView('chat'); },
    },
    {
      title: '6. ข้อความทีม ปฏิทิน และฟีดทีม',
      text: 'คุยงานกลุ่ม/ส่วนตัว ส่งไฟล์ และโทรเสียง-วิดีโอคอลใน "ข้อความทีม", ดูตารางนัดหมายและวันหยุดใน "ปฏิทิน", และติดตามประกาศหรือโพลโหวตใน "ฟีดทีม"',
      target: isMob ? '#mobileMessagesBtn' : '#nav-messages',
      action: () => { if (typeof openMobileChat === 'function') openMobileChat(); },
    },
    {
      title: '7. ลงเวลาเข้างาน ลางาน และกระดานงาน',
      text: 'เช็กอิน GPS ที่ "ลงเวลาเข้างาน", ยื่นใบลาแนบไฟล์ที่ "ลางาน", และติดตามงานแบบลากวางใน "กระดานงาน (Kanban)" พร้อมบันทึกประชุมและไวท์บอร์ดในหมวดงานและทีม',
      target: isMob ? '#mobileMoreBtn' : '#nav-leave',
      action: () => { if (typeof showView === 'function') showView('leave'); },
    },
    {
      title: '8. วิกิ Google Drive ช่วยตอบลูกค้า และวิเคราะห์ข้อมูล',
      text: 'ในหมวด "ความรู้และ AI" ยังมีวิกิองค์กร, Google Drive ของบริษัท, ตัวช่วยร่างคำตอบลูกค้าด้วย AI (เลือกโทนภาษาได้ 4 แบบ) และเครื่องมือวิเคราะห์ไฟล์ Excel/CSV เป็นกราฟ',
      target: isMob ? '#mobileMoreBtn' : '#nav-reply-assistant',
      action: () => { if (typeof showView === 'function') showView('reply-assistant'); },
    },
    {
      title: '9. รายจ่าย เอกสารการเงิน และลูกค้า (CRM)',
      text: 'ส่งรูปสลิปให้ AI อ่านและลงบัญชีอัตโนมัติ (ทั้งผ่านบอท LINE หรือปุ่ม "ส่งสลิปให้ AI ลงรายจ่าย" ในหน้ารายจ่ายองค์กร), ออกใบเสนอราคา/ใบแจ้งหนี้/ใบแทนใบเสร็จ/ออกหนังสือ 50 ทวิ และจัดการฐานลูกค้าใน "ลูกค้า (CRM)"',
      target: isMob ? '#mobileMoreBtn' : '#nav-quotation',
      action: () => { if (typeof showView === 'function') showView('quotation'); },
    },
  ];
  if (canAdmin) {
    steps.push({
      title: '10. สำหรับผู้ดูแลองค์กรและ HR',
      text: 'ในหมวด "ผู้ดูแล" สามารถเชิญสมาชิก กำหนดสิทธิ์ 8 รายการรายบุคคลใน "จัดการองค์กร", เชื่อมกลุ่ม LINE & ส่งประกาศใน "LINE", และออก "หนังสือรับรองเงินเดือน" ฟอนต์ TH Sarabun New',
      target: isMob ? '#mobileMoreBtn' : '#nav-group-admin',
      action: () => { if (typeof showView === 'function') showView('org'); },
    });
  }
  steps.push({
    title: 'พร้อมเริ่มใช้งานแล้ว!',
    text: 'หากลืมขั้นตอนไหน เปิด "ศูนย์ช่วยเหลือ" เพื่อดูเช็กลิสต์ตั้งค่า อ่านวิธีทำทีละขั้น หรือดาวน์โหลดหนังสือคู่มือ PDF (พร้อมภาพประกอบทั้ง PC และมือถือ) ได้ตลอดเวลาครับ',
    action: () => { if (typeof showView === 'function') showView('home'); },
  });
  return steps;
}

let _tourSteps = [];
let _tour = -1;

function _tourDoneKey() {
  const u = (window.state && (state.username || state.user)) || 'user';
  return `orgchat_tour_done_v2_${u}`;
}

function startTour() {
  closeHelp();
  _tourSteps = _buildTourSteps();
  _tour = 0;
  showTourStep();
}

function endTour() {
  _tour = -1;
  const spot = $('tourSpot'), card = $('tourCard');
  if (spot) spot.hidden = true;
  if (card) card.hidden = true;
  localStorage.setItem('orgchat_tour_done', '1');
  localStorage.setItem(_tourDoneKey(), '1');
}

function tourGo(d) {
  _tour += d;
  if (_tour < 0) _tour = 0;
  if (_tour >= _tourSteps.length) endTour(); else showTourStep();
}

function _positionTourSpot(step) {
  if (_tour < 0 || !step) return;
  const spot = $('tourSpot'), card = $('tourCard');
  if (!spot || !card) return;
  const el = step.target && document.querySelector(step.target);
  const r = el && el.getBoundingClientRect();
  const seen = r && r.width > 0 && r.height > 0 && r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight;
  const box = seen ? [r.left - 4, r.top - 4, r.width + 8, r.height + 8] : [innerWidth / 2, innerHeight / 2, 0, 0];
  ['left', 'top', 'width', 'height'].forEach((k, i) => { spot.style[k] = `${box[i]}px`; });

  if (innerWidth <= 640) {
    // ถ้าปุ่มเป้าหมายอยู่ครึ่งล่างของจอ (เช่น แถบเมนูล่าง) ให้ย้ายการ์ดไปด้านบน จะได้ไม่บังจุดที่ชี้
    const targetAtBottom = seen && r.top > innerHeight * 0.55;
    card.classList.toggle('tour-dock-top', !!targetAtBottom);
  } else {
    card.classList.remove('tour-dock-top');
    let x = seen ? r.right + 18 : (innerWidth - card.offsetWidth) / 2;
    if (x + card.offsetWidth > innerWidth - 16) x = Math.max(16, (seen ? r.left - card.offsetWidth - 18 : (innerWidth - card.offsetWidth) / 2));
    const y = (seen ? r.top + r.height / 2 : innerHeight / 2) - card.offsetHeight / 2;
    card.style.left = `${Math.max(16, Math.min(x, innerWidth - card.offsetWidth - 16))}px`;
    card.style.top = `${Math.max(16, Math.min(y, innerHeight - card.offsetHeight - 16))}px`;
  }
}

let _tourScrollRaf = 0;
function _syncTourOnScroll() {
  if (_tour < 0 || _tourScrollRaf) return;
  _tourScrollRaf = requestAnimationFrame(() => {
    _tourScrollRaf = 0;
    _positionTourSpot(_tourSteps[_tour]);
  });
}

function showTourStep() {
  const step = _tourSteps[_tour];
  if (!step) return;
  const spot = $('tourSpot'), card = $('tourCard'), last = _tour === _tourSteps.length - 1;
  if (!spot || !card) return;

  const mm = document.getElementById('mobileMenuModal');
  if (mm) mm.classList.add('hidden');

  if (typeof step.action === 'function') {
    try { step.action(); } catch (_) {}
  }
  const activeView = document.querySelector('.view:not(.hidden)');
  if (activeView) activeView.scrollTop = 0;

  $('tTitle').textContent = step.title;
  const pct = Math.round(((_tour + 1) / _tourSteps.length) * 100);
  $('tBody').innerHTML =
    `<div class="tour-progress"><span style="width:${pct}%"></span></div>` +
    `<div>${escHtml(step.text)}</div>` +
    (step.tip ? `<div class="tour-tip"><b>คำแนะนำ:</b> ${escHtml(step.tip)}</div>` : '');
  $('tStep').textContent = `ขั้นตอนที่ ${_tour + 1} จาก ${_tourSteps.length}`;
  $('tPrev').hidden = !_tour;
  $('tNext').textContent = last ? 'เริ่มใช้งาน' : 'ถัดไป';
  const skipBtn = card.querySelector('.tour-skip');
  if (skipBtn) skipBtn.hidden = last;
  spot.hidden = card.hidden = false;

  const align = () => {
    if (_tour < 0 || _tourSteps[_tour] !== step) return;
    const el = step.target && document.querySelector(step.target);
    const group = el && el.closest('details');
    if (group) group.open = true;
    if (el) el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
    _positionTourSpot(step);
    requestAnimationFrame(() => _positionTourSpot(step));
  };
  align();
  setTimeout(align, 180);
}
addEventListener('keydown', e => { if (e.key === 'Escape' && _tour >= 0) endTour(); });
addEventListener('resize', () => { if (_tour >= 0) showTourStep(); });
document.addEventListener('scroll', _syncTourOnScroll, true);

// เปิดทัวร์/เช็กลิสต์ต้อนรับอัตโนมัติสำหรับผู้ใช้ที่เข้าใช้งานครั้งแรก
function maybeAutoStartOnboarding() {
  if (!window._userAuthed || !window.state || !state.username || !state.hasOrg) return;
  const login = document.getElementById('loginOverlay');
  if (login && !login.classList.contains('hidden')) return;
  if (localStorage.getItem(_tourDoneKey()) || localStorage.getItem('orgchat_tour_done')) return;
  if (_tour >= 0 || _helpOpen()) return;
  setTimeout(() => {
    if (!localStorage.getItem(_tourDoneKey()) && _tour < 0) {
      startTour();
    }
  }, 1200);
}
window.maybeAutoStartOnboarding = maybeAutoStartOnboarding;

// ── HELP CENTER (ละเอียด ครบทุกฟีเจอร์ + เช็กลิสต์ตั้งค่าสด) ─────────
const _go = (view, label, pane) =>
  `<button type="button" onclick="closeHelp();showView('${view}');${pane ? `setTimeout(()=>{const t=document.querySelector('#view-${view} [data-pane=\\'${pane}\\']');if(t)t.click();},120);` : ''}" class="help-go">${label}</button>`;

const HCATS = [
  { id: 'start', lbl: 'เริ่มต้นใช้งาน', ico: IC.check, items: [
    { q: 'เพิ่งเข้ามาครั้งแรก ควรตั้งค่าอะไรก่อนบ้าง?', a: `<ol><li><strong>เชื่อมบอท LINE:</strong> เพื่อรับแจ้งเตือนอนุมัติลา นัดประชุม และส่งสลิปผ่าน LINE</li><li><strong>เปิดล็อก 2 ชั้น (2FA):</strong> ป้องกันการแอบอ้างเข้าใช้งานบัญชี</li><li><strong>ตรวจโปรไฟล์และองค์กร:</strong> กดที่ชื่อองค์กรมุมซ้ายบน (หรือแถบหัวบนมือถือ) เพื่อสลับองค์กร</li><li><strong>ทดลองอ่านเอกสาร &amp; ถาม AI:</strong> เปิดคลังความรู้และแชทกับ AI</li></ol>${_go('settings', 'ไปหน้าตั้งค่าบัญชี', 'setConnect')}` },
    { q: 'อยากอ่านหรือดาวน์โหลดคู่มือการใช้งานฉบับเต็ม (PDF)', a: 'กดปุ่ม <strong>เปิดอ่านคู่มือ (PDF)</strong> ด้านบนของหน้าต่างนี้ได้เลย (สามารถกดบันทึกหรือสั่งพิมพ์จากหน้า PDF ได้ทันที) มีภาพประกอบครบทั้งเวอร์ชันคอมพิวเตอร์และมือถือ เหมาะสำหรับอ่านเองหรือส่งให้พนักงานใหม่ในบริษัท' },
    { q: 'อยู่หลายองค์กรด้วยอีเมลเดียว สลับองค์กรตรงไหน?', a: '<strong>บนคอมพิวเตอร์:</strong> กดที่ชื่อองค์กรมุมซ้ายบนของแถบเมนู<br><strong>บนมือถือ:</strong> กดชื่อองค์กรตรงแถบด้านบนสุด หรือเปิดเมนู <strong>เพิ่มเติม</strong> มุมขวาล่าง แล้วกดปุ่ม <strong>สลับองค์กร / + สร้าง</strong> ด้านบนสุดของเมนู ข้อมูลและสิทธิ์ของแต่ละองค์กรแยกขาดจากกัน 100%' },
  ] },
  { id: 'line', lbl: 'เชื่อมต่อ LINE', ico: IC.msg, items: [
    { q: 'วิธีเชื่อมต่อ LINE ส่วนตัวเพื่อรับแจ้งเตือนและส่งสลิป (ทีละขั้น)', a: `<ol><li>ไปที่ <strong>การตั้งค่า → แท็บ บัญชีที่เชื่อม</strong></li><li>กดปุ่ม <strong>เชื่อมต่อ</strong> ที่แถว <strong>รับแจ้งเตือนทาง LINE</strong></li><li>เพิ่มเพื่อนบอท <strong>@905gsngi</strong> แล้วพิมพ์คำว่า <strong>ผูกบัญชี</strong> หรือ <strong>/link</strong> ในแชทบอท</li><li>นำรหัส 8 ตัวที่บอทตอบกลับมากรอกลงบนหน้าเว็บ (รหัสใช้ได้ 10 นาที)</li></ol>${_go('settings', 'ไปหน้าเชื่อมต่อ LINE', 'setConnect')}` },
    { q: 'วิธีเชื่อมต่อ "เข้าสู่ระบบด้วย LINE" (LINE Login)', a: `ไปที่ <strong>การตั้งค่า → แท็บ บัญชีที่เชื่อม</strong> แล้วกด <strong>เชื่อมต่อ</strong> ที่แถว <strong>เข้าสู่ระบบด้วย LINE</strong> หลังจากผูกแล้ว ครั้งต่อไปสามารถกดปุ่ม LINE ที่หน้าเข้าสู่ระบบเพื่อล็อกอินได้ทันที${_go('settings', 'ไปหน้าบัญชีที่เชื่อม', 'setConnect')}` },
    { q: 'คำสั่งลัดที่พิมพ์สั่งบอท LINE ได้มีอะไรบ้าง?', a: '• <strong>ส่งรูปสลิป/ใบเสร็จ:</strong> AI อ่านยอดและจัดเก็บลงโฟลเดอร์ Google Drive + Sheets อัตโนมัติ<br>• <strong>สรุปยอดวันนี้ / รายจ่ายวันนี้:</strong> ดูสรุปรายจ่ายประจำวัน<br>• <strong>สรุปรายจ่ายเดือนนี้:</strong> ดูสรุปรายจ่ายประจำเดือน<br>• <strong>สลับองค์กร:</strong> สลับบริษัทที่ต้องการส่งสลิปหรือถาม AI (เฉพาะคนที่มี ≥ 2 องค์กร)<br>• <strong>ผูกบัญชี / /link:</strong> ขอรหัส 8 ตัวเชื่อมต่อบัญชี' },
    { q: 'ใช้บอทในกลุ่ม LINE ของบริษัทอย่างไร', a: 'ให้ผู้ดูแลเปิดหมวด <strong>ผู้ดูแล → LINE</strong> แล้วกดเพิ่มกลุ่มและทำตามขั้นตอนในหน้าจอ จากนั้นทุกคนในกลุ่มจะส่งสลิปและรับประกาศร่วมกันได้' },
  ] },
  { id: 'sec', lbl: 'ความปลอดภัย 2FA', ico: IC.cog, items: [
    { q: 'วิธีเปิดการยืนยันตัวตน 2 ชั้น (2FA) ทีละขั้น', a: `<ol><li>ไปที่ <strong>การตั้งค่า → แท็บ ความปลอดภัย</strong></li><li>ในหัวข้อ <strong>การยืนยันตัวตนสองชั้น (2FA)</strong> เลือกวิธีที่ต้องการ: <strong>แอป Authenticator</strong> (สแกน QR ด้วย Google/Microsoft Authenticator) หรือ <strong>รหัส OTP ทางอีเมล</strong></li><li>กรอกรหัส 6 หลักเพื่อยืนยันการเปิดใช้งาน</li><li>บันทึกรหัสสำรอง (Backup Codes) เก็บไว้ในที่ปลอดภัย</li></ol>${_go('settings', 'ไปเปิดล็อก 2 ชั้น (2FA)', 'setSecurity')}` },
    { q: 'เปลี่ยนรหัสผ่าน หรือลืมรหัสผ่านทำอย่างไร?', a: `<strong>เปลี่ยนรหัสผ่าน:</strong> ไปที่ <strong>การตั้งค่า → ความปลอดภัย</strong><br><strong>ลืมรหัสผ่าน:</strong> กด <strong>ลืมรหัสผ่าน?</strong> ที่หน้าเข้าสู่ระบบ ระบบจะส่งรหัส 6 หลักไปยังอีเมลหรือ LINE ที่เชื่อมต่อไว้${_go('settings', 'ไปหน้าความปลอดภัย', 'setSecurity')}` },
  ] },
  { id: 'kb', lbl: 'เอกสารและ AI', ico: IC.book, items: [
    { q: 'อ่านและค้นหาเอกสารของบริษัทได้ที่ไหน?', a: `เปิดเมนู <strong>ความรู้และ AI → คลังความรู้</strong> (บนมือถือ: เมนู <strong>เพิ่มเติม → คลังความรู้</strong>) เลือกหมวดหมู่หรือพิมพ์คำค้นหาเพื่อเปิดอ่านและดาวน์โหลดไฟล์ได้ทันที${_go('kb', 'เปิดคลังความรู้')}` },
    { q: 'อัปโหลดเอกสารให้ AI เรียนรู้อย่างไร?', a: `ผู้ที่มีสิทธิ์แก้ไขกดปุ่ม <strong>เพิ่มไฟล์</strong> ในหน้าคลังความรู้ รองรับ PDF, Word, Excel, PowerPoint, CSV, ข้อความ และรูปภาพ (สูงสุด 50 MB) จากนั้น AI จะนำเนื้อหามาตอบคำถามได้ทันที${_go('kb', 'เปิดคลังความรู้')}` },
    { q: 'ถาม AI, ใช้ช่วยตอบลูกค้า และวิเคราะห์ข้อมูล Excel/CSV อย่างไร?', a: `• <strong>แชทกับ AI:</strong> ถามเรื่องงาน/นโยบายจากคลังความรู้ขององค์กรปัจจุบัน<br>• <strong>ช่วยตอบแชทลูกค้า:</strong> วางคำถามลูกค้าแล้วให้ AI ร่างคำตอบเลือกโทนได้ 4 แบบ (เป็นกันเอง/ทางการ/ขาย/กระชับ)<br>• <strong>วิเคราะห์ข้อมูล:</strong> อัปโหลด CSV/Excel ให้ AI สร้างกราฟและสรุปอัตโนมัติ<br>• <strong>วิกิองค์กร &amp; Google Drive:</strong> เขียนคู่มือภายในร่วมกันและเปิดดูไฟล์ Drive ขององค์กร${_go('reply-assistant', 'เปิดช่วยตอบแชทลูกค้า')}` },
  ] },
  { id: 'work', lbl: 'งานประจำวัน', ico: IC.cal, items: [
    { q: 'แชททีม โทรเสียง/วิดีโอคอล และฟีดทีมใช้งานอย่างไร?', a: `• <strong>ข้อความทีม:</strong> แชทกลุ่ม/ส่วนตัว ส่งไฟล์ ปักหมุด และกดไอคอนโทร/วิดีโอคอลมุมขวาบนห้องแชท<br>• <strong>ฟีดทีม:</strong> โพสต์ประกาศ สร้างโพลโหวต และส่งการ์ดประกาศเข้ากลุ่ม LINE อัตโนมัติ<br>• <strong>ปฏิทิน:</strong> ดูนัดหมาย วันหยุดไทย และวันลาทีม${_go('messages', 'เปิดข้อความทีม')}` },
    { q: 'ลงเวลาเข้างาน (GPS) และขอลางานอย่างไร?', a: `<strong>ลงเวลา:</strong> เปิดหน้า <strong>ลงเวลาเข้างาน</strong> และอนุญาตพิกัด GPS เพื่อเช็กอิน/เช็กเอาต์<br><strong>ขอลางาน:</strong> เปิด <strong>งานและทีม → ลางาน</strong> เลือกประเภท วันลา แนบใบรับรองแพทย์ แล้วกดส่งคำขอ${_go('leave', 'เปิดหน้าลางาน')}` },
    { q: 'ใช้งานกระดานงาน (Kanban), บันทึกประชุม และไวท์บอร์ดอย่างไร?', a: `• <strong>กระดานงาน:</strong> สร้างการ์ด มอบหมายงาน ตั้งวันครบกำหนด และลากเปลี่ยนสถานะ<br>• <strong>บันทึกประชุม:</strong> จดบันทึกและให้ AI สรุป Action Items<br>• <strong>ไวท์บอร์ด:</strong> กระดานวาดและระดมสมองร่วมกันแบบเรียลไทม์${_go('kanban', 'เปิดกระดานงาน')}` },
  ] },
  { id: 'fin', lbl: 'รายจ่ายและเอกสาร', ico: IC.money, items: [
    { q: 'บันทึกรายจ่ายและส่งสลิปอัตโนมัติทำอย่างไร?', a: `ส่งรูปสลิปหรือใบเสร็จในแชทบอท LINE ได้เลย ระบบ AI OCR จะอ่านยอดเงิน วันที่ และจัดเก็บเข้าโฟลเดอร์ Google Drive + Sheets อัตโนมัติ พร้อม Export Excel ส่งบัญชีได้ที่หน้า <strong>รายจ่ายองค์กร</strong>${_go('dashboard', 'เปิดรายจ่ายองค์กร')}` },
    { q: 'ออกใบเสนอราคา / หัก ณ ที่จ่าย / ใบแทนใบเสร็จ และจัดการลูกค้า CRM ที่ไหน?', a: `เปิดหมวด <strong>เงินและลูกค้า</strong>:<br>• <strong>ใบเสนอราคา:</strong> ออกใบเสนอราคา/ใบแจ้งหนี้/ใบเสร็จ A4 พร้อมโลโก้และเก็บลง Drive<br>• <strong>หัก ณ ที่จ่าย (ภ.ง.ด.):</strong> ดูสรุปรายเดือนและดาวน์โหลด PDF<br>• <strong>ใบแทนใบเสร็จ:</strong> สแกนรูปใบเสร็จเดิมด้วย AI แล้วออกใบแทน PDF<br>• <strong>ลูกค้า (CRM):</strong> เก็บข้อมูลลูกค้าและติดตามดีลการขาย${_go('quotation', 'เปิดใบเสนอราคา')}` },
  ] },
  { id: 'admin', lbl: 'ผู้ดูแลและ HR', ico: IC.bot, items: [
    { q: 'เชิญพนักงานเข้าองค์กรและกำหนดสิทธิ์อย่างไร?', a: `เปิดหมวด <strong>ผู้ดูแล → จัดการองค์กร</strong> กด <strong>เชิญสมาชิก</strong> (อีเมล/ลิงก์/QR) และคลิกชื่อสมาชิกเพื่อกำหนดตำแหน่ง แผนก หัวหน้างาน และเปิด-ปิดสิทธิ์รายบุคคล (เช่น ดูรายจ่าย, อนุมัติการลา, ออกหนังสือรับรองเงินเดือน)${_go('org', 'เปิดจัดการองค์กร')}` },
    { q: 'ออกหนังสือรับรองเงินเดือนมาตรฐานบริษัทที่ไหน?', a: `เปิดหมวด <strong>ผู้ดูแล → หนังสือรับรองเงินเดือน</strong> (เฉพาะ Admin หรือผู้ที่ได้รับสิทธิ์ <strong>ออกหนังสือรับรองเงินเดือน</strong>) รองรับทั้งภาษาไทย (ฟอนต์ TH Sarabun New) และภาษาอังกฤษ สำหรับยื่นธนาคารและขอวีซ่า${_go('salary-cert', 'เปิดหนังสือรับรองเงินเดือน')}` },
  ] },
];
let _hc='start';

function _initHelpModal() {
  const m = document.getElementById('helpModal');
  if (m && !m._hasHelpListener) {
    m._hasHelpListener = true;
    m.addEventListener('click', e => { if (e.target === m) closeHelp(); });
  }
}
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', _initHelpModal);
} else {
  _initHelpModal();
}

let _hOpener=null;
function _helpOpen(){const m=document.getElementById('helpModal');return !!m&&m.classList.contains('open');}
function openHelp(){
  _initHelpModal();
  const m=document.getElementById('helpModal');if(!m)return;
  const login=document.getElementById('loginOverlay');
  const guest=!!login&&!login.classList.contains('hidden');
  if(guest)_hc='sec';
  m.classList.toggle('guest',guest);
  m.classList.add('open');
  _hOpener=document.activeElement;
  _hw(_hc);
  document.getElementById('helpSearch').focus();
}
function closeHelp(){
  if(!_helpOpen())return;
  document.getElementById('helpModal').classList.remove('open');
  if(_hOpener&&_hOpener.focus)_hOpener.focus();
  _hOpener=null;
}

function _hn(active){
  document.getElementById('helpNav').innerHTML=
    HCATS.map(c=>'<button type="button" class="hnav-item'+(c.id===active?' active':'')+'" onclick="_hw(\''+c.id+'\')">'+c.ico+'<span>'+c.lbl+'</span></button>').join('');
}
function _hw(id){_hc=id;document.getElementById('helpSearch').value='';_hn(id);_hb(id);}
const _HMORE='<p class="help-more">ยังหาคำตอบไม่ได้? <a href="mailto:mxmm2547@gmail.com">ติดต่อทีมงาน</a></p>';

async function _renderSetupChecklistInto(container) {
  if (!container || !window._userAuthed) return;
  try {
    const [meRes, tfaRes] = await Promise.all([
      apiFetch('/api/user/my-settings').catch(() => null),
      apiFetch('/api/2fa/status').catch(() => null),
    ]);
    const hasLineBot = !!(meRes && meRes.line_user_id);
    const hasLineLogin = !!(meRes && meRes.line_login_id);
    const hasGoogle = !!(meRes && meRes.google_email);
    const has2FA = !!(tfaRes && (tfaRes.enabled || tfaRes.totp_enabled));
    const items = [
      { done: hasLineBot, title: 'เชื่อมต่อบอท LINE (รับแจ้งเตือนและส่งสลิป)', desc: 'รับการ์ดอนุมัติลา นัดประชุม และส่งสลิปบัญชีอัตโนมัติ', view: 'settings', pane: 'setConnect' },
      { done: hasLineLogin, title: 'เชื่อมต่อเข้าสู่ระบบด้วย LINE (LINE Login)', desc: 'ล็อกอินเข้าเว็บครั้งต่อไปด้วยปุ่ม LINE ในคลิกเดียว', view: 'settings', pane: 'setConnect' },
      { done: has2FA, title: 'เปิดการยืนยันตัวตน 2 ชั้น (2FA)', desc: 'เพิ่มความปลอดภัยด้วย Authenticator หรือ OTP ทางอีเมล', view: 'settings', pane: 'setSecurity' },
      { done: hasGoogle, title: 'เชื่อมต่อบัญชี Google', desc: 'ใช้ล็อกอินเร็วและเชื่อมต่อ Google Drive / Sheets', view: 'settings', pane: 'setConnect' },
    ];
    const doneCnt = items.filter(x => x.done).length;
    const pct = Math.round((doneCnt / items.length) * 100);
    container.innerHTML = `
      <div class="help-checklist">
        <div class="help-cl-head">
          <b>เช็กลิสต์ตั้งค่าบัญชีของคุณ</b>
          <small>เสร็จแล้ว ${doneCnt} / ${items.length} รายการ (${pct}%)</small>
        </div>
        <div class="help-cl-bar"><span style="width:${pct}%"></span></div>
        ${items.map(it => `
          <div class="help-cl-item${it.done ? ' done' : ''}">
            <span class="help-cl-dot">${it.done ? '✓' : ''}</span>
            <div class="help-cl-info"><b>${it.title}</b><small>${it.desc}</small></div>
            ${it.done
              ? '<span class="help-cl-done-tag">เรียบร้อยแล้ว</span>'
              : `<button type="button" class="help-cl-go" onclick="closeHelp();showView('${it.view}');setTimeout(()=>{const t=document.querySelector('#view-${it.view} [data-pane=\\'${it.pane}\\']');if(t)t.click();},120);">ตั้งค่าเลย</button>`}
          </div>
        `).join('')}
      </div>`;
  } catch (_) {}
}

function _hb(id){
  const c=HCATS.find(x=>x.id===id);if(!c)return;
  const body=document.getElementById('helpBody');
  const clHolder = (id === 'start' && window._userAuthed) ? '<div id="helpChecklistHost"></div>' : '';
  body.innerHTML='<h3>'+c.lbl+'</h3>'+clHolder+c.items.map(it=>_fq(it)).join('')+_HMORE;
  body.scrollTop=0;
  if (id === 'start' && window._userAuthed) {
    _renderSetupChecklistInto(document.getElementById('helpChecklistHost'));
  }
}
function _fq(it,lbl){return '<div class="hfaq"><button type="button" class="hfaq-q" aria-expanded="false" onclick="_ft(this)"><span>'+it.q+(lbl?'<small>'+lbl+'</small>':'')+'</span>'+IC.chev+'</button><div class="hfaq-a" hidden>'+it.a+'</div></div>';}
function _ft(btn){const a=btn.nextElementSibling;a.hidden=!a.hidden;btn.setAttribute('aria-expanded',String(!a.hidden));}

function filterHelp(q){
  const v=q.trim().toLowerCase();if(!v){_hn(_hc);_hb(_hc);return;}
  const text=h=>h.replace(/<[^>]*>/g,' ').toLowerCase();
  const res=[];HCATS.forEach(c=>c.items.forEach(it=>{if(text(it.q).includes(v)||text(it.a).includes(v))res.push(_fq(it,c.lbl));}));
  _hn(null);
  document.getElementById('helpBody').innerHTML='<h3>'+(res.length?'พบ '+res.length+' คำตอบ':'ไม่พบคำตอบ ลองใช้คำที่สั้นลง')+'</h3>'+res.join('')+_HMORE;
}

window.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&_helpOpen()){closeHelp();return;}
  // กำลังพิมพ์อยู่ ให้ ? เป็นตัวอักษรปกติ
  if(e.key!=='?'||(e.target.closest&&e.target.closest('input,textarea,select,[contenteditable]:not([contenteditable="false"])')))return;
  _helpOpen()?closeHelp():openHelp();
});

// ─── Financial Dashboard & Reports UI ───
/* ─── helpers ─── */
const _api = (url, opts={}) => fetch(url, {headers:{'Content-Type':'application/json'}, credentials:'same-origin', ...opts});
const _json = (url, opts={}) => _api(url, opts).then(r=>r.json());
function _fmt(n){ return Number(n||0).toLocaleString('th-TH', {minimumFractionDigits:2, maximumFractionDigits:2}); }
function _fmtDate(s){ return s ? s.substring(0,10) : '—'; }

/* ─── ฟอร์มและรายการสินค้าที่ใช้ร่วมกัน ─── */
const formRead = f => Object.fromEntries(new FormData(f));
const formFill = (f, o) => [...f.elements].forEach(el => { if (el.name && el.type !== 'file' && o[el.name] != null) el.value = o[el.name]; });
// ข้อความจำกัดแพ็กเกจมีหน้าต่างของตัวเองแล้ว จึงไม่เตือนซ้ำ
const failed = (e, msg) => { if (e.message !== '__billing_handled__') toast(e.message || msg || 'ทำรายการไม่สำเร็จ ลองใหม่อีกครั้ง', 'error'); };
const sendJson = (url, method, body) => apiFetch(url, { method, body: body && JSON.stringify(body) });

const itemRow = (it = {}) => `
  <div class="item-row">
    <input data-k="name" class="ui-input" value="${escHtml(it.name)}" placeholder="ชื่อสินค้าหรือบริการ" aria-label="ชื่อสินค้าหรือบริการ">
    <input data-k="qty" class="ui-input" type="number" min="0" step="any" value="${it.qty ?? 1}" placeholder="จำนวน" aria-label="จำนวน">
    <input data-k="unit" class="ui-input" value="${escHtml(it.unit)}" placeholder="หน่วย" aria-label="หน่วย">
    <input data-k="price" class="ui-input" type="number" min="0" step="any" value="${it.price ?? ''}" placeholder="ราคา" aria-label="ราคาต่อหน่วย">
    <button type="button" class="ui-icon" onclick="itemRemove(this)" title="ลบรายการ" aria-label="ลบรายการ"><i data-lucide="x"></i></button>
  </div>`;
function itemsFill(f, items) {
  f.querySelector('.items').innerHTML = (items && items.length ? items : [{}]).map(itemRow).join('');
  initIcons();
}
function itemAdd(btn) {
  const box = btn.form.querySelector('.items');
  box.insertAdjacentHTML('beforeend', itemRow());
  initIcons();
  box.lastElementChild.querySelector('input').focus();
}
function itemRemove(btn) {
  const f = btn.form;
  btn.parentElement.remove();
  f.dispatchEvent(new Event('input'));
}
const itemsRead = f => [...f.querySelectorAll('.items > .item-row')].map(r => {
  const v = k => r.querySelector(`[data-k=${k}]`).value;
  return { name: v('name').trim(), qty: Number(v('qty')) || 0, unit: v('unit'), price: Number(v('price')) || 0 };
}).filter(it => it.name || it.price);

/* ─── ใบเสนอราคาและใบแจ้งหนี้ ─── */
let _qtList = [], _qtStatus = '';
const QT_STATUS = { draft: 'ร่าง', sent: 'ส่งแล้ว', approved: 'อนุมัติแล้ว', paid: 'ชำระแล้ว', rejected: 'ไม่อนุมัติ' };
const QT_TYPE = { quotation: 'ใบเสนอราคา', invoice: 'ใบแจ้งหนี้', receipt: 'ใบเสร็จรับเงิน' };

function switchQtTab(tab) {
  $('qtListPanel').classList.toggle('hidden', tab === 'doc');
  $('qtDocPanel').classList.toggle('hidden', tab !== 'doc');
  if (tab !== 'doc') loadQuotations();
}

async function loadQuotations() {
  try { _qtList = (await apiFetch('/api/quotations')).quotations || []; renderQuotations(); }
  catch (e) { $('quotation-list').innerHTML = `<p class="ui-empty bad">${escHtml(e.message)}</p>`; }
}

function renderQuotations() {
  const q = $('qt-search').value.toLowerCase().trim(), type = $('qt-type-f').value;
  const found = _qtList.filter(x => (!type || x.type === type) && (!q || `${x.quotation_no} ${x.customer_name} ${x.customer_company}`.toLowerCase().includes(q)));
  const list = found.filter(x => !_qtStatus || x.status === _qtStatus);
  $('qtTabs').innerHTML = Object.entries({ '': 'ทั้งหมด', ...QT_STATUS }).map(([k, label]) => {
    const n = k ? found.filter(x => x.status === k).length : found.length;
    return `<button type="button" class="${k === _qtStatus ? 'active' : ''}" onclick="_qtStatus='${k}'; renderQuotations()">${label}${n ? ` (${n})` : ''}</button>`;
  }).join('');
  $('qtSum').textContent = list.length ? `${list.length} ฉบับ รวม ${_fmt(list.reduce((a, x) => a + Number(x.total || 0), 0))} บาท` : '';
  $('quotation-list').innerHTML = list.map(x => {
    const paidAmt = Number(x.paid_amount || 0);
    const totalAmt = Number(x.total || 0);
    const payMeta = x.payment_status === 'partial' && totalAmt > 0
      ? ` · ชำระแล้ว ${_fmt(paidAmt)} / ${_fmt(totalAmt)}`
      : (x.parent_no ? ` · อ้างอิง ${x.parent_no}` : '');
    const chainBtn = x.type === 'quotation'
      ? `<button type="button" class="ui-btn" onclick="convertSalesDoc(${x.id}, 'invoice')" title="แปลงเป็นใบแจ้งหนี้">ออกใบแจ้งหนี้</button>`
      : (x.type === 'invoice' && x.status !== 'paid'
        ? `<button type="button" class="ui-btn main" onclick="openSalesPaymentModal(${x.id})">รับชำระเงิน</button>`
        : '');
    return `
    <div class="ui-row wrap">
      <button type="button" class="grow" onclick="openQuotationModal(${x.id})"><b>${escHtml(x.customer_name || 'ไม่ระบุลูกค้า')}</b><small>${escHtml(x.quotation_no)} · ${QT_TYPE[x.type] || ''}${escHtml(payMeta)} · ${serverDate(x.created_at).toLocaleDateString('th-TH', { dateStyle: 'medium' }).replace(/ /g, '\u00a0')}</small></button>
      <span class="side"><b>${_fmt(x.total)}</b><small class="phone qt-st ${escHtml(x.status)}">${QT_STATUS[x.status] || escHtml(x.status)}</small></span>
      ${chainBtn}
      <select class="ui-input desk qt-st ${escHtml(x.status)}" onchange="changeQuotationStatus(${x.id}, this.value)" aria-label="สถานะ">
        ${QT_STATUS[x.status] ? '' : `<option>${escHtml(x.status)}</option>`}${Object.entries(QT_STATUS).map(([k, v]) => `<option value="${k}" ${k === x.status ? 'selected' : ''}>${v}</option>`).join('')}
      </select>
      <button type="button" class="ui-icon" onclick="downloadQtPdf(${x.id})" title="ดาวน์โหลด PDF" aria-label="ดาวน์โหลด PDF ${escHtml(x.quotation_no)}"><i data-lucide="download"></i></button>
    </div>`;
  }).join('') || `<p class="ui-empty">${_qtList.length ? 'ไม่พบเอกสารที่ตรงกับที่เลือก' : 'ยังไม่มีเอกสาร กด "สร้างเอกสาร" เพื่อเริ่มใบแรก'}</p>`;
  initIcons();
}

async function convertSalesDoc(id, targetType) {
  const lbl = targetType === 'receipt' ? 'ใบเสร็จรับเงิน' : 'ใบแจ้งหนี้';
  try {
    const res = await sendJson(`/api/quotations/${id}/convert`, 'POST', { target_type: targetType });
    const q = res.quotation || {};
    toast(res.already_existed ? `มี${lbl} ${q.quotation_no || ''} อยู่แล้ว` : `สร้าง${lbl} ${q.quotation_no || ''} เรียบร้อยแล้ว`, 'success');
    loadQuotations();
  } catch (e) { failed(e); }
}
window.convertSalesDoc = convertSalesDoc;

function openSalesPaymentModal(id) {
  const doc = _qtList.find(x => Number(x.id) === Number(id));
  if (!doc) return;
  const total = Number(doc.total || 0);
  const paid = Number(doc.paid_amount || 0);
  const rem = Math.max(0, Math.round((total - paid) * 100) / 100);
  openFormModal(`บันทึกรับชำระเงิน · ${doc.quotation_no}`, `
    <p class="ui-muted" style="margin:0 0 8px">ยอดรวม ${_fmt(total)} บาท · ชำระแล้ว ${_fmt(paid)} บาท · คงเหลือ <b>${_fmt(rem)} บาท</b></p>
    <div class="ui-form half">
      <label>ยอดรับชำระครั้งนี้ (บาท)<input class="ui-input" type="number" step="0.01" min="0.01" name="amount" value="${rem || total}" required></label>
      <label>วิธีชำระเงิน
        <select class="ui-input" name="payment_method">
          <option value="transfer">โอนบัญชีธนาคาร</option>
          <option value="promptpay">พร้อมเพย์</option>
          <option value="cash">เงินสด</option>
          <option value="cheque">เช็ค</option>
        </select>
      </label>
    </div>
    <label>หมายเหตุ / เลขที่อ้างอิง<input class="ui-input" name="payment_note" maxlength="300" placeholder="เช่น โอนเข้า กสิกรไทย"></label>
    <label class="ui-row" style="cursor:pointer;margin-top:6px">
      <input type="checkbox" name="issue_receipt" value="1" checked>
      <span class="grow"><b>ออกใบเสร็จรับเงิน (RC) อัตโนมัติ</b><small>สร้างใบเสร็จเชื่อมโยงจากใบแจ้งหนี้นี้ทันที</small></span>
    </label>
  `, async (formEl) => {
    const v = Object.fromEntries(new FormData(formEl));
    const rcCb = formEl.querySelector('input[name="issue_receipt"]');
    const res = await sendJson(`/api/quotations/${id}/payment`, 'POST', {
      amount: Number(v.amount || 0),
      payment_method: v.payment_method || 'transfer',
      payment_note: v.payment_note || '',
      issue_receipt: !!(rcCb ? rcCb.checked : v.issue_receipt),
    });
    const rcNo = res.receipt && res.receipt.quotation_no ? ` และออกใบเสร็จ ${res.receipt.quotation_no}` : '';
    toast(`บันทึกรับชำระเงินเรียบร้อยแล้ว${rcNo}`, 'success');
    loadQuotations();
  }, { ok: 'บันทึกการรับชำระ' });
}
window.openSalesPaymentModal = openSalesPaymentModal;

async function changeQuotationStatus(id, status) {
  try { await sendJson(`/api/quotations/${id}/status`, 'POST', { status }); toast('เปลี่ยนสถานะแล้ว', 'success'); }
  catch (e) { failed(e); }
  loadQuotations();
}

function downloadQtPdf(id) {
  const x = _qtList.find(q => q.id === id);
  return downloadFile(`/api/quotations/${id}/pdf`, (x ? x.quotation_no : 'quotation') + '.pdf');
}

function openQuotationModal(id = null) {
  const f = $('qtForm'), x = _qtList.find(q => q.id === id) || {};
  f.reset();
  f.dataset.id = id || '';
  formFill(f, x);
  itemsFill(f, x.items);
  $('qtModalTitle').textContent = id ? `${QT_TYPE[x.type] || 'เอกสาร'} ${x.quotation_no}` : 'สร้างเอกสาร';
  f.querySelectorAll('.old').forEach(b => b.classList.toggle('hidden', !id));
  qtCalc();
  $('qtModal').classList.remove('hidden');
  if (!id) f.elements.customer_name.focus();
}

function qtCalc() {
  const f = $('qtForm'), n = k => Math.max(0, Number(f.elements[k].value) || 0), items = itemsRead(f);
  const subtotal = items.reduce((s, it) => s + it.qty * it.price, 0), base = Math.max(0, subtotal - n('discount'));
  const t = { subtotal, discount: n('discount'), vat_rate: n('vat_rate'), vat_amount: base * n('vat_rate') / 100, wht_rate: n('wht_rate'), wht_amount: base * n('wht_rate') / 100 };
  t.total = base + t.vat_amount - t.wht_amount;
  $('qtTotals').innerHTML = [['รวมรายการ', subtotal], ['ส่วนลด', -t.discount], ['VAT', t.vat_amount], ['หัก ณ ที่จ่าย', -t.wht_amount], ['ยอดสุทธิ (บาท)', t.total]]
    .filter(([, v], i) => v || i === 0 || i === 4).map(([k, v]) => `<div class="ui-kv"><span>${k}</span><b>${_fmt(v)}</b></div>`).join('');
  return { ...t, items };
}

async function saveQuotation(ev) {
  ev.preventDefault();
  const f = $('qtForm'), id = f.dataset.id, body = { ...formRead(f), ...qtCalc() };
  if (!body.items.length) { toast('เพิ่มสินค้าหรือบริการอย่างน้อย 1 รายการ', 'error'); return; }
  try {
    await sendJson('/api/quotations' + (id ? '/' + id : ''), id ? 'PUT' : 'POST', body);
    $('qtModal').classList.add('hidden');
    toast('บันทึกแล้ว', 'success');
    loadQuotations();
  } catch (e) { failed(e); }
}

async function deleteQuotation() {
  if (!await askFirst('ลบเอกสารนี้ถาวรใช่ไหม')) return;
  try { await sendJson('/api/quotations/' + $('qtForm').dataset.id, 'DELETE'); $('qtModal').classList.add('hidden'); loadQuotations(); }
  catch (e) { failed(e); }
}

// เปิดหน้าออกเอกสารพร้อมโลโก้ ถ้ามาจากหน้าต่างแก้ไขจะเติมข้อมูลให้
function openQtDoc(fromModal) {
  const f = $('docSale');
  switchQtTab('doc');
  docInit(f);
  if (fromModal) {
    const x = { ...formRead($('qtForm')), ...qtCalc() };
    $('qtModal').classList.add('hidden');
    docReset(f);
    const saved = _qtList.find(q => q.id == $('qtForm').dataset.id);
    formFill(f, { type: x.type, no: saved && saved.quotation_no, cust_name: x.customer_name, cust_addr: x.customer_address, cust_tax: x.customer_tax_id, discount: x.discount || '', vat_rate: ['0', '7'].includes(String(x.vat_rate)) ? x.vat_rate : 'x', vat: x.vat_amount.toFixed(2), wht: x.wht_amount ? x.wht_amount.toFixed(2) : '' });
    itemsFill(f, x.items);
    docDraw(f);
  }
}

/* ─── ออกเอกสาร A4 (ใบเสนอราคา ใบแจ้งหนี้ ใบเสร็จ ใบแทนใบเสร็จ) ─── */
const DOC_TYPES = {
  quotation: ['ใบเสนอราคา', 'QUOTATION', 'QT', 'ผู้สั่งซื้อ', 'ผู้เสนอราคา'],
  invoice: ['ใบแจ้งหนี้', 'INVOICE', 'IV', 'ผู้รับเอกสาร', 'ผู้วางบิล'],
  receipt: ['ใบเสร็จรับเงิน', 'RECEIPT', 'RE', 'ผู้จ่ายเงิน', 'ผู้รับเงิน'],
  replacement: ['ใบแทนใบเสร็จรับเงิน', 'REPLACEMENT RECEIPT', 'RR', 'ผู้จ่ายเงิน', 'ผู้รับเงิน']
};
let _docOrg = null;

async function docInit(f) {
  if (!f.dataset.ready) {
    f.dataset.ready = 1;
    docReset(f);
    const fit = f.querySelector('.paper-fit');
    new ResizeObserver(([e]) => { fit.style.zoom = e.contentRect.width / 794; }).observe(fit.parentElement);
  }
  docDraw(f);
  try { _docOrg = (await apiFetch('/api/org/profile')).profile || {}; } catch (e) { _docOrg = {}; }
  docSeller(f);
}

// เติมข้อมูลบริษัทเฉพาะช่องที่ยังว่าง
function docSeller(f) {
  const p = _docOrg || {}, el = f.elements;
  const org = { seller_name: p.business_name_th || f.dataset.org, seller_addr: [p.address_line1, p.address_line2, p.district, p.province, p.zipcode].filter(Boolean).join(' '), seller_tax: p.tax_id, seller_phone: p.phone };
  if (_docOrg) Object.entries(org).forEach(([k, v]) => { if (!el[k].value) el[k].value = v || ''; });
  docDraw(f);
}

function docReset(f) {
  f.reset();
  const today = localDateStr();
  f.elements.date.value = today;
  f.elements.no.value = `${DOC_TYPES[f.elements.type.value][2]}-${today.replace(/-/g, '')}-001`;
  itemsFill(f);
  docSeller(f);
}

function docType(f) {
  f.elements.no.value = f.elements.no.value.replace(/^[A-Z]{2}(?=-)/, DOC_TYPES[f.elements.type.value][2]);
  docDraw(f);
}

function thaiBahtText(num) {
  const N = ['', 'หนึ่ง', 'สอง', 'สาม', 'สี่', 'ห้า', 'หก', 'เจ็ด', 'แปด', 'เก้า'], D = ['', 'สิบ', 'ร้อย', 'พัน', 'หมื่น', 'แสน'];
  const read = s => [...String(Number(s))].map((d, i, a) => {
    const p = a.length - 1 - i;
    if (d === '0') return '';
    if (p === 1 && d < 3) return d === '1' ? 'สิบ' : 'ยี่สิบ';
    return p === 0 && d === '1' && a.length > 1 ? 'เอ็ด' : N[d] + D[p];
  }).join('');
  const [b, s] = Math.abs(num || 0).toFixed(2).split('.'), m = b.slice(0, -6);
  if (!Number(b) && !Number(s)) return 'ศูนย์บาทถ้วน';
  return (Number(b) ? (m ? read(m) + 'ล้าน' : '') + read(b.slice(-6)) + 'บาท' : '') + (Number(s) ? read(s) + 'สตางค์' : 'ถ้วน');
}

// html2pdf วาดข้อความที่ขึ้นบรรทัดใหม่กลางคำไทยผิดที่ จึงแยกแต่ละคำเป็นชิ้นของตัวเอง
function splitWords(root) {
  if (!window.Intl || !Intl.Segmenter) return;
  const words = new Intl.Segmenter('th', { granularity: 'word' }), walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), nodes = [];
  while (walk.nextNode()) if (/[฀-๿]/.test(walk.currentNode.data)) nodes.push(walk.currentNode);
  nodes.forEach(n => n.replaceWith(...[...words.segment(n.data)].map(s => {
    if (!s.segment.trim()) return s.segment;
    const el = document.createElement('span');
    el.textContent = s.segment;
    return el;
  })));
}

function docDraw(f) {
  const d = formRead(f), n = v => Number(v) || 0, [th, en, , left, right] = DOC_TYPES[d.type], items = itemsRead(f);
  const custom = d.vat_rate === 'x', re = d.type === 'replacement';
  f.querySelector('.doc-vat').classList.toggle('hidden', !custom);
  f.querySelectorAll('.doc-ref').forEach(el => el.classList.toggle('hidden', !re));
  if (re) f.querySelector('.doc-reason').classList.toggle('hidden', d.reason !== 'อื่นๆ');
  const sub = items.reduce((s, it) => s + it.qty * it.price, 0), base = sub - n(d.discount);
  const vat = custom ? n(d.vat) : base * n(d.vat_rate) / 100, total = Math.round((base + vat - n(d.wht)) * 100) / 100;
  const day = s => s ? new Date(s + 'T00:00').toLocaleDateString('th-TH', { day: 'numeric', month: 'long', year: 'numeric' }) : '-';
  const lines = (...a) => a.filter(Boolean).map(x => `<div>${escHtml(x)}</div>`).join('');
  const kv = rows => rows.map(([k, v, big]) => `<div class="kv ${big ? 'big' : ''}"><span>${k}</span><span>${escHtml(v)}</span></div>`).join('');
  const sign = (who, img) => `<div>${img ? `<img src="${img}" alt="">` : ''}<div class="line"></div><div>${who}</div><div>วันที่ ........ / ........ / ............</div></div>`;
  const logo = _safeUrl(_docOrg && _docOrg.logo_url), pen = _safeUrl(_docOrg && _docOrg.signature_url);
  f.querySelector('.paper').innerHTML = `
    <div class="top">
      <div class="from">${logo ? `<img src="${logo}" alt="">` : ''}<div><div class="name">${escHtml(d.seller_name || 'ชื่อบริษัทของคุณ')}</div>${lines(d.seller_addr, d.seller_tax && 'เลขผู้เสียภาษี ' + d.seller_tax, d.seller_phone && 'โทร ' + d.seller_phone)}</div></div>
      <div class="title"><div class="t">${th}</div><div>${en}</div>${re || d.type === 'receipt' ? '<div class="orig">ต้นฉบับ</div>' : ''}</div>
    </div>
    <div class="info">
      <div><div class="lab">ลูกค้า</div><div class="name">${escHtml(d.cust_name || '-')}</div>${lines(d.cust_addr, d.cust_tax && 'เลขผู้เสียภาษี ' + d.cust_tax, d.cust_contact && 'ผู้ติดต่อ ' + d.cust_contact)}</div>
      <div>${kv([['เลขที่', d.no || '-'], ['วันที่', day(d.date)], ...(re ? [['แทนใบเสร็จเลขที่', d.orig_no || '-'], ['ลงวันที่', day(d.orig_date)], ['เหตุผล', d.reason === 'อื่นๆ' ? d.reason_text || 'อื่นๆ' : d.reason]] : [])])}</div>
    </div>
    <table><thead><tr><th class="c">ลำดับ</th><th>รายการ</th><th class="n">จำนวน</th><th class="n">ราคาต่อหน่วย</th><th class="n">จำนวนเงิน</th></tr></thead><tbody>
      ${(items.length ? items : [{ name: '-', qty: 0, price: 0 }]).map((it, i) => `<tr><td class="c">${i + 1}</td><td>${escHtml(it.name || '-')}</td><td class="n">${it.qty.toLocaleString()} ${escHtml(it.unit)}</td><td class="n">${_fmt(it.price)}</td><td class="n">${_fmt(it.qty * it.price)}</td></tr>`).join('')}
    </tbody></table>
    <div class="sum">
      <div>(${thaiBahtText(total)})</div>
      <div>${kv([['รวมเป็นเงิน', _fmt(sub)], ...(n(d.discount) ? [['ส่วนลด', _fmt(-d.discount)]] : []), ['ภาษีมูลค่าเพิ่ม' + (custom ? '' : ` ${d.vat_rate}%`), _fmt(vat)], ...(n(d.wht) ? [['หัก ณ ที่จ่าย', _fmt(-d.wht)]] : []), ['ยอดสุทธิ (บาท)', _fmt(total), 1]])}</div>
    </div>
    ${re ? '<div class="law">เอกสารฉบับนี้ออกแทนใบเสร็จรับเงินฉบับเดิมที่สูญหายหรือชำรุด และถือเป็นหลักฐานการรับเงินที่ถูกต้องตามประมวลรัษฎากร</div>' : ''}
    <div class="sign">${sign(left)}${sign(right, pen)}</div>`;
  splitWords(f.querySelector('.paper'));
  return { quotation_no: d.no, customer_name: d.cust_name, customer_contact: d.cust_contact, subtotal: sub, total_discount: n(d.discount), grand_total: total };
}

// how: save = ดาวน์โหลด, open = เปิดในแท็บใหม่ (ซูมและพิมพ์ได้), drive = เก็บใน Google Drive ขององค์กร
async function docPdf(f, how, btn) {
  const data = docDraw(f), name = `${data.quotation_no || 'document'}.pdf`;
  const tab = how === 'open' && window.open('', '_blank'); // เปิดก่อนสร้างไฟล์ ไม่งั้นเบราว์เซอร์บล็อก
  if (btn) btn.disabled = true;
  try {
    await document.fonts.ready;
    const pdf = html2pdf().set({ margin: 0, filename: name, image: { type: 'jpeg', quality: .98 }, html2canvas: { scale: 2, useCORS: true }, jsPDF: { unit: 'mm', format: 'a4' } }).from(f.querySelector('.paper'));
    if (how === 'open') tab.location = await pdf.output('bloburl');
    else if (how === 'save') await pdf.save();
    else {
      const body = new FormData();
      body.append('quotation_pdf', await pdf.output('blob'), name);
      body.append('quotation_data', JSON.stringify(data));
      await apiFetch('/api/quotation/create', { method: 'POST', body });
      toast('เก็บใน Google Drive แล้ว', 'success');
    }
  } catch (e) { if (tab) tab.close(); failed(e, 'สร้าง PDF ไม่สำเร็จ ลองใหม่อีกครั้ง'); }
  if (btn) btn.disabled = false;
}

async function scanReceiptWithAI(input) {
  const f = $('docReplacement'), body = new FormData(), label = input.parentElement;
  if (!input.files[0]) return;
  body.append('file', input.files[0]);
  label.firstChild.textContent = 'กำลังอ่านใบเสร็จ';
  try {
    const d = await apiFetch('/api/receipt-replacement/scan', { method: 'POST', body, _timeout: 120000 });
    if (!d.ok) throw new Error(d.error);
    const v = { seller_name: d.sender, seller_addr: d.sender_address, seller_tax: d.vendor_tax_id, seller_phone: d.phone, orig_no: d.ref_number, orig_date: expIso(d.date) };
    Object.keys(v).forEach(k => { if (!dash(v[k])) delete v[k]; });
    docMoney(f, { ...v, name: dash(d.memo), gross: d.gross_amount, vat: d.vat_amount, wht: d.wht_amount });
    toast('อ่านใบเสร็จแล้ว ตรวจข้อมูลก่อนดาวน์โหลด', 'success');
  } catch (e) { failed(e, 'อ่านใบเสร็จไม่สำเร็จ ลองใช้รูปที่ชัดขึ้น'); }
  label.firstChild.textContent = 'อ่านจากใบเสร็จ';
  input.value = '';
}

function docMoney(f, v) {
  formFill(f, { ...v, vat_rate: Number(v.vat) ? 'x' : '0', vat: v.vat || '', wht: Number(v.wht) ? v.wht : '' });
  itemsFill(f, [{ name: v.name, qty: 1, price: Number(v.gross) || 0 }]);
  docDraw(f);
}

function openReplacementFromExpense(e) {
  const f = $('docReplacement');
  showView('receipt-replacement');
  docReset(f);
  docMoney(f, { orig_no: dash(e.ref_number), orig_date: expIso(e.date), name: dash(e.details) || dash(e.merchant), gross: e.gross_amount || e.net_amount, vat: e.vat_amount, wht: e.wht_amount });
}

/* ─── ลูกค้าและงานขาย ─── */
let _crmCustomers = [], _crmDeals = [], _crmStage = '';
const DEAL_STAGES = { lead: 'ผู้สนใจ', qualified: 'มีโอกาสซื้อ', proposal: 'เสนอราคาแล้ว', negotiation: 'กำลังต่อรอง', won: 'ขายได้', lost: 'ขายไม่ได้' };
const crmInitial = c => escHtml(nameInitial(c.name));

function crmShowTab(tab) {
  document.querySelectorAll('#crmTabs button').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  $('crm-customers-panel').classList.toggle('hidden', tab !== 'customers');
  $('crm-deals-panel').classList.toggle('hidden', tab !== 'deals');
  $('crmAddCustomer').classList.toggle('hidden', tab !== 'customers');
  $('crmAddDeal').classList.toggle('hidden', tab !== 'deals');
}

async function loadCrmCustomers() {
  const q = $('crm-search').value.trim();
  try { _crmCustomers = (await apiFetch('/api/crm/customers' + (q ? '?q=' + encodeURIComponent(q) : ''))).customers || []; } catch (e) { failed(e); return; }
  $('crm-customers-list').innerHTML = _crmCustomers.map(c => `
    <button type="button" class="ui-row" onclick="openCrmCustomerDetail(${c.id})">
      <span class="ui-avatar">${crmInitial(c)}</span>
      <span class="grow"><b>${escHtml(c.name)}</b><small>${[c.company, c.phone].filter(Boolean).map(escHtml).join(' · ')}</small></span>
    </button>`).join('') || `<p class="ui-empty">${q ? 'ไม่พบลูกค้า' : 'ยังไม่มีลูกค้า'}</p>`;
}

async function openCrmCustomerDetail(id) {
  let d;
  try { d = await apiFetch('/api/crm/customers/' + id); } catch (e) { failed(e); return; }
  const c = d.customer, row = (k, v) => v ? `<div class="ui-kv"><span>${k}</span><b>${v}</b></div>` : '';
  const modal = openInfoModal(c.name, `
    ${row('บริษัท', escHtml(c.company))}
    ${row('โทรศัพท์', c.phone && `<a class="ui-link" href="tel:${escHtml(c.phone)}">${escHtml(c.phone)}</a>`)}
    ${row('อีเมล', c.email && `<a class="ui-link" href="mailto:${escHtml(c.email)}">${escHtml(c.email)}</a>`)}
    ${row('เลขผู้เสียภาษี', escHtml(c.tax_id))}${row('ที่อยู่', escHtml(c.address))}${row('หมายเหตุ', escHtml(c.notes))}
    <h3 style="margin-top:16px">งานขาย</h3>
    ${(d.deals || []).map(x => `<div class="ui-row"><span class="grow"><b>${escHtml(x.title)}</b><small>${DEAL_STAGES[x.stage] || ''}</small></span><b>${_fmt(x.value)}</b></div>`).join('') || '<p class="ui-muted">ยังไม่มีงานขาย</p>'}
    ${(d.activities || []).length ? '<h3 style="margin-top:16px">กิจกรรมล่าสุด</h3>' + d.activities.slice(0, 5).map(a => `<div class="ui-row"><span class="grow">${escHtml(a.content)}<small>${serverDate(a.created_at).toLocaleDateString('th-TH', { dateStyle: 'medium' })}</small></span></div>`).join('') : ''}`);
  modal.firstElementChild.insertAdjacentHTML('beforeend', `<footer><button type="button" class="ui-btn danger" onclick="deleteCrmCustomer(${c.id}, this)">ลบ</button><button type="button" class="ui-btn main" onclick="this.closest('.ui-modal').remove(); openCrmCustomerModal(${c.id})">แก้ไข</button></footer>`);
}

function openCrmCustomerModal(id = null) {
  const f = $('crmCustForm');
  f.reset();
  f.dataset.id = id || '';
  formFill(f, _crmCustomers.find(c => c.id === id) || {});
  $('crmCustTitle').textContent = id ? 'แก้ไขลูกค้า' : 'เพิ่มลูกค้า';
  $('crmCustModal').classList.remove('hidden');
  f.elements.name.focus();
}

async function saveCrmCustomer(ev) {
  ev.preventDefault();
  const id = ev.target.dataset.id;
  try {
    await sendJson('/api/crm/customers' + (id ? '/' + id : ''), id ? 'PUT' : 'POST', formRead(ev.target));
    $('crmCustModal').classList.add('hidden');
    toast('บันทึกแล้ว', 'success');
    loadCrmCustomers();
  } catch (e) { failed(e); }
}

async function deleteCrmCustomer(id, btn) {
  if (!await askFirst('ลบลูกค้ารายนี้ถาวรใช่ไหม')) return;
  try { await sendJson('/api/crm/customers/' + id, 'DELETE'); btn.closest('.ui-modal').remove(); loadCrmCustomers(); }
  catch (e) { failed(e); }
}

async function loadCrmDeals(stage = _crmStage) {
  _crmStage = stage;
  try { _crmDeals = (await apiFetch('/api/crm/deals')).deals || []; } catch (e) { failed(e); return; }
  $('crmStages').innerHTML = Object.entries({ '': 'ทั้งหมด', ...DEAL_STAGES }).map(([k, v]) => {
    const n = k ? _crmDeals.filter(d => d.stage === k).length : _crmDeals.length;
    return `<button type="button" class="${k === stage ? 'active' : ''}" onclick="loadCrmDeals('${k}')">${v}${n ? ` (${n})` : ''}</button>`;
  }).join('');
  $('crm-deals-list').innerHTML = _crmDeals.filter(d => !stage || d.stage === stage).map(d => `
    <button type="button" class="ui-row" onclick="openCrmDealModal(${d.id})">
      <span class="grow"><b>${escHtml(d.title)}</b><small>${[d.customer_name, d.customer_company, d.next_followup_date && 'นัดติดตาม ' + expDay(d.next_followup_date), d.expected_close && 'คาดว่าปิด ' + expDay(d.expected_close)].filter(Boolean).map(escHtml).join(' · ')}</small></span>
      <span class="side"><b>${_fmt(d.value)}</b><small>${DEAL_STAGES[d.stage] || escHtml(d.stage)} · โอกาส ${Number(d.probability) || 0}%</small></span>
    </button>`).join('') || `<p class="ui-empty">${stage ? 'ไม่มีงานขายในขั้นนี้' : 'ยังไม่มีงานขาย'}</p>`;
}

function openCrmDealModal(id = null) {
  const f = $('crmDealForm'), deal = _crmDeals.find(d => d.id === id);
  f.reset();
  f.dataset.id = id || '';
  const people = _crmCustomers.map(c => [c.id, c.name]);
  if (deal && deal.customer_id && !people.some(([k]) => k === deal.customer_id)) people.push([deal.customer_id, deal.customer_name]);
  f.elements.customer_id.innerHTML = '<option value="">ไม่ระบุ</option>' + people.map(([k, v]) => `<option value="${k}">${escHtml(v)}</option>`).join('');
  formFill(f, deal || {});
  $('crmDealTitle').textContent = id ? 'แก้ไขงานขาย' : 'เพิ่มงานขาย';
  $('crmDealDelete').classList.toggle('hidden', !id);
  $('crmDealModal').classList.remove('hidden');
  f.elements.title.focus();
}

async function saveCrmDeal(ev) {
  ev.preventDefault();
  const id = ev.target.dataset.id, d = formRead(ev.target);
  try {
    await sendJson('/api/crm/deals' + (id ? '/' + id : ''), id ? 'PUT' : 'POST', { ...d, customer_id: d.customer_id || null, value: Number(d.value) || 0, probability: Number(d.probability) || 0 });
    $('crmDealModal').classList.add('hidden');
    toast('บันทึกแล้ว', 'success');
    loadCrmDeals();
  } catch (e) { failed(e); }
}

async function deleteCrmDeal() {
  if (!await askFirst('ลบงานขายนี้ถาวรใช่ไหม')) return;
  try { await sendJson('/api/crm/deals/' + $('crmDealForm').dataset.id, 'DELETE'); $('crmDealModal').classList.add('hidden'); loadCrmDeals(); }
  catch (e) { failed(e); }
}

/* ─── หนังสือรับรองหัก ณ ที่จ่าย ─── */
const WHT_TYPES = { 1: 'ค่าขนส่ง', 2: 'ค่าโฆษณา', 3: 'ค่าบริการ', 5: 'ค่าเช่า', 10: 'วิชาชีพอิสระ', 15: 'เงินปันผล' };

async function loadWhtSummary() {
  const sel = $('wht-ym');
  if (!sel.options.length) {
    const now = new Date();
    for (let i = 0; i < 12; i++) {
      const d = new Date(now.getFullYear(), now.getMonth() - i, 1);
      sel.add(new Option(d.toLocaleDateString('th-TH', { month: 'long', year: 'numeric' }), localDateStr(d).slice(0, 7)));
    }
  }
  let d;
  try { d = await apiFetch('/api/wht/summary?ym=' + sel.value); } catch (e) { failed(e); return; }
  const items = d.items || [];
  $('whtPdfBtn').classList.toggle('hidden', !items.length); // เดือนที่ไม่มีรายการไม่มีอะไรให้ดาวน์โหลด
  $('whtBody').innerHTML = items.length ? `
    <div class="ui-nums"><div>รายการ<b>${items.length}</b></div><div>ยอดก่อนหัก<b>${_fmt(d.total_base)}</b></div><div>ภาษีที่หัก<b>${_fmt(d.total_wht)}</b></div></div>
    <div class="ui-scroll" style="margin-top:16px"><table class="ui-table">
      <tr><th>ผู้ถูกหัก</th><th>ประเภท</th><th class="n">ยอดก่อนหัก</th><th class="n">อัตรา</th><th class="n">ภาษีที่หัก</th></tr>
      ${items.map(it => `<tr><td class="w">${escHtml(it.vendor_name || 'ไม่ระบุชื่อ')}<small>${escHtml(it.vendor_tax_id)}</small></td><td>${escHtml(it.wht_type || WHT_TYPES[Math.round(it.wht_rate)] || 'ค่าบริการ')}</td><td class="n">${_fmt(it.amount)}</td><td class="n">${Number(it.wht_rate) || 0}%</td><td class="n">${_fmt(it.wht_amount)}</td></tr>`).join('')}
    </table></div>` : '<p class="ui-empty">เดือนนี้ไม่มีรายการหัก ณ ที่จ่าย<br>รายการจะขึ้นเองเมื่อมีใบเบิกที่ระบุภาษีหัก ณ ที่จ่าย</p>';
}

function downloadWhtPdf() {
  const ym = $('wht-ym').value;
  return downloadFile('/api/wht/pdf', `WHT_${ym}.pdf`, { year_month: ym });
}

/* ════════════════════════════════════════════════
   MEETING NOTES
   ════════════════════════════════════════════════ */
// ป้ายวันที่ด้านซ้ายของแต่ละประชุม: วันที่ตัวใหญ่ เดือนตัวเล็ก
function meetingDateTile(d) {
  if (!d) return '<span class="mt-date"><i data-lucide="mic"></i></span>';
  const t = new Date(`${d}T00:00`);
  return `<span class="mt-date"><b>${t.getDate()}</b><small>${t.toLocaleDateString('th-TH', { month: 'short' })}</small></span>`;
}

const _MEETING_VIS_LABELS = { org: 'ทุกคนในองค์กร', admins: 'เฉพาะผู้บริหาร/แอดมิน', private: 'ส่วนตัว' };

async function loadMeetings() {
  const { meetings = [] } = await _json('/api/meetings');
  $('meetings-list').innerHTML = meetings.map(m => {
    const visTag = m.visibility && m.visibility !== 'org'
      ? `<span class="ui-tag ${m.visibility === 'admins' ? 'warn' : ''}" style="margin-left:6px">${escHtml(_MEETING_VIS_LABELS[m.visibility] || m.visibility)}</span>`
      : '';
    return `
    <button type="button" class="ui-row" onclick="openMeetingDetail(${m.id})">
      ${meetingDateTile(m.meeting_date)}
      <span class="grow"><b>${escHtml(m.title)}${visTag}</b>${m.participants ? `<small><i data-lucide="users"></i>${escHtml(m.participants)}</small>` : ''}${m.summary ? `<small class="two-lines">${escHtml(m.summary)}</small>` : ''}</span>
      ${m.action_items?.length ? `<span class="mt-todo"><i data-lucide="list-checks"></i>งานต่อ ${m.action_items.length} เรื่อง</span>` : ''}
    </button>`;
  }).join('') || '<p class="ui-empty">ยังไม่มีบันทึกประชุม เพิ่มไฟล์เสียงแล้ว AI จะถอดคำพูดและสรุปให้</p>';
  initIcons();
}

async function openMeetingDetail(mid) {
  const { meeting: m } = await _json(`/api/meetings/${mid}`);
  const part = (title, body) => body ? `<div><h3>${title}</h3>${body}</div>` : '';
  const canWiki = !!(state.isSuperAdmin || state.isOrgOwner || state.canEditKB);
  const canEdit = !!m.can_edit;
  const visLabel = _MEETING_VIS_LABELS[m.visibility || 'org'] || 'ทุกคนในองค์กร';
  const opts = { wide: true };
  if (m.wiki_page_id && (state.isSuperAdmin || state.isOrgOwner || state.canViewKB)) {
    opts.ok = 'เปิดวิกิ';
  } else if (!m.wiki_page_id && canWiki) {
    opts.ok = 'บันทึกลงวิกิ';
  } else {
    opts.ok = 'ปิด';
  }
  if (canEdit) {
    opts.removeText = 'ลบบันทึก';
    opts.remove = async () => {
      if (!await askFirst(`ลบบันทึกประชุม "${m.title}"?`)) return false;
      await apiSend(`/api/meetings/${mid}`, 'DELETE');
      loadMeetings();
    };
  }
  const canKanban = typeof _isModuleDisabled === 'function' ? !_isModuleDisabled('kanban') : true;
  const actionItems = m.action_items || [];
  const unpushedCount = actionItems.filter(a => !a.kanban_card_id).length;
  const actionItemsHtml = actionItems.length ? `
    ${canKanban && unpushedCount > 0 ? `<div style="margin-bottom:8px;display:flex;justify-content:flex-end"><button type="button" class="ui-btn main" onclick="openMeetingPushKanbanModal(${m.id})"><i data-lucide="kanban"></i>ส่งงานที่เหลือเข้า Kanban (${unpushedCount})</button></div>` : ''}
    ${actionItems.map((a, idx) => `
      <div class="ui-row wrap">
        <span class="grow">
          <b>${escHtml(a.task)}</b>
          <small>${escHtml([a.assignee, a.due && `กำหนด ${a.due}`].filter(Boolean).join(' · '))}</small>
        </span>
        ${canKanban ? (a.kanban_card_id
          ? `<span class="ui-tag ok" style="white-space:nowrap">ส่งเข้า Kanban แล้ว ✓</span>`
          : `<button type="button" class="ui-btn" onclick="sendMeetingActionToKanban(this, ${m.id}, ${idx})"><i data-lucide="kanban"></i>ส่งเข้า Kanban</button>`
        ) : ''}
      </div>`).join('')}` : '';
  const form = openFormModal(m.title, `
    <small>${escHtml([m.meeting_date && shortDate(m.meeting_date), m.participants, `การมองเห็น: ${visLabel}`].filter(Boolean).join(' · '))}</small>
    ${part('สรุป', m.summary && `<div class="doc-text">${escHtml(m.summary)}</div>`)}
    ${part('งานที่ต้องทำต่อ', actionItemsHtml)}
    ${m.transcript ? `<details><summary><b>คำพูดทั้งหมด</b></summary><div class="doc-text">${escHtml(m.transcript)}</div></details>` : ''}`,
  async () => {
    if (m.wiki_page_id && (state.isSuperAdmin || state.isOrgOwner || state.canViewKB)) {
      showView('wiki');
    } else if (!m.wiki_page_id && canWiki) {
      await apiSend(`/api/meetings/${mid}/save-to-wiki`, 'POST', {});
      toast('บันทึกลงวิกิแล้ว', 'success');
    }
  }, opts);
  return form;
}

async function sendMeetingActionToKanban(btn, mid, idx, boardId = null) {
  btn.disabled = true;
  const prev = btn.innerHTML;
  btn.textContent = 'กำลังส่ง...';
  try {
    const payload = { indices: [Number(idx)] };
    if (boardId) payload.board_id = Number(boardId);
    const res = await apiSend(`/api/meetings/${mid}/push-to-kanban`, 'POST', payload);
    btn.outerHTML = '<span class="ui-tag ok" style="white-space:nowrap">ส่งเข้า Kanban แล้ว ✓</span>';
    toast(res.created_count ? 'เพิ่มงานเข้ากระดาน Kanban แล้ว' : 'รายการนี้ถูกส่งเข้า Kanban แล้ว', 'success');
    if (typeof loadHomeMyKanbanTasks === 'function') loadHomeMyKanbanTasks();
  } catch (e) {
    toast(e.message || 'ส่งเข้า Kanban ไม่สำเร็จ', 'error');
    btn.innerHTML = prev;
    btn.disabled = false;
  }
}

async function openMeetingPushKanbanModal(mid) {
  try {
    const bData = await apiFetch('/api/kanban/boards');
    const boards = (bData && bData.boards) || [];
    if (!boards.length) { toast('ยังไม่มีโปรเจกต์ Kanban ที่เข้าถึงได้', 'warning'); return; }
    const opts = boards.map(b => `<option value="${b.id}">${escHtml(b.title)}${b.visibility === 'members' ? ' (ส่วนตัว)' : ''}</option>`).join('');
    openFormModal('ส่งงานจากประชุมเข้า Kanban', `
      <label>เลือกโปรเจกต์ปลายทาง
        <select class="ui-input" name="board_id">${opts}</select>
      </label>
      <small>ระบบจะส่งเฉพาะรายการที่ยังไม่เคยส่งเข้า Kanban และแจ้งเตือนผู้รับผิดชอบอัตโนมัติ (ไม่สร้างการ์ดซ้ำ)</small>
    `, async (formEl) => {
      const v = Object.fromEntries(new FormData(formEl));
      const res = await apiSend(`/api/meetings/${mid}/push-to-kanban`, 'POST', { board_id: Number(v.board_id) });
      toast(`ส่งเข้า Kanban สำเร็จ ${res.created_count || 0} งาน` + (res.skipped ? ` (ข้าม ${res.skipped} รายการที่ส่งแล้ว)` : ''), 'success');
      if (typeof loadHomeMyKanbanTasks === 'function') loadHomeMyKanbanTasks();
      openMeetingDetail(mid);
    }, { ok: 'ส่งเข้า Kanban' });
  } catch (e) {
    toast(e.message || 'โหลดรายการโปรเจกต์ไม่สำเร็จ', 'error');
  }
}

function openManualMeetingModal() {
  const isAdm = !!(state.isSuperAdmin || state.isOrgOwner || state.isOrgAdmin);
  openFormModal('จดบันทึกการประชุม', `
    <label>หัวข้อการประชุม<input class="ui-input" name="title" required maxlength="160" placeholder="เช่น ประชุมแผนงานประจำสัปดาห์"></label>
    <div class="ui-form half">
      <label>วันที่ประชุม<input class="ui-input" type="date" name="meeting_date" value="${localDateStr()}"></label>
      <label>ผู้เข้าร่วม<input class="ui-input" name="participants" maxlength="300" placeholder="เช่น ทีมขาย, HR"></label>
    </div>
    <label>ใครเห็นบันทึกนี้ได้บ้าง
      <select class="ui-input" name="visibility">
        <option value="org">ทุกคนในองค์กร</option>
        ${isAdm ? '<option value="admins">เฉพาะผู้ดูแล / ผู้บริหาร</option>' : ''}
        <option value="private">เฉพาะฉัน (ส่วนตัว)</option>
      </select>
    </label>
    <label>สรุปประเด็นสำคัญ<textarea class="ui-input" name="summary" rows="5" required placeholder="พิมพ์ประเด็นสำคัญ มติที่ประชุม หรือรายละเอียด..."></textarea></label>
    <label>งานที่ต้องทำต่อ / Action Items (บรรทัดละ 1 รายการ — ไม่บังคับ)<textarea class="ui-input" name="action_items" rows="3" placeholder="เช่น&#10;สรุปงบประมาณส่งฝ่ายบัญชี&#10;นัดลูกค้าเดโมระบบวันศุกร์"></textarea></label>`,
  async f => {
    const v = Object.fromEntries(new FormData(f));
    await apiSend('/api/meetings/manual', 'POST', {
      title: (v.title || '').trim(),
      meeting_date: v.meeting_date || localDateStr(),
      participants: (v.participants || '').trim(),
      visibility: v.visibility || 'org',
      summary: (v.summary || '').trim(),
      action_items: v.action_items || '',
    });
    toast('บันทึกการประชุมแล้ว', 'success');
    loadMeetings();
  }, { ok: 'บันทึก', wide: true });
}

function openMeetingUploadModal() {
  const isAdm = !!(state.isSuperAdmin || state.isOrgOwner || state.isOrgAdmin);
  openFormModal('เพิ่มไฟล์เสียงประชุม', `
    <label>หัวข้อ<input class="ui-input" name="title" required></label>
    <label>ไฟล์เสียง<input class="ui-input file" type="file" name="audio" required accept=".mp3,.mp4,.wav,.ogg,.m4a,.webm,.aac"></label>
    <div class="ui-form half">
      <label>วันที่ประชุม<input class="ui-input" type="date" name="meeting_date" value="${localDateStr()}"></label>
      <label>ผู้เข้าร่วม<input class="ui-input" name="participants"></label>
    </div>
    <label>ใครเห็นบันทึกนี้ได้บ้าง
      <select class="ui-input" name="visibility">
        <option value="org">ทุกคนในองค์กร</option>
        ${isAdm ? '<option value="admins">เฉพาะผู้ดูแล / ผู้บริหาร</option>' : ''}
        <option value="private">เฉพาะฉัน (ส่วนตัว)</option>
      </select>
    </label>
    <p class="ui-muted">AI ใช้เวลาถอดคำพูดและสรุปประมาณ 1 ถึง 2 นาที</p>`, async f => {
    const btn = f.querySelector('footer .main');
    btn.textContent = 'AI กำลังฟังและสรุป';
    try {
      const d = await apiFetch('/api/meetings/upload', { method: 'POST', body: new FormData(f), _timeout: 300000 });
      if (!d.ok) throw new Error(d.error || 'สรุปการประชุมไม่สำเร็จ');
      toast('สรุปการประชุมเสร็จแล้ว', 'success');
      loadMeetings();
    } finally {
      btn.textContent = 'ให้ AI สรุป';
    }
  }, { ok: 'ให้ AI สรุป' });
}

