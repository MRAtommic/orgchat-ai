// ─── รายจ่ายองค์กร (ข้อมูลจาก Google Sheets) ───
let expItems = [], expUnclear = [], expCategories = [], expSheets = [], expShown = [];
let expTab = 'all', expEdit = null, expPnd = null;

const baht = n => Number(n || 0).toLocaleString('th-TH', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const dash = v => (v == null || v === '-' ? '' : v);

// วันที่ในชีตมีทั้ง 31/12/2026, 2026-12-31 และปี พ.ศ. แปลงเป็น 2026-12-31 เพื่อเทียบและเรียง
function expIso(s) {
  const p = String(s || '').trim().split(/[ T]/)[0].split(/[/.-]/);
  if (p.length !== 3) return '';
  let [y, m, d] = p[0].length === 4 ? p : [p[2], p[1], p[0]];
  if (Number(y) > 2400) y = Number(y) - 543;
  return /^\d{4}$/.test(y) && m > 0 && m < 13 ? `${y}-${m.padStart(2, '0')}-${d.padStart(2, '0')}` : '';
}
const expDay = iso => iso ? new Date(iso + 'T00:00').toLocaleDateString('th-TH', { day: 'numeric', month: 'short', year: '2-digit' }) : 'ไม่มีวันที่';

// ข้อมูลใช้ไม่ได้ (ยังไม่เชื่อม Google แพ็กเกจไม่รองรับ โหลดไม่สำเร็จ): แสดงข้อความแทนทั้งหน้า
function expNotice(html) {
  $('expNotice').innerHTML = html && $('face-no').innerHTML + html;
  $('expNotice').classList.toggle('hidden', !html);
  document.querySelectorAll('.exp-ready').forEach(el => el.classList.toggle('hidden', !!html));
}

function expError(msg) {
  const text = String(msg || 'ลองใหม่อีกครั้ง');
  if (/เชื่อมต่อ Google/.test(text)) {
    expNotice(`<h2>ยังไม่ได้เชื่อมต่อ Google</h2>
      <p>หน้านี้อ่านรายจ่ายจาก Google Sheets ขององค์กร เชื่อมต่อครั้งเดียวแล้วตัวเลขจะขึ้นเอง</p>
      ${state.isAdmin || state.isOrgAdmin ? `<button type="button" class="ui-btn main" onclick="showView('org'); switchOrgTab('connect')">เชื่อมต่อ Google</button>` : '<p>แจ้งผู้ดูแลองค์กรให้เชื่อมต่อในหน้าจัดการองค์กร</p>'}`);
  } else {
    expNotice(`<h2>โหลดรายจ่ายไม่สำเร็จ</h2><p>${escHtml(text)}</p><button type="button" class="ui-btn" onclick="loadDashboardData()">ลองใหม่</button>`);
  }
}

async function loadDashboardData() {
  if (!(state.isSuperAdmin || state.isOrgOwner || state.canViewFinancial)) {
    expNotice('<h2>คุณยังไม่มีสิทธิ์ดูรายจ่าย</h2><p>ขอสิทธิ์ได้จากผู้ดูแลองค์กร</p>');
    return;
  }
  if (state.orgFeatures && !state.orgFeatures.financial_dashboard) {
    expNotice('<h2>ใช้ได้ตั้งแต่แพ็กเกจ Pro</h2><p>รวมรายจ่าย ภาษี และใบสำคัญจ่ายขององค์กรไว้ในที่เดียว</p><a class="ui-btn main" href="/pricing?upgrade=financial_dashboard">ดูแพ็กเกจ</a>');
    return;
  }
  try {
    const [sum, all] = await Promise.all([apiFetch('/api/dashboard/tax-expense-data'), apiFetch('/api/dashboard/all-expenses')]);
    if (!sum.ok || !all.ok) { expError(sum.error || all.error); return; }
    expNotice('');
    $('valExpense').textContent = baht(sum.total_expense);
    $('valVat').textContent = baht(sum.total_vat);
    $('valWht3').textContent = baht(sum.total_wht_3);
    $('valWht53').textContent = baht(sum.total_wht_53);
    if (_safeUrl(sum.spreadsheet_url)) $('dashboardSheetsLink').href = _safeUrl(sum.spreadsheet_url);
    if (_safeUrl(sum.drive_folder_url)) $('dashboardDriveLink').href = _safeUrl(sum.drive_folder_url);
    expSheets = sum.sheets_list || [];
    expCategories = sum.categories || [];
    expItems = all.expenses || [];
    // รายการที่ต้องตรวจสอบ: ใช้ข้อมูลเต็มของแถวเดียวกัน เพื่อไม่ให้บันทึกทับด้วยค่าว่าง
    expUnclear = (sum.unclear_scans || []).map(u => ({
      ...(expItems.find(e => e.sheet_name === u.sheet && e.row_index === u.row) ||
        { date: u.date, merchant: u.vendor, net_amount: u.amount, gross_amount: u.amount, sheet_name: u.sheet, row_index: u.row, link: u.link }),
      issues: u.issues
    }));
    $('expUnclearCount').textContent = expUnclear.length ? `(${expUnclear.length})` : '';
    const sel = $('filterRequester'), who = sel.value;
    const names = [...new Set(expItems.map(e => dash(e.line_sender_name)).filter(Boolean))];
    sel.innerHTML = '<option value="">ทั้งหมด</option>' + names.map(n => `<option>${escHtml(n)}</option>`).join('');
    sel.value = names.includes(who) ? who : '';
    switchTab(expTab);
  } catch (e) { expError(e.message); }
}

function switchTab(tab) {
  expTab = tab;
  document.querySelectorAll('#expTabs button').forEach(b => {
    const active = b.dataset.tab === tab;
    b.classList.toggle('active', active);
    if (active && typeof b.scrollIntoView === 'function') {
      try { b.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' }); } catch {}
    }
  });
  $('expFilters').classList.toggle('hidden', ['cat', 'pnd', 'trend', 'approvals', 'expense_cats'].includes(tab));
  $('pndBar').classList.toggle('hidden', tab !== 'pnd');
  if (tab === 'pnd') loadPndReport();
  else if (tab === 'trend') loadExpTrend();
  else if (tab === 'approvals') loadExpApprovalsTab();
  else if (tab === 'expense_cats') loadExpCategoriesTab();
  else applyAllFilters();
}

async function loadExpApprovalsTab() {
  const box = $('expList');
  if (!box) return;
  box.innerHTML = '<p class="ui-empty">กำลังโหลดคำขอเบิกเงิน...</p>';
  try {
    const { requests = [] } = await apiSend('/api/org/approvals', 'GET');
    const stMap = { pending: ['warn', 'รออนุมัติ'], approved: ['ok', 'อนุมัติแล้ว · รอโอน'], paid: ['ok', 'โอนเงินแล้ว'], rejected: ['bad', 'ไม่อนุมัติ'] };
    const wait = requests.filter(r => r.status === 'pending');
    const waitPay = requests.filter(r => r.status === 'approved');
    const paidList = requests.filter(r => r.status === 'paid');
    const fmt = n => `฿${Number(n || 0).toLocaleString('th-TH', { maximumFractionDigits: 2 })}`;
    const summary = requests.length
      ? `<div class="ui-nums" style="margin-bottom:12px"><div>รออนุมัติ<b>${wait.length}</b><small>${fmt(wait.reduce((t, r) => t + Number(r.amount || 0), 0))}</small></div><div>รอโอนเงินคืน<b>${waitPay.length}</b><small>${fmt(waitPay.reduce((t, r) => t + Number(r.amount || 0), 0))}</small></div><div>โอนคืนแล้ว<b>${paidList.length}</b><small>คำขอ</small></div></div>`
      : '';
    box.innerHTML = summary + (requests.map(r => {
      const attCnt = Number(r.attachment_count || (r.attachments && r.attachments.length) || 0);
      const slipCnt = Number(r.payout_attachment_count || (r.payout_attachments && r.payout_attachments.length) || 0);
      const who = r.requester_name || r.requester || '';
      const appr = r.approver_name || r.approver || '';
      const payer = r.paid_by_name || r.paid_by || '';
      const meta = [
        who,
        attCnt > 0 && `หลักฐาน ${attCnt} ไฟล์`,
        appr && `อนุมัติโดย ${appr}`,
        payer && `โอนโดย ${payer}`,
        slipCnt > 0 && `สลิปโอน ${slipCnt} ไฟล์`,
        r.expense_logged && 'ลงรายจ่ายแล้ว',
      ].filter(Boolean).join(' · ');
      let actionHtml = '';
      if (r.status === 'pending') {
        actionHtml = r.can_decide
          ? `<button type="button" class="ui-btn danger" onclick="decideExpApproval(${Number(r.id)}, 'reject')">ไม่อนุมัติ</button><button type="button" class="ui-btn main" onclick="decideExpApproval(${Number(r.id)}, 'approve')">อนุมัติ</button>`
          : `<span class="ui-tag">คำขอของคุณ · รอผู้อื่นอนุมัติ</span>`;
      } else if (r.status === 'approved' && r.can_mark_paid) {
        actionHtml = `<button type="button" class="ui-btn main" onclick="openExpensePayoutModal(${Number(r.id)}, loadExpApprovalsTab)"><i data-lucide="banknote"></i>ยืนยันโอนเงินคืน</button>`;
      } else {
        actionHtml = `<span class="ui-tag ${(stMap[r.status] || [''])[0]}">${escHtml((stMap[r.status] || ['', r.status])[1])}</span>`;
      }
      return `
      <div class="exp-req-card">
        <div class="exp-req-top" onclick="openExpenseApprovalDetail(${Number(r.id)}, loadExpApprovalsTab)">
          <div class="exp-req-info">
            <b>${escHtml(r.title)}</b>
            <small>${escHtml(meta)}</small>
          </div>
          <b class="exp-req-amt">${fmt(r.amount)}</b>
        </div>
        <div class="exp-req-acts">
          <button type="button" class="ui-btn" onclick="openExpenseApprovalDetail(${Number(r.id)}, loadExpApprovalsTab)"><i data-lucide="${attCnt > 0 ? 'paperclip' : 'eye'}"></i>${attCnt > 0 ? `หลักฐาน (${attCnt})` : 'รายละเอียด'}</button>
          ${actionHtml}
        </div>
      </div>`;
    }).join('') || '<p class="ui-empty">ยังไม่มีคำขอเบิกเงิน</p>');
    if (typeof initIcons === 'function') initIcons();
  } catch (e) {
    box.innerHTML = `<p class="ui-empty">เปิดคำขอเบิกเงินไม่ได้: ${escHtml(e.message)}</p>`;
  }
}

async function decideExpApproval(id, decision) {
  try {
    await apiSend(`/api/org/approvals/${id}/decide`, 'POST', { decision });
    toast('บันทึกผลพิจารณาแล้ว', 'success');
    loadExpApprovalsTab();
  } catch (e) {
    toast(e.message || 'บันทึกไม่สำเร็จ', 'error');
  }
}
window.decideExpApproval = decideExpApproval;

async function loadExpCategoriesTab() {
  const box = $('expList');
  if (!box) return;
  box.innerHTML = '<p class="ui-empty">กำลังโหลดหมวดรายจ่าย...</p>';
  try {
    const [{ categories = [] }, { rules = [] }] = await Promise.all([
      apiSend('/api/categories', 'GET'),
      apiSend('/api/category-rules', 'GET'),
    ]);
    box.innerHTML = `
      <div class="ui-stack two" style="gap:16px">
        <div class="ui-card">
          <header><h3>หมวดรายจ่าย</h3><button type="button" class="ui-btn" onclick="openExpCatModal()"><i data-lucide="plus"></i>เพิ่มหมวด</button></header>
          <div class="ui-list">${categories.map(c => `
            <div class="ui-row">
              <span class="grow"><b>${escHtml(c.category_name)}</b><small>${c.account_code ? `รหัสบัญชี ${escHtml(c.account_code)}` : 'ไม่มีรหัสบัญชี'}</small></span>
              <button type="button" class="ui-icon" onclick="deleteExpCatItem('/api/categories/${Number(c.id)}')" title="ลบ"><i data-lucide="trash-2"></i></button>
            </div>`).join('') || '<p class="ui-empty">ยังไม่มีหมวดรายจ่าย</p>'}</div>
        </div>
        <div class="ui-card">
          <header><h3>กฎจัดหมวดอัตโนมัติ (AI)</h3><button type="button" class="ui-btn" onclick="openExpRuleModal()"><i data-lucide="plus"></i>เพิ่มกฎ</button></header>
          <div class="ui-list">${rules.map(r => `
            <div class="ui-row">
              <span class="ui-tag">${escHtml(r.keyword)}</span>
              <span class="grow">→ <b>${escHtml(r.category_name)}</b></span>
              <button type="button" class="ui-icon" onclick="deleteExpCatItem('/api/category-rules/${Number(r.id)}')" title="ลบ"><i data-lucide="trash-2"></i></button>
            </div>`).join('') || '<p class="ui-empty">ยังไม่มีกฎจัดหมวดอัตโนมัติ</p>'}</div>
        </div>
      </div>`;
    initIcons();
  } catch (e) {
    box.innerHTML = `<p class="ui-empty">เปิดหมวดรายจ่ายไม่ได้: ${escHtml(e.message)}</p>`;
  }
}

function openExpCatModal() {
  openFormModal('เพิ่มหมวดรายจ่าย', `
    <label>ชื่อหมวด<input name="category_name" class="ui-input" required placeholder="เช่น ค่าเดินทาง"></label>
    <label>รหัสบัญชี (ถ้ามี)<input name="account_code" class="ui-input"></label>`,
  async f => { await apiSend('/api/categories', 'POST', Object.fromEntries(new FormData(f))); loadExpCategoriesTab(); });
}
window.openExpCatModal = openExpCatModal;

function openExpRuleModal() {
  openFormModal('เพิ่มกฎจัดหมวด', `
    <label>ถ้าพบคำว่า<input name="keyword" class="ui-input" required placeholder="เช่น PTT"></label>
    <label>ให้ลงหมวด<input name="category_name" class="ui-input" required placeholder="เช่น ค่าน้ำมัน"></label>`,
  async f => { await apiSend('/api/category-rules', 'POST', Object.fromEntries(new FormData(f))); loadExpCategoriesTab(); });
}
window.openExpRuleModal = openExpRuleModal;

async function deleteExpCatItem(url) {
  if (!await showConfirm('ลบรายการนี้', '', { type: 'danger', confirmText: 'ลบ' })) return;
  try {
    await apiSend(url, 'DELETE');
    toast('ลบแล้ว', 'success');
    loadExpCategoriesTab();
  } catch (e) {
    toast(e.message || 'ลบไม่สำเร็จ', 'error');
  }
}
window.deleteExpCatItem = deleteExpCatItem;

function applyAllFilters() {
  const box = $('expList');
  if (expTab === 'cat') {
    const total = expCategories.reduce((a, c) => a + (c.value || 0), 0);
    box.innerHTML = [...expCategories].sort((a, b) => b.value - a.value).map(c => {
      const pct = total > 0 ? c.value / total * 100 : 0;
      return `<div class="ui-row"><span class="grow"><b>${escHtml(c.name || 'อื่นๆ')}</b><span class="ui-meter"><i style="width:${pct}%"></i></span></span><span class="side"><b>${baht(c.value)}</b><small>${pct.toFixed(1)}%</small></span></div>`;
    }).join('') || '<p class="ui-empty">ยังไม่มีรายจ่าย</p>';
    return;
  }
  const search = $('filterSearch').value.trim().toLowerCase(), by = $('filterDateBy').value, day = $('filterDate').value;
  const who = $('filterRequester').value, type = $('filterDocType').value, status = $('filterStatus').value;
  const iso = e => expIso(e[by]) || expIso(e.date);
  expShown = (expTab === 'unclear' ? expUnclear : expItems).filter(e =>
    (!search || `${e.merchant} ${e.details} ${e.ref_number} ${e.sheet_name} ${e.issues || ''}`.toLowerCase().includes(search)) &&
    (!day || iso(e) === day) && (!who || e.line_sender_name === who) && (!type || e.sheet_name === type) && (!status || e.status === status) &&
    (expTab !== 'vat' || e.vat_amount > 0 || e.wht_amount > 0));
  const dir = $('filterSortOrder').value === 'old' ? 1 : -1;
  const key = e => iso(e) + (by === 'upload_date' ? e.upload_sort_key || '' : '');
  expShown.sort((a, b) => dir * key(a).localeCompare(key(b)));

  if (!expShown.length) {
    box.innerHTML = `<p class="ui-empty">${expTab === 'unclear' && !expUnclear.length ? 'ไม่มีรายการที่ต้องตรวจสอบ' : expItems.length ? 'ไม่พบรายการที่ตรงกับที่ค้นหา' : 'ยังไม่มีรายจ่าย ส่งรูปบิลให้ AI อ่านเพื่อเพิ่มรายการแรก'}</p>`;
  } else if (expTab === 'vat') {
    box.innerHTML = `<div class="ui-scroll"><table class="ui-table">
      <tr><th>วันที่</th><th>ร้านค้า</th><th class="n">ก่อนภาษี</th><th class="n">VAT</th><th class="n">หัก ณ ที่จ่าย</th><th class="n">ยอดชำระ</th></tr>
      ${expShown.map((e, i) => `<tr><td>${expDay(iso(e))}</td><td class="w"><button type="button" class="ui-link" onclick="openExpense(${i})">${escHtml(dash(e.merchant) || 'ไม่ระบุร้านค้า')}</button><small>${escHtml(dash(e.details))}</small></td>
        <td class="n">${baht(e.gross_amount)}</td><td class="n">${baht(e.vat_amount)}</td><td class="n">${baht(e.wht_amount)}</td><td class="n"><b>${baht(e.net_amount)}</b></td></tr>`).join('')}
    </table></div>`;
  } else if (expTab === 'unclear') {
    box.innerHTML = expShown.map((e, i) => `
      <div class="ui-row">
        <button type="button" class="grow" onclick="openExpense(${i})"><b>${escHtml(dash(e.merchant) || 'ไม่ระบุร้านค้า')}</b><small>${expDay(iso(e))} · ${escHtml(e.sheet_name)}</small><small class="warn">${escHtml(e.issues)}</small></button>
        <b>${baht(e.net_amount)}</b>
        <button type="button" class="ui-btn" onclick="openMoveModal(${i})">ย้าย</button>
      </div>`).join('');
  } else {
    const months = new Map();
    expShown.forEach((e, i) => { const k = iso(e).slice(0, 7); months.set(k, [...(months.get(k) || []), [e, i]]); });
    box.innerHTML = [...months].map(([k, rows]) => `
      <section class="exp-month">
        <header>
          <label class="ui-check"><input type="checkbox" onchange="toggleSelectAllPV(this)" title="เลือกทั้งเดือน" aria-label="เลือกทั้งเดือน"><h3>${k ? new Date(k + '-01T00:00').toLocaleDateString('th-TH', { month: 'long', year: 'numeric' }) : 'ไม่มีวันที่'}</h3></label>
          <small>${rows.length} รายการ รวม ${baht(rows.reduce((a, [e]) => a + (e.net_amount || 0), 0))} บาท</small>
        </header>
        ${rows.map(([e, i]) => `
        <div class="ui-row">
          <input type="checkbox" class="pv-checkbox" value="${i}" onchange="updatePVBatchButton()" aria-label="เลือก ${escHtml(e.merchant)}">
          <button type="button" class="grow" onclick="openExpense(${i})"><b>${escHtml(dash(e.merchant) || 'ไม่ระบุร้านค้า')}</b><span class="clip">${escHtml(dash(e.details))}</span><small>${[expDay(iso(e)), e.sheet_name, dash(e.line_sender_name)].filter(Boolean).map(escHtml).join(' · ')}</small></button>
          <span class="side"><b>${baht(e.net_amount)}</b><small class="${e.status === 'จ่ายแล้ว' ? '' : 'warn'}">${escHtml(e.status)}</small></span>
        </div>`).join('')}
      </section>`).join('');
  }
  updatePVBatchButton();
}

// ─── ใบสำคัญจ่าย ───
function updatePVBatchButton() {
  const n = document.querySelectorAll('.pv-checkbox:checked').length;
  $('batchPVBtn').classList.toggle('hidden', !n);
  $('batchPVBtn').textContent = `ออกใบสำคัญจ่าย ${n} รายการ`;
}

function toggleSelectAllPV(master) {
  master.closest('.exp-month').querySelectorAll('.pv-checkbox').forEach(c => { c.checked = master.checked; });
  updatePVBatchButton();
}

async function createBatchPaymentVoucher() {
  const items = [...document.querySelectorAll('.pv-checkbox:checked')].map(c => expShown[c.value]);
  $('batchPVBtn').disabled = true;
  try {
    const d = await apiFetch('/api/dashboard/create-payment-voucher', { method: 'POST', body: JSON.stringify({ items }) });
    if (!d.ok) throw new Error(d.error);
    toast('ออกใบสำคัญจ่ายแล้ว', 'success');
    window.open(d.file_link || d.pdf_url, '_blank');
  } catch (e) { failed(e, 'ออกใบสำคัญจ่ายไม่สำเร็จ ลองใหม่อีกครั้ง'); }
  $('batchPVBtn').disabled = false;
}

// ─── ภ.ง.ด. รายเดือน ───
/* ── แนวโน้ม: จ่ายจริง คาดการณ์ 3 เดือน เงินสดอยู่ได้นานแค่ไหน และคำแนะนำจาก AI ── */

let expTrend = null, expTrendChart = null;   // เก็บไว้ เพราะการโหลดแต่ละครั้งนับเป็นการถาม AI 1 ครั้ง
const expMonth = m => new Date(`${m}-01T00:00`).toLocaleDateString('th-TH', { month: 'short', year: '2-digit' });

async function loadExpTrend() {
  const box = $('expList');
  if (!expTrend) {
    box.innerHTML = '<p class="ui-empty">AI กำลังวิเคราะห์รายจ่าย</p>';
    try {
      expTrend = await apiSend('/api/dashboard/financial-insights');
    } catch (e) {
      if (expTab === 'trend') box.innerHTML = `<p class="ui-empty">วิเคราะห์ไม่สำเร็จ ${escHtml(e.message)}</p>`;
      return;
    }
    if (expTab !== 'trend') return;
  }
  const past = expTrend.historic_months, next = expTrend.forecast_months;
  if (!past.length) { box.innerHTML = '<p class="ui-empty">ยังไม่มีรายจ่ายให้วิเคราะห์</p>'; return; }
  const avg = past.reduce((a, m) => a + m.total, 0) / past.length, about = n => Math.round(n || 0).toLocaleString('th-TH');
  box.innerHTML = `
    <h2>รายจ่ายต่อเดือน</h2>
    <p class="ui-muted">เฉลี่ย ${about(avg)} บาท เดือนหน้าน่าจะจ่ายราว ${about(next[0]?.total)} บาท</p>
    <div class="exp-chart"><canvas id="expTrendCanvas" role="img" aria-label="กราฟรายจ่ายต่อเดือนและคาดการณ์ 3 เดือน"></canvas></div>
    <details><summary>ดูเป็นตาราง</summary><table class="ui-table">${[...past.map(m => [m, '']), ...next.map(m => [m, ' (คาดการณ์)'])].map(([m, t]) => `<tr><td>${expMonth(m.month)}${t}</td><td class="n">${baht(m.total)}</td></tr>`).join('')}</table></details>
    <div class="runway" id="runway">
      <label>เงินสดที่มีตอนนี้ (บาท)<input type="number" min="0" inputmode="decimal" class="ui-input" id="runwayCash" value="${Math.round(avg * 3)}"></label>
      <p role="status">จ่ายไหวอีก<b id="runwayMonths"></b><span id="runwayText"></span></p>
      <div aria-hidden="true">${'<i></i>'.repeat(12)}</div>
    </div>
    <h2>คำแนะนำจาก AI</h2>
    <div class="exp-ai">${markdownToHtml(expTrend.insights)}</div>`;

  const runway = () => {
    const months = avg > 0 ? Math.max(0, parseFloat($('runwayCash').value) || 0) / avg : 0;
    $('runway').dataset.level = months < 1 ? 'low' : months <= 3 ? 'mid' : 'high';
    $('runwayMonths').textContent = ` ${months.toFixed(1)} เดือน`;
    $('runwayText').textContent = months < 1 ? 'ไม่พอจ่ายเดือนหน้า ควรเร่งเก็บเงินที่ค้างรับ' : months <= 3 ? 'พอระยะสั้น ควรลดรายจ่ายประจำหรือหาเงินหมุนเพิ่ม' : 'มีเงินสำรองพอ วางแผนลงทุนต่อได้';
    $('runway').querySelectorAll('i').forEach((el, i) => el.style.setProperty('--full', `${Math.min(1, Math.max(0, months - i)) * 100}%`));
  };
  $('runwayCash').oninput = runway;
  runway();
  drawExpTrend(past, next);
}

function drawExpTrend(past, next) {
  expTrendChart?.destroy();
  if (typeof Chart === 'undefined') return;
  const css = getComputedStyle($('view-dashboard')), ink = n => css.getPropertyValue(n).trim();
  const blue = document.documentElement.classList.contains('dark') ? '#338ced' : '#257de0';
  const font = { family: getComputedStyle(document.body).fontFamily, size: 13 };
  const line = { borderColor: blue, borderWidth: 2, pointRadius: 4, pointHitRadius: 16, pointBorderWidth: 2, pointBorderColor: blue };
  const gap = n => Array(n).fill(null);
  expTrendChart = new Chart($('expTrendCanvas'), {
    type: 'line',
    data: {
      labels: [...past, ...next].map(m => expMonth(m.month)),
      datasets: [
        { ...line, label: 'จ่ายจริง', data: [...past.map(m => m.total), ...gap(next.length)], pointBackgroundColor: blue, backgroundColor: blue + '1f', fill: true },
        // เริ่มจากเดือนจริงเดือนสุดท้าย เพื่อให้เส้นต่อกัน
        { ...line, label: 'คาดการณ์', data: [...gap(past.length - 1), past.at(-1).total, ...next.map(m => m.total)], borderDash: [6, 5], pointBackgroundColor: ink('--card'), pointRadius: c => c.dataIndex < past.length ? 0 : 4 },
      ],
    },
    options: {
      maintainAspectRatio: false, animation: false, interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { position: 'bottom', labels: { color: ink('--text'), font, usePointStyle: true, pointStyle: 'line' } },
        tooltip: { titleFont: font, bodyFont: font, filter: c => c.datasetIndex === 0 || c.dataIndex >= past.length, callbacks: { label: c => ` ${c.dataset.label}: ${baht(c.raw)} บาท` } },
      },
      scales: {
        x: { grid: { display: false }, ticks: { color: ink('--muted'), font, maxTicksLimit: innerWidth < 640 ? 5 : 14 } },
        y: { beginAtZero: true, border: { display: false }, grid: { color: ink('--line') }, ticks: { color: ink('--muted'), font, maxTicksLimit: 6, callback: v => v.toLocaleString('th-TH', { notation: 'compact' }) } },
      },
    },
  });
}

async function loadPndReport() {
  const year = $('pndYearFilter'), box = $('expList');
  if (!year.options.length) {
    const y = new Date().getFullYear();
    year.innerHTML = [y, y - 1, y - 2].map(v => `<option value="${v}">${v + 543}</option>`).join('');
  }
  box.innerHTML = '<p class="ui-empty">กำลังโหลด</p>';
  updatePVBatchButton();
  expPnd = null;
  let d;
  try { d = await apiFetch('/api/dashboard/wht-monthly-report?year=' + year.value); } catch (e) { d = { error: e.message }; }
  if (expTab !== 'pnd') return;
  $('pndExportBtn').disabled = !d.ok || !d.entries.length;
  if (!d.ok) { box.innerHTML = `<p class="ui-empty bad">${escHtml(d.error || 'โหลดไม่สำเร็จ ลองใหม่อีกครั้ง')}</p>`; return; }
  if (!d.entries.length) { box.innerHTML = '<p class="ui-empty">ปีนี้ไม่มีรายการหัก ณ ที่จ่าย</p>'; return; }
  expPnd = d;
  const table = (title, rows, sum) => rows.length ? `
    <h4>${title}</h4>
    <div class="ui-scroll"><table class="ui-table">
      <tr><th>วันที่</th><th>ผู้รับเงิน</th><th class="n">ยอดก่อนหัก</th><th class="n">อัตรา</th><th class="n">ภาษีที่หัก</th></tr>
      ${rows.map(e => `<tr><td>${escHtml(e.date)}</td><td class="w">${escHtml(e.vendor)}<small>${[dash(e.tax_id), dash(e.description)].filter(Boolean).map(escHtml).join(' · ')}</small></td><td class="n">${baht(e.base_amount)}</td><td class="n">${e.wht_rate > 0 ? Number(e.wht_rate) + '%' : '-'}</td><td class="n">${baht(e.wht_amount)}</td></tr>`).join('')}
      <tr><td colspan="4">รวม</td><td class="n"><b>${baht(sum)}</b></td></tr>
    </table></div>` : '';
  box.innerHTML = `
    <div class="ui-nums">
      <div>ภ.ง.ด.3 (บุคคล)<b>${baht(d.total_pnd3_wht)}</b></div>
      <div>ภ.ง.ด.53 (บริษัท)<b>${baht(d.total_pnd53_wht)}</b></div>
      <div>รวมภาษีที่หัก<b>${baht(d.total_wht_all)}</b></div>
    </div>` + d.monthly_summary.map(m => {
    const rows = d.entries.filter(e => (e.month || '00') === m.month_num);
    return `<section class="exp-month"><header><h3>${escHtml(m.month_th)}</h3><small>รวม ${baht(m.total_wht)} บาท</small></header>
      ${table('ภ.ง.ด.3 บุคคลธรรมดา', rows.filter(e => e.pnd_type === 'ภ.ง.ด.3'), m.pnd3_wht)}
      ${table('ภ.ง.ด.53 นิติบุคคล', rows.filter(e => e.pnd_type !== 'ภ.ง.ด.3'), m.pnd53_wht)}</section>`;
  }).join('');
}

// ─── ดาวน์โหลดไฟล์จาก API (มี body = POST) ───
async function downloadFile(url, name, body) {
  try {
    const r = await fetch(url, body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error();
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await r.blob());
    a.download = name;
    a.click();
    return true;
  } catch (e) { toast('ดาวน์โหลดไม่สำเร็จ ลองใหม่อีกครั้ง', 'error'); }
}

function exportPndExcel() {
  if (expPnd) downloadFile('/api/dashboard/wht-export', `WHT_Report_${expPnd.year}.xlsx`, { entries: expPnd.entries, year: expPnd.year });
}

// ได้ตามที่กรองอยู่ ส่วนแท็บที่ไม่มีตัวกรองจะได้ทั้งหมด
function openFinanceMobileMenu(btn) {
  const items = [
    ['refresh-cw', 'อัปเดตข้อมูล', () => { if (typeof loadDashboardData === 'function') loadDashboardData(); }],
  ];
  const noticeHidden = $('expNotice')?.classList.contains('hidden');
  if (noticeHidden !== false) {
    items.push(['file-spreadsheet', 'ดาวน์โหลด Excel', () => { if (typeof downloadFullExcel === 'function') downloadFullExcel(); }]);
  }
  if (typeof openMenu === 'function') openMenu(btn, items);
}
window.openFinanceMobileMenu = openFinanceMobileMenu;

function downloadFullExcel() {
  const rows = (['cat', 'pnd', 'trend'].includes(expTab) ? expItems : expShown).map(e => ({
    'วันที่': e.date, 'ประเภทเอกสาร': e.sheet_name, 'ร้านค้า': e.merchant, 'รายละเอียด': e.details, 'ผู้เบิก': e.line_sender_name, 'สถานะ': e.status,
    'เลขที่ใบกำกับภาษี': e.ref_number, 'เลขผู้เสียภาษี': e.tax_id, 'ก่อนภาษี': e.gross_amount, 'VAT': e.vat_amount, 'หัก ณ ที่จ่าย': e.wht_amount, 'ยอดชำระ': e.net_amount
  }));
  if (!rows.length) { toast('ไม่มีรายการให้ดาวน์โหลด', 'info'); return; }
  downloadFile('/api/reconciliation/download-filtered', `expenses_${localDateStr()}.xlsx`, { rows });
}

// ─── ดูและแก้ไขรายการ ───
const expBranch = b => !dash(b) ? 'ไม่มีสาขา' : String(b).includes('00000') ? 'สำนักงานใหญ่' : 'สาขา';

function openExpense(i) {
  const e = expEdit = expShown[i], x = e.extracted_data || {}, f = $('expForm');
  const link = /^https?:/.test(e.link || '') ? e.link : '';
  $('expFile').classList.toggle('hidden', !link);
  $('expFileLink').href = link;
  $('editMediaFrame').src = link ? driveEmbedUrl(link) : 'about:blank';
  const values = {
    ...e, date: expIso(e.date), status: e.status === 'จ่ายแล้ว' ? 'จ่ายแล้ว' : 'ยังไม่จ่าย', branch: expBranch(e.branch), discount: '',
    receiver: e.receiver || x.receiver || x.payee_name || e.merchant,
    time: e.time || e.doc_time || x.time,
    bank_from: e.bank_from || x.sender_bank || x.bank_from,
    bank_to: e.bank_to || x.receiver_bank || x.bank_to,
    memo: e.memo || x.memo,
    wht_rate: e.wht_rate || x.wht_rate || x.wht_percent,
    payer_name: e.payer_name || x.payer_name,
    payee_name: e.payee_name || x.payee_name || e.receiver,
    expense_type: e.expense_type || x.income_type || e.category
  };
  f.querySelectorAll('[data-for]').forEach(s => s.classList.toggle('hidden', !s.dataset.for.split('|').includes(e.sheet_name)));
  [...f.elements].forEach(el => { if (el.name) el.value = dash(values[el.name]); });
  const type = f.elements.wht_type, whtType = e.wht_type || x.wht_type || '-';
  if (![...type.options].some(o => o.value === whtType)) type.add(new Option(whtType, whtType));
  type.value = whtType;
  $('expModalTitle').textContent = e.sheet_name;
  $('editExpenseModal').classList.remove('hidden');
  $('editExpenseModal').querySelector('.body').scrollTop = 0;
}

function closeEditModal() {
  $('editExpenseModal').classList.add('hidden');
  $('editMediaFrame').src = 'about:blank';
}

// ยอดชำระคิดให้เอง แต่พิมพ์แก้ทับได้
function recalculateTotals(ev) {
  if (ev.target.name === 'net_amount') return;
  const el = $('expForm').elements, n = k => parseFloat(el[k].value) || 0;
  el.net_amount.value = (n('gross_amount') - n('discount') + n('vat_amount') - n('wht_amount')).toFixed(2);
}

async function expPost(url, body, btn) {
  if (btn) btn.disabled = true;
  try {
    const d = await sendJson(url, 'POST', body);
    if (!d.ok) throw new Error(d.error);
    loadDashboardData();
    return true;
  } catch (e) { failed(e); }
  finally { if (btn) btn.disabled = false; }
}

async function saveExpenseRow() {
  const fields = {};
  // ส่งเฉพาะช่องที่เห็น เพราะช่องที่ซ่อนอาจใช้คอลัมน์เดียวกันในชีต
  [...$('expForm').elements].forEach(el => { if (el.name && el.name !== 'discount' && !el.closest('[data-for].hidden')) fields[el.name] = el.value || '-'; });
  if (fields.date !== '-') fields.date = fields.date.split('-').reverse().join('/');
  // ไม่ได้เปลี่ยนประเภทสาขา = เก็บเลขสาขาเดิมไว้
  if (fields.branch === expBranch(expEdit.branch)) delete fields.branch;
  else fields.branch = { 'สำนักงานใหญ่': "'00000", 'สาขา': "'00001" }[fields.branch] || '-';
  if (await expPost('/api/dashboard/update-expense', { sheet_name: expEdit.sheet_name, row_index: expEdit.row_index, fields }, $('btnSaveExpense'))) {
    closeEditModal();
    toast('บันทึกแล้ว', 'success');
  }
}

async function deleteExpenseRow() {
  if (!await askFirst(`ลบรายการของ "${expEdit.merchant}" ถาวรใช่ไหม`)) return;
  if (await expPost('/api/dashboard/delete-expense', { sheet_name: expEdit.sheet_name, row_index: expEdit.row_index })) closeEditModal();
}

function driveEmbedUrl(url) {
  if (url.includes('/preview')) return url;
  const m = url.match(/drive\.google\.com\/file\/d\/([\w-]+)/) || url.match(/id=([\w-]+)/);
  return m ? `https://drive.google.com/file/d/${m[1]}/preview` : `https://docs.google.com/viewer?url=${encodeURIComponent(url)}&embedded=true`;
}

// ─── ย้ายรายการไปชีตอื่น ───
function openMoveModal(i) {
  expEdit = expShown[i];
  $('moveFrom').textContent = `${dash(expEdit.merchant) || 'รายการนี้'} อยู่ในชีต ${expEdit.sheet_name}`;
  $('moveToSheet').innerHTML = expSheets.filter(s => s !== expEdit.sheet_name && !['Dashboard', 'แดชบอร์ด', 'Sheet1'].includes(s)).map(s => `<option>${escHtml(s)}</option>`).join('');
  $('moveModal').classList.remove('hidden');
}

async function submitMoveExpense(ev) {
  ev.preventDefault();
  if (await expPost('/api/reconciliation/move-row', { from_sheet: expEdit.sheet_name, row_index: expEdit.row_index, to_sheet: $('moveToSheet').value }, $('moveSubmitBtn'))) $('moveModal').classList.add('hidden');
}

// ─── กระทบยอดขาย คลัง และบัญชี ───
let _recon = null, _reconTab = 'issues', _reconShown = [];
const reconBad = r => !!r.issue && !r.issue.includes('ปกติ');
const RECON_TABS = {
  all: ['ทั้งหมด', () => true],
  issues: ['ต้องตรวจสอบ', reconBad],
  normal: ['ตรงกัน', r => !reconBad(r)],
  mismatch: ['ยอดไม่ตรง', r => (r.issue || '').includes('ยอดเงินไม่ตรง')],
  shipnity: ['ไม่พบใน Shipnity', r => (r.issue || '').includes('ไม่พบใน Shipnity')],
  peak: ['ยังไม่มีใน PEAK', r => (r.issue || '').includes('ยังไม่ออกใบกำกับ')],
  cancelled: ['ยกเลิกแล้ว', r => ['ยกเลิกแล้ว', 'ยกเลิก', 'canceled', 'cancelled', 'returned'].includes((r.status_mp || '').toLowerCase())]
};

function reconPicked(input) {
  const hint = input.closest('.ui-row').querySelector('small');
  hint.dataset.hint = hint.dataset.hint || hint.textContent;
  hint.textContent = [...input.files].map(f => f.name).join(', ') || hint.dataset.hint;
}

async function reconPeakMode() {
  const on = $('reconPeakApi').checked, today = new Date();
  $('peakApiZone').classList.toggle('hidden', !on);
  $('reconForm').elements.peak.closest('.ui-row').classList.toggle('hidden', on);
  if (!on) return;
  if (!$('peakStartDate').value) {
    $('peakStartDate').value = localDateStr(new Date(today.getFullYear(), today.getMonth(), 1));
    $('peakEndDate').value = localDateStr(today);
  }
  try { const d = await apiFetch('/api/peak/settings'); $('peakApiNotConnected').classList.toggle('hidden', !!(d.connect_id && d.has_user_token)); } catch (e) { /* จะเตือนตอนเริ่มกระทบยอด */ }
}

async function runReconciliation(ev) {
  ev.preventDefault();
  const f = $('reconForm').elements, api = $('reconPeakApi').checked, btn = $('startReconBtn');
  const missing = [['marketplace', 'ยอดขาย'], ['shipnity', 'คลังสินค้า'], ...(api ? [] : [['peak', 'บัญชี']])].filter(([k]) => !f[k].files.length).map(([, v]) => v);
  if (missing.length) { toast(`เลือกไฟล์${missing.join(' และไฟล์')}ก่อน`, 'error'); return; }
  const body = new FormData();
  ['marketplace', 'shipnity', ...(api ? [] : ['peak'])].forEach(k => [...f[k].files].forEach(x => body.append(k, x)));
  btn.disabled = true;
  btn.textContent = 'กำลังกระทบยอด';
  try {
    if (api) body.append('peak_api_rows', JSON.stringify((await apiFetch(`/api/reconciliation/fetch-peak?start_date=${$('peakStartDate').value}&end_date=${$('peakEndDate').value}`, { _timeout: 120000 })).rows));
    const d = await apiFetch('/api/reconciliation/process', { method: 'POST', body, _timeout: 300000 });
    if (!d.ok) throw new Error(d.error);
    renderReconResults(d.summary);
    $('reconSummary').scrollIntoView({ block: 'start' });
  } catch (e) { failed(e); }
  btn.disabled = false;
  btn.textContent = 'เริ่มกระทบยอด';
}

function renderReconResults(summary) {
  _recon = summary;
  _reconTab = summary.issues ? 'issues' : 'all';
  const m = summary.financial || {};
  $('reconNums').innerHTML = [['ยอดใน Shipnity', m.total_shipnity_sales], ['ยอดใน PEAK', m.total_peak_amount], ['ต่างกัน', m.amount_diff], ['VAT ใน PEAK', m.total_peak_tax]].map(([k, v]) => `<div>${k}<b>${baht(v)}</b></div>`).join('');
  $('reconBrandFilter').innerHTML = '<option value="">ทุกแบรนด์</option>' + [...new Set(summary.data.map(r => r.brand).filter(Boolean))].sort().map(b => `<option>${escHtml(b)}</option>`).join('');
  $('reconLastRun').textContent = 'ล่าสุด ' + new Date().toLocaleString('th-TH', { dateStyle: 'medium', timeStyle: 'short' });
  $('reconSummary').classList.remove('hidden');
  $('resetReconBtn').classList.remove('hidden');
  applyReconFilters();
}

function applyReconFilters() {
  const q = $('reconSearchInput').value.toLowerCase().trim(), platform = $('reconPlatformFilter').value, brand = $('reconBrandFilter').value;
  const found = _recon.data.filter(r => (!platform || r.platform === platform) && (!brand || r.brand === brand) &&
    (!q || [r.mp_order_id, r.shipnity_id, r.peak_invoice_id, r.platform, r.status_mp, r.issue, r.brand].join(' ').toLowerCase().includes(q)));
  $('reconTabs').innerHTML = Object.entries(RECON_TABS).map(([k, [label, test]]) => `<button type="button" class="${k === _reconTab ? 'active' : ''}" onclick="_reconTab='${k}'; applyReconFilters()">${label} (${found.filter(test).length})</button>`).join('');
  _reconShown = found.filter(RECON_TABS[_reconTab][1]);
  const max = 300; // ตารางยาวกว่านี้ทำให้เครื่องช้า ไฟล์ Excel ได้ครบทุกแถว
  $('reconTable').innerHTML = _reconShown.length ? `
    <div class="ui-scroll"><table class="ui-table">
      <tr><th>คำสั่งซื้อ</th><th>Shipnity</th><th>PEAK</th><th class="n">ยอด Shipnity</th><th class="n">ยอด PEAK</th><th>ผล</th></tr>
      ${_reconShown.slice(0, max).map(r => `<tr>
        <td>${escHtml(r.mp_order_id || '-')}<small>${[r.platform, r.brand, r.status_mp].filter(Boolean).map(escHtml).join(' · ')}</small></td>
        <td class="nw">${escHtml(r.shipnity_id || '-')}</td><td class="nw">${escHtml(r.peak_invoice_id || '-')}</td>
        <td class="n">${Number(r.amount_shipnity) ? baht(r.amount_shipnity) : '-'}</td><td class="n">${Number(r.amount_peak) ? baht(r.amount_peak) : '-'}</td>
        <td class="w ${reconBad(r) ? 'bad' : 'ok'}">${escHtml((r.issue || '').replace(/\p{Extended_Pictographic}️?\s*/gu, ''))}</td></tr>`).join('')}
    </table></div>
    ${_reconShown.length > max ? `<p class="ui-empty">แสดง ${max} จาก ${_reconShown.length.toLocaleString()} รายการ ดาวน์โหลด Excel เพื่อดูทั้งหมด</p>` : ''}` : '<p class="ui-empty">ไม่มีรายการ</p>';
}

function downloadRecon() {
  if (!_reconShown.length) toast('ไม่มีรายการให้ดาวน์โหลด', 'info');
  else if (_reconShown.length === _recon.data.length && _recon.report_url) window.open(_recon.report_url, '_blank');
  else downloadFile('/api/reconciliation/download-filtered', 'reconciliation.xlsx', { rows: _reconShown });
}

function resetReconciliation() {
  $('reconForm').reset();
  $('reconForm').querySelectorAll('input[type=file]').forEach(reconPicked);
  reconPeakMode();
  _recon = null;
  $('reconSummary').classList.add('hidden');
  $('resetReconBtn').classList.add('hidden');
  $('reconLastRun').textContent = '';
}

async function triggerLocalScan() {
  const btn = $('startLocalScanBtn');
  btn.disabled = true;
  try { await sendJson('/api/admin/reconcile/local-scan', 'POST'); toast('เริ่มอ่านเอกสารแล้ว ใช้งานอย่างอื่นต่อได้เลย', 'success'); }
  catch (e) { failed(e); }
  btn.disabled = false;
}
