// หน้าแพ็กเกจ (view-plan): แพ็กเกจที่ใช้อยู่ การใช้งานเดือนนี้ และการอัปเกรด
// ตัวเลขต้องตรงกับ PLANS ใน webai/billing.py

const PLANS = {
  free: { name: 'Free', icon: 'user', price: 0, for: 'ลองใช้คนเดียว', has: ['10 รายการ', '35 ครั้ง', '5 ไฟล์', '1 คน', false, false, false, false, false] },
  pro: { name: 'Pro', icon: 'users', price: 299, for: 'ทีมเล็ก', has: ['ไม่จำกัด', 'ไม่จำกัด', '100 ไฟล์', '3 คน', true, true, true, false, false] },
  business: { name: 'Ultra', icon: 'building-2', price: 599, for: 'ทั้งบริษัท', has: ['ไม่จำกัด', 'ไม่จำกัด', 'ไม่จำกัด', '10 คน', true, true, true, true, true] },
};
const PLAN_ROWS = ['บันทึกรายจ่าย ต่อเดือน', 'ถาม AI ต่อเดือน', 'ไฟล์ในคลังความรู้', 'สมาชิก', 'Google Sheets', 'สรุปการเงิน', 'ใช้ผ่าน LINE', 'ส่งออกข้อมูล', 'ทีมงานตอบก่อน'];
const planPrice = p => p.price ? `฿${p.price} ต่อเดือน` : 'ฟรี';
const planDate = ts => serverDate(ts).toLocaleDateString('th-TH', { day: 'numeric', month: 'long', year: 'numeric' });

function initPlanView() {
  const paid = new URLSearchParams(location.search).get('payment');
  if (paid) {
    toast(paid === 'success' ? 'ชำระเงินแล้ว แพ็กเกจจะเปลี่ยนใน 1 ถึง 2 นาที' : 'ยกเลิกการชำระเงินแล้ว', paid === 'success' ? 'success' : 'info');
    history.replaceState({}, '', '/');
  }
  return planLoad();
}

let _planLoading = null;
const planLoad = () => _planLoading = fillBox($('planContent'), '/api/billing/status', d => {
  _planNow = d;
  $('view-plan').classList.remove('co-on');
  const plan = PLANS[d.plan] || PLANS.free, keys = Object.keys(PLANS), rank = Math.max(0, keys.indexOf(d.plan));
  const until = d.is_expired ? 'แพ็กเกจเดิมหมดอายุแล้ว'
    : !d.plan_expires_at ? '' : `${d.has_stripe_subscription && !d.cancel_at_period_end ? 'ต่ออายุอัตโนมัติ' : 'ใช้ได้ถึง'} ${planDate(d.plan_expires_at)}`;
  const u = d.usage, next = d.is_org_admin ? rank + 1 : -1;

  // ช่องการใช้งาน: ใกล้เต็มเป็นสีส้ม เต็มแล้วเป็นสีแดง
  const meter = (icon, label, { used = 0, limit = 0 }) => {
    const open = limit < 0, pct = limit > 0 ? Math.min(100, Math.round(used / limit * 100)) : 0;
    const level = open ? '' : pct >= 100 ? 'bad' : pct >= 80 ? 'near' : '';
    const note = open ? 'ไม่จำกัด' : pct >= 100 ? 'เต็มแล้ว' : `เหลือ ${(limit - used).toLocaleString()}`;
    return `<div class="pu ${level}">
      <span class="kp-ic"><i data-lucide="${icon}"></i></span>
      <span class="kp-t">${label}</span>
      <span class="pu-v"><b>${used.toLocaleString()}</b>${open ? '' : `<small>/ ${limit.toLocaleString()}</small>`}<em>${note}</em></span>
      ${open ? '' : `<span class="ui-meter"><i style="width:${pct}%"></i></span>`}
    </div>`;
  };
  // การ์ดแพ็กเกจ: 4 แถวแรกเป็นจำนวนที่ใช้ได้ ที่เหลือเป็นความสามารถ มี/ไม่มี
  const card = (k, i) => {
    const p = PLANS[k], now = i === rank, pick = i === next;
    const act = now ? '<span class="pc-now"><i data-lucide="check"></i>แพ็กเกจที่ใช้อยู่</span>'
      : i > rank && d.is_org_admin ? `<button type="button" class="ui-btn${pick ? ' main' : ''}" onclick="openPlanPay('${k}')">อัปเกรดเป็น ${p.name}</button>` : '';
    return `<article class="ui-card pc${pick ? ' pick' : ''}${now ? ' now' : ''}">
      ${pick ? '<span class="pc-flag">แนะนำ</span>' : ''}
      <div class="pc-top">
        <span class="pc-ic"><i data-lucide="${p.icon}"></i></span>
        <div><h3>${p.name}</h3><small>${p.for}</small></div>
      </div>
      <p class="pc-price">${p.price ? `<b>฿${p.price}</b><small>ต่อเดือน</small>` : '<b>ฟรี</b><small>ไม่มีค่าใช้จ่าย</small>'}</p>
      <div class="pc-act">${act}</div>
      <dl class="pc-lim">${PLAN_ROWS.slice(0, 4).map((label, r) => `<div><dt>${label}</dt><dd>${p.has[r]}</dd></div>`).join('')}</dl>
      <ul class="pc-has">${PLAN_ROWS.slice(4).map((label, r) => p.has[r + 4]
        ? `<li><i data-lucide="check"></i>${label}</li>`
        : `<li class="no"><i data-lucide="minus"></i>${label}<span class="sr-only"> (ไม่มี)</span></li>`).join('')}</ul>
    </article>`;
  };

  return `
    <div class="ui-card plan-now">
      <header>
        <div><small>แพ็กเกจที่ใช้อยู่</small><h2>${plan.name}</h2><small>${[planPrice(plan), until].filter(Boolean).join(' · ')}</small></div>
        ${d.plan !== 'free' && d.is_org_admin ? `
          <button type="button" class="ui-btn" onclick="planOpenPortal()">ใบเสร็จและบัตร</button>
          ${d.cancel_at_period_end || d.has_stripe_subscription === false ? '' : `<button type="button" class="ui-btn danger" onclick="planCancel('${d.plan_expires_at ? planDate(d.plan_expires_at) : ''}')">ยกเลิกแพ็กเกจ</button>`}` : ''}
      </header>
      <div class="plan-use">
        ${meter('receipt', 'รายจ่ายเดือนนี้', u.expenses)}${meter('sparkles', 'ถาม AI เดือนนี้', u.ai_queries)}${meter('file-text', 'ไฟล์ในคลังความรู้', u.kb_files)}${meter('users', 'สมาชิก', u.max_users)}
      </div>
    </div>
    <section class="plan-pick" aria-labelledby="planPickTitle">
      <header><h2 id="planPickTitle">เลือกแพ็กเกจ</h2>${d.is_org_admin ? '' : '<small>ถ้าต้องการเปลี่ยนแพ็กเกจ ให้แจ้งผู้ดูแลองค์กร</small>'}</header>
      <div class="plan-cards">${keys.map(card).join('')}</div>
    </section>`;
});

// หน้าชำระเงิน: ซ้ายเลือกวิธีจ่าย ขวาสรุปยอด แล้วไปกรอกบัตรหรือสแกน QR ที่หน้าของ Stripe
let _planNow = null;
const planBaht = n => `฿${n.toLocaleString('th-TH', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const PAY_WAYS = {
  c: { ic: 'credit-card', name: 'บัตรเครดิตหรือเดบิต', note: 'ตัดบัตรอัตโนมัติทุกเดือน ยกเลิกได้ทุกเมื่อ', tags: ['VISA', 'Mastercard'],
    step: 'กรอกเลขบัตรในหน้าชำระเงินของ Stripe', unit: 'รายเดือน', next: d => `ตัดบัตรครั้งถัดไป ${d} ยกเลิกก่อนวันนั้นได้ ไม่เสียค่าใช้จ่ายเพิ่ม` },
  cp: { ic: 'qr-code', name: 'PromptPay', note: 'สแกน QR ด้วยแอปธนาคาร จ่ายครั้งเดียว ใช้ได้ 30 วัน', tags: [],
    step: 'สแกน QR ด้วยแอปธนาคารภายใน 24 ชั่วโมง', unit: '30 วัน', next: d => `ใช้ได้ถึง ${d} ไม่ตัดเงินอัตโนมัติ ครบแล้วต่ออายุเองได้` },
};

async function openPlanPay(plan) {
  const p = PLANS[plan], view = $('view-plan'), box = $('planContent');
  if (!p) return;
  await _planLoading; // หน้าแพ็กเกจกำลังโหลดอยู่ ให้เสร็จก่อน ไม่งั้นจะทับหน้าชำระเงิน
  if (!_planNow) {
    try { _planNow = await apiSend('/api/billing/status', 'GET'); } catch { _planNow = { plan: 'free' }; }
  }
  const cur = PLANS[_planNow.plan] || PLANS.free;
  // ได้อะไรเพิ่มจากแพ็กเกจเดิม: แถวที่ค่าเปลี่ยน
  const gain = PLAN_ROWS.map((label, r) => [label, p.has[r], cur.has[r]]).filter(([, now, was]) => now && now !== was);
  const way = (k, on) => { const w = PAY_WAYS[k]; return `
    <label class="co-way">
      <input type="radio" name="by" value="${k}"${on ? ' checked' : ''} onchange="planPayWay()">
      <span class="co-way-ic"><i data-lucide="${w.ic}"></i></span>
      <span class="grow">
        <span class="co-way-name"><b>${w.name}</b>${w.tags.length ? `<span class="co-tags">${w.tags.map(t => `<i>${t}</i>`).join('')}</span>` : ''}</span>
        <small>${w.note}</small>
      </span>
    </label>`; };

  view.classList.add('co-on');
  box.innerHTML = `
    <div class="co">
      <section class="co-main">
        <div class="co-in">
          <header class="co-head">
            <button type="button" class="ui-icon" onclick="planBack()" aria-label="กลับไปเลือกแพ็กเกจ" title="กลับไปเลือกแพ็กเกจ"><i data-lucide="chevron-left"></i></button>
            <h1 id="coTitle" tabindex="-1">อัปเกรดเป็น ${p.name}</h1>
          </header>
          ${_planNow.test_mode ? `<p class="co-test" role="note"><i data-lucide="flask-conical"></i><span><b>โหมดทดสอบ</b> ไม่มีการตัดเงินจริง ใช้บัตร <code>4242 4242 4242 4242</code> วันหมดอายุในอนาคตและ CVC อะไรก็ได้</span></p>` : ''}
          <form id="coForm" class="co-pay" onsubmit="planPayGo(event, '${plan}')">
            <fieldset>
              <legend>ชำระเงินด้วย</legend>
              ${way('c', true)}${way('cp')}
            </fieldset>
            <section class="co-how" aria-labelledby="coHowTitle">
              <h2 id="coHowTitle">ขั้นตอนต่อจากนี้</h2>
              <ol>
                <li><span>กด <b>ชำระเงิน</b> ระบบจะพาไปหน้าชำระเงินของ Stripe</span></li>
                <li><span id="coStep">${PAY_WAYS.c.step}</span></li>
                <li><span>กลับมาที่ OrgChat แพ็กเกจ ${p.name} เปิดใช้ทันที</span></li>
              </ol>
            </section>
            <p class="co-safe"><i data-lucide="shield-check"></i><span>ชำระผ่าน Stripe ผู้ให้บริการรับชำระเงินที่ได้มาตรฐาน PCI DSS ระบบของเราไม่เห็นและไม่เก็บเลขบัตรหรือข้อมูลบัญชีธนาคารของคุณ</span></p>
          </form>
        </div>
      </section>
      <aside class="co-side" aria-label="สรุปคำสั่งซื้อ">
        <div class="co-in">
          <div class="co-plan">
            <span class="co-plan-ic"><i data-lucide="${p.icon}"></i></span>
            <span>OrgChat <b>${p.name}</b></span>
            <span class="co-for">${p.for}</span>
          </div>
          <p class="co-price"><b>${planBaht(p.price).replace('.00', '')}</b><span id="coPer">ต่อเดือน</span></p>
          <h2>ได้เพิ่มจาก ${cur.name}</h2>
          <ul class="co-gain">${gain.map(([label, now, was]) => `<li><i data-lucide="check"></i><span>${label}${now === true ? '' : ` <b>${now}</b>`}</span>${was ? `<s>${was}</s>` : ''}</li>`).join('')}</ul>
          <div class="ui-card co-bill">
            <dl>
              <div><dt>แพ็กเกจ ${p.name} · <span id="coUnit">${PAY_WAYS.c.unit}</span></dt><dd>${planBaht(p.price)}</dd></div>
              <div class="co-total"><dt>ยอดที่ต้องชำระวันนี้</dt><dd>${planBaht(p.price)}</dd></div>
            </dl>
            <p class="co-err" id="coErr" role="alert" hidden></p>
            <button type="submit" form="coForm" class="ui-btn main co-go"><i data-lucide="lock"></i><span>ชำระเงิน ${planBaht(p.price)}</span></button>
            <p class="co-next" id="coNext"></p>
          </div>
          <p class="co-fine">เมื่อกดชำระเงิน ถือว่าคุณยอมรับ <a href="/terms" target="_blank" rel="noopener">ข้อกำหนดการใช้งาน</a> และ <a href="/privacy" target="_blank" rel="noopener">นโยบายความเป็นส่วนตัว</a> ข้อมูลทั้งหมดยังอยู่ครบแม้ยกเลิกแพ็กเกจ</p>
        </div>
      </aside>
    </div>`;
  initIcons();
  planPayWay();
  view.scrollTop = 0;
  $('coTitle').focus({ preventScroll: true }); // โปรแกรมอ่านหน้าจอเริ่มอ่านจากหัวเรื่อง
}

function planPayWay() {
  const k = $('coForm')?.elements.by.value; if (!k) return;
  const w = PAY_WAYS[k], due = new Date();
  if (k === 'c') due.setMonth(due.getMonth() + 1); else due.setDate(due.getDate() + 30);
  $('coStep').textContent = w.step;
  $('coUnit').textContent = w.unit;
  $('coPer').textContent = k === 'c' ? 'ต่อเดือน' : 'ใช้ได้ 30 วัน';
  $('coNext').textContent = w.next(due.toLocaleDateString('th-TH', { day: 'numeric', month: 'short', year: 'numeric' }));
}

async function planPayGo(e, plan) {
  e.preventDefault();
  const btn = document.querySelector('.co-go'), err = $('coErr'), label = btn.lastElementChild.textContent;
  err.hidden = true;
  btn.disabled = true;
  btn.lastElementChild.textContent = 'กำลังไปหน้าชำระเงิน…';
  try {
    location.href = (await apiSend(`/api/b/${e.target.elements.by.value}`, 'POST', { plan })).url;
  } catch (x) {
    err.textContent = x.message || 'เปิดหน้าชำระเงินไม่ได้ ลองอีกครั้ง หรือติดต่อทีมงาน';
    if (/subscription|รายเดือน/.test(x.message || '')) {
      const portalBtn = document.createElement('button');
      portalBtn.type = 'button';
      portalBtn.className = 'ui-link';
      portalBtn.style.marginLeft = '6px';
      portalBtn.textContent = 'จัดการแพ็กเกจเดิม';
      portalBtn.onclick = () => planOpenPortal();
      err.append(' ', portalBtn);
    }
    err.hidden = false;
    btn.disabled = false;
    btn.lastElementChild.textContent = label;
  }
}

function planBack() {
  $('view-plan').classList.remove('co-on');
  planLoad();
}

async function planOpenPortal() {
  try {
    location.href = (await apiSend('/api/b/p', 'POST')).url;
  } catch (e) { toast(e.message, 'error'); }
}

async function planCancel(until) {
  const ok = await showConfirm('ยกเลิกแพ็กเกจ', `${until ? `ใช้ได้ต่อจนถึง ${until} แล้ว` : 'เมื่อครบรอบแล้ว'}จะเปลี่ยนเป็นแพ็กเกจ Free ข้อมูลทั้งหมดยังอยู่`, { type: 'danger', confirmText: 'ยกเลิกแพ็กเกจ', cancelText: 'ใช้ต่อ' });
  if (ok && await doAction('/api/billing/cancel-plan', 'POST', null, 'ยกเลิกแพ็กเกจแล้ว')) planLoad();
}

// ลิงก์ /plan เปิดแอปมาที่หน้านี้ ?buy= เปิดหน้าชำระเงินต่อ (มาจากหน้าราคา หรือกลับมาจาก Stripe ตอนกดยกเลิก)
const _planQs = new URLSearchParams(location.search);
if (_planQs.get('view') === 'plan') setTimeout(async () => {
  const buy = _planQs.get('buy');
  showView('plan');
  if (buy === 'pro' || buy === 'business') {
    history.replaceState({}, '', '/?view=plan');
    await new Promise(r => setTimeout(r, 0)); // ให้ initPlanView เริ่มโหลดก่อน
    openPlanPay(buy);
  }
}, 150);
