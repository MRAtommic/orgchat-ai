/* ============================================================
   OrgChat AI — หนังสือรับรองเงินเดือน (Salary Certificate)
   มาตรฐานเอกสาร A4 ที่ธนาคารไทยและสถานทูตยอมรับจริง
   ใช้โครงสร้าง clean-ui และ .paper / .doc-form เดียวกับใบเสนอราคา
   ============================================================ */

let _scOrgProfile = null;
let _scOrgName = '';
let _scMembers = [];
let _scHistory = [];
let _scRequests = [];
let _scMyCerts = [];
let _scMyRequests = [];
let _scLoaded = false;

const _SC_PURPOSE_TH = {
  bank_loan: 'ขอสินเชื่อ / บัตรเครดิต',
  visa: 'ขอวีซ่าเดินทางต่างประเทศ',
  general: 'ทำธุรกรรมทั่วไป',
  custom: 'ระบุเอง',
};

function _scEsc(s) {
  if (typeof escHtml === 'function') return escHtml(s);
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function _scEl(id) { return document.getElementById(id); }

function _scNum(v) {
  const n = Number(v);
  return Number.isFinite(n) && n > 0 ? n : 0;
}

function _scFmt(v) {
  return _scNum(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function _scTodayIso() {
  if (typeof localDateStr === 'function') return localDateStr();
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function _scSafeUrl(u) {
  const s = String(u || '').trim();
  if (!s) return '';
  const low = s.toLowerCase();
  if (low.startsWith('//') || low.startsWith('data:image/svg')) return '';
  if ((s.startsWith('/') && !s.startsWith('//')) || /^https?:\/\//i.test(s) || /^data:image\/(png|jpe?g|webp|gif);/i.test(s)) {
    return _scEsc(s);
  }
  return '';
}

function _englishNumberWords(num) {
  const n = Math.floor(Math.abs(Number(num) || 0));
  if (n === 0) return 'Zero';
  const ones = ['', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine',
    'Ten', 'Eleven', 'Twelve', 'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen', 'Eighteen', 'Nineteen'];
  const tens = ['', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety'];
  const scale = ['', 'Thousand', 'Million', 'Billion'];

  const chunk = x => {
    let out = '';
    if (x >= 100) { out += ones[Math.floor(x / 100)] + ' Hundred'; x %= 100; if (x) out += ' '; }
    if (x >= 20) { out += tens[Math.floor(x / 10)]; x %= 10; if (x) out += '-' + ones[x]; }
    else if (x > 0) { out += ones[x]; }
    return out;
  };

  let res = [], rem = n, i = 0;
  while (rem > 0) {
    const part = rem % 1000;
    if (part) res.unshift(chunk(part) + (scale[i] ? ' ' + scale[i] : ''));
    rem = Math.floor(rem / 1000);
    i++;
  }
  return res.join(' ');
}

function _englishBahtText(amount) {
  const [bahtStr, satangStr] = Math.abs(Number(amount) || 0).toFixed(2).split('.');
  const baht = parseInt(bahtStr, 10) || 0;
  const satang = parseInt(satangStr, 10) || 0;
  if (!baht && !satang) return 'Zero Baht Only';
  const bPart = baht ? `${_englishNumberWords(baht)} Baht` : '';
  const sPart = satang ? `${_englishNumberWords(satang)} Satang` : '';
  return [bPart, sPart].filter(Boolean).join(' and ') + ' Only';
}

function _scThaiWords(amount) {
  if (typeof thaiBahtText === 'function') return thaiBahtText(amount);
  return `${_scFmt(amount)} บาท`;
}

function _scFormatDate(iso, lang) {
  if (!iso) return '-';
  const d = new Date(iso + (iso.length === 10 ? 'T00:00:00' : ''));
  if (Number.isNaN(d.getTime())) return iso;
  if (lang === 'en') {
    return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
  }
  return d.toLocaleDateString('th-TH', { day: 'numeric', month: 'long', year: 'numeric' });
}

function _scCalcTenure(startIso, refIso, lang) {
  if (!startIso) return '';
  const s = new Date(startIso + 'T00:00:00');
  const r = refIso ? new Date(refIso + 'T00:00:00') : new Date();
  if (Number.isNaN(s.getTime()) || Number.isNaN(r.getTime()) || s > r) return '';
  let months = (r.getFullYear() - s.getFullYear()) * 12 + (r.getMonth() - s.getMonth());
  if (r.getDate() < s.getDate()) months--;
  if (months < 0) months = 0;
  const years = Math.floor(months / 12);
  const rem = months % 12;
  if (lang === 'en') {
    const y = years ? `${years} ${years === 1 ? 'year' : 'years'}` : '';
    const m = rem ? `${rem} ${rem === 1 ? 'month' : 'months'}` : '';
    return [y, m].filter(Boolean).join(' ') || 'less than 1 month';
  }
  const y = years ? `${years} ปี` : '';
  const m = rem ? `${rem} เดือน` : '';
  return [y, m].filter(Boolean).join(' ') || 'น้อยกว่า 1 เดือน';
}

function _scReadForm() {
  const f = _scEl('salaryCertForm');
  if (!f) return {};
  const fd = new FormData(f);
  const d = {};
  for (const [k, v] of fd.entries()) d[k] = String(v ?? '').trim();
  return d;
}

function _scScalePaper() {
  const f = _scEl('salaryCertForm');
  if (!f) return;
  const box = f.querySelector('.paper-box');
  const fit = f.querySelector('.paper-fit');
  const paper = f.querySelector('.paper');
  if (!box || !fit || !paper) return;
  const avail = box.clientWidth;
  if (!avail) return;
  const ratio = Math.min(1, avail / 794);
  paper.style.transformOrigin = 'top left';
  paper.style.transform = `scale(${ratio})`;
  fit.style.height = `${Math.ceil(paper.offsetHeight * ratio)}px`;
  fit.style.width = `${Math.ceil(794 * ratio)}px`;
}

function switchScTab(tab) {
  const formPanel = _scEl('scFormPanel');
  const reqPanel = _scEl('scRequestsPanel');
  const histPanel = _scEl('scHistoryPanel');
  const tabForm = _scEl('scTabForm');
  const tabReq = _scEl('scTabRequests');
  const tabHist = _scEl('scTabHistory');
  const isReq = tab === 'requests';
  const isHist = tab === 'history';
  const isForm = !isReq && !isHist;
  if (formPanel) formPanel.classList.toggle('hidden', !isForm);
  if (reqPanel) reqPanel.classList.toggle('hidden', !isReq);
  if (histPanel) histPanel.classList.toggle('hidden', !isHist);
  if (tabForm) tabForm.classList.toggle('active', isForm);
  if (tabReq) tabReq.classList.toggle('active', isReq);
  if (tabHist) tabHist.classList.toggle('active', isHist);
  if (isReq) {
    loadSalaryCertRequests();
  } else if (isHist) {
    loadSalaryCertHistory();
  } else {
    setTimeout(_scScalePaper, 30);
  }
}

function scSetLang(lang) {
  const f = _scEl('salaryCertForm');
  if (!f) return;
  f.elements.lang.value = lang === 'en' ? 'en' : 'th';
  f.querySelectorAll('[data-sc-lang]').forEach(b => b.classList.toggle('active', b.dataset.scLang === f.elements.lang.value));
  // Auto-switch default addressee if still using preset default
  const addr = f.elements.addressee;
  if (lang === 'en' && (!addr.value || addr.value === 'ผู้เกี่ยวข้อง')) addr.value = 'To Whom It May Concern';
  if (lang === 'th' && (!addr.value || addr.value === 'To Whom It May Concern')) addr.value = 'ผู้เกี่ยวข้อง';
  salaryCertDraw();
}

function scSetSignMode(mode) {
  const f = _scEl('salaryCertForm');
  if (!f) return;
  f.elements.sign_mode.value = mode === 'digital' ? 'digital' : 'wet';
  f.querySelectorAll('[data-sc-sign]').forEach(b => b.classList.toggle('active', b.dataset.scSign === f.elements.sign_mode.value));
  salaryCertDraw();
}

function scPickMember(sel) {
  const f = _scEl('salaryCertForm');
  if (!f) return;
  const username = sel.value;
  const m = _scMembers.find(x => x.username === username);
  if (!m) {
    f.elements.employee_username.value = '';
    return;
  }
  f.elements.employee_username.value = m.username;
  if (m.display_name) f.elements.employee_name.value = m.display_name;
  if (m.position) f.elements.position.value = m.position;
  if (m.department) f.elements.department.value = m.department;
  salaryCertDraw();
}

function scFillCompanyFields() {
  const f = _scEl('salaryCertForm');
  if (!f) return;
  const p = _scOrgProfile || {};
  const el = f.elements;
  if (!el.company_name.value) el.company_name.value = p.business_name_th || _scOrgName || '';
  if (!el.company_name_en.value) el.company_name_en.value = p.business_name_en || p.business_name_th || _scOrgName || '';
  if (!el.company_addr.value) el.company_addr.value = [p.address_line1, p.address_line2, p.district, p.province, p.zipcode].filter(Boolean).join(' ');
  if (!el.company_tax.value) el.company_tax.value = p.tax_id || '';
  if (!el.company_phone.value) el.company_phone.value = p.phone || '';
  if (!el.company_email.value) el.company_email.value = p.email || '';
  if (!el.hr_phone.value) el.hr_phone.value = p.phone || '';
}

function _scIsHrUser() {
  return !!(window.state && (state.isSuperAdmin || state.isOrgOwner || state.isOrgAdmin || state.isAdmin || state.canIssueSalaryCert));
}

async function initSalaryCertView() {
  const isHr = _scIsHrUser();
  const hrHead = _scEl('scHrHeadActions');
  const hrTabs = _scEl('scHrTabs');
  const hrForm = _scEl('salaryCertForm');
  const hrReqPanel = _scEl('scRequestsPanel');
  const hrHistPanel = _scEl('scHistoryPanel');
  const empPanel = _scEl('scEmployeePanel');

  if (hrHead) hrHead.classList.toggle('hidden', !isHr);
  if (hrTabs) hrTabs.classList.toggle('hidden', !isHr);
  if (hrForm) hrForm.classList.toggle('hidden', !isHr);
  if (empPanel) empPanel.classList.toggle('hidden', isHr);
  if (!isHr) {
    if (hrReqPanel) hrReqPanel.classList.add('hidden');
    if (hrHistPanel) hrHistPanel.classList.add('hidden');
    await loadMySalaryCertPortal();
    return;
  }

  const f = _scEl('salaryCertForm');
  if (!f) return;
  switchScTab('form');
  try {
    const res = await apiFetch('/api/hr/salary-certificates/next-no');
    if (!res || !res.ok) {
      // Fallback gracefully to employee portal if backend says no HR permission
      if (hrHead) hrHead.classList.add('hidden');
      if (hrTabs) hrTabs.classList.add('hidden');
      if (hrForm) hrForm.classList.add('hidden');
      if (empPanel) empPanel.classList.remove('hidden');
      await loadMySalaryCertPortal();
      return;
    }
    _scOrgProfile = res.org_profile || {};
    _scOrgName = res.org_name || '';
    _scMembers = Array.isArray(res.members) ? res.members : [];

    // Populate employee dropdown
    const sel = _scEl('scMemberSelect');
    if (sel) {
      const current = sel.value;
      sel.innerHTML = `<option value="">-- เลือกจากรายชื่อพนักงาน --</option>` +
        _scMembers.map(m => `<option value="${_scEsc(m.username)}">${_scEsc(m.display_name)}${m.department ? ` (${_scEsc(m.department)})` : ''}</option>`).join('');
      if (current) sel.value = current;
    }

    if (!_scLoaded) {
      _scLoaded = true;
      f.elements.doc_no.value = res.next_doc_no || '';
      f.elements.issue_date.value = _scTodayIso();
      if (!f.elements.addressee.value) f.elements.addressee.value = 'ผู้เกี่ยวข้อง';
    } else if (!f.elements.doc_no.value) {
      f.elements.doc_no.value = res.next_doc_no || '';
    }
    scFillCompanyFields();
    salaryCertDraw();
    // Refresh pending employee requests badge silently
    apiFetch('/api/hr/salary-certificates/requests?status=pending').then(r => {
      const badge = _scEl('scPendingReqBadge');
      if (badge && r && r.ok) badge.textContent = r.pending_count ? `(${r.pending_count})` : '';
    }).catch(() => {});
  } catch (e) {
    if (typeof toast === 'function') toast(e.message || 'โหลดข้อมูลหนังสือรับรองไม่สำเร็จ', 'error');
  }
}

function salaryCertReset() {
  const f = _scEl('salaryCertForm');
  if (!f) return;
  f.reset();
  f.elements.lang.value = 'th';
  f.elements.sign_mode.value = 'wet';
  f.elements.issue_date.value = _scTodayIso();
  f.elements.addressee.value = 'ผู้เกี่ยวข้อง';
  scSetLang('th');
  scSetSignMode('wet');
  _scLoaded = false;
  initSalaryCertView();
}

function _scPurposeMeta(purpose, lang) {
  const map = {
    bank_loan: {
      th: 'เพื่อนำไปใช้ประกอบการพิจารณาขอสินเชื่อ / สมัครบัตรเครดิต',
      en: 'for banking, credit card, or loan application purposes',
    },
    visa: {
      th: 'เพื่อนำไปใช้ประกอบการยื่นขอวีซ่าเดินทางไปต่างประเทศ',
      en: 'for visa application purposes',
    },
    general: {
      th: 'เพื่อนำไปใช้เป็นหลักฐานในการทำธุรกรรมตามที่พนักงานร้องขอ',
      en: 'for general reference as requested by the employee',
    },
    custom: { th: '', en: '' },
  };
  return (map[purpose] || map.general)[lang];
}

function _scEmpTypeLabel(type, lang) {
  const map = {
    full_time: { th: 'พนักงานประจำ', en: 'full-time permanent employee' },
    contract: { th: 'พนักงานสัญญาจ้าง', en: 'contract employee' },
    probation: { th: 'พนักงานทดลองงาน', en: 'probationary employee' },
  };
  return (map[type] || map.full_time)[lang];
}

function salaryCertDraw() {
  const f = _scEl('salaryCertForm');
  if (!f) return null;
  const d = _scReadForm();
  const lang = d.lang === 'en' ? 'en' : 'th';
  const isVisa = d.purpose === 'visa';
  const visaBox = _scEl('scVisaBox');
  if (visaBox) visaBox.classList.toggle('hidden', !isVisa);

  const customPurp = _scEl('scCustomPurposeBox');
  if (customPurp) customPurp.classList.toggle('hidden', d.purpose !== 'custom');

  const base = _scNum(d.base_salary);
  const posAllow = _scNum(d.allowance_position);
  const othAllow = _scNum(d.allowance_other);
  const total = Math.round((base + posAllow + othAllow) * 100) / 100;

  const totalDisp = _scEl('scTotalDisplay');
  if (totalDisp) totalDisp.textContent = `${_scFmt(total)} ${lang === 'en' ? 'THB' : 'บาท'}`;

  const logo = _scSafeUrl(_scOrgProfile && _scOrgProfile.logo_url);
  const sigImg = _scSafeUrl(_scOrgProfile && _scOrgProfile.signature_url);
  const companyDisplay = lang === 'en' ? (d.company_name_en || d.company_name || _scOrgName || 'Company Name') : (d.company_name || _scOrgName || 'ชื่อบริษัทของคุณ');
  const fullEmp = [d.employee_prefix, d.employee_name || '.............................................'].filter(Boolean).join(' ');
  const tenure = _scCalcTenure(d.start_date, d.issue_date, lang);
  const empType = _scEmpTypeLabel(d.employment_type, lang);
  const purposeText = d.purpose === 'custom' ? (d.purpose_custom || _scPurposeMeta('general', lang)) : _scPurposeMeta(d.purpose, lang);
  const hasAllowances = posAllow > 0 || othAllow > 0;

  // Build formal income block (inline sentence if base salary only; clean Word-tab breakdown if allowances exist)
  let incomeBlockTh = '';
  let incomeBlockEn = '';
  if (hasAllowances) {
    const rowsTh = [
      ['เงินเดือน', _scFmt(base)],
      ...(posAllow > 0 ? [['ค่าตำแหน่ง', _scFmt(posAllow)]] : []),
      ...(othAllow > 0 ? [[d.allowance_other_label || 'รายได้ประจำอื่นๆ', _scFmt(othAllow)]] : []),
    ];
    incomeBlockTh = `
      <p class="sc-p">โดยปัจจุบันได้รับอัตราเงินเดือนและรายได้ประจำต่อเดือน ดังรายละเอียดต่อไปนี้</p>
      <table class="sc-income-list">
        <tbody>
          ${rowsTh.map(([k, v]) => `<tr><td>${_scEsc(k)}</td><td class="amt">${v}</td><td class="unit">บาท</td></tr>`).join('')}
          <tr class="sc-total"><td>รวมรายได้ต่อเดือนทั้งสิ้น</td><td class="amt">${_scFmt(total)}</td><td class="unit">บาท</td></tr>
        </tbody>
      </table>
      <div class="sc-words-row">(${_scEsc(_scThaiWords(total))})</div>`;

    const rowsEn = [
      ['Basic Monthly Salary', _scFmt(base)],
      ...(posAllow > 0 ? [['Position Allowance', _scFmt(posAllow)]] : []),
      ...(othAllow > 0 ? [[d.allowance_other_label || 'Fixed Monthly Allowance', _scFmt(othAllow)]] : []),
    ];
    incomeBlockEn = `
      <p class="sc-p">The employee currently receives a gross monthly remuneration as detailed below:</p>
      <table class="sc-income-list">
        <tbody>
          ${rowsEn.map(([k, v]) => `<tr><td>${_scEsc(k)}</td><td class="amt">${v}</td><td class="unit">THB</td></tr>`).join('')}
          <tr class="sc-total"><td>Total Gross Monthly Income</td><td class="amt">${_scFmt(total)}</td><td class="unit">THB</td></tr>
        </tbody>
      </table>
      <div class="sc-words-row">(${_scEsc(_englishBahtText(total))})</div>`;
  } else {
    incomeBlockTh = `<p class="sc-p">ปัจจุบันได้รับอัตราเงินเดือน เดือนละ <b>${_scFmt(total)} บาท</b> (<b>${_scEsc(_scThaiWords(total))}</b>)</p>`;
    incomeBlockEn = `<p class="sc-p">The employee currently receives a gross monthly salary of <b>THB ${_scFmt(total)}</b> (<b>${_scEsc(_englishBahtText(total))}</b>).</p>`;
  }

  // Visa leave clause
  let visaClause = '';
  if (isVisa && (d.visa_leave_start || d.visa_leave_end || d.visa_return_date)) {
    if (lang === 'en') {
      visaClause = `<p class="sc-p">The Company has approved ${d.employee_prefix ? _scEsc(d.employee_prefix) + ' ' : ''}${_scEsc(d.employee_name || '')}'s leave of absence from <b>${_scEsc(_scFormatDate(d.visa_leave_start, 'en'))}</b> to <b>${_scEsc(_scFormatDate(d.visa_leave_end, 'en'))}</b>${d.visa_return_date ? `, and the employee is scheduled to resume duties on <b>${_scEsc(_scFormatDate(d.visa_return_date, 'en'))}</b>` : ''}.</p>`;
    } else {
      visaClause = `<p class="sc-p">ทั้งนี้ บริษัทฯ ได้อนุมัติการลาเดินทางระหว่างวันที่ <b>${_scEsc(_scFormatDate(d.visa_leave_start, 'th'))}</b> ถึงวันที่ <b>${_scEsc(_scFormatDate(d.visa_leave_end, 'th'))}</b>${d.visa_return_date ? ` และมีกำหนดกลับเข้าปฏิบัติงานตามปกติในวันที่ <b>${_scEsc(_scFormatDate(d.visa_return_date, 'th'))}</b>` : ''}</p>`;
    }
  }

  const signGraphic = (d.sign_mode === 'digital' && sigImg)
    ? `<img src="${sigImg}" class="sc-sig-img" alt="signature">`
    : `<div class="sc-sig-space"></div>`;

  const paperHtml = lang === 'en' ? `
    <div class="sc-letterhead">
      <div class="sc-lh-logo">${logo ? `<img src="${logo}" alt="">` : ''}</div>
      <div class="sc-lh-info">
        <div class="name">${_scEsc(companyDisplay)}</div>
        ${d.company_addr ? `<div class="sub">${_scEsc(d.company_addr)}</div>` : ''}
        <div class="sub">${[d.company_tax && `Tax ID: ${_scEsc(d.company_tax)}`, d.company_phone && `Tel: ${_scEsc(d.company_phone)}`, d.company_email && `Email: ${_scEsc(d.company_email)}`].filter(Boolean).join('  |  ')}</div>
      </div>
    </div>

    <div class="sc-meta-row">
      <div>Ref. No. ${_scEsc(d.doc_no || '-')}</div>
      <div>Date: ${_scEsc(_scFormatDate(d.issue_date, 'en'))}</div>
    </div>

    <div class="sc-heading">
      <div class="sc-title">CERTIFICATE OF EMPLOYMENT AND SALARY</div>
    </div>

    <div class="sc-addressee"><b>${_scEsc(d.addressee || 'To Whom It May Concern')}</b></div>

    <p class="sc-p">This is to certify that <b>${_scEsc(fullEmp)}</b>${d.nationality ? `, ${_scEsc(d.nationality)} national,` : ''}${d.id_card_or_passport ? ` holding ID/Passport No. <b>${_scEsc(d.id_card_or_passport)}</b>,` : ''} is employed by <b>${_scEsc(companyDisplay)}</b> as a <b>${_scEsc(empType)}</b> in the position of <b>${_scEsc(d.position || '-')}</b>${d.department ? `, ${_scEsc(d.department)} Department` : ''}${d.start_date ? `, having commenced employment on <b>${_scEsc(_scFormatDate(d.start_date, 'en'))}</b>${tenure ? ` (length of service: ${tenure})` : ''}` : ''}.</p>

    ${incomeBlockEn}
    ${visaClause}

    <p class="sc-p">We hereby certify that the above information is true and accurate. This certificate is issued upon the employee's request ${_scEsc(purposeText)}, and is valid for 30 days from the date of issue.</p>

    <div class="sc-sign-area">
      <div class="sc-sign-block">
        <div>Sincerely yours,</div>
        ${signGraphic}
        <div class="sc-sig-dotted">..............................................................</div>
        <div>( ${_scEsc(d.signatory_name || 'Authorized Signatory')} )</div>
        <div>${_scEsc(d.signatory_position || 'Human Resources Manager')}</div>
        <div>Authorized Signatory</div>
        <div>${_scEsc(companyDisplay)}</div>
      </div>
    </div>
    ${d.hr_phone ? `<div class="sc-hr-note">For verification, please contact Human Resources Department, Tel. ${_scEsc(d.hr_phone)}</div>` : ''}
  ` : `
    <div class="sc-letterhead">
      <div class="sc-lh-logo">${logo ? `<img src="${logo}" alt="">` : ''}</div>
      <div class="sc-lh-info">
        <div class="name">${_scEsc(companyDisplay)}</div>
        ${d.company_addr ? `<div class="sub">${_scEsc(d.company_addr)}</div>` : ''}
        <div class="sub">${[d.company_tax && `เลขประจำตัวผู้เสียภาษี ${_scEsc(d.company_tax)}`, d.company_phone && `โทร. ${_scEsc(d.company_phone)}`, d.company_email && `อีเมล ${_scEsc(d.company_email)}`].filter(Boolean).join('  ')}</div>
      </div>
    </div>

    <div class="sc-meta-row">
      <div>ที่ ${_scEsc(d.doc_no || '-')}</div>
      <div>วันที่ ${_scEsc(_scFormatDate(d.issue_date, 'th'))}</div>
    </div>

    <div class="sc-heading">
      <div class="sc-title">หนังสือรับรองเงินเดือน</div>
    </div>

    <div class="sc-addressee">เรียน&nbsp;&nbsp;${_scEsc(d.addressee || 'ผู้เกี่ยวข้อง')}</div>

    <p class="sc-p">หนังสือฉบับนี้ขอรับรองว่า <b>${_scEsc(fullEmp)}</b>${d.id_card_or_passport ? ` เลขประจำตัวประชาชน <b>${_scEsc(d.id_card_or_passport)}</b>` : ''} เป็น${_scEsc(empType)}ของ <b>${_scEsc(companyDisplay)}</b> ปฏิบัติงานในตำแหน่ง <b>${_scEsc(d.position || '........................')}</b>${d.department ? ` แผนก${_scEsc(d.department)}` : ''}${d.start_date ? ` โดยเริ่มปฏิบัติงานตั้งแต่วันที่ <b>${_scEsc(_scFormatDate(d.start_date, 'th'))}</b> จนถึงปัจจุบัน${tenure ? ` (อายุงาน ${tenure})` : ''}` : ''}</p>

    ${incomeBlockTh}
    ${visaClause}

    <p class="sc-p">ขอรับรองว่าข้อความข้างต้นเป็นความจริงทุกประการ จึงออกหนังสือฉบับนี้ให้ไว้เป็นหลักฐาน${_scEsc(purposeText)} ทั้งนี้ หนังสือรับรองฉบับนี้มีอายุการใช้งาน 30 วัน นับตั้งแต่วันที่ออกหนังสือ</p>

    <div class="sc-sign-area">
      <div class="sc-sign-block">
        <div>ขอแสดงความนับถือ</div>
        ${signGraphic}
        <div class="sc-sig-dotted">ลงชื่อ .......................................................</div>
        <div>( ${_scEsc(d.signatory_name || '............................................')} )</div>
        <div>ตำแหน่ง ${_scEsc(d.signatory_position || 'ผู้จัดการฝ่ายทรัพยากรบุคคล')}</div>
        <div>ผู้มีอำนาจลงนาม</div>
        <div>${_scEsc(companyDisplay)}</div>
      </div>
    </div>
    ${d.hr_phone ? `<div class="sc-hr-note">สอบถามข้อมูลเพิ่มเติม: ฝ่ายทรัพยากรบุคคล โทร. ${_scEsc(d.hr_phone)}</div>` : ''}
  `;

  const paper = f.querySelector('.paper');
  if (paper) {
    paper.classList.toggle('sc-en', lang === 'en');
    paper.innerHTML = paperHtml;
    if (lang === 'th' && typeof splitWords === 'function') splitWords(paper);
  }
  _scScalePaper();

  return {
    ...d,
    base_salary: base,
    allowance_position: posAllow,
    allowance_other: othAllow,
    total_income: total,
  };
}

async function salaryCertExport(how, btn) {
  const f = _scEl('salaryCertForm');
  if (!f) return;
  const data = salaryCertDraw();
  if (!data || !data.employee_name) {
    if (typeof toast === 'function') toast('กรุณากรอกชื่อพนักงานก่อนออกเอกสาร', 'warning');
    f.elements.employee_name.focus();
    return;
  }

  const paper = f.querySelector('.paper');
  const prevTransform = paper.style.transform;
  const name = `${(data.doc_no || 'salary-certificate').replace(/[^\w\-]/g, '_')}.pdf`;
  const tab = how === 'open' ? window.open('', '_blank') : null;
  if (btn) btn.disabled = true;

  try {
    await document.fonts.ready;
    paper.style.transform = 'none';
    const pdf = html2pdf().set({
      margin: 0,
      filename: name,
      image: { type: 'jpeg', quality: 0.98 },
      html2canvas: { scale: 2, useCORS: true },
      jsPDF: { unit: 'mm', format: 'a4' },
    }).from(paper);

    if (how === 'open') {
      if (!tab) {
        if (typeof toast === 'function') toast('เบราว์เซอร์บล็อกหน้าต่างใหม่ กรุณาอนุญาต Popup หรือกดดาวน์โหลด PDF แทน', 'warning');
      } else {
        tab.location = await pdf.output('bloburl');
      }
    } else if (how === 'save') {
      await pdf.save();
    } else if (how === 'drive') {
      const blob = await pdf.output('blob');
      const body = new FormData();
      body.append('cert_pdf', blob, name);
      body.append('cert_data', JSON.stringify(data));
      const res = await apiFetch('/api/hr/salary-certificates', { method: 'POST', body });
      if (res && res.ok) {
        if (f.elements.request_id) f.elements.request_id.value = '';
        if (res.drive_file_link) {
          if (typeof toast === 'function') toast('บันทึกประวัติและอัปโหลดลง Google Drive แล้ว', 'success');
        } else {
          if (typeof toast === 'function') toast(res.drive_warning || 'บันทึกประวัติเรียบร้อยแล้ว', 'warning');
        }
        // Advance doc_no for next certificate + refresh pending request badge
        const nextRes = await apiFetch('/api/hr/salary-certificates/next-no');
        if (nextRes && nextRes.ok) {
          f.elements.doc_no.value = nextRes.next_doc_no || '';
          salaryCertDraw();
        }
        apiFetch('/api/hr/salary-certificates/requests?status=pending').then(r => {
          const badge = _scEl('scPendingReqBadge');
          if (badge && r && r.ok) badge.textContent = r.pending_count ? `(${r.pending_count})` : '';
        }).catch(() => {});
      } else {
        if (typeof toast === 'function') toast((res && res.error) || 'บันทึกไม่สำเร็จ', 'error');
      }
    }
  } catch (e) {
    if (tab) tab.close();
    if (typeof toast === 'function') toast(e.message || 'สร้างไฟล์ PDF ไม่สำเร็จ', 'error');
  } finally {
    paper.style.transform = prevTransform;
    _scScalePaper();
    if (btn) btn.disabled = false;
  }
}

async function loadSalaryCertHistory() {
  const wrap = _scEl('scHistoryBody');
  if (!wrap) return;
  wrap.innerHTML = '<p class="ui-empty">กำลังโหลดประวัติ...</p>';
  try {
    const res = await apiFetch('/api/hr/salary-certificates');
    if (!res || !res.ok) {
      wrap.innerHTML = `<p class="ui-empty">${_scEsc((res && res.error) || 'โหลดประวัติไม่สำเร็จ')}</p>`;
      return;
    }
    _scHistory = Array.isArray(res.certificates) ? res.certificates : [];
    if (!_scHistory.length) {
      wrap.innerHTML = '<p class="ui-empty">ยังไม่มีประวัติหนังสือรับรองเงินเดือนในองค์กรนี้</p>';
      return;
    }
    wrap.innerHTML = `
      <div class="ui-scroll">
        <table class="ui-table">
          <thead>
            <tr>
              <th>เลขที่</th>
              <th>วันที่ออก</th>
              <th>พนักงาน</th>
              <th>ภาษา</th>
              <th class="n">รายได้รวม (บาท)</th>
              <th>ผู้ดำเนินการ</th>
              <th style="text-align:right">จัดการ</th>
            </tr>
          </thead>
          <tbody>
            ${_scHistory.map(c => `
              <tr>
                <td><b>${_scEsc(c.doc_no)}</b></td>
                <td>${_scEsc(c.issue_date)}</td>
                <td class="w">${_scEsc((c.employee_prefix ? c.employee_prefix + ' ' : '') + c.employee_name)}<small>${_scEsc(c.position)}${c.department ? ' · ' + _scEsc(c.department) : ''}</small></td>
                <td>${c.lang === 'en' ? 'EN' : 'TH'}</td>
                <td class="n">${_scFmt(c.total_income)}</td>
                <td>${_scEsc(c.issued_by_name || c.issued_by || '-')}</td>
                <td style="text-align:right;white-space:nowrap">
                  <button type="button" class="ui-link" onclick="scLoadFromHistory(${c.id})">เปิดดู/แก้ไข</button>
                  ${c.drive_file_link ? `<a class="ui-link" href="${_scEsc(c.drive_file_link)}" target="_blank" rel="noopener" style="margin-left:8px">Drive</a>` : ''}
                  <button type="button" class="ui-link" style="color:var(--error);margin-left:8px" onclick="scDeleteHistory(${c.id})">ลบ</button>
                </td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    `;
  } catch (e) {
    wrap.innerHTML = `<p class="ui-empty">${_scEsc(e.message || 'เกิดข้อผิดพลาดในการโหลดข้อมูล')}</p>`;
  }
}

function scLoadFromHistory(certId) {
  const c = _scHistory.find(x => Number(x.id) === Number(certId));
  const f = _scEl('salaryCertForm');
  if (!c || !f) return;
  const el = f.elements;
  el.doc_no.value = c.doc_no || '';
  el.issue_date.value = c.issue_date || _scTodayIso();
  el.employee_username.value = c.employee_username || '';
  el.employee_prefix.value = c.employee_prefix || '';
  el.employee_name.value = c.employee_name || '';
  el.id_card_or_passport.value = c.id_card_or_passport || '';
  el.nationality.value = c.nationality || '';
  el.position.value = c.position || '';
  el.department.value = c.department || '';
  el.employment_type.value = c.employment_type || 'full_time';
  el.start_date.value = c.start_date || '';
  el.base_salary.value = c.base_salary || '';
  el.allowance_position.value = c.allowance_position || '';
  el.allowance_other.value = c.allowance_other || '';
  el.allowance_other_label.value = c.allowance_other_label || '';
  el.addressee.value = c.addressee || '';
  el.purpose.value = c.purpose || 'bank_loan';
  if (el.purpose_custom) el.purpose_custom.value = c.purpose_custom || '';
  el.visa_leave_start.value = c.visa_leave_start || '';
  el.visa_leave_end.value = c.visa_leave_end || '';
  el.visa_return_date.value = c.visa_return_date || '';
  el.signatory_name.value = c.signatory_name || '';
  el.signatory_position.value = c.signatory_position || '';
  el.hr_phone.value = c.hr_phone || '';
  scSetLang(c.lang || 'th');
  scSetSignMode(c.sign_mode || 'wet');
  switchScTab('form');
  salaryCertDraw();
}

async function scDeleteHistory(certId) {
  const ok = typeof askFirst === 'function'
    ? await askFirst('ยืนยันลบประวัติหนังสือรับรองเงินเดือนฉบับนี้?')
    : false;
  if (!ok) return;
  try {
    const res = await apiFetch(`/api/hr/salary-certificates/${Number(certId)}`, { method: 'DELETE' });
    if (res && res.ok) {
      if (typeof toast === 'function') toast('ลบประวัติแล้ว', 'success');
      loadSalaryCertHistory();
    } else {
      if (typeof toast === 'function') toast((res && res.error) || 'ลบไม่สำเร็จ', 'error');
    }
  } catch (e) {
    if (typeof toast === 'function') toast(e.message || 'เกิดข้อผิดพลาด', 'error');
  }
}

window.addEventListener('resize', () => {
  const v = _scEl('view-salary-cert');
  if (v && !v.classList.contains('hidden')) _scScalePaper();
});

// ─── HR: Employee Salary Certificate Requests Management ──────────────
async function loadSalaryCertRequests() {
  const wrap = _scEl('scRequestsBody');
  if (!wrap) return;
  wrap.innerHTML = '<p class="ui-empty">กำลังโหลดคำขอจากพนักงาน...</p>';
  try {
    const res = await apiFetch('/api/hr/salary-certificates/requests');
    if (!res || !res.ok) {
      wrap.innerHTML = `<p class="ui-empty">${_scEsc((res && res.error) || 'โหลดคำขอไม่สำเร็จ')}</p>`;
      return;
    }
    _scRequests = Array.isArray(res.requests) ? res.requests : [];
    const badge = _scEl('scPendingReqBadge');
    if (badge) badge.textContent = res.pending_count ? `(${res.pending_count})` : '';
    if (!_scRequests.length) {
      wrap.innerHTML = '<p class="ui-empty">ยังไม่มีคำขอหนังสือรับรองเงินเดือนจากพนักงาน</p>';
      return;
    }
    wrap.innerHTML = _scRequests.map(r => {
      const pLabel = r.purpose === 'custom' ? (r.purpose_custom || 'ระบุเอง') : (_SC_PURPOSE_TH[r.purpose] || r.purpose || '-');
      const stCls = r.status === 'issued' ? 'ok' : r.status === 'rejected' ? 'bad' : 'warn';
      const stText = r.status === 'issued' ? 'ออกเอกสารแล้ว' : r.status === 'rejected' ? 'ไม่อนุมัติ' : 'รอดำเนินการ';
      const meta = [
        `${r.lang === 'en' ? 'English' : 'ภาษาไทย'} · ${pLabel}`,
        r.addressee ? `เรียน: ${r.addressee}` : '',
        r.note ? `หมายเหตุ: ${r.note}` : '',
        r.decided_note ? `HR: ${r.decided_note}` : '',
      ].filter(Boolean).join(' · ');
      return `
        <div class="ui-row" style="flex-wrap:wrap;gap:10px">
          <div class="grow">
            <b>${_scEsc(r.display_name || r.username)}</b>
            <small>${_scEsc(meta)}</small>
            <small>${_scEsc((r.created_at || '').slice(0, 16))}</small>
          </div>
          <span class="ui-tag ${stCls}">${stText}</span>
          ${r.status === 'pending' ? `
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              <button type="button" class="ui-btn main" onclick="scFillFromRequest(${Number(r.id)})">นำเข้าฟอร์มออกใบ</button>
              <button type="button" class="ui-btn danger" onclick="scRejectRequest(${Number(r.id)})">ไม่อนุมัติ</button>
            </div>
          ` : ''}
        </div>`;
    }).join('');
  } catch (e) {
    wrap.innerHTML = `<p class="ui-empty">${_scEsc(e.message || 'โหลดคำขอไม่สำเร็จ')}</p>`;
  }
}

function scFillFromRequest(reqId) {
  const r = _scRequests.find(x => Number(x.id) === Number(reqId));
  const f = _scEl('salaryCertForm');
  if (!r || !f) return;
  const sel = _scEl('scMemberSelect');
  if (sel) {
    sel.value = r.username || '';
    scPickMember(sel);
  }
  f.elements.employee_username.value = r.username || '';
  if (!f.elements.employee_name.value) f.elements.employee_name.value = r.display_name || r.username || '';
  if (f.elements.request_id) f.elements.request_id.value = String(r.id);
  f.elements.purpose.value = r.purpose || 'bank_loan';
  if (f.elements.purpose_custom) f.elements.purpose_custom.value = r.purpose_custom || '';
  if (r.addressee) f.elements.addressee.value = r.addressee;
  scSetLang(r.lang || 'th');
  switchScTab('form');
  salaryCertDraw();
  if (typeof toast === 'function') toast(`ดึงคำขอของ ${r.display_name || r.username} เข้าฟอร์มแล้ว — กรอกเงินเดือนแล้วกดดาวน์โหลด/เก็บลง Drive ได้เลย`, 'info');
}

async function scRejectRequest(reqId) {
  const submitReject = async (note) => {
    try {
      const res = await apiFetch(`/api/hr/salary-certificates/requests/${Number(reqId)}/decide`, {
        method: 'POST',
        body: JSON.stringify({ decision: 'rejected', note: note || '' }),
      });
      if (res && res.ok) {
        if (typeof toast === 'function') toast('อัปเดตสถานะคำขอแล้ว', 'success');
        loadSalaryCertRequests();
        return true;
      }
      if (typeof toast === 'function') toast((res && res.error) || 'ดำเนินการไม่สำเร็จ', 'error');
      return false;
    } catch (e) {
      if (typeof toast === 'function') toast(e.message || 'เกิดข้อผิดพลาด', 'error');
      return false;
    }
  };
  if (typeof openFormModal === 'function') {
    openFormModal(
      'ไม่อนุมัติคำขอหนังสือรับรองเงินเดือน',
      `<label>เหตุผลที่ไม่อนุมัติ (ไม่บังคับ)<textarea name="note" class="ui-input" rows="3" placeholder="เช่น ข้อมูลยังไม่ครบถ้วน หรือกรุณาติดต่อฝ่ายบุคคล"></textarea></label>`,
      async (formEl) => {
        const note = String(new FormData(formEl).get('note') || '').trim();
        return await submitReject(note);
      },
      { submitLabel: 'ยืนยันไม่อนุมัติ', danger: true }
    );
  } else {
    const ok = typeof askFirst === 'function' ? await askFirst('ยืนยันไม่อนุมัติคำขอหนังสือรับรองเงินเดือนนี้?') : false;
    if (ok) await submitReject('');
  }
}

// ─── Employee Self-Service Salary Certificate Portal ────────────────
async function loadMySalaryCertPortal() {
  const certsWrap = _scEl('scEmpCertsBody');
  const reqsWrap = _scEl('scEmpReqsBody');
  if (certsWrap) certsWrap.innerHTML = '<p class="ui-empty">กำลังโหลด...</p>';
  if (reqsWrap) reqsWrap.innerHTML = '<p class="ui-empty">กำลังโหลด...</p>';
  try {
    const res = await apiFetch('/api/hr/salary-certificates/mine');
    if (!res || !res.ok) {
      if (certsWrap) certsWrap.innerHTML = `<p class="ui-empty">${_scEsc((res && res.error) || 'โหลดข้อมูลไม่สำเร็จ')}</p>`;
      return;
    }
    _scOrgProfile = res.org_profile || {};
    _scOrgName = res.org_name || '';
    _scMyCerts = Array.isArray(res.certificates) ? res.certificates : [];
    _scMyRequests = Array.isArray(res.requests) ? res.requests : [];

    if (certsWrap) {
      if (!_scMyCerts.length) {
        certsWrap.innerHTML = '<p class="ui-empty">ยังไม่มีหนังสือรับรองเงินเดือนที่ HR ออกให้คุณ</p>';
      } else {
        certsWrap.innerHTML = _scMyCerts.map(c => `
          <div class="ui-row" style="flex-wrap:wrap;gap:10px">
            <div class="grow">
              <b>${_scEsc(c.doc_no)} · ${c.lang === 'en' ? 'English' : 'ภาษาไทย'}</b>
              <small>วันที่ออก: ${_scEsc(c.issue_date)} · รายได้รวม ฿${_scFmt(c.total_income)}${c.addressee ? ' · เรียน ' + _scEsc(c.addressee) : ''}</small>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap">
              ${c.drive_file_link ? `<a class="ui-btn" href="${_scEsc(c.drive_file_link)}" target="_blank" rel="noopener">เปิดไฟล์ Drive</a>` : ''}
              <button type="button" class="ui-btn main" onclick="scDownloadMyCert(${Number(c.id)})">เปิด/พิมพ์ PDF</button>
            </div>
          </div>`).join('');
      }
    }

    if (reqsWrap) {
      if (!_scMyRequests.length) {
        reqsWrap.innerHTML = '<p class="ui-empty">ยังไม่มีประวัติคำขอของคุณ</p>';
      } else {
        reqsWrap.innerHTML = _scMyRequests.map(r => {
          const pLabel = r.purpose === 'custom' ? (r.purpose_custom || 'ระบุเอง') : (_SC_PURPOSE_TH[r.purpose] || r.purpose || '-');
          const stCls = r.status === 'issued' ? 'ok' : r.status === 'rejected' ? 'bad' : 'warn';
          const stText = r.status === 'issued' ? 'ออกเอกสารแล้ว' : r.status === 'rejected' ? 'ไม่อนุมัติ' : 'รอดำเนินการ';
          return `
            <div class="ui-row">
              <div class="grow">
                <b>${_scEsc(pLabel)} (${r.lang === 'en' ? 'EN' : 'TH'})</b>
                <small>${_scEsc((r.created_at || '').slice(0, 16))}${r.addressee ? ' · เรียน ' + _scEsc(r.addressee) : ''}${r.decided_note ? ' · HR: ' + _scEsc(r.decided_note) : ''}</small>
              </div>
              <span class="ui-tag ${stCls}">${stText}</span>
            </div>`;
        }).join('');
      }
    }
  } catch (e) {
    if (certsWrap) certsWrap.innerHTML = `<p class="ui-empty">${_scEsc(e.message || 'โหลดข้อมูลไม่สำเร็จ')}</p>`;
  }
}

async function submitMySalaryCertRequest(formEl) {
  const btn = _scEl('scEmpSubmitBtn');
  if (btn) btn.disabled = true;
  try {
    const fd = new FormData(formEl);
    const payload = {
      lang: fd.get('lang') || 'th',
      purpose: fd.get('purpose') || 'bank_loan',
      purpose_custom: fd.get('purpose_custom') || '',
      addressee: fd.get('addressee') || '',
      note: fd.get('note') || '',
    };
    const res = await apiFetch('/api/hr/salary-certificates/requests', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    if (res && res.ok) {
      formEl.reset();
      const cb = _scEl('scEmpCustomPurpose');
      if (cb) cb.classList.add('hidden');
      if (typeof toast === 'function') toast('ส่งคำขอหนังสือรับรองเงินเดือนถึง HR เรียบร้อยแล้ว', 'success');
      await loadMySalaryCertPortal();
    } else {
      if (typeof toast === 'function') toast((res && res.error) || 'ส่งคำขอไม่สำเร็จ', 'error');
    }
  } catch (e) {
    if (typeof toast === 'function') toast(e.message || 'เกิดข้อผิดพลาด', 'error');
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function scDownloadMyCert(certId) {
  const c = _scMyCerts.find(x => Number(x.id) === Number(certId));
  const f = _scEl('salaryCertForm');
  if (!c || !f) return;
  const el = f.elements;
  el.doc_no.value = c.doc_no || '';
  el.issue_date.value = c.issue_date || _scTodayIso();
  el.employee_username.value = c.employee_username || '';
  el.employee_prefix.value = c.employee_prefix || '';
  el.employee_name.value = c.employee_name || '';
  el.id_card_or_passport.value = c.id_card_or_passport || '';
  el.nationality.value = c.nationality || '';
  el.position.value = c.position || '';
  el.department.value = c.department || '';
  el.employment_type.value = c.employment_type || 'full_time';
  el.start_date.value = c.start_date || '';
  el.base_salary.value = c.base_salary || '';
  el.allowance_position.value = c.allowance_position || '';
  el.allowance_other.value = c.allowance_other || '';
  el.allowance_other_label.value = c.allowance_other_label || '';
  el.addressee.value = c.addressee || '';
  el.purpose.value = c.purpose || 'bank_loan';
  if (el.purpose_custom) el.purpose_custom.value = c.purpose_custom || '';
  el.signatory_name.value = c.signatory_name || '';
  el.signatory_position.value = c.signatory_position || '';
  el.hr_phone.value = c.hr_phone || '';
  scFillCompanyFields();
  scSetLang(c.lang || 'th');
  scSetSignMode(c.sign_mode || 'wet');
  const wasHidden = f.classList.contains('hidden');
  const prevStyle = f.getAttribute('style') || '';
  if (wasHidden) {
    f.classList.remove('hidden');
    f.style.cssText = 'position:fixed;left:-9999px;top:0;width:820px;opacity:0;pointer-events:none;';
  }
  try {
    salaryCertDraw();
    await salaryCertExport('save');
  } finally {
    if (wasHidden) {
      f.setAttribute('style', prevStyle);
      f.classList.add('hidden');
    }
  }
}
